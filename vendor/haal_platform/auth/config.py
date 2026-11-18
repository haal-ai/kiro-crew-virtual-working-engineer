"""Auth configuration dataclasses for haal-platform.

These are the minimal config types required by CentralAuthenticator and
the auth providers.  They are intentionally standalone — no VSE config
coupling here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import json
import os
import re
from urllib.parse import urlsplit

DEFAULT_STORAGE_DIR: Path = Path.home() / ".haal-platform" / "auth"

def private_setting(section: str, key: str, env_name: str) -> str:
    """Read an explicit deployment value without bundling private configuration."""
    value = os.environ.get(env_name, "").strip()
    if not value:
        config = Path(os.environ.get("KIRO_CREW_PRIVATE_CONFIG") or
                      Path.home() / ".config/kiro-crew/private-integrations.json").expanduser()
        try:
            data = json.loads(config.read_text(encoding="utf-8"))
            group = data.get(section, {}) if isinstance(data, dict) else {}
            value = group.get(key, "") if isinstance(group, dict) else ""
        except (OSError, ValueError):
            value = ""
    return value.strip() if isinstance(value, str) else ""


def configured_url(section: str, key: str, env_name: str) -> str:
    """Accept only an explicit HTTPS service URL without embedded credentials."""
    value = private_setting(section, key, env_name)
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or
                parsed.password or parsed.query or parsed.fragment or parsed.port not in (None, 443)):
            return ""
    except ValueError:
        return ""
    return value.rstrip("/")


_tenant = private_setting("m365", "tenant_id", "M365_TENANT_ID")
DEFAULT_TENANT_ID = _tenant if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", _tenant) else ""


def require_tenant_id() -> str:
    if not DEFAULT_TENANT_ID:
        raise RuntimeError("Configure M365_TENANT_ID or private m365.tenant_id before acquiring new Microsoft credentials.")
    return DEFAULT_TENANT_ID


# Teams Web Client client_id — a public Microsoft client_id that has
# permissions for Graph, Outlook, Calendar, OneDrive, SharePoint, Contacts.
# No app registration needed — we reuse Microsoft's own client_id.
TEAMS_WEB_CLIENT_ID = "5e3ce6c0-2b1f-4285-8d4b-75ee78787346"


@dataclass
class AuthEncryptionConfig:
    """Credential encryption configuration."""

    key_provider: str  # "keyring" | "aws_kms"
    kms_key_id: str | None = None


@dataclass
class AuthServiceConfig:
    """Definition of a single authentication service."""

    type: str  # "bearer" | "cookie" | "github_cli" | "aws_sso"
    login_url: str | None = None
    token_domains: dict[str, str] | None = None
    cookie_domains: list[str] | None = None
    validity_probe: str | None = None
    login_wait_mode: str | None = None
    login_dom_selectors: list[str] | None = None
    profile: str | None = None
    region: str | None = None


@dataclass
class AuthConfig:
    """Central Authenticator configuration."""

    encryption: AuthEncryptionConfig
    storage_dir: str | None = None  # defaults to ~/.haal-platform/auth/
    services: dict[str, AuthServiceConfig] = field(default_factory=dict)

    @property
    def resolved_storage_dir(self) -> Path:
        """Return the effective storage directory as an absolute Path."""
        if self.storage_dir:
            return Path(self.storage_dir).expanduser()
        return DEFAULT_STORAGE_DIR


def default_microsoft365_services() -> dict[str, AuthServiceConfig]:
    """Return default service configs for Microsoft 365 services.
    
    All Microsoft 365 services (Teams, Outlook, Calendar, OneDrive,
    SharePoint, Contacts) use the same Teams Web client_id and the
    fast Azure AD direct token acquisition method.  No app registration
    needed — just SSO cookies from a previous browser login.
    
    Interactive re-login uses real Chrome via CDP when available (same
    technique as confluence-toolkit) so corporate Touch ID / WebAuthn SSO
    can complete.
    
    Returns a dict suitable for passing as the ``services`` parameter
    to ``AuthConfig``.
    """
    graph_probe = "https://graph.microsoft.com/v1.0/me"
    sharepoint = configured_url("m365", "sharepoint_url", "M365_SHAREPOINT_URL")
    sharepoint_host = urlsplit(sharepoint).hostname if sharepoint else None
    
    return {
        "teams": AuthServiceConfig(
            type="bearer",
            login_url="https://teams.microsoft.com",
            token_domains={
                "graph": "graph.microsoft.com",
                "teams": "teams.microsoft.com",
                "teams_live": "teams.live.com",
            },
            validity_probe=graph_probe,
        ),
        "outlook": AuthServiceConfig(
            type="bearer",
            login_url="https://outlook.office.com",
            token_domains={"graph": "graph.microsoft.com", "outlook": "outlook.office.com"},
            validity_probe=graph_probe,
        ),
        "calendar": AuthServiceConfig(
            type="bearer",
            login_url="https://outlook.office.com/calendar",
            token_domains={"graph": "graph.microsoft.com"},
            validity_probe=graph_probe,
        ),
        "onedrive": AuthServiceConfig(
            type="bearer",
            login_url="https://onedrive.live.com",
            token_domains={"graph": "graph.microsoft.com"},
            validity_probe=graph_probe,
        ),
        "sharepoint": AuthServiceConfig(
            type="bearer",
            # Prefer SharePoint origin so CDP capture can see SPO/Graph traffic
            # for the site the user actually needs (Teams-only tokens often
            # pass /me but 403 on Sites/Files APIs).
            login_url=sharepoint or None,
            token_domains={"graph": "graph.microsoft.com"},
            validity_probe=graph_probe,
        ),
        # Cookie session for SharePoint REST (_api/web). Use when Graph Sites
        # returns 403 with the Teams/Graph bearer (common for scraped tokens).
        "sharepoint_web": AuthServiceConfig(
            type="cookie",
            login_url=sharepoint or None,
            cookie_domains=[sharepoint_host] if sharepoint_host else [],
            # Site home is enough: FedAuth present → 200; expired → login redirect ≠ 200 body probe
            # still returns 200 on login page sometimes, so SharePointFileClient also
            # validates via _api/contextinfo on upload.
            validity_probe=f"{sharepoint}/" if sharepoint else None,
            login_wait_mode="url",
        ),
        "contacts": AuthServiceConfig(
            type="bearer",
            login_url="https://outlook.office.com",
            token_domains={"graph": "graph.microsoft.com"},
            validity_probe=graph_probe,
        ),
    }


def default_confluence_service(
    base_url: str | None = None,
) -> dict[str, AuthServiceConfig]:
    """Return a cookie-auth Confluence service config.

    Uses the same session-cookie approach as confluence-toolkit.  Interactive
    login prefers real Chrome via CDP so corporate SSO / Touch ID works.

    Args:
        base_url: Confluence Cloud site root (no trailing ``/wiki``).

    Returns:
        ``{"confluence": AuthServiceConfig(...)}`` suitable for merging into
        ``AuthConfig.services``.
    """
    base = (base_url or configured_url("confluence", "base_url", "CONFLUENCE_BASE")).rstrip("/")
    # Explicit caller overrides must satisfy the same HTTPS-only policy.
    if base_url:
        parsed = urlsplit(base)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment):
            raise ValueError("Confluence base URL must be an HTTPS service URL")
    host = urlsplit(base).hostname if base else None
    return {
        "confluence": AuthServiceConfig(
            type="cookie",
            login_url=f"{base}/wiki" if base else None,
            cookie_domains=[host] if host else [],
            validity_probe=f"{base}/wiki/rest/api/user/current" if base else None,
            login_wait_mode="url",
        ),
    }
