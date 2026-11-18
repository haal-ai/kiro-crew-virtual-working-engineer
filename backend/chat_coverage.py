"""App-owned Teams chat attention and source-bound, single-attempt leaving."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

from .contracts import chat_rules_values, identifiers, integer, safe_error
from .teams_coverage import _mentions, _next_page, _recent

GRAPH = "https://graph.microsoft.com/v1.0"
CHAT_LIMIT = 30
MESSAGE_LIMIT = 100
MEMBER_LIMIT = 1_000
LEAVE_REVIEW_MINUTES = 30


def _chat_link(chat_id: str) -> str:
    return "https://teams.microsoft.com/l/chat/" + quote(chat_id, safe="") + "/conversations"


def _chat(item: dict, expected_id: str | None = None) -> dict:
    if not isinstance(item, dict):
        raise ValueError("Microsoft returned invalid chat details")
    chat_id = identifiers([item.get("id")], 1, "chat_id")[0]
    if expected_id is not None and chat_id != expected_id:
        raise ValueError("The chat identity changed; review the chat again")
    return {**item, "webUrl": item.get("webUrl") or _chat_link(chat_id)}


def _pages(client, path: str, params: dict | None, limit: int) -> tuple[list[dict], bool]:
    """Bound every collection and reject continuations to a different endpoint."""
    rows, seen = [], set()
    next_path, next_params = path, params
    while next_path and len(rows) < limit and len(seen) < 50:
        if next_path in seen:
            return rows, True
        seen.add(next_path)
        page = client.request("GET", next_path, params=next_params)
        values = page.get("value") if isinstance(page, dict) else None
        if not isinstance(values, list) or any(not isinstance(item, dict) for item in values):
            raise ValueError("Microsoft returned an invalid chat collection")
        rows.extend(values)
        continuation = page.get("@odata.nextLink")
        if len(rows) >= limit:
            return rows[:limit], bool(continuation) or len(rows) > limit
        next_path = _next_page(continuation, path) if continuation else None
        next_params = None
    return rows, bool(next_path)


def _inventory(client, data: dict) -> dict:
    top = integer(data.get("top", 30), 1, 100, "top")
    page = integer(data.get("page", 1), 1, 20, "page")
    end = top * page
    # Expanded members supply readable chat names, especially for private chats.
    # They can be truncated; never use this display metadata to authorize leaving.
    rows, limited = _pages(client, "me/chats", {
        "$top": 50, "$expand": "members,lastMessagePreview",
        "$orderby": "lastMessagePreview/createdDateTime desc",
    }, end + 1)
    more = len(rows) > end
    result = {"value": [_chat(item) for item in rows[end - top:end]],
              "next_page": page + 1 if more and page < 20 else None}
    if (more and page == 20) or (limited and len(rows) <= end):
        result["_content_notes"] = ["The chat browse limit was reached. Use a known chat link to add an unlisted conversation."]
    return result


def _identity(client) -> str:
    # coverage_client intentionally routes the relative 'me' to the Teams
    # credential. This full Graph URL selects Outlook's chat credential.
    item = client.request("GET", GRAPH + "/me", params={"$select": "id"})
    return identifiers([item.get("id") if isinstance(item, dict) else None], 1, "signed-in chat user")[0]


def _messages(client, chat_id: str, mode: str, user_id: str, since: datetime) -> tuple[list[dict], list[str]]:
    path = f"chats/{client._id(chat_id)}/messages"
    rows, limited = _pages(client, path, {"$top": 50, "$orderby": "lastModifiedDateTime desc"}, MESSAGE_LIMIT)
    messages = []
    for item in rows:
        if _recent(item, since) and (mode == "brief" or _mentions(item, user_id)):
            messages.append({**item, "webUrl": item.get("webUrl") or _chat_link(chat_id)})
    notes = [f"Only the latest {MESSAGE_LIMIT} messages were checked in this chat."] if limited else []
    return messages, notes


def daily_brief(client, data: dict, base_brief) -> dict:
    # The pinned brief reads a small automatic chat sample. Disable that read
    # before applying saved chat choices so explicit exclusions cannot resurface.
    base = {key: value for key, value in data.items() if key != "chat_rules"}
    base.update({"chat_ids": [], "chat_top": 0})
    result = base_brief(base)
    if "teams" not in data.get("sources", ["email", "calendar", "teams"]):
        return result
    rules = chat_rules_values(data.get("chat_rules", []))
    selected = {rule["chat_id"]: rule for rule in rules}
    for chat_id in data.get("chat_ids", []):
        selected.setdefault(chat_id, {"chat_id": chat_id, "mode": "brief", "name": ""})
    notes, errors = [], result.setdefault("source_errors", {})
    # Unselected chats have the same 'Handle in Teams' default shown by the UI.
    # Preserve explicit legacy choices, but never select arbitrary conversations.
    chosen = [rule for rule in selected.values() if rule["mode"] != "off"]
    if len(chosen) > CHAT_LIMIT:
        notes.append(f"All chat attention choices remain saved. Only {CHAT_LIMIT} selected chats were checked in this brief.")
    chosen = chosen[:CHAT_LIMIT]
    user_id = ""
    if any(rule["mode"] == "mentions" for rule in chosen):
        try:
            user_id = _identity(client)
        except Exception as exc:
            errors["chats.mentions"] = "Mentions could not be matched to your chat account: " + safe_error(exc)
    since = datetime.now(timezone.utc) - timedelta(days=data.get("days", 1))
    digests = result.setdefault("teams", {}).setdefault("chats", [])
    for rule in chosen:
        chat_id, mode = rule["chat_id"], rule["mode"]
        digest = {"chat": {"id": chat_id, "topic": rule.get("name", ""), "webUrl": _chat_link(chat_id)}, "coverage_mode": mode}
        try:
            if mode == "mentions" and not user_id:
                raise ValueError("Your chat identity was unavailable; mention-only messages were not included")
            digest["chat"] = rule.get("chat") or _chat(client.request("GET", f"chats/{client._id(chat_id)}"), chat_id)
            messages, chat_notes = _messages(client, chat_id, mode, user_id, since)
            digest["messages"] = messages
            label = digest["chat"].get("topic") or rule.get("name") or chat_id
            notes.extend(f"{label}: {note}" for note in chat_notes)
        except Exception as exc:
            digest["error"] = safe_error(exc)
        digests.append(digest)
    if notes:
        result["_content_notes"] = list(dict.fromkeys(result.get("_content_notes", []) + notes))
    return result


def _own_membership(client, chat_id: str) -> tuple[str, str]:
    user_id = _identity(client)
    members, limited = _pages(client, f"chats/{client._id(chat_id)}/members", None, MEMBER_LIMIT)
    if limited:
        raise ValueError("Chat membership could not be checked completely. Leave this chat directly in Teams")
    own = [item for item in members if isinstance(item.get("userId"), str) and item["userId"].casefold() == user_id.casefold()]
    if len(own) != 1:
        raise ValueError("Your own membership could not be identified uniquely; no chat member was removed")
    membership_id = identifiers([own[0].get("id")], 1, "membership_id")[0]
    return user_id, membership_id


def leave_review(client, data: dict) -> dict:
    if not isinstance(data, dict) or set(data) != {"chat_id"}:
        raise ValueError("Choose one chat to review before leaving")
    chat_id = identifiers([data.get("chat_id")], 1, "chat_id")[0]
    chat = _chat(client.request("GET", f"chats/{client._id(chat_id)}", params={"$expand": "members"}), chat_id)
    if chat.get("chatType") != "group":
        return {"chat": chat, "can_leave": False,
                "reason": "Leaving is supported for group chats. For one-to-one or meeting chats, manage the conversation directly in Teams."}
    user_id, membership_id = _own_membership(client, chat_id)
    expiry = datetime.now(timezone.utc) + timedelta(minutes=LEAVE_REVIEW_MINUTES)
    return {"chat": chat, "can_leave": True, "approved": {
        "chat_id": chat_id, "expected_user_id": user_id,
        "expected_membership_id": membership_id, "expires_at": expiry.isoformat(),
    }}


def leave_values(data: object) -> dict:
    fields = {"chat_id", "expected_user_id", "expected_membership_id", "expires_at"}
    if not isinstance(data, dict) or set(data) != fields:
        raise ValueError("A fresh, reviewed chat leave decision is required")
    result = {key: identifiers([data[key]], 1, key)[0]
              for key in ("chat_id", "expected_user_id", "expected_membership_id")}
    try:
        expiry = datetime.fromisoformat(data["expires_at"].replace("Z", "+00:00"))
        now = datetime.now(timezone.utc)
        if expiry.tzinfo is None or not now < expiry <= now + timedelta(minutes=LEAVE_REVIEW_MINUTES):
            raise ValueError
    except (AttributeError, TypeError, ValueError):
        raise ValueError("This leave review expired. Review the chat again before leaving") from None
    return {**result, "expires_at": expiry.isoformat()}


def _delete_once(client, data: dict, membership_id: str) -> None:
    chat_id = data["chat_id"]
    path = f"chats/{client._id(chat_id)}/members/{client._id(membership_id)}"
    # The pinned request helper retries 401 and 429, including writes. Leaving
    # deliberately uses one HTTP attempt and never retries an uncertain result.
    token = client._token("outlook", "graph", ("ChatMember.ReadWrite",))
    # Sign-in or renewal can take long enough to expire the user's review.
    leave_values(data)
    # Verify the exact write token, since renewal may sign in another account.
    try:
        identity = client.session.request("GET", GRAPH + "/me", params={"$select": "id"},
            headers={"Authorization": "Bearer " + token}, timeout=30, allow_redirects=False)
        current_user = identity.json().get("id") if identity.status_code == 200 else None
    except Exception:
        raise RuntimeError("The account for this chat action could not be verified. No chat member was removed") from None
    if not isinstance(current_user, str) or current_user.casefold() != data["expected_user_id"].casefold():
        raise ValueError("The Microsoft account changed or could not be verified. Review the chat again; no member was removed")
    leave_values(data)
    try:
        response = client.session.request("DELETE", GRAPH + "/" + path,
            headers={"Authorization": "Bearer " + token}, timeout=60, allow_redirects=False)
    except Exception:
        raise RuntimeError("Leaving the chat was not confirmed. Check the chat in Teams before trying again; no automatic retry was made") from None
    if response.status_code == 403:
        raise RuntimeError("Microsoft denied leaving this chat. The current Microsoft sign-in needs ChatMember.ReadWrite permission; no automatic retry was made")
    if response.status_code != 204:
        raise RuntimeError(f"Microsoft returned {response.status_code}; leaving was not confirmed. Check the chat in Teams before trying again; no automatic retry was made")


def apply_leave(client, data: dict) -> dict:
    data = leave_values(data)
    chat_id = data["chat_id"]
    chat = _chat(client.request("GET", f"chats/{client._id(chat_id)}"), chat_id)
    if chat.get("chatType") != "group":
        raise ValueError("Only a reviewed group chat can be left; manage other conversations directly in Teams")
    user_id, membership_id = _own_membership(client, chat_id)
    if user_id.casefold() != data["expected_user_id"].casefold() or membership_id != data["expected_membership_id"]:
        raise ValueError("Your account or chat membership changed. Review this chat again; no member was removed")
    # Recheck expiry after all potentially slow reads, before the single write.
    leave_values(data)
    _delete_once(client, data, membership_id)
    return {"chat_id": chat_id, "status": "left", "left": True,
            "user_id": user_id, "membership_id": membership_id,
            "topic": chat.get("topic", ""), "webUrl": chat["webUrl"]}


def chat_client(base_type):
    """Add chat behavior outside the byte-preserved upstream snapshot."""
    class ChatClient(base_type):
        @staticmethod
        def _route(path, method):
            if path == GRAPH + "/me" and method == "GET":
                return "outlook", "graph", ("User.Read",)
            return base_type._route(path, method)

        def teams_chats(self, data):
            # The pinned daily brief asks for top=0 when its chat sample is
            # disabled. An empty sample must never trigger an inventory read.
            if data.get("top") == 0:
                return []
            return _inventory(self, data)

        def teams_chat(self, data):
            chat_id = identifiers([data.get("chat_id")], 1, "chat_id")[0]
            return _chat(self.request("GET", f"chats/{self._id(chat_id)}", params={"$expand": "members"}), chat_id)

        def chat_leave_review(self, data):
            return leave_review(self, data)

        def daily_brief(self, data):
            return daily_brief(self, data, super().daily_brief)

    return ChatClient
