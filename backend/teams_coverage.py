"""App-owned Teams coverage, applied before source excerpts are produced."""
from __future__ import annotations

import copy
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote, urlsplit

from .contracts import safe_error
from .source_content import SourceLimitError, compact_source

CHANNEL_LIMIT = 30
TEAM_DISCOVERY_LIMIT = 30
DISCOVERY_LIMIT = 100
THREAD_LIMIT = 50
REPLY_LIMIT = 100
CHANNEL_RECORD_LIMIT = 100


def _record_count(messages: list[dict]) -> int:
    return sum(1 + len(message.get("replies", [])) for message in messages)


def _take_messages(messages: list[dict], limit: int) -> list[dict]:
    selected = []
    for message in messages:
        if limit < (2 if message.get("_context_only") else 1):
            continue
        item = dict(message)
        replies = sorted(message.get("replies", []),
                         key=lambda reply: max(str(reply.get("createdDateTime") or ""),
                                               str(reply.get("lastModifiedDateTime") or "")), reverse=True)
        item["replies"] = replies[:max(0, limit - 1)]
        selected.append(item)
        limit -= 1 + len(item["replies"])
    return selected


def compact_brief(value: object, budget: int = 100_000) -> tuple[object, list[str]]:
    """Keep other sources usable when busy Teams identities exceed a brief.

    Collection limits are explicit; the normal compactor still preserves all
    records in the chosen selection. Context-only roots keep a qualifying reply.
    """
    result = copy.deepcopy(value)
    while True:
        try:
            # Reduce channel volume before turning every source into an empty
            # excerpt. Mail and meetings must remain useful in a busy brief.
            return compact_source("daily_brief", result, budget, minimum_text=160)
        except SourceLimitError:
            teams = result.get("teams", {}) if isinstance(result, dict) else {}
            channels = teams.get("channels", []) if isinstance(teams, dict) else []
            chats = teams.get("chats", []) if isinstance(teams, dict) else []
            candidates = [digest for digest in [*channels, *chats] if isinstance(digest, dict) and digest.get("messages")]
            if not candidates:
                return compact_source("daily_brief", result, budget)
            channel = max(candidates, key=lambda item: _record_count(item["messages"]))
            messages = _take_messages(channel["messages"], _record_count(channel["messages"]) // 2)
            is_chat = "chat" in channel
            label = (channel.get("chat", {}).get("topic") or "A selected chat") if is_chat else channel.get("channel", {}).get("displayName") or "A selected channel"
            note = f"{label}: only a selection of recent messages fits in this brief. Open Teams for the remaining messages."
            result["_content_notes"] = list(dict.fromkeys(result.get("_content_notes", []) + [note]))
            if messages:
                channel["messages"] = messages
            else:
                channel.pop("messages", None)
                channel["error"] = ("Chat messages could not fit in this brief. Read this chat separately in Chats." if is_chat
                                    else "Channel messages could not fit in this brief. Read this channel separately in Teams coverage.")


def _recent(message: dict, since: datetime) -> bool:
    if message.get("messageType", "message") != "message" or message.get("deletedDateTime"):
        return False
    for key in ("createdDateTime", "lastModifiedDateTime"):
        try:
            when = datetime.fromisoformat(message.get(key, "").replace("Z", "+00:00"))
            if when.tzinfo is not None and when >= since:
                return True
        except (ValueError, TypeError, AttributeError):
            pass
    return False


def _mentions(message: dict, user_id: str) -> bool:
    mentions = message.get("mentions")
    for mention in mentions if isinstance(mentions, list) else []:
        if not isinstance(mention, dict):
            continue
        mentioned = mention.get("mentioned")
        identity = mentioned.get("user") if isinstance(mentioned, dict) else None
        if isinstance(identity, dict) and str(identity.get("id", "")).casefold() == user_id.casefold():
            return True
    return False


def _next_page(url: str, path: str) -> str:
    """Follow only Graph pagination for the same source endpoint."""
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != "graph.microsoft.com"
            or tuple(map(unquote, parsed.path.split("/"))) != tuple(map(unquote, ("/v1.0/" + path).split("/")))
            or parsed.fragment):
        raise ValueError("Microsoft returned an unexpected pagination link")
    return url


