"""Abstract AuthProvider protocol for service-specific auth providers.

Defines the contract that all auth providers must satisfy so the
Central Authenticator can manage credentials uniformly. New service
types can be added by implementing this protocol — no code changes
to the authenticator are required (Requirement 17.6).
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class AuthProvider(Protocol):
    """Abstract protocol for service-specific auth providers.

    Each provider handles credential lifecycle for one external service:
    obtaining credentials, probing their validity, and refreshing them
    when expired.

    The Central Authenticator (Requirement 17.1) uses this protocol to
    treat all service types uniformly — bearer tokens, cookies, boto3
    sessions, etc. — through a single interface.

    Being a ``runtime_checkable`` Protocol, any class that implements
    the required attributes and methods satisfies the contract without
    explicit inheritance, enabling extensibility via configuration
    (Requirement 17.6).
    """

    service_name: str
    """Unique identifier for the service this provider manages (e.g. 'teams', 'sharepoint')."""

    def get_credential(self) -> dict:
        """Return the current valid credential (token, cookies, session).

        The returned dict structure is provider-specific. For example:
        - Bearer providers: ``{"token": "...", "expires_at": "..."}``
        - Cookie providers: ``{"cookies": {...}, "domain": "..."}``
        - AWS providers: ``{"profile": "...", "region": "..."}``
        """
        ...

    def probe_validity(self, credential: dict) -> bool:
        """Test if the credential is still valid.

        Each provider implements its own validity check — typically an
        HTTP request to a lightweight endpoint or an AWS STS call.

        Args:
            credential: The credential dict as returned by ``get_credential()``.

        Returns:
            True if the credential is still usable, False otherwise.
        """
        ...

    def refresh(self) -> dict:
        """Force-refresh the credential and return the new one.

        Called by the Central Authenticator when ``probe_validity()``
        returns False. The provider should obtain a fresh credential
        through whatever mechanism is appropriate (re-login, token
        exchange, SSO refresh, etc.).

        Returns:
            A new credential dict in the same format as ``get_credential()``.
        """
        ...
