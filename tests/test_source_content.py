"""Offline regressions for projecting large Microsoft source responses.

The fixtures mirror the nested shapes returned by the byte-pinned connector.
They deliberately exceed both the child stdout cap and the old payload cap;
no account, credential file, or network service is involved.
"""
from __future__ import annotations

import copy
import contextlib
import io
import json
import os
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import contracts
from backend.source_content import SourceLimitError, compact_source


def encoded_size(value):
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def html_body(label):
    # An Outlook template puts styles before the useful body. Extracting an
    # 8,000-character prefix before parsing would lose the action sentence.
    styles = ".OutlookTemplate{font-family:Arial;color:#252525;padding:8px;}" * 500
    scripts = "window.technicalTelemetry='DO_NOT_INCLUDE_SCRIPT';" * 200
    return (
        f"<html><head><style>{styles}</style><script>{scripts}</script></head>"
        f"<body><p>{label}: Décision — ship the accessibility review by Friday.</p>"
        "<p>Owner &amp; reviewer: Zoë. Confirm the café rollout in 東京.</p>"
        + "<div>Background discussion: équipe 🚀 東京 — customer context.</div>" * 300
        + "</body></html>"
    )


def event(index):
    return {
        "id": f"event-{index}",
        "subject": f"Accessibility review {index}",
        "webLink": f"https://outlook.office.com/calendar/item/event-{index}",
        "start": {"dateTime": "2026-10-14T09:30:00", "timeZone": "Europe/Paris"},
        "end": {"dateTime": "2026-10-14T10:00:00", "timeZone": "Europe/Paris"},
        "organizer": {"emailAddress": {"name": "Zoë Martin", "address": "zoe@example.invalid"}},
        "attendees": [
            {"emailAddress": {"name": f"Reviewer {person}", "address": f"reviewer{person}@example.invalid"},
             "type": "required", "status": {"response": "accepted", "time": "2026-10-13T12:00:00Z"},
             "@odata.type": "#microsoft.graph.attendee", "extensions": [{"technical": "x" * 12_000}]}
            for person in range(4)
        ],
        "location": {"displayName": "Paris / 東京", "uniqueIdType": "unknown"},
        "isCancelled": False,
        "bodyPreview": f"Event {index}: Accessibility owners and Friday decision. " + "Meeting background. " * 600,
        "body": {"contentType": "HTML", "content": html_body(f"Event {index}")},
        "onlineMeeting": {"joinUrl": f"https://teams.microsoft.com/l/meetup-join/meeting-{index}"},
        "@odata.etag": 'W/"large-technical-etag"',
        "changeKey": "technical-change-key" * 1000,
    }


def email(index):
    return {
        "id": f"mail-{index}", "subject": f"Friday review {index}",
        "webLink": f"https://outlook.office.com/mail/item/mail-{index}",
        "receivedDateTime": "2026-10-14T07:45:00Z",
        "from": {"emailAddress": {"name": "Renée Chen", "address": "renee@example.invalid"}},
        "toRecipients": [{"emailAddress": {"name": "Zoë Martin", "address": "zoe@example.invalid"}}],
        "bodyPreview": f"Email {index}: Final review is Friday. " + "Customer notes. " * 500,
        "body": {"contentType": "HTML", "content": html_body(f"Email {index}")},
        "hasAttachments": True, "isRead": False,
        "attachments": [{"id": f"attachment-{index}", "name": "review.pdf", "contentType": "application/pdf",
                         "contentBytes": "BINARY_CONTENT_MUST_BE_REMOVED" * 3000}],
        "internetMessageHeaders": [{"name": "X-Technical-Header", "value": "trace" * 4000}],
    }


