"""Bounded meeting review and individually approved Outlook responses."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta, timezone
import hashlib
import json
import copy
import re
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from .contracts import identifiers, safe_error
from .source_content import SourceLimitError, compact_source

HISTORY_DAYS, FUTURE_DAYS, SCAN_LIMIT = 90, 14, 500
MAX_DAILY_MINUTES, MAX_CONCURRENT = 120, 2
SELECT = ("Id,Subject,Start,End,Organizer,Attendees,BodyPreview,WebLink,IsCancelled,ShowAs,IsAllDay,"
          "IsOrganizer,ResponseStatus,Type,SeriesMasterId,ICalUId,Recurrence,LastModifiedDateTime")
_WINDOWS_ZONES = {"UTC": "UTC", "Romance Standard Time": "Europe/Paris",
                  "W. Europe Standard Time": "Europe/Berlin", "GMT Standard Time": "Europe/London",
                  "Eastern Standard Time": "America/New_York", "Pacific Standard Time": "America/Los_Angeles"}
_PENDING = {"none", "notresponded"}
_COMMITTED = {"accepted", "tentativelyaccepted", "organizer"}


def _zone(value):
    try:
        return ZoneInfo(_WINDOWS_ZONES.get(value, value))
    except (KeyError, ValueError, TypeError):
        raise ValueError("Unsupported meeting timezone") from None


def _when(value):
    try:
        parsed = datetime.fromisoformat(str(value["dateTime"]).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_zone(value.get("timeZone", "UTC")))
        return parsed.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        return None


def _response(event):
    return str((event.get("responseStatus") or {}).get("response") or "").casefold()


def _organizer(event):
    return str(((event.get("organizer") or {}).get("emailAddress") or {}).get("address") or "").strip().casefold()


def _owned(event):
    return event.get("isOrganizer") is True or _response(event) == "organizer"


def _fingerprint(event):
    values = {key: event.get(key) for key in ("subject", "start", "end", "type", "seriesMasterId", "isCancelled", "isOrganizer", "showAs", "isAllDay", "lastModifiedDateTime")}
    values.update(organizer=_organizer(event), response=_response(event))
    return hashlib.sha256(json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()


def _scan(client, start, end):
    path, params, rows, seen = "me/calendarView", {
        "startDateTime": start.isoformat(), "endDateTime": end.isoformat(),
        "$select": SELECT, "$orderby": "Start/DateTime", "$top": 100}, [], set()
    while path and len(rows) < SCAN_LIMIT and len(seen) < 10:
        if path in seen:
            return rows, False
        seen.add(path)
        page = client.request("GET", path, params=params)
        values = page.get("value")
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise ValueError("Outlook returned an invalid calendar collection")
        rows.extend(values)
        continuation = page.get("@odata.nextLink")
        if len(rows) >= SCAN_LIMIT:
            return rows[:SCAN_LIMIT], not continuation and len(rows) == SCAN_LIMIT
        if continuation:
            parsed = urlsplit(continuation)
            if (parsed.scheme != "https" or parsed.netloc != "outlook.office.com"
                    or tuple(map(unquote, parsed.path.lower().split("/"))) != ("", "api", "v2.0", "me", "calendarview")
                    or parsed.fragment):
                raise ValueError("Outlook returned an unexpected calendar pagination link")
        path, params = continuation, None
    return rows, not path


def _parts(start, end, zone):
    """Split in local calendar days, but measure elapsed UTC minutes across DST."""
    while start < end:
        day = start.astimezone(zone).date()
        boundary = datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc)
        stop = min(end, boundary)
        yield day.isoformat(), start, stop
        start = stop


def _limits(intervals, candidate, zone):
    all_intervals = [*intervals, candidate]
    daily = defaultdict(float)
    changes = []
    for start, end in all_intervals:
        for day, left, right in _parts(start, end, zone):
            daily[day] += (right - left).total_seconds() / 60
        changes.extend(((start, 1), (end, -1)))
    candidate_days = {day for day, _, _ in _parts(*candidate, zone)}
    reasons = []
    if any(daily[day] > MAX_DAILY_MINUTES for day in candidate_days):
        reasons.append("This would exceed 120 meeting minutes on a local calendar day.")
    count = 0
    for stamp, delta in sorted(changes, key=lambda item: (item[0], item[1])):
        count += delta
        if count > MAX_CONCURRENT and candidate[0] <= stamp < candidate[1]:
            reasons.append("This would create more than two simultaneous meetings.")
            break
    return reasons


def _specific(event):
    words = re.findall(r"[\w]+", str(event.get("subject") or "").casefold())
    vague = {"meeting", "sync", "catch", "up", "catchup", "update", "weekly", "daily", "standup", "call", "discussion", "general", "team", "session", "event"}
    agenda = re.sub(r"<[^>]+>", " ", str(event.get("bodyPreview") or ""))
    return len([word for word in words if word not in vague]) >= 2 and len(re.findall(r"\w+", agenda)) >= 6


def compact_review(value, budget=100_000):
    """Reduce only the visible review, keeping full calendars for fresh checks."""
    result = copy.deepcopy(value)
    while True:
        try:
            return compact_source("meeting_triage", result, budget, minimum_text=160)
        except SourceLimitError:
            rows = result.get("meetings", [])
            if not rows:
                return compact_source("meeting_triage", result, budget)
            result["meetings"] = sorted(rows, key=lambda row: not row.get("can_respond"))[:len(rows) // 2]
            note = "Only a selection of meetings is displayed. Meeting limits were checked against the retrieved calendar; coverage details show whether that check was complete."
            result["_content_notes"] = list(dict.fromkeys(result.get("_content_notes", []) + [note]))


def _review(future, history, current, zone, history_complete, future_complete, window_end=None):
    observed = defaultdict(list)
    observed_ids = set()
    for event in history:
        start = _when(event.get("start"))
        if event.get("seriesMasterId") and event.get("id") and event["id"] not in observed_ids and start and current - timedelta(days=HISTORY_DAYS) <= start < current:
            observed_ids.add(event["id"])
            observed[event["seriesMasterId"]].append(event)
    intervals, meetings, pending = [], [], []
    unique = {event.get("id"): event for event in future if event.get("id")}
    for event in unique.values():
        start, end, response = _when(event.get("start")), _when(event.get("end")), _response(event)
        own = _owned(event)
        valid = start is not None and end is not None and end > start
        cancelled = event.get("isCancelled") is True
        series_master = str(event.get("type") or "").casefold() == "seriesmaster"
        recurring = bool(event.get("seriesMasterId") or event.get("recurrence") or str(event.get("type") or "").casefold() in ("occurrence", "exception", "seriesmaster"))
        can_respond = bool(valid and start > current and not own and not cancelled and not series_master
                           and _organizer(event) and response in _PENDING)
        row = {"event_id": event["id"], "subject": event.get("subject") or "Meeting invitation",
               "start": event.get("start"), "end": event.get("end"), "organizer": event.get("organizer", {}),
               "attendee_count": len(event.get("attendees") or []), "response": response,
               "recommendation": "accept" if own or response == "accepted" else "decline" if response == "declined" or cancelled else "tentative",
               "reasons": [], "is_organizer": own, "recurring": recurring, "can_respond": can_respond,
               "limit_blocked": False, "fingerprint": _fingerprint(event), "webLink": event.get("webLink", ""),
               "bodyPreview": event.get("bodyPreview", ""), "show_as": str(event.get("showAs") or "").casefold(),
               "is_cancelled": cancelled, "duration_minutes": round((end-start).total_seconds() / 60, 2) if valid else None}
        meetings.append(row)
        reserves = str(event.get("showAs") or "").casefold() != "free" or bool(event.get("attendees"))
        if valid and not cancelled and reserves and (own or response in _COMMITTED):
            intervals.append((start, end))
        if can_respond:
            pending.append((event, row, start, end))
        elif own:
            row["reasons"] = ["You organize this meeting. It takes priority and VWE will not change it."]
        elif response in _COMMITTED:
            row["reasons"] = ["Your existing response is preserved and its time is reserved."]
        else:
            row["reasons"] = ["This is not an actionable pending invitation."]
    # Commitments, including organizer events later in the day, reserve first.
    for event, row, start, end in sorted(pending, key=lambda item: (item[2], item[0]["id"])):
        if window_end is not None and end > window_end:
            row.update(recommendation="decline", limit_blocked=True,
                       reasons=["This invitation ends beyond the checked calendar window. Its full daily meeting load cannot be verified."])
            continue
        past = observed[event.get("seriesMasterId")]
        known_history = all(_response(item) in _PENDING | _COMMITTED | {"declined"} for item in past)
        if row["recurring"] and history_complete and known_history and len(past) >= 3 and not any(_response(item) in {"accepted", "organizer"} for item in past):
            row.update(recommendation="decline", reasons=[f"None of {len(past)} observed occurrences of this series were accepted in the last 90 days."])
            continue
        if not future_complete:
            row.update(recommendation="tentative", limit_blocked=True,
                       reasons=["The calendar check is incomplete. Refresh it before accepting or tentatively accepting."])
            continue
        blocked = _limits(intervals, (start, end), zone)
        if blocked:
            row.update(recommendation="decline", limit_blocked=True, reasons=blocked)
            continue
        if not row["recurring"] and _specific(event):
            row.update(recommendation="accept", reasons=["A one-off invitation with a specific subject and agenda, within your meeting limits."])
        else:
            row.update(recommendation="tentative", reasons=["The subject or agenda needs clarification before a firm commitment."])
            if row["attendee_count"] >= 10:
                row["reasons"].append("This is a broad invitation with at least ten attendees.")
        intervals.append((start, end))
    daily = defaultdict(float)
    for start, end in intervals:
        for day, left, right in _parts(start, end, zone):
            daily[day] += (right - left).total_seconds() / 60
    return meetings, [{"date": day, "meeting_minutes": round(minutes, 2), "over_daily_limit": minutes > MAX_DAILY_MINUTES}
                      for day, minutes in sorted(daily.items())]


def collect(client, data=None):
    data = {} if data is None else data
    if not isinstance(data, dict) or set(data) - {"timezone"}:
        raise ValueError("Meeting review accepts only a timezone")
    zone_name = data.get("timezone", "Europe/Paris")
    if not isinstance(zone_name, str) or len(zone_name) > 80:
        raise ValueError("Invalid meeting timezone")
    zone, current = _zone(zone_name), datetime.now(timezone.utc)
    today = current.astimezone(zone).date()
    window_start = datetime.combine(today, time.min, tzinfo=zone).astimezone(timezone.utc)
    window_end = datetime.combine(today + timedelta(days=FUTURE_DAYS), time.min, tzinfo=zone).astimezone(timezone.utc)
    errors, notes, results, complete = {}, [], {}, {}
    for name, start, end in (("history", current - timedelta(days=HISTORY_DAYS), current),
                             ("future", window_start, window_end)):
        try:
            results[name], complete[name] = _scan(client, start, end)
            if not complete[name]:
                notes.append(f"{name}: only a sample of up to 500 calendar events was checked.")
        except Exception as exc:
            errors[name], results[name], complete[name] = safe_error(exc), [], False
    invalid_future = any(_when(event.get("start")) is None or _when(event.get("end")) is None
                         or _when(event["end"]) <= _when(event["start"])
                         or not _response(event) and not _owned(event) for event in results["future"])
    if invalid_future:
        complete["future"] = False
        notes.append("Some calendar times could not be interpreted; meeting limits could not be verified completely.")
    meetings, days = _review(results["future"], results["history"], current, zone, complete["history"], complete["future"], window_end)
    return {"generated_at": current.isoformat(), "meetings": meetings, "days": days,
            "coverage": {"history_days": HISTORY_DAYS, "future_days": FUTURE_DAYS, "timezone": zone_name,
                         "history_checked": len(results["history"]), "future_checked": len(results["future"]),
                         "history_complete": complete["history"], "future_complete": complete["future"],
                         "window_start": window_start.isoformat(), "window_end": window_end.isoformat()},
            "source_errors": errors, "limits": {"max_daily_minutes": MAX_DAILY_MINUTES, "max_concurrent": MAX_CONCURRENT},
            "_content_notes": notes}


def response_values(data):
    required = {"event_id", "response", "expected_fingerprint", "confirm"}
    if not isinstance(data, dict) or set(data) - (required | {"timezone", "reservations"}) or not required <= set(data) or data.get("confirm") is not True:
        raise ValueError("Review and confirm one meeting response")
    identifier = identifiers([data["event_id"]], 1, "event_id")[0]
    if data["response"] not in ("accept", "tentative", "decline"):
        raise ValueError("Meeting response must be accept, tentative or decline")
    fingerprint = data["expected_fingerprint"]
    if not isinstance(fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", fingerprint):
        raise ValueError("Invalid meeting review fingerprint")
    zone_name = data.get("timezone", "Europe/Paris")
    if not isinstance(zone_name, str) or len(zone_name) > 80:
        raise ValueError("Invalid meeting timezone")
    _zone(zone_name)
    result = {"event_id": identifier, "response": data["response"], "expected_fingerprint": fingerprint, "confirm": True, "timezone": zone_name}
    if "reservations" in data:
        reservations = data["reservations"]
        if not isinstance(reservations, list) or len(reservations) > 100:
            raise ValueError("Meeting reservations must contain at most 100 confirmed events")
        normalized, seen = [], set()
        for item in reservations:
            if not isinstance(item, dict) or set(item) != {"event_id", "start", "end"}:
                raise ValueError("Invalid confirmed meeting reservation")
            event_id = identifiers([item["event_id"]], 1, "event_id")[0]
            if event_id in seen:
                raise ValueError("Duplicate confirmed meeting reservation")
            for value in (item["start"], item["end"]):
                if (not isinstance(value, dict) or set(value) - {"dateTime", "timeZone"}
                        or not isinstance(value.get("dateTime"), str) or len(value["dateTime"]) > 80
                        or not isinstance(value.get("timeZone", "UTC"), str) or len(value.get("timeZone", "UTC")) > 80):
                    raise ValueError("Invalid confirmed meeting reservation time")
            start, end = _when(item["start"]), _when(item["end"])
            if start is None or end is None or end <= start:
                raise ValueError("Invalid confirmed meeting reservation interval")
            seen.add(event_id)
            normalized.append({"event_id": event_id, "start": {"dateTime": start.isoformat(), "timeZone": "UTC"},
                               "end": {"dateTime": end.isoformat(), "timeZone": "UTC"}})
        result["reservations"] = normalized
    return result


def preflight_values(data):
    if not isinstance(data, dict) or set(data) != {"decisions"} or not isinstance(data["decisions"], list) or not 1 <= len(data["decisions"]) <= 100:
        raise ValueError("Review between 1 and 100 individual meeting decisions")
    decisions = [response_values(item) for item in data["decisions"]]
    if len({item["event_id"] for item in decisions}) != len(decisions):
        raise ValueError("Choose only one response per meeting")
    if len({item["timezone"] for item in decisions}) != 1:
        raise ValueError("A meeting batch must use the same reviewed timezone")
    return {"decisions": decisions}


def _commitments(fresh, reservations=(), exclude=()):
    intervals = {}
    for item in fresh["meetings"]:
        if item["event_id"] in exclude or item["is_cancelled"] or item["show_as"] == "free" and not item["attendee_count"]:
            continue
        if item["is_organizer"] or item["response"] in _COMMITTED:
            intervals[item["event_id"]] = (_when(item["start"]), _when(item["end"]))
    for item in reservations:
        if item["event_id"] not in exclude:
            intervals.setdefault(item["event_id"], (_when(item["start"]), _when(item["end"])))
    return list(intervals.values())


def _pending(event, decision):
    if event.get("id") != decision["event_id"] or _fingerprint(event) != decision["expected_fingerprint"]:
        raise ValueError("This invitation changed. Review it again before responding")
    start, end = _when(event.get("start")), _when(event.get("end"))
    if (not start or not end or end <= start or start <= datetime.now(timezone.utc) or event.get("isCancelled") or _owned(event)
            or not _organizer(event) or _response(event) not in _PENDING
            or str(event.get("type") or "").casefold() == "seriesmaster"):
        raise ValueError("Only a pending future invitation occurrence can be answered")
    return start, end


def preflight_decisions(client, data):
    decisions = preflight_values(data)["decisions"]
    fresh = collect(client, {"timezone": decisions[0]["timezone"]})
    indexed = {item["event_id"]: item for item in fresh["meetings"]}
    reservations = [reservation for item in decisions for reservation in item.get("reservations", [])]
    intervals = _commitments(fresh, reservations, {item["event_id"] for item in decisions})
    for item in decisions:
        event = client.request("GET", f"me/events/{client._id(item['event_id'])}", params={"$select": SELECT})
        start, end = _pending(event, item)
        reviewed = indexed.get(item["event_id"])
        if reviewed and (reviewed["fingerprint"] != item["expected_fingerprint"] or not reviewed["can_respond"]):
            raise ValueError("An invitation changed during the calendar check. Review the batch again")
        if item["response"] == "decline":
            continue
        if not fresh["coverage"]["future_complete"] or not reviewed or end > datetime.fromisoformat(fresh["coverage"]["window_end"]):
            raise ValueError("A complete fresh calendar check is required before accepting this batch")
        if _limits(intervals, (start, end), _zone(item["timezone"])):
            raise ValueError("The combined meeting decisions would exceed your meeting limits")
        intervals.append((start, end))
    return {"ok": True, "total": len(decisions)}


def apply_response(client, data):
    data = response_values(data)
    event = client.request("GET", f"me/events/{client._id(data['event_id'])}", params={"$select": SELECT})
    start, end = _pending(event, data)
    fresh = collect(client, {"timezone": data["timezone"]})
    reviewed = next((item for item in fresh["meetings"] if item["event_id"] == data["event_id"]), None)
    if reviewed and (reviewed["fingerprint"] != data["expected_fingerprint"] or not reviewed["can_respond"]):
        raise ValueError("This invitation changed during the calendar check. Review it again before responding")
    if data["response"] != "decline":
        if (not fresh["coverage"]["future_complete"] or not reviewed or reviewed["fingerprint"] != data["expected_fingerprint"]
                or not reviewed["can_respond"] or end > datetime.fromisoformat(fresh["coverage"]["window_end"])):
            raise ValueError("A complete fresh calendar check within your meeting limits is required before accepting")
        commitments = _commitments(fresh, data.get("reservations", []), {data["event_id"]})
        if _limits(commitments, (start, end), _zone(data["timezone"])):
            raise ValueError("This response would exceed your meeting limits")
    client.calendar_respond({"event_id": data["event_id"], "response": data["response"], "send_response": True, "confirm": True})
    return {"event_id": data["event_id"], "response": data["response"], "status": "responded", "subject": event.get("subject", "")}
