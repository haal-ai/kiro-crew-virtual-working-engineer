"""Dependency lifecycle tests with no package downloads or account access."""
from __future__ import annotations

import asyncio
import os
import shutil
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import runtime


class Stream:
    def __init__(self, content=b""):
        self.content = content

    async def read(self, count):
        chunk, self.content = self.content[:count], self.content[count:]
        return chunk


class Process:
    def __init__(self, code=0, output=b"", blocked=False):
        self.returncode = None
        self.code = code
        self.pid = 123456
        self.stdout = Stream(output)
        self.stderr = Stream(output)
        self.blocked = blocked
        self.stopped = asyncio.Event()

    async def wait(self):
        if self.blocked:
            await self.stopped.wait()
        self.returncode = self.code
        return self.code

    def terminate(self):
        self.stopped.set()

    def kill(self):
        self.stopped.set()


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="vwe-runtime-", dir=ROOT / "tests"))
        (self.root / "scripts").mkdir()
        (self.root / "scripts/install.sh").write_text("# fake installer\n")
        (self.root / "scripts/check_runtime.py").write_text("# fake offline probe\n")

    async def asyncTearDown(self):
        await runtime.shutdown_runtime(self.root)
        shutil.rmtree(self.root)

    def python(self, persistent=True):
        directory = self.root / ("data/.venv" if persistent else ".venv")
        python = directory / "bin/python3"
        python.parent.mkdir(parents=True, exist_ok=True)
        python.write_text("# fake Python\n")
        return python

    async def test_preserved_data_runtime_works_without_root_venv_and_probes_once(self):
        python = self.python()
        with patch.object(runtime, "_run", return_value=0) as run:
            self.assertEqual(await runtime.ensure_runtime(self.root), str(python))
            self.assertEqual(await runtime.ensure_runtime(self.root), str(python))
        self.assertFalse((self.root / ".venv").exists())
        run.assert_awaited_once_with(
            [str(python), str(self.root / "scripts/check_runtime.py")], self.root,
            runtime.PROBE_TIMEOUT)

    async def test_healthy_legacy_development_runtime_needs_no_install(self):
        python = self.python(persistent=False)
        with patch.object(runtime, "_run", return_value=0) as run:
            self.assertEqual(await runtime.ensure_runtime(self.root), str(python))
        self.assertEqual(run.await_count, 1)
        self.assertFalse((self.root / "data/.venv").exists())

    async def test_first_use_installs_persistent_runtime_with_gateway_python(self):
        commands = []

        async def spawn(*arguments, **kwargs):
            commands.append((arguments, kwargs))
            if arguments[0] == "/bin/bash":
                self.python()
            return Process()

        with patch.object(runtime.asyncio, "create_subprocess_exec", side_effect=spawn):
            python = await runtime.ensure_runtime(self.root)
        self.assertEqual(python, str(self.root / "data/.venv/bin/python3"))
        self.assertEqual(len(commands), 2)
        install, probe = commands
        self.assertEqual(install[0], ("/bin/bash", str(self.root / "scripts/install.sh")))
        self.assertEqual(install[1]["env"]["VWE_PYTHON"], sys.executable)
        self.assertNotIn("PYTHONPATH", install[1]["env"])
        self.assertEqual(probe[0][0], python)
        self.assertEqual(install[1]["stdin"], asyncio.subprocess.DEVNULL)

    async def test_concurrent_requests_share_one_install(self):
        entered, release = asyncio.Event(), asyncio.Event()
        installs = []

        async def run(arguments, root, timeout):
            if arguments[0] == "/bin/bash":
                installs.append(arguments)
                entered.set()
                await release.wait()
                self.python()
            return 0

        with patch.object(runtime, "_run", side_effect=run):
            requests = [asyncio.create_task(runtime.ensure_runtime(self.root)) for _ in range(4)]
            await entered.wait()
            self.assertEqual(len(installs), 1)
            release.set()
            results = await asyncio.gather(*requests)
        self.assertEqual(len(set(results)), 1)
        self.assertEqual(len(installs), 1)

    async def test_failed_installer_is_actionable_and_does_not_expose_package_credentials(self):
        private_log = b"x" * 80_000 + b" https://user:secret@packages.invalid/simple"
        process = Process(code=1, output=private_log)
        with patch.object(runtime.asyncio, "create_subprocess_exec", return_value=process):
            with self.assertRaisesRegex(RuntimeError, "installation failed.*network access.*requirements.txt") as error:
                await runtime.ensure_runtime(self.root)
        self.assertNotIn("secret", str(error.exception))
        self.assertNotIn("packages.invalid", str(error.exception))
        self.assertEqual(process.returncode, 1)

    async def test_diagnostic_waiter_timeout_does_not_cancel_shared_preparation(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def prepare(root):
            entered.set()
            await release.wait()
            return str(self.python())

        with patch.object(runtime, "_prepare", side_effect=prepare):
            waiter = asyncio.create_task(runtime.ensure_runtime(self.root))
            await entered.wait()
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
            self.assertTrue(runtime.runtime_preparing(self.root))
            release.set()
            self.assertEqual(await runtime.ensure_runtime(self.root), str(self.root / "data/.venv/bin/python3"))

    async def test_shutdown_cancels_install_and_terminates_its_process_group(self):
        process = Process(blocked=True)
        created = asyncio.Event()

        async def spawn(*arguments, **kwargs):
            created.set()
            return process

        def kill_group(pid, sig):
            self.assertEqual(pid, process.pid)
            process.stopped.set()

        with patch.object(runtime.asyncio, "create_subprocess_exec", side_effect=spawn), patch.object(runtime.os, "killpg", side_effect=kill_group) as kill:
            waiter = asyncio.create_task(runtime.ensure_runtime(self.root))
            await created.wait()
            await runtime.shutdown_runtime(self.root)
            result = await asyncio.gather(waiter, return_exceptions=True)
        self.assertIsInstance(result[0], asyncio.CancelledError)
        if os.name == "posix":
            kill.assert_called_once_with(process.pid, signal.SIGTERM)
        self.assertFalse(runtime.runtime_preparing(self.root))

    async def test_preparation_deadline_stops_installer_and_reports_timeout(self):
        process = Process(blocked=True)

        def kill_group(pid, sig):
            process.stopped.set()

        with patch.object(runtime.asyncio, "create_subprocess_exec", return_value=process), patch.object(runtime.os, "killpg", side_effect=kill_group), patch.object(runtime, "PREPARE_TIMEOUT", 0.02):
            with self.assertRaisesRegex(RuntimeError, "dependencies timed out"):
                await runtime.ensure_runtime(self.root)
        self.assertTrue(process.stopped.is_set())


if __name__ == "__main__":
    unittest.main()
