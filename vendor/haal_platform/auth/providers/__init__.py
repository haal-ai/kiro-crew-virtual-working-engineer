"""Auth provider implementations for haal-platform."""

from haal_platform.auth.providers.aws_provider import AWSProvider
from haal_platform.auth.providers.base import AuthProvider
from haal_platform.auth.providers.bearer_provider import BearerProvider
from haal_platform.auth.providers.cookie_provider import CookieProvider
from haal_platform.auth.providers.github_provider import GitHubProvider

__all__ = [
    "AuthProvider",
    "AWSProvider",
    "BearerProvider",
    "CookieProvider",
    "GitHubProvider",
]
