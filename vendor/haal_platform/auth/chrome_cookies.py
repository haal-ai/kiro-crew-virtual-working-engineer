"""Standalone Chrome cookie database reader.

Extracts cookies from Chrome's on-disk SQLite cookie database for use
by cookie-based and bearer-based auth providers as a fallback when saved
credential files are expired.

This module is intentionally standalone — it depends only on the Python
standard library (``sqlite3``, ``shutil``, ``os``, ``pathlib``) and has
no external package requirements.

Chrome encrypts cookie values using platform-specific mechanisms:
- **Windows**: DPAPI (``CryptUnprotectData``) with an AES-GCM layer
  introduced in Chrome 80+.
- **macOS**: Keychain-stored key with AES-CBC (PBKDF2-derived).
- **Linux**: ``secret_storage`` / ``libsecret`` or a hard-coded key
  with AES-CBC (PBKDF2-derived).

When decryption is not possible (missing system libraries, locked
keychain, etc.) the reader falls back to returning only cookies whose
``value`` column is non-empty (plaintext cookies that Chrome stores
for some domains).

Adapted from the productivity-tool ``auth_manager._read_chrome_cookies``
pattern but fully self-contained.
"""

from __future__ import annotations

import logging
import os
import platform
import shutil
import sqlite3
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

# ── Platform-specific Chrome paths ────────────────────────────────────────


def _default_cookie_db_path() -> Path | None:
    """Return the default Chrome or Edge cookie database path for the current OS.
    
    Tries Edge first (since you're using Edge), then falls back to Chrome.
    """
    system = platform.system()

    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA", "")
        if not local:
            return None
        
        # Try Edge first
        edge_network = Path(local) / "Microsoft/Edge/User Data/Default/Network/Cookies"
        if edge_network.exists():
            return edge_network
        edge_legacy = Path(local) / "Microsoft/Edge/User Data/Default/Cookies"
        if edge_legacy.exists():
            return edge_legacy
        
        # Fallback to Chrome
        chrome_network = Path(local) / "Google/Chrome/User Data/Default/Network/Cookies"
        if chrome_network.exists():
            return chrome_network
        chrome_legacy = Path(local) / "Google/Chrome/User Data/Default/Cookies"
        if chrome_legacy.exists():
            return chrome_legacy
        
        return None

    if system == "Darwin":
        home = Path.home()
        # Try Edge first
        edge_path = home / "Library/Application Support/Microsoft Edge/Default/Cookies"
        if edge_path.exists():
            return edge_path
        # Fallback to Chrome
        path = home / "Library/Application Support/Google/Chrome/Default/Cookies"
        return path if path.exists() else None

    # Linux and other Unix-like
    home = Path.home()
    # Try Edge first
    edge_path = home / ".config/microsoft-edge/Default/Cookies"
    if edge_path.exists():
        return edge_path
    # Fallback to Chrome
    path = home / ".config/google-chrome/Default/Cookies"
    if path.exists():
        return path
    # Chromium fallback
    path = home / ".config/chromium/Default/Cookies"
    return path if path.exists() else None


def _default_local_state_path() -> Path | None:
    """Return the Chrome Local State file path (contains encryption key on Windows)."""
    system = platform.system()

    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA", "")
        if not local:
            return None
        path = Path(local) / "Google/Chrome/User Data/Local State"
        return path if path.exists() else None

    if system == "Darwin":
        path = Path.home() / "Library/Application Support/Google/Chrome/Local State"
        return path if path.exists() else None

    path = Path.home() / ".config/google-chrome/Local State"
    if path.exists():
        return path
    path = Path.home() / ".config/chromium/Local State"
    return path if path.exists() else None

def _default_local_state_path() -> Path | None:
    """Return the Chrome or Edge Local State file path (contains encryption key on Windows).
    
    Tries Edge first, then falls back to Chrome.
    """
    system = platform.system()

    if system == "Windows":
        local = os.environ.get("LOCALAPPDATA", "")
        if not local:
            return None
        # Try Edge first
        edge_path = Path(local) / "Microsoft/Edge/User Data/Local State"
        if edge_path.exists():
            return edge_path
        # Fallback to Chrome
        chrome_path = Path(local) / "Google/Chrome/User Data/Local State"
        return chrome_path if chrome_path.exists() else None

    if system == "Darwin":
        edge_path = Path.home() / "Library/Application Support/Microsoft Edge/Local State"
        if edge_path.exists():
            return edge_path
        path = Path.home() / "Library/Application Support/Google/Chrome/Local State"
        return path if path.exists() else None

    edge_path = Path.home() / ".config/microsoft-edge/Local State"
    if edge_path.exists():
        return edge_path
    path = Path.home() / ".config/google-chrome/Local State"
    return path if path.exists() else None