def message(index):
    card = {"type": "AdaptiveCard", "version": "1.4", "body": [
        {"type": "TextBlock", "text": f"Card {index}: Approve Friday accessibility review."},
        {"type": "TextBlock", "text": "Long customer context: Zoë — 東京 🚀. " * 2000},
    ], "actions": [{"type": "Action.OpenUrl", "title": "Open review",
                     "url": f"https://example.invalid/reviews/card-{index}"}]}
    return {
        "id": f"message-{index}", "messageType": "message",
        "webUrl": f"https://teams.microsoft.com/l/message/thread-{index}/message-{index}",
        "createdDateTime": "2026-10-14T08:15:00Z",
        "lastModifiedDateTime": "2026-10-14T08:20:00Z",
        "from": {"user": {"id": "user-zoe", "displayName": "Zoë Martin"}},
        "body": {"contentType": "html", "content": html_body(f"Message {index}")},
        "attachments": [{"id": f"card-{index}", "contentType": "application/vnd.microsoft.card.adaptive",
                         "name": "Review approval", "content": json.dumps(card, ensure_ascii=False)}],
        "reactions": [{"reactionType": "like", "createdDateTime": "2026-10-14T08:21:00Z",
                       "user": {"user": {"id": "reviewer", "displayName": "Reviewer"}}}] * 200,
        "etag": "technical-message-etag" * 1000,
    }


def daily_brief():
    return {
        "generated_at": "2026-10-14T08:30:00+00:00",
        "email": [email(index) for index in range(6)],
        "calendar": [event(index) for index in range(12)],
        "teams": {
            "chats": [{"chat": {"id": "chat-1", "topic": "Accessibility release",
                                 "webUrl": "https://teams.microsoft.com/l/chat/chat-1",
                                 "members": [{"userId": "user-zoe", "displayName": "Zoë Martin"}]},
                       "messages": [message(index) for index in range(4)]}],
            "channels": [{"team_id": "team-1", "channel": {"id": "channel-1", "displayName": "Reviews",
                                                               "webUrl": "https://teams.microsoft.com/l/channel/channel-1"},
                          "messages": [message(index) for index in range(4, 6)]}],
        },
        "source_errors": {},
        "notes": ["Source data only; calling agent must summarize and cite webLink values."],
    }


def selected_records(value):
    """Only the selected mail, events and messages, not nested attachment IDs."""
    records = list(value.get("email", [])) + list(value.get("calendar", []))
    if value.get("event"):
        records.append(value["event"])
    records.extend(value.get("documents", []))
    teams = value.get("teams", {})
    digests = teams.get("chats", []) + teams.get("channels", []) if isinstance(teams, dict) else teams
    for digest in digests:
        records.extend(digest.get("messages", []))
    return records


