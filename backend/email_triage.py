"""Evidence-based mail triage and narrowly approved Inbox cleanup."""
from __future__ import annotations

from collections import defaultdict
import copy
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

from .contracts import email_preferences_values, identifiers, safe_error
from .mail_actions import filter_mail_sources, visible_email
from .source_content import SourceLimitError, compact_source

SCAN_LIMIT = 500
CLEANUP_LIMIT = 20
SELECT = "id,subject,from,toRecipients,conversationId,categories,receivedDateTime,sentDateTime,isRead,ParentFolderId,importance,flag,IsDraft,webLink,bodyPreview"


def is_meeting_message(message):
    """Classify typed calendar mail without guessing from ordinary subject text."""
    kind = str(message.get("@odata.type") or "").lower().rsplit(".", 1)[-1]
    if kind in {"eventmessage", "eventmessagerequest", "eventmessageresponse", "eventmessagecancellation"}:
        return True
    marker = str(message.get("meetingMessageType") or "").lower()
    if marker in {"meetingrequest", "meetingcancelled", "meetingaccepted", "meetingtentativelyaccepted", "meetingdeclined"}:
        return True
    return str(message.get("messageClass") or "").lower().startswith("ipm.schedule.meeting.")


def _date(value):
    try:
        result = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return result if result.tzinfo else None
    except ValueError:
        return None


def _sender(message):
    person = (message.get("from") or {}).get("emailAddress") or {}
    return str(person.get("address") or "").strip().lower(), str(person.get("name") or "")[:160]


def _protected(message):
    return str(message.get("importance") or "").lower() == "high" or (message.get("flag") or {}).get("flagStatus") == "flagged"


def _sample(message):
    return {key: message[key] for key in ("id", "subject", "from", "categories", "webLink", "bodyPreview", "receivedDateTime", "conversationId") if key in message}


