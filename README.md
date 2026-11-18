# Virtual Working Engineer

A local Kiro Crew application for finding and bringing together information from
Outlook email and calendar, Teams chats and channels, SharePoint, and OneDrive.
It packages the updated VWE Microsoft 365 workflow with its matching HAAL
authentication layer in one app repository.

**Version 0.1.16 is a proof of concept.** Upstream read-only workflows have live
evidence. Installing this package and verifying a run through the enabled app
are separate checks; upstream evidence alone does not establish app readiness.

## Documentation

- [User guide](docs/USER_GUIDE.md): setup, daily briefs, Teams and chat attention,
  email triage, meeting decisions, and troubleshooting.
- [Tech lead maintenance guide](docs/MAINTAINER_GUIDE.md): architecture, runtime
  state, authentication, tests, troubleshooting, and publishing releases.
- [Authentication requirements](docs/AUTHENTICATION.md) and
  [vendored snapshot policy](docs/SNAPSHOT.md).

Version 0.1.15 adds these guides without changing the application behavior from
0.1.14. The dated validation records below describe the versions named in them;
use the guides for the current workflow.

Version 0.1.16 aligns the voice-entry controls with the shared interaction
contract: the dictation control reads **Dictate** / **Stop dictation**, and the
prose fields (the main request prompt and the Explore search box) gain a visible
**Improve wording** action beside the microphone. Improvement is explicit and
optional — it reuses the existing rewrite backend, never runs automatically on the
spoken text, never submits, and keeps the original recoverable through **Undo**.
Fields that hold a literal value (the Teams chat link/ID and the Outlook category)
keep dictation without wording improvement so an identifier is never rewritten.

## Install from the organization registry