class SourceContentTests(unittest.TestCase):
    def assert_budget(self, data, notes, budget=100_000):
        self.assertLessEqual(encoded_size({"data": data, "notes": notes}), budget)

    def assert_records_preserved(self, before, after):
        expected = selected_records(before)
        actual = selected_records(after)
        self.assertEqual([item["id"] for item in actual], [item["id"] for item in expected])
        for original, projected in zip(expected, actual):
            for field in ("subject", "name", "webLink", "webUrl", "receivedDateTime", "createdDateTime", "start", "end"):
                if field in original:
                    self.assertEqual(projected[field], original[field], (original["id"], field))

    def test_large_daily_brief_keeps_all_selected_items_and_source_links(self):
        original = daily_brief()
        saved = copy.deepcopy(original)
        self.assertGreater(encoded_size(original), 300_000)
        with self.assertRaisesRegex(ValueError, "150 KB"):
            contracts.bounded_payload(original)
        data, notes = compact_source("daily_brief", original)
        self.assert_budget(data, notes)
        self.assert_records_preserved(original, data)
        self.assertEqual(contracts.source_item_count("daily_brief", data), 24)
        projected_links = contracts.source_links(data)
        for link in contracts.source_links(original):
            self.assertIn(link, projected_links)
        projected_urls = {link["url"] for link in projected_links}
        self.assertTrue({f"https://example.invalid/reviews/card-{index}" for index in range(6)}.issubset(projected_urls))
        self.assertEqual(data["generated_at"], original["generated_at"])
        self.assertEqual(data["teams"]["chats"][0]["chat"]["id"], "chat-1")
        self.assertEqual(data["teams"]["channels"][0]["team_id"], "team-1")
        self.assertEqual(data["teams"]["channels"][0]["channel"]["id"], "channel-1")
        self.assertEqual(original, saved, "Projection must not alter the connector response")

    def test_html_plaintext_is_extracted_before_clipping_and_shortening_is_explicit(self):
        original = {"id": "event-html", "subject": "Friday approval", "body": {"contentType": "HTML", "content": html_body("Approval")}}
        data, notes = compact_source("calendar_read", original, budget=12_000)
        text = json.dumps(data, ensure_ascii=False)
        self.assertIn("Approval: Décision", text)
        self.assertIn("ship the accessibility review by Friday", text)
        self.assertIn("Owner & reviewer: Zoë", text)
        self.assertNotIn("OutlookTemplate", text)
        self.assertNotIn("DO_NOT_INCLUDE_SCRIPT", text)
        self.assertNotIn("<p>", text)
        self.assertTrue(data.get("_content_shortened"))
        self.assertTrue(notes)
        self.assertTrue(all(isinstance(note, str) and note for note in notes))
        self.assertTrue(data.get("_content_notes"))
        self.assert_budget(data, notes, 12_000)

    def test_meeting_prep_keeps_event_attendees_dates_and_document_context(self):
        original = {"event": event(0), "email": [email(0), email(1)],
                    "documents": [{"id": "file-1", "name": "Friday review.docx", "webUrl": "https://example.invalid/files/file-1",
                                   "lastModifiedDateTime": "2026-10-13T16:00:00Z", "description": "Review context. " * 5000,
                                   "@microsoft.graph.downloadUrl": "https://download.invalid/private?tempauth=secret"}],
                    "teams": [{"chat_id": "chat-1", "messages": [message(0)]}],
                    "notes": ["Source material only; calling agent prepares attendee context."]}
        data, notes = compact_source("meeting_prep", original)
        self.assert_budget(data, notes)
        self.assert_records_preserved(original, data)
        self.assertEqual(contracts.source_item_count("meeting_prep", data), 5)
        self.assertEqual(data["teams"][0]["chat_id"], "chat-1")
        self.assertEqual(data["event"]["organizer"], original["event"]["organizer"])
        self.assertEqual([a["emailAddress"] for a in data["event"]["attendees"]],
                         [a["emailAddress"] for a in original["event"]["attendees"]])
        serialized = json.dumps(data, ensure_ascii=False)
        self.assertNotIn("contentBytes", serialized)
        self.assertNotIn("BINARY_CONTENT_MUST_BE_REMOVED", serialized)
        self.assertNotIn("technical-change-key", serialized)
        self.assertNotIn("@microsoft.graph.downloadUrl", serialized)
        self.assertNotIn("tempauth=secret", serialized)

    def test_unicode_excerpts_fit_utf8_budget_and_keep_every_message_identity(self):
        original = [{"id": f"unicode-{index}", "createdDateTime": "2026-10-14T08:15:00Z",
                     "webUrl": f"https://teams.microsoft.com/l/message/unicode-{index}",
                     "body": {"contentType": "text", "content": f"Priority {index}: " + "東京 🚀 café Zoë — " * 10_000}}
                    for index in range(12)]
        data, notes = compact_source("teams_chat_messages", original, budget=16_000)
        self.assertIsInstance(data, list)
        self.assertEqual(len(data), len(original))
        self.assertEqual([item["id"] for item in data], [item["id"] for item in original])
        self.assertEqual([item["webUrl"] for item in data], [item["webUrl"] for item in original])
        for index, item in enumerate(data):
            self.assertIn(f"Priority {index}:", json.dumps(item, ensure_ascii=False))
        self.assertTrue(notes)
        self.assert_budget(data, notes, 16_000)

    def test_source_errors_and_partial_digest_are_preserved(self):
        original = {"email": [], "calendar": [{"id": "available-event", "subject": "Planning"}],
                    "teams": {"chats": [{"chat": {"id": "denied-chat"}, "error": "HTTP 403: Teams permission denied"}], "channels": []},
                    "source_errors": {"email": "HTTP 401: Outlook credential unavailable"}}
        data, notes = compact_source("daily_brief", original)
        self.assertEqual(contracts.source_errors(data), contracts.source_errors(original))
        self.assertEqual(data["calendar"][0]["id"], "available-event")
        self.assertEqual(data["teams"]["chats"][0]["chat"]["id"], "denied-chat")
        self.assertEqual(contracts.source_item_count("daily_brief", data), 1)
        self.assert_budget(data, notes)

    def test_large_attendee_and_cc_lists_keep_original_counts_across_second_compaction(self):
        attendee_totals = [145, 145, 145, 144, 144]

        def recipient(index):
            return {"emailAddress": {
                "name": f"Dr. Zoë Martin {index} — Accessibility and Customer Experience Council (France)",
                "address": f"reviewer-{index:04d}@global-accessibility-council.example.invalid",
            }}

        events = []
        for index, total in enumerate(attendee_totals):
            events.append({
                "id": f"council-event-{index}", "subject": f"Global accessibility council {index}",
                "webLink": f"https://outlook.office.com/calendar/item/council-event-{index}",
                "start": {"dateTime": "2026-10-14T09:30:00", "timeZone": "Europe/Paris"},
                "end": {"dateTime": "2026-10-14T10:00:00", "timeZone": "Europe/Paris"},
                "attendees": [{**recipient(person), "type": "required",
                               "status": {"response": "accepted", "time": "2026-10-13T12:00:00Z"}}
                              for person in range(total)],
            })
        mail = {"id": "council-mail", "subject": "Friday council approval",
                "webLink": "https://outlook.office.com/mail/item/council-mail",
                "receivedDateTime": "2026-10-14T07:45:00Z",
                "ccRecipients": [recipient(index) for index in range(405)],
                "bodyPreview": "Decision: approve the Friday customer rollout."}
        messages = [{"id": f"council-message-{index}",
                     "webUrl": f"https://teams.microsoft.com/l/message/council/council-message-{index}",
                     "createdDateTime": "2026-10-14T08:15:00Z",
                     "body": {"contentType": "text", "content":
                              f"Decision {index}: approve the Friday customer rollout. " + "Follow-up customer context. " * 180}}
                    for index in range(20)]
        original = {"email": [mail], "calendar": events,
                    "teams": {"chats": [{"chat": {"id": "council-chat", "topic": "Council review"}, "messages": messages}], "channels": []},
                    "source_errors": {}}
        saved = copy.deepcopy(original)
        self.assertEqual(sum(len(item["attendees"]) for item in events), 723)
        self.assertEqual(len(mail["ccRecipients"]), 405)
        self.assertGreater(encoded_size(original), 150_000)

        data, notes = compact_source("daily_brief", original)
        self.assert_budget(data, notes)
        self.assert_records_preserved(original, data)
        self.assertEqual(contracts.source_item_count("daily_brief", data), 26)
        self.assertEqual(contracts.source_links(data), contracts.source_links(original))
        for item, total in zip(data["calendar"], attendee_totals):
            self.assertGreater(len(item["attendees"]), 0)
            self.assertLess(len(item["attendees"]), total)
            self.assertEqual(item["attendees_count"], total)
        self.assertEqual(sum(item["attendees_count"] for item in data["calendar"]), 723)
        self.assertGreater(len(data["email"][0]["ccRecipients"]), 0)
        self.assertLess(len(data["email"][0]["ccRecipients"]), 405)
        self.assertEqual(data["email"][0]["ccRecipients_count"], 405)
        self.assertTrue(any("participant" in note.lower() and "total" in note.lower() for note in notes))
        self.assertTrue(any("original" in note.lower() for note in notes))
        self.assertEqual(data["_content_notes"], notes)

        second, second_notes = compact_source("daily_brief", data)
        self.assert_budget(second, second_notes)
        self.assert_records_preserved(original, second)
        self.assertEqual(contracts.source_links(second), contracts.source_links(original))
        self.assertEqual([item["attendees_count"] for item in second["calendar"]], attendee_totals)
        self.assertEqual(second["email"][0]["ccRecipients_count"], 405)
        self.assertEqual(second_notes, notes)
        self.assertEqual(second["_content_notes"], data["_content_notes"])
        self.assertEqual(original, saved)

    def test_native_array_is_never_silently_sliced_at_one_hundred_items(self):
        original = [{"id": f"selected-{index}", "name": f"Folder {index}"} for index in range(130)]
        data, notes = compact_source("mail_folders", original, budget=20_000)
        self.assertEqual(data, original)
        self.assertEqual(contracts.source_item_count("mail_folders", data), 130)
        self.assert_budget(data, notes, 20_000)

    def test_small_scalars_and_arrays_keep_their_native_shape(self):
        for original in (None, True, 42, "Ready", ["mail_search", "calendar_read"]):
            with self.subTest(original=original):
                data, notes = compact_source("auth_diagnostics", original)
                self.assertEqual(data, original)
                self.assertEqual(notes, [])

    def test_protected_metadata_over_budget_fails_without_dropping_records(self):
        original = [{"id": f"selected-{index}", "webUrl": "https://example.invalid/" + "identity" * 200}
                    for index in range(12)]
        saved = copy.deepcopy(original)
        with self.assertRaisesRegex(SourceLimitError, "(?i)(identity|metadata|source|budget|limit)"):
            compact_source("teams_chat_messages", original, budget=2_000)
        self.assertEqual(original, saved)

    def test_channel_replies_keep_identity_links_and_decision_text(self):
        original = [{"id": "thread-1", "webUrl": "https://teams.microsoft.com/l/message/channel-1/thread-1",
                     "body": {"contentType": "html", "content": "<p>Friday accessibility review.</p>"},
                     "replies": [
                         {"id": f"reply-{index}", "replyToId": "thread-1",
                          "webUrl": f"https://teams.microsoft.com/l/message/channel-1/reply-{index}",
                          "createdDateTime": "2026-10-14T09:00:00Z",
                          "body": {"contentType": "html", "content": html_body(f"Reply {index} decision")}}
                         for index in range(2)
                     ]}]
        saved = copy.deepcopy(original)
        data, notes = compact_source("teams_channel_messages", original, budget=12_000)
        self.assert_budget(data, notes, 12_000)
        self.assertEqual(data[0]["id"], "thread-1")
        self.assertEqual(len(data[0]["replies"]), 2)
        for index, (before, after) in enumerate(zip(original[0]["replies"], data[0]["replies"])):
            for field in ("id", "replyToId", "webUrl", "createdDateTime"):
                self.assertEqual(after[field], before[field])
            self.assertIn(f"Reply {index} decision: Décision", after["body"]["content"])
            self.assertIn("ship the accessibility review by Friday", after["body"]["content"])
        self.assertEqual(contracts.source_links(data), contracts.source_links(original))
        self.assertTrue(notes)
        self.assertEqual(original, saved)

    def test_adaptive_card_extracts_readable_text_and_links_after_large_textblock(self):
        urls = ["https://example.invalid/reviews/friday", "https://example.invalid/reviews/decision"]
        card = {"type": "AdaptiveCard", "version": "1.4", "body": [
            {"type": "TextBlock", "text": "Card decision: approve the Friday review."},
            {"type": "TextBlock", "text": "Customer context: Zoë — 東京 🚀. " * 15_000},
        ], "actions": [
            {"type": "Action.OpenUrl", "title": "Open Friday review", "url": urls[0]},
            {"type": "Action.OpenUrl", "title": "Read decision", "url": urls[1]},
        ]}
        original = [{"id": "card-message", "webUrl": "https://teams.microsoft.com/l/message/channel-1/card-message",
                     "body": {"contentType": "html", "content": '<attachment id="approval-card"></attachment>'},
                     "attachments": [{"id": "approval-card", "contentType": "application/vnd.microsoft.card.adaptive",
                                      "name": "Friday approval", "content": json.dumps(card, ensure_ascii=False)}]}]
        saved = copy.deepcopy(original)
        self.assertGreater(encoded_size(original), 300_000)
        data, notes = compact_source("teams_channel_messages", original, budget=8_000)
        self.assert_budget(data, notes, 8_000)
        attachment = data[0]["attachments"][0]
        self.assertEqual(attachment["id"], "approval-card")
        self.assertIn("Card decision: approve the Friday review.", attachment["content"])
        self.assertNotIn('"type": "TextBlock"', attachment["content"])
        self.assertEqual([link["url"] for link in attachment["links"]], urls)
        self.assertEqual([link["title"] for link in attachment["links"]], ["Open Friday review", "Read decision"])
        source_urls = {link["url"] for link in contracts.source_links(data)}
        self.assertTrue(set(urls).issubset(source_urls))
        self.assertIn(original[0]["webUrl"], source_urls)
        self.assertTrue(notes)
        self.assertEqual(original, saved)

    def test_sharepoint_dynamic_webpart_fields_extract_html_before_excerpting(self):
        original = {"id": "page-1", "name": "FridayReview.aspx", "title": "Friday review",
                    "webUrl": "https://example.invalid/sites/review/SitePages/FridayReview.aspx",
                    "canvasLayout": {"horizontalSections": [{"id": "section-1", "columns": [{"id": "column-1", "webparts": [
                        {"id": "webpart-1", "@odata.type": "#microsoft.graph.standardWebPart", "data": {
                            "serverProcessedContent": {
                                "searchablePlainTexts": {"dynamicDecision_17": "Decision: confirm Friday approval. " + "Background context. " * 10_000},
                                "htmlStrings": {"dynamicRichText_42": html_body("SharePoint owner decision")},
                            },
                        }},
                    ]}]}]}}
        saved = copy.deepcopy(original)
        data, notes = compact_source("sharepoint_pages", original, budget=8_000)
        self.assert_budget(data, notes, 8_000)
        webpart = data["canvasLayout"]["horizontalSections"][0]["columns"][0]["webparts"][0]
        processed = webpart["data"]["serverProcessedContent"]
        self.assertIn("Decision: confirm Friday approval.", processed["searchablePlainTexts"]["dynamicDecision_17"])
        richtext = processed["htmlStrings"]["dynamicRichText_42"]
        self.assertIn("SharePoint owner decision: Décision", richtext)
        self.assertIn("ship the accessibility review by Friday", richtext)
        self.assertNotIn("OutlookTemplate", richtext)
        self.assertNotIn("DO_NOT_INCLUDE_SCRIPT", richtext)
        self.assertNotIn("<p>", richtext)
        self.assertEqual(data["id"], original["id"])
        self.assertEqual(data["webUrl"], original["webUrl"])
        self.assertTrue(data["_content_shortened"])
        self.assertTrue(notes)
        self.assertEqual(original, saved)

    def test_wrapper_compacts_large_source_before_printing_transport_json(self):
        original = daily_brief()
        calls = []

        class OfflineClient:
            def __init__(self, auth):
                self.auth = auth
                self.session = types.SimpleNamespace(headers={})

            def daily_brief(self, values):
                calls.append(values)
                print("Connector progress belongs on stderr")
                return original

        fake_vendor = {"OPERATIONS": {"daily_brief": "daily_brief"}, "M365Workflows": OfflineClient,
                       "auth_manager": object()}
        stdout, stderr = io.StringIO(), io.StringIO()
        # Import the real adapter but intercept the vendor load; this exercises
        # compaction and actual printed JSON without initializing Microsoft auth.
        with patch.dict(os.environ), patch.object(sys, "path", list(sys.path)):
            wrapper = runpy.run_path(str(ROOT / "scripts/run_connector.py"), run_name="offline_connector")
            with patch.object(runpy, "run_path", return_value=fake_vendor), \
                    patch.object(sys, "argv", ["run_connector.py", "--operation", "daily_brief", "--input", "-"]), \
                    patch.object(sys, "stdin", io.StringIO('{"sources":["calendar","email","teams"]}')), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = wrapper["main"]()
        self.assertEqual(code, 0, stderr.getvalue())
        transport = json.loads(stdout.getvalue())
        self.assertEqual(transport["_vwe_transport"], 1)
        self.assertLess(len(stdout.getvalue().encode("utf-8")), 100_100)
        self.assert_records_preserved(original, transport["data"])
        self.assertEqual(contracts.source_item_count("daily_brief", transport["data"]), 24)
        self.assertTrue(transport["content_notes"])
        self.assertEqual(calls[0]["sources"], ["calendar", "email", "teams"])
        self.assertIn("Connector progress belongs on stderr", stderr.getvalue())
        self.assertNotIn("Connector progress", stdout.getvalue())

    def test_wrapper_rejects_remote_write_before_constructing_authenticated_client(self):
        def forbidden_client():
            raise AssertionError("Read-only validation must precede authenticated client construction")

        fake_vendor = {"OPERATIONS": {"mail_send_draft": "mail_send_draft"}, "M365Workflows": forbidden_client}
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(os.environ), patch.object(sys, "path", list(sys.path)):
            wrapper = runpy.run_path(str(ROOT / "scripts/run_connector.py"), run_name="offline_connector")
            with patch.object(runpy, "run_path", return_value=fake_vendor), \
                    patch.object(sys, "argv", ["run_connector.py", "--operation", "mail_send_draft", "--input", "-"]), \
                    patch.object(sys, "stdin", io.StringIO('{"message_id":"draft-1","confirm":true}')), \
                    contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
                code = wrapper["main"]()
        self.assertEqual(code, 1)
        self.assertEqual(stdout.getvalue(), "")
        error = json.loads(stderr.getvalue())
        self.assertEqual(error["type"], "ValueError")
        self.assertIn("read-only", error["error"])


if __name__ == "__main__":
    unittest.main()
