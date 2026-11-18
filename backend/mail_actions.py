"""Source-bound email choices and explicit, recoverable Outlook actions."""
from __future__ import annotations

import copy

from .contracts import email_preferences_values, identifiers

ACTIONS = {"ignore", "always_ignore", "follow", "unfollow", "unignore", "unignore_sender", "delete", "tag"}


def sender_of(message):
    person = (message.get("from") or {}).get("emailAddress") or {}
    return str(person.get("address") or "").strip().lower()


def source_emails(sources):
    """Only typed mail source records can authorize an action, never prose IDs."""
    result = {}
    for source in sources:
        operation, data = source.get("operation"), source.get("data")
        mails = []
        if operation == "mail_search":
            mails = data if isinstance(data, list) else data.get("value", []) if isinstance(data, dict) else []
        elif operation == "mail_read" and isinstance(data, dict):
            mails = [data]
        elif operation in ("daily_brief", "meeting_prep") and isinstance(data, dict):
            mails = list(data.get("email", []))
            mails += [{**thread.get("latest", {}), "conversationId": thread.get("latest", {}).get("conversationId") or thread.get("conversation_id", "")}
                      for thread in data.get("email_interest", [])]
        elif operation == "email_triage" and isinstance(data, dict):
            mails = [{**thread.get("latest", {}), "conversationId": thread.get("latest", {}).get("conversationId") or thread.get("conversation_id", "")}
                     for thread in data.get("active_threads", [])]
            mails += [mail for sender in data.get("sender_suggestions", []) for mail in sender.get("messages", [])]
        for mail in mails:
            if isinstance(mail, dict) and isinstance(mail.get("id"), str) and mail["id"]:
                result[mail["id"]] = {**result.get(mail["id"], {}), **{key: value for key, value in mail.items() if value is not None and value != ""}}
    return result


def action_values(payload):
    if not isinstance(payload, dict) or set(payload) - {"run_id", "message_id", "action", "tag", "confirm"}:
        raise ValueError("Invalid email action")
    action = payload.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("Unknown email action")
    message_id = identifiers([payload.get("message_id")], 1, "message_id")[0]
    tag = payload.get("tag", "")
    if action == "tag":
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > 80 or any(ord(c) < 32 for c in tag):
            raise ValueError("Use a category name with 1 to 80 characters")
        tag = tag.strip()
    elif tag:
        raise ValueError("Only Tag accepts a category name")
    if action == "delete" and payload.get("confirm") is not True:
        raise ValueError("Confirm moving this email to Deleted Items")
    return {"action": action, "message_id": message_id, "tag": tag}


def change_preferences(current, action, message):
    prefs = email_preferences_values(copy.deepcopy(current))
    message_id, sender = message["id"], sender_of(message)
    conversation = message.get("conversationId") or message.get("conversation_id")
    if action == "ignore":
        prefs["ignored_messages"] = list(dict.fromkeys(prefs["ignored_messages"] + [message_id]))
    elif action == "unignore":
        prefs["ignored_messages"] = [item for item in prefs["ignored_messages"] if item != message_id]
    elif action == "always_ignore":
        if not sender:
            raise ValueError("Refresh the brief to identify this email's sender")
        prefs["ignored_senders"] = list(dict.fromkeys(prefs["ignored_senders"] + [sender]))
        prefs["followed_threads"] = [item for item in prefs["followed_threads"] if item["conversation_id"] != conversation]
    elif action == "unignore_sender":
        prefs["ignored_senders"] = [item for item in prefs["ignored_senders"] if item != sender]
    elif action in ("follow", "unfollow"):
        if not conversation:
            raise ValueError("Refresh the brief to identify this conversation")
        prefs["followed_threads"] = [item for item in prefs["followed_threads"] if item["conversation_id"] != conversation]
        if action == "follow":
            prefs["ignored_messages"] = [item for item in prefs["ignored_messages"] if item != message_id]
            prefs["followed_threads"].append({"conversation_id": conversation, "message_id": message_id,
                "subject": str(message.get("subject") or "Email conversation")[:160], "sender": sender})
    return email_preferences_values(prefs)


