"""Credential encryption at rest using Fernet (AES-128-CBC + HMAC).

Provides a ``KeyProvider`` abstraction for sourcing the master encryption key,
with two implementations:

- ``KeyringKeyProvider`` — stores/retrieves the master key from the OS keyring
  via the ``keyring`` library.  Suitable for development machines.
- ``KMSKeyProvider`` — wraps/unwraps the master key using AWS KMS.  Suitable
  for deployed (production) environments.

The ``CredentialEncryptor`` class uses a ``KeyProvider`` to obtain a Fernet key
and exposes ``encrypt_credential`` / ``decrypt_credential`` for round-tripping
arbitrary credential dicts to opaque ciphertext.

**Design invariant**: no plaintext credentials are ever written to disk.

Requirements: 17.8, 17.9, 27.1, 27.2, 27.3, 27.4, 27.5
"""

from __future__ import annotations

import base64
import json
import logging
import os
from abc import ABC, abstractmethod

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────

_KEYRING_SERVICE = "support-engineer"
_KEYRING_USERNAME = "master-key"


# ── KeyProvider abstraction ───────────────────────────────────────────────


class KeyProvider(ABC):
    """Abstract base for sourcing the Fernet master encryption key.

    Implementations must return a URL-safe base64-encoded 32-byte key
    suitable for ``cryptography.fernet.Fernet``.
    """

    @abstractmethod
    def get_key(self) -> bytes:
        """Return the Fernet-compatible master key (url-safe base64, 32 bytes).

        If no key exists yet the provider should generate and persist one.
        """
        ...

    @abstractmethod
    def store_key(self, key: bytes) -> None:
        """Persist *key* so that future ``get_key`` calls return it."""
        ...


# ── KeyringKeyProvider (dev) ──────────────────────────────────────────────


class KeyringKeyProvider(KeyProvider):
    """Source the master key from the OS keyring (macOS Keychain, GNOME
    Keyring, Windows Credential Locker, etc.) via the ``keyring`` library.

    On first use the provider generates a fresh Fernet key and stores it
    in the keyring.  Subsequent calls retrieve the stored key.

    Requirement 27.2 — master key from OS keyring on dev machines.
    """

    def __init__(
        self,
        service: str = _KEYRING_SERVICE,
        username: str = _KEYRING_USERNAME,
    ) -> None:
        self._service = service
        self._username = username

    def get_key(self) -> bytes:
        """Retrieve the master key from the OS keyring.

        If no key is stored yet, a new one is generated and persisted.
        """
        import keyring as kr

        stored = kr.get_password(self._service, self._username)
        if stored is not None:
            return stored.encode("ascii")

        # First run — generate and persist a new key.
        key = Fernet.generate_key()
        self.store_key(key)
        logger.info("Generated and stored new master key in OS keyring.")
        return key

    def store_key(self, key: bytes) -> None:
        """Store *key* in the OS keyring."""
        import keyring as kr

        kr.set_password(self._service, self._username, key.decode("ascii"))


# ── KMSKeyProvider (prod) ────────────────────────────────────────────────


class KMSKeyProvider(KeyProvider):
    """Source the master key via AWS KMS encrypt/decrypt.

    The provider generates a local Fernet key and stores it **encrypted**
    (wrapped) by the configured KMS key.  At runtime the wrapped key is
    decrypted via KMS before being handed to Fernet.

    The wrapped key is kept in memory after the first ``get_key`` call so
    that subsequent calls do not require a KMS round-trip.

    Requirement 27.3 — master key from AWS KMS in deployed environments.
    """

    def __init__(
        self,
        kms_key_id: str,
        boto3_session: "boto3.Session | None" = None,
        region: str | None = None,
    ) -> None:
        if not kms_key_id:
            raise ValueError("kms_key_id is required for KMSKeyProvider")
        self._kms_key_id = kms_key_id
        self._region = region

        # Lazy import so the module can be loaded without boto3 installed
        # when only the keyring provider is used.
        import boto3

        session = boto3_session or boto3.Session()
        self._kms = session.client("kms", region_name=self._region)

        # In-memory cache of the unwrapped key.
        self._cached_key: bytes | None = None
        # The KMS-encrypted (wrapped) copy of the key.
        self._wrapped_key: bytes | None = None

    # -- public interface --------------------------------------------------

    def get_key(self) -> bytes:
        """Return the unwrapped Fernet key.

        If no wrapped key exists yet, generate a new data key via KMS.
        """
        if self._cached_key is not None:
            return self._cached_key

        if self._wrapped_key is not None:
            self._cached_key = self._unwrap(self._wrapped_key)
            return self._cached_key

        # First run — generate a new data key via KMS.
        plaintext_key, wrapped = self._generate_data_key()
        self._wrapped_key = wrapped
        self._cached_key = plaintext_key
        logger.info("Generated new data key via KMS.")
        return plaintext_key

    def store_key(self, key: bytes) -> None:
        """Wrap *key* with KMS and cache both forms."""
        self._wrapped_key = self._wrap(key)
        self._cached_key = key

    @property
    def wrapped_key(self) -> bytes | None:
        """The KMS-encrypted copy of the master key (for persistence)."""
        return self._wrapped_key

    @wrapped_key.setter
    def wrapped_key(self, value: bytes) -> None:
        """Set the wrapped key (e.g. loaded from persistent storage)."""
        self._wrapped_key = value
        self._cached_key = None  # force re-unwrap on next get_key

    # -- internal helpers --------------------------------------------------

    def _generate_data_key(self) -> tuple[bytes, bytes]:
        """Generate a Fernet-compatible data key via KMS ``GenerateDataKey``.

        Returns ``(plaintext_key, wrapped_key)`` where *plaintext_key* is
        url-safe base64-encoded 32 bytes.
        """
        resp = self._kms.generate_data_key(
            KeyId=self._kms_key_id,
            KeySpec="AES_256",
        )
        raw_plaintext: bytes = resp["Plaintext"]  # 32 raw bytes
        wrapped: bytes = resp["CiphertextBlob"]

        # Fernet expects a url-safe base64-encoded 32-byte key.
        fernet_key = base64.urlsafe_b64encode(raw_plaintext)
        return fernet_key, wrapped

    def _wrap(self, key: bytes) -> bytes:
        """Encrypt *key* with KMS."""
        # Decode the Fernet key back to raw 32 bytes for KMS.
        raw = base64.urlsafe_b64decode(key)
        resp = self._kms.encrypt(
            KeyId=self._kms_key_id,
            Plaintext=raw,
        )
        return resp["CiphertextBlob"]

    def _unwrap(self, wrapped: bytes) -> bytes:
        """Decrypt *wrapped* via KMS and return a Fernet-compatible key."""
        resp = self._kms.decrypt(CiphertextBlob=wrapped)
        raw: bytes = resp["Plaintext"]
        return base64.urlsafe_b64encode(raw)


