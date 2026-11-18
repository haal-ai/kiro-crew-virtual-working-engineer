"""User-scoped Microsoft 365 workflow client and JSON CLI for VWE agents.

Microsoft access uses service-specific Graph and Outlook REST credentials held
by HAAL Platform; one Graph token is not assumed to cover every service.
This module intentionally leaves natural-language interpretation and synthesis
to the calling agent, and requires explicit confirmation for every write action.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parents[4]
PLATFORM_SRC = Path(os.environ.get("HAAL_PLATFORM_SRC", str(ROOT.parent / "haal-platform" / "src")))
if str(ROOT) in sys.path:
    sys.path.remove(str(ROOT))
sys.path.insert(0, str(ROOT))
if PLATFORM_SRC.exists() and str(PLATFORM_SRC) not in sys.path:
    sys.path.insert(0, str(PLATFORM_SRC))
from lib.auth_manager import auth_manager


GRAPH = "https://graph.microsoft.com/v1.0"
GRAPH_BETA = "https://graph.microsoft.com/beta"
OUTLOOK = "https://outlook.office.com/api/v2.0"
DEFAULT_SELECT = (
    "id,subject,from,toRecipients,ccRecipients,receivedDateTime,sentDateTime,"
    "importance,isRead,hasAttachments,bodyPreview,webLink,conversationId,"
    "flag,categories"
)


class GraphError(RuntimeError):
    """A Graph request failed; the message includes status and safe response text."""


class M365Workflows:
    """Paginated Graph/Outlook workflow adapter using centralized resource auth."""

    def __init__(self, auth: Any = None, session: requests.Session | None = None):
        self.auth = auth or auth_manager
        self.session = session or requests.Session()
        self.session.headers.update({"Accept": "application/json"})

    def _token(self, service="outlook", domain="graph", required_scopes=()) -> str:
        if hasattr(self.auth, "get_token"):
            try:
                token = self.auth.get_token(service, key=domain, required_scopes=required_scopes)
                if token:
                    return token
            except TypeError:
                pass
        if hasattr(self.auth, "get_tokens"):
            # The legacy facade's get_token(key=...) can fall back to an
            # arbitrary audience. Require the Graph key explicitly instead.
            token = self.auth.get_tokens(service).get(domain)
            if not token:
                raise RuntimeError(f"No {domain.capitalize()}-audience token available from HAAL Platform")
            return token
        try:
            token = self.auth.get_token(service, key=domain)
        except TypeError:
            token = self.auth.get_token(service, domain=domain, required_scopes=required_scopes)
        if not token:
            raise RuntimeError("No Graph-audience token available from HAAL Platform")
        return token

    @staticmethod
    def _outlook_json(value, *, to_wire=False):
        if isinstance(value, list):
            return [M365Workflows._outlook_json(x, to_wire=to_wire) for x in value]
        if not isinstance(value, dict):
            return value
        result = {}
        for key, item in value.items():
            converted = key if key.startswith("@") else (key[:1].upper() if to_wire else key[:1].lower()) + key[1:]
            result[converted] = M365Workflows._outlook_json(item, to_wire=to_wire)
        if not to_wire and result.get("onlineMeetingUrl"):
            result.setdefault("onlineMeeting", {"joinUrl": result["onlineMeetingUrl"]})
        return result

    @staticmethod
    def _route(path, method):
        """Pick a resource and client credential appropriate to the endpoint."""
        if path.startswith(OUTLOOK + "/"):
            return "outlook", "outlook", ()
        relative = path.split("graph.microsoft.com/", 1)[-1]
        relative = re.sub(r"^(v1\.0/|beta/)", "", relative.lstrip("/"))
        if re.match(r"^(me|users/[^/]+)/(messages|mailFolders|contacts|contactFolders|events|calendarView)(/|$)", relative):
            if path.startswith("https://graph.microsoft.com/"):
                if "/contacts" in relative or "/contactFolders" in relative:
                    scope = "Contacts.Read" if method == "GET" else "Contacts.ReadWrite"
                elif "/events" in relative or "/calendarView" in relative:
                    scope = "Calendars.Read" if method == "GET" else "Calendars.ReadWrite"
                else:
                    scope = "Mail.Send" if relative.endswith("/send") else "Mail.Read" if method == "GET" else "Mail.ReadWrite"
                return "teams", "graph", (scope,)
            return "outlook", "outlook", ()
        if relative.startswith("sites/") or relative.startswith("sites?"):
            return "teams", "graph", ("Sites.Read.All" if method == "GET" else "Sites.ReadWrite.All",)
        if relative.startswith("planner/") or "/planner/" in relative or relative.startswith("me/todo/"):
            return "teams", "graph", ("Tasks.Read" if method == "GET" else "Tasks.ReadWrite",)
        if relative.startswith("teams/") or relative.startswith("me/joinedTeams"):
            scopes = ("ChannelMessage.Read.All",) if method == "GET" and "/messages" in relative else ()
            return "teams", "graph", scopes
        if relative.startswith("me/calendar/getSchedule"):
            return "teams", "graph", ("Calendars.Read",)
        if method == "POST" and re.match(r"^chats/[^/]+/messages", relative):
            return "teams", "graph", ("ChatMessage.Send",)
        # One Outlook's Graph credential covers chats/files/meeting metadata;
        # Teams-issued Graph credentials have different scopes.
        return "outlook", "graph", ()

    def auth_diagnostics(self, _data: dict) -> dict:
        """Show token audience, expiry and granted claims without revealing token data."""
        service = _data.get("service", "outlook")
        tokens = self.auth.get_tokens(service)
        token = tokens.get("graph") if isinstance(tokens, dict) else None
        if not token or token.count(".") < 2:
            return {"available": bool(token), "format": "opaque", "token": "redacted",
                    "message": "Could not inspect claims; the token itself was not returned."}
        try:
            segment = token.split(".")[1]
            payload = json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))
            profiles = {}
            for key, value in tokens.items():
                try:
                    part = value.split(".")[1]
                    claims = json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
                    profiles[key] = {"audience": claims.get("aud"), "client_id": claims.get("appid") or claims.get("azp"),
                                     "scopes": sorted(set((claims.get("scp") or "").split())), "expires_at": claims.get("exp")}
                except Exception:
                    profiles[key] = {"format": "opaque", "token": "redacted"}
            return {"available": True, "audience": payload.get("aud"), "scopes": sorted(set((payload.get("scp") or "").split())),
                    "roles": sorted(payload.get("roles") or []), "expires_at": payload.get("exp"),
                    "service": service, "credentials": profiles,
                    "token": "redacted", "note": "Claims are decoded locally for diagnostics, not cryptographically verified."}
        except Exception:
            return {"available": bool(token), "format": "unrecognized", "token": "redacted",
                    "message": "Could not inspect claims; the token itself was not returned."}

    def request(self, method: str, path: str, *, params: dict | None = None,
                json_body: Any = None, content: bytes | None = None,
                content_type: str | None = None) -> Any:
        service, domain, scopes = self._route(path, method.upper())
        if path.startswith("http") and not (path.startswith("https://graph.microsoft.com/") or path.startswith(OUTLOOK + "/")):
            raise ValueError("Only Microsoft Graph and Outlook REST URLs are allowed")
        if path.startswith("https://graph.microsoft.com/") or path.startswith(OUTLOOK + "/"):
            url = path
        elif path.startswith("beta/"):
            url = f"{GRAPH_BETA}/{path[5:]}"
        else:
            url = f"{OUTLOOK if domain == 'outlook' else GRAPH}/{path.lstrip('/')}"
        if domain == "outlook":
            params = dict(params or {})
            for key in ("$select", "$orderby", "$filter"):
                if key in params:
                    text = re.sub(r"\bonlineMeeting\b", "onlineMeetingUrl", str(params[key]))
                    # Translate field identifiers only, preserving quoted filter
                    # values and operators. Outlook REST uses UpperCamelCase.
                    identifiers = set(DEFAULT_SELECT.split(",")) | {"start", "end", "organizer", "attendees", "location", "isAllDay", "isCancelled", "showAs", "onlineMeetingUrl", "displayName", "emailAddress", "address", "dateTime"}
                    params[key] = re.sub(r"'[^']*(?:''[^']*)*'|\b[A-Za-z][A-Za-z0-9]*\b", lambda match: match.group(0)[:1].upper() + match.group(0)[1:] if match.group(0) in identifiers else match.group(0), text)
            params.pop("$includeHiddenFolders", None)
            json_body = self._outlook_json(json_body, to_wire=True)
        headers = {"Authorization": f"Bearer {self._token(service, domain, scopes)}"}
        if domain == "graph" and params and "$search" in params:
            headers["ConsistencyLevel"] = "eventual"
        if content_type:
            headers["Content-Type"] = content_type
        response = self.session.request(
            method, url, params=params, json=json_body, data=content,
            headers=headers, timeout=60,
        )
        if response.status_code == 401:
            self.auth.invalidate(service)
            headers["Authorization"] = f"Bearer {self._token(service, domain, scopes)}"
            response = self.session.request(
                method, url, params=params, json=json_body, data=content,
                headers=headers, timeout=60,
            )
        # Graph throttling is different from missing permissions. Honor short
        # server delays; leave long waits to the agent instead of blocking it.
        for attempt in range(2):
            if response.status_code != 429:
                break
            retry_after = response.headers.get("Retry-After", "5")
            try:
                delay = max(1, int(retry_after))
            except ValueError:
                delay = 5 * (attempt + 1)
            if delay > 30:
                raise GraphError(f"Graph rate limited this request; retry after {retry_after} seconds")
            time.sleep(delay)
            response = self.session.request(
                method, url, params=params, json=json_body, data=content,
                headers=headers, timeout=60,
            )
        if not response.ok:
            detail = (response.text or "")[:1000]
            raise GraphError(f"Graph {method} {response.url} returned {response.status_code}: {detail}")
        if response.status_code == 204 or not response.content:
            return {"status": response.status_code}
        try:
            value = response.json()
            return self._outlook_json(value) if domain == "outlook" else value
        except ValueError:
            return {"status": response.status_code, "text": response.text,
                    "content_type": response.headers.get("Content-Type", "")}

    def pages(self, path: str, params: dict | None = None, limit: int = 100) -> list[dict]:
        results: list[dict] = []
        next_path: str | None = path
        next_params = params
        while next_path and len(results) < limit:
            page = self.request("GET", next_path, params=next_params)
            results.extend(page.get("value", []))
            next_path = page.get("@odata.nextLink")
            next_params = None
        return results[:limit]

    @staticmethod
    def _id(value: str) -> str:
        return quote(value, safe="")

    @staticmethod
    def _require_confirm(data: dict, action: str) -> None:
        if data.get("confirm") is not True:
            raise ValueError(f"{action} requires input field confirm=true after user approval")

    # Mail
    def mail_search(self, data: dict) -> list[dict]:
        top = max(1, min(int(data.get("top", 25)), 100))
        params: dict[str, Any] = {
            "$top": top,
            "$select": data.get("select", DEFAULT_SELECT),
            "$orderby": data.get("orderby", "receivedDateTime desc"),
        }
        if data.get("query"):
            params["$search"] = f'"{data["query"]}"'
            # Mail search has its own ordering and does not support $orderby.
            params.pop("$orderby", None)
        elif data.get("filter"):
            params["$filter"] = data["filter"]
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        if data.get("folder_id"):
            path = f"{mailbox}/mailFolders/{self._id(data['folder_id'])}/messages"
        else:
            path = f"{mailbox}/messages"
        return self.pages(path, params, limit=top)

    def mail_read(self, data: dict) -> dict:
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.request("GET", f"{mailbox}/messages/{self._id(data['message_id'])}")

    def mail_create_draft(self, data: dict) -> dict:
        body = {"subject": data.get("subject", ""),
                "body": {"contentType": data.get("content_type", "Text"), "content": data.get("body", "")},
                "toRecipients": [{"emailAddress": {"address": x}} for x in data.get("to_recipients", [])],
                "ccRecipients": [{"emailAddress": {"address": x}} for x in data.get("cc_recipients", [])]}
        return self.request("POST", "me/messages", json_body=body)

    def mail_folders(self, data: dict) -> list[dict]:
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        top = min(int(data.get("top", 100)), 100)
        params = {"$top": top, "$includeHiddenFolders": str(bool(data.get("include_hidden", False))).lower()}
        return self.pages(f"{mailbox}/mailFolders", params, limit=top)

    def mail_attachments(self, data: dict) -> list[dict]:
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.pages(f"{mailbox}/messages/{self._id(data['message_id'])}/attachments", {"$top": 100}, limit=100)

    def mail_attachment_content(self, data: dict) -> dict:
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        item = self.request("GET", f"{mailbox}/messages/{self._id(data['message_id'])}/attachments/{self._id(data['attachment_id'])}")
        return {"name": item.get("name"), "content_type": item.get("contentType"),
                "size": item.get("size"), "content_base64": item.get("contentBytes", "")}

    def mail_reply_draft(self, data: dict) -> dict:
        action = "createReplyAll" if data.get("reply_all") else "createReply"
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        draft = self.request("POST", f"{mailbox}/messages/{self._id(data['message_id'])}/{action}")
        quoted = draft.get("body", {}).get("content", "")
        body_html = f"<p>{html.escape(data['body']).replace(chr(10), '<br>')}</p>"
        if quoted:
            body_html += f"<br><br>{quoted}"
        patch: dict[str, Any] = {"body": {"contentType": "HTML", "content": body_html}}
        if "toRecipients" in data:
            patch["toRecipients"] = [{"emailAddress": {"address": x}} for x in data["toRecipients"]]
        if "ccRecipients" in data:
            patch["ccRecipients"] = [{"emailAddress": {"address": x}} for x in data["ccRecipients"]]
        return self.request("PATCH", f"{mailbox}/messages/{self._id(draft['id'])}", json_body=patch)

    def mail_forward_draft(self, data: dict) -> dict:
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        draft = self.request("POST", f"{mailbox}/messages/{self._id(data['message_id'])}/createForward")
        quoted = draft.get("body", {}).get("content", "")
        body_html = f"<p>{html.escape(data.get('body', '')).replace(chr(10), '<br>')}</p>"
        if quoted:
            body_html += f"<br><br>{quoted}"
        patch = {"body": {"contentType": "Text", "content": data.get("body", "")},
                 "toRecipients": [{"emailAddress": {"address": x}} for x in data["to_recipients"]]}
        patch["body"] = {"contentType": "HTML", "content": body_html}
        return self.request("PATCH", f"{mailbox}/messages/{self._id(draft['id'])}", json_body=patch)

    def mail_send_draft(self, data: dict) -> dict:
        self._require_confirm(data, "Sending email")
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.request("POST", f"{mailbox}/messages/{self._id(data['draft_id'])}/send")

    def mail_set_read(self, data: dict) -> dict:
        self._require_confirm(data, "Changing email read state")
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.request("PATCH", f"{mailbox}/messages/{self._id(data['message_id'])}",
                            json_body={"isRead": bool(data["is_read"])})

    def mail_move(self, data: dict) -> dict:
        self._require_confirm(data, "Moving email")
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.request("POST", f"{mailbox}/messages/{self._id(data['message_id'])}/move",
                            json_body={"destinationId": data["destination_id"]})

    def mail_task(self, data: dict) -> dict:
        self._require_confirm(data, "Creating a follow-up task")
        return self.request("POST", "me/todo/lists", json_body={"displayName": data["list_name"]}) if data.get("create_list") else self.request(
            "POST", f"me/todo/lists/{self._id(data['list_id'])}/tasks",
            json_body={"title": data["title"], "body": {"content": data.get("body", ""), "contentType": "text"},
                       **({"dueDateTime": data["dueDateTime"]} if data.get("dueDateTime") else {})},
        )

    # Calendar
    def calendar_search(self, data: dict) -> list[dict]:
        start, end = data["start"], data["end"]
        top = max(1, min(int(data.get("top", 50)), 1000))
        params = {"startDateTime": start, "endDateTime": end,
                  "$select": data.get("select", "id,subject,start,end,organizer,attendees,location,isAllDay,isCancelled,showAs,bodyPreview,onlineMeeting,webLink"),
                  "$orderby": "start/dateTime", "$top": min(top, 100)}
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.pages(f"{mailbox}/calendarView", params, limit=top)

    def calendar_read(self, data: dict) -> dict:
        mailbox = f"users/{self._id(data['mailbox'])}" if data.get("mailbox") else "me"
        return self.request("GET", f"{mailbox}/events/{self._id(data['event_id'])}")

    def calendar_availability(self, data: dict) -> dict:
        body = {"schedules": data["schedules"], "startTime": data["start_time"],
                "endTime": data["end_time"], "availabilityViewInterval": int(data.get("interval", 30))}
        return self.request("POST", "me/calendar/getSchedule", json_body=body)

    def calendar_create(self, data: dict) -> dict:
        self._require_confirm(data, "Creating calendar event")
        body = {k: data[k] for k in ("subject", "body", "start", "end", "location", "attendees", "isAllDay", "transactionId") if k in data}
        return self.request("POST", "me/events", json_body=body)

    def calendar_update(self, data: dict) -> dict:
        self._require_confirm(data, "Updating calendar event")
        body = {k: v for k, v in data.items() if k not in {"event_id", "confirm"}}
        return self.request("PATCH", f"me/events/{self._id(data['event_id'])}", json_body=body)

    def calendar_delete(self, data: dict) -> dict:
        self._require_confirm(data, "Deleting calendar event")
        return self.request("DELETE", f"me/events/{self._id(data['event_id'])}")

    def calendar_respond(self, data: dict) -> dict:
        self._require_confirm(data, "Responding to invitation")
        action = {"accept": "accept", "tentative": "tentativelyAccept", "decline": "decline"}.get(data["response"])
        if not action:
            raise ValueError("response must be accept, tentative, or decline")
        body = {"sendResponse": bool(data.get("send_response", True))}
        if data.get("comment"):
            body["comment"] = data["comment"]
        return self.request("POST", f"me/events/{self._id(data['event_id'])}/{action}", json_body=body)

    # People / contacts
    def contacts_list(self, data: dict) -> list[dict]:
        return self.pages("me/contacts", {"$top": min(int(data.get("top", 50)), 100), "$search": f'"{data["query"]}"'} if data.get("query") else {"$top": min(int(data.get("top", 50)), 100)}, limit=int(data.get("top", 50)))

    def contact_read(self, data: dict) -> dict:
        return self.request("GET", f"me/contacts/{self._id(data['contact_id'])}")

    def directory_people_search(self, data: dict) -> list[dict]:
        prefix = data["query"].replace("'", "''")
        top = min(int(data.get("top", 25)), 100)
        return self.pages("users", {"$filter": f"startsWith(displayName,'{prefix}') or startsWith(mail,'{prefix}')",
                                     "$select": "id,displayName,mail,userPrincipalName,jobTitle,department", "$top": top}, limit=top)

    def contact_folders(self, _data: dict) -> list[dict]:
        return self.pages("me/contactFolders", {"$top": 100})

    def contact_folder_write(self, data: dict) -> dict:
        self._require_confirm(data, "Writing contact folder")
        if data.get("folder_id"):
            return self.request("PATCH", f"me/contactFolders/{self._id(data['folder_id'])}", json_body={"displayName": data["display_name"]})
        return self.request("POST", "me/contactFolders", json_body={"displayName": data["display_name"]})

    def contact_folder_delete(self, data: dict) -> dict:
        self._require_confirm(data, "Deleting contact folder")
        return self.request("DELETE", f"me/contactFolders/{self._id(data['folder_id'])}")

    def contact_create(self, data: dict) -> dict:
        self._require_confirm(data, "Creating contact")
        return self.request("POST", "me/contacts", json_body={k: v for k, v in data.items() if k != "confirm"})

    def contact_update(self, data: dict) -> dict:
        self._require_confirm(data, "Updating contact")
        return self.request("PATCH", f"me/contacts/{self._id(data['contact_id'])}", json_body={k: v for k, v in data.items() if k not in {"contact_id", "confirm"}})

    def contact_delete(self, data: dict) -> dict:
        self._require_confirm(data, "Deleting contact")
        return self.request("DELETE", f"me/contacts/{self._id(data['contact_id'])}")

    # Teams
    def teams_chats(self, data: dict) -> list[dict]:
        return self.pages("me/chats", {"$top": min(int(data.get("top", 50)), 50), "$expand": "members,lastMessagePreview"}, limit=int(data.get("top", 50)))

    def teams_chat_messages(self, data: dict) -> list[dict]:
        top = min(int(data.get("top", 50)), 50)
        return self.pages(f"me/chats/{self._id(data['chat_id'])}/messages", {"$top": top, "$orderby": "createdDateTime desc"}, limit=top)

    def teams_create_chat(self, data: dict) -> dict:
        self._require_confirm(data, "Creating Teams chat")
        body = {"chatType": data.get("chat_type", "group"), "members": data["members"]}
        if data.get("topic"):
            body["topic"] = data["topic"]
        return self.request("POST", "chats", json_body=body)

    def teams_send_chat(self, data: dict) -> dict:
        self._require_confirm(data, "Sending Teams message")
        return self.request("POST", f"chats/{self._id(data['chat_id'])}/messages", json_body={"body": {"contentType": "text", "content": data["body"]}})

    def teams_reply_chat(self, data: dict) -> dict:
        self._require_confirm(data, "Replying in Teams chat")
        return self.request("POST", f"chats/{self._id(data['chat_id'])}/messages/{self._id(data['message_id'])}/replies", json_body={"body": {"contentType": "text", "content": data["body"]}})

    def teams_list(self, data: dict) -> list[dict]:
        # joinedTeams rejects OData $top; cap the collected results locally.
        return self.pages("me/joinedTeams", limit=int(data.get("top", 100)))

    def teams_channels(self, data: dict) -> list[dict]:
        return self.pages(f"teams/{self._id(data['team_id'])}/channels", limit=int(data.get("top", 100)))

    def teams_create_channel(self, data: dict) -> dict:
        self._require_confirm(data, "Creating Teams channel")
        body = {"displayName": data["display_name"], "description": data.get("description", ""),
                "membershipType": data.get("membership_type", "standard")}
        if data.get("members"):
            body["members"] = data["members"]
        return self.request("POST", f"teams/{self._id(data['team_id'])}/channels", json_body=body)

    def teams_channel_messages(self, data: dict) -> list[dict]:
        path = f"teams/{self._id(data['team_id'])}/channels/{self._id(data['channel_id'])}/messages"
        top = min(int(data.get("top", 50)), 50)
        return self.pages(path, {"$top": top, "$expand": "replies"}, limit=top)

    def teams_send_channel(self, data: dict) -> dict:
        self._require_confirm(data, "Sending Teams channel message")
        path = f"teams/{self._id(data['team_id'])}/channels/{self._id(data['channel_id'])}/messages"
        return self.request("POST", path, json_body={"body": {"contentType": "html", "content": data["body"]}})

    def teams_reply_channel(self, data: dict) -> dict:
        self._require_confirm(data, "Replying in Teams channel")
        path = f"teams/{self._id(data['team_id'])}/channels/{self._id(data['channel_id'])}/messages/{self._id(data['message_id'])}/replies"
        return self.request("POST", path, json_body={"body": {"contentType": "html", "content": data["body"]}})

    def teams_meeting_transcripts(self, data: dict) -> list[dict]:
        path = f"beta/users/{self._id(data['organizer_id'])}/onlineMeetings/{self._id(data['meeting_id'])}/transcripts"
        if data.get("transcript_id"):
            item = self.request("GET", f"{path}/{self._id(data['transcript_id'])}/content")
            return [item]
        return self.pages(path, {"$top": min(int(data.get("top", 20)), 100)}, limit=int(data.get("top", 20)))

    # Planner
    def planner_plans(self, data: dict) -> list[dict]:
        return self.pages(f"groups/{self._id(data['group_id'])}/planner/plans", {"$top": 100}, limit=100)

    def planner_tasks(self, data: dict) -> list[dict]:
        path = f"planner/plans/{self._id(data['plan_id'])}/tasks" if data.get("plan_id") else f"planner/buckets/{self._id(data['bucket_id'])}/tasks"
        return self.pages(path, {"$top": 100}, limit=100)

    def planner_task_details(self, data: dict) -> dict:
        return self.request("GET", f"planner/tasks/{self._id(data['task_id'])}/details")

    def planner_create_task(self, data: dict) -> dict:
        self._require_confirm(data, "Creating Planner task")
        body = {k: data[k] for k in ("planId", "bucketId", "title", "assignments", "dueDateTime", "startDateTime", "priority") if k in data}
        return self.request("POST", "planner/tasks", json_body=body)

    def planner_update_task(self, data: dict) -> dict:
        self._require_confirm(data, "Updating Planner task")
        task_id = self._id(data["task_id"])
        current = self.request("GET", f"planner/tasks/{task_id}")
        body = {k: v for k, v in data.items() if k not in {"task_id", "confirm", "etag"}}
        self.session.headers["If-Match"] = data.get("etag", current.get("@odata.etag", "*"))
        try:
            return self.request("PATCH", f"planner/tasks/{task_id}", json_body=body)
        finally:
            self.session.headers.pop("If-Match", None)

    def planner_delete_task(self, data: dict) -> dict:
        self._require_confirm(data, "Deleting Planner task")
        task = self.request("GET", f"planner/tasks/{self._id(data['task_id'])}")
        self.session.headers["If-Match"] = data.get("etag", task.get("@odata.etag", "*"))
        try:
            return self.request("DELETE", f"planner/tasks/{self._id(data['task_id'])}")
        finally:
            self.session.headers.pop("If-Match", None)

    # SharePoint and OneDrive
    def sharepoint_search(self, data: dict) -> dict:
        query = quote(data["query"], safe="")
        if data.get("kind") == "sites":
            top = min(int(data.get("top", 50)), 100)
            return {"value": self.pages(f"sites?search={query}", {"$top": top}, limit=top)}
        return {"value": self.onedrive_search(data)}

    def sharepoint_drive_search(self, data: dict) -> list[dict]:
        query = quote(data["query"], safe="")
        top = min(int(data.get("top", 50)), 200)
        return self.pages(f"drives/{self._id(data['drive_id'])}/root/search(q='{query}')", {"$top": top}, limit=top)

    def onedrive_search(self, data: dict) -> list[dict]:
        query = quote(data["query"], safe="")
        top = min(int(data.get("top", 50)), 200)
        return self.pages(f"me/drive/root/search(q='{query}')", {"$top": top}, limit=top)

    def sharepoint_file(self, data: dict) -> dict:
        return self.request("GET", f"drives/{self._id(data['drive_id'])}/items/{self._id(data['item_id'])}", params={"$expand": "thumbnails,permissions"} if data.get("include_permissions") else None)

    def sharepoint_children(self, data: dict) -> list[dict]:
        path = f"drives/{self._id(data['drive_id'])}/items/{self._id(data['item_id'])}/children" if data.get("item_id") else f"drives/{self._id(data['drive_id'])}/root/children"
        top = min(int(data.get("top", 100)), 200)
        return self.pages(path, {"$top": min(top, 100)}, limit=top)

    def sharepoint_permissions(self, data: dict) -> list[dict]:
        path = f"drives/{self._id(data['drive_id'])}/items/{self._id(data['item_id'])}/permissions"
        return self.pages(path, {"$top": 100}, limit=100)

    def sharepoint_revoke_link(self, data: dict) -> dict:
        self._require_confirm(data, "Revoking sharing permission")
        path = f"drives/{self._id(data['drive_id'])}/items/{self._id(data['item_id'])}/permissions/{self._id(data['permission_id'])}"
        return self.request("DELETE", path)

    def sharepoint_file_content(self, data: dict) -> dict:
        meta = self.sharepoint_file(data)
        url = f"{GRAPH}/drives/{self._id(data['drive_id'])}/items/{self._id(data['item_id'])}/content"
        try:
            response = self.session.get(url, headers={"Authorization": f"Bearer {self._token()}"}, allow_redirects=True, timeout=120)
        except requests.RequestException as exc:
            # Redirect URLs can contain temporary download credentials. Never
            # expose those URLs through a requests exception message.
            raise GraphError(f"File download failed ({type(exc).__name__}); check network and trusted certificates") from None
        if response.status_code == 401:
            self.auth.invalidate("outlook")
            try:
                response = self.session.get(url, headers={"Authorization": f"Bearer {self._token()}"}, allow_redirects=True, timeout=120)
            except requests.RequestException as exc:
                raise GraphError(f"File download failed ({type(exc).__name__}); check network and trusted certificates") from None
        if not response.ok:
            raise GraphError(f"Graph file content returned {response.status_code}: {response.text[:1000]}")
        return {"name": meta.get("name"), "size": len(response.content),
                "content_type": response.headers.get("Content-Type", ""),
                "content_base64": base64.b64encode(response.content).decode("ascii")}

    def sharepoint_folder_create(self, data: dict) -> dict:
        self._require_confirm(data, "Creating SharePoint folder")
        parent = f"drives/{self._id(data['drive_id'])}/items/{self._id(data['parent_id'])}/children" if data.get("parent_id") else f"drives/{self._id(data['drive_id'])}/root/children"
        return self.request("POST", parent, json_body={"name": data["name"], "folder": {}, "@microsoft.graph.conflictBehavior": data.get("conflict_behavior", "fail")})

    def sharepoint_upload(self, data: dict) -> dict:
        self._require_confirm(data, "Uploading SharePoint/OneDrive file")
        content = Path(data["local_path"]).read_bytes()
        if len(content) > 4 * 1024 * 1024:
            raise ValueError("Simple upload is limited to 4 MiB; use a resumable upload session for larger files")
        filename = quote(data["filename"], safe="")
        if data.get("parent_id"):
            path = f"drives/{self._id(data['drive_id'])}/items/{self._id(data['parent_id'])}:/{filename}:/content"
        else:
            path = f"drives/{self._id(data['drive_id'])}/root:/{filename}:/content"
        return self.request("PUT", path, content=content, content_type=data.get("content_type", "application/octet-stream"))

    def sharepoint_create_link(self, data: dict) -> dict:
        self._require_confirm(data, "Creating file sharing link")
        return self.request("POST", f"drives/{self._id(data['drive_id'])}/items/{self._id(data['item_id'])}/createLink",
                            json_body={"type": data.get("type", "view"), "scope": data.get("scope", "organization")})

    def sharepoint_lists(self, data: dict) -> list[dict]:
        return self.pages(f"sites/{self._id(data['site_id'])}/lists", {"$top": min(int(data.get("top", 100)), 100)}, limit=int(data.get("top", 100)))

    def sharepoint_pages(self, data: dict) -> list[dict]:
        path = f"sites/{self._id(data['site_id'])}/pages/microsoft.graph.sitePage"
        return self.pages(path, {"$top": min(int(data.get("top", 100)), 100), "$expand": "canvasLayout"}, limit=int(data.get("top", 100)))

    def sharepoint_page_write(self, data: dict) -> dict:
        self._require_confirm(data, "Writing SharePoint page")
        base = f"sites/{self._id(data['site_id'])}/pages"
        if data.get("page_id"):
            body = {k: v for k, v in data.items() if k not in {"site_id", "page_id", "confirm"}}
            return self.request("PATCH", f"sites/{self._id(data['site_id'])}/pages/{self._id(data['page_id'])}", json_body=body)
        body = {k: v for k, v in data.items() if k not in {"site_id", "confirm"}}
        body.setdefault("@odata.type", "#microsoft.graph.sitePage")
        return self.request("POST", base, json_body=body)

    def sharepoint_page_delete(self, data: dict) -> dict:
        self._require_confirm(data, "Deleting SharePoint page")
        return self.request("DELETE", f"sites/{self._id(data['site_id'])}/pages/{self._id(data['page_id'])}")

    def sharepoint_list_items(self, data: dict) -> list[dict]:
        path = f"sites/{self._id(data['site_id'])}/lists/{self._id(data['list_id'])}/items"
        return self.pages(path, {"$top": min(int(data.get("top", 100)), 100), "$expand": "fields"}, limit=int(data.get("top", 100)))

    def sharepoint_list_item_write(self, data: dict) -> dict:
        self._require_confirm(data, "Writing SharePoint list item")
        base = f"sites/{self._id(data['site_id'])}/lists/{self._id(data['list_id'])}/items"
        fields = {"fields": data["fields"]}
        if data.get("item_id"):
            return self.request("PATCH", f"{base}/{self._id(data['item_id'])}/fields", json_body=data["fields"])
        return self.request("POST", base, json_body=fields)

    def sharepoint_list_item_delete(self, data: dict) -> dict:
        self._require_confirm(data, "Deleting SharePoint list item")
        return self.request("DELETE", f"sites/{self._id(data['site_id'])}/lists/{self._id(data['list_id'])}/items/{self._id(data['item_id'])}")

    # Aggregated source retrieval for a daily/weekly brief.
    def daily_brief(self, data: dict) -> dict:
        days = max(1, min(int(data.get("days", 1)), 14))
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        since = (now - timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z")
        until = (now + timedelta(days=days)).isoformat(timespec="seconds").replace("+00:00", "Z")
        mail_top = min(int(data.get("email_top", 30)), 100)
        event_top = min(int(data.get("event_top", 30)), 100)
        chat_top = min(int(data.get("chat_top", 30)), 50)
        sources = set(data.get("sources", ["email", "calendar", "teams"]))
        if sources - {"email", "calendar", "teams"}:
            raise ValueError("sources must contain only email, calendar, and teams")
        source_errors = {}
        messages, events, chats = [], [], []
        if "email" in sources:
            try:
                messages = self.mail_search({"filter": f"isRead eq false and receivedDateTime ge {since}", "top": mail_top})
            except GraphError as exc:
                source_errors["email"] = str(exc)
        if "calendar" in sources:
            try:
                events = self.calendar_search({"start": now.isoformat(timespec="seconds"), "end": until, "top": event_top})
            except GraphError as exc:
                source_errors["calendar"] = str(exc)
        if "teams" in sources:
            try:
                chats = ([{"id": chat_id} for chat_id in data["chat_ids"][:chat_top]]
                         if data.get("chat_ids") else self.teams_chats({"top": chat_top}))
            except GraphError as exc:
                source_errors["teams"] = str(exc)
        recent_chats = []
        for chat in chats:
            chat_id = chat.get("id")
            if not chat_id:
                continue
            try:
                chat_messages = self.teams_chat_messages({"chat_id": chat_id, "top": 20})
                recent_chats.append({"chat": chat, "messages": [m for m in chat_messages
                    if m.get("messageType") == "message" and (m.get("createdDateTime") or "") >= since]})
            except GraphError as exc:
                recent_chats.append({"chat": chat, "error": str(exc)})
        channel_digests = []
        for team_id in data.get("team_ids", []) if "teams" in sources else []:
            try:
                channels = self.teams_channels({"team_id": team_id, "top": 100})
                for channel in channels:
                    channel_id = channel.get("id")
                    if channel_id:
                        channel_digests.append({"team_id": team_id, "channel": channel,
                                                "messages": self.teams_channel_messages({"team_id": team_id, "channel_id": channel_id, "top": 50})})
            except GraphError as exc:
                channel_digests.append({"team_id": team_id, "error": str(exc)})
        return {"generated_at": now.isoformat(), "email": messages, "calendar": events,
                "teams": {"chats": recent_chats, "channels": channel_digests},
                "source_errors": source_errors,
                "notes": ["Source data only; calling agent must summarize and cite webLink values.",
                          "This operation never changes email read state or sends messages."]}

    def meeting_prep(self, data: dict) -> dict:
        event = self.calendar_read({"event_id": data["event_id"]})
        subject = event.get("subject", "")
        query = data.get("email_query") or subject
        email = self.mail_search({"query": query, "top": min(int(data.get("email_top", 20)), 50)}) if query else []
        if data.get("document_query") and data.get("drive_id"):
            documents = self.sharepoint_drive_search({"drive_id": data["drive_id"], "query": data["document_query"], "top": min(int(data.get("document_top", 20)), 50)})
        else:
            documents = self.onedrive_search({"query": data["document_query"], "top": min(int(data.get("document_top", 20)), 50)}) if data.get("document_query") else []
        chats = [{"chat_id": chat_id, "messages": self.teams_chat_messages({"chat_id": chat_id, "top": 30})}
                 for chat_id in data.get("chat_ids", [])]
        return {"event": event, "email": email, "documents": documents, "teams": chats,
                "notes": ["Source material only; calling agent prepares attendee context, goals, questions, decisions, and action items."]}


OPERATIONS = {
    "auth_diagnostics": "auth_diagnostics", "mail_search": "mail_search", "mail_read": "mail_read", "mail_create_draft": "mail_create_draft", "mail_folders": "mail_folders",
    "mail_attachments": "mail_attachments", "mail_attachment_content": "mail_attachment_content",
    "mail_reply_draft": "mail_reply_draft",
    "mail_forward_draft": "mail_forward_draft", "mail_send_draft": "mail_send_draft",
    "mail_set_read": "mail_set_read", "mail_move": "mail_move", "mail_task": "mail_task",
    "calendar_search": "calendar_search", "calendar_availability": "calendar_availability",
    "calendar_create": "calendar_create", "calendar_update": "calendar_update",
    "calendar_read": "calendar_read", "calendar_delete": "calendar_delete", "calendar_respond": "calendar_respond",
    "contacts_list": "contacts_list", "contact_read": "contact_read", "contact_folders": "contact_folders",
    "contact_folder_write": "contact_folder_write", "contact_folder_delete": "contact_folder_delete",
    "directory_people_search": "directory_people_search",
    "contact_create": "contact_create", "contact_update": "contact_update", "contact_delete": "contact_delete",
    "teams_chats": "teams_chats", "teams_chat_messages": "teams_chat_messages",
    "teams_create_chat": "teams_create_chat", "teams_send_chat": "teams_send_chat",
    "teams_reply_chat": "teams_reply_chat", "teams_list": "teams_list", "teams_channels": "teams_channels",
    "teams_create_channel": "teams_create_channel", "teams_meeting_transcripts": "teams_meeting_transcripts",
    "teams_channel_messages": "teams_channel_messages", "teams_send_channel": "teams_send_channel",
    "teams_reply_channel": "teams_reply_channel", "planner_plans": "planner_plans",
    "planner_tasks": "planner_tasks", "planner_create_task": "planner_create_task",
    "planner_task_details": "planner_task_details", "planner_update_task": "planner_update_task", "planner_delete_task": "planner_delete_task",
    "sharepoint_search": "sharepoint_search", "sharepoint_drive_search": "sharepoint_drive_search", "onedrive_search": "onedrive_search",
    "sharepoint_file": "sharepoint_file", "sharepoint_children": "sharepoint_children",
    "sharepoint_permissions": "sharepoint_permissions", "sharepoint_revoke_link": "sharepoint_revoke_link",
    "sharepoint_file_content": "sharepoint_file_content",
    "sharepoint_pages": "sharepoint_pages", "sharepoint_page_write": "sharepoint_page_write",
    "sharepoint_page_delete": "sharepoint_page_delete", "sharepoint_folder_create": "sharepoint_folder_create",
    "sharepoint_upload": "sharepoint_upload", "sharepoint_create_link": "sharepoint_create_link",
    "sharepoint_lists": "sharepoint_lists", "sharepoint_list_items": "sharepoint_list_items",
    "sharepoint_list_item_write": "sharepoint_list_item_write", "sharepoint_list_item_delete": "sharepoint_list_item_delete",
    "daily_brief": "daily_brief", "meeting_prep": "meeting_prep",
}


def _read_input(args: argparse.Namespace) -> dict:
    if args.input == "-":
        raw = sys.stdin.read()
    elif args.input_file:
        raw = Path(args.input_file).read_text(encoding="utf-8")
    else:
        raw = args.input or "{}"
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Input JSON must be an object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--operation", choices=sorted(OPERATIONS))
    parser.add_argument("--input", help="JSON object or '-' for stdin")
    parser.add_argument("--input-file", help="Read JSON object from a file")
    parser.add_argument("--list", action="store_true", help="List supported operations")
    args = parser.parse_args(argv)
    if args.list:
        print(json.dumps(sorted(OPERATIONS), indent=2))
        return 0
    if not args.operation:
        parser.error("--operation is required")
    try:
        data = _read_input(args)
        result = getattr(M365Workflows(), OPERATIONS[args.operation])(data)
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        return 0
    except Exception as exc:
        print(json.dumps({"error": str(exc), "type": type(exc).__name__}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