# ── Decryption helpers ────────────────────────────────────────────────────


def _decrypt_windows(encrypted_value: bytes, key: bytes | None = None) -> str | None:
    """Decrypt a Chrome cookie value on Windows.

    Chrome 80+ uses AES-256-GCM with a key stored in Local State
    (itself DPAPI-encrypted).  Older cookies use raw DPAPI.
    """
    if not encrypted_value:
        return None

    # Chrome 80+ AES-GCM: starts with b'v10' or b'v11'
    if encrypted_value[:3] in (b"v10", b"v11") and key is not None:
        try:
            import ctypes
            import ctypes.wintypes

            nonce = encrypted_value[3:15]
            ciphertext = encrypted_value[15:]

            # Use Windows CNG (BCrypt) for AES-GCM decryption
            # Fallback: try with cryptography if available
            try:
                from cryptography.hazmat.primitives.ciphers.aead import AESGCM

                aes = AESGCM(key)
                plaintext = aes.decrypt(nonce, ciphertext, None)
                return plaintext.decode("utf-8", errors="replace")
            except ImportError:
                pass
        except Exception:
            pass

    # Legacy DPAPI decryption
    try:
        import ctypes
        import ctypes.wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        blob_in = DATA_BLOB(len(encrypted_value), ctypes.create_string_buffer(encrypted_value))
        blob_out = DATA_BLOB()

        if ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        ):
            result = ctypes.string_at(blob_out.pbData, blob_out.cbData)
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
            return result.decode("utf-8", errors="replace")
    except Exception:
        pass

    return None


def _get_windows_encryption_key() -> bytes | None:
    """Extract the AES-GCM encryption key from Chrome's Local State file (Windows)."""
    local_state_path = _default_local_state_path()
    if not local_state_path or not local_state_path.exists():
        return None

    try:
        import base64
        import json

        with open(local_state_path, "r", encoding="utf-8") as f:
            local_state = json.load(f)

        encrypted_key_b64 = local_state.get("os_crypt", {}).get("encrypted_key")
        if not encrypted_key_b64:
            return None

        encrypted_key = base64.b64decode(encrypted_key_b64)
        # Remove the 'DPAPI' prefix (5 bytes)
        if encrypted_key[:5] == b"DPAPI":
            encrypted_key = encrypted_key[5:]

        # Decrypt with DPAPI
        import ctypes
        import ctypes.wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", ctypes.wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_char)),
            ]

        blob_in = DATA_BLOB(len(encrypted_key), ctypes.create_string_buffer(encrypted_key))
        blob_out = DATA_BLOB()

        if ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)
        ):
            key = ctypes.string_at(blob_out.pbData, blob_out.cbData)
            ctypes.windll.kernel32.LocalFree(blob_out.pbData)
            return key
    except Exception as exc:
        logger.debug("Could not extract Windows Chrome encryption key: %s", exc)

    return None


