"""Offline chat policy and reviewed self-removal tests; no Microsoft writes."""
from __future__ import annotations

import copy
import runpy
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import chat_coverage as chats, contracts, teams_coverage


def packaged_client(responses):
    """Run the real pinned HTTP implementation with an offline session/auth."""
    manager = types.ModuleType("lib.auth_manager")
    manager.auth_manager = object()
    with patch.dict(sys.modules, {"lib.auth_manager": manager}), patch.object(sys, "path", list(sys.path)):
        module = runpy.run_path(str(ROOT / "vendor/.agents/skills/use-m365-workflows/tools/m365_workflows.py"))

    class Auth:
        def __init__(self):
            self.calls = []
        def get_token(self, service, **kwargs):
            self.calls.append((service, kwargs))
            return "offline-" + service

    class Session:
        def __init__(self):
            self.headers, self.calls = {}, []
        def request(self, method, url, **kwargs):
            self.calls.append((method, url, copy.deepcopy(kwargs)))
            if url not in responses:
                raise AssertionError("Unexpected HTTP request: " + url)
            body = responses[url]
            status = body if isinstance(body, int) else 200
            return SimpleNamespace(status_code=status, ok=200 <= status < 300, url=url,
                text="", content=b"{}", headers={}, json=lambda: copy.deepcopy(body))

    auth, session = Auth(), Session()
    return chats.chat_client(teams_coverage.coverage_client(module["M365Workflows"]))(auth=auth, session=session), auth, session


def rule(chat_id="c1", mode="brief", name="Chat"):
    return {"chat_id": chat_id, "mode": mode, "name": name}


def message(identifier, *, days=0, user=None, **extra):
    item = {"id": identifier, "messageType": "message", "body": {"content": identifier},
            "createdDateTime": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()}
    if user is not None:
        item["mentions"] = [{"mentioned": {"user": {"id": user}}}]
    return {**item, **extra}


class FakeClient:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []
        self.tokens = []
        self.writes = []
        self.write_user = "user"
        self.write_result = SimpleNamespace(status_code=204)
        self.session = SimpleNamespace(request=self.write_request)

    @staticmethod
    def _id(value):
        return quote(value, safe="")

    @staticmethod
    def _route(path, method):
        return "packaged", path, (method,)

    def _token(self, *args):
        self.tokens.append(args)
        return "test-token"

    def write_request(self, *args, **kwargs):
        if args[0] == "GET":
            return SimpleNamespace(status_code=200, json=lambda: {"id": self.write_user})
        self.writes.append((args, kwargs))
        if isinstance(self.write_result, Exception):
            raise self.write_result
        return self.write_result

    def request(self, method, path, *, params=None):
        self.calls.append((method, path, copy.deepcopy(params)))
        if path not in self.responses:
            raise AssertionError("Unexpected source request: " + path)
        value = self.responses[path]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)


class ChatContractsTests(unittest.TestCase):
    def test_named_choices_and_individual_patch_survive_more_than_ten(self):
        current = contracts.settings_values({"days": 7, "chat_ids": ["legacy", "other"],
            "chat_rules": [rule(str(i), "off") for i in range(25)],
            "team_rules": [{"team_id": "t1", "mode": "mentions"}]})
        before = copy.deepcopy(current)
        result = contracts.settings_patch_values({"chat_rule": rule("legacy", "mentions", "Saved chat")}, current)
        self.assertEqual(len(result["chat_rules"]), 26)
        self.assertEqual(result["chat_ids"], ["other"])
        self.assertEqual(result["team_rules"], before["team_rules"])
        self.assertEqual(result["days"], 7)
        self.assertEqual(current, before)
        self.assertEqual(contracts.settings_patch_values({"chat_rule": rule("legacy", "off")}, result)["chat_rules"][-1], rule("legacy", "off"))

    def test_saved_count_and_live_read_budgets_are_separate(self):
        rules = [rule(str(i), "off") for i in range(1_000)]
        result = contracts.settings_values({"chat_rules": rules})
        self.assertEqual(len(result["chat_rules"]), 1_000)
        self.assertEqual(contracts.operation_values("daily_brief", {"chat_rules": rules})[1]["chat_rules"], rules)
        with self.assertRaises(ValueError):
            contracts.settings_values({"chat_rules": rules + [rule("extra")]})
        with self.assertRaises(ValueError):
            contracts.settings_values({"chat_ids": [str(i) for i in range(6)]})

    def test_invalid_or_duplicate_choices_rejected(self):
        invalid = [rule(""), rule("c1", "all"), rule("c1", name="x" * 161),
                   {**rule(), "token": "secret"}, rule("nul\x00id")]
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(ValueError):
                contracts.chat_rules_values([value])
        with self.assertRaises(ValueError):
            contracts.chat_rules_values([rule("c1"), rule(" c1 ")])
        with self.assertRaises(ValueError):
            contracts.settings_patch_values({"chat_rule": rule(), "days": 2})

    def test_read_contract_and_credential_groups(self):
        for operation in ("teams_chat", "chat_leave_review"):
            self.assertEqual(contracts.operation_values(operation, {"chat_id": "c1"})[1], {"chat_id": "c1"})
            self.assertEqual(contracts.credential_group(operation), "outlook-graph")
            with self.assertRaises(ValueError):
                contracts.operation_values(operation, {"chat_id": "c1", "confirm": True})
        self.assertEqual(contracts.operation_values("teams_chats", {"top": 100, "page": 20})[1], {"top": 100, "page": 20})
        for data in ({"top": 101}, {"page": 21}, {"page": True}):
            with self.assertRaises(ValueError):
                contracts.operation_values("teams_chats", data)
        with self.assertRaises(ValueError):
            contracts.operation_values("chat_leave", {"chat_id": "c1"})


