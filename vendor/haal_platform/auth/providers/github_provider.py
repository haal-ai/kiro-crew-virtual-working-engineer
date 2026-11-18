"""GitHub CLI/token auth provider.

Implements the ``AuthProvider`` protocol for GitHub authentication.
Uses the ``gh`` CLI tool for token management and probes validity
via ``GET /user`` on the GitHub API.

Requirements: 17.5, 17.7
"""

from __future__ import annotations

import json
import logging
import subprocess
import time
from pathlib import Path

import requests

from haal_platform.auth.config import AuthServiceConfig

logger = logging.getLogger(__name__)

GITHUB_API_BASE = "https://api.github.com"


class GitHubProvider:
    """GitHub auth provider using the ``gh`` CLI.

    Obtains GitHub bearer tokens via the ``gh auth token`` command.
    Probes validity via ``GET /user`` on the GitHub API.

    The ``service_name`` attribute uniquely identifies this provider
    within the Central Authenticator registry.
    """

    def __init__(
        self,
        service_name: str = "github",
        config: AuthServiceConfig | None = None,
        storage_dir: str | Path | None = None,
    ) -> None:
        self.service_name = service_name
        self._config = config
        self._storage_dir = Path(storage_dir) if storage_dir else None
        if self._storage_dir:
            self._storage_dir.mkdir(parents=True, exist_ok=True)

    # ── AuthProvider protocol ─────────────────────────────────────────────

    def get_credential(self) -> dict:
        """Return the current GitHub token credential.

        Tries: saved file → ``gh auth token`` CLI command.

        Returns:
            ``{"token": "<github_token>", "retrieved_at": "<iso>"}``

        Raises:
            RuntimeError: If no valid token could be obtained.
        """
        # Try saved file first
        cred = self._load_saved()
        if cred and self.probe_validity(cred):
            logger.debug("%s: saved token is valid", self.service_name)
            return cred

        # Try gh CLI
        cred = self._get_token_from_gh_cli()
        if cred and self.probe_validity(cred):
            logger.info("%s: token from gh CLI is valid", self.service_name)
            self._save(cred)
            return cred

        raise RuntimeError(
            f"Could not obtain a valid GitHub token for '{self.service_name}'. "
            "Ensure the 'gh' CLI is installed and authenticated (run 'gh auth login')."
        )

    def probe_validity(self, credential: dict) -> bool:
        """Test if the GitHub token is valid via ``GET /user``.

        Returns True if the GitHub API returns HTTP 200.
        """
        token = credential.get("token")
        if not token:
            return False

        try:
            resp = requests.get(
                f"{GITHUB_API_BASE}/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                },
                timeout=15,
            )
            if resp.status_code == 200:
                user_data = resp.json()
                logger.debug(
                    "%s: authenticated as %s",
                    self.service_name,
                    user_data.get("login", "unknown"),
                )
                return True
            return False
        except requests.RequestException as exc:
            logger.debug("%s: probe failed: %s", self.service_name, exc)
            return False

    def refresh(self) -> dict:
        """Force-refresh the GitHub token via ``gh auth token``.

        If the ``gh`` CLI token is expired, attempts ``gh auth login``
        to re-authenticate.
        """
        self._delete_saved()

        # Try getting a fresh token from gh CLI
        cred = self._get_token_from_gh_cli()
        if cred and self.probe_validity(cred):
            self._save(cred)
            return cred

        # Token from gh CLI is invalid — try refreshing via gh auth login
        logger.info("%s: gh token invalid, attempting 'gh auth login'...", self.service_name)
        try:
            result = subprocess.run(
                ["gh", "auth", "login", "--web"],
                capture_output=True,
                text=True,
                timeout=300,  # 5 minute timeout for interactive login
            )
            if result.returncode == 0:
                cred = self._get_token_from_gh_cli()
                if cred and self.probe_validity(cred):
                    self._save(cred)
                    return cred
        except FileNotFoundError:
            logger.error("%s: 'gh' CLI not found on PATH", self.service_name)
        except subprocess.TimeoutExpired:
            logger.error("%s: 'gh auth login' timed out", self.service_name)
        except Exception as exc:
            logger.error("%s: 'gh auth login' failed: %s", self.service_name, exc)

        raise RuntimeError(
            f"Could not refresh GitHub token for '{self.service_name}'. "
            "Run 'gh auth login' manually."
        )

    # ── Internal helpers ──────────────────────────────────────────────────

    @property
    def _token_file(self) -> Path | None:
        if self._storage_dir:
            return self._storage_dir / f"{self.service_name}_token.json"
        return None

    def _load_saved(self) -> dict | None:
        """Load token from the saved JSON file."""
        path = self._token_file
        if path is None or not path.exists():
            return None
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("token"):
                return data
        except Exception as exc:
            logger.debug("%s: failed to load saved token: %s", self.service_name, exc)
        return None

    def _save(self, credential: dict) -> None:
        """Persist the token to disk."""
        path = self._token_file
        if path is None:
            return
        credential.setdefault("retrieved_at", time.strftime("%Y-%m-%dT%H:%M:%S"))
        path.write_text(json.dumps(credential, indent=2), encoding="utf-8")

    def _delete_saved(self) -> None:
        """Remove the saved token file."""
        path = self._token_file
        if path is not None:
            path.unlink(missing_ok=True)

    def _get_token_from_gh_cli(self) -> dict | None:
        """Extract the current token from the ``gh`` CLI."""
        try:
            result = subprocess.run(
                ["gh", "auth", "token"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            if result.returncode == 0:
                token = result.stdout.strip()
                if token:
                    return {
                        "token": token,
                        "source": "gh_cli",
                        "retrieved_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    }
        except FileNotFoundError:
            logger.debug("%s: 'gh' CLI not found on PATH", self.service_name)
        except subprocess.TimeoutExpired:
            logger.debug("%s: 'gh auth token' timed out", self.service_name)
        except Exception as exc:
            logger.debug("%s: 'gh auth token' failed: %s", self.service_name, exc)

        return None
