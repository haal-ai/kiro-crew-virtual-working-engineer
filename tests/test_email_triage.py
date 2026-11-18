"""Offline email triage regressions; no account, browser or mailbox writes."""
from __future__ import annotations

import copy
import json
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

from backend import email_triage as triage
from backend.source_content import compact_source
from backend.teams_coverage import compact_brief


def message(identifier, *, sender="updates@example.test", days=10, read=False,
            conversation=None, current=None, **extra):
    stamp = (current or datetime.now(timezone.utc)) - timedelta(days=days)
    return {"id": identifier, "subject": "Mail " + identifier,
            "from": {"emailAddress": {"address": sender, "name": "Sender"}},
            "conversationId": conversation or "thread-" + identifier,
            "receivedDateTime": stamp.isoformat(), "sentDateTime": stamp.isoformat(),
            "isRead": read, "isDraft": False, "parentFolderId": "inbox-id",
            "importance": "normal", "flag": {"flagStatus": "notFlagged"},
            "webLink": "https://outlook.office.com/mail/" + identifier,
            "bodyPreview": "Preview", **extra}


class FakeClient:
    def __init__(self, *, inbox=None, recent=None, sent=None, responses=None,
                 snapshots=None, move_error=None, mark_error=None):
        self.responses = {
            "me/mailFolders/inbox/messages": {"value": inbox or []},
            "me/messages": {"value": recent or []},
            "me/mailFolders/sentitems/messages": {"value": sent or []},
            "me/mailFolders/inbox": {"id": "inbox-id"},
            "me/mailFolders/archive": {"id": "archive-id"},
            **(responses or {}),
        }
        self.snapshots = {item["id"]: item for item in inbox or []}
        self.snapshots.update(snapshots or {})
        self.calls, self.writes = [], []
        self.move_error, self.mark_error = move_error, mark_error

    @staticmethod
    def _id(value):
        return quote(value, safe="")

    def request(self, method, path, *, params=None):
        self.calls.append((method, path, copy.deepcopy(params)))
        if path in self.responses:
            result = self.responses[path]
        elif path.startswith("me/messages/"):
            identifier = next((key for key in self.snapshots if self._id(key) == path[len("me/messages/"):]), None)
            if identifier is None:
                raise AssertionError("Unreviewed message read: " + path)
            result = self.snapshots[identifier]
        else:
            raise AssertionError("Unexpected source read: " + path)
        if isinstance(result, Exception):
            raise result
        return copy.deepcopy(result)

    def mail_move(self, data):
        self.writes.append(("move", copy.deepcopy(data)))
        if self.move_error:
            raise self.move_error
        return {"id": "moved-" + data["message_id"]}

    def mail_set_read(self, data):
        self.writes.append(("read", copy.deepcopy(data)))
        if self.mark_error:
            raise self.mark_error
        return {"id": data["message_id"], "isRead": True}


class EmailAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.current = datetime(2026, 10, 15, 8, tzinfo=timezone.utc)

    def mail(self, identifier, **options):
        return message(identifier, current=self.current, **options)

    def analyze(self, inbox=None, recent=None, sent=None):
        return triage.analyze(inbox or [], recent or [], sent or [], self.current)

    def test_meeting_requests_and_rsvp_replies_are_not_email_interests_or_cleanup(self):
        incoming = [self.mail("invite", conversation="meeting", **{"@odata.type": "#Microsoft.OutlookServices.EventMessage"}),
                    self.mail("update", conversation="meeting", meetingMessageType="meetingRequest")]
        sent = [self.mail("rsvp", conversation="meeting", messageClass="IPM.Schedule.Meeting.Resp.Pos")]
        result = self.analyze(inbox=incoming * 3, recent=incoming, sent=sent)
        self.assertEqual(result["active_threads"], [])
        self.assertEqual(result["sender_suggestions"], [])

    def test_calendar_subject_words_do_not_hide_ordinary_conversation(self):
        incoming = [self.mail("in1", conversation="real", subject="Accepted: contract proposal"),
                    self.mail("in2", conversation="real", subject="Our meeting agenda")]
        sent = [self.mail("sent", conversation="real", **{"@odata.type": "#Microsoft.OutlookServices.Message"})]
        invite = self.mail("invite", conversation="real", **{"@odata.type": "#microsoft.graph.eventMessageRequest"})
        result = self.analyze(recent=[*incoming, invite], sent=sent)
        self.assertEqual(len(result["active_threads"]), 1)
        self.assertEqual(result["active_threads"][0]["message_count"], 3)
        self.assertFalse(triage.is_meeting_message(incoming[0]))

    def test_review_discloses_excluded_calendar_mail_counts(self):
        invite = self.mail("invitation", **{"@odata.type": "#Microsoft.OutlookServices.EventMessage"})
        client = FakeClient(inbox=[invite], recent=[invite], sent=[self.mail("rsvp", meetingMessageType="meetingAccepted")])
        result = triage.collect(client)
        self.assertEqual(result["coverage"]["meeting_messages_excluded"], {"inbox": 1, "recent": 1, "sent": 1})
        self.assertTrue(any("Meetings" in note for note in result["_content_notes"]))
        compact, _ = compact_source("email_triage", result)
        self.assertEqual(compact["coverage"]["meeting_messages_excluded"], result["coverage"]["meeting_messages_excluded"])

    def test_daily_brief_email_excludes_typed_calendar_messages(self):
        invitation = self.mail("invite", **{"@odata.type": "#Microsoft.OutlookServices.EventMessage"})
        ordinary = self.mail("normal")
        class Parent:
            def daily_brief(self, data):
                return {"email": [invitation, ordinary], "calendar": [], "source_errors": {}}
        client = triage.email_client(Parent)()
        result = client.daily_brief({"sources": ["calendar"], "email_top": 15})
        self.assertEqual([mail["id"] for mail in result["email"]], [ordinary["id"]])

    def test_active_thread_requires_three_recent_messages_and_both_directions(self):
        incoming = [self.mail("in1", days=2, conversation="active"),
                    self.mail("in2", days=1, conversation="active")]
        outgoing = self.mail("out1", days=3, conversation="active")
        result = self.analyze(recent=incoming + [outgoing], sent=[outgoing])
        active = result["active_threads"]
        self.assertEqual(len(active), 1)
        self.assertEqual((active[0]["message_count"], active[0]["sent_count"], active[0]["received_count"]), (3, 1, 2))
        self.assertEqual(active[0]["latest"]["id"], "in2")
        self.assertEqual(result["active_conversation_ids"], ["active"])
        for recent, sent in ((incoming, []), (incoming[:1], [outgoing]), ([], [outgoing])):
            with self.subTest(recent=recent, sent=sent):
                self.assertEqual(self.analyze(recent=recent, sent=sent)["active_threads"], [])

    def test_interest_expires_after_fifteen_days_and_drafts_do_not_count(self):
        received = [self.mail("in1", days=1, conversation="thread"),
                    self.mail("draft", days=1, conversation="thread", isDraft=True),
                    self.mail("old", days=16, conversation="thread")]
        sent = [self.mail("out", days=1, conversation="thread")]
        self.assertEqual(self.analyze(recent=received, sent=sent)["active_threads"], [])

    def test_three_old_unread_messages_propose_exact_sender_without_writes(self):
        inbox = [self.mail(str(index), sender="Updates@Example.Test", days=8 + index) for index in range(3)]
        result = self.analyze(inbox=inbox)
        suggestion = result["sender_suggestions"][0]
        self.assertEqual((suggestion["sender"], suggestion["unread_count"], suggestion["read_count"], suggestion["checked_count"]),
                         ("updates@example.test", 3, 0, 3))
        self.assertEqual(suggestion["rule_proposal"]["from_address"], "updates@example.test")
        self.assertEqual(suggestion["rule_proposal"]["destination"], "Archive")
        self.assertTrue(suggestion["rule_proposal"]["mark_as_read"])
        self.assertIn("observed", suggestion["reason"])
        self.assertNotIn("never", suggestion["reason"].lower())
        self.assertEqual({item["id"] for item in suggestion["messages"]}, {"0", "1", "2"})

    def test_recent_only_or_infrequent_or_regularly_read_senders_not_suggested(self):
        cases = [[self.mail(str(index), days=1) for index in range(3)],
                 [self.mail(str(index)) for index in range(2)],
                 [self.mail(str(index), read=index == 0) for index in range(5)]]
        for inbox in cases:
            with self.subTest(inbox=inbox):
                self.assertEqual(self.analyze(inbox=inbox)["sender_suggestions"], [])

    def test_ninety_percent_threshold_is_explicit_and_cleanup_preview_is_bounded(self):
        inbox = [self.mail(str(index), read=index == 0) for index in range(10)]
        suggestion = self.analyze(inbox=inbox)["sender_suggestions"][0]
        self.assertEqual((suggestion["read_count"], suggestion["unread_count"]), (1, 9))
        self.assertIn("90%", suggestion["reason"])
        inbox = [self.mail(str(index)) for index in range(25)]
        self.assertEqual(len(self.analyze(inbox=inbox)["sender_suggestions"][0]["messages"]), 20)

    def test_recent_reply_protects_sender_even_below_active_thread_threshold(self):
        inbox = [self.mail(str(index)) for index in range(3)]
        inbox[0]["conversationId"] = "replied"
        sent = [self.mail("out", conversation="replied", days=1)]
        result = self.analyze(inbox=inbox, sent=sent)
        self.assertEqual(result["active_threads"], [])
        self.assertIn("updates@example.test", result["protected_senders"])
        self.assertEqual(result["sender_suggestions"], [])

    def test_high_importance_or_followup_flag_protects_whole_sender(self):
        for protection in ({"importance": "High"}, {"flag": {"flagStatus": "flagged"}}):
            inbox = [self.mail(str(index)) for index in range(3)]
            recent = [self.mail("important", **protection)]
            with self.subTest(protection=protection):
                self.assertEqual(self.analyze(inbox=inbox, recent=recent)["sender_suggestions"], [])

    def test_recent_sent_recipient_protected_without_received_reply(self):
        inbox = [self.mail(str(index)) for index in range(3)]
        sent = [self.mail("out", sender="me@example.test", days=1,
                          toRecipients=[{"emailAddress": {"address": "UPDATES@example.test"}}])]
        result = self.analyze(inbox=inbox, sent=sent)
        self.assertIn("updates@example.test", result["protected_senders"])
        self.assertEqual(result["sender_suggestions"], [])