def _pages(client, path: str, params: dict, limit: int, *, first: str | None = None) -> tuple[list[dict], bool]:
    rows, seen = [], set()
    next_path, next_params = _next_page(first, path) if first else path, None if first else params
    while next_path and len(rows) < limit and len(seen) < 10:
        if next_path in seen:
            return rows, True
        seen.add(next_path)
        page = client.request("GET", next_path, params=next_params)
        values = page.get("value")
        if not isinstance(values, list) or any(not isinstance(x, dict) for x in values):
            raise ValueError("Microsoft returned an invalid Teams collection")
        rows.extend(values)
        continuation = page.get("@odata.nextLink")
        if len(rows) >= limit:
            return rows[:limit], bool(continuation) or len(rows) > limit
        next_path = _next_page(continuation, path) if continuation else None
        next_params = None
    return rows, bool(next_path)


def _messages(client, team_id: str, channel_id: str, mode: str, user_id: str,
              since: datetime) -> tuple[list[dict], list[str]]:
    path = f"teams/{client._id(team_id)}/channels/{client._id(channel_id)}/messages"
    roots, limited = _pages(client, path, {"$top": THREAD_LIMIT, "$expand": "replies"}, THREAD_LIMIT)
    notes = [f"Only the latest {THREAD_LIMIT} threads were checked in this channel."] if limited else []
    selected = []
    for root in roots:
        replies = list(root.get("replies") or [])
        if any(not isinstance(reply, dict) for reply in replies):
            raise ValueError("Microsoft returned invalid Teams replies")
        continuation = root.get("replies@odata.nextLink")
        if continuation:
            reply_path = path + f"/{client._id(root['id'])}/replies"
            remaining = max(0, REPLY_LIMIT - len(replies))
            if remaining:
                extra, replies_limited = _pages(client, reply_path, {}, remaining, first=continuation)
                replies.extend(extra)
            else:
                replies_limited = True
            if replies_limited:
                notes.append(f"Only the first {REPLY_LIMIT} replies were checked in a thread.")
        elif len(replies) > REPLY_LIMIT:
            notes.append(f"Only the first {REPLY_LIMIT} replies were checked in a thread.")
        replies = replies[:REPLY_LIMIT]
        qualifies = lambda message: _recent(message, since) and (mode == "brief" or _mentions(message, user_id))
        relevant_replies = [reply for reply in replies if qualifies(reply)]
        if qualifies(root) or relevant_replies:
            item = {key: value for key, value in root.items() if key not in ("replies", "replies@odata.nextLink")}
            item["replies"] = relevant_replies
            if not qualifies(root):
                item["_context_only"] = True
            selected.append(item)
    if _record_count(selected) > CHANNEL_RECORD_LIMIT:
        selected = _take_messages(selected, CHANNEL_RECORD_LIMIT)
        notes.append(f"Only {CHANNEL_RECORD_LIMIT} recent messages, including thread context, were selected in this channel.")
    return selected, list(dict.fromkeys(notes))


