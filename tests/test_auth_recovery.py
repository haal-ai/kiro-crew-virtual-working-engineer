"""Offline regressions for the broker-backed Microsoft 365 401 retry."""
from __future__ import annotations

import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.auth import BrokerAuth


def load_workflows():
    # Import the real request implementation without importing any account
    # manager or constructing a real credential broker.
    manager = types.ModuleType("lib.auth_manager")
    manager.auth_manager = object()
    with patch.dict(sys.modules, {"lib.auth_manager": manager}), patch.object(
            sys, "path", list(sys.path)):
        return runpy.run_path(str(
            ROOT / "vendor/.agents/skills/use-m365-workflows/tools/m365_workflows.py"))


WORKFLOWS = load_workflows()
M365Workflows = WORKFLOWS["M365Workflows"]
GraphError = WORKFLOWS["GraphError"]


class FakeBroker:
    def __init__(self, error=None):
        self.registry = {"outlook": "old-outlook", "teams": "old-teams"}
        self.refreshes = []
        self.error = error

    def force_refresh(self, service):
        self.refreshes.append(service)
        if self.error:
            raise self.error
        self.registry[service] = "fresh-" + service
        return {"tokens": {"graph": self.registry[service]}}


class FakeFacade:
    def __init__(self, broker):
        self.broker = broker
        self.token_requests = []

    def _authenticator(self):
        return self.broker

    def get_token(self, service, **kwargs):
        self.token_requests.append((service, dict(kwargs)))
        return self.broker.registry[service]

    def invalidate(self, service):
        raise AssertionError("The legacy facade refresh discards broker state")


class Response:
    def __init__(self, status, body=None):
        self.status_code = status
        self.ok = 200 <= status < 300
        self.content = b"{}"
        self.text = "InteractionRequired" if status == 401 else ""
        self.headers = {}
        self.body = body if body is not None else {"value": [{"id": "message"}]}

    def json(self):
        return self.body


class FakeSession:
    def __init__(self, statuses):
        self.headers = {}
        self.responses = iter(Response(status) for status in statuses)
        self.requests = []

    def request(self, method, url, **kwargs):
        # The client mutates its header mapping for the retry; retain the
        # authorization value actually used by each separate HTTP call.
        self.requests.append((method, url, dict(kwargs["headers"])))
        response = next(self.responses)
        response.url = url
        return response


class AuthRecoveryTests(unittest.TestCase):
    def client(self, statuses, error=None):
        broker = FakeBroker(error)
        facade = FakeFacade(broker)
        session = FakeSession(statuses)
        client = M365Workflows(auth=BrokerAuth(facade), session=session)
        return client, facade, broker, session

    def test_401_retry_uses_credential_saved_by_broker(self):
        client, facade, broker, session = self.client([401, 200])

        self.assertEqual(client.teams_chats({}), [{"id": "message"}])

        self.assertEqual(broker.refreshes, ["outlook"])
        self.assertEqual(broker.registry["outlook"], "fresh-outlook")
        self.assertEqual([request[2]["Authorization"] for request in session.requests],
                         ["Bearer old-outlook", "Bearer fresh-outlook"])
        self.assertEqual(facade.token_requests, [
            ("outlook", {"key": "graph", "required_scopes": ()}),
            ("outlook", {"key": "graph", "required_scopes": ()}),
        ])

    def test_second_401_is_reported_without_another_refresh_or_retry(self):
        client, _, broker, session = self.client([401, 401])

        with self.assertRaisesRegex(GraphError, "returned 401"):
            client.teams_chats({})

        self.assertEqual(broker.refreshes, ["outlook"])
        self.assertEqual(len(session.requests), 2)
        self.assertEqual(session.requests[-1][2]["Authorization"], "Bearer fresh-outlook")

    def test_refresh_failure_surfaces_without_retrying_old_credential(self):
        error = RuntimeError("offline refresh failed")
        client, facade, broker, session = self.client([401], error=error)

        with self.assertRaises(RuntimeError) as caught:
            client.teams_chats({})

        self.assertIs(caught.exception, error)
        self.assertEqual(broker.refreshes, ["outlook"])
        self.assertEqual(len(session.requests), 1)
        self.assertEqual(len(facade.token_requests), 1)

    def test_successful_reads_preserve_service_audience_and_scope_routing(self):
        cases = [
            ("teams_chats", {}, "outlook", ()),
            ("teams_chat_messages", {"chat_id": "chat"}, "outlook", ()),
            ("teams_list", {}, "teams", ()),
            ("teams_channels", {"team_id": "team"}, "teams", ()),
            ("teams_channel_messages", {"team_id": "team", "channel_id": "channel"},
             "teams", ("ChannelMessage.Read.All",)),
        ]
        for operation, data, service, scopes in cases:
            with self.subTest(operation=operation):
                client, facade, broker, session = self.client([200])

                self.assertEqual(getattr(client, operation)(data), [{"id": "message"}])

                self.assertEqual(broker.refreshes, [])
                self.assertEqual(facade.token_requests, [
                    (service, {"key": "graph", "required_scopes": scopes})])
                self.assertEqual(len(session.requests), 1)
                self.assertTrue(session.requests[0][1].startswith(
                    "https://graph.microsoft.com/v1.0/"))


if __name__ == "__main__":
    unittest.main()
