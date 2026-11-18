"""Central Authenticator — token broker for all external services.

Provides a single entry point (``get_credential(service)``) to obtain valid
credentials for any registered external service.  Maintains a SQLite-backed
token registry with Fernet-encrypted credential storage.

Flow for ``get_credential``:
1. Check SQLite registry for cached credential.
2. Decrypt with Fernet.
3. Probe validity via ``provider.probe_validity()``.
4. If valid, return.
5. If invalid, call ``provider.refresh()`` or ``provider.get_credential()``.
6. Encrypt and store new credential in registry.
7. Return.

Requirements: 17.1, 17.2, 17.3, 17.4, 14.2
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests

from haal_platform.auth.encryption import CredentialEncryptor, create_encryptor
from haal_platform.auth.providers.base import AuthProvider
from haal_platform.auth.config import AuthConfig

logger = logging.getLogger(__name__)


# ── Data structures ───────────────────────────────────────────────────────


@dataclass
class TokenRegistryEntry:
    """In-memory representation of a cached credential for a service.

    Mirrors a row in the ``token_registry`` SQLite table but holds the
    decrypted credential dict rather than the encrypted blob.
    """

    service: str
    credential: dict
    retrieved_at: datetime
    expires_at: datetime | None
    provider: AuthProvider


# ── SQLite schema ─────────────────────────────────────────────────────────

_CREATE_TOKEN_REGISTRY = """\
CREATE TABLE IF NOT EXISTS token_registry (
    service         TEXT PRIMARY KEY,
    credential_json BLOB    NOT NULL,
    retrieved_at    TEXT    NOT NULL,
    expires_at      TEXT
);
"""


# ── CentralAuthenticator ─────────────────────────────────────────────────


class CentralAuthenticator:
    """Token broker: single entry point for all service credentials.

    Manages a registry of auth providers and their cached credentials.
    Credentials are persisted in a SQLite ``token_registry`` table with
    Fernet-encrypted ``credential_json`` blobs so that no plaintext
    credentials are ever written to disk (Requirement 27.4).

    New services are added by calling ``register_provider()`` — no code
    changes required (Requirement 17.6).
    """

    def __init__(self, config: AuthConfig) -> None:
        self._config = config
        self._providers: dict[str, AuthProvider] = {}
        self._registry: dict[str, TokenRegistryEntry] = {}

        # Storage directory for the SQLite DB and provider files.
        self._storage_dir = config.resolved_storage_dir
        self._storage_dir.mkdir(parents=True, exist_ok=True)

        # SQLite database for the token registry.
        self._db_path = self._storage_dir / "token_registry.db"

        # Credential encryptor (Fernet).
        self._encryptor = create_encryptor(
            key_provider_type=config.encryption.key_provider,
            kms_key_id=config.encryption.kms_key_id,
        )

        # Ensure the schema exists.
        self._ensure_schema()

    @property
    def storage_dir(self) -> Path:
        """The resolved storage directory used by this authenticator."""
        return self._storage_dir

    # ── Schema management ─────────────────────────────────────────────

    def _ensure_schema(self) -> None:
        """Create the ``token_registry`` table if it does not exist."""
        conn = self._open_db()
        try:
            conn.execute(_CREATE_TOKEN_REGISTRY)
            conn.commit()
        finally:
            conn.close()

    def _open_db(self) -> sqlite3.Connection:
        """Open a connection to the token registry database."""
        conn = sqlite3.connect(str(self._db_path))
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    # ── Provider registration ─────────────────────────────────────────

    def register_provider(self, provider: AuthProvider) -> None:
        """Register a new auth provider for a service.

        If a provider for the same ``service_name`` is already registered
        it will be replaced.

        Requirement 17.1 — single entry point for all service credentials.
        Requirement 17.6 — extensible via configuration.
        """
        name = provider.service_name
        self._providers[name] = provider

        # Attempt to load a cached credential from the SQLite registry.
        cached = self._load_from_db(name)
        if cached is not None:
            self._registry[name] = TokenRegistryEntry(
                service=name,
                credential=cached["credential"],
                retrieved_at=cached["retrieved_at"],
                expires_at=cached["expires_at"],
                provider=provider,
            )
            logger.debug("Loaded cached credential for '%s' from registry", name)
        else:
            logger.debug("No cached credential for '%s'", name)

    # ── Core credential retrieval ─────────────────────────────────────

    def get_credential(self, service: str) -> dict:
        """Get a valid credential for the named service.

        Probes cached token → returns if valid → auto-refreshes if expired.

        Requirement 17.3 — probe cached token for validity.
        Requirement 17.4 — auto-renew on expiry.

        Raises:
            KeyError: If no provider is registered for *service*.
            RuntimeError: If the provider cannot obtain a valid credential.
        """
        provider = self._get_provider(service)

        # 1. Check in-memory registry for a cached credential.
        entry = self._registry.get(service)
        if entry is not None:
            if self._is_expired(entry.expires_at):
                logger.info(
                    "Cached credential for '%s' is expired, refreshing...",
                    service,
                )
                return self._refresh_and_store(service, provider)

            # 2. If we have a JWT expiration time, trust it — skip HTTP probe.
            #    Azure AD tokens last ~90 minutes; probing every call wastes time.
            if entry.expires_at is not None:
                logger.debug("Cached credential for '%s' is valid (JWT exp)", service)
                return entry.credential

            # 3. No expiry info — fall back to HTTP probe.
            try:
                if provider.probe_validity(entry.credential):
                    logger.debug("Cached credential for '%s' is valid", service)
                    return entry.credential
            except Exception as exc:
                logger.debug(
                    "Validity probe for '%s' raised: %s", service, exc
                )

            # 4. Cached credential is invalid — try refresh.
            logger.info("Cached credential for '%s' is invalid, refreshing...", service)
            return self._refresh_and_store(service, provider)

        # No cached credential — obtain a fresh one.
        logger.info("No cached credential for '%s', obtaining...", service)
        return self._obtain_and_store(service, provider)

    def get_token(self, service: str, domain: str | None = None, required_scopes=()) -> str | None:
        """Get a bearer token for a service, optionally selecting a token domain."""
        credential = self.get_credential(service)
        provider = self._get_provider(service)
        if domain and hasattr(provider, "ensure_resource_credential"):
            updated = provider.ensure_resource_credential(credential, domain, required_scopes)
            if updated is not credential:
                self._store_credential(service, updated, provider)
                credential = updated
        tokens = credential.get("tokens")
        if isinstance(tokens, dict):
            if domain:
                return tokens.get(domain)
            return tokens.get("graph") or credential.get("token") or next(
                iter(tokens.values()),
                None,
            )
        return credential.get("token")

    # ── Session helpers ───────────────────────────────────────────────

    def get_session(self, service: str, domain: str | None = None) -> requests.Session:
        """Get a ``requests.Session`` pre-configured with credentials.

        For bearer-type services the session gets an ``Authorization``
        header.  For cookie-type services the session gets cookies loaded.
        """
        credential = self.get_credential(service)
        session = requests.Session()

        # Determine credential type and configure session accordingly.
        # When a multi-token credential is present, prefer the graph token
        # (needed for Graph API calls) over the raw "token" key which may
        # be stale from a previous save.
        bearer_token = None
        if isinstance(credential.get("tokens"), dict):
            tokens = credential["tokens"]
            if domain:
                bearer_token = tokens.get(domain)
            if not bearer_token:
                bearer_token = tokens.get("graph") or next(iter(tokens.values()), None)
        if not bearer_token:
            bearer_token = credential.get("token")
        if bearer_token:
            session.headers["Authorization"] = f"Bearer {bearer_token}"
        elif "cookies" in credential:
            for name, value in credential["cookies"].items():
                session.cookies.set(name, value)
        else:
            # Generic — attach all credential keys as headers.
            logger.debug(
                "Unknown credential shape for '%s', returning bare session",
                service,
            )

        return session

    def force_refresh(self, service: str) -> dict:
        """Force-refresh a credential for *service* and persist the result.

        This is intended for auth-failure recovery paths such as an HTTP 401
        from a downstream API. Unlike ``invalidate()`` followed by
        ``get_credential()``, this method preserves access to the provider's
        stronger refresh mechanism.
        """
        provider = self._get_provider(service)
        logger.info("Force-refreshing credential for '%s' after auth failure", service)
        return self._refresh_and_store(service, provider)

    def get_boto3_session(
        self,
        profile: str = "default",
        ensure_valid: bool = True,
    ) -> "boto3.Session":
        """Get a ``boto3.Session`` with valid SSO credentials.

        Looks for a registered AWS provider whose profile matches *profile*.
        Falls back to the first registered AWS provider if no exact match.

        Requirement 17.7 — handle boto3 session creation and SSO refresh.
        """
        from haal_platform.auth.providers.aws_provider import AWSProvider

        # Find the matching AWS provider.
        target: AWSProvider | None = None
        for provider in self._providers.values():
            if isinstance(provider, AWSProvider):
                if target is None:
                    target = provider  # first AWS provider as fallback
                prov_profile = getattr(provider, "_profile", None) or "default"
                if prov_profile == profile:
                    target = provider
                    break

        if target is None:
            raise KeyError(
                f"No AWS provider registered (requested profile='{profile}'). "
                "Register an AWSProvider first."
            )

        # Ensure the credential is valid (triggers refresh if needed).
        if ensure_valid:
            self.get_credential(target.service_name)

        return target.get_boto3_session()

    def start_boto3_login(self, profile: str = "default") -> bool:
        """Start a background AWS SSO login flow for the matching provider.

        Returns ``True`` when a new background login was launched.
        Returns ``False`` when no provider matched, login is already running,
        or the provider does not support background login.
        """
        from haal_platform.auth.providers.aws_provider import AWSProvider

        target: AWSProvider | None = None
        for provider in self._providers.values():
            if isinstance(provider, AWSProvider):
                if target is None:
                    target = provider
                prov_profile = getattr(provider, "_profile", None) or "default"
                if prov_profile == profile:
                    target = provider
                    break

        if target is None:
            logger.warning(
                "No AWS provider registered to start background SSO login for profile '%s'",
                profile,
            )
            return False

        return target.start_login()

    # ── Invalidation ──────────────────────────────────────────────────

    def invalidate(self, service: str) -> None:
        """Force invalidation of cached credential for a service.

        Removes the credential from both the in-memory registry and the
        SQLite database.
        """
        self._registry.pop(service, None)
        self._delete_from_db(service)
        logger.info("Invalidated credential for '%s'", service)

    # ── Status ────────────────────────────────────────────────────────

    def status(self) -> dict[str, dict]:
        """Return status of all registered services.

        Returns a dict keyed by service name with sub-dicts containing:
        ``valid``, ``retrieved_at``, ``expires_at``, ``provider_type``.
        """
        result: dict[str, dict] = {}
        for name, provider in self._providers.items():
            entry = self._registry.get(name)
            valid = False
            retrieved_at = None
            expires_at = None

            if entry is not None:
                retrieved_at = entry.retrieved_at.isoformat()
                expires_at = entry.expires_at.isoformat() if entry.expires_at else None
                if not self._is_expired(entry.expires_at):
                    try:
                        valid = provider.probe_validity(entry.credential)
                    except Exception:
                        valid = False

            result[name] = {
                "valid": valid,
                "retrieved_at": retrieved_at,
                "expires_at": expires_at,
                "provider_type": type(provider).__name__,
            }

        return result

    # ── Read-only registry property ───────────────────────────────────

    @property
    def registry(self) -> dict[str, TokenRegistryEntry]:
        """Read-only view of the in-memory token registry."""
        return dict(self._registry)

    # ── Internal helpers ──────────────────────────────────────────────

    def _get_provider(self, service: str) -> AuthProvider:
        """Return the registered provider for *service* or raise ``KeyError``."""
        try:
            return self._providers[service]
        except KeyError:
            raise KeyError(
                f"No auth provider registered for service '{service}'. "
                f"Registered services: {sorted(self._providers.keys())}"
            )

    def _obtain_and_store(self, service: str, provider: AuthProvider) -> dict:
        """Obtain a fresh credential from the provider and persist it."""
        credential = provider.get_credential()
        self._store_credential(service, credential, provider)
        return credential

    def _refresh_and_store(self, service: str, provider: AuthProvider) -> dict:
        """Refresh the credential via the provider and persist it."""
        try:
            credential = provider.refresh()
        except Exception as exc:
            logger.warning(
                "Refresh for '%s' failed (%s), falling back to get_credential",
                service,
                exc,
            )
            credential = provider.get_credential()

        self._store_credential(service, credential, provider)
        return credential

    def _store_credential(
        self,
        service: str,
        credential: dict,
        provider: AuthProvider,
    ) -> None:
        """Encrypt and persist a credential in both memory and SQLite."""
        now = datetime.now(timezone.utc)

        # Try to extract expiry from the credential dict.
        expires_at = self._parse_expires_at(credential)

        # Update in-memory registry.
        self._registry[service] = TokenRegistryEntry(
            service=service,
            credential=credential,
            retrieved_at=now,
            expires_at=expires_at,
            provider=provider,
        )

        # Persist to SQLite (encrypted).
        self._save_to_db(service, credential, now, expires_at)
        logger.debug("Stored credential for '%s'", service)

    @staticmethod
    def _is_expired(expires_at: datetime | None) -> bool:
        """Return True when the credential expiry timestamp is in the past."""
        if expires_at is None:
            return False
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at <= datetime.now(timezone.utc)

    @staticmethod
    def _parse_expires_at(credential: dict) -> datetime | None:
        """Best-effort extraction of expiry from a credential dict."""
        raw = credential.get("expires_at")
        if raw is None:
            return None
        if isinstance(raw, datetime):
            return raw
        if isinstance(raw, str):
            try:
                return datetime.fromisoformat(raw)
            except ValueError:
                pass
        if isinstance(raw, (int, float)):
            try:
                return datetime.fromtimestamp(raw, tz=timezone.utc)
            except (OSError, ValueError):
                pass
        return None

    # ── SQLite persistence ────────────────────────────────────────────

    def _save_to_db(
        self,
        service: str,
        credential: dict,
        retrieved_at: datetime,
        expires_at: datetime | None,
    ) -> None:
        """Encrypt *credential* and upsert into the ``token_registry`` table."""
        encrypted = self._encryptor.encrypt_credential(credential)
        conn = self._open_db()
        try:
            conn.execute(
                """\
                INSERT INTO token_registry (service, credential_json, retrieved_at, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(service) DO UPDATE SET
                    credential_json = excluded.credential_json,
                    retrieved_at    = excluded.retrieved_at,
                    expires_at      = excluded.expires_at
                """,
                (
                    service,
                    encrypted,
                    retrieved_at.isoformat(),
                    expires_at.isoformat() if expires_at else None,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    def _load_from_db(self, service: str) -> dict[str, Any] | None:
        """Load and decrypt a credential from the ``token_registry`` table.

        Returns ``None`` if no row exists or decryption fails.
        """
        conn = self._open_db()
        try:
            row = conn.execute(
                "SELECT credential_json, retrieved_at, expires_at "
                "FROM token_registry WHERE service = ?",
                (service,),
            ).fetchone()
        finally:
            conn.close()

        if row is None:
            return None

        encrypted_blob, retrieved_at_str, expires_at_str = row

        try:
            credential = self._encryptor.decrypt_credential(encrypted_blob)
        except Exception as exc:
            logger.warning(
                "Failed to decrypt cached credential for '%s': %s", service, exc
            )
            return None

        retrieved_at = datetime.fromisoformat(retrieved_at_str)
        expires_at = (
            datetime.fromisoformat(expires_at_str) if expires_at_str else None
        )

        return {
            "credential": credential,
            "retrieved_at": retrieved_at,
            "expires_at": expires_at,
        }

    def _delete_from_db(self, service: str) -> None:
        """Remove a credential row from the ``token_registry`` table."""
        conn = self._open_db()
        try:
            conn.execute(
                "DELETE FROM token_registry WHERE service = ?", (service,)
            )
            conn.commit()
        finally:
            conn.close()
