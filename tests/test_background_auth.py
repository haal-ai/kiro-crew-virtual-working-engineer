"""Offline coverage for app-owned Microsoft background credential renewal."""
from __future__ import annotations

import base64
import json
import socket
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

from backend import background_auth
from haal_platform.auth.providers.bearer_provider import BearerProvider


def jwt(resource="graph", scopes=("Mail.Read",), *, expired=False):
    audience = {
        "graph": "https://graph.microsoft.com",
        "outlook": "https://outlook.office.com",
    }[resource]
    claims = {
        "aud": audience,
        "exp": int(time.time()) + (-3600 if expired else 3600),
        "scp": " ".join(scopes),
    }
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return "eyJhbGciOiJub25lIn0." + payload + ".offline-signature"


def credential(graph=None, outlook=None):
    tokens = {}
    if graph is not None:
        tokens["graph"] = graph
    if outlook is not None:
        tokens["outlook"] = outlook
    result = {"tokens": tokens}
    if graph is not None:
        result["token"] = graph
    return result


class FakeProvider:
    def __init__(self, saved=None, service="outlook"):
        self.service_name = service
        self._config = types.SimpleNamespace(login_url="https://teams.microsoft.com")
        self._storage_dir = Path("/offline-test-must-not-read-credentials")
        self._cdp_profile_dir = self._storage_dir / "chrome_cdp_profile"
        self._save_sso_session = Mock(return_value=1)
        self._load_sso_session = Mock(return_value=[])
        self._load_saved = Mock(return_value=saved)
        self._save = Mock()
        self._delete_saved = Mock()
        self.probe_validity = Mock(return_value=True)
        self.refresh = Mock(side_effect=AssertionError("legacy visible refresh invoked"))
        self.get_credential = Mock(side_effect=AssertionError("legacy capture invoked"))


class FakeBroker:
    """Model the pinned broker's refresh-then-get fallback and persistence."""

    def __init__(self, provider, cached=None):
        self._providers = {provider.service_name: provider}
        self._registry = {}
        self.persisted = []
        if cached is not None:
            self._registry[provider.service_name] = types.SimpleNamespace(
                provider=provider, credential=cached)

    def force_refresh(self, service):
        provider = self._providers[service]
        try:
            renewed = provider.refresh()
        except Exception:
            renewed = provider.get_credential()
        self._registry[service] = types.SimpleNamespace(
            provider=provider, credential=renewed)
        self.persisted.append((service, renewed))
        return renewed


