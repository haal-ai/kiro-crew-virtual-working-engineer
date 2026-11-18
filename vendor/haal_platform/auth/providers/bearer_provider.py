"""Bearer token auth provider for Teams, Bitbucket, and similar services.

Implements the ``AuthProvider`` protocol for services that authenticate
via ``Authorization: Bearer <token>`` headers.  Supports the 3-step
fallback: saved file → Chrome cookies → Playwright browser.

Requirements: 17.5, 17.7
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import requests

from haal_platform.auth.config import AuthServiceConfig, require_tenant_id, TEAMS_WEB_CLIENT_ID

logger = logging.getLogger(__name__)

_WINDOWS_CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"

_SSO_SESSION_FILE = "microsoft_sso_session.json"
_SSO_DOMAINS = ["login.microsoftonline.com", "login.live.com", "login.windows.net"]
_GRAPH_ME_URL = "https://graph.microsoft.com/v1.0/me"

# Teams Web Client client_id (from config — has permissions for all M365 services)
_TEAMS_CLIENT_ID = TEAMS_WEB_CLIENT_ID

# Module-level state for auth cooldown (prevents rapid re-auth loops)
_last_auth_time: dict[str, datetime] = {}
_auth_cooldown: dict[str, int] = {}


def _preferred_token_key(service_name: str) -> str:
    # Always prefer the graph token — TeamsMonitor and other consumers
    # call Graph API endpoints which require the graph.microsoft.com token.
    return "graph"


def _token_domains_for_service(
    service_name: str,
    configured_domains: dict[str, str] | None,
) -> dict[str, str]:
    domains = dict(configured_domains or {})
    if service_name == "teams":
        domains.setdefault("graph", "graph.microsoft.com")
        domains.setdefault("teams", "teams.microsoft.com")
        domains.setdefault("teams_live", "teams.live.com")
    return domains


def _test_graph_token(token: str) -> bool:
    """Return True if the token is valid against Graph /me."""
    try:
        r = requests.get(
            _GRAPH_ME_URL,
            headers={"Authorization": f"Bearer {token}"},
            timeout=15,
        )
        return r.status_code == 200
    except Exception:
        return False


def _decode_jwt_expiration(token: str) -> int:
    """Extract expiration timestamp from a JWT access token.
    
    Returns Unix timestamp (seconds since epoch), or 0 if decoding fails.
    """
    try:
        # JWT has 3 parts: header.payload.signature
        parts = token.split(".")
        if len(parts) != 3:
            return 0
        
        # Decode payload (base64url)
        payload = parts[1]
        # Add padding if needed
        padding = 4 - len(payload) % 4
        if padding:
            payload += "=" * padding
        
        decoded = base64.urlsafe_b64decode(payload)
        claims = json.loads(decoded)
        return claims.get("exp", 0)
    except Exception:
        return 0


def _is_jwt_expired(token: str) -> bool:
    """Quick check if a JWT is expired without an HTTP call.
    
    Returns True if the token is expired or cannot be decoded.
    """
    exp = _decode_jwt_expiration(token)
    if not exp:
        return True  # Can't decode — assume expired
    return time.time() >= exp


class BearerProvider:
    """Bearer token auth provider.

    Manages bearer tokens for services like Microsoft Teams (Graph API)
    and Bitbucket.  The provider follows this fallback to obtain valid tokens:

    1. Load from a saved JSON file on disk.
    2. Extract from Chrome's cookie/token database.
    3. Fast Azure AD direct acquisition (SSO cookies + ``prompt=none``).
    4. Interactive capture: real Chrome via CDP (corporate SSO / Touch ID),
       then Playwright Chromium as fallback.  Network ``Authorization``
       headers are intercepted.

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

    @property
    def _browser_profile_dir(self) -> Path:
        """Persistent browser profile directory for caching Teams JS bundles."""
        return self._storage_dir / "browser_profile"

    @property
    def _cdp_profile_dir(self) -> Path:
        """Dedicated Chrome profile for CDP interactive SSO (not the user profile)."""
        return self._storage_dir / "chrome_cdp_profile"

    # ── AuthProvider protocol ─────────────────────────────────────────────

    def ensure_resource_credential(self, credential: dict, domain: str,
                                   required_scopes=()) -> dict:
        """Preserve other credentials while filling/renewing a specific resource."""
        from haal_platform.auth.microsoft_resources import RESOURCES, acquire_resource_token, token_usable

        if self.service_name not in self._TEAMS_CLIENT_SERVICES or domain not in RESOURCES:
            return credential
        tokens = dict(credential.get("tokens") or {})
        if not tokens.get(domain) and token_usable(credential.get("token"), RESOURCES[domain], required_scopes):
            return {**credential, "tokens": {**tokens, domain: credential["token"]}}
        if token_usable(tokens.get(domain), RESOURCES[domain], required_scopes):
            return credential
        tokens[domain] = acquire_resource_token(domain, self._storage_dir, self._config.login_url, required_scopes)
        # Do not replace a valid One Outlook Graph token when adding an Exchange
        # token: its chat/meeting scopes may differ from Teams-issued Graph scopes.
        updated = {**credential, "tokens": tokens}
        if domain == "graph":
            updated["token"] = tokens[domain]
            from haal_platform.auth.microsoft_resources import token_claims
            exp = token_claims(tokens[domain]).get("exp")
            if exp:
                updated["expires_at"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(exp))
        return updated

    def get_credential(self) -> dict:
        """Return the current bearer token credential.

        Tries the 3-step fallback: saved file → Chrome cookies → Playwright.
        
        Implements exponential backoff to prevent rapid re-auth loops when
        tokens expire or probes fail transiently.

        Returns:
            ``{"token": "<bearer_token>", "retrieved_at": "<iso>"}``

        Raises:
            RuntimeError: If no valid token could be obtained.
        """
        # Check auth cooldown (prevent rapid re-auth loops)
        last_auth = _last_auth_time.get(self.service_name)
        cooldown = _auth_cooldown.get(self.service_name, 300)  # Default 5 minutes
        if last_auth:
            time_since_auth = (datetime.now() - last_auth).total_seconds()
            if time_since_auth < cooldown:
                logger.debug(
                    "%s: in auth cooldown (%d seconds remaining), using cached token",
                    self.service_name,
                    int(cooldown - time_since_auth)
                )
                # Try to use cached token even if probe might fail
                cached = self._load_saved()
                if cached:
                    return cached
        
        # Step 1: saved file
        cred = self._load_saved()
        if cred and self.probe_validity(cred):
            logger.debug("%s: saved token is valid", self.service_name)
            # Reset cooldown on successful cached use
            _auth_cooldown[self.service_name] = 300
            return cred

        require_tenant_id()  # Do not alter saved credentials when deployment configuration is missing.

        # Step 2: Chrome cookies (bearer tokens captured from Chrome storage)
        cred = self._load_from_chrome()
        if cred and self.probe_validity(cred):
            logger.info("%s: token from Chrome is valid", self.service_name)
            self._save(cred)
            _auth_cooldown[self.service_name] = 300  # Reset cooldown
            return cred

        # Step 2b: Fast Azure AD direct token acquisition (Teams only, ~3 seconds)
        cred = self._try_fast_token_acquisition()
        if cred and self.probe_validity(cred):
            logger.info("%s: token via fast Azure AD direct", self.service_name)
            self._save(cred)
            _last_auth_time[self.service_name] = datetime.now()
            _auth_cooldown[self.service_name] = 300
            return cred

        # Step 3: Interactive browser login (CDP Chrome → Playwright Chromium)
        cred = self._capture_via_playwright()
        if cred and self.probe_validity(cred):
            logger.info("%s: token captured via browser (%s)", self.service_name, cred.get("source"))
            self._save(cred)
            # Update last auth time and increase cooldown
            _last_auth_time[self.service_name] = datetime.now()
            _auth_cooldown[self.service_name] = min(cooldown * 2, 3600)  # Exponential backoff, max 1 hour
            return cred

        raise RuntimeError(
            f"Could not obtain a valid bearer token for '{self.service_name}'. "
            "All fallback methods exhausted."
        )

    def probe_validity(self, credential: dict) -> bool:
        """Test if the bearer token is still valid via an HTTP GET probe.

        Uses the ``validity_probe`` URL from the service configuration.
        Returns True if the probe endpoint returns HTTP 200.
        
        Implements grace period logic to prevent rapid re-auth on transient failures.
        """
        token = self._get_probe_token_from_credential(credential)
        if not token:
            return False

        # Check expiration time first (if available)
        expires_at = credential.get("expires_at")
        if expires_at:
            try:
                exp_time = datetime.fromisoformat(expires_at)
                # expires_at is stored in UTC (via time.gmtime); compare with UTC now
                now = datetime.utcnow()
                
                # Token is expired
                if now >= exp_time:
                    logger.debug("%s: token expired at %s (now: %s)", self.service_name, expires_at, now.isoformat())
                    return False
                
                # Token expiring within 1 minute - consider it invalid to force refresh
                if now >= exp_time - timedelta(minutes=1):
                    logger.debug("%s: token expiring soon (%s), will refresh", self.service_name, expires_at)
                    return False
            except Exception:
                logger.debug("%s: failed to parse expires_at %s", self.service_name, expires_at)

        probe_url = self._config.validity_probe
        if not probe_url:
            # No probe configured — assume valid
            logger.debug("%s: no validity probe configured, assuming valid", self.service_name)
            return True

        if " " in probe_url:
            _, probe_url = probe_url.split(" ", 1)

        try:
            resp = requests.get(
                probe_url,
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            if resp.status_code == 200:
                return True
            elif resp.status_code == 401:
                logger.debug("%s: token rejected by server (401)", self.service_name)
                return False
            else:
                # Non-401 errors (500, 503, etc.) might be transient
                logger.debug("%s: probe returned %s, assuming valid (transient)", self.service_name, resp.status_code)
                return True
        except requests.Timeout:
            logger.debug("%s: probe timed out, assuming valid (transient network issue)", self.service_name)
            return True  # Don't re-auth on timeout
        except requests.RequestException as exc:
            logger.debug("%s: probe failed: %s, assuming valid (transient network issue)", self.service_name, exc)
            return True  # Don't re-auth on network errors

    def refresh(self) -> dict:
        """Force-refresh the bearer token.

        Invalidates the saved file and re-runs capture. Interactive refresh
        skips silent headless renewal (that path hung users with no window).
        """
        require_tenant_id()
        self._delete_saved()

        # Try Chrome DB first (fast, no browser)
        cred = self._load_from_chrome()
        if cred and self.probe_validity(cred):
            self._save(cred)
            return cred

        # Force visible interactive capture (CDP / headed Chromium)
        cred = self._capture_via_playwright(_force_interactive=True)
        if cred and self.probe_validity(cred):
            self._save(cred)
            return cred

        raise RuntimeError(
            f"Could not refresh bearer token for '{self.service_name}'."
        )

    # ── Internal helpers ──────────────────────────────────────────────────

    @property
    def _token_file(self) -> Path:
        return self._storage_dir / f"{self.service_name}_bearer.json"

    def _load_saved(self) -> dict | None:
        """Load token from the saved JSON file."""
        path = self._token_file
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and self._get_token_from_credential(data):
                return data
        except Exception as exc:
            logger.debug("%s: failed to load saved token: %s", self.service_name, exc)
        return None

    def _save(self, credential: dict) -> None:
        """Persist the token to disk with expiration time."""
        credential.setdefault("retrieved_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
        
        # Add expiration time by decoding the JWT
        token = credential.get("token")
        if token:
            exp = _decode_jwt_expiration(token)
            if exp:
                credential["expires_at"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(exp))
        
        self._token_file.write_text(
            json.dumps(credential, indent=2), encoding="utf-8"
        )

    def _delete_saved(self) -> None:
        """Remove the saved token file."""
        self._token_file.unlink(missing_ok=True)

    def _load_from_chrome(self) -> dict | None:
        """Attempt to extract a bearer token from Chrome's storage.

        For bearer services, Chrome doesn't store tokens in the cookie DB
        in a directly usable way.  This is a best-effort attempt that
        returns None if Chrome extraction is not feasible for bearer tokens.
        """
        # Bearer tokens are typically not stored in Chrome's cookie DB.
        # They live in session/local storage which requires a browser context.
        # This step is a placeholder — the real extraction happens via Playwright.
        token_domains = _token_domains_for_service(
            self.service_name,
            self._config.token_domains,
        )
        if not token_domains:
            return None

        # Try reading cookies from Chrome that might contain auth tokens
        try:
            from haal_platform.auth.chrome_cookies import read_chrome_cookies

            domains = list(token_domains.values()) if isinstance(token_domains, dict) else []
            if not domains:
                return None

            cookies = read_chrome_cookies(domains)
            # Look for common bearer token cookie names
            for name in ("access_token", "token", "auth_token", "bearer_token"):
                if name in cookies:
                    return {"token": cookies[name], "source": "chrome"}
        except Exception as exc:
            logger.debug("%s: Chrome token extraction failed: %s", self.service_name, exc)

        return None

    # ── SSO session persistence ─────────────────────────────────────────

    @property
    def _sso_session_file(self) -> Path:
        return self._storage_dir / _SSO_SESSION_FILE

    def _save_sso_session(self, context: Any) -> int:
        """Save Microsoft SSO cookies from the browser context for silent renewal."""
        try:
            all_cookies = context.cookies()
        except Exception:
            return 0
        sso_cookies = [
            c for c in all_cookies
            if any(domain in c.get("domain", "") for domain in _SSO_DOMAINS)
        ]
        if not sso_cookies:
            return 0
        self._sso_session_file.write_text(json.dumps({
            "cookies": sso_cookies,
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }, indent=2), encoding="utf-8")
        return len(sso_cookies)

    def _load_sso_session(self) -> list:
        """Load saved SSO session cookies. Returns empty list if none/expired."""
        if not self._sso_session_file.exists():
            return []
        try:
            data = json.loads(self._sso_session_file.read_text(encoding="utf-8"))
            from datetime import datetime
            saved_at = data.get("saved_at", "")
            if saved_at:
                age_days = (datetime.now() - datetime.fromisoformat(saved_at)).days
                if age_days > 90:
                    logger.info("%s: SSO session expired (>90 days)", self.service_name)
                    self._sso_session_file.unlink(missing_ok=True)
                    return []
            return data.get("cookies", [])
        except Exception:
            return []

    # ── Fast Azure AD direct token acquisition ──────────────────────────────

    # Map token keys to Azure AD resource URIs.
    # Each resource produces a token scoped to that audience.
    _TEAMS_RESOURCES = {
        "graph": "https://graph.microsoft.com",
        "teams": "https://api.spaces.skype.com",
        "csa": "https://api.spaces.skype.com",
        "chatsvc": "https://api.spaces.skype.com",
        "mt": "https://api.spaces.skype.com",
    }

    # Services that use the Teams Web client_id (which has permissions for
    # Graph, Outlook, Calendar, OneDrive, Contacts, SharePoint, etc.)
    _TEAMS_CLIENT_SERVICES = {"teams", "outlook", "onedrive", "calendar", "sharepoint", "contacts"}

    def _try_fast_token_acquisition(self) -> dict | None:
        """Try to get tokens directly from Azure AD using SSO cookies.
        
        Instead of loading the heavy Teams SPA (60+ seconds), navigate directly
        to the Azure AD authorize endpoint with prompt=none. With valid SSO
        cookies, Azure AD returns a token in 2-3 seconds per resource.
        
        Works for Teams, Outlook, OneDrive, and Calendar — all use the same
        Teams Web client_id which has the necessary Graph API permissions.
        
        Returns a credential dict or None if fast acquisition fails.
        """
        sso_cookies = self._load_sso_session()
        if not sso_cookies:
            return None
        
        # Only try this for services that use the Teams client_id
        if self.service_name not in self._TEAMS_CLIENT_SERVICES:
            return None
        
        tenant_id = require_tenant_id()
        
        # Determine which resources to request based on the service
        if self.service_name == "teams":
            resources_to_try = [
                ("graph", "https://graph.microsoft.com"),
                ("teams", "https://api.spaces.skype.com"),
            ]
        else:
            # For Outlook, OneDrive, Calendar — just need Graph
            resources_to_try = [
                ("graph", "https://graph.microsoft.com"),
            ]
        
        try:
            from playwright.sync_api import sync_playwright
            from urllib.parse import unquote
            
            logger.info("%s: trying fast Azure AD direct token acquisition...", self.service_name)
            
            with sync_playwright() as p:
                launch_kwargs: dict[str, Any] = {
                    "headless": True,
                    "args": ["--disable-blink-features=AutomationControlled"],
                }
                if os.path.exists(_WINDOWS_CHROME_PATH):
                    launch_kwargs["executable_path"] = _WINDOWS_CHROME_PATH
                
                browser = p.chromium.launch(**launch_kwargs)
                context = browser.new_context()
                
                # Load SSO cookies
                try:
                    context.add_cookies(sso_cookies)
                except Exception as exc:
                    logger.debug("%s: SSO cookie load warning: %s", self.service_name, exc)
                
                page = context.new_page()
                
                captured_tokens: dict[str, str] = {}
                
                for key, resource in resources_to_try:
                    if key in captured_tokens:
                        continue
                    
                    authorize_url = (
                        f"https://login.microsoftonline.com/{tenant_id}/oauth2/authorize"
                        f"?client_id={_TEAMS_CLIENT_ID}"
                        f"&response_type=token"
                        f"&resource={resource}"
                        f"&prompt=none"
                        f"&redirect_uri=https://teams.microsoft.com/"
                    )
                    
                    try:
                        page.goto(authorize_url, wait_until="domcontentloaded", timeout=15000)
                    except Exception:
                        pass  # Redirect might cause a timeout, that's OK
                    
                    final_url = page.url
                    logger.debug("%s: Azure AD redirect for %s: %s", self.service_name, key, final_url[:100])
                    
                    # Parse the token from the URL fragment
                    token = None
                    if "#" in final_url:
                        fragment = final_url.split("#", 1)[1]
                        params = dict(param.split("=", 1) for param in fragment.split("&") if "=" in param)
                        token = params.get("access_token")
                        if token:
                            token = unquote(token)
                    
                    if token and not _is_jwt_expired(token):
                        captured_tokens[key] = token
                        logger.info("%s: acquired %s token via Azure AD direct", self.service_name, key)
                    else:
                        # Check for error
                        if "error=" in final_url:
                            error_params = {}
                            if "#" in final_url:
                                fragment = final_url.split("#", 1)[1]
                                error_params = dict(param.split("=", 1) for param in fragment.split("&") if "=" in param)
                            elif "?" in final_url:
                                query = final_url.split("?", 1)[1]
                                error_params = dict(param.split("=", 1) for param in query.split("&") if "=" in param)
                            error = error_params.get("error", "unknown")
                            logger.debug("%s: fast acquisition error for %s: %s", self.service_name, key, error)
                
                context.close()
                browser.close()
                
                if "graph" in captured_tokens:
                    # Copy the teams token to csa/chatsvc/mt (same resource)
                    teams_tok = captured_tokens.get("teams")
                    if teams_tok:
                        for k in ("csa", "chatsvc", "mt"):
                            captured_tokens.setdefault(k, teams_tok)
                    
                    # Extract expiration from the Graph JWT so the
                    # CentralAuthenticator can cache without probing.
                    graph_token = captured_tokens["graph"]
                    exp = _decode_jwt_expiration(graph_token)
                    expires_at = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(exp)) if exp else None
                    
                    logger.info(
                        "%s: fast Azure AD token acquisition succeeded (tokens: %s)",
                        self.service_name,
                        list(captured_tokens.keys()),
                    )
                    result = {
                        "token": graph_token,
                        "tokens": captured_tokens,
                        "source": "azure_ad_direct",
                        "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    }
                    if expires_at:
                        result["expires_at"] = expires_at
                    return result
                
                logger.info("%s: fast acquisition failed, falling back to full page load", self.service_name)
                return None
                
        except ImportError:
            return None
        except Exception as exc:
            logger.debug("%s: fast token acquisition exception: %s", self.service_name, exc)
            return None

    # ── Playwright / CDP token capture ─────────────────────────────────────

    def _make_token_request_handler(
        self,
        captured: dict[str, str],
        token_domains: dict[str, str],
    ) -> Any:
        """Return a Playwright request listener that fills ``captured``."""
        # Teams serves multiple distinct bearer tokens from the same hostname
        # (teams.microsoft.com) differentiated only by URL path.  Match these
        # by path prefix first so they don't all collapse into the "teams" key.
        teams_path_keys: dict[str, str] = {
            "/api/chatsvc/": "chatsvc",
            "/api/csa/": "csa",
            "/api/mt/": "mt",
        }

        def on_request(request: Any) -> None:
            auth_header = request.headers.get("authorization", "")
            if not auth_header.startswith("Bearer "):
                return
            tok = auth_header[7:]
            url = request.url
            if "teams.microsoft.com" in url:
                for path_prefix, key in teams_path_keys.items():
                    if path_prefix in url and key not in captured:
                        captured[key] = tok
                        return
            for key, domain in token_domains.items():
                if domain in url and key not in captured:
                    captured[key] = tok

        return on_request

    def _wait_for_graph_token(
        self,
        page: Any,
        captured: dict[str, str],
        *,
        silent_renewal: bool,
        max_wait_s: int | None = None,
    ) -> bool:
        """Poll until a Graph token is captured and validated."""
        if max_wait_s is None:
            # Silent headless must fail fast so we can open a visible Chrome.
            max_wait_s = 20 if silent_renewal else 180
        logger.info(
            "%s: waiting for token capture (up to %d seconds%s)...",
            self.service_name,
            max_wait_s,
            ", silent/headless" if silent_renewal else ", interactive",
        )
        graph_validated = False
        http_validated = False
        for _ in range(max_wait_s):
            if "graph" in captured:
                if _is_jwt_expired(captured["graph"]):
                    logger.debug(
                        "%s: graph token JWT is expired, waiting for refresh...",
                        self.service_name,
                    )
                elif not http_validated:
                    if _test_graph_token(captured["graph"]):
                        logger.info("%s: graph token captured and validated", self.service_name)
                        graph_validated = True
                        http_validated = True
                        break
                    logger.debug(
                        "%s: graph token rejected by Graph API, waiting for refresh...",
                        self.service_name,
                    )
                    http_validated = True
            page.wait_for_timeout(1_000)

        if graph_validated:
            return True

        if "graph" not in captured:
            if silent_renewal:
                logger.info(
                    "%s: silent renewal failed — SSO session may have expired",
                    self.service_name,
                )
            else:
                logger.info("%s: trying browser storage fallback...", self.service_name)
                storage_token = self._extract_token_from_browser_storage(page)
                if storage_token and _test_graph_token(storage_token):
                    captured["graph"] = storage_token
                    logger.info("%s: found valid token in browser storage", self.service_name)
                    return True
        return False

    def _capture_via_cdp(
        self,
        login_url: str,
        token_domains: dict[str, str],
    ) -> dict | None:
        """Interactive token capture via real Chrome + CDP (Touch ID / WebAuthn)."""
        try:
            from haal_platform.auth.cdp_chrome import CdpChromeError, launch_cdp_chrome
        except ImportError:
            return None

        captured: dict[str, str] = {}
        on_request = self._make_token_request_handler(captured, token_domains)

        try:
            logger.info("%s: opening real Chrome via CDP for token capture...", self.service_name)
            logger.info(
                "%s: complete SSO / Touch ID if prompted — tokens are captured automatically.",
                self.service_name,
            )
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
                # CDP may already have navigated via the Chrome launch URL.
                # Re-goto ensures request listeners see subsequent API traffic.
                session.page.on("request", on_request)
                try:
                    session.page.goto(login_url, wait_until="commit", timeout=60_000)
                except Exception as exc:
                    logger.debug("%s: CDP goto warning: %s", self.service_name, exc)

                self._wait_for_graph_token(
                    session.page,
                    captured,
                    silent_renewal=False,
                    max_wait_s=180,
                )

                if captured:
                    n = self._save_sso_session(session.context)
                    if n:
                        logger.info(
                            "%s: saved %d SSO session cookies for silent future renewals",
                            self.service_name,
                            n,
                        )

            if not captured:
                return None

            token = self._select_token(captured)
            return {
                "token": token,
                "tokens": captured,
                "source": "cdp_chrome",
            }
        except CdpChromeError as exc:
            logger.info(
                "%s: CDP Chrome unavailable (%s) — falling back to Chromium",
                self.service_name,
                exc,
            )
        except ImportError:
            logger.warning(
                "%s: playwright not installed — cannot capture tokens via CDP",
                self.service_name,
            )
        except Exception as exc:
            logger.warning(
                "%s: CDP token capture failed: %s — falling back to Chromium",
                self.service_name,
                exc,
            )
        return None

    def _capture_via_playwright(
        self,
        _silent_retry: bool = False,
        _force_interactive: bool = False,
    ) -> dict | None:
        """Capture bearer tokens from network requests.

        1. Unless ``_force_interactive``, try short silent renewal (headless).
        2. Interactive: real Chrome via CDP (attach existing or launch visible).
        3. Last resort: **headed** Playwright Chromium (never headless interactive).
        """
        login_url = self._config.login_url
        if not login_url:
            logger.warning("%s: no login_url configured for browser capture", self.service_name)
            return None

        token_domains = _token_domains_for_service(
            self.service_name,
            self._config.token_domains,
        )
        if not token_domains:
            logger.warning("%s: no token_domains configured", self.service_name)
            return None

        sso_cookies = self._load_sso_session()
        silent_renewal = bool(sso_cookies) and not _silent_retry and not _force_interactive

        # Interactive path: prefer real Chrome CDP before bundled Chromium.
        if not silent_renewal:
            cdp_cred = self._capture_via_cdp(login_url, token_domains)
            if cdp_cred:
                return cdp_cred

        captured: dict[str, str] = {}
        on_request = self._make_token_request_handler(captured, token_domains)

        try:
            from playwright.sync_api import sync_playwright

            if silent_renewal:
                logger.info(
                    "%s: attempting silent token renewal (max ~20s, headless)...",
                    self.service_name,
                )
            else:
                # Never use headless for interactive login — users see no window.
                logger.info(
                    "%s: opening headed Playwright Chromium (CDP unavailable)...",
                    self.service_name,
                )
                logger.info(
                    "%s: a browser window should appear — complete SSO there.",
                    self.service_name,
                )
                print(
                    f"[haal-platform auth] {self.service_name}: opening a visible Chromium window "
                    "for SSO (CDP Chrome was unavailable).",
                    flush=True,
                )

            with sync_playwright() as p:
                launch_kwargs: dict[str, Any] = {
                    "headless": bool(silent_renewal),
                    "args": [
                        "--start-maximized",
                        "--disable-blink-features=AutomationControlled",
                    ],
                }
                if os.path.exists(_WINDOWS_CHROME_PATH):
                    launch_kwargs["executable_path"] = _WINDOWS_CHROME_PATH

                if silent_renewal:
                    self._browser_profile_dir.mkdir(parents=True, exist_ok=True)
                    context = p.chromium.launch_persistent_context(
                        user_data_dir=str(self._browser_profile_dir),
                        **launch_kwargs,
                    )
                    browser = None
                else:
                    browser = p.chromium.launch(**launch_kwargs)
                    context = browser.new_context(no_viewport=True)

                if sso_cookies and silent_renewal:
                    try:
                        context.add_cookies(sso_cookies)
                        logger.info("%s: loaded %d SSO session cookies", self.service_name, len(sso_cookies))
                    except Exception as exc:
                        logger.debug("%s: SSO cookie load warning: %s", self.service_name, exc)

                page = context.new_page()
                page.add_init_script(
                    "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"
                )
                page.on("request", on_request)
                page.goto(login_url, wait_until="commit")

                self._wait_for_graph_token(page, captured, silent_renewal=silent_renewal)

                if not silent_renewal and captured:
                    n = self._save_sso_session(context)
                    if n:
                        logger.info(
                            "%s: saved %d SSO session cookies for silent future renewals",
                            self.service_name,
                            n,
                        )

                context.close()
                if browser:
                    browser.close()

        except ImportError:
            logger.warning(
                "%s: playwright not installed — cannot capture tokens via browser",
                self.service_name,
            )
            return None
        except Exception as exc:
            logger.error("%s: browser token capture failed: %s", self.service_name, exc)
            return None

        if not captured:
            if silent_renewal:
                logger.info(
                    "%s: silent renewal failed quickly — switching to interactive CDP/Chrome...",
                    self.service_name,
                )
                return self._capture_via_playwright(_force_interactive=True)
            return None

        token = self._select_token(captured)
        return {
            "token": token,
            "tokens": captured,
            "source": "playwright_silent" if silent_renewal else "playwright",
        }

    def _extract_token_from_browser_storage(self, page: Any) -> str | None:
        """Extract a bearer token from browser sessionStorage/localStorage."""
        try:
            raw = page.evaluate(
                """() => {
                for (let i = 0; i < sessionStorage.length; i++) {
                    const val = sessionStorage.getItem(sessionStorage.key(i));
                    if (val && val.includes('eyJ') && val.length > 100) return val;
                }
                for (let i = 0; i < localStorage.length; i++) {
                    const key = localStorage.key(i);
                    if (key.includes('accessToken') || key.includes('token')) {
                        const val = localStorage.getItem(key);
                        if (val && val.length > 100) return val;
                    }
                }
                return null;
            }"""
            )
        except Exception as exc:
            logger.debug("%s: browser storage extraction failed: %s", self.service_name, exc)
            return None

        if not raw:
            return None

        try:
            parsed = json.loads(raw)
            raw = (
                parsed.get("secret")
                or parsed.get("accessToken")
                or raw
            )
        except (json.JSONDecodeError, AttributeError):
            pass

        if isinstance(raw, str) and raw.startswith("eyJ") and len(raw) > 100:
            return raw
        return None

    def _get_token_from_credential(self, credential: dict) -> str | None:
        # Prefer the tokens dict — it has labeled keys so we can pick
        # the right one.  The raw "token" key may be stale from a
        # previous save with a different preference.
        tokens = credential.get("tokens")
        if isinstance(tokens, dict):
            selected = self._select_token(tokens)
            if selected:
                return selected
        token = credential.get("token")
        if token:
            return token
        return None

    def _get_probe_token_from_credential(self, credential: dict) -> str | None:
        tokens = credential.get("tokens")
        if isinstance(tokens, dict) and tokens.get("graph"):
            return tokens["graph"]
        return self._get_token_from_credential(credential)

    def _select_token(self, tokens: dict[str, str]) -> str | None:
        preferred_key = _preferred_token_key(self.service_name)
        return tokens.get(preferred_key) or tokens.get("graph") or next(
            iter(tokens.values()),
            None,
        )
