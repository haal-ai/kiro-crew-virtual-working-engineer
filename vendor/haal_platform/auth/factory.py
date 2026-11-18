"""Helpers for building a configured CentralAuthenticator instance."""

from __future__ import annotations

from haal_platform.auth.authenticator import CentralAuthenticator
from haal_platform.auth.config import (
    AuthConfig,
    AuthEncryptionConfig,
    default_microsoft365_services,
)
from haal_platform.auth.providers import (
    AWSProvider,
    BearerProvider,
    CookieProvider,
    GitHubProvider,
)


def build_authenticator(cfg: object) -> CentralAuthenticator:
    """Create a CentralAuthenticator with providers from configured services."""
    auth = CentralAuthenticator(cfg.auth)
    storage_dir = auth.storage_dir  # resolved by the authenticator
    for service_name, service_cfg in cfg.auth.services.items():
        provider_type = service_cfg.type.lower()
        if provider_type == "bearer":
            provider = BearerProvider(service_name, service_cfg, storage_dir)
        elif provider_type == "cookie":
            provider = CookieProvider(service_name, service_cfg, storage_dir)
        elif provider_type == "aws_sso":
            provider = AWSProvider(service_name, service_cfg, storage_dir)
        elif provider_type == "github_cli":
            provider = GitHubProvider(service_name, service_cfg, storage_dir)
        else:
            raise ValueError(
                f"Unsupported auth service type '{service_cfg.type}' for '{service_name}'."
            )

        auth.register_provider(provider)

    return auth


def build_microsoft365_authenticator(
    storage_dir: str | None = None,
    key_provider: str = "keyring",
) -> CentralAuthenticator:
    """Build a CentralAuthenticator pre-configured for all Microsoft 365 services.
    
    Registers bearer providers for: teams, outlook, calendar, onedrive,
    sharepoint, contacts — plus cookie provider ``sharepoint_web`` for
    SharePoint REST when Graph Sites/Files returns 403.
    Bearer services use the fast Azure AD direct token acquisition method
    (no app registration needed — reuses the Teams Web client_id with SSO
    cookies).
    
    Parameters
    ----------
    storage_dir:
        Directory for cached tokens and SSO sessions.
        Defaults to ``~/.haal-platform/auth/``.
    key_provider:
        Encryption key provider ("keyring" or "aws_kms").
    
    Returns
    -------
    CentralAuthenticator ready to use with ``get_token("teams")``,
    ``get_token("outlook")``, etc.
    
    Example
    -------
    >>> from haal_platform.auth import build_microsoft365_authenticator
    >>> auth = build_microsoft365_authenticator()
    >>> token = auth.get_token("teams")  # 5-6 seconds on first call
    """
    cfg = AuthConfig(
        encryption=AuthEncryptionConfig(key_provider=key_provider),
        storage_dir=storage_dir,
        services=default_microsoft365_services(),
    )

    class _Cfg:
        auth = cfg

    return build_authenticator(_Cfg())