"""Real Chrome via CDP for corporate SSO (Touch ID / WebAuthn).

Playwright's bundled Chromium often cannot complete organization-style corporate
SSO on macOS: it lacks Touch ID / WebAuthn and surfaces an unusable Bluetooth
security-key prompt.

This module launches the **system** Google Chrome with
``--remote-debugging-port`` and a dedicated ``--user-data-dir``, then connects
Playwright over CDP.  That is the same technique used by
``haal-ai/confluence-toolkit``'s ``confluence-refresh-cookies`` skill.

The helper deliberately uses a separate user-data directory so it does **not**
need to kill the user's everyday Chrome instance.

It can also **attach** to an already-running Chrome that exposes CDP (for
example Confluence toolkit's ``/tmp/chrome-debug-profile`` on port 9222),
bring that window to the front, and avoid launching a second invisible browser.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from contextlib import contextmanager

logger = logging.getLogger(__name__)

_DEFAULT_PORTS = (9222, 9223, 9224, 9225, 9226, 9230, 9333, 9340)


class CdpChromeError(RuntimeError):
    """Raised when real Chrome cannot be launched or CDP attach fails."""


def _user(msg: str) -> None:
    """Always print to stderr so interactive login is visible even without logging config."""
    print(f"[haal-platform auth] {msg}", file=sys.stderr, flush=True)
    logger.info(msg)


def find_chrome_executable() -> Path | None:
    """Locate a system Chrome/Chromium binary suitable for CDP launch."""
    system = platform.system()

    if system == "Darwin":
        candidates = [
            Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
            Path("/Applications/Chromium.app/Contents/MacOS/Chromium"),
            Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        ]
        for path in candidates:
            if path.exists():
                return path
        return None

    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA", "")
        program_files = os.environ.get("PROGRAMFILES", r"C:\Program Files")
        program_files_x86 = os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")
        candidates = [
            Path(program_files) / "Google/Chrome/Application/chrome.exe",
            Path(program_files_x86) / "Google/Chrome/Application/chrome.exe",
            Path(local) / "Google/Chrome/Application/chrome.exe" if local else None,
            Path(program_files) / "Microsoft/Edge/Application/msedge.exe",
            Path(program_files_x86) / "Microsoft/Edge/Application/msedge.exe",
        ]
        for path in candidates:
            if path and path.exists():
                return path
        return None

    for name in (
        "google-chrome",
        "google-chrome-stable",
        "chromium-browser",
        "chromium",
        "microsoft-edge",
    ):
        found = shutil.which(name)
        if found:
            return Path(found)
    return None


def _port_is_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _pick_port(preferred: int | None = None) -> int:
    if preferred is not None and _port_is_free(preferred):
        return preferred
    for port in _DEFAULT_PORTS:
        if preferred is not None and port == preferred:
            continue
        if _port_is_free(port):
            return port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _cdp_version(port: int, timeout_s: float = 1.0) -> dict | None:
    url = f"http://127.0.0.1:{port}/json/version"
    try:
        with urllib.request.urlopen(url, timeout=timeout_s) as resp:
            if resp.status == 200:
                import json

                return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        return None
    return None


def discover_cdp_ports(ports: tuple[int, ...] | None = None) -> list[int]:
    """Return ports that already expose a Chrome CDP ``/json/version`` endpoint."""
    found: list[int] = []
    for port in ports or _DEFAULT_PORTS:
        info = _cdp_version(port)
        if not info:
            continue
        browser = str(info.get("Browser", ""))
        # Prefer real Chrome; skip headless_shell if somehow exposing CDP.
        if "headless_shell" in browser.lower():
            logger.debug("Skipping headless CDP on port %s (%s)", port, browser)
            continue
        found.append(port)
    return found


def bring_chrome_to_front() -> None:
    """Best-effort: raise the Google Chrome app on macOS so the user sees SSO."""
    if platform.system() != "Darwin":
        return
    try:
        subprocess.run(
            ["osascript", "-e", 'tell application "Google Chrome" to activate'],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )
    except Exception as exc:
        logger.debug("Could not activate Chrome: %s", exc)


def _wait_for_cdp(port: int, timeout_s: float = 30.0) -> None:
    deadline = time.time() + timeout_s
    last_error: Exception | None = None
    while time.time() < deadline:
        if _cdp_version(port):
            return
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1.0):
                return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = exc
            time.sleep(0.25)
    raise CdpChromeError(
        f"Chrome CDP endpoint did not become ready on port {port}: {last_error}"
    )


@dataclass
class CdpChromeSession:
    """Live CDP session attached to Chrome (launched by us or pre-existing)."""

    browser: Any
    context: Any
    page: Any
    port: int
    chrome_path: Path | None
    user_data_dir: Path | None
    _playwright: Any
    _proc: subprocess.Popen | None
    owns_process: bool = True

    def close(self) -> None:
        """Detach Playwright; terminate Chrome only if we launched it."""
        try:
            self.browser.close()
        except Exception:
            pass
        try:
            self._playwright.stop()
        except Exception:
            pass
        if self.owns_process and self._proc is not None and self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                try:
                    self._proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass


def _open_session(
    *,
    port: int,
    url: str,
    playwright: Any,
    chrome_path: Path | None,
    user_data_dir: Path | None,
    proc: subprocess.Popen | None,
    owns_process: bool,
) -> CdpChromeSession:
    browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
    if not browser.contexts:
        raise CdpChromeError("Chrome CDP connected but no browser contexts are available")
    context = browser.contexts[0]
    page = context.pages[0] if context.pages else context.new_page()
    try:
        page.add_init_script(
            "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
        )
    except Exception:
        pass
    try:
        page.goto(url, wait_until="commit", timeout=60_000)
    except Exception as exc:
        logger.debug("CDP goto warning: %s", exc)
    bring_chrome_to_front()
    return CdpChromeSession(
        browser=browser,
        context=context,
        page=page,
        port=port,
        chrome_path=chrome_path,
        user_data_dir=user_data_dir,
        _playwright=playwright,
        _proc=proc,
        owns_process=owns_process,
    )


@contextmanager
def connect_cdp_chrome(
    *,
    url: str,
    port: int | None = None,
) -> Iterator[CdpChromeSession]:
    """Attach to an already-running Chrome with remote debugging (do not kill it)."""
    from playwright.sync_api import sync_playwright

    ports = [port] if port is not None else discover_cdp_ports()
    if not ports:
        raise CdpChromeError(
            "No existing Chrome CDP endpoint found. Launch Chrome with "
            "--remote-debugging-port=9222 or use launch_cdp_chrome()."
        )

    chosen = ports[0]
    info = _cdp_version(chosen) or {}
    _user(
        f"Attaching to existing Chrome CDP on port {chosen} "
        f"({info.get('Browser', 'Chrome')}). Complete SSO in that window if prompted."
    )
    bring_chrome_to_front()

    playwright = sync_playwright().start()
    session: CdpChromeSession | None = None
    try:
        session = _open_session(
            port=chosen,
            url=url,
            playwright=playwright,
            chrome_path=None,
            user_data_dir=None,
            proc=None,
            owns_process=False,
        )
        yield session
    finally:
        if session is not None:
            session.close()
        else:
            try:
                playwright.stop()
            except Exception:
                pass


@contextmanager
def launch_cdp_chrome(
    *,
    url: str,
    user_data_dir: str | Path,
    port: int | None = None,
    chrome_path: str | Path | None = None,
    extra_args: list[str] | None = None,
    prefer_existing: bool = True,
) -> Iterator[CdpChromeSession]:
    """Launch system Chrome with remote debugging and yield a Playwright session.

    Args:
        url: Initial URL opened in Chrome (SSO / app login page).
        user_data_dir: Dedicated profile directory (must not be the user's
            everyday Chrome profile — that would require quitting Chrome).
        port: Preferred remote-debugging port.  A free port is chosen if busy.
        chrome_path: Optional explicit Chrome binary.  Auto-detected otherwise.
        extra_args: Extra Chrome CLI flags.
        prefer_existing: If True, attach to an already-open CDP Chrome first
            (avoids port clashes and invisible headless fallbacks).

    Yields:
        :class:`CdpChromeSession` with ``browser``, ``context``, and ``page``.

    Raises:
        CdpChromeError: If Chrome is missing, fails to start, or CDP attach fails.
        ImportError: If Playwright is not installed.
    """
    from playwright.sync_api import sync_playwright

    # 1) Reuse an existing visible CDP Chrome when possible.
    if prefer_existing:
        env_port = os.environ.get("HAAL_CDP_PORT")
        try_ports = discover_cdp_ports()
        if env_port and env_port.isdigit():
            try_ports = [int(env_port)] + [p for p in try_ports if p != int(env_port)]
        if try_ports:
            try:
                with connect_cdp_chrome(url=url, port=try_ports[0]) as session:
                    yield session
                return
            except Exception as exc:
                logger.info("Could not attach to existing CDP (%s) — launching a new Chrome", exc)

    resolved_chrome = Path(chrome_path) if chrome_path else find_chrome_executable()
    if not resolved_chrome or not resolved_chrome.exists():
        raise CdpChromeError(
            "Google Chrome not found. Install Chrome or set an explicit chrome_path "
            "to use CDP-based corporate SSO login."
        )

    profile_dir = Path(user_data_dir)
    profile_dir.mkdir(parents=True, exist_ok=True)
    # Never steal a busy debugging port — that attaches to the wrong profile or fails.
    chosen_port = _pick_port(port)
    if port is not None and chosen_port != port:
        _user(
            f"Preferred CDP port {port} is busy — launching Chrome on free port {chosen_port} instead."
        )

    args = [
        str(resolved_chrome),
        f"--remote-debugging-port={chosen_port}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-blink-features=AutomationControlled",
        "--start-maximized",
        *(extra_args or []),
        url,
    ]

    _user(
        f"Launching visible Google Chrome for SSO (port={chosen_port}, profile={profile_dir}). "
        "Complete Touch ID / authenticator in that window."
    )

    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )

    session: CdpChromeSession | None = None
    try:
        _wait_for_cdp(chosen_port)
        bring_chrome_to_front()
        playwright = sync_playwright().start()
        try:
            session = _open_session(
                port=chosen_port,
                url=url,
                playwright=playwright,
                chrome_path=resolved_chrome,
                user_data_dir=profile_dir,
                proc=proc,
                owns_process=True,
            )
            yield session
        except Exception:
            try:
                playwright.stop()
            except Exception:
                pass
            raise
    finally:
        if session is not None:
            session.close()
        elif proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
