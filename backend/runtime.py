"""Prepare one app-owned Python runtime without delaying gateway startup."""
from __future__ import annotations

import asyncio
import os
import signal
import sys
from dataclasses import dataclass
from pathlib import Path

PREPARE_TIMEOUT = 300
PROBE_TIMEOUT = 10
MAX_OUTPUT = 20_000


@dataclass
class _Runtime:
    task: asyncio.Task | None = None


_RUNTIMES: dict[Path, _Runtime] = {}


def _venv_python(directory: Path) -> Path | None:
    for relative in ("bin/python3", "bin/python", "Scripts/python.exe"):
        python = directory / relative
        if python.is_file():
            return python
    return None


def _environment() -> dict[str, str]:
    env = dict(os.environ)
    # An inherited import path must not make an incomplete venv look healthy.
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
        env.pop(key, None)
    env["VWE_PYTHON"] = sys.executable
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


async def _capture(stream) -> bytes:
    tail = bytearray()
    while chunk := await stream.read(16_384):
        tail.extend(chunk)
        if len(tail) > MAX_OUTPUT:
            del tail[:-MAX_OUTPUT]
    return bytes(tail)


async def _stop_process(process) -> None:
    if process.returncode is not None:
        return

    def stop(sig: int) -> None:
        try:
            if os.name == "posix":
                # The install shell and pip share our private process group.
                os.killpg(process.pid, sig)
            elif sig == signal.SIGTERM:
                process.terminate()
            else:
                process.kill()
        except ProcessLookupError:
            pass

    stop(signal.SIGTERM)
    try:
        await asyncio.wait_for(process.wait(), 3)
    except asyncio.TimeoutError:
        stop(signal.SIGKILL)
        await process.wait()


async def _run(arguments: list[str], root: Path, timeout: int) -> int:
    process = await asyncio.create_subprocess_exec(
        *arguments, cwd=str(root), env=_environment(),
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, start_new_session=os.name == "posix")
    readers = [asyncio.create_task(_capture(process.stdout)),
               asyncio.create_task(_capture(process.stderr))]
    try:
        await asyncio.wait_for(asyncio.gather(process.wait(), *readers), timeout)
        return process.returncode
    finally:
        await _stop_process(process)
        for reader in readers:
            if not reader.done():
                reader.cancel()
        await asyncio.gather(*readers, return_exceptions=True)


async def _healthy(python: Path, root: Path) -> bool:
    try:
        return await _run([str(python), str(root / "scripts/check_runtime.py")],
                          root, PROBE_TIMEOUT) == 0
    except (OSError, asyncio.TimeoutError):
        return False


async def _prepare(root: Path) -> str:
    async def prepare() -> str:
        # data/ is retained by the host's Sync transaction. The old root venv
        # remains useful for a development checkout but is never required.
        for directory in (root / "data/.venv", root / ".venv"):
            python = _venv_python(directory)
            if python is not None and await _healthy(python, root):
                return str(python)
        installer = root / "scripts/install.sh"
        if not installer.is_file():
            raise RuntimeError("The Python runtime installer is missing; sync the app source again")
        try:
            code = await _run(["/bin/bash", str(installer)], root, PREPARE_TIMEOUT)
        except OSError:
            raise RuntimeError("Python dependencies could not be prepared; check Python 3.11+ and retry the run") from None
        if code:
            # Pip logs may contain authenticated package-index URLs. Keep the
            # process output bounded and expose only actionable safe diagnostics.
            raise RuntimeError(
                f"Python dependency installation failed (exit {code}); check network access "
                "and requirements.txt, then retry the run")
        for python in (_venv_python(root / "data/.venv"),
                       _venv_python(root / ".venv"), Path(sys.executable)):
            if python is not None and await _healthy(python, root):
                return str(python)
        raise RuntimeError("Python dependencies are still unavailable; check requirements.txt and retry the run")

    try:
        return await asyncio.wait_for(prepare(), PREPARE_TIMEOUT)
    except asyncio.TimeoutError:
        raise RuntimeError("Preparing Python dependencies timed out; check network access and retry the run") from None


def schedule_runtime(app_root: Path) -> asyncio.Task:
    root = Path(app_root).resolve()
    state = _RUNTIMES.setdefault(root, _Runtime())
    task = state.task
    if task is None or (task.done() and (
            task.cancelled() or task.exception() is not None or not Path(task.result()).is_file())):
        task = state.task = asyncio.create_task(_prepare(root))
        # Startup does not await preparation. Retrieve background failures so
        # they stay available to the first request without an unhandled warning.
        task.add_done_callback(lambda done: None if done.cancelled() else done.exception())
    return task


async def ensure_runtime(app_root: Path) -> str:
    # A short diagnostics timeout must not cancel a shared install for a run.
    return await asyncio.shield(schedule_runtime(app_root))


def runtime_preparing(app_root: Path) -> bool:
    state = _RUNTIMES.get(Path(app_root).resolve())
    return bool(state and state.task and not state.task.done())


async def shutdown_runtime(app_root: Path) -> None:
    state = _RUNTIMES.pop(Path(app_root).resolve(), None)
    if state and state.task:
        if not state.task.done():
            state.task.cancel()
        await asyncio.gather(state.task, return_exceptions=True)