def daily_brief(client, data: dict, base_brief) -> dict:
    # Keep the established mail/calendar/chat routes. Channels are collected
    # only after applying saved defaults and overrides; excluded channels are
    # never read to build a brief.
    base = {key: value for key, value in data.items() if key not in ("team_rules", "channel_rules")}
    base["team_ids"] = []
    result = base_brief(base)
    if "teams" not in data.get("sources", ["email", "calendar", "teams"]):
        return result
    team_rules = {rule["team_id"]: rule for rule in data.get("team_rules", [])}
    for team_id in data.get("team_ids", []):
        team_rules.setdefault(team_id, {"team_id": team_id, "name": "", "mode": "brief"})
    overrides = {(rule["team_id"], rule["channel_id"]): rule for rule in data.get("channel_rules", [])}
    selected, errors, notes = {}, result.setdefault("source_errors", {}), []
    discovered_teams, teams_skipped = 0, False
    for team_id, rule in team_rules.items():
        if rule["mode"] == "off":
            continue
        if discovered_teams >= TEAM_DISCOVERY_LIMIT or len(selected) >= CHANNEL_LIMIT:
            teams_skipped = True
            continue
        discovered_teams += 1
        label = rule.get("name") or team_id
        try:
            path = f"teams/{client._id(team_id)}/channels"
            channels, limited = _pages(client, path, {}, DISCOVERY_LIMIT)
            if limited:
                notes.append(f"{label}: only the first {DISCOVERY_LIMIT} channels could be checked.")
            for channel in channels:
                if not channel.get("id"):
                    continue
                key = team_id, channel["id"]
                choice = overrides.get(key, rule)
                if choice["mode"] != "off":
                    selected[key] = (channel, choice["mode"], label)
        except Exception as exc:
            errors[f"teams.{label}"] = safe_error(exc)
    for key, rule in overrides.items():
        if rule["mode"] == "off":
            selected.pop(key, None)
        else:
            channel = selected.get(key, ({"id": rule["channel_id"], "displayName": rule.get("name", "")},))[0]
            label = rule.get("team_name") or team_rules.get(rule["team_id"], {}).get("name") or rule["team_id"]
            selected[key] = channel, rule["mode"], label
    chosen = list(selected.items())[:CHANNEL_LIMIT]
    user_id = ""
    if any(mode == "mentions" for _, (_, mode, _) in chosen):
        try:
            identity = client.request("GET", "me", params={"$select": "id"})
            user_id = identity.get("id", "")
            if not isinstance(user_id, str) or not user_id.strip():
                raise ValueError("Microsoft did not identify the signed-in Teams user")
            user_id = user_id.strip()
        except Exception as exc:
            user_id = ""
            errors["teams.mentions"] = "Mentions could not be matched to your Teams account: " + safe_error(exc)
    digests = result.setdefault("teams", {}).setdefault("channels", [])
    since = datetime.now(timezone.utc) - timedelta(days=data.get("days", 1))
    if len(selected) > CHANNEL_LIMIT:
        notes.append(f"Only {CHANNEL_LIMIT} selected channels were checked. Choose fewer channels for a complete brief.")
    if teams_skipped:
        notes.append("All attention choices remain saved. Some selected teams were outside this brief's reading limit.")
    for (team_id, channel_id), (channel, mode, team_name) in chosen:
        label = team_name + " / " + (channel.get("displayName") or channel_id)
        digest = {"team_id": team_id, "channel": channel, "coverage_mode": mode}
        try:
            if mode == "mentions" and not user_id:
                raise ValueError("Your Teams identity was unavailable; mention-only messages were not included")
            messages, channel_notes = _messages(client, team_id, channel_id, mode, user_id, since)
            digest["messages"] = messages
            notes.extend(f"{label}: {note}" for note in channel_notes)
        except Exception as exc:
            digest["error"] = safe_error(exc)
        digests.append(digest)
    if notes:
        result["_content_notes"] = list(dict.fromkeys(result.get("_content_notes", []) + notes))
    return result


def _inventory(client, path: str, data: dict) -> dict:
    top, page = data.get("top", 30), data.get("page", 1)
    end = top * page
    # Keep native team/channel URLs free of unsupported $top parameters. UI
    # pages are slices of a bounded, Graph-paginated inventory, never raw URLs.
    rows, limited = _pages(client, path, {}, end + 1)
    more = len(rows) > end
    result = {"value": rows[end - top:end], "next_page": page + 1 if more and page < 20 else None}
    if (more and page == 20) or (limited and len(rows) <= end):
        result["_content_notes"] = ["The Teams browse limit was reached. Some entries are not shown."]
    return result


def coverage_client(base_type):
    """Extend the packaged client without changing the pinned source files."""
    class CoverageClient(base_type):
        @staticmethod
        def _route(path, method):
            if path == "me" and method == "GET":
                return "teams", "graph", ("User.Read",)
            return base_type._route(path, method)

        def daily_brief(self, data):
            return daily_brief(self, data, super().daily_brief)

        def teams_list(self, data):
            return _inventory(self, "me/joinedTeams", data)

        def teams_channels(self, data):
            return _inventory(self, f"teams/{self._id(data['team_id'])}/channels", data)

    return CoverageClient
