"""Offline source-bound mail actions, local choices and followed conversations."""
from __future__ import annotations

import copy
import runpy
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import contracts, email_triage, mail_actions


def mail(identifier="mail-1", *, conversation="conversation-1", days=1, **extra):
    stamp = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    return {"id": identifier, "conversationId": conversation, "subject": "A useful discussion",
            "from": {"emailAddress": {"address": "person@example.test", "name": "Person"}},
            "isRead": False, "isDraft": False, "parentFolderId": "inbox-id",
            "receivedDateTime": stamp, "sentDateTime": stamp, "categories": ["Existing"],
            "webLink": "https://outlook.office.com/mail/" + identifier, **extra}


def followed(conversation="conversation-1", message_id="mail-1", **extra):
    return {"conversation_id": conversation, "message_id": message_id,
            "subject": "A useful discussion", "sender": "person@example.test", **extra}


class SourceAndContractTests(unittest.TestCase):
    def test_only_typed_mail_records_are_authorized(self):
        sources = [
            {"operation": "mail_search", "data": [mail("search")]},
            {"operation": "mail_search", "data": {"value": [mail("search-value")]}},
            {"operation": "mail_read", "data": mail("read")},
            {"operation": "daily_brief", "data": {"email": [mail("brief")],
                "email_interest": [{"latest": mail("interest")}], "calendar": [mail("forged-event")],
                "teams": {"channels": [{"messages": [mail("forged-chat")]}]},
                "answer": {"id": "forged-answer"}}},
            {"operation": "meeting_prep", "data": {"email": [mail("meeting")]}},
            {"operation": "email_triage", "data": {"active_threads": [{"latest": mail("active")}],
                "sender_suggestions": [{"messages": [mail("reviewed")]}]}},
            {"operation": "teams_channel_messages", "data": [mail("forged-teams")]},
            {"operation": "calendar_read", "data": mail("forged-calendar")},
            {"operation": "answer", "data": {"email": [mail("forged-prose")]}},
        ]
        result = mail_actions.source_emails(sources)
        self.assertEqual(set(result), {"search", "search-value", "read", "brief", "interest", "meeting", "active", "reviewed"})

    def test_invalid_mail_records_are_not_sources(self):
        result = mail_actions.source_emails([{"operation": "mail_search", "data": [None, "prose", {}, {"id": 12}, {"id": ""}]}])
        self.assertEqual(result, {})

    def test_thin_legacy_interest_record_cannot_replace_primary_mail_identity(self):
        primary = mail(categories=["Existing", "Focus"])
        thin = {"id": primary["id"], "subject": primary["subject"], "webLink": primary["webLink"]}
        sources = [{"operation": "daily_brief", "data": {"email": [primary],
                    "email_interest": [{"conversation_id": primary["conversationId"], "latest": thin}]}}]
        before = copy.deepcopy(sources)
        resolved = mail_actions.source_emails(sources)[primary["id"]]
        self.assertEqual(resolved["from"], primary["from"])
        self.assertEqual(resolved["categories"], primary["categories"])
        self.assertEqual(resolved["conversationId"], primary["conversationId"])
        self.assertEqual(sources, before)

    def test_interest_wrapper_conversation_fills_missing_latest_identity(self):
        thin = {"id": "legacy-mail", "subject": "Saved discussion"}
        sources = [{"operation": "daily_brief", "data": {"email_interest": [
            {"conversation_id": "legacy-conversation", "latest": thin}]}}]
        resolved = mail_actions.source_emails(sources)["legacy-mail"]
        self.assertEqual(resolved["conversationId"], "legacy-conversation")
        self.assertNotIn("conversationId", thin)

    def test_delete_requires_actual_boolean_confirmation(self):
        for confirm in (None, False, 1, "true"):
            with self.subTest(confirm=confirm), self.assertRaises(ValueError):
                mail_actions.action_values({"action": "delete", "message_id": "mail-1", "confirm": confirm})
        self.assertEqual(mail_actions.action_values({"action": "delete", "message_id": "mail-1", "confirm": True})["action"], "delete")

    def test_action_fields_and_tag_bounds_reject_unsafe_inputs(self):
        valid = {"action": "tag", "message_id": "mail-1", "tag": " Focus "}
        self.assertEqual(mail_actions.action_values(valid)["tag"], "Focus")
        for values in ({**valid, "tag": ""}, {**valid, "tag": "x" * 81}, {**valid, "tag": "tab\tname"},
                       {**valid, "tag": 12}, {**valid, "action": "send"}, {**valid, "message_id": ""},
                       {**valid, "mailbox": "other@example.test"}, {**valid, "action": "ignore"}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                mail_actions.action_values(values)

    def test_remote_boundary_allows_only_exact_approved_tag_or_delete(self):
        valid = {"action": "tag", "message_id": "mail-1", "tag": "Focus", "expected_sender": "person@example.test",
                 "conversation_id": "conversation-1", "confirm": True}
        self.assertEqual(mail_actions.remote_values(valid), valid)
        for values in ({**valid, "confirm": False}, {**valid, "confirm": 1}, {**valid, "action": "ignore"},
                       {**valid, "mailbox": "other@example.test"}, {key: value for key, value in valid.items() if key != "expected_sender"},
                       {**valid, "conversation_id": "x" * 513}, {**valid, "expected_sender": ["person@example.test"]}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                mail_actions.remote_values(values)


class LocalPreferenceTests(unittest.TestCase):
    def test_ignore_unignore_and_sender_choices_are_local_and_input_is_unchanged(self):
        original = contracts.email_preferences_values({})
        ignored = mail_actions.change_preferences(original, "ignore", mail())
        self.assertEqual(original["ignored_messages"], [])
        self.assertEqual(ignored["ignored_messages"], ["mail-1"])
        restored = mail_actions.change_preferences(ignored, "unignore", mail())
        self.assertEqual(restored, original)
        sender = mail_actions.change_preferences(original, "always_ignore", mail())
        self.assertEqual(sender["ignored_senders"], ["person@example.test"])
        self.assertEqual(mail_actions.change_preferences(sender, "unignore_sender", mail()), original)

    def test_follow_deduplicates_removes_specific_ignore_and_unfollow_restores_sender_rule(self):
        original = contracts.email_preferences_values({"ignored_messages": ["mail-1"], "ignored_senders": ["PERSON@example.test"]})
        prefs = mail_actions.change_preferences(original, "follow", mail())
        self.assertEqual(prefs["ignored_messages"], [])
        self.assertEqual(prefs["ignored_senders"], ["person@example.test"])
        self.assertEqual(len(mail_actions.change_preferences(prefs, "follow", mail())["followed_threads"]), 1)
        self.assertTrue(mail_actions.visible_email(mail(), prefs))
        unfollowed = mail_actions.change_preferences(prefs, "unfollow", mail())
        self.assertFalse(mail_actions.visible_email(mail(), unfollowed))

    def test_specific_ignore_wins_over_follow_and_follow_wins_over_sender_ignore(self):
        preferences = contracts.email_preferences_values({"ignored_messages": ["hidden"],
            "ignored_senders": ["person@example.test"], "followed_threads": [followed()]})
        self.assertFalse(mail_actions.visible_email(mail("hidden"), preferences))
        self.assertTrue(mail_actions.visible_email(mail("followed"), preferences))
        self.assertFalse(mail_actions.visible_email(mail("sender", conversation="other"), preferences))

    def test_always_ignore_removes_follow_for_selected_conversation(self):
        prefs = contracts.email_preferences_values({"followed_threads": [followed(), followed("other", "other")]})
        changed = mail_actions.change_preferences(prefs, "always_ignore", mail())
        self.assertEqual([item["conversation_id"] for item in changed["followed_threads"]], ["other"])
        self.assertEqual(len(prefs["followed_threads"]), 2)

    def test_missing_sender_or_conversation_cannot_create_ambiguous_choice(self):
        for action, item in (("always_ignore", mail(**{"from": {}})), ("follow", mail(conversation="")),
                             ("unfollow", mail(conversation=""))):
            with self.subTest(action=action), self.assertRaises(ValueError):
                mail_actions.change_preferences({}, action, item)

    def test_preference_caps_and_state_validation_apply_before_and_after_change(self):
        limits = {"ignored_messages": [str(index) for index in range(500)],
                  "ignored_senders": [f"person{index}@example.test" for index in range(200)],
                  "followed_threads": [followed(str(index), str(index)) for index in range(20)]}
        self.assertEqual(len(contracts.email_preferences_values(limits)["followed_threads"]), 20)
        for field, action in (("ignored_messages", "ignore"), ("ignored_senders", "always_ignore"), ("followed_threads", "follow")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                mail_actions.change_preferences({field: limits[field]}, action, mail())
        for invalid in ({"unsafe": True}, {"ignored_senders": ["not-email"]},
                        {"followed_threads": [followed(), followed()]},
                        {"followed_threads": [followed(subject="x" * 161)]}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                contracts.email_preferences_values(invalid)

    def test_filtering_precedes_source_input_and_does_not_mutate_collected_data(self):
        prefs = contracts.email_preferences_values({"ignored_messages": ["hidden"]})
        hidden, shown = mail("hidden"), mail("shown")
        for operation, source in (("mail_search", [hidden, shown]),
                                  ("mail_search", {"value": [hidden, shown]}),
                                  ("daily_brief", {"email": [hidden, shown], "calendar": [{"id": "event"}],
                                      "email_interest": [{"latest": hidden}, {"latest": shown}]}),
                                  ("meeting_prep", {"email": [hidden, shown]}),
                                  ("email_triage", {"active_threads": [{"latest": hidden}, {"latest": shown}]})):
            before = copy.deepcopy(source)
            with self.subTest(operation=operation):
                filtered = mail_actions.filter_mail_sources(operation, source, prefs)
                self.assertNotIn("hidden", mail_actions.source_emails([{"operation": operation, "data": filtered}]))
                self.assertIn("shown", mail_actions.source_emails([{"operation": operation, "data": filtered}]))
                self.assertEqual(source, before)
                if operation == "daily_brief":
                    self.assertEqual(filtered["calendar"], [{"id": "event"}])
        self.assertEqual(mail_actions.filter_mail_sources("mail_read", hidden, prefs), {})

    def test_daily_brief_filters_before_return_and_keeps_requested_visible_mail_count(self):
        collected = {"email": [mail("hidden"), mail("shown-1"), mail("shown-2")],
                     "calendar": [{"id": "event"}], "source_errors": {}}
        before = copy.deepcopy(collected)
        requests = []

        class BaseClient:
            def daily_brief(self, values):
                requests.append(copy.deepcopy(values))
                return collected

        client = email_triage.email_client(BaseClient)()
        client.email_triage = lambda _: {"active_threads": [], "source_errors": {}, "_content_notes": []}
        result = client.daily_brief({"email_top": 2, "sources": ["email"],
                                    "email_preferences": {"ignored_messages": ["hidden"]}})
        self.assertEqual(requests[0]["email_top"], 100)
        self.assertEqual([item["id"] for item in result["email"]], ["shown-1", "shown-2"])
        self.assertEqual(collected, before)


def real_client(bodies):
    manager = types.ModuleType("lib.auth_manager")
    manager.auth_manager = object()
    with patch.dict(sys.modules, {"lib.auth_manager": manager}), patch.object(sys, "path", list(sys.path)):
        workflow = runpy.run_path(str(ROOT / "vendor/.agents/skills/use-m365-workflows/tools/m365_workflows.py"))["M365Workflows"]

    class Auth:
        def get_token(self, service, **options):
            if service != "outlook" or options["key"] != "outlook":
                raise AssertionError("Mail actions must keep the native Outlook resource")
            return "offline-test-bearer"

    class Response:
        status_code, ok, content, text, headers = 200, True, b"{}", "", {}
        def __init__(self, body, url):
            self.body, self.url = body, url
        def json(self):
            return copy.deepcopy(self.body)

    class Session:
        def __init__(self):
            self.headers, self.calls, self.responses = {}, [], iter(bodies)
        def request(self, method, url, **options):
            self.calls.append((method, url, copy.deepcopy(options)))
            return Response(next(self.responses), url)

    session = Session()
    return workflow(auth=Auth(), session=session), session, workflow


class RemoteActionTests(unittest.TestCase):
    def values(self, action="tag", **extra):
        return {"action": action, "message_id": "mail-1", "tag": "Focus" if action == "tag" else "",
                "expected_sender": "person@example.test", "conversation_id": "conversation-1", "confirm": True, **extra}

    def item(self, **extra):
        return {"Id": "mail-1", "Subject": "Discussion", "From": {"EmailAddress": {"Address": "person@example.test"}},
                "ConversationId": "conversation-1", "Categories": ["Existing", "Other"],
                "IsDraft": False, "ParentFolderId": "inbox-id", **extra}

    def test_tag_uses_current_categories_and_native_field_case_patch(self):
        client, session, _ = real_client([self.item(Categories=["Fresh", "Existing"]), {"Id": "mail-1"}])
        result = mail_actions.apply_remote(client, self.values())
        self.assertEqual(result["categories"], ["Fresh", "Existing", "Focus"])
        read, update = session.calls
        self.assertEqual(read[:2], ("GET", "https://outlook.office.com/api/v2.0/me/messages/mail-1"))
        self.assertIn("Categories", read[2]["params"]["$select"].split(","))
        self.assertEqual(update[:2], ("PATCH", "https://outlook.office.com/api/v2.0/me/messages/mail-1"))
        self.assertEqual(update[2]["json"], {"Categories": ["Fresh", "Existing", "Focus"]})

    def test_existing_category_match_is_casefolded_and_performs_no_write(self):
        client, session, _ = real_client([self.item(Categories=["fOcUs", "Other"])])
        result = mail_actions.apply_remote(client, self.values())
        self.assertEqual(result["categories"], ["fOcUs", "Other"])
        self.assertEqual([call[0] for call in session.calls], ["GET"])

    def test_delete_is_only_a_move_to_resolved_deleted_items_and_returns_new_id(self):
        client, session, _ = real_client([self.item(), {"Id": "deleted-folder"}, {"Id": "moved-mail"}])
        result = mail_actions.apply_remote(client, self.values("delete"))
        self.assertEqual((result["status"], result["new_message_id"]), ("deleted", "moved-mail"))
        self.assertEqual([call[0] for call in session.calls], ["GET", "GET", "POST"])
        self.assertEqual(session.calls[1][1], "https://outlook.office.com/api/v2.0/me/mailFolders/deleteditems")
        self.assertEqual(session.calls[2][1], "https://outlook.office.com/api/v2.0/me/messages/mail-1/move")
        self.assertEqual(session.calls[2][2]["json"], {"DestinationId": "deleted-folder"})

    def test_already_deleted_item_is_a_read_only_noop(self):
        client, session, _ = real_client([self.item(ParentFolderId="deleted-folder"), {"Id": "deleted-folder"}])
        result = mail_actions.apply_remote(client, self.values("delete"))
        self.assertEqual(result["status"], "already_deleted")
        self.assertEqual([call[0] for call in session.calls], ["GET", "GET"])

    def test_draft_or_changed_identity_is_rejected_before_any_write(self):
        for changes in ({"IsDraft": True}, {"From": {"EmailAddress": {"Address": "other@example.test"}}},
                        {"ConversationId": "different"}):
            for action in ("tag", "delete"):
                client, session, _ = real_client([self.item(**changes)])
                with self.subTest(changes=changes, action=action), self.assertRaises(ValueError):
                    mail_actions.apply_remote(client, self.values(action))
                self.assertEqual([call[0] for call in session.calls], ["GET"])

    def test_invalid_or_overfull_categories_do_not_overwrite_existing_state(self):
        for categories in ("unexpected-string", [12], [str(index) for index in range(50)]):
            client, session, _ = real_client([self.item(Categories=categories)])
            with self.subTest(categories=categories), self.assertRaises(ValueError):
                mail_actions.apply_remote(client, self.values())
            self.assertEqual([call[0] for call in session.calls], ["GET"])

    def test_missing_deleted_items_never_falls_back_to_delete(self):
        client, session, _ = real_client([self.item(), {}])
        with self.assertRaises(ValueError):
            mail_actions.apply_remote(client, self.values("delete"))
        self.assertEqual([call[0] for call in session.calls], ["GET", "GET"])

    def test_message_identity_is_url_encoded_for_remote_read_and_patch(self):
        identifier = "mail/1?version=two"
        client, session, _ = real_client([self.item(Id=identifier), {"Id": identifier}])
        mail_actions.apply_remote(client, self.values(message_id=identifier))
        expected = "https://outlook.office.com/api/v2.0/me/messages/" + quote(identifier, safe="")
        self.assertEqual([call[1] for call in session.calls], [expected, expected])


class FollowedConversationTests(unittest.TestCase):
    def test_followed_thread_is_highlighted_below_automatic_activity_threshold(self):
        preferences = {"followed_threads": [followed()]}
        item = mail()
        result = email_triage.analyze([], [item], [], datetime.now(timezone.utc), preferences)
        self.assertEqual(len(result["active_threads"]), 1)
        self.assertTrue(result["active_threads"][0]["followed"])
        self.assertEqual(result["active_threads"][0]["message_count"], 1)
        latest = result["active_threads"][0]["latest"]
        self.assertEqual(latest["from"], item["from"])
        self.assertEqual(latest["categories"], ["Existing"])

    def test_ignored_latest_is_not_used_for_followed_thread_source(self):
        preferences = {"ignored_messages": ["new"], "followed_threads": [followed()]}
        result = email_triage.analyze([], [mail("old", days=3), mail("new", days=1)], [],
                                      datetime.now(timezone.utc), preferences)
        self.assertEqual(result["active_threads"][0]["latest"]["id"], "old")
        result = email_triage.analyze([], [mail("new")], [], datetime.now(timezone.utc), preferences)
        self.assertEqual(result["active_threads"], [])

    def test_missing_followed_threads_are_fetched_with_five_message_cap_and_escaped_filter(self):
        class Client:
            def __init__(self):
                self.calls, self.searches = [], []
            def request(self, method, path, *, params=None):
                self.calls.append((method, path, copy.deepcopy(params)))
                return {"value": []}
            def mail_search(self, values):
                self.searches.append(copy.deepcopy(values))
                return [mail("fetched", conversation="can't-ignore")]

        client = Client()
        result = email_triage.collect(client, {"followed_threads": [followed("can't-ignore")]})
        self.assertEqual(len(client.searches), 1)
        self.assertEqual(client.searches[0]["top"], 5)
        self.assertIn("conversationId eq 'can''t-ignore'", client.searches[0]["filter"])
        self.assertIn("receivedDateTime ge ", client.searches[0]["filter"])
        self.assertEqual(result["active_threads"][0]["latest"]["id"], "fetched")

    def test_follow_lookup_count_is_bounded_and_existing_threads_are_not_fetched_again(self):
        class Client:
            def __init__(self):
                self.searches = []
            def request(self, method, path, *, params=None):
                return {"value": [mail("known", conversation="0")]} if path == "me/messages" else {"value": []}
            def mail_search(self, values):
                self.searches.append(values)
                return []

        client = Client()
        preferences = {"followed_threads": [followed(str(index), str(index)) for index in range(20)]}
        result = email_triage.collect(client, preferences)
        self.assertEqual(len(client.searches), 19)
        self.assertTrue(all(values["top"] == 5 for values in client.searches))
        self.assertEqual(result["source_errors"], {})

    def test_follow_lookup_failure_is_visible_and_cannot_suggest_cleanup(self):
        class Client:
            def request(self, method, path, *, params=None):
                return {"value": [mail(str(index), days=10) for index in range(3)]} if "inbox/messages" in path else {"value": []}
            def mail_search(self, values):
                raise RuntimeError("Followed conversation unavailable")

        result = email_triage.collect(Client(), {"followed_threads": [followed("missing")]})
        self.assertTrue(result["source_errors"])
        self.assertEqual(result["sender_suggestions"], [])

    def test_sent_only_recent_sample_still_fetches_followed_incoming_mail(self):
        outgoing = mail("my-sent", **{"from": {"emailAddress": {"address": "me@example.test"}}})
        incoming = mail("incoming-followed")

        class Client:
            def __init__(self):
                self.searches = []
            def request(self, method, path, *, params=None):
                if path in ("me/messages", "me/mailFolders/sentitems/messages"):
                    return {"value": [copy.deepcopy(outgoing)]}
                return {"value": []}
            def mail_search(self, values):
                self.searches.append(copy.deepcopy(values))
                return [copy.deepcopy(incoming)]

        client = Client()
        result = email_triage.collect(client, {"followed_threads": [followed()]})
        self.assertEqual(len(client.searches), 1)
        self.assertEqual(client.searches[0]["top"], 5)
        self.assertEqual(result["active_threads"][0]["latest"]["id"], "incoming-followed")
        self.assertTrue(result["active_threads"][0]["followed"])


if __name__ == "__main__":
    unittest.main()
