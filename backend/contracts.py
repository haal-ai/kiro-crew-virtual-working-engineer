"""Bounded read-only contracts at the app/VWE boundary."""
from __future__ import annotations

import json
import re
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_PAYLOAD = 150_000
MAX_TEXT = 8_000
MAX_TEAM_RULES = 1_000
MAX_CHANNEL_RULES = 5_000
MAX_CHAT_RULES = 1_000
MAX_SETTINGS_BYTES = 500_000
DEFAULT_SETTINGS = {"days": 1, "email_top": 15, "event_top": 15, "chat_top": 3,
                    "sources": ["email", "calendar", "teams"],
                    "chat_ids": [], "chat_rules": [], "team_ids": [], "team_rules": [],
                    "channel_rules": [], "doc_query": ""}

# Required fields, optional fields. Binary downloads and every remote write,
# including draft creation, are deliberately absent.
READ_OPERATIONS = {
    "email_triage": ((), ("email_preferences",)),
    "meeting_triage": ((), ("timezone",)),
    "auth_diagnostics": ((), ("service",)),
    "mail_search": ((), ("query", "filter", "top", "mailbox", "folder_id")),
    "mail_read": (("message_id",), ("mailbox",)),
    "mail_folders": ((), ("mailbox", "top")),
    "mail_attachments": (("message_id",), ("mailbox", "top")),
    "calendar_search": (("start", "end"), ("top", "mailbox")),
    "calendar_read": (("event_id",), ("mailbox",)),
    "contacts_list": ((), ("query", "top")),
    "contact_read": (("contact_id",), ()),
    "contact_folders": ((), ()),
    "directory_people_search": (("query",), ("top",)),
    "teams_chats": ((), ("top", "page")),
    "teams_chat": (("chat_id",), ()),
    "chat_leave_review": (("chat_id",), ()),
    "teams_chat_messages": (("chat_id",), ("top",)),
    "teams_list": ((), ("top", "page")),
    "teams_channels": (("team_id",), ("top", "page")),
    "teams_channel_messages": (("team_id", "channel_id"), ("top",)),
    "sharepoint_search": (("query",), ("kind", "top")),
    "sharepoint_drive_search": (("drive_id", "query"), ("top",)),
    "onedrive_search": (("query",), ("top",)),
    "sharepoint_file": (("drive_id", "item_id"), ()),
    "sharepoint_children": (("drive_id",), ("item_id", "top")),
    "sharepoint_lists": (("site_id",), ("top",)),
    "sharepoint_pages": (("site_id",), ("top",)),
    "sharepoint_list_items": (("site_id", "list_id"), ("top",)),
    "daily_brief": ((), ("days", "email_top", "event_top", "chat_top", "sources", "chat_ids", "chat_rules", "team_ids", "team_rules", "channel_rules", "email_preferences")),
    "meeting_prep": (("event_id",), ("email_query", "email_top", "document_query", "document_top", "drive_id", "chat_ids")),
}
ID_RE = re.compile(r"^[a-f0-9]{32}$")
_SECRET = re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/-]+|([?&](?:token|access_token|tempauth|sig|signature|code)=)[^\s&\"'<>]+|eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
_BLOCKED_KEYS = {"authorization", "token", "access_token", "refresh_token", "cookies", "content_base64", "contentBytes", "content_bytes", "local_path"}


def safe_error(value: object) -> str:
    text = str(value).replace("\x00", "")
    return _SECRET.sub(lambda m: (m.group(1) or m.group(2) or "") + "[redacted]", text)[:600]


def integer(value: object, low: int, high: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise ValueError(f"{name} must be an integer from {low} to {high}")
    return value


def identifiers(value: object, cap: int, name: str) -> list[str]:
    if not isinstance(value, list) or len(value) > cap:
        raise ValueError(f"{name} must contain at most {cap} identifiers")
    if any(not isinstance(x, str) or not x.strip() or len(x) > 512 or "\x00" in x for x in value):
        raise ValueError(f"{name} contains an invalid identifier")
    return list(dict.fromkeys(x.strip() for x in value))


def selected_sources(value: object) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > 3 or any(x not in ("email", "calendar", "teams") for x in value):
        raise ValueError("sources must contain email, calendar or teams")
    return list(dict.fromkeys(value))


def coverage_rules(value: object, *, channels: bool = False) -> list[dict]:
    """Bound saved channel choices and keep names for a readable return view."""
    name, cap = ("channel_rules", MAX_CHANNEL_RULES) if channels else ("team_rules", MAX_TEAM_RULES)
    if not isinstance(value, list) or len(value) > cap:
        raise ValueError(f"{name} must contain at most {cap} choices")
    identifiers_needed = ("team_id", "channel_id") if channels else ("team_id",)
    fields = set(identifiers_needed) | {"name", "mode"} | ({"team_name"} if channels else set())
    result, seen = [], set()
    for rule in value:
        if not isinstance(rule, dict) or set(rule) - fields:
            raise ValueError(f"Invalid {name} choice")
        item = {key: identifiers([rule.get(key)], 1, key)[0] for key in identifiers_needed}
        mode = rule.get("mode")
        if mode not in ("off", "mentions", "brief"):
            raise ValueError("Teams coverage must be off, mentions or brief")
        item["mode"] = mode
        for key in ("name", "team_name") if channels else ("name",):
            label = rule.get(key, "")
            if not isinstance(label, str) or len(label) > 160 or "\x00" in label:
                raise ValueError(f"{key} must be text up to 160 characters")
            item[key] = label.strip()
        identity = tuple(item[key] for key in identifiers_needed)
        if identity in seen:
            raise ValueError(f"Duplicate {name} choice")
        seen.add(identity)
        result.append(item)
    return result


def chat_rules_values(value: object) -> list[dict]:
    """Save many chat choices without increasing the bounded brief read budget."""
    if not isinstance(value, list) or len(value) > MAX_CHAT_RULES:
        raise ValueError(f"chat_rules must contain at most {MAX_CHAT_RULES} choices")
    result, seen = [], set()
    for rule in value:
        if not isinstance(rule, dict) or set(rule) - {"chat_id", "name", "mode"}:
            raise ValueError("Invalid chat_rules choice")
        chat_id = identifiers([rule.get("chat_id")], 1, "chat_id")[0]
        if rule.get("mode") not in ("off", "mentions", "brief"):
            raise ValueError("Chat attention must be off, mentions or brief")
        label = rule.get("name", "")
        if not isinstance(label, str) or len(label) > 160 or "\x00" in label:
            raise ValueError("Chat name must be text up to 160 characters")
        if chat_id in seen:
            raise ValueError("Duplicate chat_rules choice")
        seen.add(chat_id)
        result.append({"chat_id": chat_id, "name": label.strip(), "mode": rule["mode"]})
    return result


def email_preferences_values(value: object) -> dict:
    if not isinstance(value, dict) or set(value) - {"ignored_messages", "ignored_senders", "followed_threads"}:
        raise ValueError("Invalid email preferences")
    ignored = identifiers(value.get("ignored_messages", []), 500, "ignored_messages")
    senders = identifiers(value.get("ignored_senders", []), 200, "ignored_senders")
    if any("@" not in sender or len(sender) > 254 or any(c.isspace() for c in sender) for sender in senders):
        raise ValueError("Invalid ignored sender")
    followed = value.get("followed_threads", [])
    if not isinstance(followed, list) or len(followed) > 20:
        raise ValueError("Follow at most 20 email conversations")
    threads, seen = [], set()
    for item in followed:
        if not isinstance(item, dict) or set(item) - {"conversation_id", "subject", "sender", "message_id"}:
            raise ValueError("Invalid followed conversation")
        conversation = identifiers([item.get("conversation_id")], 1, "conversation_id")[0]
        message = identifiers([item.get("message_id")], 1, "message_id")[0]
        subject, sender = item.get("subject", ""), item.get("sender", "")
        if not isinstance(subject, str) or len(subject) > 160 or not isinstance(sender, str) or len(sender) > 254:
            raise ValueError("Invalid followed conversation label")
        if conversation in seen:
            raise ValueError("Duplicate followed conversation")
        seen.add(conversation)
        threads.append({"conversation_id": conversation, "message_id": message, "subject": subject, "sender": sender.lower()})
    return {"ignored_messages": ignored, "ignored_senders": list(dict.fromkeys(x.lower() for x in senders)), "followed_threads": threads}


def settings_values(data: object, current: dict | None = None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Settings must be a JSON object")
    if set(data) - set(DEFAULT_SETTINGS):
        raise ValueError("Unknown setting")
    result = {**DEFAULT_SETTINGS, **(current or {}), **data}
    for name, low, high in (("days", 1, 14), ("email_top", 1, 30), ("event_top", 1, 30), ("chat_top", 0, 5)):
        result[name] = integer(result[name], low, high, name)
    result["chat_ids"] = identifiers(result["chat_ids"], 5, "chat_ids")
    result["chat_rules"] = chat_rules_values(result["chat_rules"])
    result["team_ids"] = identifiers(result["team_ids"], 1, "team_ids")
    result["team_rules"] = coverage_rules(result["team_rules"])
    result["channel_rules"] = coverage_rules(result["channel_rules"], channels=True)
    result["sources"] = selected_sources(result["sources"])
    query = result["doc_query"]
    if not isinstance(query, str) or len(query) > 500:
        raise ValueError("doc_query must be text up to 500 characters")
    result["doc_query"] = query.strip()
    if len(json.dumps(result, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) > MAX_SETTINGS_BYTES:
        raise ValueError("Saved preferences exceed the app's storage limit; remove unused choices")
    return result


def settings_patch_values(data: object, current: dict | None = None) -> dict:
    """Merge one attention choice on the server; never resend the whole list."""
    if not isinstance(data, dict):
        raise ValueError("Settings must be a JSON object")
    special = set(data) & {"team_rule", "channel_rule", "remove_channel_rule", "chat_rule"}
    if not special:
        return settings_values(data, current)
    if len(special) != 1 or set(data) != special:
        raise ValueError("Save one attention choice at a time")
    key = next(iter(special))
    previous = current or DEFAULT_SETTINGS
    if key == "chat_rule":
        rule = chat_rules_values([data[key]])[0]
        rules = [item for item in previous.get("chat_rules", []) if item["chat_id"] != rule["chat_id"]]
        return settings_values({"chat_rules": [*rules, rule],
                                "chat_ids": [chat for chat in previous.get("chat_ids", []) if chat != rule["chat_id"]]}, previous)
    if key == "team_rule":
        rule = coverage_rules([data[key]])[0]
        rules = [item for item in previous.get("team_rules", []) if item["team_id"] != rule["team_id"]]
        return settings_values({"team_rules": [*rules, rule],
                                "team_ids": [team for team in previous.get("team_ids", []) if team != rule["team_id"]]}, previous)
    if key == "channel_rule":
        rule = coverage_rules([data[key]], channels=True)[0]
        rules = [item for item in previous.get("channel_rules", [])
                 if (item["team_id"], item["channel_id"]) != (rule["team_id"], rule["channel_id"])]
        return settings_values({"channel_rules": [*rules, rule]}, previous)
    choice = data[key]
    if not isinstance(choice, dict) or set(choice) != {"team_id", "channel_id"}:
        raise ValueError("Choose a channel whose override should be removed")
    team, channel = (identifiers([choice[field]], 1, field)[0] for field in ("team_id", "channel_id"))
    rules = [item for item in previous.get("channel_rules", []) if (item["team_id"], item["channel_id"]) != (team, channel)]
    return settings_values({"channel_rules": rules}, previous)


def operation_values(operation: object, data: object) -> tuple[str, dict]:
    if not isinstance(operation, str) or operation not in READ_OPERATIONS:
        raise ValueError("Only supported read-only operations are allowed")
    if not isinstance(data, dict):
        raise ValueError("Operation input must be a JSON object")
    required, optional = READ_OPERATIONS[operation]
    if set(data) - set(required + optional):
        raise ValueError("Unknown or unsafe operation input")
    result = dict(data)
    for key in required:
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise ValueError(f"{key} is required")
    for key, value in result.items():
        if key == "email_preferences":
            result[key] = email_preferences_values(value)
        elif key == "chat_rules":
            result[key] = chat_rules_values(value)
        elif key in ("team_rules", "channel_rules"):
            result[key] = coverage_rules(value, channels=key == "channel_rules")
        elif key in ("chat_ids", "team_ids"):
            result[key] = identifiers(value, 5 if key == "chat_ids" else 1, key)
        elif key == "sources":
            result[key] = selected_sources(value)
        elif key in ("top", "email_top", "event_top", "document_top"):
            result[key] = integer(value, 1, 100 if key == "top" and operation in ("teams_list", "teams_channels", "teams_chats") else 30, key)
        elif key == "page":
            result[key] = integer(value, 1, 20, key)
        elif key == "chat_top":
            result[key] = integer(value, 0, 5, key)
        elif key == "days":
            result[key] = integer(value, 1, 14, key)
        elif not isinstance(value, str) or len(value) > 2_000 or "\x00" in value:
            raise ValueError(f"{key} must be bounded text")
    if operation == "auth_diagnostics" and result.get("service", "outlook") not in ("outlook", "teams"):
        raise ValueError("service must be outlook or teams")
    if operation == "meeting_triage":
        result.setdefault("timezone", "Europe/Paris")
        try:
            ZoneInfo(result["timezone"])
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError("Choose a valid calendar time zone") from None
    if operation == "sharepoint_search" and result.get("kind", "sites") != "sites":
        raise ValueError("SharePoint search requires kind=sites")
    if operation == "sharepoint_search":
        result["kind"] = "sites"
    # Apply caps even when the client omits its own defaults.
    if "top" in optional:
        result.setdefault("top", 20)
    if "page" in optional:
        result.setdefault("page", 1)
    if operation == "daily_brief":
        for key in ("days", "email_top", "event_top", "chat_top", "sources", "chat_ids", "chat_rules", "team_ids", "team_rules", "channel_rules"):
            result.setdefault(key, DEFAULT_SETTINGS[key])
    if operation == "meeting_prep":
        result.setdefault("email_top", 20)
        result.setdefault("document_top", 20)
    return operation, result


def credential_group(operation: str) -> str:
    """Mirror the existing resource routes without touching their credentials."""
    if operation == "meeting_triage" or operation.startswith(("mail_", "calendar_", "contact")):
        return "outlook-rest"
    if operation in ("teams_chats", "teams_chat", "teams_chat_messages", "chat_leave_review", "onedrive_search", "sharepoint_drive_search", "sharepoint_file", "sharepoint_children", "directory_people_search"):
        return "outlook-graph"
    if operation.startswith(("teams_", "sharepoint_")):
        return "teams-graph"
    return operation


def source_item_count(operation: str, value: object) -> int:
    if isinstance(value, list):
        return len(value)
    if not isinstance(value, dict):
        return 0
    if operation == "meeting_triage":
        return len(value.get("meetings", []))
    if operation == "daily_brief":
        count = len(value.get("email", [])) + len(value.get("calendar", []))
        teams = value.get("teams", {})
        if isinstance(teams, dict):
            for group in ("chats", "channels"):
                for digest in teams.get(group, []):
                    if isinstance(digest, dict) and isinstance(digest.get("messages"), list):
                        count += len(digest["messages"])
        return count
    if operation == "meeting_prep":
        count = 1 if value.get("event") else 0
        count += len(value.get("email", [])) + len(value.get("documents", []))
        count += sum(len(chat.get("messages", [])) for chat in value.get("teams", []) if isinstance(chat, dict))
        return count
    if isinstance(value.get("value"), list):
        return len(value["value"])
    return 1 if value else 0


def bounded_payload(value: object) -> object:
    def clean(item: object, depth: int = 0) -> object:
        if depth > 20:
            return "[nested content omitted]"
        if isinstance(item, dict):
            return {str(k)[:100]: clean(v, depth + 1) for k, v in list(item.items())[:100]
                    if str(k) not in _BLOCKED_KEYS and str(k).lower() not in _BLOCKED_KEYS}
        if isinstance(item, list):
            return [clean(x, depth + 1) for x in item]
        if isinstance(item, str):
            return _SECRET.sub(lambda m: (m.group(1) or m.group(2) or "") + "[redacted]", item[:8_000])
        if item is None or isinstance(item, (bool, int, float)):
            return item
        return str(item)[:1_000]
    result = clean(value)
    encoded = json.dumps(result, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_PAYLOAD:
        raise ValueError("Source payload exceeds the 150 KB limit; narrow the search")
    return result


def source_links(value: object) -> list[dict]:
    links: dict[str, str] = {}
    def walk(item: object) -> None:
        if isinstance(item, dict):
            title = str(item.get("subject") or item.get("name") or item.get("displayName") or item.get("title") or "Open source")[:160]
            for key in ("webLink", "webUrl", "web_url", "url", "joinUrl", "onlineMeetingUrl"):
                url = item.get(key)
                if isinstance(url, str):
                    try:
                        parsed = urlsplit(url)
                        if parsed.scheme in ("https", "http") and parsed.netloc and not parsed.username and not parsed.password:
                            # Source links never need credential-bearing query strings.
                            if re.search(r"(?i)(access_token|tempauth|signature|[?&]sig)=", url):
                                continue
                            links[urlunsplit(parsed)] = title
                    except ValueError:
                        pass
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)
    walk(value)
    return [{"url": url, "title": title} for url, title in list(links.items())[:100]]


def source_errors(value: object, prefix: str = "") -> dict[str, str]:
    errors: dict[str, str] = {}
    def walk(item: object, path: str) -> None:
        if isinstance(item, dict):
            if isinstance(item.get("error"), str):
                errors[path or "source"] = safe_error(item["error"])
            if isinstance(item.get("source_errors"), dict):
                for key, error in item["source_errors"].items():
                    errors[f"{path}.{key}".strip(".")] = safe_error(error)
            for key, child in item.items():
                if key not in ("error", "source_errors"):
                    walk(child, f"{path}.{key}".strip("."))
        elif isinstance(item, list):
            for n, child in enumerate(item):
                walk(child, f"{path}.{n}".strip("."))
    walk(value, prefix)
    return errors
