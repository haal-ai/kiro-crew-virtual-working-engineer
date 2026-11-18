"""Offline meeting advice and individually approved response regressions."""
from __future__ import annotations

import copy
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from urllib.parse import quote
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend import meeting_triage as meetings

NOW = datetime(2026, 10, 15, 8, tzinfo=timezone.utc)


class FrozenDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


def event(identifier="invitation", start="2026-10-16T10:00:00+00:00", minutes=30, **changes):
    begin = datetime.fromisoformat(start)
    return {"id": identifier, "subject": "API migration handover", "start": {"dateTime": begin.isoformat(), "timeZone": "UTC"},
            "end": {"dateTime": (begin + timedelta(minutes=minutes)).isoformat(), "timeZone": "UTC"},
            "organizer": {"emailAddress": {"address": "owner@example.test", "name": "Owner"}},
            "attendees": [{"emailAddress": {"address": "me@example.test"}}], "responseStatus": {"response": "NotResponded"},
            "isOrganizer": False, "isCancelled": False, "showAs": "Busy", "isAllDay": False,
            "type": "SingleInstance", "bodyPreview": "Agenda: review migration ownership and agree the delivery milestones.",
            "webLink": "https://outlook.office.com/calendar/" + identifier, **changes}


class FakeClient:
    def __init__(self, future=None, history=None, *, current=None, responses=None):
        self.future, self.history = future or [], history or []
        self.current = current or (self.future[0] if self.future else None)
        self.responses, self.calls, self.writes = responses or {}, [], []
        self.round = 0

    @staticmethod
    def _id(value):
        return quote(value, safe="")

    def request(self, method, path, *, params=None):
        self.calls.append((method, path, copy.deepcopy(params)))
        if path in self.responses:
            value = self.responses[path]
        elif path.startswith("me/events/"):
            value = self.current
        elif path == "me/calendarView":
            self.round += 1
            value = {"value": self.history if self.round % 2 else self.future}
        else:
            raise AssertionError("Unexpected calendar request: " + path)
        if isinstance(value, Exception):
            raise value
        return copy.deepcopy(value)

    def calendar_respond(self, values):
        self.writes.append(copy.deepcopy(values))
        return None  # Native Outlook response actions may return 204.