class EmailCollectionTests(unittest.TestCase):
    def test_scans_use_inbox_history_and_fifteen_day_sent_window_without_writes(self):
        client = FakeClient(inbox=[message(str(index)) for index in range(3)])
        result = triage.collect(client)
        self.assertEqual(result["coverage"]["history_days"], 90)
        self.assertEqual(result["coverage"]["interest_days"], 15)
        self.assertEqual(result["coverage"]["inbox_checked"], 3)
        self.assertEqual(client.writes, [])
        self.assertTrue(all(method == "GET" for method, _, _ in client.calls))
        sent_query = client.calls[2][2]
        self.assertTrue(sent_query["$filter"].startswith("sentDateTime ge "))
        self.assertEqual(sent_query["$orderby"], "sentDateTime desc")
        self.assertIn("conversationId", sent_query["$select"])
        self.assertIn("isdraft", sent_query["$select"].lower())

    def test_valid_continuation_preserves_filter_only_on_initial_request(self):
        following = "https://outlook.office.com/api/v2.0/me/mailFolders/inbox/messages?$skip=100"
        client = FakeClient(responses={
            "me/mailFolders/inbox/messages": {"value": [message("a")], "@odata.nextLink": following},
            following: {"value": [message("b"), message("c")]},
        })
        result = triage.collect(client)
        self.assertEqual(result["coverage"]["inbox_checked"], 3)
        self.assertEqual(client.calls[1], ("GET", following, None))
        self.assertEqual(result["source_errors"], {})

    def test_untrusted_cross_mailbox_or_different_collection_continuation_rejected(self):
        for next_url in ("https://example.test/api/v2.0/me/mailFolders/inbox/messages?page=2",
                         "http://outlook.office.com/api/v2.0/me/mailFolders/inbox/messages?page=2",
                         "https://outlook.office.com/api/v2.0/users/other/mailFolders/inbox/messages?page=2",
                         "https://outlook.office.com/api/v2.0/me/messages?page=2",
                         "https://outlook.office.com/api/v2.0/me/mailFolders/inbox/messages#fragment"):
            client = FakeClient(responses={"me/mailFolders/inbox/messages": {
                "value": [message(str(index)) for index in range(3)], "@odata.nextLink": next_url}})
            with self.subTest(next_url=next_url):
                result = triage.collect(client)
                self.assertIn("inbox", result["source_errors"])
                self.assertEqual(result["sender_suggestions"], [])
                self.assertFalse(any(path == next_url for _, path, _ in client.calls))

    def test_failed_sent_scan_cannot_become_disinterest_evidence(self):
        client = FakeClient(inbox=[message(str(index)) for index in range(3)], responses={
            "me/mailFolders/sentitems/messages": RuntimeError("Outlook unavailable")})
        result = triage.collect(client)
        self.assertIn("sent", result["source_errors"])
        self.assertEqual(result["sender_suggestions"], [])

    def test_limit_reports_sample_and_avoids_following_more_pages(self):
        following = "https://outlook.office.com/api/v2.0/me/mailFolders/inbox/messages?$skip=500"
        client = FakeClient(responses={"me/mailFolders/inbox/messages": {
            "value": [message(str(index)) for index in range(500)], "@odata.nextLink": following}})
        result = triage.collect(client)
        self.assertEqual(result["coverage"]["inbox_checked"], 500)
        self.assertTrue(any("sample" in note for note in result["_content_notes"]))
        self.assertFalse(any(path == following for _, path, _ in client.calls))