def compact_triage(value, budget=100_000):
    """Choose a reviewable sample without truncating message identities."""
    result = copy.deepcopy(value)
    note = "The email review shows a selection of threads and messages. Sender counts describe the larger checked sample. Only displayed messages can be approved for cleanup."
    while True:
        try:
            return compact_source("email_triage", result, budget, minimum_text=160)
        except SourceLimitError:
            senders = result.get("sender_suggestions", [])
            candidates = [item for item in senders if len(item.get("messages", [])) > 1]
            if candidates:
                candidate = max(candidates, key=lambda item: len(item["messages"]))
                candidate["messages"] = candidate["messages"][:max(1, len(candidate["messages"]) // 2)]
            elif result.get("active_threads"):
                result["active_threads"] = result["active_threads"][:len(result["active_threads"]) // 2]
            elif senders:
                result["sender_suggestions"] = senders[:-1]
            else:
                return compact_source("email_triage", result, budget)
            result["_content_notes"] = list(dict.fromkeys(result.get("_content_notes", []) + [note]))


def _scan(client, path, filter_text, *, order="receivedDateTime desc"):
    rows, seen = [], set()
    params = {"$select": SELECT, "$filter": filter_text, "$orderby": order, "$top": 100}
    target = path
    while target and len(rows) < SCAN_LIMIT and len(seen) < 10:
        if target in seen:
            return rows, True
        seen.add(target)
        page = client.request("GET", target, params=params)
        values = page.get("value")
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise ValueError("Outlook returned an invalid mail collection")
        rows.extend(values)
        next_url = page.get("@odata.nextLink")
        if len(rows) >= SCAN_LIMIT:
            return rows[:SCAN_LIMIT], bool(next_url) or len(rows) > SCAN_LIMIT
        if next_url:
            parsed = urlsplit(next_url)
            expected = "/api/v2.0/" + path
            if (parsed.scheme != "https" or parsed.netloc != "outlook.office.com"
                    or tuple(map(unquote, parsed.path.lower().split("/"))) != tuple(map(unquote, expected.lower().split("/")))
                    or parsed.fragment):
                raise ValueError("Outlook returned an unexpected mail pagination link")
        target, params = next_url, None
    return rows, bool(target)


def collect(client, preferences=None):
    preferences = email_preferences_values(preferences or {})
    current = datetime.now(timezone.utc)
    recent = (current - timedelta(days=15)).isoformat()
    history = (current - timedelta(days=90)).isoformat()
    collections, errors, notes, limited_sources = {}, {}, [], []
    scans = [("inbox", "me/mailFolders/inbox/messages", f"receivedDateTime ge {history}", "receivedDateTime desc"),
             ("recent", "me/messages", f"receivedDateTime ge {recent}", "receivedDateTime desc"),
             ("sent", "me/mailFolders/sentitems/messages", f"sentDateTime ge {recent}", "sentDateTime desc")]
    for name, path, query, order in scans:
        try:
            collections[name], limited = _scan(client, path, query, order=order)
            if limited:
                limited_sources.append(name)
                notes.append(f"{name}: only a sample of up to {SCAN_LIMIT} messages could be checked.")
        except Exception as exc:
            collections[name] = []
            errors[name] = safe_error(exc)
    sent_ids = {item.get("id") for item in collections["sent"]}
    known_threads = {item.get("conversationId") for item in collections["recent"]
                     if item.get("id") not in sent_ids and not item.get("isDraft") and visible_email(item, preferences)}
    for thread in preferences["followed_threads"]:
        if thread["conversation_id"] in known_threads:
            continue
        try:
            escaped = thread["conversation_id"].replace("'", "''")
            collections["recent"].extend(client.mail_search({"filter": f"conversationId eq '{escaped}' and receivedDateTime ge {recent}",
                                                           "top": 5, "select": SELECT}))
        except Exception as exc:
            errors["followed." + thread["subject"]] = safe_error(exc)
    result = analyze(collections["inbox"], collections["recent"], collections["sent"], current, preferences)
    excluded = {name: sum(is_meeting_message(item) for item in messages) for name, messages in collections.items()}
    if any(excluded.values()):
        notes.append("Meeting invitations and RSVP messages are excluded from email interests and sender cleanup. Review them in Meetings.")
    result.update(generated_at=current.isoformat(), source_errors=errors,
                  coverage={"interest_days": 15, "history_days": 90, "inbox_checked": len(collections["inbox"]),
                            "recent_checked": len(collections["recent"]), "sent_checked": len(collections["sent"]),
                            "limited_sources": limited_sources, "meeting_messages_excluded": excluded},
                  _content_notes=notes)
    # Missing reads must never become evidence of disinterest.
    if errors:
        result["sender_suggestions"] = []
    if notes:
        result["_content_notes"].append("Suggestions describe the checked sample, not your complete read history.")
    return result


def analyze(inbox, recent, sent, current, preferences=None):
    inbox, recent, sent = ([message for message in messages if not is_meeting_message(message)]
                           for messages in (inbox, recent, sent))
    preferences = email_preferences_values(preferences or {})
    followed_ids = {item["conversation_id"] for item in preferences["followed_threads"]}
    cutoff = current - timedelta(days=15)
    sent_ids = {item.get("id") for item in sent if item.get("id")}
    conversations = defaultdict(dict)
    for message in [*recent, *sent]:
        stamp = _date(message.get("sentDateTime") if message.get("id") in sent_ids else message.get("receivedDateTime"))
        conversation = message.get("conversationId")
        if conversation and message.get("id") and stamp and stamp >= cutoff and not message.get("isDraft"):
            conversations[conversation][message["id"]] = message
    active, active_ids, protected_senders = [], set(), set()
    for conversation, keyed in conversations.items():
        items = list(keyed.values())
        outgoing = sum(item["id"] in sent_ids for item in items)
        incoming = [item for item in items if item["id"] not in sent_ids]
        if (len(items) > 2 and outgoing and incoming) or conversation in followed_ids:
            active_ids.add(conversation)
            protected_senders.update(_sender(item)[0] for item in incoming)
            shown = [item for item in incoming if visible_email(item, preferences)]
            if shown:
                latest = max(shown, key=lambda item: item.get("receivedDateTime") or "")
                active.append({"conversation_id": conversation, "subject": latest.get("subject", "Email conversation"),
                               "message_count": len(items), "sent_count": outgoing, "received_count": len(incoming),
                               "latest": _sample(latest), "followed": conversation in followed_ids,
                               "reason": "You are following this conversation." if conversation in followed_ids else "More than two messages in 15 days, including a reply from you."})
    # Any recent reply is enough to protect a sender from cleanup proposals,
    # even if the thread is too short to qualify for a highlighted brief.
    replied = {item.get("conversationId") for item in sent if item.get("conversationId")}
    protected_senders.update(item["sender"] for item in preferences["followed_threads"] if item["sender"])
    for item in sent:
        for person in item.get("toRecipients") or []:
            address = str((person.get("emailAddress") or {}).get("address") or "").strip().lower()
            if address:
                protected_senders.add(address)
    for item in [*inbox, *recent]:
        if item.get("conversationId") in replied or _protected(item):
            protected_senders.add(_sender(item)[0])
    senders = defaultdict(list)
    for item in inbox:
        address, _ = _sender(item)
        if address and not item.get("isDraft"):
            senders[address].append(item)
    suggestions = []
    for sender, messages in senders.items():
        if sender in protected_senders:
            continue
        unread = [item for item in messages if item.get("isRead") is False and not _protected(item)]
        oldest = min((_date(item.get("receivedDateTime")) or current for item in unread), default=current)
        read_count = sum(item.get("isRead") is True for item in messages)
        if len(unread) < 3 or len(unread) / len(messages) < .9 or oldest > current - timedelta(days=7):
            continue
        preview = sorted(unread, key=lambda item: item.get("receivedDateTime") or "")[:CLEANUP_LIMIT]
        suggestions.append({"sender": sender, "name": _sender(messages[0])[1] or sender,
                            "unread_count": len(unread), "read_count": read_count, "checked_count": len(messages),
                            "reason": "No read messages observed in the checked Inbox sample." if not read_count else "At least 90% of this sender's checked Inbox mail remains unread.",
                            "messages": [_sample(item) for item in preview],
                            "rule_proposal": {"from_address": sender, "destination": "Archive", "mark_as_read": True,
                                              "description": "For future messages from this exact sender: move to Archive and mark as read."}})
    suggestions.sort(key=lambda item: item["unread_count"], reverse=True)
    active.sort(key=lambda item: item["latest"].get("receivedDateTime") or "", reverse=True)
    return {"active_threads": active[:20], "active_conversation_ids": sorted(active_ids),
            "protected_senders": sorted(protected_senders - {""}), "sender_suggestions": suggestions[:20]}


def cleanup_values(data):
    if not isinstance(data, dict) or set(data) != {"sender", "message_ids", "confirm"} or data.get("confirm") is not True:
        raise ValueError("Review and approve a sender cleanup before applying it")
    sender = data.get("sender")
    if not isinstance(sender, str) or not 3 <= len(sender) <= 254 or "@" not in sender or any(c.isspace() for c in sender):
        raise ValueError("Invalid cleanup sender")
    ids = identifiers(data.get("message_ids"), CLEANUP_LIMIT, "message_ids")
    if not ids:
        raise ValueError("No reviewed messages were selected")
    return {"sender": sender.lower(), "message_ids": ids, "confirm": True}


def cleanup(client, data):
    data = cleanup_values(data)
    fresh = collect(client)
    if fresh["source_errors"] or "sent" in fresh["coverage"]["limited_sources"]:
        raise ValueError("A complete recent sent-mail check is required before cleanup. No messages were changed.")
    if data["sender"] in fresh["protected_senders"]:
        raise ValueError("This sender has recent replies or important mail. No messages were changed.")
    eligible = {message["id"] for suggestion in fresh["sender_suggestions"] if suggestion["sender"] == data["sender"]
                for message in suggestion["messages"]}
    inbox = client.request("GET", "me/mailFolders/inbox", params={"$select": "id"})["id"]
    archive = client.request("GET", "me/mailFolders/archive", params={"$select": "id"})["id"]
    if not archive or archive == inbox:
        raise ValueError("A separate Archive folder is required. No messages were changed.")
    receipts = []
    for message_id in data["message_ids"]:
        receipt = {"message_id": message_id, "moved": False, "marked_read": False}
        try:
            if message_id not in eligible:
                receipt["skipped"] = "This message is no longer a cleanup candidate."
            else:
                item = client.request("GET", f"me/messages/{client._id(message_id)}", params={"$select": SELECT})
                if (_sender(item)[0] != data["sender"] or item.get("isRead") is not False
                        or item.get("parentFolderId") != inbox or _protected(item)
                        or item.get("conversationId") in fresh["active_conversation_ids"]):
                    receipt["skipped"] = "Read state, folder or interest changed after your review."
                else:
                    moved = client.mail_move({"message_id": message_id, "destination_id": archive, "confirm": True})
                    receipt["moved"] = True
                    receipt["new_message_id"] = moved["id"]
                    client.mail_set_read({"message_id": moved["id"], "is_read": True, "confirm": True})
                    receipt["marked_read"] = True
        except Exception as exc:
            receipt["error"] = safe_error(exc)
        receipts.append(receipt)
    return {"sender": data["sender"], "destination": "Archive", "receipts": receipts,
            "moved_count": sum(item["moved"] for item in receipts),
            "read_count": sum(item["marked_read"] for item in receipts),
            "partial": any(item.get("error") or item.get("skipped") for item in receipts)}


def email_client(base_type):
    class EmailClient(base_type):
        def email_triage(self, _data):
            result = collect(self, _data.get("email_preferences"))
            return {key: value for key, value in result.items() if key not in ("active_conversation_ids", "protected_senders")}

        def daily_brief(self, data):
            preferences = email_preferences_values(data.get("email_preferences", {}))
            request = dict(data)
            if preferences["ignored_messages"] or preferences["ignored_senders"]:
                request["email_top"] = 100
            result = filter_mail_sources("daily_brief", super().daily_brief(request), preferences)
            result["email"] = [item for item in result.get("email", []) if not is_meeting_message(item)][:data.get("email_top", 15)]
            if "email" in data.get("sources", ["email", "calendar", "teams"]):
                triage = self.email_triage({"email_preferences": preferences})
                result["email_interest"] = triage["active_threads"]
                result["source_errors"].update({"email_interest." + key: value for key, value in triage["source_errors"].items()})
                result.setdefault("_content_notes", []).extend(triage["_content_notes"])
            return result
    return EmailClient