class MeetingReviewTests(unittest.TestCase):
    def review(self, future, history=None, **options):
        return meetings._review(future, history or [], NOW, ZoneInfo("Europe/Paris"),
                                options.get("history_complete", True), options.get("future_complete", True))

    def test_specific_one_off_with_agenda_is_accept_and_read_only(self):
        client = FakeClient([event()])
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        item = result["meetings"][0]
        self.assertEqual(item["recommendation"], "accept")
        self.assertTrue(item["can_respond"])
        self.assertEqual(result["coverage"]["timezone"], "Europe/Paris")
        self.assertEqual(result["limits"], {"max_daily_minutes": 120, "max_concurrent": 2})
        self.assertEqual(client.writes, [])
        self.assertTrue(all(call[0] == "GET" for call in client.calls))
        self.assertIn("ResponseStatus", client.calls[0][2]["$select"])
        self.assertIn("LastModifiedDateTime", client.calls[0][2]["$select"])

    def test_vague_broad_invitation_is_tentative_and_reserves_its_time(self):
        broad = event(subject="Team sync", bodyPreview="", attendees=[{}] * 12)
        rows, days = self.review([broad])
        self.assertEqual(rows[0]["recommendation"], "tentative")
        self.assertTrue(any("ten attendees" in reason for reason in rows[0]["reasons"]))
        self.assertEqual(days[0]["meeting_minutes"], 30)

    def test_exact_two_hour_budget_accepts_but_one_extra_minute_declines(self):
        own = event("own", minutes=60, isOrganizer=True)
        for duration, recommendation in ((60, "accept"), (61, "decline")):
            rows, _ = self.review([own, event("pending", start="2026-10-16T12:00:00+00:00", minutes=duration)])
            candidate = next(row for row in rows if row["event_id"] == "pending")
            self.assertEqual(candidate["recommendation"], recommendation)
            self.assertEqual(candidate["limit_blocked"], duration > 60)

    def test_organizer_meetings_take_priority_even_when_later_than_invitation(self):
        pending = event("pending", start="2026-10-16T07:00:00+00:00")
        own = event("own", start="2026-10-16T14:00:00+00:00", minutes=120, isOrganizer=True)
        rows, _ = self.review([pending, own])
        indexed = {row["event_id"]: row for row in rows}
        self.assertFalse(indexed["own"]["can_respond"])
        self.assertEqual(indexed["pending"]["recommendation"], "decline")

    def test_overlap_in_middle_of_candidate_detected_even_when_start_is_clear(self):
        one = event("one", minutes=40, responseStatus={"response": "Accepted"})
        two = event("two", start="2026-10-16T10:10:00+00:00", minutes=40, responseStatus={"response": "TentativelyAccepted"})
        pending = event("pending", start="2026-10-16T09:50:00+00:00", minutes=30)
        rows, _ = self.review([one, two, pending])
        candidate = next(row for row in rows if row["event_id"] == "pending")
        self.assertTrue(candidate["limit_blocked"])
        self.assertTrue(any("simultaneous" in reason for reason in candidate["reasons"]))

    def test_two_concurrent_and_touching_endpoints_are_allowed(self):
        one = event("one", minutes=30, responseStatus={"response": "Accepted"})
        two = event("two", start="2026-10-16T10:30:00+00:00", minutes=30, responseStatus={"response": "Accepted"})
        pending = event("pending", start="2026-10-16T10:15:00+00:00", minutes=30)
        rows, _ = self.review([one, two, pending])
        self.assertEqual(next(row for row in rows if row["event_id"] == "pending")["recommendation"], "accept")

    def test_existing_responses_preserved_and_free_declined_cancelled_do_not_reserve(self):
        occupied = [event("accepted", minutes=120, responseStatus={"response": "Accepted"}, showAs="Free", attendees=[]),
                    event("declined", minutes=120, responseStatus={"response": "Declined"}),
                    event("cancelled", minutes=120, responseStatus={"response": "Accepted"}, isCancelled=True)]
        rows, days = self.review([*occupied, event("pending", minutes=120)])
        self.assertEqual(next(row for row in rows if row["event_id"] == "pending")["recommendation"], "accept")
        self.assertTrue(all(not row["can_respond"] for row in rows if row["event_id"] != "pending"))
        self.assertEqual(days[0]["meeting_minutes"], 120)

    def test_proposals_reserve_collectively_in_deterministic_order(self):
        rows, days = self.review([event("later", start="2026-10-16T14:00:00+00:00", minutes=90), event("earlier", minutes=90)])
        indexed = {row["event_id"]: row for row in rows}
        self.assertEqual(indexed["earlier"]["recommendation"], "accept")
        self.assertEqual(indexed["later"]["recommendation"], "decline")
        self.assertEqual(days[0]["meeting_minutes"], 90)

    def test_midnight_split_and_dst_use_elapsed_minutes_per_local_day(self):
        zone = ZoneInfo("Europe/Paris")
        parts = list(meetings._parts(datetime.fromisoformat("2026-10-24T21:30:00+00:00"),
                                     datetime.fromisoformat("2026-10-24T22:30:00+00:00"), zone))
        self.assertEqual([part[0] for part in parts], ["2026-10-24", "2026-10-25"])
        self.assertEqual([(right-left).total_seconds()/60 for _, left, right in parts], [30, 30])
        dst = list(meetings._parts(datetime.fromisoformat("2026-10-25T00:30:00+00:00"),
                                   datetime.fromisoformat("2026-10-25T02:30:00+00:00"), zone))
        self.assertEqual(sum((right-left).total_seconds()/60 for _, left, right in dst), 120)

    def test_windows_service_timezone_is_understood_and_invalid_timezone_is_unknown(self):
        self.assertEqual(meetings._when({"dateTime": "2026-10-16T12:00:00", "timeZone": "Romance Standard Time"}),
                         datetime(2026, 10, 16, 10, tzinfo=timezone.utc))
        self.assertIsNone(meetings._when({"dateTime": "2026-10-16T12:00:00", "timeZone": "Unknown Office Zone"}))

    def test_display_duration_uses_elapsed_utc_minutes_across_dst(self):
        beginning = {"dateTime": "2026-10-25T02:30:00+02:00", "timeZone": "Europe/Paris"}
        ending = {"dateTime": "2026-10-25T03:30:00+01:00", "timeZone": "Europe/Paris"}
        item = {**event(), "start": beginning, "end": ending}
        rows, _ = self.review([item])
        self.assertEqual(rows[0]["duration_minutes"], 120)

    def test_recurrent_decline_uses_only_three_observed_same_series_and_complete_history(self):
        history = [event("old-"+str(index), start=f"2026-10-{10-index:02d}T10:00:00+00:00", seriesMasterId="series", type="Occurrence") for index in range(3)]
        future = event(seriesMasterId="series", type="Occurrence")
        rows, _ = self.review([future], history)
        self.assertEqual(rows[0]["recommendation"], "decline")
        self.assertIn("3 observed", rows[0]["reasons"][0])
        for incomplete, old in ((True, history), (False, history[:2]),
                                (False, [{**item, "seriesMasterId": "other"} for item in history]),
                                (False, [*history[:2], {**history[2], "responseStatus": {"response": "Accepted"}}])):
            with self.subTest(incomplete=incomplete, old=old):
                rows, _ = self.review([future], old, history_complete=not incomplete)
                self.assertEqual(rows[0]["recommendation"], "tentative")

    def test_incomplete_future_never_exposes_accept_or_tentative_action(self):
        rows, _ = self.review([event()], future_complete=False)
        self.assertTrue(rows[0]["can_respond"])
        self.assertTrue(rows[0]["limit_blocked"])
        self.assertIn("incomplete", rows[0]["reasons"][0])

    def test_free_invites_and_free_accepted_meetings_with_attendees_still_count(self):
        accepted = event("accepted", minutes=100, showAs="Free", responseStatus={"response": "Accepted"})
        pending = event("pending", minutes=30, showAs="Free")
        rows, _ = self.review([accepted, pending])
        candidate = next(item for item in rows if item["event_id"] == "pending")
        self.assertEqual(candidate["recommendation"], "decline")
        self.assertTrue(candidate["limit_blocked"])

    def test_duplicate_or_unknown_history_cannot_prove_three_unaccepted_occurrences(self):
        old = event("old", start="2026-10-10T10:00:00+00:00", seriesMasterId="series", type="Occurrence")
        future = event(seriesMasterId="series", type="Occurrence")
        for history in ([old, old, old], [old, {**old, "id": "second"}, {**old, "id": "unknown", "responseStatus": {}}]):
            rows, _ = self.review([future], history)
            self.assertEqual(rows[0]["recommendation"], "tentative")