The published source is
[haal-ai/kiro-crew-virtual-working-engineer](https://github.com/haal-ai/kiro-crew-virtual-working-engineer).
The `latest` branch is the installable stable channel; `next` is the development
channel. Version 0.1.15 includes the user and maintenance guides. To follow `next`,
choose **Next** for this app in organization Registries before using **Update**. This
per-app choice leaves the channel selection for other apps unchanged.

Open **organization Registries**, refresh the organization registry, find **Virtual Working
Engineer**, and install it. This private repository requires your existing
organization GitHub access. The registry runs the dependency setup hook automatically.

An existing local installation uses the same app name, `virtual-working-engineer`.
Installing the registry package updates that app in place and preserves its
saved settings, Teams choices, history, and app-local Python environment under
`data/`. Future package updates are managed by the registry installer. The source
folder remains alongside the other apps at
`/path/to/kiro-crew-virtual-working-engineer`.

## Chat attention

**Chats** stays separate from **Teams coverage**. List your conversations or
paste a Teams chat link to open a known chat. Each conversation has the same
saved attention choices as channels: **Handle in Teams**, **Mentions of me**, or
**Include in brief**. Each change saves independently, with a visible saved or
failed status, and applies when you refresh your next brief.

The app can save up to 1,000 chat choices. Briefs check up to 30 included chats,
with an explicit note when a reading or content limit leaves some messages out.
Existing explicitly selected conversations remain included. Unselected chats
stay out of the brief; VWE no longer samples arbitrary chats. Mention matching uses the signed-in chat
account's Microsoft user ID rather than a display-name match.

**Review leaving chat** checks a group chat and your own membership without
changing it. **Confirm leave chat** applies that reviewed decision. A confirmed
action removes only the signed-in user's membership, records the result in the
app, and stops including that chat in future briefs. Changing attention alone
never leaves a chat. One-to-one and meeting chats remain managed in Teams.

Microsoft's [remove-member API](https://learn.microsoft.com/en-us/graph/api/chat-delete-members?view=graph-rest-1.0)
requires delegated `ChatMember.ReadWrite` permission. If the current Microsoft
sign-in does not allow it, VWE shows the permission error. It does not retry an
uncertain removal or remove another participant. No chats were left during
development verification; membership changes require a user's in-app confirmation.

Version 0.1.14 verification: 310 Python tests and 58 UI tests pass, and all 21
pinned source hashes match. A live read of a known group chat and its leave
review identified the signed-in user's membership without changing it. Actual
Microsoft membership removal remains unverified because no chat was selected
for a live leave action.

## Source package

The 18 November 2026 release applies reviewed portability patches to vendored
authentication. Dated implementation and live-check notes below describe prior
releases. They do not assert live validation or unchanged vendor bytes for this
release. See `docs/SNAPSHOT.md` for the current package policy.

The app includes a vendored snapshot with reviewed portability patches under `vendor/`. Running it does not
require installing the original VWE or HAAL Platform repositories. The backend
sets `HAAL_PLATFORM_SRC` to this app's `vendor/` directory so the matching
authentication code is used.

- `docs/source-provenance.json` records packaged and original source hashes,
  byte sizes, and the reviewed portability changes. Machine-specific provenance stays private.
- `docs/AUTHENTICATION.md` describes the existing login requirements.
- `docs/SNAPSHOT.md` explains the scope and validation limits.
- The vendored `AUTH_REQUIREMENTS.md` and `LIVE_VALIDATION.md` preserve upstream
  authentication notes and source workflow test evidence with deployment-specific identifiers removed. The notes describe historical checks, not validation of this release.

## Prepare dependencies

Use Python 3.11 or newer. First run the offline checker:

```bash
cd /path/to/kiro-crew-virtual-working-engineer
python3 scripts/check_runtime.py
```

When dependencies are missing, the optional helper checks what is already
installed, then creates an app-local environment and installs only the Python
requirements that are needed:

```bash
cd /path/to/kiro-crew-virtual-working-engineer
bash scripts/install.sh
```

Installed dependencies live in the app's preserved data directory, so Sync
retains them. Startup checks that runtime in the background and prepares missing
dependencies automatically; a source read waits for preparation when needed.

The helper never downloads Chromium or AI models, installs another source repo,
copies credentials, or changes Kiro Crew's core. `VWE_PYTHON` may select an
existing compatible interpreter. Network access for package installation is
needed only when the dependency check finds missing or unsupported packages.

## Install locally

The UI is a ready-to-load ESM module. Local installs do not run
`setup.onInstall`. The enable hook checks dependencies and provisions an app-local
Python environment when needed; the host excludes development virtual environments
from the copied package. Install from this source repository using Kiro Crew's
authenticated App Store local-path action, or its CLI:

```bash
kirocrew app install /path/to/kiro-crew-virtual-working-engineer
kirocrew app enable virtual-working-engineer
```

Third-party app execution requires the owner's existing trust grant. If enable
reports an untrusted app, use Settings > Security > Third-party apps to review
and trust this app. An app cannot grant itself that trust. Do not edit the
installed copy under the Kiro Crew apps directory; update this source repository
and use the installed app's Update action.

## Verify the snapshot

This offline command validates all packaged source hashes and parses the Python
modules without opening a browser or accessing any account:

```bash
cd /path/to/kiro-crew-virtual-working-engineer
python3 scripts/verify_snapshot.py
```

Use `--check-sources --source-root vwe=/path/to/workflow --source-root platform=/path/to/auth-source`
only when the original source checkouts are available. These optional comparisons
can report the reviewed portability changes. They are not runtime dependencies.
Live verification must run through the enabled app, retrieve an allowed source,
and complete an in-page brief with citations and visible source failures.

## Historical local verification, 14 October 2026

- 52 backend, runtime and source-content tests pass, covering authenticated routes, read-only enforcement,
  source selection, partial retrieval, assistant completion, persistence and
  bounded subprocess execution and runtime recovery across Sync. Large HTML,
  Teams cards and replies, Unicode excerpts, combined source budgets and large
  participant lists are covered. The real packaged connector's offline operation
  catalog check passes, and a 4 MB source fixture fits the transport budget.
- UI syntax and initial React rendering pass. All 21 upstream snapshot hashes
  match their source worktrees, and the app-local Python dependencies are present.
- A read-only live run through the source app's connector collected 43 items:
  11 emails, 5 meetings and 27 Teams messages, with 46 source links and no
  source errors. Its sanitized payload was 103,535 bytes, below the 150 KB cap.
  The raw response included 723 attendees and 405 copied recipients; selected
  participant lists retain their original totals and explicitly disclose the limit.
- The enabled v0.1.1 app reached Microsoft but failed on response size.
  Version 0.1.2 compacts source data before transport. Its enabled-app assistant
  path still needs a final check after **Sync**. Click the version label in the
  app header, then **Sync**, return to the app and **Build my brief**. Sync uses
  the recorded local source, preserves app data and reloads the enabled backend.
  No trust files or Kiro Crew core files were modified.

## Authentication recovery, 15 October 2026

Version 0.1.3 keeps refreshed Microsoft credentials in the broker's registry
before retrying a rejected request. The pinned facade previously refreshed its
provider but left the registry unchanged, so a successful refresh could still
retry the rejected credential. The app adapter now uses the broker's existing
`force_refresh()` method; the upstream snapshot has only the reviewed portability patches.

- All 56 offline tests pass, including four authentication recovery regressions
  and five routing cases. A repeated 401 receives only one refresh and retry.
- Live read-only checks listed five teams and three chats. A separate check
  listed one team's channel and successfully read one channel message.
- Chat discovery uses the Outlook Graph credential; native channel reads use
  the Teams Graph credential. One failing chat request does not establish that
  channel access is unavailable.
- These checks used the source app's connector. Apply **Sync** to install
  v0.1.3, then rebuild the in-app brief. No Microsoft messages were sent.

## Background renewal, 15 October 2026

Version 0.1.4 renews Microsoft credentials in hidden system Chrome using the
platform's existing dedicated authentication profile and SSO session. It does
not attach to a user's active browser or navigate their tabs. Cache misses,
expired credentials, rejected credentials and missing resource credentials all
use the same policy.

- Background renewal has a 20-second deadline. Timeouts, busy profiles, network
  failures and missing permissions report an error without opening a window.
- Visible Chrome opens only after an explicit Microsoft interaction-required
  response or a stable Microsoft sign-in challenge. It uses the dedicated
  authentication profile, with a 120-second sign-in deadline. Cancelling does
  not repeatedly reopen sign-in during the same connector operation.
- Outlook Graph renewal uses Outlook's own hidden page, retaining its client
  and resource permissions. Adding an Exchange credential preserves existing
  Graph credentials. An API-rejected token cannot be accepted as its renewal.
- All 90 offline tests pass. Actual Teams and Outlook renewals both succeeded
  through the hidden-only helper, with visible browsing disabled. A live login
  challenge was not forced; visible sign-in fallback was verified offline.
- Use the installed app's **Sync** action to apply v0.1.4. The pinned upstream
  snapshot and Kiro Crew core remain unchanged.

## Returning to your work

Version 0.1.5 automatically reopens an active run, or the latest saved result
when nothing is running. Leaving the app does not start another brief or cancel
the current run. Progress states explain that work continues in the background;
completed results show their completion time. Rebuilding a completed brief is
labelled **Refresh my brief**.

While browsing history, **View progress** returns to the active work. Run
buttons wait until the initial saved state is loaded. If another view has
already started work, a conflicting request reconnects to that existing run.
Older asynchronous responses cannot replace a newer selection.

Seven offline component tests verify reopening active/completed work without
a new request, ignoring rewrite jobs, initial loading, slow polling, history
selection races, conflict recovery and cleanup after leaving the app:

```bash
node --experimental-vm-modules --test tests/test_ui_resume.mjs
```

These checks use the real UI module with mocked React hooks and the app API;
no account access or browser automation is required. Gateway shutdown still
interrupts active work; this change preserves continuity during UI navigation.
Use **Sync** to apply v0.1.5.

## Teams coverage

Version 0.1.6 adds saved team defaults and channel overrides in **Teams coverage**.
Choose **Handle in Teams**, **Mentions of me**, or **Include in brief**. A channel
inherits its team's choice unless you override it. Existing whole-team selections
keep their previous brief behavior. Unselected teams default to Handle in Teams.
Choices save automatically and survive leaving the app and gateway restarts.
They apply to the next brief; existing results keep the choices used for that run.

**Handle in Teams** excludes that channel from automatic brief reads.
**Mentions of me** includes direct Microsoft user-ID mentions, including replies
in an older thread. Team/channel-wide mentions and matching display names are
not personal mentions. VWE resolves the signed-in identity through the same
Teams Graph credential as channel reads. If identity lookup fails, mention-only
channels show an error rather than including unrelated messages; full-brief
channels remain available. An older root retained to explain a recent reply is
marked as context. **Include in brief** includes recent channel messages even
without a mention. These settings control briefs, while explicit source browsing
still lets you read a channel on demand. Chat selection remains separate.

Version 0.1.9 saves each attention choice separately and merges it on the server.
The previous 10-team save cap is removed. Saved preferences support up to 1,000
team defaults and 5,000 channel overrides within a combined 500 KB storage limit.
**Saved choices** shows how many team defaults and channel overrides are stored,
including choices to handle a team in Teams. Each change shows **Saving**, then
**Saved** only after persistence succeeds. **Not saved** names a failed choice
and offers **Retry save**; the selector keeps its previously saved value.
Earlier saved choices survive a rejected save. Choices rejected by an older
version must be selected again after **version → Sync**.

Saved preferences and retrieval budgets are separate. Each brief discovers
channels for at most 30 selected teams and stops team discovery when 30 channels
are selected. It reads up to 30 selected channels, the first 100 channels
discovered per team, the latest 50 threads per channel and up to 100 replies per thread.
At most 100 message records including thread context are initially selected
per channel. A busy-channel selection may be reduced further to fit the brief;
limit notes identify affected channels, and other sources remain available.
The brief discloses when those retrieval limits prevent complete coverage.
Channel messages and replies respect the chosen time window; pagination links
are restricted to the same Microsoft Graph source endpoint. Microsoft access
permissions still determine which channels can be read.

The team and channel picker has Next/Previous controls for later entries. Each
browse is bounded to 20 UI pages and 10 Microsoft inventory pages; reaching a
browse limit is disclosed rather than silently displaying an exhaustive list.

Offline validation for v0.1.9: all 210 Python tests and 30 UI tests pass,
including saving an eleventh team, reopening saved choices, small single-choice
requests, validation failures, disk failure rollback and retry after stale polls.
All 21 upstream snapshot hashes still match the packaged provenance record.
These checks use temporary state and fake Microsoft responses; they do not
change the installed app's preferences or prove the enabled update is live.

Use **version → Sync** to apply v0.1.9. No Microsoft data is changed and no
background schedule is enabled.

## Saved results and view navigation

Version 0.1.11 keeps each view's results separate. **My brief** restores only
the saved daily brief. **Email triage** restores the email review, **Teams
coverage** restores its team inventory, and **Explore** restores source results
and assistant answers. Switching views uses saved results without rerunning work.
If no daily brief exists, My brief shows its empty state instead of another
view's results. A delayed cleanup response cannot take over the chosen view.

After changing Teams attention choices, use **Refresh my brief** to rebuild the
summary with those choices. Use **version → Sync** to apply v0.1.11; reloading
alone does not copy the updated source into the installed app. All 35 UI tests
pass, including separate results, empty briefs and delayed cleanup responses.

Version 0.1.10 fixes completed results disappearing from Teams coverage and
Email triage after polling. Job details now retain the same operation and safe
display metadata as the start response and overview. A completed scan is not
lost, and controls remain tied to its saved source run.

Opening Email triage restores the latest saved email review without starting
another scan. Teams coverage restores saved browsing results and distinguishes
the available team inventory from saved attention choices. Unsaved teams remain
set to Handle in Teams until the owner chooses otherwise.

The installed v0.1.9 state was checked without changing it: the Teams inventory
contained 21 teams, 10 team defaults were saved, and the latest completed email
review contained 19 active conversations and 10 sender suggestions. Use
**version → Sync** to apply v0.1.10 and reopen those saved results.

All 212 Python tests and 32 UI tests pass offline. The regression covers the
actual start, overview and detail API responses, restoring saved reviews without
rescanning, all 21 selectable teams, and late responses after changing views.
The 21 packaged snapshot hashes remain unchanged. These checks do not modify
the installed preferences or any real email.

## Meetings and invitations

Version 0.1.12 adds **Meetings → Review invitations**, separate from the daily
brief, Teams choices and email review. Microsoft-typed meeting requests,
cancellations and RSVP messages do not count as email conversations or sender
cleanup candidates. Ordinary email is not classified by subject words alone.

The review reads up to 500 calendar entries per collection across at most ten
pages, covering 90 days of history and 14 local calendar days ahead. It explains
its recommendations and preserves meetings you organize as priority commitments:

- A specific one-off subject with an agenda can receive an Accept suggestion.
- A vague invitation, especially one with at least ten attendees, receives a
  Tentative suggestion if it fits the calendar limits.
- A recurring invitation receives a Decline suggestion when at least three
  distinct occurrences of that same series were observed without an acceptance
  in the last 90 days and the history read was complete. Unknown or missing
  history cannot establish that a series was never accepted.
- Accept and Tentative reserve time. Both are blocked if they would exceed
  120 meeting minutes per local day or two simultaneous meetings. Already
  accepted, tentative and owner-organized meetings reserve capacity first,
  including meetings earlier today. Midnight and daylight-saving boundaries
  use elapsed time. Existing overload is disclosed rather than rescheduled.

Subject and agenda specificity use a simple text heuristic in this proof of
concept. Version 0.1.13 adds a dropdown preselected with each recommendation.
Choose **Accept**, **Tentative**, **Decline**, or **Decide later**. Changing a
dropdown sends nothing. **Apply decisions** shows the exact selected meetings,
times, organizers and responses; **Send N responses** confirms that list.
The app responds only to the selected pending future invitation occurrence;
it does not answer an entire recurring series. Existing responses and meetings
you organize remain available through their original Outlook links.

Before sending, the app rechecks the saved event identity, its start/end,
organizer, response state and modification fingerprint, then reads the calendar
again. Reviews expire after 30 minutes. Missing calendar coverage blocks Accept
and Tentative. Assistant plans cannot send responses. Duplicate submissions are
blocked, receipts remain visible, and changing tabs preserves the chosen view.

These limits apply to responses sent through this app. Outlook changes made
elsewhere are rechecked before the next response. The calendar credential and
response endpoints reuse the existing VWE Outlook path; the upstream snapshot
is unchanged. Microsoft documents the response status and RSVP actions in the
[Outlook Calendar API reference](https://learn.microsoft.com/en-us/previous-versions/office/office-365-api/api/version-2.0/calendar-rest-operations).

Use **version → Sync** to apply v0.1.13, then refresh the email review and open
**Meetings → Review invitations**. Previously saved email reviews keep their
original content. No response is sent by opening a tab or reading invitations.

Validation: all 254 Python tests and 40 UI tests pass, and all 21 packaged
snapshot hashes remain unchanged. A read-only live connector review retrieved
217 historical and 31 upcoming/calendar-day entries with complete coverage and
no source errors. The email review excluded 62 calendar messages in its Inbox
sample, 127 in recent mail and 31 in sent mail; these are separate overlapping
samples. Response writes were tested offline only. No real invitation response
was sent, and the enabled-app response path still needs its first owner-reviewed
live use after Sync.

Applying decisions runs as one saved background job, supporting up to 100
reviewed choices per Apply. Decide later and non-actionable meetings are omitted.
Draft edits survive tab changes and polling while the app is open. Starting a
new review restores recommendations from that review.

All selected choices are checked together against a fresh calendar before the
first response. The app checks each invitation again immediately before sending
and reserves confirmed responses while Outlook updates, so delayed status
updates cannot permit overbooking. A complete calendar read permits overriding
an old capacity recommendation; the edited batch must still satisfy the limits.

Every confirmed receipt is saved before the next response. Review expiry is
checked between responses. Apply stops after an unconfirmed outcome, preserving
earlier successes and marking the remaining choices skipped. An uncertain event
requires a new invitation review; skipped decisions remain available to choose
again. Restarting the app restores progress and receipts without replaying a
batch. Confirmed duplicates from the same invitation fingerprint are rejected.

Version 0.1.13 validation: all 270 Python tests and 44 UI tests pass, covering
combined preflight, delayed calendar updates, source-bound approval, edited
choices, skipped items, persistent progress, expiry and interrupted runs. No real
meeting responses were sent during development.

A live read-only preflight verified 26 recommended decisions together through
the packaged connector. No RSVP was sent. The connector's preflight result
delivery also has an offline adapter regression so capacity approval reaches
the saved background job intact.

## Email triage

Version 0.1.7 adds **Email triage → Review my email**. The review looks at a
bounded 90-day Inbox sample and 15 days of recent mail and sent messages.
Each collection checks up to 500 messages across at most 10 pages. Coverage,
sampling limits and failed sources are visible; an incomplete read is never
treated as evidence that a sender is uninteresting.

Threads with more than two distinct messages in 15 days, including both incoming
mail and your sent participation, are highlighted in daily briefs. This signal
refreshes when you request a review or brief, so interests age out naturally.
Recent recipients, recently replied conversations, flagged messages and mail
marked high importance protect a sender from cleanup suggestions.

Sender suggestions need at least three unread Inbox messages, at least 90%
unread in the checked sample, and an unread message at least seven days old.
"No read messages observed" describes current sampled read states, not lifetime
history or a claim that you do not care. Up to 20 senders and 20 reviewed messages
per sender are shown, with smaller samples and explicit notes when necessary to
fit transport limits. Counts describe the checked sample, not just the preview.

Each suggested Outlook rule names one exact sender and proposes Archive plus
mark as read for future mail. **Copy rule** copies a plain-language proposal;
the app does not create or enable a persistent Outlook rule. Static Outlook
rules cannot represent the rolling conversation-interest test, so future rule
maintenance remains separate from these refreshed suggestions.

**Review cleanup** lists exact existing messages. Only **Archive and mark read**
submits a write request, tied to the completed review for at most 30 minutes.
The server derives message IDs from that saved review; the assistant and generic
read API cannot supply arbitrary cleanup actions. Cleanup checks recent mail
again, requires an untruncated sent-mail scan, resolves Inbox and Archive, and
rechecks each message's sender, unread state, folder, flag and conversation.
Changed messages are skipped. Each successfully moved message is marked read
using its new Outlook ID. Results record moved/read counts, skips and partial
failures, including a move that succeeded before a read-state failure.

Read-only source validation on 15 October 2026 checked 500 Inbox messages,
500 recent messages and 79 sent messages, finding 19 active threads and 10
sender suggestions with no source errors. Inbox/recent sampling and reduced
review previews were disclosed. This is a sampled source-connector check,
separate from installation and enabled-app validation.

No mailbox changes were made during development. Offline fake-transport tests
verify native Outlook routes, UpperCamelCase wire fields, approval boundaries and
partial outcomes. Live approved cleanup still needs verification through the
enabled app. Use **version → Sync** to apply this proof-of-concept update.

## Actions on source emails

Version 0.1.8 adds actions directly to the source email cards, including the
highlighted conversations used for the brief. The brief stays selected while
an action runs, and its result appears beside the original email.

- **Ignore** excludes this message from future VWE briefs.
- **Always ignore** excludes this exact sender from future VWE briefs. It does
  not create an Outlook rule or change the mailbox.
- **Follow** follows this conversation in VWE, including conversations below
  the automatic three-message interest threshold. **Unfollow** stops tracking it.
- **Tag** adds an Outlook category using a dictated or typed category name.
  Existing categories are read again and preserved.
- **Delete** previews the subject and sender, then requires **Move to Deleted
  Items**. It is a recoverable folder move, never a permanent-delete request.

Saved choices are visible in Email triage and can be undone. Ignoring a single
message takes precedence over following; an explicitly followed conversation
can override a sender-wide ignore. Always ignore clears the selected thread's
Follow choice. Following removes Ignore for that selected message.

Followed conversations are checked in the rolling 15-day window even if they
are absent from the capped recent-mail sample. Missing conversations use a
bounded lookup of at most five messages per followed thread. Retrieval failures
are reported, not treated as proof that nothing happened. Following protects
that sender from reviewed sender-wide cleanup.

The server resolves actions against typed saved mail records; calendar IDs,
Teams IDs, links and assistant prose cannot authorize a mail change. Delete
and Tag re-read the current message, compare sender/conversation identity, and
reject drafts. Delete resolves the real Deleted Items folder and records the
new Outlook message ID. Original and moved IDs are excluded from future briefs.
Tag appends a category, with case-insensitive duplicate detection, and does not
create a master-category definition or color. Category names are limited to
80 characters by this app.

Preferences are stored in app data, separately from scan results, with caps of
500 ignored message IDs, 200 ignored senders and 20 followed conversations.
They are applied before source compaction, link extraction and assistant
summarization. Explicit source browsing and cleanup review remain available;
saved historical briefs are preserved. Preference snapshots are not copied
into source or assistant payloads. Ignore choices also filter newly collected
mail source results; explicit browsing does not bypass those choices.

Offline component and fake-Outlook tests cover source-bound approval, duplicate
submission, saved choices, restored briefs, dictation controls, category
preservation and recoverable moves. No real message was tagged or moved during
development. These new Outlook writes need owner-approved live verification
through the enabled app. Use **version → Sync** to apply v0.1.8.

## Limits

The app exposes source reads, personal briefs, meeting preparation and local
drafting through its background assistant. Sending messages, remote drafts,
record updates, uploads and sharing are not exposed in this version. Mailbox
writes are limited to the explicitly reviewed Inbox-to-Archive and mark-read
cleanup, selected email categories, reviewed moves to Deleted Items, and
individually reviewed meeting responses that satisfy calendar capacity checks.
These action routes are unavailable to assistant plans.

The upstream workflow includes confirmation-gated write operations, but upstream live
testing covered reads. Sends, remote drafts, updates, uploads, sharing changes,
Planner task content, and transcript access were not established by those
tests. The app's actual enabled operations and result validation define what
the UI may offer. No automatic schedule is created by this package.

Briefs use readable text excerpts rather than full HTML. Large attendee,
recipient and chat-member lists show a budgeted selection with original total
counts. Selected emails, meetings and messages keep their identifiers and
original source links. The result discloses shortened content; open the source
for complete text or participant lists.

No LICENSE, COPYING, or NOTICE file was found in either supplied source
worktree. Existing source text is preserved; this package does not invent an
upstream license or imply permission to redistribute outside its existing use.

## Local configuration and release checks

Keep deployment-specific URLs, tenant identifiers, credentials, and personal paths outside this repository.
Use the app configuration or documented environment settings. Keep local configuration in an ignored file or in the host credential store.
Do not place access tokens or passwords in `app.json`, sample data, tests, screenshots, or generated reports.

Before installation, install the declared dependencies and run the repository tests and manifest validation.
Use Kiro Crew's normal app update command so the host preserves application data and reloads its backend safely.
Keep runtime `data/`, browser profiles, account databases, and generated evidence separate from source code.

The release process publishes reviewed file snapshots with independent distribution history.
Only `latest` and `next` are maintained release branches. Do not mirror development history or private configuration into a distribution repository.

## Private integration settings

Set `M365_TENANT_ID` before a new Microsoft sign-in. Or store the value as
`m365.tenant_id` in `~/.config/kiro-crew/private-integrations.json`. Set
`KIRO_CREW_PRIVATE_CONFIG` to use another private JSON file. An environment
value takes priority. Restart the app after a tenant change.

The app does not assume a tenant. Without this setting, a valid saved
credential remains available. A new acquisition or forced renewal stops
before opening Chrome or deleting a saved credential. Existing Microsoft
permissions and consent requirements still apply. Keep the private file
outside the repository and limit file access to its owner.

Configure private service endpoints when those tools are used:

- `M365_SHAREPOINT_URL` or `m365.sharepoint_url`: the HTTPS SharePoint site root.
- `CONFLUENCE_BASE` or `confluence.base_url`: the HTTPS Confluence site root, without `/wiki`.
- `JIRA_BASE_URL` or `jira.base_url`: the HTTPS Jira site root.

No organization endpoint is built in. Missing endpoint settings stop new
cookie acquisition and preserve the saved file. The cookie service is
limited to the configured host. Public Microsoft service URLs and public
Microsoft application IDs remain in the authentication implementation.

This release applies reviewed portability and configuration patches to the
vendored code. Historical live checks below describe earlier releases; they
do not prove that this release can access a live account. See `docs/SNAPSHOT.md`.
