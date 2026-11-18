"""Silent Microsoft renewal, with visible Chrome reserved for sign-in."""
from __future__ import annotations

import time
from datetime import datetime, timezone
from urllib.parse import urlencode, urlsplit

SILENT_TIMEOUT_MS = 20_000
SIGN_IN_TIMEOUT_MS = 120_000
MICROSOFT_SERVICES = {"teams", "outlook", "calendar", "onedrive", "contacts", "sharepoint"}
INTERACTION_ERRORS = {"interaction_required", "login_required", "account_selection_required"}


class BackgroundAuthError(RuntimeError):
    """Renewal failed without establishing that a visible sign-in is needed."""


class SignInRequired(BackgroundAuthError):
    """Microsoft explicitly requires user interaction."""


def _resources():
    from haal_platform.auth import microsoft_resources
    return microsoft_resources


def _playwright():
    from playwright.sync_api import sync_playwright
    return sync_playwright()


def _existing(credential: dict, domain: str, scopes=()) -> str | None:
    tools = _resources()
    resource = tools.RESOURCES.get(domain)
    if not resource:
        raise BackgroundAuthError("Unsupported Microsoft authentication resource")
    tokens = credential.get("tokens") or {}
    token = tokens.get(domain) if isinstance(tokens, dict) else None
    if tools.token_usable(token, resource, scopes):
        return token
    token = credential.get("token")
    return token if tools.token_usable(token, resource, scopes) else None


def _authorize_url(domain: str, credential: dict, interactive: bool) -> str:
    from haal_platform.auth.config import require_tenant_id, TEAMS_WEB_CLIENT_ID
    tools = _resources()
    values = {"client_id": TEAMS_WEB_CLIENT_ID, "response_type": "token", "resource": tools.RESOURCES[domain],
              "redirect_uri": "https://teams.microsoft.com/"}
    if not interactive:
        values["prompt"] = "none"
    return f"https://login.microsoftonline.com/{require_tenant_id()}/oauth2/authorize?" + urlencode(values)


def _acquire(provider, domain: str, scopes, credential: dict, *, interactive: bool,
             rejected_token: str | None = None) -> str:
    from haal_platform.auth.config import require_tenant_id
    require_tenant_id()  # No browser or credential mutation before explicit deployment configuration.
    tools = _resources()
    deadline = time.monotonic() + (SIGN_IN_TIMEOUT_MS if interactive else SILENT_TIMEOUT_MS) / 1000
    started = time.monotonic()
    # Outlook's own page issues its Graph credential using its registered
    # client and redirects. Do not replace it with a Teams-client Graph token.
    service_page = domain == "graph" and provider.service_name in {"outlook", "calendar", "onedrive", "contacts"}
    context = None

    def remaining() -> int:
        milliseconds = int((deadline - time.monotonic()) * 1000)
        if milliseconds <= 0:
            raise BackgroundAuthError("Microsoft sign-in was not completed" if interactive else
                                      "Background Microsoft renewal timed out; try again shortly")
        return milliseconds

    try:
        with _playwright() as playwright:
            try:
                # Use the platform's dedicated profile, never an existing user
                # window or tab. Headless Chrome cannot change desktop focus.
                context = playwright.chromium.launch_persistent_context(
                    user_data_dir=str(provider._cdp_profile_dir), channel="chrome",
                    headless=not interactive, timeout=min(10_000, remaining()),
                    args=["--no-first-run", "--no-default-browser-check"])
                if not interactive:
                    cookies = provider._load_sso_session()
                    if cookies:
                        context.add_cookies(cookies)
                page = context.new_page()
                outcome = {}
                captured = {}
                login_seen = None

                def inspect(frame):
                    if frame == page.main_frame:
                        outcome.update(tools.oauth_result(frame.url))

                page.on("framenavigated", inspect)
                if service_page:
                    def inspect_response(response):
                        parsed = urlsplit(response.url)
                        if parsed.scheme != "https" or parsed.hostname != "login.microsoftonline.com" or "/oauth2/" not in parsed.path:
                            return
                        try:
                            value = response.json()
                            if isinstance(value, dict) and value.get("error") in INTERACTION_ERRORS | {"consent_required"}:
                                outcome["error"] = value["error"]
                        except Exception:
                            pass

                    page.on("response", inspect_response)
                    incoming = {}
                    capture = provider._make_token_request_handler(incoming, provider._config.token_domains)

                    def inspect_request(request):
                        incoming.clear()
                        capture(request)
                        token = incoming.get(domain)
                        if token != rejected_token and tools.token_usable(token, tools.RESOURCES[domain], scopes):
                            captured[domain] = token

                    page.on("request", inspect_request)
                if interactive:
                    print("[VWE] Microsoft requires your sign-in. Complete it in the Chrome window.", flush=True)
                    page.bring_to_front()
                try:
                    target = provider._config.login_url if service_page else _authorize_url(domain, credential, interactive)
                    page.goto(target, wait_until="commit", timeout=remaining())
                except Exception:
                    # Redirect navigation may abort after the result arrived.
                    # The shared deadline still bounds waiting for that result.
                    pass
                while True:
                    outcome.update(tools.oauth_result(page.url))
                    token = captured.get(domain) if service_page else outcome.get("token")
                    if token != rejected_token and tools.token_usable(token, tools.RESOURCES[domain], scopes):
                        provider._save_sso_session(context)
                        return token
                    if outcome:
                        break
                    if service_page and not interactive:
                        host = (urlsplit(page.url).hostname or "").lower()
                        at_login = host in {"login.microsoftonline.com", "login.live.com", "login.windows.net"}
                        challenge = page.locator('input[name="loginfmt"], input[type="password"], input[name="otc"], #idDiv_SAOTCS_Proofs, #idDiv_SAOTCAS_Title')
                        if at_login and challenge.first.is_visible():
                            login_seen = login_seen or time.monotonic()
                            if time.monotonic() - login_seen >= 2 and time.monotonic() - started >= 5:
                                raise SignInRequired("Microsoft requires you to sign in")
                        else:
                            login_seen = None
                    page.wait_for_timeout(min(200, remaining()))
                error = outcome.get("error")
                if error in INTERACTION_ERRORS:
                    raise SignInRequired("Microsoft requires you to sign in")
                if error == "consent_required":
                    raise BackgroundAuthError("Microsoft has not granted the required resource permission")
                raise BackgroundAuthError("Microsoft did not return a usable credential for this resource")
            finally:
                if context is not None:
                    try:
                        context.close()
                    except Exception:
                        pass
    except BackgroundAuthError:
        raise
    except Exception:
        # Browser exceptions can contain OAuth redirect URLs. Do not print them
        # or mistake a busy profile/network failure for a login requirement.
        raise BackgroundAuthError(("Microsoft sign-in was not completed" if context is not None else
                                   "Microsoft sign-in could not be opened in Chrome") if interactive else
                                  "Background Microsoft renewal is unavailable or busy; try again shortly") from None