def _decrypt_macos(encrypted_value: bytes) -> str | None:
    """Decrypt a Chrome cookie value on macOS using Keychain-derived key."""
    if not encrypted_value or encrypted_value[:3] != b"v10":
        return None

    try:
        import hashlib

        # Get the encryption key from macOS Keychain
        import subprocess

        result = subprocess.run(
            ["security", "find-generic-password", "-w", "-s", "Chrome Safe Storage"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if result.returncode != 0:
            return None

        password = result.stdout.strip()
        # Derive key using PBKDF2
        key = hashlib.pbkdf2_hmac(
            "sha1", password.encode("utf-8"), b"saltysalt", 1003, dklen=16
        )

        # AES-CBC decrypt (IV is 16 bytes of space)
        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from cryptography.hazmat.primitives import padding

            iv = b" " * 16
            cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
            decryptor = cipher.decryptor()
            decrypted = decryptor.update(encrypted_value[3:]) + decryptor.finalize()

            # Remove PKCS7 padding
            unpadder = padding.PKCS7(128).unpadder()
            plaintext = unpadder.update(decrypted) + unpadder.finalize()
            return plaintext.decode("utf-8", errors="replace")
        except ImportError:
            return None
    except Exception:
        return None


def _decrypt_linux(encrypted_value: bytes) -> str | None:
    """Decrypt a Chrome cookie value on Linux."""
    if not encrypted_value or encrypted_value[:3] != b"v11":
        # Try v10 with hard-coded key
        if encrypted_value and encrypted_value[:3] == b"v10":
            pass
        else:
            return None

    try:
        import hashlib

        # Try to get key from libsecret/GNOME Keyring
        password = "peanuts"  # Chrome's default password on Linux
        try:
            import secretstorage

            bus = secretstorage.dbus_init()
            collection = secretstorage.get_default_collection(bus)
            for item in collection.get_all_items():
                if item.get_label() == "Chrome Safe Storage":
                    password = item.get_secret().decode("utf-8")
                    break
        except Exception:
            pass  # Fall back to default password

        key = hashlib.pbkdf2_hmac("sha1", password.encode("utf-8"), b"saltysalt", 1, dklen=16)

        try:
            from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
            from cryptography.hazmat.primitives import padding

            iv = b" " * 16
            cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
            decryptor = cipher.decryptor()
            decrypted = decryptor.update(encrypted_value[3:]) + decryptor.finalize()

            unpadder = padding.PKCS7(128).unpadder()
            plaintext = unpadder.update(decrypted) + unpadder.finalize()
            return plaintext.decode("utf-8", errors="replace")
        except ImportError:
            return None
    except Exception:
        return None


def _decrypt_cookie_value(encrypted_value: bytes, win_key: bytes | None = None) -> str | None:
    """Decrypt a Chrome encrypted cookie value using platform-appropriate method."""
    system = platform.system()

    if system == "Windows":
        return _decrypt_windows(encrypted_value, key=win_key)
    elif system == "Darwin":
        return _decrypt_macos(encrypted_value)
    else:
        return _decrypt_linux(encrypted_value)


# ── Public API ────────────────────────────────────────────────────────────


def read_chrome_cookies(
    domains: list[str],
    *,
    cookie_db_path: Path | str | None = None,
) -> dict[str, str]:
    """Extract cookies from Chrome's cookie database for the given domains.

    Args:
        domains: List of domain substrings to match (e.g. ``["sharepoint.com"]``).
        cookie_db_path: Override path to the Chrome cookie DB file.
            If ``None``, the platform default is used.

    Returns:
        A ``{cookie_name: cookie_value}`` dict.  Only cookies with a
        non-empty value (plaintext or successfully decrypted) are included.
    """
    db_path = Path(cookie_db_path) if cookie_db_path else _default_cookie_db_path()
    if db_path is None or not db_path.exists():
        logger.debug("Chrome cookie database not found")
        return {}

    # Copy the DB to a temp file to avoid locking issues while Chrome is running
    tmp_fd, tmp_path_str = tempfile.mkstemp(suffix=".db", prefix="se_chrome_cookies_")
    tmp_path = Path(tmp_path_str)
    os.close(tmp_fd)

    try:
        shutil.copy2(str(db_path), str(tmp_path))
    except Exception as exc:
        logger.warning("Could not copy Chrome cookie DB: %s", exc)
        tmp_path.unlink(missing_ok=True)
        return {}

    # Get Windows encryption key if needed
    win_key = None
    if platform.system() == "Windows":
        win_key = _get_windows_encryption_key()

    cookies: dict[str, str] = {}
    try:
        conn = sqlite3.connect(str(tmp_path))
        conn.row_factory = sqlite3.Row

        for domain in domains:
            try:
                rows = conn.execute(
                    "SELECT name, value, encrypted_value FROM cookies "
                    "WHERE host_key LIKE ?",
                    (f"%{domain}%",),
                ).fetchall()
            except sqlite3.OperationalError:
                # Older Chrome versions may not have encrypted_value column
                rows = conn.execute(
                    "SELECT name, value FROM cookies WHERE host_key LIKE ?",
                    (f"%{domain}%",),
                ).fetchall()

            for row in rows:
                name = row["name"]
                value = row["value"]

                # Prefer plaintext value if available
                if value:
                    cookies[name] = value
                    continue

                # Try to decrypt the encrypted value
                encrypted = row["encrypted_value"] if "encrypted_value" in row.keys() else None
                if encrypted:
                    decrypted = _decrypt_cookie_value(encrypted, win_key=win_key)
                    if decrypted:
                        cookies[name] = decrypted

        conn.close()
    except Exception as exc:
        logger.warning("Chrome cookie DB read error: %s", exc)
    finally:
        tmp_path.unlink(missing_ok=True)

    logger.debug("Read %d cookies for domains %s from Chrome", len(cookies), domains)
    return cookies
