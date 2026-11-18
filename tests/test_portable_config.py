"""Offline checks for explicit service settings and safe credential failure."""
import json
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))
from backend import background_auth
from haal_platform.auth import config
from haal_platform.auth.providers.bearer_provider import BearerProvider
from haal_platform.auth.providers.cookie_provider import CookieProvider
from lib import auth_manager


@pytest.fixture
def private_config(tmp_path, monkeypatch):
    path = tmp_path / "private.json"
    path.write_text(json.dumps({"m365": {"tenant_id": "example.org", "sharepoint_url": "https://example.sharepoint.com"},
                                "confluence": {"base_url": "https://example.atlassian.net"},
                                "jira": {"base_url": "https://jira.example.org"}}))
    monkeypatch.setenv("KIRO_CREW_PRIVATE_CONFIG", str(path))
    for name in ("M365_TENANT_ID", "M365_SHAREPOINT_URL", "CONFLUENCE_BASE", "JIRA_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    return path


def test_configured_private_endpoints_are_used_and_host_scoped(private_config, monkeypatch):
    services = auth_manager._build_services()
    assert services["sharepoint"].login_url == "https://example.sharepoint.com"
    assert services["sharepoint"].cookie_domains == ["example.sharepoint.com"]
    assert services["jira"].cookie_domains == ["jira.example.org"]
    assert services["confluence"].cookie_domains == ["example.atlassian.net"]
    monkeypatch.setenv("JIRA_BASE_URL", "https://override.example.org")
    assert auth_manager._build_services()["jira"].login_url == "https://override.example.org"


@pytest.mark.parametrize("url", ["http://example.org", "https://user:password@example.org", "https://example.org?token=x", "//example.org", "https://example.org:9443", "https://[bad"])
def test_invalid_endpoint_does_not_enable_cookie_acquisition(private_config, monkeypatch, url):
    monkeypatch.setenv("JIRA_BASE_URL", url)
    service = auth_manager._build_services()["jira"]
    assert service.login_url is None and service.cookie_domains == []


def test_missing_file_has_no_assumed_private_endpoints(private_config):
    private_config.unlink()
    for name in ("sharepoint", "jira", "confluence"):
        service = auth_manager._build_services()[name]
        assert service.login_url is None
        assert service.cookie_domains == []


@pytest.mark.parametrize("provider_type,service", [(BearerProvider, "teams"), (CookieProvider, "jira")])
def test_missing_configuration_preserves_saved_credential(tmp_path, monkeypatch, provider_type, service):
    monkeypatch.setattr(config, "DEFAULT_TENANT_ID", "")
    provider = provider_type(service, config.AuthServiceConfig(type="bearer" if service == "teams" else "cookie"), tmp_path)
    saved = {"token": "offline-fixture"} if service == "teams" else {"cookies": {"session": "offline-fixture"}}
    monkeypatch.setattr(provider, "_load_saved", lambda: saved)
    monkeypatch.setattr(provider, "probe_validity", lambda _: True)
    assert provider.get_credential() is saved
    deleted = Mock(side_effect=AssertionError("saved credentials must not be deleted"))
    capture = Mock(side_effect=AssertionError("a browser must not open"))
    monkeypatch.setattr(provider, "_delete_saved", deleted)
    monkeypatch.setattr(provider, "_load_from_chrome", capture)
    with pytest.raises(RuntimeError, match="Configure"):
        provider.refresh()
    monkeypatch.setattr(provider, "_load_saved", lambda: None)
    with pytest.raises(RuntimeError, match="Configure"):
        provider.get_credential()
    deleted.assert_not_called()
    capture.assert_not_called()


def test_background_renewal_requires_tenant_before_opening_browser(monkeypatch):
    monkeypatch.setattr(config, "DEFAULT_TENANT_ID", "")
    browser = Mock(side_effect=AssertionError("a browser must not open"))
    monkeypatch.setattr(background_auth, "_playwright", browser)
    with pytest.raises(RuntimeError, match="Configure M365_TENANT_ID"):
        background_auth.acquire_silently(None, "graph", (), {})
    browser.assert_not_called()
