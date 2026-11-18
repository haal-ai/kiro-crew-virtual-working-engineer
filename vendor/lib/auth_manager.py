"""
lib/auth_manager.py — Compatibility facade over haal-platform auth
-------------------------------------------------------------------
Keeps the historic ``auth_manager`` API used by VWE skills/tools, but all
credential capture/storage is delegated to ``haal-platform`` (including CDP
Chrome for corporate SSO).  No local Playwright / cookie-DB capture logic.

Public API (unchanged for callers)
  from lib.auth_manager import auth_manager

  cookies = auth_manager.get_cookies("confluence")
  session = auth_manager.get_session("confluence")
  token   = auth_manager.get_token("teams")
  token   = auth_manager.get_token("outlook", key="graph")
  tokens  = auth_manager.get_tokens("outlook")
  auth_manager.invalidate("confluence")

CLI
  python -m lib.auth_manager --status
  python -m lib.auth_manager confluence
  python -m lib.auth_manager outlook --invalidate
  python -m lib.auth_manager --all --invalidate
  python -m lib.auth_manager --set-email user@example.org
"""

from __future__ import annotations

import argparse
import json
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any

import requests

from haal_platform.auth import (
    build_authenticator,
    default_confluence_service,
    default_microsoft365_services,
)
from haal_platform.auth.config import (
    AuthConfig,
    AuthEncryptionConfig,
    AuthServiceConfig,
    DEFAULT_STORAGE_DIR,
    configured_url,
)

DATA_DIR = Path.home() / ".productivity-tool"
PROFILE_FILE = DATA_DIR / "user_profile.json"
# Prefer the shared platform auth store (same tokens as VPE/VSE/Teams CDP login).
STORAGE_DIR = DEFAULT_STORAGE_DIR

_COOKIE_SERVICES = {"confluence", "jira", "sharepoint"}
_BEARER_SERVICES = {"outlook", "teams", "onedrive", "calendar", "contacts"}


def _build_services() -> dict[str, AuthServiceConfig]:
    services = default_microsoft365_services()
    sharepoint = configured_url("m365", "sharepoint_url", "M365_SHAREPOINT_URL")
    jira = configured_url("jira", "base_url", "JIRA_BASE_URL")
    # VWE SharePoint page tooling historically used session cookies, not Graph bearer.
    services["sharepoint"] = AuthServiceConfig(
        type="cookie",
        login_url=sharepoint or None,
        cookie_domains=[urlsplit(sharepoint).hostname] if sharepoint else [],
        validity_probe=f"{sharepoint}/_api/web?$select=Title" if sharepoint else None,
        login_wait_mode="url",
    )
    services.update(default_confluence_service())
    services["jira"] = AuthServiceConfig(
        type="cookie",
        login_url=jira or None,
        cookie_domains=[urlsplit(jira).hostname] if jira else [],
        validity_probe=f"{jira}/rest/api/2/myself" if jira else None,
        login_wait_mode="url",
    )
    return services