class ChatDiscoveryTests(unittest.TestCase):
    def test_real_pinned_transport_keeps_chat_and_channel_identity_credentials_separate(self):
        client, auth, session = packaged_client({chats.GRAPH + "/me": {"id": "user"},
            chats.GRAPH + "/chats/c1": {"id": "c1", "chatType": "group"},
            chats.GRAPH + "/chats/c1/messages": {"value": [message("mine", user="user")]}})
        result = client.daily_brief({"sources": ["teams"], "chat_rules": [rule(mode="mentions")]})
        self.assertEqual(result["teams"]["chats"][0]["messages"][0]["id"], "mine")
        self.assertEqual([item[0] for item in auth.calls], ["outlook", "outlook", "outlook"])
        self.assertEqual(auth.calls[0][1]["required_scopes"], ("User.Read",))
        self.assertTrue(all(call[1]["key"] == "graph" for call in auth.calls))
        self.assertFalse(any(url.endswith("/me/chats") for _, url, _ in session.calls))
        client.request("GET", "me", params={"$select": "id"})
        self.assertEqual(auth.calls[-1][0], "teams")

    def test_discovery_paginates_beyond_five_and_includes_readable_member_names(self):
        continuation = chats.GRAPH + "/me/chats?$skiptoken=second"
        rows = [{"id": str(i), "chatType": "group", "topic": "Chat " + str(i)} for i in range(70)]
        client = chats.chat_client(FakeClient)({"me/chats": {"value": rows[:50], "@odata.nextLink": continuation},
                                              continuation: {"value": rows[50:]}})
        result = client.teams_chats({"top": 30, "page": 2})
        self.assertEqual([item["id"] for item in result["value"]], [str(i) for i in range(30, 60)])
        self.assertEqual(result["next_page"], 3)
        self.assertEqual(client.calls[0], ("GET", "me/chats", {"$top": 50, "$expand": "members,lastMessagePreview", "$orderby": "lastMessagePreview/createdDateTime desc"}))
        self.assertEqual(client.calls[1], ("GET", continuation, None))
        self.assertEqual(result["value"][0]["chatType"], "group")
        self.assertTrue(result["value"][0]["webUrl"].endswith("/30/conversations"))

    def test_unexpected_pagination_never_follows_to_another_source(self):
        for url in ("https://example.com/v1.0/me/chats?page=2", chats.GRAPH + "/me/messages?page=2"):
            client = chats.chat_client(FakeClient)({"me/chats": {"value": [{"id": "c1"}], "@odata.nextLink": url}})
            with self.subTest(url=url), self.assertRaisesRegex(ValueError, "pagination"):
                client.teams_chats({"top": 30})
            self.assertEqual(len(client.calls), 1)

    def test_known_chat_get_and_zero_disabled_inventory(self):
        chat_id = "19:known@thread.v2"
        path = "chats/" + quote(chat_id, safe="")
        client = chats.chat_client(FakeClient)({path: {"id": chat_id, "chatType": "group", "topic": "Known"}})
        self.assertEqual(client.teams_chat({"chat_id": chat_id})["chatType"], "group")
        self.assertEqual(client.teams_chats({"top": 0}), [])
        self.assertEqual(len(client.calls), 1)

    def test_identity_route_matches_chat_credential_without_changing_channel_me(self):
        client_type = chats.chat_client(teams_coverage.coverage_client(FakeClient))
        self.assertEqual(client_type._route(chats.GRAPH + "/me", "GET"), ("outlook", "graph", ("User.Read",)))
        self.assertEqual(client_type._route("me", "GET"), ("teams", "graph", ("User.Read",)))
        self.assertEqual(client_type._route("chats/c1/messages", "GET"), FakeClient._route("chats/c1/messages", "GET"))


