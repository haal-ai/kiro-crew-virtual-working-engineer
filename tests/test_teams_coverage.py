"""Offline channel policy tests; no browser, account or Microsoft connection."""
from __future__ import annotations

import copy
import json
import os
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import contracts, teams_coverage


def message(identifier, *, days=0, user=None, **extra):
    item = {"id": identifier, "messageType": "message",
            "createdDateTime": (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(),
            "body": {"contentType": "text", "content": identifier},
            "webUrl": "https://teams.microsoft.com/message/" + identifier}
    if user is not None:
        item["mentions"] = [{"id": 0, "mentioned": {"user": {"id": user}}}]
    return {**item, **extra}


def channel_rule(channel_id="c1", mode="brief", team_id="t1", **extra):
    return {"team_id": team_id, "channel_id": channel_id, "mode": mode, **extra}


class FakeClient:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    @staticmethod
    def _id(value):
        return quote(value, safe="")

    def request(self, method, path, *, params=None):
        self.calls.append((method, path, copy.deepcopy(params)))
        if path not in self.responses:
            raise AssertionError("Unexpected source read: " + path)
        value = self.responses[path]
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)


class CoverageContractsTests(unittest.TestCase):
    def test_settings_and_operation_keep_named_rules(self):
        rules = {"team_rules": [{"team_id": " t1 ", "mode": "mentions", "name": " Team "}],
                 "channel_rules": [channel_rule(mode="off", name=" General ", team_name=" Team ")]}
        settings = contracts.settings_values(rules)
        _, operation = contracts.operation_values("daily_brief", rules)
        for output in (settings, operation):
            self.assertEqual(output["team_rules"], [{"team_id": "t1", "mode": "mentions", "name": "Team"}])
            self.assertEqual(output["channel_rules"], [channel_rule(mode="off", name="General", team_name="Team")])

    def test_invalid_modes_ids_names_and_extra_fields_rejected(self):
        for rule in (channel_rule(mode="all"), channel_rule(team_id=""),
                     channel_rule(channel_id=" "), channel_rule(name="x" * 161),
                     channel_rule(team_name=12), channel_rule(authorization="forbidden"),
                     channel_rule(channel_id="a\x00b")):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                contracts.coverage_rules([rule], channels=True)

    def test_caps_accept_limit_and_reject_excess(self):
        teams = [{"team_id": str(i), "mode": "off"} for i in range(contracts.MAX_TEAM_RULES)]
        channels = [channel_rule(str(i)) for i in range(contracts.MAX_CHANNEL_RULES)]
        self.assertEqual(len(contracts.coverage_rules(teams)), contracts.MAX_TEAM_RULES)
        self.assertEqual(len(contracts.coverage_rules(channels, channels=True)), contracts.MAX_CHANNEL_RULES)
        for rules, is_channels in ((teams + [{"team_id": "extra", "mode": "off"}], False),
                                   (channels + [channel_rule("extra")], True)):
            with self.assertRaises(ValueError):
                contracts.coverage_rules(rules, channels=is_channels)

    def test_saved_preferences_accept_many_off_teams_and_more_than_thirty_channels(self):
        teams = [{"team_id": "team-" + str(index), "mode": "off", "name": "Team " + str(index)}
                 for index in range(60)]
        channels = [channel_rule("channel-" + str(index), mode="off", team_id="team-" + str(index // 3))
                    for index in range(150)]
        settings = contracts.settings_values({"team_rules": teams, "channel_rules": channels})
        self.assertEqual(settings["team_rules"], teams)
        self.assertEqual(len(settings["channel_rules"]), 150)
        self.assertTrue(all(rule["mode"] == "off" for rule in settings["channel_rules"]))

    def test_total_saved_settings_byte_limit_is_separate_from_rule_count_caps(self):
        channels = [channel_rule(str(index), name="x" * 160, team_name="y" * 160)
                    for index in range(contracts.MAX_CHANNEL_RULES)]
        self.assertEqual(len(contracts.coverage_rules(channels, channels=True)), contracts.MAX_CHANNEL_RULES)
        with self.assertRaises(ValueError):
            contracts.settings_values({"channel_rules": channels})

    def test_duplicate_normalized_choices_rejected_but_same_channel_different_team_allowed(self):
        with self.assertRaises(ValueError):
            contracts.coverage_rules([{"team_id": "t1", "mode": "off"}, {"team_id": " t1 ", "mode": "brief"}])
        with self.assertRaises(ValueError):
            contracts.coverage_rules([channel_rule(), channel_rule(mode="off")], channels=True)
        self.assertEqual(len(contracts.coverage_rules([channel_rule(), channel_rule(team_id="t2")], channels=True)), 2)

    def test_discovery_page_and_top_bounds_do_not_expand_message_reads(self):
        for operation, required in (("teams_list", {}), ("teams_channels", {"team_id": "t1"})):
            with self.subTest(operation=operation):
                _, values = contracts.operation_values(operation, {**required, "page": 20, "top": 100})
                self.assertEqual((values["top"], values["page"]), (100, 20))
                for field, invalid in (("page", 0), ("page", 21), ("page", True), ("top", 101)):
                    with self.assertRaises(ValueError):
                        contracts.operation_values(operation, {**required, field: invalid})
        with self.assertRaises(ValueError):
            contracts.operation_values("teams_channel_messages", {"team_id": "t1", "channel_id": "c1", "top": 100})
        with self.assertRaises(ValueError):
            contracts.operation_values("teams_channel_messages", {"team_id": "t1", "channel_id": "c1", "page": 2})


class CoverageSettingsPatchTests(unittest.TestCase):
    def current(self):
        return contracts.settings_values({"days": 3, "doc_query": "Keep this document query", "team_ids": ["legacy"],
            "team_rules": [{"team_id": "team-" + str(index), "mode": "off", "name": "Team " + str(index)} for index in range(10)],
            "channel_rules": [channel_rule("first", team_id="team-1", name="First"),
                              channel_rule("second", mode="mentions", team_id="team-2", name="Second")]})

    def test_eleventh_team_choice_saves_without_replacing_previous_ten(self):
        current = self.current()
        before = copy.deepcopy(current)
        updated = contracts.settings_patch_values({"team_rule": {"team_id": "team-10", "mode": "mentions", "name": "Eleventh"}}, current)
        self.assertEqual(len(updated["team_rules"]), 11)
        self.assertEqual(updated["team_rules"][:10], before["team_rules"])
        self.assertEqual(updated["team_rules"][-1], {"team_id": "team-10", "mode": "mentions", "name": "Eleventh"})
        self.assertEqual(updated["channel_rules"], before["channel_rules"])
        self.assertEqual(updated["doc_query"], before["doc_query"])
        self.assertEqual(current, before)

    def test_team_upsert_is_idempotent_and_clears_only_matching_legacy_team(self):
        current = self.current()
        patch = {"team_rule": {"team_id": "legacy", "mode": "off", "name": "Handled elsewhere"}}
        updated = contracts.settings_patch_values(patch, current)
        repeated = contracts.settings_patch_values(patch, updated)
        self.assertEqual(updated, repeated)
        self.assertEqual(updated["team_ids"], [])
        self.assertEqual(len(updated["team_rules"]), 11)
        other = contracts.settings_patch_values({"team_rule": {"team_id": "unrelated", "mode": "brief"}}, current)
        self.assertEqual(other["team_ids"], ["legacy"])

    def test_team_update_replaces_only_selected_identity(self):
        current = self.current()
        patch = {"team_rule": {"team_id": "team-4", "mode": "mentions", "name": "Updated name"}}
        updated = contracts.settings_patch_values(patch, current)
        self.assertEqual(len(updated["team_rules"]), 10)
        result = {rule["team_id"]: rule for rule in updated["team_rules"]}
        for rule in current["team_rules"]:
            self.assertEqual(result[rule["team_id"]], patch["team_rule"] if rule["team_id"] == "team-4" else rule)

    def test_channel_upsert_and_remove_preserve_other_channels_and_team_defaults(self):
        current = self.current()
        patch = {"channel_rule": channel_rule("first", mode="off", team_id="team-1", name="Quiet", team_name="Team")}
        updated = contracts.settings_patch_values(patch, current)
        self.assertEqual(len(updated["channel_rules"]), 2)
        self.assertEqual(updated["team_rules"], current["team_rules"])
        untouched = next(rule for rule in updated["channel_rules"] if rule["channel_id"] == "second")
        self.assertEqual(untouched, current["channel_rules"][1])
        self.assertEqual(contracts.settings_patch_values(patch, updated), updated)
        removed = contracts.settings_patch_values({"remove_channel_rule": {"team_id": "team-1", "channel_id": "first"}}, updated)
        self.assertEqual(removed["channel_rules"], [current["channel_rules"][1]])
        self.assertEqual(removed["team_rules"], current["team_rules"])
        self.assertEqual(contracts.settings_patch_values({"remove_channel_rule": {"team_id": "team-1", "channel_id": "first"}}, removed), removed)

    def test_same_channel_id_in_another_team_is_not_updated_or_removed(self):
        current = contracts.settings_values({"channel_rules": [channel_rule("general", team_id="team-a"),
                                                                  channel_rule("general", team_id="team-b")]})
        updated = contracts.settings_patch_values({"channel_rule": channel_rule("general", team_id="team-a", mode="off")}, current)
        removed = contracts.settings_patch_values({"remove_channel_rule": {"team_id": "team-a", "channel_id": "general"}}, updated)
        self.assertEqual(removed["channel_rules"], [current["channel_rules"][1]])

    def test_standard_settings_patch_still_preserves_coverage_choices(self):
        current = self.current()
        updated = contracts.settings_patch_values({"days": 5, "doc_query": " New query "}, current)
        self.assertEqual((updated["days"], updated["doc_query"]), (5, "New query"))
        self.assertEqual(updated["team_rules"], current["team_rules"])
        self.assertEqual(updated["channel_rules"], current["channel_rules"])

    def test_rule_patch_rejects_mixed_kinds_invalid_rules_and_duplicates_without_mutation(self):
        current = self.current()
        before = copy.deepcopy(current)
        invalid = [
            {"team_rule": {"team_id": "new", "mode": "brief"}, "days": 2},
            {"team_rule": {"team_id": "new", "mode": "brief"}, "channel_rule": channel_rule()},
            {"team_rule": {"team_id": "new", "channel_id": "wrong-kind", "mode": "brief"}},
            {"channel_rule": {"team_id": "new", "mode": "brief"}},
            {"team_rule": {"team_id": "new", "mode": "all"}},
            {"remove_channel_rule": {"team_id": "team-1", "channel_id": "first", "mode": "off"}},
            {"team_rules": [{"team_id": "duplicate", "mode": "off"}, {"team_id": " duplicate ", "mode": "brief"}]},
        ]
        for patch in invalid:
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                contracts.settings_patch_values(patch, current)
            self.assertEqual(current, before)

    def test_single_rule_request_stays_small_with_thousands_of_saved_choices(self):
        current = contracts.settings_values({"team_rules": [{"team_id": str(index), "mode": "off"} for index in range(100)],
            "channel_rules": [channel_rule(str(index), mode="off", name="Channel " + str(index)) for index in range(2000)]})
        patch = {"channel_rule": channel_rule("new", mode="mentions", name="New channel", team_name="Team")}
        encoded_request = json.dumps(patch, separators=(",", ":")).encode("utf-8")
        self.assertLessEqual(len(encoded_request), 600)
        self.assertGreater(len(json.dumps(current).encode("utf-8")), 100_000)
        updated = contracts.settings_patch_values(patch, current)
        self.assertEqual(len(updated["channel_rules"]), 2001)
        self.assertEqual(updated["channel_rules"][:2000], current["channel_rules"])
        self.assertEqual(updated["team_rules"], current["team_rules"])
        self.assertEqual(json.dumps(patch, separators=(",", ":")).encode("utf-8"), encoded_request)


class CoverageCollectionTests(unittest.TestCase):
    def setUp(self):
        self.base_calls = []

    def base_brief(self, data):
        self.base_calls.append(copy.deepcopy(data))
        return {"email": [{"id": "mail1"}], "calendar": [],
                "teams": {"chats": [{"chat": {"id": "chat1"}, "messages": []}], "channels": []},
                "source_errors": {}}

    def collect(self, client, **data):
        return teams_coverage.daily_brief(client, {"days": 1, "sources": ["teams"], **data}, self.base_brief)

    def test_team_default_and_channel_overrides_off_is_never_read(self):
        client = FakeClient({
            "teams/t1/channels": {"value": [{"id": "full"}, {"id": "personal"}, {"id": "ignored"}]},
            "me": {"id": "self"},
            "teams/t1/channels/full/messages": {"value": [message("full-message")]},
            "teams/t1/channels/personal/messages": {"value": [message("mine", user="self"), message("other", user="other")]},
        })
        result = self.collect(client, team_rules=[{"team_id": "t1", "mode": "brief", "name": "Team"}],
                              channel_rules=[channel_rule("personal", "mentions"), channel_rule("ignored", "off")])
        digests = result["teams"]["channels"]
        self.assertEqual([(x["channel"]["id"], x["coverage_mode"]) for x in digests], [("full", "brief"), ("personal", "mentions")])
        self.assertEqual([m["id"] for m in digests[1]["messages"]], ["mine"])
        self.assertFalse(any("ignored/messages" in path for _, path, _ in client.calls))
        self.assertIn(("GET", "teams/t1/channels", {}), client.calls)
        self.assertEqual(self.base_calls[0]["team_ids"], [])
        self.assertNotIn("team_rules", self.base_calls[0])
        self.assertNotIn("channel_rules", self.base_calls[0])
        self.assertEqual(result["email"], [{"id": "mail1"}])

    def test_off_team_can_have_explicit_brief_channel_without_team_discovery(self):
        client = FakeClient({"teams/t1/channels/c1/messages": {"value": [message("kept")]}})
        result = self.collect(client, team_rules=[{"team_id": "t1", "mode": "off"}], channel_rules=[channel_rule()])
        self.assertEqual([x["id"] for x in result["teams"]["channels"][0]["messages"]], ["kept"])
        self.assertEqual([path for _, path, _ in client.calls], ["teams/t1/channels/c1/messages"])

    def test_mention_team_default_allows_full_channel_override(self):
        client = FakeClient({
            "teams/t1/channels": {"value": [{"id": "default"}, {"id": "full"}, {"id": "off"}]},
            "me": {"id": "self"},
            "teams/t1/channels/default/messages": {"value": [message("mine", user="self"), message("other")]},
            "teams/t1/channels/full/messages": {"value": [message("no-mention")]},
        })
        result = self.collect(client, team_rules=[{"team_id": "t1", "mode": "mentions"}],
                              channel_rules=[channel_rule("full"), channel_rule("off", "off")])
        digests = result["teams"]["channels"]
        self.assertEqual([[x["id"] for x in digest["messages"]] for digest in digests], [["mine"], ["no-mention"]])
        self.assertFalse(any("/off/messages" in path for _, path, _ in client.calls))

    def test_channel_error_does_not_discard_other_channels(self):
        client = FakeClient({"teams/t1/channels/c1/messages": RuntimeError("HTTP 403"),
                             "teams/t1/channels/c2/messages": {"value": [message("available")]}})
        result = self.collect(client, channel_rules=[channel_rule("c1"), channel_rule("c2")])
        digests = result["teams"]["channels"]
        self.assertIn("403", digests[0]["error"])
        self.assertEqual(digests[1]["messages"][0]["id"], "available")

    def test_direct_id_mention_and_recent_reply_keep_older_parent_as_context(self):
        rows = [message("root-old", days=5, replies=[message("reply-mine", user="SELF"), message("reply-other", user="other")]),
                message("direct", user="self"),
                message("name-only", mentions=[{"mentionText": "Self", "mentioned": {"user": {"id": "someone"}}}]),
                message("team-tag", mentions=[{"mentioned": {"conversation": {"id": "t1", "conversationIdentityType": "team"}}}]),
                message("channel-tag", mentions=[{"mentioned": {"conversation": {"id": "c1", "conversationIdentityType": "channel"}}}]),
                message("plain", body={"contentType": "text", "content": "@Self"})]
        client = FakeClient({"me": {"id": "self"}, "teams/t1/channels/c1/messages": {"value": rows}})
        result = self.collect(client, channel_rules=[channel_rule(mode="mentions")])
        selected = result["teams"]["channels"][0]["messages"]
        self.assertEqual([x["id"] for x in selected], ["root-old", "direct"])
        self.assertTrue(selected[0]["_context_only"])
        self.assertEqual([x["id"] for x in selected[0]["replies"]], ["reply-mine"])
        self.assertNotIn("_context_only", selected[1])
        self.assertIn(("GET", "me", {"$select": "id"}), client.calls)

    def test_recent_root_does_not_include_unrelated_replies_in_mentions_mode(self):
        root = message("root", user="self", replies=[message("not-mentioned"), message("old-mention", days=3, user="self")])
        client = FakeClient({"me": {"id": "self"}, "teams/t1/channels/c1/messages": {"value": [root]}})
        result = self.collect(client, channel_rules=[channel_rule(mode="mentions")])
        self.assertEqual(result["teams"]["channels"][0]["messages"][0]["replies"], [])

    def test_identity_failure_excludes_mentions_but_preserves_full_channel_and_email(self):
        client = FakeClient({"me": RuntimeError("identity unavailable"),
                             "teams/t1/channels/full/messages": {"value": [message("full")]}})
        result = self.collect(client, channel_rules=[channel_rule("mentions", "mentions"), channel_rule("full")])
        self.assertIn("teams.mentions", result["source_errors"])
        digests = result["teams"]["channels"]
        self.assertIn("error", digests[0])
        self.assertEqual([x["id"] for x in digests[1]["messages"]], ["full"])
        self.assertEqual(result["email"], [{"id": "mail1"}])
        self.assertFalse(any("/mentions/messages" in path for _, path, _ in client.calls))

    def test_mention_choice_outside_read_budget_does_not_resolve_identity(self):
        rules = [channel_rule(f"full-{index}") for index in range(teams_coverage.CHANNEL_LIMIT)]
        client = FakeClient({f"teams/t1/channels/full-{index}/messages": {"value": []}
                             for index in range(teams_coverage.CHANNEL_LIMIT)})
        result = self.collect(client, channel_rules=[*rules, channel_rule("outside", "mentions")])
        self.assertEqual(len(result["teams"]["channels"]), teams_coverage.CHANNEL_LIMIT)
        self.assertNotIn("teams.mentions", result["source_errors"])
        self.assertFalse(any(path == "me" for _, path, _ in client.calls))
        self.assertTrue(result["_content_notes"])

    def test_invalid_identity_is_not_treated_as_zero_mentions(self):
        for identity in ({}, {"id": None}, {"id": ""}, {"id": " "}):
            with self.subTest(identity=identity):
                result = self.collect(FakeClient({"me": identity}), channel_rules=[channel_rule(mode="mentions")])
                self.assertIn("teams.mentions", result["source_errors"])
                self.assertIn("error", result["teams"]["channels"][0])

    def test_days_filter_excludes_system_deleted_and_invalid_dates(self):
        rows = [message("today"), message("yesterday", days=1.5), message("old", days=5),
                message("system", messageType="systemEventMessage"), message("deleted", deletedDateTime="2026-01-01T00:00:00Z"),
                message("unknown-date", createdDateTime="invalid"),
                message("recent-edit", days=5, lastModifiedDateTime=datetime.now(timezone.utc).isoformat())]
        client = FakeClient({"teams/t1/channels/c1/messages": {"value": rows}})
        result = self.collect(client, days=2, channel_rules=[channel_rule()])
        self.assertEqual([x["id"] for x in result["teams"]["channels"][0]["messages"]], ["today", "yesterday", "recent-edit"])

    def test_reply_continuations_are_followed_and_recent_mention_retained(self):
        endpoint = "teams/t1/channels/c1/messages/root/replies"
        first = "https://graph.microsoft.com/v1.0/" + endpoint + "?$skiptoken=one"
        second = "https://graph.microsoft.com/v1.0/" + endpoint + "?$skiptoken=two"
        root = message("root", days=5, replies=[message("old-reply", days=5)], **{"replies@odata.nextLink": first})
        client = FakeClient({"me": {"id": "self"}, "teams/t1/channels/c1/messages": {"value": [root]},
                             first: {"value": [message("first-reply", user="other")], "@odata.nextLink": second},
                             second: {"value": [message("second-reply", user="self")]}})
        result = self.collect(client, channel_rules=[channel_rule(mode="mentions")])
        selected = result["teams"]["channels"][0]["messages"]
        self.assertEqual([x["id"] for x in selected[0]["replies"]], ["second-reply"])
        self.assertIn(("GET", first, None), client.calls)
        self.assertIn(("GET", second, None), client.calls)

    def test_raw_teams_channel_id_in_reply_link_matches_encoded_request_endpoint(self):
        channel_id = "19:abc@thread.tacv2"
        encoded_path = "teams/t1/channels/19%3Aabc%40thread.tacv2/messages"
        continuation = "https://graph.microsoft.com/v1.0/teams/t1/channels/" + channel_id + "/messages/root/replies?page=2"
        root = message("root", days=5, **{"replies@odata.nextLink": continuation})
        client = FakeClient({"me": {"id": "self"}, encoded_path: {"value": [root]},
                             continuation: {"value": [message("mine", user="self")]}})
        result = self.collect(client, channel_rules=[channel_rule(channel_id, "mentions")])
        digest = result["teams"]["channels"][0]
        self.assertNotIn("error", digest)
        self.assertEqual(digest["messages"][0]["replies"][0]["id"], "mine")
        self.assertIn(("GET", encoded_path, {"$top": 50, "$expand": "replies"}), client.calls)
        self.assertIn(("GET", continuation, None), client.calls)

    def test_pagination_preserves_path_segment_boundaries_and_source_identity(self):
        for target, original in (
            ("https://graph.microsoft.com/v1.0/teams/t1/channels/a/b/messages?page=2",
             "teams/t1/channels/a%2Fb/messages"),
            ("https://graph.microsoft.com/v1.0/teams/t1/channels/19%3Aabc%40thread.tacv2%2Fmessages/root/replies?page=2",
             "teams/t1/channels/19%3Aabc%40thread.tacv2/messages/root/replies"),
            ("https://graph.microsoft.com/v1.0/teams/t2/channels/19:abc@thread.tacv2/messages/root/replies?page=2",
             "teams/t1/channels/19%3Aabc%40thread.tacv2/messages/root/replies"),
        ):
            with self.subTest(target=target), self.assertRaises(ValueError):
                teams_coverage._next_page(target, original)

    def test_unexpected_reply_pagination_never_requested(self):
        for continuation in ("https://example.org/v1.0/teams/t1/channels/c1/messages/root/replies?page=2",
                             "https://graph.microsoft.com/v1.0/me/messages?page=2",
                             "http://graph.microsoft.com/v1.0/teams/t1/channels/c1/messages/root/replies?page=2"):
            with self.subTest(continuation=continuation):
                root = message("root", **{"replies@odata.nextLink": continuation})
                client = FakeClient({"teams/t1/channels/c1/messages": {"value": [root]}})
                result = self.collect(client, channel_rules=[channel_rule()])
                self.assertIn("error", result["teams"]["channels"][0])
                self.assertFalse(any(path == continuation for _, path, _ in client.calls))

    def test_reply_failure_is_reported_without_claiming_empty_success(self):
        continuation = "https://graph.microsoft.com/v1.0/teams/t1/channels/c1/messages/root/replies?page=2"
        root = message("root", **{"replies@odata.nextLink": continuation})
        client = FakeClient({"teams/t1/channels/c1/messages": {"value": [root]}, continuation: RuntimeError("HTTP 403")})
        result = self.collect(client, channel_rules=[channel_rule()])
        self.assertIn("403", result["teams"]["channels"][0]["error"])

    def test_repeated_reply_continuation_stops_and_discloses_limit(self):
        continuation = "https://graph.microsoft.com/v1.0/teams/t1/channels/c1/messages/root/replies?page=2"
        root = message("root", **{"replies@odata.nextLink": continuation})
        client = FakeClient({"teams/t1/channels/c1/messages": {"value": [root]},
                             continuation: {"value": [message("reply")], "@odata.nextLink": continuation}})
        result = self.collect(client, channel_rules=[channel_rule()])
        self.assertEqual(sum(path == continuation for _, path, _ in client.calls), 1)
        self.assertIn("_content_notes", result)
        self.assertEqual(result["teams"]["channels"][0]["messages"][0]["replies"][0]["id"], "reply")

    def test_empty_continuation_pages_have_a_finite_budget(self):
        endpoint = "teams/t1/channels/c1/messages/root/replies"
        links = ["https://graph.microsoft.com/v1.0/" + endpoint + "?page=" + str(i) for i in range(11)]
        root = message("root", **{"replies@odata.nextLink": links[0]})
        client = FakeClient({"teams/t1/channels/c1/messages": {"value": [root]},
                             **{links[i]: {"value": [], "@odata.nextLink": links[i + 1]} for i in range(10)}})
        result = self.collect(client, channel_rules=[channel_rule()])
        self.assertEqual(sum(path.startswith("https://") for _, path, _ in client.calls), 10)
        self.assertFalse(any(path == links[10] for _, path, _ in client.calls))
        self.assertIn("_content_notes", result)

    def test_invalid_collection_is_reported_and_no_result_is_fabricated(self):
        for collection in ({"value": "wrong"}, {"value": ["wrong"]}, {}):
            with self.subTest(collection=collection):
                client = FakeClient({"teams/t1/channels/c1/messages": collection})
                result = self.collect(client, channel_rules=[channel_rule()])
                digest = result["teams"]["channels"][0]
                self.assertIn("error", digest)
                self.assertNotIn("messages", digest)

    def test_message_and_reply_caps_are_disclosed(self):
        continuation = "https://graph.microsoft.com/v1.0/teams/t1/channels/c1/messages?page=2"
        roots = [message(str(i)) for i in range(50)]
        roots[0]["replies"] = [message("reply-" + str(i)) for i in range(101)]
        client = FakeClient({"teams/t1/channels/c1/messages": {"value": roots, "@odata.nextLink": continuation}})
        result = self.collect(client, channel_rules=[channel_rule()])
        notes = " ".join(result["_content_notes"])
        self.assertIn("50 threads", notes)
        self.assertIn("100 replies", notes)
        self.assertLessEqual(len(result["teams"]["channels"][0]["messages"][0]["replies"]), 100)
        self.assertFalse(any(path == continuation for _, path, _ in client.calls))

    def test_selected_channel_bounds_root_and_reply_records_together(self):
        roots = [message("old-context", days=5, replies=[message("reply-" + str(i), user="self") for i in range(100)])]
        roots.extend(message("root-" + str(i), user="self") for i in range(49))
        client = FakeClient({"me": {"id": "self"}, "teams/t1/channels/c1/messages": {"value": roots}})
        result = self.collect(client, channel_rules=[channel_rule(mode="mentions")])
        selected = result["teams"]["channels"][0]["messages"]
        self.assertLessEqual(sum(1 + len(root.get("replies", [])) for root in selected), 100)
        self.assertTrue(result.get("_content_notes"))
        for root in selected:
            if root.get("_context_only"):
                self.assertTrue(root.get("replies"))

    def test_discovery_and_selected_channel_caps_are_disclosed(self):
        path = "teams/t1/channels"
        client = FakeClient({path: {"value": [{"id": str(i)} for i in range(100)],
                                    "@odata.nextLink": "https://graph.microsoft.com/v1.0/" + path + "?page=2"},
                             **{"teams/t1/channels/" + str(i) + "/messages": {"value": []} for i in range(30)}})
        result = self.collect(client, team_rules=[{"team_id": "t1", "mode": "brief"}])
        notes = " ".join(result["_content_notes"])
        self.assertIn("100 channels", notes)
        self.assertIn("30 selected channels", notes)
        self.assertEqual(len(result["teams"]["channels"]), 30)
        self.assertEqual(sum(path.endswith("/messages") for _, path, _ in client.calls), 30)

    def test_legacy_team_selection_is_still_a_full_brief(self):
        client = FakeClient({"teams/t1/channels": {"value": [{"id": "c1"}]},
                             "teams/t1/channels/c1/messages": {"value": [message("kept")]}})
        result = self.collect(client, team_ids=["t1"])
        self.assertEqual(result["teams"]["channels"][0]["coverage_mode"], "brief")
        self.assertEqual(result["teams"]["channels"][0]["messages"][0]["id"], "kept")
        self.assertFalse(any(path == "me" for _, path, _ in client.calls))

    def test_explicit_off_team_overrides_legacy_selection(self):
        client = FakeClient()
        result = self.collect(client, team_ids=["t1"], team_rules=[{"team_id": "t1", "mode": "off"}])
        self.assertEqual(result["teams"]["channels"], [])
        self.assertEqual(client.calls, [])

    def test_teams_disabled_does_not_discover_or_resolve_identity(self):
        client = FakeClient()
        result = self.collect(client, sources=["email"], team_rules=[{"team_id": "t1", "mode": "mentions"}],
                              channel_rules=[channel_rule(mode="mentions")])
        self.assertEqual(client.calls, [])
        self.assertEqual(self.base_calls[0]["sources"], ["email"])
        self.assertEqual(result["email"], [{"id": "mail1"}])

    def test_many_saved_team_choices_keep_a_separate_thirty_team_discovery_budget(self):
        settings = contracts.settings_values({"team_rules": [
            {"team_id": "team-" + str(index), "mode": "brief", "name": "Team " + str(index)}
            for index in range(100)]})
        before = copy.deepcopy(settings)
        client = FakeClient({"teams/team-" + str(index) + "/channels": {"value": []}
                             for index in range(30)})
        result = self.collect(client, team_rules=settings["team_rules"])
        self.assertEqual(len(client.calls), 30)
        self.assertTrue(all(method == "GET" and path.endswith("/channels") for method, path, _ in client.calls))
        self.assertEqual(result["teams"]["channels"], [])
        self.assertTrue(any("choices remain saved" in note for note in result["_content_notes"]))
        self.assertEqual(settings, before)
        self.assertEqual(len(settings["team_rules"]), 100)


class CoverageClientTests(unittest.TestCase):
    def test_exact_identity_route_uses_teams_other_routes_unchanged(self):
        class PackagedClient:
            @staticmethod
            def _route(path, method):
                return "original", path, (method,)

            def daily_brief(self, data):
                return {"teams": {"channels": []}, "source_errors": {}}

        client_type = teams_coverage.coverage_client(PackagedClient)
        self.assertEqual(client_type._route("me", "GET"), ("teams", "graph", ("User.Read",)))
        for path, method in (("me", "POST"), ("me/chats", "GET"), ("teams/t1/channels", "GET"),
                             ("https://graph.microsoft.com/v1.0/me", "GET")):
            self.assertEqual(client_type._route(path, method), PackagedClient._route(path, method))
        self.assertEqual(client_type().daily_brief({"sources": ["email"]})["teams"]["channels"], [])

    def test_inventory_second_page_shows_beyond_thirty_without_query_top(self):
        from backend.source_content import compact_source

        client_type = teams_coverage.coverage_client(FakeClient)
        for operation, path, required in (("teams_list", "me/joinedTeams", {}),
                                          ("teams_channels", "teams/t1/channels", {"team_id": "t1"})):
            with self.subTest(operation=operation):
                continuation = "https://graph.microsoft.com/v1.0/" + path + "?page=2"
                rows = [{"id": str(i), "displayName": "Entry " + str(i)} for i in range(65)]
                client = client_type({path: {"value": rows[:35], "@odata.nextLink": continuation},
                                      continuation: {"value": rows[35:]}})
                result = getattr(client, operation)({**required, "top": 30, "page": 2})
                self.assertEqual([x["id"] for x in result["value"]], [str(i) for i in range(30, 60)])
                self.assertEqual(result["next_page"], 3)
                compacted, _ = compact_source(operation, result)
                transported = contracts.bounded_payload(compacted)
                self.assertEqual(transported["next_page"], 3)
                self.assertEqual([x["id"] for x in transported["value"]], [str(i) for i in range(30, 60)])
                self.assertEqual(client.calls, [("GET", path, {}), ("GET", continuation, None)])
        client = client_type({"me/joinedTeams": {"value": [{"id": str(i)} for i in range(21)]}})
        result = client.teams_list({"top": 1, "page": 20})
        self.assertEqual(result["value"], [{"id": "19"}])
        self.assertIsNone(result["next_page"])
        self.assertTrue(result["_content_notes"])

    def test_inventory_rejects_continuation_for_another_source_before_request(self):
        client_type = teams_coverage.coverage_client(FakeClient)
        unexpected = "https://graph.microsoft.com/v1.0/me/messages?page=2"
        client = client_type({"teams/t1/channels": {"value": [{"id": "c1"}], "@odata.nextLink": unexpected}})
        with self.assertRaisesRegex(ValueError, "pagination"):
            client.teams_channels({"team_id": "t1", "top": 30, "page": 2})
        self.assertEqual(client.calls, [("GET", "teams/t1/channels", {})])


class CoverageBudgetTests(unittest.TestCase):
    def fixture(self, channels):
        return {"email": [{"id": "mail-preserved", "receivedDateTime": "2026-10-15T08:00:00Z",
                           "webLink": "https://outlook.office.com/mail/mail-preserved", "bodyPreview": "Review today"}],
                "calendar": [{"id": "event-preserved", "start": {"dateTime": "2026-10-15T10:00:00Z"},
                              "webLink": "https://outlook.office.com/calendar/event-preserved"}],
                "teams": {"chats": [{"chat": {"id": "chat-preserved"}, "messages": [message("chat-message")]}],
                          "channels": channels}, "source_errors": {}}

    def compact(self, value, budget=100_000):
        result, notes = teams_coverage.compact_brief(value, budget)
        envelope = {"data": result, "notes": notes}
        self.assertLessEqual(len(json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")), budget)
        return result, notes

    def assert_preserved_non_channel_sources(self, source, result):
        self.assertEqual(result["email"], source["email"])
        self.assertEqual(result["calendar"], source["calendar"])
        self.assertEqual(result["teams"]["chats"], source["teams"]["chats"])

    def test_thirty_busy_channels_fit_transport_with_explicit_coverage_notes(self):
        channels = [{"team_id": "team-" + str(i), "coverage_mode": "brief",
                     "channel": {"id": "19:channel-" + str(i) + "@thread.tacv2", "displayName": "Coverage channel " + str(i),
                                 "webUrl": "https://teams.microsoft.com/channel/" + str(i)},
                     "messages": [message("channel-" + str(i) + "-message-" + str(j) + "-" + "x" * 48) for j in range(50)]}
                    for i in range(30)]
        source = self.fixture(channels)
        untouched = copy.deepcopy(source)
        result, notes = self.compact(source)
        self.assert_preserved_non_channel_sources(source, result)
        self.assertEqual(source, untouched)
        self.assertEqual(len(result["teams"]["channels"]), 30)
        self.assertTrue(notes)
        reduced = 0
        for original, digest in zip(channels, result["teams"]["channels"]):
            self.assertEqual(digest["channel"]["id"], original["channel"]["id"])
            self.assertTrue(digest.get("messages") or digest.get("error"), "Each selected channel must show sources or an honest error")
            if "messages" in digest:
                original_messages = {item["id"]: item for item in original["messages"]}
                for selected in digest["messages"]:
                    original_item = original_messages[selected["id"]]
                    self.assertEqual(selected["createdDateTime"], original_item["createdDateTime"])
                    self.assertEqual(selected["webUrl"], original_item["webUrl"])
                reduced += len(digest["messages"]) < 50
            else:
                reduced += 1
        self.assertGreater(reduced, 0)

    def test_unfittable_channel_reports_error_and_preserves_other_sources(self):
        source = self.fixture([{"team_id": "t1", "channel": {"id": "c1"}, "coverage_mode": "brief",
                                "messages": [message("large-" + "x" * 5000)]}])
        result, notes = self.compact(source, budget=2000)
        self.assert_preserved_non_channel_sources(source, result)
        digest = result["teams"]["channels"][0]
        self.assertTrue(digest.get("error"))
        self.assertFalse(digest.get("messages"))
        self.assertTrue(notes)

    def test_budget_reduction_does_not_leave_context_only_parent_without_reply(self):
        root = message("parent-" + "x" * 180, days=5,
                       replies=[message("mentioned-reply-" + "y" * 2500, user="self")], _context_only=True)
        source = self.fixture([{"team_id": "t1", "channel": {"id": "c1"}, "coverage_mode": "mentions", "messages": [root]}])
        result, _ = self.compact(source, budget=2000)
        self.assert_preserved_non_channel_sources(source, result)
        for digest in result["teams"]["channels"]:
            for selected in digest.get("messages", []):
                if selected.get("_context_only"):
                    self.assertTrue(selected.get("replies"), "Context-only roots need the qualifying reply")


class CoveragePersistenceTests(unittest.IsolatedAsyncioTestCase):
    async def test_saved_policy_survives_new_manager_and_unrelated_setting_change(self):
        from backend.service import Jobs

        parent = os.environ.get("KIROCREW_SCRATCH") or str(ROOT / "tests")
        with tempfile.TemporaryDirectory(prefix="vwe-coverage-test-", dir=parent) as directory:
            ctx = types.SimpleNamespace(data_dir=Path(directory), spawn=None)
            manager = Jobs(ctx)
            await manager.save_settings({"team_rules": [{"team_id": "t1", "mode": "mentions", "name": "Team"}],
                                         "channel_rules": [channel_rule(mode="off", name="General", team_name="Team")]})
            restored = Jobs(ctx)
            await restored.initialize()
            updated = await restored.save_settings({"days": 2})
            self.assertEqual(updated["team_rules"], [{"team_id": "t1", "mode": "mentions", "name": "Team"}])
            self.assertEqual(updated["channel_rules"], [channel_rule(mode="off", name="General", team_name="Team")])
            self.assertEqual(updated["days"], 2)


if __name__ == "__main__":
    unittest.main()
