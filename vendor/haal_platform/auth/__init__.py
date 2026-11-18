"""haal-platform auth package.

Provides the Central Authenticator (token broker) and pluggable auth providers
for all external services (Teams, SharePoint, Confluence, GitHub, Bitbucket, AWS).
"""

from haal_platform.auth.authenticator import CentralAuthenticator, TokenRegistryEntry
from haal_platform.auth.config import (
    AuthConfig,
    AuthEncryptionConfig,
    AuthServiceConfig,
    DEFAULT_TENANT_ID,
    TEAMS_WEB_CLIENT_ID,
    default_confluence_service,
    default_microsoft365_services,
)
from haal_platform.auth.factory import build_authenticator, build_microsoft365_authenticator

__all__ = [
    "AuthConfig",
    "AuthEncryptionConfig",
    "AuthServiceConfig",
    "build_authenticator",
    "build_microsoft365_authenticator",
    "CentralAuthenticator",
    "DEFAULT_TENANT_ID",
    "default_confluence_service",
    "default_microsoft365_services",
    "TEAMS_WEB_CLIENT_ID",
    "TokenRegistryEntry",
]