class AuthManager:
    """Thin facade: VWE API → haal-platform CentralAuthenticator."""

    def __init__(self) -> None:
        self._profile: dict | None = None
        self._auth = None

    def _authenticator(self):
        if self._auth is None:
            cfg = AuthConfig(
                encryption=AuthEncryptionConfig(key_provider="keyring"),
                storage_dir=str(STORAGE_DIR),
                services=_build_services(),
            )

            class _Cfg:
                auth = cfg

            self._auth = build_authenticator(_Cfg())
        return self._auth

    # ── Logging ────────────────────────────────────────────────────────────

    @staticmethod
    def _log(msg: str) -> None:
        print(msg, flush=True)

    @staticmethod
    def _ok(msg: str) -> None:
        print(f"  OK {msg}", flush=True)

    @staticmethod
    def _fail(msg: str) -> None:
        print(f"  FAIL {msg}", flush=True)

    # ── Profile (local, VWE-only) ──────────────────────────────────────────

    def get_profile(self) -> dict:
        if self._profile is None:
            if PROFILE_FILE.exists():
                try:
                    self._profile = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
                except Exception:
                    self._profile = {}
            else:
                self._profile = {}
        return self._profile

    def save_profile(self, email: str, display_name: str = "") -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        profile = {
            "email": email,
            "display_name": display_name,
            "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        PROFILE_FILE.write_text(json.dumps(profile, indent=2), encoding="utf-8")
        self._profile = profile
        self._ok(f"Profile saved: {email}")

    # ── Invalidate / refresh ───────────────────────────────────────────────

    def invalidate(self, service: str) -> None:
        """Force re-auth on next get_* by refreshing the platform provider."""
        auth = self._authenticator()
        if service not in auth._providers:  # noqa: SLF001 — facade needs provider access
            raise ValueError(
                f"Unknown service: '{service}'. Valid: {sorted(_COOKIE_SERVICES | _BEARER_SERVICES)}"
            )
        self._log(f"  Auth refresh for: {service}")
        try:
            auth._providers[service].refresh()  # noqa: SLF001
        except Exception as exc:
            # Drop cached registry entry so the next get_* re-runs get_credential.
            auth._registry.pop(service, None)  # noqa: SLF001
            self._log(f"  refresh deferred ({exc.__class__.__name__})")

    # ── Cookie services ────────────────────────────────────────────────────

    def get_cookies(self, service: str, *, site_url: str | None = None, force: bool = False) -> dict:
        if service not in _COOKIE_SERVICES:
            raise ValueError(
                f"'{service}' uses bearer tokens — use get_token() / get_tokens()"
            )
        if force:
            self.invalidate(service)
        cred = self._authenticator().get_credential(service)
        cookies = cred.get("cookies") or {}
        if not isinstance(cookies, dict):
            raise RuntimeError(f"No cookies in credential for '{service}'")
        return cookies

    def get_session(self, service: str, **kwargs: Any) -> requests.Session:
        if service in _BEARER_SERVICES:
            token = self.get_token(service)
            session = requests.Session()
            session.headers["Authorization"] = f"Bearer {token}"
            return session
        if kwargs.get("force"):
            self.invalidate(service)
        return self._authenticator().get_session(service)

    # ── Bearer services ────────────────────────────────────────────────────

    def get_tokens(self, service: str, force: bool = False) -> dict:
        if service not in _BEARER_SERVICES:
            raise ValueError(
                f"'{service}' uses session cookies — use get_cookies() / get_session()"
            )
        if force:
            self.invalidate(service)
        cred = self._authenticator().get_credential(service)
        tokens = cred.get("tokens")
        if isinstance(tokens, dict) and tokens:
            return tokens
        token = cred.get("token")
        if token:
            return {"graph": token}
        raise RuntimeError(f"No tokens in credential for '{service}'")

    def get_token(self, service: str, key: str = "graph", *, domain: str | None = None,
                  required_scopes=()) -> str:
        selected = domain or key
        broker = self._authenticator()
        try:
            token = broker.get_token(service, domain=selected, required_scopes=required_scopes)
        except TypeError:
            # Older platform versions can select existing keys, but cannot
            # obtain an absent service-specific resource on demand.
            token = self.get_tokens(service).get(selected)
        if not token:
            raise RuntimeError(f"No {selected}-audience credential for {service}; update HAAL Platform or refresh the service-specific auth session")
        return token

    @staticmethod
    def _test_graph_token(token: str) -> bool:
        try:
            r = requests.get(
                "https://graph.microsoft.com/v1.0/me",
                headers={"Authorization": f"Bearer {token}"},
                timeout=15,
            )
            return r.status_code == 200
        except Exception:
            return False

    # ── Status ─────────────────────────────────────────────────────────────

    def status(self) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for svc in sorted(_COOKIE_SERVICES | _BEARER_SERVICES):
            kind = "cookie" if svc in _COOKIE_SERVICES else "bearer"
            entry: dict[str, Any] = {"type": kind, "ok": False}
            try:
                if kind == "cookie":
                    cookies = self.get_cookies(svc)
                    entry["ok"] = bool(cookies)
                    entry["count"] = len(cookies)
                else:
                    tokens = self.get_tokens(svc)
                    entry["ok"] = bool(tokens)
                    entry["keys"] = list(tokens.keys())
            except Exception as exc:
                entry["error"] = f"{exc.__class__.__name__}: {exc}"
            out[svc] = entry
        return out

    # ── GitHub helpers (gh CLI — not part of haal-platform cookie/bearer) ──

    def github_status(self) -> dict:
        try:
            r = subprocess.run(
                ["gh", "auth", "status"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            return {"ok": r.returncode == 0, "stdout": r.stdout, "stderr": r.stderr}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def github_switch(self, user: str) -> None:
        subprocess.run(["gh", "auth", "switch", "--user", user], check=False)

    def github_refresh(self) -> None:
        subprocess.run(["gh", "auth", "refresh"], check=False)


auth_manager = AuthManager()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m lib.auth_manager")
    parser.add_argument("service", nargs="?", help="Service to authenticate")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--invalidate", action="store_true")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--set-email", metavar="EMAIL")
    parser.add_argument("--user", help="GitHub user for gh auth switch")
    args = parser.parse_args(argv)

    if args.set_email:
        auth_manager.save_profile(args.set_email)
        return 0

    if args.service == "github":
        if args.user:
            auth_manager.github_switch(args.user)
        elif args.invalidate:
            auth_manager.github_refresh()
        gh = auth_manager.github_status()
        print(gh.get("stdout") or gh.get("stderr") or gh)
        return 0 if gh.get("ok") else 1

    if args.status or (not args.service and not args.all):
        for svc, info in auth_manager.status().items():
            print(f"{svc}: {info}")
        return 0

    services = (
        sorted(_COOKIE_SERVICES | _BEARER_SERVICES)
        if args.all
        else [args.service]
    )
    for svc in services:
        if not svc:
            continue
        if args.invalidate:
            auth_manager.invalidate(svc)
        try:
            if svc in _COOKIE_SERVICES:
                cookies = auth_manager.get_cookies(svc, force=args.invalidate)
                auth_manager._ok(f"{svc}: {len(cookies)} cookies")
            else:
                tokens = auth_manager.get_tokens(svc, force=args.invalidate)
                auth_manager._ok(f"{svc}: keys={list(tokens.keys())}")
        except Exception as exc:
            auth_manager._fail(f"{svc}: {exc}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