# ── CredentialEncryptor ──────────────────────────────────────────────────


class CredentialEncryptor:
    """Encrypt and decrypt credential dicts using Fernet.

    The encryptor obtains its key from a ``KeyProvider`` and caches the
    ``Fernet`` instance for the lifetime of the object.

    Requirement 27.1 — Fernet symmetric encryption (AES-128-CBC + HMAC).
    Requirement 27.4 — no plaintext credentials on disk.
    """

    def __init__(self, key_provider: KeyProvider) -> None:
        self._key_provider = key_provider
        self._fernet: Fernet | None = None

    # -- lazy Fernet initialisation ----------------------------------------

    def _get_fernet(self) -> Fernet:
        if self._fernet is None:
            key = self._key_provider.get_key()
            self._fernet = Fernet(key)
        return self._fernet

    # -- public API --------------------------------------------------------

    def encrypt_credential(self, data: dict) -> bytes:
        """Serialize *data* to JSON and encrypt with Fernet.

        Returns opaque ciphertext bytes.  The ciphertext includes a
        timestamp and HMAC so tampering is detected on decryption.

        Requirement 17.8 — encrypt stored credentials at rest.
        """
        plaintext = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return self._get_fernet().encrypt(plaintext)

    def decrypt_credential(self, ciphertext: bytes) -> dict:
        """Decrypt *ciphertext* and deserialize the JSON credential dict.

        Raises ``cryptography.fernet.InvalidToken`` if the ciphertext was
        tampered with or the wrong key is used.

        Requirement 17.9 — decrypt credentials when needed.
        """
        plaintext = self._get_fernet().decrypt(ciphertext)
        return json.loads(plaintext)


# ── Factory ──────────────────────────────────────────────────────────────


def create_key_provider(
    key_provider_type: str,
    kms_key_id: str | None = None,
    boto3_session: "boto3.Session | None" = None,
) -> KeyProvider:
    """Create a ``KeyProvider`` based on the ``auth.encryption.key_provider``
    configuration value.

    Args:
        key_provider_type: ``"keyring"`` or ``"aws_kms"``.
        kms_key_id: Required when *key_provider_type* is ``"aws_kms"``.
        boto3_session: Optional pre-configured boto3 session for KMS.

    Requirement 27.5 — configurable key provider via ``auth.encryption``.
    """
    if key_provider_type == "keyring":
        return KeyringKeyProvider()
    elif key_provider_type == "aws_kms":
        if not kms_key_id:
            raise ValueError(
                "kms_key_id is required when key_provider is 'aws_kms'. "
                "Set auth.encryption.kms_key_id in the configuration."
            )
        return KMSKeyProvider(kms_key_id=kms_key_id, boto3_session=boto3_session)
    else:
        raise ValueError(
            f"Unknown key_provider type: '{key_provider_type}'. "
            "Must be 'keyring' or 'aws_kms'."
        )


def create_encryptor(
    key_provider_type: str,
    kms_key_id: str | None = None,
    boto3_session: "boto3.Session | None" = None,
) -> CredentialEncryptor:
    """Convenience: create a ``CredentialEncryptor`` from config values."""
    provider = create_key_provider(key_provider_type, kms_key_id, boto3_session)
    return CredentialEncryptor(provider)