def visible_email(message, preferences):
    if message.get("id") in preferences.get("ignored_messages", []):
        return False
    conversation = message.get("conversationId") or message.get("conversation_id")
    if any(item["conversation_id"] == conversation for item in preferences.get("followed_threads", [])):
        return True
    return sender_of(message) not in preferences.get("ignored_senders", [])


def filter_mail_sources(operation, value, preferences):
    """Remove ignored mail before excerpts, links or assistant input are built."""
    result = copy.deepcopy(value)
    if not isinstance(result, dict):
        if operation == "mail_search" and isinstance(result, list):
            return [mail for mail in result if visible_email(mail, preferences)]
        return result
    if operation == "mail_search" and isinstance(result.get("value"), list):
        result["value"] = [mail for mail in result["value"] if visible_email(mail, preferences)]
    elif operation == "mail_read":
        return result if visible_email(result, preferences) else {}
    if operation in ("daily_brief", "meeting_prep"):
        result["email"] = [mail for mail in result.get("email", []) if visible_email(mail, preferences)]
    key = "active_threads" if operation == "email_triage" else "email_interest"
    if key in result:
        result[key] = [thread for thread in result[key] if visible_email(thread.get("latest", {}), preferences)]
    if operation == "email_triage":
        shown = []
        for sender in result.get("sender_suggestions", []):
            if sender.get("sender") in preferences.get("ignored_senders", []):
                continue
            sender["messages"] = [mail for mail in sender.get("messages", []) if visible_email(mail, preferences)]
            shown.append(sender)
        result["sender_suggestions"] = shown
    return result


def remote_values(data):
    if not isinstance(data, dict) or set(data) != {"action", "message_id", "tag", "expected_sender", "conversation_id", "confirm"}:
        raise ValueError("Invalid approved mail action")
    if data["action"] not in ("delete", "tag") or data["confirm"] is not True:
        raise ValueError("Only an explicitly selected mail action can change Outlook")
    clean = action_values({key: data[key] for key in ("action", "message_id", "tag", "confirm")})
    for key in ("expected_sender", "conversation_id"):
        if not isinstance(data[key], str) or len(data[key]) > 512 or "\x00" in data[key]:
            raise ValueError("Invalid source email identity")
    return {**clean, "expected_sender": data["expected_sender"], "conversation_id": data["conversation_id"], "confirm": True}


def apply_remote(client, data):
    data = remote_values(data)
    path = f"me/messages/{client._id(data['message_id'])}"
    item = client.request("GET", path, params={"$select": "id,subject,from,conversationId,categories,ParentFolderId,IsDraft"})
    if item.get("isDraft"):
        raise ValueError("This action is for received email, not a draft")
    if ((data["expected_sender"] and sender_of(item) != data["expected_sender"])
            or (data["conversation_id"] and item.get("conversationId") != data["conversation_id"])):
        raise ValueError("The email identity changed. Review it again before applying an action")
    receipt = {"action": data["action"], "message_id": data["message_id"], "subject": item.get("subject", ""),
               "sender": sender_of(item), "conversation_id": item.get("conversationId", "")}
    if data["action"] == "delete":
        folder = client.request("GET", "me/mailFolders/deleteditems", params={"$select": "id"})
        if not folder.get("id"):
            raise ValueError("Deleted Items is unavailable; no email was moved")
        if item.get("parentFolderId") == folder["id"]:
            return {**receipt, "status": "already_deleted", "new_message_id": data["message_id"]}
        moved = client.mail_move({"message_id": data["message_id"], "destination_id": folder["id"], "confirm": True})
        return {**receipt, "status": "deleted", "destination": "Deleted Items", "new_message_id": moved["id"]}
    categories = item.get("categories") or []
    if not isinstance(categories, list) or any(not isinstance(value, str) for value in categories):
        raise ValueError("Outlook returned invalid categories; nothing was changed")
    if data["tag"].casefold() not in {value.casefold() for value in categories}:
        if len(categories) >= 50:
            raise ValueError("This email already has 50 categories; remove one in Outlook before adding another")
        categories = [*categories, data["tag"]]
        client.request("PATCH", path, json_body={"categories": categories})
    return {**receipt, "status": "tagged", "tag": data["tag"], "categories": categories}