class ChatBriefTests(unittest.TestCase):
    def collect(self, client, **data):
        self.base_request = None
        def base(values):
            self.base_request = copy.deepcopy(values)
            return {"email": [{"id": "mail"}], "teams": {"chats": [], "channels": [{"channel": {"id": "channel"}}]}, "source_errors": {}}
        return chats.daily_brief(client, {"sources": ["teams"], "chat_top": 1, **data}, base)

    def test_twelve_explicit_chats_are_not_truncated_by_legacy_chat_top(self):
        responses = {}
        for index in range(12):
            responses[f"chats/c{index}"] = {"id": f"c{index}", "topic": f"Chat {index}"}
            responses[f"chats/c{index}/messages"] = {"value": [message(str(index))]}
        client = FakeClient(responses)
        result = self.collect(client, chat_rules=[rule(f"c{i}") for i in range(12)])
        self.assertEqual(len(result["teams"]["chats"]), 12)
        self.assertEqual(self.base_request["chat_top"], 0)
        self.assertEqual(self.base_request["chat_ids"], [])
        self.assertNotIn("chat_rules", self.base_request)
        self.assertEqual(result["email"], [{"id": "mail"}])
        self.assertEqual(result["teams"]["channels"], [{"channel": {"id": "channel"}}])

    def test_explicit_ignore_never_falls_back_or_reads_excluded_chat(self):
        client = FakeClient()
        result = self.collect(client, chat_rules=[rule("ignored", "off")], chat_ids=["ignored"])
        self.assertEqual(client.calls, [])
        self.assertEqual(result["teams"]["chats"], [])

    def test_legacy_choices_kept_but_unselected_chats_match_the_off_default(self):
        client = FakeClient({"chats/legacy": {"id": "legacy"}, "chats/legacy/messages": {"value": []}})
        self.collect(client, chat_ids=["legacy"], chat_top=0)
        self.assertEqual([call[1] for call in client.calls], ["chats/legacy", "chats/legacy/messages"])
        client = FakeClient({"me/chats": {"value": [{"id": "auto"}]}, "chats/auto/messages": {"value": []}})
        result = self.collect(client)
        self.assertEqual(result["teams"]["chats"], [])
        self.assertEqual(client.calls, [])

    def test_mentions_use_exact_user_and_recent_edits_excluding_deleted_and_system(self):
        recent = datetime.now(timezone.utc).isoformat()
        messages = [message("mine", user="USER"), message("other", user="other"),
                    message("substring", user="user-plus"), message("stale", days=7, user="user"),
                    message("edited", days=7, user="user", lastModifiedDateTime=recent),
                    message("deleted", user="user", deletedDateTime=recent),
                    message("system", user="user", messageType="systemEventMessage")]
        client = FakeClient({chats.GRAPH + "/me": {"id": "user"}, "chats/c1": {"id": "c1"}, "chats/c1/messages": {"value": messages}})
        result = self.collect(client, chat_rules=[rule(mode="mentions")])
        selected = result["teams"]["chats"][0]["messages"]
        self.assertEqual([item["id"] for item in selected], ["mine", "edited"])
        self.assertTrue(all(item["webUrl"].startswith("https://teams.microsoft.com/") for item in selected))
        self.assertEqual(client.calls[0][1], chats.GRAPH + "/me")

    def test_identity_failure_keeps_other_chat_data_and_no_mention_fallback(self):
        client = FakeClient({chats.GRAPH + "/me": RuntimeError("identity unavailable"),
            "chats/all": {"id": "all"}, "chats/all/messages": {"value": [message("visible")]}})
        result = self.collect(client, chat_rules=[rule("mentions", "mentions"), rule("all")])
        self.assertIn("chats.mentions", result["source_errors"])
        self.assertIn("error", result["teams"]["chats"][0])
        self.assertEqual(result["teams"]["chats"][1]["messages"][0]["id"], "visible")
        self.assertFalse(any("chats/mentions" in path for _, path, _ in client.calls))

    def test_saved_rules_outside_brief_read_limit_are_reported_and_preserved(self):
        rules = [rule(str(index)) for index in range(35)]
        responses = {}
        for index in range(chats.CHAT_LIMIT):
            responses[f"chats/{index}"] = {"id": str(index)}
            responses[f"chats/{index}/messages"] = {"value": []}
        client = FakeClient(responses)
        before = copy.deepcopy(rules)
        result = self.collect(client, chat_rules=rules)
        self.assertEqual(len(result["teams"]["chats"]), chats.CHAT_LIMIT)
        self.assertTrue(any("choices remain saved" in note for note in result["_content_notes"]))
        self.assertEqual(rules, before)

    def test_message_pages_are_bounded_with_explicit_note(self):
        path = "chats/c1/messages"
        second = chats.GRAPH + "/" + path + "?$skiptoken=second"
        third = chats.GRAPH + "/" + path + "?$skiptoken=third"
        client = FakeClient({"chats/c1": {"id": "c1"}, path: {"value": [message(str(i)) for i in range(50)], "@odata.nextLink": second},
                             second: {"value": [message(str(i)) for i in range(50, 100)], "@odata.nextLink": third}})
        result = self.collect(client, chat_rules=[rule()])
        self.assertEqual(len(result["teams"]["chats"][0]["messages"]), 100)
        self.assertTrue(any("latest 100 messages" in note for note in result["_content_notes"]))
        self.assertFalse(any(call[1] == third for call in client.calls))

    def test_teams_source_disabled_performs_no_chat_reads(self):
        client = FakeClient()
        self.collect(client, sources=["email"], chat_rules=[rule()])
        self.assertEqual(client.calls, [])


