---
name: use-m365-workflows
description: >-
  Search and work with Outlook mail and calendar, Microsoft Teams chats and
  channels, Planner, and SharePoint/OneDrive files through the user's existing
  HAAL platform authentication. Use for Microsoft 365 summaries, meeting prep,
  reply drafts, task extraction, document research, and explicitly requested
  updates.
dependencies:
  - productivity-lib
---

# Microsoft 365 Workflows

One reusable Microsoft 365 workflow surface for agent hosts such as Kiro,
Copilot, and ACP-based agents. The agent performs summarization, prioritization,
translation, drafting, and cross-source synthesis; the tool retrieves source
data and performs explicitly requested operations.

## Run

```bash
python .agents/skills/use-m365-workflows/tools/m365_workflows.py --list
python .agents/skills/use-m365-workflows/tools/m365_workflows.py \
  --operation daily_brief --input '{"days":1,"email_top":30,"event_top":30}'
python .agents/skills/use-m365-workflows/tools/m365_workflows.py \
  --operation mail_search --input '{"query":"from:person@example.com","top":20}'
python .agents/skills/use-m365-workflows/tools/m365_workflows.py \
  --operation auth_diagnostics
python .agents/skills/use-m365-workflows/tools/m365_workflows.py \
  --operation meeting_prep --input '{"event_id":"...","document_query":"quarterly review"}'
```

`--input` accepts a JSON object; use `--input-file` or `-` (stdin) for large or
complex values. Output is JSON on stdout; diagnostics go to stderr. Secrets and
tokens are never accepted as CLI arguments or written by this tool.

## Supported operation groups

- Mail: search/list/read, inspect folders and attachments, create new/reply/
  forward drafts, update/send a draft, mark read/unread, move, and create a task.
  Shared/delegated mailboxes are supported when Graph grants access.
- Calendar: search events, inspect availability, create/update/delete events,
  and accept/tentatively accept/decline invitations.
- People: search/read/create/update/delete contacts and create/update/delete/list
  contact folders, plus directory lookup when permitted.
- Teams: list chats and teams/channels, read chats/channel threads, create chats
  and channels, send/reply to chat or channel messages, and retrieve authorized
  meeting transcripts.
- Planner: list plans/tasks and create, update, or delete tasks.
- SharePoint/OneDrive: search sites/files, read metadata/content, create folders,
  upload/update files, create sharing links, and list/read/create/update/delete
  SharePoint list items and pages; browse drive folders and inspect/revoke links.
- `daily_brief`: collect unread/recent email, upcoming events, and recent chats
  as source material for the calling agent to summarize. Sources that return
  Graph permission errors appear in `source_errors`; available sources still
  return data. Use `sources` to choose email/calendar/teams and `chat_ids` to
  focus on specific conversations. System events and old chat messages are
  omitted from the daily chat digest.
- `meeting_prep`: collect an event, related email, optional OneDrive documents,
  and selected Teams chats for a pre-meeting brief.
- `auth_diagnostics`: inspect the Graph token's audience and granted scope names
  without revealing the token. See `AUTH_REQUIREMENTS.md` for scope families.

## Safety

Searches and reads are non-mutating. Reply/forward operations create drafts by
default. Sending email, sending Teams messages, creating/updating/deleting
records, moving mail, changing read state, uploads, and sharing-link creation
require `"confirm": true` in the input. The agent must show the proposed content
and obtain the user's approval before setting that flag. Never auto-delete or
auto-send during a brief or triage. The tool only uses Microsoft Graph endpoints
and the user's cached/refreshed platform credentials. Mail, calendar events and
contacts use the existing Outlook REST service; channel content, sites and
Planner use the appropriate Teams-issued Graph credential. Chat/file/meeting
queries retain their separate Graph credential. Service permission, tenant
policy and account access still determine whether a call succeeds.

This routing requires the resource-aware HAAL Platform update. For development
against a separate platform checkout, set `HAAL_PLATFORM_SRC` to its `src/`
directory. Authentication and encrypted token persistence remain in Platform;
VWE contains no browser token-capture code.

## Examples

Create a reply draft (no confirmation needed):

```json
{"operation":"mail_reply_draft","input":{"message_id":"...","body":"Thanks, I will review this."}}
```

Send after the user approves the displayed draft:

```json
{"operation":"mail_send_draft","input":{"draft_id":"...","confirm":true}}
```

For `daily_brief`, summarize the returned items, call out urgency and meeting
conflicts, and include the source web links. Do not change email read state.
Report `source_errors` before presenting a partial brief. Never describe an
empty denied source as "no new email" or "no meetings." See
`LIVE_VALIDATION.md` for the tested access boundaries and environment setup.