class MeetingCollectionTests(unittest.TestCase):
    def test_already_spent_morning_minutes_block_afternoon_on_same_local_day(self):
        morning = event("morning", start="2026-10-15T05:00:00+00:00", minutes=120,
                        responseStatus={"response": "Accepted"})
        afternoon = event("afternoon", start="2026-10-15T12:00:00+00:00")

        class WindowClient(FakeClient):
            def request(self, method, path, *, params=None):
                if path == "me/calendarView":
                    self.calls.append((method, path, copy.deepcopy(params)))
                    left = datetime.fromisoformat(params["startDateTime"])
                    right = datetime.fromisoformat(params["endDateTime"])
                    return {"value": [item for item in (morning, afternoon)
                                      if meetings._when(item["start"]) < right and meetings._when(item["end"]) > left]}
                return super().request(method, path, params=params)

        client = WindowClient()
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        self.assertEqual(result["coverage"]["window_start"], "2026-10-14T22:00:00+00:00")
        selected = next(item for item in result["meetings"] if item["event_id"] == "afternoon")
        self.assertTrue(selected["limit_blocked"])
        self.assertEqual(selected["recommendation"], "decline")
        self.assertFalse(next(item for item in result["meetings"] if item["event_id"] == "morning")["can_respond"])

    def test_last_review_day_includes_its_late_organizer_meetings_before_recommending(self):
        early = event("last-day-invite", start="2026-10-28T08:00:00+00:00")
        late = event("last-day-owned", start="2026-10-28T20:00:00+00:00", minutes=120, isOrganizer=True)
        client = FakeClient([early, late])
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        # Fourteen complete local dates include the DST change, not 14*24 UTC hours.
        self.assertEqual(result["coverage"]["window_end"], "2026-10-28T23:00:00+00:00")
        self.assertEqual(client.calls[1][2]["endDateTime"], result["coverage"]["window_end"])
        self.assertTrue(next(item for item in result["meetings"] if item["event_id"] == "last-day-invite")["limit_blocked"])

    def test_untrusted_or_different_calendar_page_is_not_followed(self):
        for url in ("https://example.test/api/v2.0/me/calendarView?page=2",
                    "http://outlook.office.com/api/v2.0/me/calendarView?page=2",
                    "https://outlook.office.com/api/v2.0/users/other/calendarView?page=2",
                    "https://outlook.office.com/api/v2.0/me/events?page=2"):
            client = FakeClient(responses={"me/calendarView": {"value": [], "@odata.nextLink": url}})
            with patch.object(meetings, "datetime", FrozenDateTime):
                result = meetings.collect(client)
            self.assertTrue(result["source_errors"])
            self.assertFalse(result["coverage"]["future_complete"])
            self.assertFalse(any(call[1] == url for call in client.calls))

    def test_valid_continuation_has_no_replayed_initial_parameters(self):
        link = "https://outlook.office.com/api/v2.0/me/calendarView?$skip=100"
        client = FakeClient(responses={"me/calendarView": {"value": [], "@odata.nextLink": link}, link: {"value": []}})
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        self.assertTrue(result["coverage"]["future_complete"])
        self.assertEqual(client.calls[1], ("GET", link, None))

    def test_truncated_future_or_unknown_times_fail_closed(self):
        page = {"value": [event(str(index)) for index in range(500)],
                "@odata.nextLink": "https://outlook.office.com/api/v2.0/me/calendarView?$skip=500"}
        client = FakeClient(responses={"me/calendarView": page})
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        self.assertFalse(result["coverage"]["future_complete"])
        self.assertTrue(result["_content_notes"])
        self.assertTrue(all(row["limit_blocked"] for row in result["meetings"]))
        client = FakeClient([event(), {**event("unknown"), "start": {"dateTime": "not-a-date"}}])
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        self.assertFalse(result["coverage"]["future_complete"])

    def test_invalid_existing_commitment_duration_blocks_new_acceptance(self):
        broken = event("broken", responseStatus={"response": "Accepted"})
        broken["end"] = copy.deepcopy(broken["start"])
        client = FakeClient([event(), broken])
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        self.assertFalse(result["coverage"]["future_complete"])
        self.assertTrue(result["meetings"][0]["limit_blocked"])

    def test_invalid_collection_input_and_unknown_timezone_are_readable_errors(self):
        for data in ([], {"timezone": "not-a-zone"}, {"unsafe": True}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                meetings.collect(FakeClient(), data)


class MeetingResponseTests(unittest.TestCase):
    def payload(self, item, response="accept", **extra):
        return {"event_id": item["id"], "response": response,
                "expected_fingerprint": meetings._fingerprint(item), "confirm": True, **extra}

    def test_response_contract_requires_one_exact_approved_response(self):
        valid = self.payload(event())
        self.assertEqual(meetings.response_values(valid)["timezone"], "Europe/Paris")
        for invalid in ({**valid, "confirm": 1}, {**valid, "confirm": False}, {**valid, "event_id": "x"*513},
                        {**valid, "response": "delete"}, {**valid, "expected_fingerprint": "wrong"},
                        {**valid, "send_response": False}, {**valid, "timezone": 1}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                meetings.response_values(invalid)

    def test_approved_occurrence_response_is_single_exact_event_and_normalizes_204(self):
        item = event("occurrence/1", type="Occurrence", seriesMasterId="master")
        client = FakeClient([item])
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.apply_response(client, self.payload(item, "tentative"))
        self.assertEqual(result["status"], "responded")
        self.assertEqual(client.calls[0][1], "me/events/occurrence%2F1")
        self.assertEqual(client.writes, [{"event_id": "occurrence/1", "response": "tentative", "send_response": True, "confirm": True}])

    def test_past_cancelled_owned_already_answered_unknown_identity_and_master_are_rejected(self):
        for item in (event(start="2026-10-14T10:00:00+00:00"), event(isCancelled=True), event(isOrganizer=True),
                     event(responseStatus={"response": "Accepted"}), event(organizer={}), event(type="SeriesMaster")):
            client = FakeClient([item])
            with self.subTest(item=item), patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
                meetings.apply_response(client, self.payload(item))
            self.assertEqual(client.writes, [])

    def test_changed_fingerprint_or_modified_timestamp_requires_new_review(self):
        original = event(lastModifiedDateTime="2026-10-15T07:00:00Z")
        for changed in ({**original, "subject": "Changed agenda"}, {**original, "lastModifiedDateTime": "2026-10-15T08:00:00Z"}):
            client = FakeClient([changed])
            with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
                meetings.apply_response(client, self.payload(original))
            self.assertEqual(client.writes, [])

    def test_fresh_commitment_blocks_accept_and_tentative_but_not_reviewed_decline(self):
        item = event()
        own = event("new-commitment", minutes=120, isOrganizer=True)
        for response in ("accept", "tentative", "decline"):
            client = FakeClient([item, own], current=item)
            with patch.object(meetings, "datetime", FrozenDateTime):
                if response == "decline":
                    meetings.apply_response(client, self.payload(item, response))
                    self.assertEqual(len(client.writes), 1)
                else:
                    with self.assertRaises(ValueError):
                        meetings.apply_response(client, self.payload(item, response))
                    self.assertEqual(client.writes, [])

    def test_selected_response_does_not_reserve_other_unanswered_recommendations(self):
        earlier = event("earlier", minutes=90)
        chosen = event("chosen", start="2026-10-16T12:00:00+00:00", minutes=90)
        client = FakeClient([earlier, chosen], current=chosen)
        with patch.object(meetings, "datetime", FrozenDateTime):
            meetings.apply_response(client, self.payload(chosen))
        self.assertEqual(len(client.writes), 1)

    def test_incomplete_calendar_blocks_accept_and_tentative_without_write(self):
        item = event()
        for response in ("accept", "tentative"):
            client = FakeClient([item], responses={"me/calendarView": RuntimeError("Calendar unavailable")})
            with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
                meetings.apply_response(client, self.payload(item, response))
            self.assertEqual(client.writes, [])

    def test_invitation_ending_beyond_last_complete_day_cannot_reserve_unread_day(self):
        item = event("crosses-horizon", start="2026-10-28T22:30:00+00:00", minutes=60)
        for response in ("accept", "tentative"):
            client = FakeClient([item])
            with patch.object(meetings, "datetime", FrozenDateTime):
                reviewed = meetings.collect(client)
            self.assertTrue(reviewed["meetings"][0]["limit_blocked"])
            client = FakeClient([item])
            with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
                meetings.apply_response(client, self.payload(item, response))
            self.assertEqual(client.writes, [])

    def test_decline_can_respond_to_specific_pending_invite_with_incomplete_calendar(self):
        item = event()
        client = FakeClient([item], responses={"me/calendarView": RuntimeError("Calendar unavailable")})
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.apply_response(client, self.payload(item, "decline"))
        self.assertEqual(result["status"], "responded")
        self.assertEqual(client.writes[0]["event_id"], item["id"])

    def test_change_during_fresh_check_blocks_even_decline(self):
        original = event()
        changed = event(responseStatus={"response": "Accepted"})
        client = FakeClient([changed], current=original)
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.apply_response(client, self.payload(original, "decline"))
        self.assertEqual(client.writes, [])

    def test_response_uses_reviewed_timezone_for_daily_budget(self):
        chosen = event("chosen", start="2026-10-16T03:00:00+00:00", minutes=60)
        own = event("own", start="2026-10-15T21:00:00+00:00", minutes=90, isOrganizer=True)
        client = FakeClient([chosen, own], current=chosen)
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.apply_response(client, self.payload(chosen, timezone="America/New_York"))
        self.assertEqual(client.writes, [])
        client = FakeClient([chosen, own], current=chosen)
        with patch.object(meetings, "datetime", FrozenDateTime):
            meetings.apply_response(client, self.payload(chosen, timezone="Europe/Paris"))
        self.assertEqual(len(client.writes), 1)

    def test_fresh_check_includes_commitments_beyond_any_visible_review_selection(self):
        chosen = event("chosen")
        free = [event("free-" + str(index), showAs="Free", attendees=[], isOrganizer=True) for index in range(498)]
        own = event("last-commitment", minutes=120, isOrganizer=True)
        client = FakeClient([chosen, *free, own], current=chosen)
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.apply_response(client, self.payload(chosen))
        self.assertEqual(client.writes, [])


class MeetingCompactionTests(unittest.TestCase):
    def test_large_visible_review_is_selected_after_all_calendar_limits_are_computed(self):
        future = [event("AAMk-" + str(index) + "a" * 180, isOrganizer=True,
                        webLink="https://outlook.office.com/calendar/item/" + str(index) + "b" * 500)
                  for index in range(500)]
        client = FakeClient(future)
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.collect(client)
        before = copy.deepcopy(result)
        self.assertEqual(len(result["meetings"]), 500)
        self.assertEqual(result["days"][0]["meeting_minutes"], 15_000)
        compact, notes = meetings.compact_review(result)
        encoded = json.dumps({"data": compact, "notes": notes}, separators=(",", ":"), ensure_ascii=False).encode()
        self.assertLessEqual(len(encoded), 100_000)
        self.assertGreater(len(compact["meetings"]), 0)
        self.assertLess(len(compact["meetings"]), 500)
        self.assertEqual(compact["days"], before["days"])
        self.assertEqual(compact["coverage"], before["coverage"])
        self.assertEqual(result, before)
        self.assertTrue(any("selection of meetings" in note for note in notes))
        original = {row["event_id"]: row for row in before["meetings"]}
        for row in compact["meetings"]:
            for key in ("event_id", "fingerprint", "webLink"):
                self.assertEqual(row[key], original[row["event_id"]][key])


class BatchClient(FakeClient):
    def request(self, method, path, *, params=None):
        if path.startswith("me/events/"):
            self.calls.append((method, path, copy.deepcopy(params)))
            item = next((item for item in self.future if path == "me/events/" + self._id(item["id"])), None)
            if item is None:
                raise ValueError("Invitation unavailable")
            return copy.deepcopy(item)
        return super().request(method, path, params=params)


class MeetingBatchTests(unittest.TestCase):
    def decisions(self, items, responses=None):
        return [{"event_id": item["id"], "response": (responses or {}).get(item["id"], "accept"),
                 "expected_fingerprint": meetings._fingerprint(item), "confirm": True, "timezone": "Europe/Paris"}
                for item in items]

    def slots(self):
        return [event("slot-" + str(index), start=f"2026-10-16T{10+index*2:02d}:00:00+00:00", minutes=60)
                for index in range(3)]

    def reservation(self, item):
        return {"event_id": item["id"], "start": copy.deepcopy(item["start"]), "end": copy.deepcopy(item["end"])}

    def test_combined_three_hour_choices_fail_preflight_before_any_response(self):
        items = self.slots()
        client = BatchClient(items)
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.preflight_decisions(client, {"decisions": self.decisions(items)})
        self.assertEqual(client.writes, [])
        self.assertTrue(all(method == "GET" for method, _, _ in client.calls))

    def test_editing_one_to_decline_permits_two_hour_batch_without_writes(self):
        items = self.slots()
        client = BatchClient(items)
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.preflight_decisions(client, {"decisions": self.decisions(items, {"slot-2": "decline"})})
        self.assertEqual(result, {"ok": True, "total": 3})
        self.assertEqual(client.writes, [])

    def test_tentative_choices_count_with_accepts_in_collective_preflight(self):
        items = self.slots()
        client = BatchClient(items)
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.preflight_decisions(client, {"decisions": self.decisions(items, {"slot-1": "tentative"})})
        self.assertEqual(client.writes, [])

    def test_known_confirmed_responses_reserve_capacity_when_fresh_snapshot_still_pending(self):
        items = self.slots()
        client = BatchClient(items)
        decision = self.decisions(items)[2]
        decision["reservations"] = [self.reservation(item) for item in items[:2]]
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.apply_response(client, decision)
        self.assertEqual(client.writes, [])

    def test_confirmed_reservation_already_in_fresh_calendar_is_not_counted_twice(self):
        earlier, chosen, _ = self.slots()
        earlier["responseStatus"] = {"response": "Accepted"}
        client = BatchClient([earlier, chosen])
        decision = self.decisions([chosen])[0]
        decision["reservations"] = [self.reservation(earlier)]
        with patch.object(meetings, "datetime", FrozenDateTime):
            meetings.apply_response(client, decision)
        self.assertEqual(len(client.writes), 1)

    def test_preflight_requires_unique_bounded_same_timezone_decisions(self):
        decision = self.decisions([event()])[0]
        for invalid in ({"decisions": []}, {"decisions": [decision] * 101},
                        {"decisions": [decision, decision]}, {"decisions": [decision, {**decision, "event_id": "other", "timezone": "UTC"}]},
                        {"decisions": [decision], "confirm": True}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                meetings.preflight_values(invalid)

    def test_invalid_reservations_rejected_before_any_network_or_write(self):
        selected, earlier, _ = self.slots()
        valid = self.reservation(earlier)
        bad = [None, {}, [valid] * 101, [valid, valid], [{**valid, "unexpected": True}],
               [{**valid, "event_id": "x" * 513}], [{**valid, "start": "not-a-calendar-time"}],
               [{**valid, "end": valid["start"]}], [{**valid, "start": {"dateTime": "not-a-date"}}]]
        for reservations in bad:
            client = BatchClient([selected])
            decision = {**self.decisions([selected])[0], "reservations": reservations}
            with self.subTest(reservations=reservations), self.assertRaises(ValueError):
                meetings.apply_response(client, decision)
            self.assertEqual(client.calls, [])
            self.assertEqual(client.writes, [])

    def test_decline_only_partial_calendar_batch_can_verify_each_specific_event(self):
        items = self.slots()
        client = BatchClient(items, responses={"me/calendarView": RuntimeError("Unavailable")})
        choices = self.decisions(items, {item["id"]: "decline" for item in items})
        with patch.object(meetings, "datetime", FrozenDateTime):
            result = meetings.preflight_decisions(client, {"decisions": choices})
        self.assertEqual(result["total"], 3)
        self.assertEqual(client.writes, [])
        client = BatchClient(items, responses={"me/calendarView": RuntimeError("Unavailable")})
        choices[0]["response"] = "accept"
        with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
            meetings.preflight_decisions(client, {"decisions": choices})
        self.assertEqual(client.writes, [])

    def test_stale_or_owned_choice_aborts_whole_preflight_without_posting_other_choices(self):
        items = self.slots()
        choices = self.decisions(items)
        for changed in ({**items[2], "subject": "Changed"}, {**items[2], "isOrganizer": True}):
            client = BatchClient([*items[:2], changed])
            with patch.object(meetings, "datetime", FrozenDateTime), self.assertRaises(ValueError):
                meetings.preflight_decisions(client, {"decisions": choices})
            self.assertEqual(client.writes, [])


if __name__ == "__main__":
    unittest.main()
