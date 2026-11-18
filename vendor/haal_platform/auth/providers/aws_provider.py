"""AWS boto3/SSO auth provider for Bedrock and other AWS services.

Implements the ``AuthProvider`` protocol for AWS authentication.
Probes validity via ``sts.get_caller_identity()`` and refreshes
via ``aws sso login``.

Requirements: 17.5, 17.7
"""

from __future__ import annotations

import logging
import subprocess
import time
from pathlib import Path

from haal_platform.auth.config import AuthServiceConfig

logger = logging.getLogger(__name__)


class AWSProvider:
    """AWS auth provider using boto3 sessions and SSO.

    Manages AWS credentials for services like Bedrock.  Probes validity
    via ``sts.get_caller_identity()`` and refreshes via
    ``aws sso login --profile <profile>``.

    The ``service_name`` attribute uniquely identifies this provider
    within the Central Authenticator registry.
    """

    def __init__(
        self,
        service_name: str = "bedrock",
        config: AuthServiceConfig | None = None,
        storage_dir: str | Path | None = None,
    ) -> None:
        self.service_name = service_name
        self._config = config
        self._profile = config.profile if config else None
        self._region = config.region if config else None
        self._session = None
        self._login_process: subprocess.Popen[str] | None = None
        self._last_login_start_at = 0.0
        self._login_cooldown_seconds = 60.0

    # ── AuthProvider protocol ─────────────────────────────────────────────

    def get_credential(self) -> dict:
        """Return the current AWS credential information.

        Creates a boto3 session and verifies it via STS.

        Returns:
            ``{"profile": "...", "region": "...", "account_id": "...",
              "arn": "...", "retrieved_at": "..."}``

        Raises:
            RuntimeError: If no valid AWS session could be obtained.
        """
        # Try existing session
        cred = self._build_credential()
        if cred and self.probe_validity(cred):
            logger.debug("%s: existing AWS session is valid", self.service_name)
            return cred

        # Try SSO refresh
        cred = self._refresh_sso()
        if cred and self.probe_validity(cred):
            logger.info("%s: AWS session refreshed via SSO", self.service_name)
            return cred

        raise RuntimeError(
            f"Could not obtain valid AWS credentials for '{self.service_name}'. "
            f"Run 'aws sso login --profile {self._profile or 'default'}' manually."
        )

    def probe_validity(self, credential: dict) -> bool:
        """Test if the AWS credentials are valid via ``sts.get_caller_identity()``.

        Returns True if the STS call succeeds.
        """
        try:
            session = self._get_boto3_session()
            sts = session.client("sts", region_name=self._region)
            identity = sts.get_caller_identity()
            logger.debug(
                "%s: authenticated as %s (account %s)",
                self.service_name,
                identity.get("Arn", "unknown"),
                identity.get("Account", "unknown"),
            )
            return True
        except Exception as exc:
            logger.debug("%s: STS probe failed: %s", self.service_name, exc)
            return False

    def refresh(self) -> dict:
        """Force-refresh AWS credentials via ``aws sso login``.

        Returns:
            A new credential dict.

        Raises:
            RuntimeError: If SSO login fails.
        """
        self._session = None  # Clear cached session

        cred = self._refresh_sso()
        if cred and self.probe_validity(cred):
            return cred

        raise RuntimeError(
            f"Could not refresh AWS credentials for '{self.service_name}'. "
            f"Run 'aws sso login --profile {self._profile or 'default'}' manually."
        )

    def start_login(self) -> bool:
        """Launch ``aws sso login`` in the background if not already running.

        This is intended for long-running processes like the Teams monitor,
        where blocking the main loop on interactive SSO login is worse than
        temporarily degrading AWS-backed features.
        """
        now = time.monotonic()
        profile = self._profile or "default"

        if self._login_process is not None:
            if self._login_process.poll() is None:
                logger.info(
                    "%s: background 'aws sso login --profile %s' is already running",
                    self.service_name,
                    profile,
                )
                return False
            self._login_process = None

        if now - self._last_login_start_at < self._login_cooldown_seconds:
            logger.info(
                "%s: skipping background SSO login; retry cooldown still active",
                self.service_name,
            )
            return False

        creationflags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        try:
            self._login_process = subprocess.Popen(
                ["aws", "sso", "login", "--profile", profile],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL,
                text=True,
                start_new_session=True,
                creationflags=creationflags,
            )
            self._last_login_start_at = now
            self._session = None
            logger.warning(
                "%s: launched background 'aws sso login --profile %s'; monitor will keep polling while AWS auth is unavailable",
                self.service_name,
                profile,
            )
            return True
        except FileNotFoundError:
            logger.error("%s: 'aws' CLI not found on PATH", self.service_name)
        except Exception as exc:
            logger.error("%s: failed to start background SSO login: %s", self.service_name, exc)

        self._last_login_start_at = now
        return False

    # ── boto3 session management ──────────────────────────────────────────

    def get_boto3_session(self) -> "boto3.Session":
        """Return a valid boto3 session.

        This is a convenience method used by the Central Authenticator
        to provide boto3 sessions to AWS-dependent components.
        """
        return self._get_boto3_session()

    def _get_boto3_session(self) -> "boto3.Session":
        """Create or return the cached boto3 session."""
        if self._session is not None:
            return self._session

        import boto3

        kwargs = {}
        if self._profile:
            kwargs["profile_name"] = self._profile
        if self._region:
            kwargs["region_name"] = self._region

        self._session = boto3.Session(**kwargs)
        return self._session

    # ── Internal helpers ──────────────────────────────────────────────────

    def _build_credential(self) -> dict | None:
        """Build a credential dict from the current boto3 session."""
        try:
            session = self._get_boto3_session()
            credentials = session.get_credentials()
            if credentials is None:
                return None

            return {
                "profile": self._profile or "default",
                "region": self._region or session.region_name or "us-east-1",
                "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
        except Exception as exc:
            logger.debug("%s: failed to build credential: %s", self.service_name, exc)
            return None

    def _refresh_sso(self) -> dict | None:
        """Run ``aws sso login`` to refresh SSO credentials."""
        profile = self._profile or "default"
        logger.info("%s: running 'aws sso login --profile %s'...", self.service_name, profile)

        try:
            result = subprocess.run(
                ["aws", "sso", "login", "--profile", profile],
                capture_output=True,
                text=True,
                timeout=300,  # 5 minute timeout for interactive login
            )
            if result.returncode == 0:
                logger.info("%s: SSO login successful", self.service_name)
                # Clear cached session to force re-creation with new credentials
                self._session = None
                return self._build_credential()
            else:
                logger.warning(
                    "%s: 'aws sso login' returned code %d: %s",
                    self.service_name,
                    result.returncode,
                    result.stderr.strip(),
                )
        except FileNotFoundError:
            logger.error("%s: 'aws' CLI not found on PATH", self.service_name)
        except subprocess.TimeoutExpired:
            logger.error("%s: 'aws sso login' timed out", self.service_name)
        except Exception as exc:
            logger.error("%s: SSO login failed: %s", self.service_name, exc)

        return None
