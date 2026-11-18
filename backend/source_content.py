"""Small, source-linked excerpts for the app, before connector JSON is printed."""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser

from .contracts import _SECRET

DEFAULT_SOURCE_BUDGET = 100_000
CONTENT_NOTE = "Long source text was shortened for this brief. Open the original links for full content."
PARTICIPANT_NOTE = "Large participant lists show a selection with total counts. Open the original source for all attendees or recipients."


class SourceLimitError(ValueError):
    """Identity metadata cannot fit without losing retrieved source records."""


class _PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in ("style", "script", "head"):
            self.hidden += 1
        elif not self.hidden and tag.lower() in ("br", "p", "div", "li", "tr", "h1", "h2", "h3"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag.lower() in ("style", "script", "head"):
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag.lower() in ("p", "div", "li", "tr"):
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


_HTML = re.compile(r"<(?:!doctype|html|head|body|style|script|div|p|br|span|table|li|a|img|strong|b)\b", re.I)
_TEXT = {"body", "content", "bodyPreview", "description", "summary", "text", "innerHtml", "richText"}
_IDENTITY = {
    "id", "subject", "name", "displayName", "title", "topic", "address", "mail", "sender", "from_address",
    "givenName", "surname", "userPrincipalName", "webLink", "webUrl", "web_url",
    "url", "joinUrl", "onlineMeetingUrl", "dateTime", "timeZone", "receivedDateTime",
    "sentDateTime", "createdDateTime", "lastModifiedDateTime", "lastUpdatedDateTime",
    "startDateTime", "endDateTime", "generated_at", "expires_at", "error",
}
_ALLOWED = _IDENTITY | _TEXT | {
    "email", "calendar", "teams", "chats", "channels", "chat", "channel", "messages", "replies",
    "event", "documents", "notes", "source_errors", "value", "items",
    "from", "sender", "toRecipients", "ccRecipients", "emailAddress", "emailAddresses",
    "user", "application", "person", "members", "lastMessagePreview", "organizer",
    "attendees", "start", "end", "startDate", "endDate", "location", "locations",
    "isAllDay", "isCancelled", "isOrganizer", "showAs", "importance", "isRead",
    "hasAttachments", "categories", "flag", "status", "responseStatus", "response",
    "messageType", "type", "time", "contentType", "onlineMeeting",
    "businessPhones", "homePhones", "mobilePhone", "jobTitle", "department",
    "companyName", "officeLocation", "userType", "roles", "scopes",
    "attachments", "attachment", "file", "mimeType", "folder", "childCount", "size",
    "parentReference", "createdBy", "lastModifiedBy", "remoteItem", "fields",
    "canvasLayout", "horizontalSections", "columns", "webparts", "webParts", "data",
    "serverProcessedContent", "htmlStrings", "searchablePlainTexts", "links",
    "completionPercentage", "percentComplete", "dueDateTime", "completedDateTime",
    "assignedTo", "assignments", "checklist", "references", "preview",
    "available", "audience", "client_id", "service", "credentials", "format",
    "message", "note", "_content_notes", "_content_shortened",
    "mentions", "mentioned", "mentionText", "conversation", "conversationIdentityType",
    "coverage_mode", "_context_only", "deletedDateTime", "next_page",
    "email_interest", "active_threads", "sender_suggestions", "conversation_id", "latest", "reason",
    "message_count", "sent_count", "received_count", "unread_count", "read_count", "checked_count", "followed",
    "rule_proposal", "from_address", "destination", "mark_as_read", "coverage", "interest_days",
    "history_days", "inbox_checked", "recent_checked", "sent_checked", "limited_sources",
    "receipts", "message_id", "new_message_id", "moved", "marked_read", "skipped", "moved_count", "partial", "action", "tag",
    "attendees_count", "members_count", "toRecipients_count", "ccRecipients_count",
    "meetings", "days", "limits", "recommendation", "reasons", "is_organizer", "recurring", "can_respond",
    "limit_blocked", "fingerprint", "attendee_count", "timezone", "future_days", "future_checked",
    "history_checked", "max_daily_minutes", "max_concurrent", "date", "total_minutes", "peak_concurrent",
    "meeting_response", "meeting_messages_excluded", "inbox", "recent", "sent",
    "show_as", "is_cancelled", "meeting_minutes", "over_daily_limit",
    "history_complete", "future_complete", "presented_count",
    "duration_minutes",
    "window_start", "window_end",
    "chatType", "approved", "expected_user_id", "expected_membership_id", "can_leave", "left",
    "user_id", "membership_id", "requires_review",
}
_PARTICIPANTS = {"attendees", "members", "toRecipients", "ccRecipients"}
_BLOCKED = {"authorization", "token", "access_token", "refresh_token", "cookies",
            "content_base64", "contentbytes", "content_bytes", "local_path", "thumbnail",
            "thumbnails", "browsinghistory", "@odata.context", "@odata.etag"}


def _redact(text: str) -> str:
    return _SECRET.sub(lambda m: (m.group(1) or m.group(2) or "") + "[redacted]", text)


def _plain(text: str) -> str:
    if not _HTML.search(text):
        return text
    parser = _PlainText()
    try:
        parser.feed(text)
        parser.close()
        return " ".join("".join(parser.parts).split())
    except (ValueError, RecursionError):
        return " ".join(re.sub(r"<[^>]*>", " ", text).split())


def _protected(key: str) -> bool:
    return (key in _IDENTITY or key.endswith(("_id", "Id", "ID", "DateTime"))
            or key in ("chat_id", "team_id", "drive_id", "site_id", "item_id"))


def _card_content(raw: str) -> tuple[str, list[dict]] | None:
    """Read text and original links from a Teams card before excerpting it."""
    try:
        card = json.loads(raw)
    except (ValueError, TypeError):
        return None
    text, links = [], []

    def walk(item: object, depth: int = 0) -> None:
        if depth > 16:
            return
        if isinstance(item, dict):
            for field in ("text", "title", "value"):
                if isinstance(item.get(field), str):
                    text.append(_plain(item[field]))
            if isinstance(item.get("url"), str):
                links.append({"url": item["url"], "title": str(item.get("title") or "Open card source")[:160]})
            for child in item.values():
                if isinstance(child, (dict, list)):
                    walk(child, depth + 1)
        elif isinstance(item, list):
            for child in item:
                walk(child, depth + 1)

    walk(card)
    return "\n".join(text), links


def compact_source(operation: str, value: object, budget: int = DEFAULT_SOURCE_BUDGET,
                   *, minimum_text: int = 0) -> tuple[object, list[str]]:
    """Preserve selected records, identifiers, dates and links; budget excerpts.

    The transport budget is measured in UTF-8, including its notes envelope.
    Large participant lists are explicitly selected with their original counts.
    We never truncate the JSON stream or remove selected mail/events/messages.
    """
    if not isinstance(budget, int) or isinstance(budget, bool) or budget < 512:
        raise ValueError("Source budget must be at least 512 bytes")
    inherited = value.get("_content_notes", []) if isinstance(value, dict) else []
    prior_notes = [str(x)[:500] for x in inherited if isinstance(x, str)]
    text_cache: dict[str, str] = {}
    card_cache: dict[str, tuple[str, list[dict]] | None] = {}

    def plain(raw: str) -> str:
        if raw not in text_cache:
            text_cache[raw] = _redact(_plain(raw))
        return text_cache[raw]

    # Progressively shorten excerpts rather than dropping mail/events/messages.
    for text_limit, other_limit, participant_limit in ((3000, 1000, 40), (1800, 600, 30), (1000, 350, 20),
                                                      (600, 200, 15), (300, 120, 10), (160, 80, 5), (80, 60, 3), (0, 0, 1)):
        if text_limit < minimum_text:
            continue
        shortened = False
        participants_shortened = False

        def project(item: object, key: str = "", depth: int = 0, custom: bool = False) -> object:
            nonlocal shortened, participants_shortened
            if depth > 16:
                shortened = True
                return "[deep content omitted]"
            if isinstance(item, dict):
                if "microsoft.card" in str(item.get("contentType", "")).lower() and isinstance(item.get("content"), str):
                    raw = item["content"]
                    if raw not in card_cache:
                        card_cache[raw] = _card_content(raw)
                    card = card_cache[raw]
                    if card is not None:
                        item = {**item, "content": card[0], "links": card[1]}
                result = {}
                for raw_key, child in item.items():
                    field = str(raw_key)
                    if field.lower() in _BLOCKED or field.startswith("@odata."):
                        continue
                    if not (custom or field in _ALLOWED or _protected(field)):
                        continue
                    if field in _PARTICIPANTS and isinstance(child, list) and len(child) > participant_limit:
                        participants_shortened = True
                        total = item.get(field + "_count", len(child))
                        result[field + "_count"] = max(total, len(child)) if isinstance(total, int) else len(child)
                        child = child[:participant_limit]
                    result[field] = project(child, field, depth + 1,
                                            custom or field in ("fields", "source_errors", "credentials", "serverProcessedContent"))
                return result
            if isinstance(item, list):
                return [project(child, key, depth + 1, custom) for child in item]
            if isinstance(item, str):
                is_text = key in _TEXT or custom and bool(_HTML.search(item))
                text = plain(item) if is_text else _redact(item)
                if _protected(key) or key in ("notes", "_content_notes") or custom and key == "error":
                    return text
                limit = text_limit if is_text else other_limit
                if len(text) > limit:
                    shortened = True
                    return text[:limit] + " [excerpt shortened]"
                return text
            if item is None or isinstance(item, (bool, int, float)):
                return item
            shortened = True
            return str(item)[:other_limit]

        data = project(value)
        notes = list(dict.fromkeys(prior_notes + ([CONTENT_NOTE] if shortened else [])
                                   + ([PARTICIPANT_NOTE] if participants_shortened else [])))
        if isinstance(data, dict):
            # The same note is available to both the renderer and the synthesizer.
            if notes:
                data["_content_notes"] = notes
                data["_content_shortened"] = True
            else:
                data.pop("_content_notes", None)
                data.pop("_content_shortened", None)
        encoded = json.dumps({"data": data, "notes": notes}, ensure_ascii=False,
                             separators=(",", ":")).encode("utf-8")
        if len(encoded) <= budget:
            return data, notes
    raise SourceLimitError("Retrieved source identity metadata exceeds the brief size limit")