class LeaveChatTests(unittest.TestCase):
    def test_real_pinned_transport_does_not_replay_leave_on_unauthorized(self):
        client, auth, session = packaged_client({chats.GRAPH + "/me": {"id": "user"},
            chats.GRAPH + "/chats/c1": {"id": "c1", "chatType": "group"},
            chats.GRAPH + "/chats/c1/members": {"value": [{"id": "own-member", "userId": "user"}]},
            chats.GRAPH + "/chats/c1/members/own-member": 401})
        approved = self.approved()
        approved["expected_membership_id"] = "own-member"
        with self.assertRaisesRegex(RuntimeError, "no automatic retry"):
            chats.apply_leave(client, approved)
        self.assertEqual(len([call for call in session.calls if call[0] == "DELETE"]), 1)
        self.assertEqual(auth.calls[-1], ("outlook", {"key": "graph", "required_scopes": ("ChatMember.ReadWrite",)}))

    def client(self, *, chat_type="group", members=None):
        return FakeClient({"chats/c1": {"id": "c1", "topic": "Group", "chatType": chat_type},
            chats.GRAPH + "/me": {"id": "user"}, "chats/c1/members": {"value": members or [
                {"id": "other-membership", "userId": "other"}, {"id": "opaque=member/id", "userId": "user"}]}})

    def approved(self, client=None):
        return chats.leave_review(client or self.client(), {"chat_id": "c1"})["approved"]

    def test_review_is_read_only_and_binds_own_opaque_membership(self):
        client = self.client()
        result = chats.leave_review(client, {"chat_id": "c1"})
        self.assertTrue(result["can_leave"])
        self.assertEqual(result["approved"]["expected_user_id"], "user")
        self.assertEqual(result["approved"]["expected_membership_id"], "opaque=member/id")
        self.assertEqual(client.writes, [])
        self.assertTrue(all(method == "GET" for method, _, _ in client.calls))
        self.assertEqual(client.calls[-1][2], None)

    def test_leave_removes_only_current_user_with_one_delegated_delete(self):
        client = self.client()
        result = chats.apply_leave(client, self.approved())
        self.assertEqual(result["status"], "left")
        self.assertTrue(result["left"])
        self.assertEqual(client.tokens, [("outlook", "graph", ("ChatMember.ReadWrite",))])
        self.assertEqual(len(client.writes), 1)
        args, kwargs = client.writes[0]
        self.assertEqual(args, ("DELETE", chats.GRAPH + "/chats/c1/members/opaque%3Dmember%2Fid"))
        self.assertEqual(kwargs["timeout"], 60)
        self.assertFalse(kwargs["allow_redirects"])
        self.assertNotIn("json", kwargs)

    def test_forged_other_user_or_membership_never_writes(self):
        for key, value in (("expected_user_id", "other"), ("expected_membership_id", "other-membership"), ("chat_id", "another")):
            client = self.client()
            data = {**self.approved(), key: value}
            with self.subTest(key=key), self.assertRaises((ValueError, AssertionError)):
                chats.apply_leave(client, data)
            self.assertEqual(client.writes, [])

    def test_expiry_extra_fields_and_unbound_values_rejected_before_reads(self):
        approved = self.approved()
        invalid = [{**approved, "expires_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()},
                   {**approved, "expires_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()},
                   {**approved, "expires_at": "2030-01-01T10:00:00"},
                   {**approved, "confirm": True}, {"chat_id": "c1"}]
        for data in invalid:
            client = self.client()
            with self.subTest(data=data), self.assertRaises(ValueError):
                chats.apply_leave(client, data)
            self.assertEqual(client.calls, [])
            self.assertEqual(client.writes, [])

    def test_one_to_one_and_meeting_chats_are_clear_and_never_write(self):
        for chat_type in ("oneOnOne", "meeting", None):
            client = self.client(chat_type=chat_type)
            result = chats.leave_review(client, {"chat_id": "c1"})
            self.assertFalse(result["can_leave"])
            self.assertIn("directly in Teams", result["reason"])
            with self.assertRaises(ValueError):
                chats.apply_leave(client, self.approved())
            self.assertEqual(client.writes, [])

    def test_members_are_fully_paged_and_unsafe_continuation_rejected(self):
        continuation = chats.GRAPH + "/chats/c1/members?$skiptoken=next"
        client = self.client()
        client.responses["chats/c1/members"] = {"value": [{"id": "other-member", "userId": "other"}], "@odata.nextLink": continuation}
        client.responses[continuation] = {"value": [{"id": "own", "userId": "user"}]}
        self.assertEqual(chats.leave_review(client, {"chat_id": "c1"})["approved"]["expected_membership_id"], "own")
        client.responses["chats/c1/members"]["@odata.nextLink"] = chats.GRAPH + "/chats/another/members?page=2"
        with self.assertRaisesRegex(ValueError, "pagination"):
            chats.leave_review(client, {"chat_id": "c1"})
        self.assertEqual(client.writes, [])

    def test_ambiguous_or_missing_own_membership_never_authorizes_leave(self):
        for members in ([{"id": "m1", "userId": "other"}],
                        [{"id": "m1", "userId": "user"}, {"id": "m2", "userId": "user"}]):
            client = self.client(members=members)
            with self.assertRaisesRegex(ValueError, "uniquely"):
                chats.leave_review(client, {"chat_id": "c1"})
            self.assertEqual(client.writes, [])

    def test_permission_throttle_and_uncertain_network_never_retry_write(self):
        for outcome in (SimpleNamespace(status_code=401), SimpleNamespace(status_code=403),
                        SimpleNamespace(status_code=429), SimpleNamespace(status_code=500), TimeoutError("uncertain")):
            client = self.client()
            client.write_result = outcome
            with self.subTest(outcome=outcome), self.assertRaisesRegex(RuntimeError, "no automatic retry"):
                chats.apply_leave(client, self.approved())
            self.assertEqual(len(client.writes), 1)
        client = self.client()
        client.write_result = SimpleNamespace(status_code=200)
        with self.assertRaisesRegex(RuntimeError, "not confirmed"):
            chats.apply_leave(client, self.approved())

    def test_review_expiring_during_credential_renewal_never_deletes(self):
        client = self.client()
        approved = self.approved()
        clock = {"now": datetime.now(timezone.utc)}

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock["now"]

        def renew(*args):
            clock["now"] += timedelta(minutes=31)
            return "offline-token"

        client._token = renew
        with patch.object(chats, "datetime", Clock), self.assertRaisesRegex(ValueError, "expired"):
            chats.apply_leave(client, approved)
        self.assertEqual(client.writes, [])

    def test_account_changed_by_write_credential_never_removes_reviewed_user(self):
        client = self.client()
        client.write_user = "another-user"
        with self.assertRaisesRegex(ValueError, "account changed"):
            chats.apply_leave(client, self.approved())
        self.assertEqual(client.writes, [])


if __name__ == "__main__":
    unittest.main()