class EmailCleanupTests(unittest.TestCase):
    def fixture(self, **options):
        inbox = [message(str(index)) for index in range(3)]
        return FakeClient(inbox=inbox, **options), {
            "sender": "updates@example.test", "message_ids": ["0", "1"], "confirm": True}

    def test_validation_requires_explicit_approval_exact_shape_and_bounded_ids(self):
        _, valid = self.fixture()
        self.assertEqual(triage.cleanup_values(valid), valid)
        for invalid in ({**valid, "confirm": False}, {**valid, "confirm": 1},
                        {**valid, "message_ids": []}, {**valid, "message_ids": [str(index) for index in range(21)]},
                        {**valid, "sender": "not-an-address"}, {**valid, "sender": "white space@example.test"},
                        {**valid, "destination": "DeletedItems"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                triage.cleanup_values(invalid)

    def test_duplicate_reviewed_ids_are_deduplicated_before_writes(self):
        client, values = self.fixture()
        values["message_ids"] = ["0", "0"]
        result = triage.cleanup(client, values)
        self.assertEqual(result["moved_count"], 1)
        self.assertEqual([kind for kind, _ in client.writes], ["move", "read"])

    def test_only_reviewed_messages_moved_then_new_ids_marked_read(self):
        client, values = self.fixture()
        result = triage.cleanup(client, values)
        self.assertEqual(result["moved_count"], 2)
        self.assertEqual(result["read_count"], 2)
        self.assertFalse(result["partial"])
        self.assertEqual(client.writes, [
            ("move", {"message_id": "0", "destination_id": "archive-id", "confirm": True}),
            ("read", {"message_id": "moved-0", "is_read": True, "confirm": True}),
            ("move", {"message_id": "1", "destination_id": "archive-id", "confirm": True}),
            ("read", {"message_id": "moved-1", "is_read": True, "confirm": True}),
        ])

    def test_changed_sender_read_state_folder_or_priority_skipped(self):
        mutations = [{"from": {"emailAddress": {"address": "other@example.test"}}},
                     {"isRead": True}, {"parentFolderId": "other-folder"},
                     {"importance": "high"}, {"flag": {"flagStatus": "flagged"}}]
        for mutation in mutations:
            changed = message("0", **mutation)
            client, values = self.fixture(snapshots={"0": changed})
            values["message_ids"] = ["0"]
            with self.subTest(mutation=mutation):
                result = triage.cleanup(client, values)
                self.assertEqual(client.writes, [])
                self.assertTrue(result["partial"])
                self.assertIn("skipped", result["receipts"][0])

    def test_unreviewed_or_no_longer_suggested_id_never_written(self):
        client, values = self.fixture()
        values["message_ids"] = ["not-in-preview"]
        result = triage.cleanup(client, values)
        self.assertEqual(client.writes, [])
        self.assertEqual(result["moved_count"], 0)
        self.assertIn("skipped", result["receipts"][0])

    def test_missing_sent_scan_blocks_every_write(self):
        client, values = self.fixture(responses={"me/mailFolders/sentitems/messages": RuntimeError("Unavailable")})
        with self.assertRaises(ValueError):
            triage.cleanup(client, values)
        self.assertEqual(client.writes, [])

    def test_truncated_sent_scan_blocks_every_write(self):
        following = "https://outlook.office.com/api/v2.0/me/mailFolders/sentitems/messages?$skip=500"
        rows = [message("out" + str(index), sender="me@example.test", days=1) for index in range(500)]
        client, values = self.fixture(responses={"me/mailFolders/sentitems/messages": {
            "value": rows, "@odata.nextLink": following}})
        with self.assertRaises(ValueError):
            triage.cleanup(client, values)
        self.assertEqual(client.writes, [])

    def test_truncated_inbox_can_clean_reviewed_sample_after_complete_sent_check(self):
        following = "https://outlook.office.com/api/v2.0/me/mailFolders/inbox/messages?$skip=500"
        rows = [message(str(index)) for index in range(500)]
        client, values = self.fixture(responses={"me/mailFolders/inbox/messages": {
            "value": rows, "@odata.nextLink": following}})
        result = triage.cleanup(client, values)
        self.assertEqual((result["moved_count"], result["read_count"]), (2, 2))

    def test_recent_reply_blocks_reviewed_sender(self):
        client, values = self.fixture(sent=[message("out", days=1, conversation="thread-0")])
        with self.assertRaises(ValueError):
            triage.cleanup(client, values)
        self.assertEqual(client.writes, [])

    def test_mark_read_failure_reports_moved_item_without_false_success(self):
        client, values = self.fixture(mark_error=RuntimeError("Read state rejected"))
        values["message_ids"] = ["0"]
        result = triage.cleanup(client, values)
        self.assertEqual((result["moved_count"], result["read_count"]), (1, 0))
        self.assertTrue(result["partial"])
        self.assertTrue(result["receipts"][0]["moved"])
        self.assertFalse(result["receipts"][0]["marked_read"])
        self.assertIn("error", result["receipts"][0])

    def test_move_failure_does_not_mark_original_read(self):
        client, values = self.fixture(move_error=RuntimeError("Move rejected"))
        values["message_ids"] = ["0"]
        result = triage.cleanup(client, values)
        self.assertEqual((result["moved_count"], result["read_count"]), (0, 0))
        self.assertEqual([kind for kind, _ in client.writes], ["move"])
        self.assertTrue(result["partial"])


def load_workflows():
    manager = types.ModuleType("lib.auth_manager")
    manager.auth_manager = object()
    with patch.dict(sys.modules, {"lib.auth_manager": manager}), patch.object(sys, "path", list(sys.path)):
        module = runpy.run_path(str(ROOT / "vendor/.agents/skills/use-m365-workflows/tools/m365_workflows.py"))
    return triage.email_client(module["M365Workflows"])


class WireAuth:
    def __init__(self):
        self.calls = []

    def get_token(self, service, **options):
        self.calls.append((service, options))
        return "offline-test-bearer"


class WireResponse:
    status_code = 200
    ok = True
    content = b"{}"
    text = ""
    headers = {}

    def __init__(self, body, url):
        self.body, self.url = body, url

    def json(self):
        return copy.deepcopy(self.body)


class WireSession:
    def __init__(self, bodies):
        self.headers = {}
        self.bodies = iter(bodies)
        self.calls = []

    def request(self, method, url, **options):
        self.calls.append((method, url, copy.deepcopy(options)))
        return WireResponse(next(self.bodies), url)


class EmailCompactionTests(unittest.TestCase):
    def large_review(self):
        def sample(sender_index, message_index):
            identifier = f"AAMk-sender-{sender_index:02d}-message-{message_index:02d}-" + "a" * 150
            return {"id": identifier, "conversationId": "AAQk-conversation-" + identifier,
                    "subject": "A source-linked email message with a realistic Outlook identifier",
                    "webLink": "https://outlook.office.com/mail/deeplink/read/" + identifier + "?context=" + "b" * 280,
                    "receivedDateTime": "2026-10-14T10:30:00Z", "bodyPreview": "Email content. " * 80}

        active = [{"conversation_id": "active-" + str(index) + "c" * 170,
                   "subject": "Active email discussion " + str(index), "message_count": 5,
                   "sent_count": 2, "received_count": 3, "latest": sample(index, 99),
                   "reason": "More than two messages in 15 days, including a reply from you."}
                  for index in range(20)]
        senders = [{"sender": f"updates-{index:02d}@example.test", "name": "Newsletter " + str(index),
                    "unread_count": 20, "read_count": 0, "checked_count": 20,
                    "reason": "No read messages observed in the checked Inbox sample.",
                    "messages": [sample(index, message_index) for message_index in range(20)],
                    "rule_proposal": {"from_address": f"updates-{index:02d}@example.test",
                                      "destination": "Archive", "mark_as_read": True,
                                      "description": "Move future messages from this exact sender to Archive and mark as read."}}
                   for index in range(20)]
        return {"active_threads": active, "sender_suggestions": senders, "source_errors": {},
                "generated_at": "2026-10-15T08:00:00Z", "coverage": {
                    "history_days": 90, "interest_days": 15, "inbox_checked": 500,
                    "recent_checked": 200, "sent_checked": 80, "limited_sources": ["inbox"]},
                "_content_notes": ["Inbox: a checked sample of recent email."]}

    def test_large_review_fits_transport_by_reducing_previews_without_losing_counts_or_ids(self):
        original = self.large_review()
        before = copy.deepcopy(original)
        compact, notes = triage.compact_triage(original, budget=100_000)
        size = len(json.dumps({"data": compact, "notes": notes}, ensure_ascii=False,
                              separators=(",", ":")).encode("utf-8"))
        self.assertLessEqual(size, 100_000)
        self.assertEqual(original, before, "Compaction must not mutate the collected review")
        self.assertEqual(len(compact["sender_suggestions"]), 20)
        self.assertEqual(len(compact["active_threads"]), 20)
        self.assertLess(sum(len(item["messages"]) for item in compact["sender_suggestions"]), 400)
        self.assertTrue(any("Only displayed messages" in note for note in notes))
        originals = {item["sender"]: item for item in before["sender_suggestions"]}
        for sender in compact["sender_suggestions"]:
            expected = originals[sender["sender"]]
            for key in ("unread_count", "read_count", "checked_count", "rule_proposal"):
                self.assertEqual(sender[key], expected[key])
            expected_messages = {item["id"]: item for item in expected["messages"]}
            self.assertTrue(sender["messages"])
            for retained in sender["messages"]:
                self.assertIn(retained["id"], expected_messages)
                original_message = expected_messages[retained["id"]]
                for key in ("id", "conversationId", "webLink"):
                    self.assertEqual(retained[key], original_message[key])
        active = {item["conversation_id"]: item for item in before["active_threads"]}
        for thread in compact["active_threads"]:
            expected = active[thread["conversation_id"]]
            for key in ("message_count", "sent_count", "received_count"):
                self.assertEqual(thread[key], expected[key])
            for key in ("id", "conversationId", "webLink"):
                self.assertEqual(thread["latest"][key], expected["latest"][key])

    def test_small_review_needs_no_selection_note_and_keeps_all_preview_identities(self):
        review = self.large_review()
        review["sender_suggestions"] = review["sender_suggestions"][:1]
        review["sender_suggestions"][0]["messages"] = review["sender_suggestions"][0]["messages"][:3]
        review["active_threads"] = review["active_threads"][:1]
        compact, notes = triage.compact_triage(review)
        self.assertEqual(len(compact["sender_suggestions"][0]["messages"]), 3)
        self.assertFalse(any("Only displayed messages" in note for note in notes))
        for selected, original in zip(compact["sender_suggestions"][0]["messages"],
                                      review["sender_suggestions"][0]["messages"]):
            self.assertEqual(selected["id"], original["id"])
            self.assertEqual(selected["webLink"], original["webLink"])

    def test_active_email_interest_survives_daily_brief_and_both_source_projections(self):
        review = self.large_review()

        class BaseClient:
            def daily_brief(self, data):
                return {"email": [message("daily-mail")], "calendar": [], "teams": {}, "source_errors": {}}

        client = triage.email_client(BaseClient)()
        client.email_triage = lambda _: copy.deepcopy(review)
        brief = client.daily_brief({"sources": ["email"]})
        self.assertEqual(brief["email_interest"], review["active_threads"])
        first, _ = compact_brief(brief)
        projected, _ = compact_source("daily_brief", first)
        self.assertEqual(len(projected["email_interest"]), 20)
        self.assertEqual(projected["email"][0]["id"], "daily-mail")
        expected = {item["conversation_id"]: item for item in review["active_threads"]}
        for thread in projected["email_interest"]:
            original = expected[thread["conversation_id"]]
            self.assertEqual(thread["message_count"], original["message_count"])
            self.assertEqual(thread["latest"]["id"], original["latest"]["id"])
            self.assertEqual(thread["latest"]["webLink"], original["latest"]["webLink"])

    def test_email_disabled_daily_brief_does_not_scan_mail_interest(self):
        class BaseClient:
            def daily_brief(self, data):
                return {"email": [], "calendar": [], "teams": {}, "source_errors": {}}

        client = triage.email_client(BaseClient)()
        def unexpected(_):
            self.fail("An email-disabled daily brief must not scan the mailbox")
        client.email_triage = unexpected
        result = client.daily_brief({"sources": ["teams"]})
        self.assertNotIn("email_interest", result)


class EmailWireTests(unittest.TestCase):
    def test_real_vendor_request_preserves_outlook_audience_and_native_fields(self):
        session, auth = WireSession([{"value": []}] * 3), WireAuth()
        client = load_workflows()(auth=auth, session=session)
        result = triage.collect(client)
        self.assertEqual(result["source_errors"], {})
        self.assertEqual([call[1] for call in session.calls], [
            "https://outlook.office.com/api/v2.0/me/mailFolders/inbox/messages",
            "https://outlook.office.com/api/v2.0/me/messages",
            "https://outlook.office.com/api/v2.0/me/mailFolders/sentitems/messages",
        ])
        self.assertEqual([service for service, _ in auth.calls], ["outlook"] * 3)
        self.assertTrue(all(options["key"] == "outlook" for _, options in auth.calls))
        first_params, sent_params = session.calls[0][2]["params"], session.calls[2][2]["params"]
        self.assertTrue(first_params["$filter"].startswith("ReceivedDateTime ge "))
        self.assertTrue(sent_params["$filter"].startswith("SentDateTime ge "))
        self.assertEqual(sent_params["$orderby"], "SentDateTime desc")
        fields = first_params["$select"].split(",")
        self.assertIn("ConversationId", fields)
        self.assertIn("ParentFolderId", fields)
        self.assertIn("IsDraft", fields)
        self.assertIn("IsRead", fields)
        self.assertTrue(all(call[0] == "GET" and call[2]["timeout"] == 60 for call in session.calls))

    def test_real_vendor_cleanup_uses_native_move_then_new_id_read_update(self):
        kind = load_workflows()
        inbox = [kind._outlook_json(message(str(index)), to_wire=True) for index in range(3)]
        session = WireSession([{"value": inbox}, {"value": []}, {"value": []},
                               {"Id": "inbox-id"}, {"Id": "archive-id"}, inbox[0],
                               {"Id": "moved-0"}, {"Id": "moved-0", "IsRead": True}])
        client = kind(auth=WireAuth(), session=session)
        result = triage.cleanup(client, {"sender": "updates@example.test", "message_ids": ["0"], "confirm": True})
        self.assertEqual((result["moved_count"], result["read_count"]), (1, 1))
        move, mark = session.calls[-2:]
        self.assertEqual(move[:2], ("POST", "https://outlook.office.com/api/v2.0/me/messages/0/move"))
        self.assertEqual(move[2]["json"], {"DestinationId": "archive-id"})
        self.assertEqual(mark[:2], ("PATCH", "https://outlook.office.com/api/v2.0/me/messages/moved-0"))
        self.assertEqual(mark[2]["json"], {"IsRead": True})

    def test_vendor_write_helpers_refuse_missing_confirm_before_http(self):
        session = WireSession([])
        client = load_workflows()(auth=WireAuth(), session=session)
        with self.assertRaises(ValueError):
            client.mail_move({"message_id": "0", "destination_id": "archive-id"})
        with self.assertRaises(ValueError):
            client.mail_set_read({"message_id": "0", "is_read": True})
        self.assertEqual(session.calls, [])


if __name__ == "__main__":
    unittest.main()