def acquire_silently(provider, domain: str, scopes, credential: dict, *, rejected_token=None) -> str:
    return _acquire(provider, domain, scopes, credential, interactive=False, rejected_token=rejected_token)


def acquire_interactively(provider, domain: str, scopes, credential: dict, *, rejected_token=None) -> str:
    return _acquire(provider, domain, scopes, credential, interactive=True, rejected_token=rejected_token)


class MicrosoftProvider:
    """Apply the same interaction policy to cache misses, expiry and HTTP 401."""

    def __init__(self, provider, broker):
        self.provider, self.broker = provider, broker
        self.domain, self.scopes = "graph", ()
        self.failure = None
        self.interactive_failure = None
        self.rejected_token = None

    def __getattr__(self, name):
        return getattr(self.provider, name)

    def begin_request(self, domain: str, scopes=()) -> None:
        self.domain, self.scopes = domain, tuple(scopes)
        self.failure = None
        self.rejected_token = None

    def reject_current(self) -> None:
        credential = self._seed()
        self.rejected_token = (credential.get("tokens") or {}).get(self.domain) or credential.get("token")

    def _seed(self) -> dict:
        entry = self.broker._registry.get(self.service_name)
        if entry is not None and isinstance(entry.credential, dict):
            return entry.credential
        return self.provider._load_saved() or {}

    def _merge(self, credential: dict, domain: str, token: str) -> dict:
        tokens = {**(credential.get("tokens") or {}), domain: token}
        updated = {**credential, "tokens": tokens, "token": tokens.get("graph") or credential.get("token") or token}
        expiry = _resources().token_claims(token).get("exp")
        if expiry:
            updated["expires_at"] = datetime.fromtimestamp(float(expiry), timezone.utc).isoformat()
        return updated

    def _renew(self, credential: dict, domain: str, scopes) -> dict:
        try:
            options = {"rejected_token": self.rejected_token} if self.rejected_token else {}
            try:
                token = acquire_silently(self.provider, domain, scopes, credential, **options)
            except SignInRequired:
                prior = self.interactive_failure or getattr(self.broker, "_vwe_interactive_failure", None)
                if prior is not None:
                    raise prior
                try:
                    token = acquire_interactively(self.provider, domain, scopes, credential, **options)
                except Exception as exc:
                    self.interactive_failure = exc
                    self.broker._vwe_interactive_failure = exc
                    raise
            if token == self.rejected_token or not _resources().token_usable(token, _resources().RESOURCES[domain], scopes):
                raise BackgroundAuthError("Microsoft did not return a usable credential for this resource")
            updated = self._merge(credential, domain, token)
            # The legacy provider rewrites expires_at from its primary Graph
            # token. Keep the requested resource's expiry for the broker.
            self.provider._save(dict(updated))
            self.failure = None
            return updated
        except Exception as exc:
            # The broker falls back to get_credential after refresh exceptions.
            # Preserve this failure rather than repeat a failed browser attempt.
            self.failure = exc
            raise

    def get_credential(self) -> dict:
        if self.failure is not None:
            raise self.failure
        credential = self._seed()
        if _existing(credential, self.domain, self.scopes):
            return credential
        return self._renew(credential, self.domain, self.scopes)

    def refresh(self) -> dict:
        return self._renew(self._seed(), self.domain, self.scopes)

    def ensure_resource_credential(self, credential: dict, domain: str, required_scopes=()) -> dict:
        token = _existing(credential, domain, required_scopes)
        if token:
            return credential if (credential.get("tokens") or {}).get(domain) == token else self._merge(credential, domain, token)
        return self._renew(credential, domain, required_scopes)


def install_providers(broker) -> None:
    providers = getattr(broker, "_providers", None)
    if not isinstance(providers, dict):
        return
    from haal_platform.auth.providers.bearer_provider import BearerProvider
    for name, provider in list(providers.items()):
        if name in MICROSOFT_SERVICES and isinstance(provider, BearerProvider):
            wrapped = MicrosoftProvider(provider, broker)
            providers[name] = wrapped
            entry = broker._registry.get(name)
            if entry is not None:
                entry.provider = wrapped
