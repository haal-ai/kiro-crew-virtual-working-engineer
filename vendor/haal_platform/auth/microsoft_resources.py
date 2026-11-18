"""Service-specific Microsoft credentials using the existing platform Chrome profile.

Graph and Exchange tokens are not interchangeable. Even Graph credentials from
different Microsoft clients can carry different delegated permissions.
"""
from __future__ import annotations

import base64
import json
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

from haal_platform.auth.config import require_tenant_id, TEAMS_WEB_CLIENT_ID

RESOURCES = {"graph": "https://graph.microsoft.com", "outlook": "https://outlook.office.com"}
AUDIENCE_ALIASES = {
    RESOURCES["graph"]: {RESOURCES["graph"], "00000003-0000-0000-c000-000000000000"},
    RESOURCES["outlook"]: {RESOURCES["outlook"], "https://outlook.office365.com", "00000002-0000-0ff1-ce00-000000000000"},
}


def token_claims(token: str) -> dict:
    try:
        payload = token.split(".")[1]
        value = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return value if isinstance(value, dict) else {}
    except (ValueError, IndexError, TypeError):
        return {}


def token_usable(token: str | None, resource: str, required_scopes=()) -> bool:
    if not token:
        return False
    claims = token_claims(token)
    audience = str(claims.get("aud", "")).rstrip("/").lower()
    granted = set((claims.get("scp") or "").split()) | set(claims.get("roles") or [])
    for writable, readable in (
        ("Mail.ReadWrite", "Mail.Read"), ("Calendars.ReadWrite", "Calendars.Read"),
        ("Contacts.ReadWrite", "Contacts.Read"), ("Sites.ReadWrite.All", "Sites.Read.All"),
        ("Files.ReadWrite.All", "Files.Read.All"), ("Tasks.ReadWrite", "Tasks.Read"),
        ("MailboxSettings.ReadWrite", "MailboxSettings.Read"),
    ):
        if writable in granted:
            granted.add(readable)
    try:
        current = float(claims.get("exp", 0)) > time.time() + 60
    except (TypeError, ValueError):
        current = False
    return current and audience in AUDIENCE_ALIASES.get(resource, {resource}) and set(required_scopes).issubset(granted)


def oauth_result(url: str) -> dict:
    """Parse a redirect in memory; never log its fragment or temporary token."""
    parsed = urlsplit(url)
    values = {**parse_qs(parsed.query), **parse_qs(parsed.fragment)}
    if values.get("access_token"):
        return {"token": values["access_token"][0]}
    if values.get("error"):
        return {"error": values["error"][0], "codes": re.findall(r"AADSTS\d+", values.get("error_description", [""])[0])}
    return {}


def acquire_resource_token(domain: str, storage_dir: Path, login_url: str | None,
                           required_scopes=()) -> str:
    """Request the existing VWE Microsoft-client resource grant through Platform.

    No consent or scope escalation is attempted: prompt=none uses existing SSO
    and already granted app permissions. Missing grants are reported explicitly.
    Tokens stay in memory; CentralAuthenticator handles encrypted persistence.
    """
    from haal_platform.auth.cdp_chrome import launch_cdp_chrome

    resource = RESOURCES[domain]
    url = f"https://login.microsoftonline.com/{require_tenant_id()}/oauth2/authorize?" + urlencode({
        "client_id": TEAMS_WEB_CLIENT_ID, "response_type": "token", "resource": resource,
        "prompt": "none", "redirect_uri": "https://teams.microsoft.com/",
    })
    # This is the platform-owned persistent profile. Other debugging surfaces
    # may be CDP proxies that reject browser-context management.
    with launch_cdp_chrome(url=login_url or "https://teams.microsoft.com",
                           user_data_dir=storage_dir / "chrome_cdp_profile",
                           prefer_existing=False) as session:
        page = session.context.new_page()
        outcome = {}

        def inspect(frame):
            if frame == page.main_frame:
                outcome.update(oauth_result(frame.url))

        page.on("framenavigated", inspect)
        try:
            page.goto(url, wait_until="commit", timeout=30000)
            for _ in range(60):
                outcome.update(oauth_result(page.url))
                if outcome:
                    break
                page.wait_for_timeout(500)
            token = outcome.get("token")
            if not token_usable(token, resource, required_scopes):
                reason = outcome.get("error", "required resource permission or usable token unavailable")
                codes = ",".join(outcome.get("codes", []))
                raise RuntimeError(f"Microsoft {domain} credential unavailable: {reason} {codes}. Refresh the platform SSO session or check the app's granted permissions.")
            return token
        finally:
            page.close()
