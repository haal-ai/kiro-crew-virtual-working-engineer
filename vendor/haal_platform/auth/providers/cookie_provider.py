"""Cookie-based auth provider for SharePoint, Confluence, and similar services.

Implements the ``AuthProvider`` protocol for services that authenticate
via session cookies.  Supports the fallback ladder: saved file → Chrome
cookie DB → real Chrome via CDP (corporate SSO) → Playwright Chromium.

Requirements: 17.5, 17.7
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import requests

from haal_platform.auth.config import AuthServiceConfig

logger = logging.getLogger(__name__)


class CookieProvider:
    """Cookie-based auth provider.

    Manages session cookies for services like SharePoint and Confluence.
    The provider follows this fallback to obtain valid cookies:

    1. Load from a saved JSON file on disk.
    2. Extract from Chrome's cookie database.
    3. Capture via real Chrome + CDP (Touch ID / WebAuthn SSO).
    4. Fall back to Playwright's bundled Chromium if CDP is unavailable.

    The ``service_name`` attribute uniquely identifies this provider
    within the Central Authenticator registry.
    """

    def __init__(
        self,
        service_name: str,
        config: AuthServiceConfig,
        storage_dir: str | Path,
    ) -> None:
        self.service_name = service_name
        self._config = config
        self._storage_dir = Path(storage_dir)
        self._storage_dir.mkdir(parents=True, exist_ok=True)

    # ── AuthProvider protocol ─────────────────────────────────────────────

    def get_credential(self) -> dict:
        """Return the current cookie credential.

        Tries: saved file → Chrome cookie DB → CDP Chrome → Playwright Chromium.

        Returns:
            ``{"cookies": {name: value, ...}, "domain": "...", "retrieved_at": "..."}``

        Raises:
            RuntimeError: If no valid cookies could be obtained.
        """
        # Step 1: saved file
        cred = self._load_saved()
        if cred and self.probe_validity(cred):
            logger.debug("%s: saved cookies are valid", self.service_name)
            return cred

        self._require_login_config()

        # Step 2: Chrome cookie DB
        cred = self._load_from_chrome()
        if cred and self.probe_validity(cred):
            logger.info("%s: cookies from Chrome are valid", self.service_name)
            self._save(cred)
            return cred

        # Step 3: interactive browser login (CDP first, Chromium fallback)
        cred = self._capture_via_browser()
        if cred and self.probe_validity(cred):
            logger.info("%s: cookies captured via browser (%s)", self.service_name, cred.get("source"))
            self._save(cred)
            return cred

        raise RuntimeError(
            f"Could not obtain valid cookies for '{self.service_name}'. "
            "All fallback methods exhausted."
        )

    def probe_validity(self, credential: dict) -> bool:
        """Test if the cookies are still valid via an HTTP GET probe.

        Uses the ``validity_probe`` URL from the service configuration.
        Returns True if the probe endpoint returns HTTP 200.
        """
        cookies = credential.get("cookies")
        if not cookies or not isinstance(cookies, dict):
            return False

        probe_url = self._config.validity_probe
        if not probe_url:
            logger.debug("%s: no validity probe configured, assuming valid", self.service_name)
            return True

        try:
            session = self._build_session(cookies)
            resp = session.get(probe_url, timeout=15)
            return resp.status_code == 200
        except requests.RequestException as exc:
            logger.debug("%s: probe failed: %s", self.service_name, exc)
            return False

    def _require_login_config(self) -> None:
        if not self._config.login_url or not self._config.cookie_domains:
            raise RuntimeError(f"Configure the HTTPS endpoint for {self.service_name} before acquiring new credentials.")

    def refresh(self) -> dict:
        """Force-refresh the cookies.

        Invalidates the saved file and re-runs the fallback ladder,
        skipping the saved file step.
        """
        self._require_login_config()  # Preserve an existing credential when configuration is missing.
        self._delete_saved()

        # Try Chrome first
        cred = self._load_from_chrome()
        if cred and self.probe_validity(cred):
            self._save(cred)
            return cred

        # Interactive browser (CDP → Chromium)
        cred = self._capture_via_browser()
        if cred and self.probe_validity(cred):
            self._save(cred)
            return cred

        raise RuntimeError(
            f"Could not refresh cookies for '{self.service_name}'."
        )

    # ── Internal helpers ──────────────────────────────────────────────────

    @property
    def _cookie_file(self) -> Path:
        return self._storage_dir / f"{self.service_name}_cookies.json"

    def _build_session(self, cookies: dict) -> requests.Session:
        """Build a ``requests.Session`` pre-loaded with cookies."""
        session = requests.Session()
        session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json",
        })
        for name, value in cookies.items():
            session.cookies.set(name, value)
        return session

    def _load_saved(self) -> dict | None:
        """Load cookies from the saved JSON file."""
        path = self._cookie_file
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("cookies"):
                return data
        except Exception as exc:
            logger.debug("%s: failed to load saved cookies: %s", self.service_name, exc)
        return None

    def _save(self, credential: dict) -> None:
        """Persist the cookies to disk."""
        credential.setdefault("retrieved_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
        self._cookie_file.write_text(
            json.dumps(credential, indent=2), encoding="utf-8"
        )

    def _delete_saved(self) -> None:
        """Remove the saved cookie file."""
        self._cookie_file.unlink(missing_ok=True)

    def _load_from_chrome(self) -> dict | None:
        """Extract cookies from Chrome's cookie database."""
        cookie_domains = self._config.cookie_domains
        if not cookie_domains:
            return None

        try:
            from haal_platform.auth.chrome_cookies import read_chrome_cookies

            cookies = read_chrome_cookies(cookie_domains)
            if cookies:
                return {
                    "cookies": cookies,
                    "domain": cookie_domains[0] if cookie_domains else "",
                    "source": "chrome",
                }
        except Exception as exc:
            logger.debug("%s: Chrome cookie extraction failed: %s", self.service_name, exc)

        return None

    @property
    def _cdp_profile_dir(self) -> Path:
        return self._storage_dir / "chrome_cdp_profile"

    def _capture_via_browser(self) -> dict | None:
        """Interactive cookie capture: prefer real Chrome CDP, else Chromium."""
        cred = self._capture_via_cdp()
        if cred:
            return cred
        return self._capture_via_playwright()

    def _cookies_from_context(self, context: Any, *, source: str) -> dict | None:
        """Dump cookies from a Playwright browser context into a credential dict."""
        browser_cookies = context.cookies()
        captured: dict[str, str] = {}
        domain_filters = [d.lower().lstrip(".") for d in (self._config.cookie_domains or [])]

        for cookie in browser_cookies:
            name = cookie.get("name")
            value = cookie.get("value")
            if not name or value is None:
                continue
            if domain_filters:
                host = str(cookie.get("domain", "")).lower().lstrip(".")
                if not any(filt in host or host.endswith(filt) for filt in domain_filters):
                    continue
            captured[name] = value

        # If domain filtering wiped everything (misconfigured domains), keep all.
        if not captured and browser_cookies:
            for cookie in browser_cookies:
                name = cookie.get("name")
                value = cookie.get("value")
                if name and value is not None:
                    captured[name] = value

        if not captured:
            return None

        cookie_domains = self._config.cookie_domains or []
        return {
            "cookies": captured,
            "domain": cookie_domains[0] if cookie_domains else "",
            "source": source,
        }

    def _capture_via_cdp(self) -> dict | None:
        """Capture cookies via real Chrome + CDP (corporate SSO / Touch ID)."""
        login_url = self._config.login_url
        if not login_url:
            logger.warning("%s: no login_url configured for browser capture", self.service_name)
            return None

        try:
            from haal_platform.auth.cdp_chrome import CdpChromeError, launch_cdp_chrome
        except ImportError:
            return None

        try:
            logger.info("%s: opening real Chrome via CDP for cookie capture...", self.service_name)
            print(
                f"[haal-platform auth] {self.service_name}: opening/attaching visible Chrome "
                "for SSO — look for a Google Chrome window (not headless).",
                flush=True,
            )
            with launch_cdp_chrome(
                url=login_url,
                user_data_dir=self._cdp_profile_dir,
                prefer_existing=True,
            ) as session:
                logger.info(
                    "%s: waiting for login to complete (up to 3 minutes)...",
                    self.service_name,
                )
                self._wait_for_login(session.page, session.context)
                return self._cookies_from_context(session.context, source="cdp_chrome")
        except CdpChromeError as exc:
            logger.info("%s: CDP Chrome unavailable (%s) — falling back to Chromium", self.service_name, exc)
        except ImportError:
            logger.warning(
                "%s: playwright not installed — cannot capture cookies via CDP",
                self.service_name,
            )
        except Exception as exc:
            logger.warning("%s: CDP cookie capture failed: %s — falling back to Chromium", self.service_name, exc)

        return None

    def _capture_via_playwright(self) -> dict | None:
        """Launch Playwright's bundled Chromium to capture cookies after SSO login."""
        login_url = self._config.login_url
        if not login_url:
            logger.warning("%s: no login_url configured for browser capture", self.service_name)
            return None

        try:
            from playwright.sync_api import sync_playwright

            logger.info(
                "%s: opening headed Playwright Chromium (CDP unavailable)...",
                self.service_name,
            )
            print(
                f"[haal-platform auth] {self.service_name}: opening a visible Chromium window "
                "for SSO (CDP Chrome was unavailable).",
                flush=True,
            )

            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=False,
                    args=["--start-maximized", "--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(no_viewport=True)
                page = context.new_page()
                page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                )
                page.goto(login_url, wait_until="commit")

                logger.info(
                    "%s: waiting for login to complete (up to 3 minutes)...",
                    self.service_name,
                )

                self._wait_for_login(page, context)
                cred = self._cookies_from_context(context, source="playwright")

                context.close()
                browser.close()
                return cred

        except ImportError:
            logger.warning(
                "%s: playwright not installed — cannot capture cookies via browser",
                self.service_name,
            )
        except Exception as exc:
            logger.error("%s: browser cookie capture failed: %s", self.service_name, exc)

        return None

    def _wait_for_login(self, page: Any, context: Any) -> None:
        """Wait for the SSO login to complete using the configured wait mode."""
        wait_mode = self._config.login_wait_mode or "url"
        timeout_ms = 180_000  # 3 minutes

        if wait_mode == "url" and self._config.login_url:
            try:
                page.wait_for_url(f"**{self._config.login_url}**", timeout=timeout_ms)
                page.wait_for_load_state("networkidle", timeout=20_000)
            except Exception:
                logger.debug("%s: URL wait timed out, capturing available cookies", self.service_name)

        elif wait_mode == "dom" and self._config.login_dom_selectors:
            for selector in self._config.login_dom_selectors:
                try:
                    page.wait_for_selector(selector, timeout=timeout_ms)
                    logger.debug("%s: DOM element detected: %s", self.service_name, selector)
                    page.wait_for_timeout(5_000)  # Stabilize
                    return
                except Exception:
                    continue
            logger.debug("%s: DOM wait timed out", self.service_name)

        else:
            # Default: wait for network idle
            try:
                page.wait_for_load_state("networkidle", timeout=timeout_ms)
            except Exception:
                logger.debug("%s: network idle wait timed out", self.service_name)