class BackgroundAuthTests(unittest.TestCase):
    def setUp(self):
        # Every test is offline, including failures. A missed acquisition mock
        # must fail before a browser driver, network client, or subprocess runs.
        forbidden = AssertionError("real network/browser/process use is forbidden")
        self.guards = [
            patch("haal_platform.auth.config.DEFAULT_TENANT_ID", "example.org"),
            patch.object(socket, "socket", side_effect=forbidden),
            patch.object(subprocess, "Popen", side_effect=forbidden),
            patch.object(subprocess, "run", side_effect=forbidden),
            patch("requests.sessions.Session.request", side_effect=forbidden),
        ]
        for guard in self.guards:
            guard.start()
            self.addCleanup(guard.stop)

    def adapter(self, cached=None, saved=None):
        provider = FakeProvider(saved)
        broker = FakeBroker(provider, cached)
        adapter = background_auth.MicrosoftProvider(provider, broker)
        broker._providers[provider.service_name] = adapter
        if provider.service_name in broker._registry:
            broker._registry[provider.service_name].provider = adapter
        return adapter, provider, broker

    def test_valid_requested_resource_uses_broker_cache_without_browser(self):
        graph = jwt(scopes=("Mail.Read", "Chat.Read"))
        cached = credential(graph=graph)
        adapter, provider, _ = self.adapter(cached, saved=credential(jwt(expired=True)))
        adapter.begin_request("graph", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently") as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = adapter.get_credential()

        self.assertEqual(result["tokens"]["graph"], graph)
        silent.assert_not_called()
        interactive.assert_not_called()
        provider._load_saved.assert_not_called()
        provider.get_credential.assert_not_called()

    def test_top_level_valid_graph_token_is_reused(self):
        graph = jwt()
        cached = {"token": graph}
        adapter, _, _ = self.adapter(cached)
        adapter.begin_request("graph", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently") as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = adapter.get_credential()

        self.assertEqual(result.get("tokens", {}).get("graph", result["token"]), graph)
        silent.assert_not_called()
        interactive.assert_not_called()

    def test_missing_resource_is_acquired_silently_and_preserves_graph(self):
        graph = jwt(scopes=("Chat.Read", "OnlineMeetings.Read"))
        exchange = jwt("outlook")
        cached = credential(graph=graph)
        adapter, provider, _ = self.adapter(cached)
        adapter.begin_request("outlook", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently", return_value=exchange) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = adapter.ensure_resource_credential(cached, "outlook", ("Mail.Read",))

        self.assertEqual(result["tokens"]["outlook"], exchange)
        self.assertEqual(result["tokens"]["graph"], graph)
        self.assertEqual(result["token"], graph)
        self.assertEqual(silent.call_count, 1)
        self.assertEqual(silent.call_args.args[:3], (provider, "outlook", ("Mail.Read",)))
        interactive.assert_not_called()

    def test_expired_requested_resource_is_renewed_without_visible_capture(self):
        expired = jwt(expired=True)
        fresh = jwt()
        exchange = jwt("outlook")
        adapter, _, broker = self.adapter(credential(expired, exchange))
        adapter.begin_request("graph", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently", return_value=fresh) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = broker.force_refresh("outlook")

        self.assertEqual(result["tokens"]["graph"], fresh)
        self.assertEqual(result["token"], fresh)
        self.assertEqual(result["tokens"]["outlook"], exchange)
        self.assertEqual(broker._registry["outlook"].credential, result)
        self.assertEqual(broker.persisted, [("outlook", result)])
        silent.assert_called_once()
        interactive.assert_not_called()

    def test_insufficient_scopes_trigger_silent_resource_renewal(self):
        old = jwt(scopes=("User.Read",))
        fresh = jwt(scopes=("User.Read", "ChannelMessage.Read.All"))
        cached = credential(old)
        adapter, _, _ = self.adapter(cached)
        scopes = ("ChannelMessage.Read.All",)
        adapter.begin_request("graph", scopes)

        with patch.object(background_auth, "acquire_silently", return_value=fresh) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = adapter.ensure_resource_credential(cached, "graph", scopes)

        self.assertEqual(result["tokens"]["graph"], fresh)
        self.assertEqual(silent.call_count, 1)
        self.assertEqual(silent.call_args.args[1:3], ("graph", scopes))
        interactive.assert_not_called()

    def test_refresh_forces_current_resource_even_when_cached_token_is_valid(self):
        graph = jwt(scopes=("Chat.Read",))
        exchange = jwt("outlook")
        fresh_exchange = jwt("outlook", ("Mail.Read", "Mail.ReadWrite"))
        cached = credential(graph, exchange)
        adapter, provider, broker = self.adapter(cached)
        adapter.begin_request("outlook", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently", return_value=fresh_exchange) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = broker.force_refresh("outlook")

        self.assertEqual(result["tokens"]["outlook"], fresh_exchange)
        self.assertEqual(result["tokens"]["graph"], graph)
        self.assertEqual(result["token"], graph)
        self.assertEqual(silent.call_args.args[:3], (provider, "outlook", ("Mail.Read",)))
        interactive.assert_not_called()

    def test_explicit_sign_in_requirement_opens_interactive_capture_once(self):
        fresh = jwt()
        adapter, provider, broker = self.adapter(credential(jwt(expired=True)))
        adapter.begin_request("graph", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently",
                          side_effect=background_auth.SignInRequired("login_required")) as silent, patch.object(
                background_auth, "acquire_interactively", return_value=fresh) as interactive:
            result = broker.force_refresh("outlook")

        self.assertEqual(result["tokens"]["graph"], fresh)
        silent.assert_called_once()
        interactive.assert_called_once()
        self.assertEqual(interactive.call_args.args[:3], (provider, "graph", ("Mail.Read",)))

    def test_transient_refresh_failure_survives_broker_fallback_without_popup(self):
        error = background_auth.BackgroundAuthError("silent renewal timed out")
        adapter, _, broker = self.adapter(credential(jwt()))
        adapter.begin_request("graph", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently", side_effect=error) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                broker.force_refresh("outlook")

        self.assertIs(caught.exception, error)
        silent.assert_called_once()
        interactive.assert_not_called()
        self.assertEqual(broker.persisted, [])

    def test_interactive_failure_is_not_repeated_by_broker_get_fallback(self):
        error = background_auth.BackgroundAuthError("sign-in was not completed")
        adapter, _, broker = self.adapter(credential(jwt(expired=True)))
        adapter.begin_request("graph", ())

        with patch.object(background_auth, "acquire_silently",
                          side_effect=background_auth.SignInRequired("interaction_required")) as silent, patch.object(
                background_auth, "acquire_interactively", side_effect=error) as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                broker.force_refresh("outlook")

        self.assertIs(caught.exception, error)
        silent.assert_called_once()
        interactive.assert_called_once()
        self.assertEqual(broker.persisted, [])

    def test_next_request_can_retry_after_prior_refresh_failure(self):
        fresh = jwt()
        adapter, _, broker = self.adapter(credential(jwt(expired=True)))
        adapter.begin_request("graph", ())

        with patch.object(background_auth, "acquire_silently", side_effect=[
                background_auth.BackgroundAuthError("temporary offline failure"), fresh]) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError):
                broker.force_refresh("outlook")
            adapter.begin_request("graph", ())
            result = broker.force_refresh("outlook")

        self.assertEqual(result["tokens"]["graph"], fresh)
        self.assertEqual(silent.call_count, 2)
        interactive.assert_not_called()

    def test_saved_credential_is_used_only_when_broker_has_no_entry(self):
        graph = jwt()
        adapter, provider, _ = self.adapter(saved=credential(graph))
        adapter.begin_request("graph", ("Mail.Read",))

        with patch.object(background_auth, "acquire_silently") as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = adapter.get_credential()

        self.assertEqual(result["tokens"]["graph"], graph)
        provider._load_saved.assert_called_once()
        silent.assert_not_called()
        interactive.assert_not_called()

    def test_unmodified_provider_attributes_delegate(self):
        adapter, provider, _ = self.adapter()
        self.assertIs(adapter._config, provider._config)
        self.assertIs(adapter.probe_validity, provider.probe_validity)

    def test_installer_wraps_only_microsoft_bearers_and_updates_registry_link(self):
        def bearer(service):
            provider = object.__new__(BearerProvider)
            provider.service_name = service
            provider._config = types.SimpleNamespace(login_url="https://teams.microsoft.com")
            provider._storage_dir = Path("/offline-test-must-not-read-credentials")
            return provider

        microsoft = bearer("outlook")
        non_microsoft = bearer("bitbucket")
        cookie = types.SimpleNamespace(service_name="sharepoint")
        cached = credential(jwt())
        entry = types.SimpleNamespace(provider=microsoft, credential=cached)
        broker = types.SimpleNamespace(
            _providers={"outlook": microsoft, "bitbucket": non_microsoft, "sharepoint": cookie},
            _registry={"outlook": entry},
        )

        background_auth.install_providers(broker)
        wrapped = broker._providers["outlook"]
        background_auth.install_providers(broker)

        self.assertIsInstance(wrapped, background_auth.MicrosoftProvider)
        self.assertIs(broker._providers["outlook"], wrapped)
        self.assertIs(entry.provider, wrapped)
        self.assertIs(entry.credential, cached)
        self.assertIs(broker._providers["bitbucket"], non_microsoft)
        self.assertIs(broker._providers["sharepoint"], cookie)


    def browser(self, result_url):
        from unittest.mock import MagicMock

        page = types.SimpleNamespace(
            url=result_url, main_frame=object(), on=Mock(), goto=Mock(),
            wait_for_timeout=Mock(), bring_to_front=Mock())
        context = types.SimpleNamespace(new_page=Mock(return_value=page), add_cookies=Mock(), close=Mock())
        chromium = types.SimpleNamespace(launch_persistent_context=Mock(return_value=context))
        driver = MagicMock()
        driver.__enter__.return_value = types.SimpleNamespace(chromium=chromium)
        return driver, chromium, context, page

    def test_silent_acquisition_launches_owned_chrome_headlessly_without_focus(self):
        from urllib.parse import parse_qs, urlsplit

        provider = FakeProvider(service="teams")
        fresh = jwt()
        driver, chromium, context, page = self.browser(
            "https://teams.microsoft.com/#access_token=" + fresh)
        with patch.object(background_auth, "_playwright", return_value=driver):
            result = background_auth.acquire_silently(provider, "graph", ("Mail.Read",), {})

        self.assertEqual(result, fresh)
        launch = chromium.launch_persistent_context.call_args.kwargs
        self.assertTrue(launch["headless"])
        self.assertEqual(launch["channel"], "chrome")
        self.assertEqual(launch["user_data_dir"], str(provider._cdp_profile_dir))
        self.assertGreater(launch["timeout"], 0)
        self.assertLessEqual(launch["timeout"], background_auth.SILENT_TIMEOUT_MS)
        query = parse_qs(urlsplit(page.goto.call_args.args[0]).query)
        self.assertEqual(query["prompt"], ["none"])
        self.assertEqual(query["resource"], ["https://graph.microsoft.com"])
        page.bring_to_front.assert_not_called()
        provider._save_sso_session.assert_called_once_with(context)
        context.close.assert_called_once()

    def test_oauth_sign_in_error_is_explicit_and_closes_hidden_browser(self):
        provider = FakeProvider(service="teams")
        driver, _, context, page = self.browser(
            "https://teams.microsoft.com/#error=login_required&error_description=AADSTS50058")
        with patch.object(background_auth, "_playwright", return_value=driver):
            with self.assertRaises(background_auth.SignInRequired):
                background_auth.acquire_silently(provider, "graph", (), {})

        page.bring_to_front.assert_not_called()
        provider._save_sso_session.assert_not_called()
        context.close.assert_called_once()

    def test_oauth_permission_error_does_not_request_sign_in(self):
        provider = FakeProvider(service="teams")
        driver, _, context, page = self.browser(
            "https://teams.microsoft.com/#error=consent_required")
        with patch.object(background_auth, "_playwright", return_value=driver):
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                background_auth.acquire_silently(provider, "graph", (), {})

        self.assertNotIsInstance(caught.exception, background_auth.SignInRequired)
        page.bring_to_front.assert_not_called()
        provider._save_sso_session.assert_not_called()
        context.close.assert_called_once()

    def test_oauth_rejects_wrong_audience_and_missing_scopes_without_sign_in(self):
        cases = [
            jwt("outlook"),
            jwt(scopes=("User.Read",)),
            "not-a-jwt",
        ]
        for token in cases:
            with self.subTest(token_kind=token.split(".")[-1]):
                provider = FakeProvider(service="teams")
                driver, _, context, page = self.browser(
                    "https://teams.microsoft.com/#access_token=" + token)
                with patch.object(background_auth, "_playwright", return_value=driver):
                    with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                        background_auth.acquire_silently(provider, "graph", ("Mail.Read",), {})

                self.assertNotIsInstance(caught.exception, background_auth.SignInRequired)
                page.bring_to_front.assert_not_called()
                provider._save_sso_session.assert_not_called()
                context.close.assert_called_once()

    def test_silent_deadline_is_bounded_and_closes_browser(self):
        provider = FakeProvider(service="teams")
        driver, chromium, context, page = self.browser("https://teams.microsoft.com")
        clock = types.SimpleNamespace(seconds=0.0)

        def wait(milliseconds):
            clock.seconds += milliseconds / 1000

        page.wait_for_timeout.side_effect = wait
        with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                background_auth, "SILENT_TIMEOUT_MS", 500), patch.object(
                background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                background_auth.acquire_silently(provider, "graph", (), {})

        self.assertNotIsInstance(caught.exception, background_auth.SignInRequired)
        self.assertLessEqual(chromium.launch_persistent_context.call_args.kwargs["timeout"], 500)
        self.assertLessEqual(page.goto.call_args.kwargs["timeout"], 500)
        self.assertLessEqual(clock.seconds, 0.5)
        self.assertLessEqual(page.wait_for_timeout.call_count, 4)
        page.bring_to_front.assert_not_called()
        context.close.assert_called_once()

    def test_browser_failure_redacts_urls_and_does_not_request_sign_in(self):
        provider = FakeProvider(service="teams")
        driver, chromium, context, page = self.browser("https://teams.microsoft.com")
        secret = "offline-sensitive-fixture"
        chromium.launch_persistent_context.side_effect = RuntimeError(
            "https://teams.microsoft.com/#access_token=" + secret)
        with patch.object(background_auth, "_playwright", return_value=driver):
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                background_auth.acquire_silently(provider, "graph", (), {})

        self.assertNotIsInstance(caught.exception, background_auth.SignInRequired)
        self.assertNotIn(secret, str(caught.exception))
        self.assertNotIn("access_token", str(caught.exception))
        page.bring_to_front.assert_not_called()
        context.close.assert_not_called()

    def test_redirect_navigation_error_can_still_return_captured_oauth_result(self):
        provider = FakeProvider(service="teams")
        fresh = jwt()
        driver, _, context, page = self.browser(
            "https://teams.microsoft.com/#access_token=" + fresh)
        page.goto.side_effect = RuntimeError("navigation aborted during redirect")
        with patch.object(background_auth, "_playwright", return_value=driver):
            result = background_auth.acquire_silently(provider, "graph", (), {})

        self.assertEqual(result, fresh)
        page.bring_to_front.assert_not_called()
        context.close.assert_called_once()

    def test_adapter_rejects_invalid_renewed_token_without_interactive_fallback(self):
        adapter, provider, broker = self.adapter(credential(jwt(expired=True)))
        adapter.begin_request("graph", ("Mail.Read",))
        with patch.object(background_auth, "acquire_silently", return_value="not-a-jwt") as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError):
                broker.force_refresh("outlook")

        silent.assert_called_once()
        interactive.assert_not_called()
        provider._save.assert_not_called()
        self.assertEqual(broker.persisted, [])


    def test_cancelled_sign_in_is_not_reopened_by_later_token_lookup_in_operation(self):
        error = background_auth.BackgroundAuthError("sign-in was not completed")
        adapter, _, broker = self.adapter(credential(jwt(expired=True)))
        adapter.begin_request("graph", ())
        with patch.object(background_auth, "acquire_silently",
                          side_effect=background_auth.SignInRequired("login_required")) as silent, patch.object(
                background_auth, "acquire_interactively", side_effect=error) as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError):
                broker.force_refresh("outlook")
            # begin_request also runs for subsequent lookups within a single
            # daily-brief subprocess. Cancellation must not reopen the window.
            adapter.begin_request("outlook", ("Mail.Read",))
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                broker.force_refresh("outlook")

        self.assertIs(caught.exception, error)
        self.assertEqual(silent.call_count, 2)
        interactive.assert_called_once()
        self.assertEqual(broker.persisted, [])


    def spa_browser(self, url="https://outlook.office.com/mail"):
        provider = FakeProvider(service="outlook")
        provider._config.login_url = "https://outlook.office.com/mail"
        provider._config.token_domains = {"graph": "graph.microsoft.com"}
        provider._make_token_request_handler = types.MethodType(
            BearerProvider._make_token_request_handler, provider)
        driver, chromium, context, page = self.browser(url)
        events = {}
        page.on.side_effect = lambda name, callback: events.__setitem__(name, callback)
        page.locator = Mock(return_value=types.SimpleNamespace(
            first=types.SimpleNamespace(is_visible=Mock(return_value=False))))
        clock = types.SimpleNamespace(seconds=0.0)
        page.wait_for_timeout.side_effect = lambda ms: setattr(
            clock, "seconds", clock.seconds + ms / 1000)
        return provider, driver, chromium, context, page, events, clock

    def test_outlook_graph_renews_from_own_service_page_without_oauth_redirect_guess(self):
        provider, driver, chromium, context, page, events, clock = self.spa_browser()
        fresh = jwt(scopes=("Mail.Read", "Chat.Read"))

        def navigate(*args, **kwargs):
            events["request"](types.SimpleNamespace(
                headers={"authorization": "Bearer " + fresh},
                url="https://graph.microsoft.com/v1.0/me/messages"))

        page.goto.side_effect = navigate
        with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
            result = background_auth.acquire_silently(provider, "graph", ("Mail.Read",), {})

        self.assertEqual(result, fresh)
        self.assertEqual(page.goto.call_args.args[0], provider._config.login_url)
        self.assertTrue(chromium.launch_persistent_context.call_args.kwargs["headless"])
        page.bring_to_front.assert_not_called()
        provider._save_sso_session.assert_called_once_with(context)
        context.close.assert_called_once()

    def test_outlook_spa_ignores_rejected_cached_token_until_new_token_is_captured(self):
        provider, driver, _, context, page, events, clock = self.spa_browser()
        rejected = jwt(scopes=("Mail.Read", "User.Read"))
        fresh = jwt(scopes=("Mail.Read", "Chat.Read"))

        def emit(token):
            events["request"](types.SimpleNamespace(
                headers={"authorization": "Bearer " + token},
                url="https://graph.microsoft.com/v1.0/me"))

        page.goto.side_effect = lambda *args, **kwargs: emit(rejected)

        def wait(milliseconds):
            self.assertFalse(provider._save_sso_session.called)
            clock.seconds += milliseconds / 1000
            emit(fresh)

        page.wait_for_timeout.side_effect = wait
        with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
            result = background_auth.acquire_silently(
                provider, "graph", ("Mail.Read",), credential(rejected), rejected_token=rejected)

        self.assertEqual(result, fresh)
        page.wait_for_timeout.assert_called_once()
        page.bring_to_front.assert_not_called()
        context.close.assert_called_once()

    def test_stable_microsoft_sign_in_form_requests_interaction_without_focusing_hidden_browser(self):
        provider, driver, _, context, page, _, clock = self.spa_browser(
            "https://login.microsoftonline.com/common/login")
        page.locator.return_value.first.is_visible.return_value = True
        with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                background_auth, "SILENT_TIMEOUT_MS", 6000), patch.object(
                background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
            with self.assertRaises(background_auth.SignInRequired):
                background_auth.acquire_silently(provider, "graph", (), {})

        self.assertGreaterEqual(clock.seconds, 5)
        self.assertLess(clock.seconds, 6)
        page.bring_to_front.assert_not_called()
        context.close.assert_called_once()

    def test_redirect_without_visible_microsoft_challenge_does_not_open_sign_in(self):
        cases = [
            ("https://unrelated.example/login", True),
            ("https://login.microsoftonline.com/common/login", False),
        ]
        for url, visible in cases:
            with self.subTest(url=url, visible=visible):
                provider, driver, _, context, page, _, clock = self.spa_browser(url)
                page.locator.return_value.first.is_visible.return_value = visible
                with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                        background_auth, "SILENT_TIMEOUT_MS", 500), patch.object(
                        background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
                    with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                        background_auth.acquire_silently(provider, "graph", (), {})

                self.assertNotIsInstance(caught.exception, background_auth.SignInRequired)
                page.bring_to_front.assert_not_called()
                context.close.assert_called_once()

    def test_cancellation_is_shared_across_microsoft_providers_in_same_operation(self):
        error = background_auth.BackgroundAuthError("sign-in was not completed")
        outlook, _, broker = self.adapter(credential(jwt(expired=True)))
        calendar_provider = FakeProvider(service="calendar")
        calendar = background_auth.MicrosoftProvider(calendar_provider, broker)
        broker._providers["calendar"] = calendar
        broker._registry["calendar"] = types.SimpleNamespace(
            credential=credential(jwt(expired=True)), provider=calendar)
        outlook.begin_request("graph", ())
        calendar.begin_request("graph", ())

        with patch.object(background_auth, "acquire_silently",
                          side_effect=background_auth.SignInRequired("login_required")) as silent, patch.object(
                background_auth, "acquire_interactively", side_effect=error) as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError):
                broker.force_refresh("outlook")
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                broker.force_refresh("calendar")

        self.assertIs(caught.exception, error)
        self.assertEqual(silent.call_count, 2)
        interactive.assert_called_once()
        self.assertEqual(broker.persisted, [])

    def test_rejected_current_resource_is_forwarded_without_discarding_other_tokens(self):
        graph = jwt(scopes=("Chat.Read",))
        rejected = jwt("outlook")
        fresh = jwt("outlook", ("Mail.Read", "Mail.ReadWrite"))
        adapter, _, broker = self.adapter(credential(graph, rejected))
        adapter.begin_request("outlook", ("Mail.Read",))
        adapter.reject_current()

        with patch.object(background_auth, "acquire_silently", return_value=fresh) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = broker.force_refresh("outlook")

        self.assertEqual(silent.call_args.kwargs, {"rejected_token": rejected})
        self.assertEqual(result["tokens"]["outlook"], fresh)
        self.assertEqual(result["tokens"]["graph"], graph)
        self.assertEqual(result["token"], graph)
        interactive.assert_not_called()

    def test_rejected_token_cannot_be_returned_as_successful_renewal(self):
        rejected = jwt()
        adapter, provider, broker = self.adapter(credential(rejected))
        adapter.begin_request("graph", ("Mail.Read",))
        adapter.reject_current()

        with patch.object(background_auth, "acquire_silently", return_value=rejected) as silent, patch.object(
                background_auth, "acquire_interactively") as interactive:
            with self.assertRaises(background_auth.BackgroundAuthError):
                broker.force_refresh("outlook")

        silent.assert_called_once()
        interactive.assert_not_called()
        provider._save.assert_not_called()
        self.assertEqual(broker.persisted, [])


    def test_hidden_acquisition_reuses_only_mocked_platform_sso_cookies(self):
        provider = FakeProvider(service="teams")
        cookies = [{"name": "offline-fixture", "value": "fake", "domain": ".login.microsoftonline.com",
                    "path": "/"}]
        provider._load_sso_session.return_value = cookies
        fresh = jwt()
        driver, _, context, page = self.browser(
            "https://teams.microsoft.com/#access_token=" + fresh)

        with patch.object(background_auth, "_playwright", return_value=driver):
            result = background_auth.acquire_silently(provider, "graph", (), {})

        self.assertEqual(result, fresh)
        provider._load_sso_session.assert_called_once()
        context.add_cookies.assert_called_once_with(cookies)
        page.bring_to_front.assert_not_called()
        context.close.assert_called_once()

    def test_interactive_helper_uses_owned_visible_chrome_and_registered_redirect(self):
        import io
        from urllib.parse import parse_qs, urlsplit

        provider = FakeProvider(service="teams")
        fresh = jwt()
        driver, chromium, context, page = self.browser(
            "https://teams.microsoft.com/#access_token=" + fresh)
        output = io.StringIO()

        with patch.object(background_auth, "_playwright", return_value=driver), patch(
                "sys.stdout", output):
            result = background_auth.acquire_interactively(provider, "graph", (), {})

        self.assertEqual(result, fresh)
        launch = chromium.launch_persistent_context.call_args.kwargs
        self.assertFalse(launch["headless"])
        self.assertEqual(launch["channel"], "chrome")
        self.assertEqual(launch["user_data_dir"], str(provider._cdp_profile_dir))
        query = parse_qs(urlsplit(page.goto.call_args.args[0]).query)
        self.assertNotIn("prompt", query)
        self.assertEqual(query["redirect_uri"], ["https://teams.microsoft.com/"])
        page.bring_to_front.assert_called_once()
        provider._load_sso_session.assert_not_called()
        self.assertNotIn(fresh, output.getvalue())
        context.close.assert_called_once()


    def test_trusted_aad_oauth_response_requires_sign_in_without_focusing_hidden_spa(self):
        provider, driver, _, context, page, events, clock = self.spa_browser()
        response = types.SimpleNamespace(
            url="https://login.microsoftonline.com/common/oauth2/v2.0/token",
            json=Mock(return_value={"error": "interaction_required"}))
        page.goto.side_effect = lambda *args, **kwargs: events["response"](response)

        with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
            with self.assertRaises(background_auth.SignInRequired):
                background_auth.acquire_silently(provider, "graph", (), {})

        response.json.assert_called_once()
        page.bring_to_front.assert_not_called()
        provider._save_sso_session.assert_not_called()
        context.close.assert_called_once()

    def test_unrelated_oauth_shaped_response_is_ignored_without_sign_in_popup(self):
        provider, driver, _, context, page, events, clock = self.spa_browser()
        response = types.SimpleNamespace(
            url="https://unrelated.example/common/oauth2/v2.0/token",
            json=Mock(return_value={"error": "interaction_required"}))
        page.goto.side_effect = lambda *args, **kwargs: events["response"](response)

        with patch.object(background_auth, "_playwright", return_value=driver), patch.object(
                background_auth, "SILENT_TIMEOUT_MS", 500), patch.object(
                background_auth.time, "monotonic", side_effect=lambda: clock.seconds):
            with self.assertRaises(background_auth.BackgroundAuthError) as caught:
                background_auth.acquire_silently(provider, "graph", (), {})

        self.assertNotIsInstance(caught.exception, background_auth.SignInRequired)
        response.json.assert_not_called()
        page.bring_to_front.assert_not_called()
        provider._save_sso_session.assert_not_called()
        context.close.assert_called_once()


    def test_exchange_expiry_survives_provider_save_rewriting_primary_graph_expiry(self):
        from datetime import datetime, timezone
        from haal_platform.auth.microsoft_resources import token_claims

        graph = jwt(scopes=("Chat.Read",))
        exchange = jwt("outlook", ("Mail.Read",))
        cached = credential(graph=graph)
        adapter, provider, _ = self.adapter(cached)
        adapter.begin_request("outlook", ("Mail.Read",))
        old_graph_expiry = "2000-01-01T00:00:00"
        new_exchange_expiry = datetime.fromtimestamp(
            token_claims(exchange)["exp"], timezone.utc).isoformat()

        def save(mapping):
            # The pinned provider decodes the primary Graph token when saving,
            # even when the requested credential is a different resource.
            mapping["expires_at"] = old_graph_expiry

        provider._save.side_effect = save
        with patch.object(background_auth, "acquire_silently", return_value=exchange), patch.object(
                background_auth, "acquire_interactively") as interactive:
            result = adapter.ensure_resource_credential(cached, "outlook", ("Mail.Read",))

        saved_mapping = provider._save.call_args.args[0]
        self.assertIsNot(saved_mapping, result)
        self.assertEqual(saved_mapping["expires_at"], old_graph_expiry)
        self.assertEqual(result["expires_at"], new_exchange_expiry)
        self.assertEqual(result["tokens"]["outlook"], exchange)
        self.assertEqual(result["tokens"]["graph"], graph)
        self.assertEqual(result["token"], graph)
        interactive.assert_not_called()


if __name__ == "__main__":
    unittest.main()
