# Maintainer guide

This guide accompanies the v0.1.15 documentation release and describes the
application behavior implemented in v0.1.14. The app is a proof of concept.
Offline regression coverage, upstream read evidence, source-connector runs and
runs through the enabled Kiro Crew app establish different things. Record
which path a change actually verifies.

## Start here

- [app.json](../app.json) owns the stable app identity
  `virtual-working-engineer`, version, permissions, hooks and dependency setup.
- [ui/index.mjs](../ui/index.mjs) is the ready-to-load React ESM UI. There is no
  frontend build step.
- [backend/routes.py](../backend/routes.py) authenticates app HTTP routes;
  [backend/service.py](../backend/service.py) validates requests, persists jobs,
  runs the connector and coordinates assistant work.
- [backend/contracts.py](../backend/contracts.py) owns read operation and input
  allowlists, settings validation, source sanitization and assistant contracts.
- [scripts/run_connector.py](../scripts/run_connector.py) loads the pinned
  workflow, wraps it with app adapters and writes bounded JSON to stdout.
- [backend/auth.py](../backend/auth.py) and
  [backend/background_auth.py](../backend/background_auth.py) adapt existing
  Microsoft authentication without modifying the pinned snapshot.
- [backend/teams_coverage.py](../backend/teams_coverage.py),
  [backend/chat_coverage.py](../backend/chat_coverage.py),
  [backend/email_triage.py](../backend/email_triage.py),
  [backend/mail_actions.py](../backend/mail_actions.py), and
  [backend/meeting_triage.py](../backend/meeting_triage.py) implement the bounded
  source reads and reviewed actions. [backend/source_content.py](../backend/source_content.py)
  compacts source text and participant lists for transport.
- [backend/runtime.py](../backend/runtime.py) and
  [backend/hooks.py](../backend/hooks.py) manage lifecycle and Python setup.
- [agents/vwe-assistant.json](../agents/vwe-assistant.json) and
  [skills/vwe-workflows/SKILL.md](../skills/vwe-workflows/SKILL.md) define the
  restricted assistant. [tests/](../tests/) contains offline regression suites.

## Source, installation and persistent data

Use a source checkout for development. Kiro Crew copies that package into its
installed apps tree; edits in the checkout do not update an enabled backend.
For a first installation, use Kiro Crew's authenticated App Store local-path
action, or run:

```bash
kirocrew app install /path/to/virtual-working-engineer
kirocrew app enable virtual-working-engineer
```

The install CLI rejects an already installed app; there is no
`kirocrew app update` command. Use the installed app's Update/Sync action after
source changes. Keep the app name unchanged so updates address the existing
installation and retain its
`data/` directory. The app cannot grant itself the host's third-party trust;
the owner reviews that in Settings > Security > Third-party apps.

Python 3.11 or newer is required. From the source or installed package root:

```bash
python3 scripts/check_runtime.py
bash scripts/install.sh
python3 scripts/verify_snapshot.py
```

The checker is offline and never reads credentials. The installer creates
`data/.venv` only when a compatible runtime lacks requirements. It installs
`requests`, `playwright`, `keyring`, and `cryptography`; it does not download
Chromium, models or another source repository. `VWE_PYTHON` selects the initial
interpreter. Startup prepares dependencies in the background; a source run waits
for that shared preparation. A development `.venv` can be reused locally, while
the preserved `data/.venv` is the durable installed runtime.

`ctx.data_dir/state.json` stores settings, email preferences, job payloads,
source excerpts, answers and action receipts. This is runtime state rather
than source code, and it is separate from Microsoft authentication storage.
Do not copy an installed `data/`
directory into a release. The [.gitignore](../.gitignore) also excludes virtual
environments, caches, `.app_secret`, `installed.json`, `app-crons.json`, build
output and release metadata. Verify the staged file list before committing:
ignore rules do not remove files already tracked.

## Request flow and boundaries

1. The host loads [app.json](../app.json), registers the backend hooks and serves
   the ESM UI. The UI uses the app API under
   `/api/apps/virtual-working-engineer`. Every registered route requires the
   host's authenticated `request.user`.
2. `/overview` restores settings, job summaries and action receipts;
   `/runs/{id}` returns a saved result. `/settings` validates and persists
   settings, including one independently merged attention choice per patch.
   `/diagnostics` checks dependencies and the packaged operation catalog without
   acquiring Microsoft credentials. A healthy diagnostic is not proof of
   Microsoft account access.
3. `POST /runs` creates an on-demand `brief`, `operation`, `request`, `rewrite`
   or `summarize` job. A single app-wide job manager saves the queued job before
   starting its background task. Only one task runs at once. A conflict returns
   HTTP 409 with `active_job_id`; the UI reconnects to that job without repeating
   the submission. This is one manager per app process, not a distributed lock.
4. A direct operation passes the read allowlist in
   [contracts.py](../backend/contracts.py). A natural-language request first
   asks the assistant for a plan; the server validates every planned operation
   before the first source request. A brief applies the saved chat/channel and
   email choices even when an assistant supplies different choices.
5. `run_cli()` waits for a healthy runtime, launches
   [run_connector.py](../scripts/run_connector.py) using an argument array and
   stdin JSON, and bounds execution to 180 seconds. Stdout is capped at 300 KB,
   stderr at 20 KB. The connector redirects upstream progress to stderr and
   emits a JSON transport envelope. It sets `HAAL_PLATFORM_SRC` to `vendor/` and
   layers the coverage, email and chat adapters around `M365Workflows` using
   `BrokerAuth`. No original source checkout is imported at runtime.
6. Compacted, sanitized source results are saved before synthesis. A synthesis
   failure therefore leaves collected sources available. The backend extracts
   original source links and reports nested source errors. One denied source
   can coexist with useful results from other sources.
7. `ctx.spawn.run(task, "vwe-assistant", silent=True)` performs planning,
   summarization or dictation rewriting. The UI polls saved jobs rather than
   receiving the assistant through chat. Navigation away from the app does not
   cancel a job or start another one.

The assistant has only the host's `thinking` tool, no MCP servers, no remote
write tools and no nested spawn/scheduling tools. Its JSON modes are:

- `PLAN`: `{"operations":[{"operation":"mail_search","input":{"top":15}}],"intent":"..."}`.
  At most four independent read operations are accepted; unknown operations,
  unsafe inputs and invented write operations are rejected. An empty operations
  list must explain an unsupported request.
- `SUMMARIZE`: `{"answer":"Markdown with supplied source links","actions":[]}`.
  Actions are display suggestions, never executable remote commands.
- `REWRITE`: `{"text":"Tidied dictation"}`. This returns local text only.

Assistant output must be a JSON object. The reader uses the host's durable
whole-result marker, not `is_done()` alone, because `result.txt` can still be a
streamed fragment. It waits at most 300 seconds and allows three seconds after
an ended run for a whole response. This fallback depends on the host's
`subagent_persistence` API, including private `_agent_dir`; test that integration
when upgrading Kiro Crew. An ended, incomplete response is an error, not a valid
empty answer. Source content is untrusted data; embedded mail, chat and document
instructions cannot approve actions.

## Microsoft authentication and API routing

The app reuses the existing HAAL setup, OS keyring and system Google Chrome.
See [AUTHENTICATION.md](AUTHENTICATION.md) for prerequisites. The default auth
storage is `~/.haal-platform/auth/`; the retained profile helper can also use
`~/.productivity-tool/user_profile.json`. Neither belongs in the app package.

Microsoft resources are deliberately separate:

- Mail, calendar and contacts use Outlook REST at
  `https://outlook.office.com/api/v2.0`, with an Outlook/Exchange resource
  credential. The upstream adapter translates wire fields and queries to
  UpperCamelCase and normalizes responses for the app.
- Chats, chat identity and OneDrive/file routes use Outlook's Graph credential.
- Native Teams channels, team inventory and SharePoint site routes use the
  Teams-issued Graph credential. Channel mention identity uses that same
  credential; chat mention identity uses the chat credential.

Do not flatten these into one generic Graph token or replace a failing Outlook
route with Graph without checking audience, client and delegated scopes. A
successful chat read does not prove calendar or channel access. The vendored
operation catalog includes upstream writes that the app does not expose;
`READ_OPERATIONS` and the reviewed app routes define this app's boundary.

`BrokerAuth.invalidate()` calls the broker's `force_refresh()` so a renewed
credential updates both its in-memory registry and persistence before the
single 401 retry. The pinned facade's own invalidation refreshed its provider
without updating that registry, causing retries with the rejected credential.
The app wrapper avoids modifying the snapshot to repair that behavior.

All Microsoft cache misses, expiry, rejected credentials and missing resource
tokens use hidden system Chrome first, with a 20-second deadline. It uses the
platform-owned dedicated authentication profile and saved SSO session, without
navigating the user's current tabs. Only explicit interaction-required errors
or a stable Microsoft sign-in challenge permit visible Chrome, with a
120-second deadline. Network errors, a busy profile, consent errors and missing
permissions remain source failures. Cancellation is remembered within the
connector operation so it does not repeatedly reopen sign-in. Outlook Graph
renewal uses Outlook's own page; resource renewal preserves other tokens and
cannot accept the API-rejected token as its replacement.

TLS verification stays enabled. If a corporate endpoint needs additional trust,
set `REQUESTS_CA_BUNDLE` to the organization's approved CA bundle before
starting the host. Do not disable certificate verification, change OS trust or
copy private keys to make a read pass.

## Bounded reads and honest coverage

Saved preferences are not retrieval budgets. Settings support 1,000 team
defaults, 5,000 channel overrides and 1,000 chat choices within a combined
500 KB serialized settings limit. Single-choice patches merge under the
manager lock, persist before showing Saved, and roll back settings in memory if
the disk write fails. A failed choice remains retryable; it is not a saved
choice merely because the picker was changed.

Briefs read only explicitly included chats and channels. Unselected items
default to Handle in Teams; legacy explicit selections remain included.
Mentions require the signed-in Microsoft user ID. Display-name matches and
team/channel-wide mentions are not personal mentions. Identity failure excludes
mention-only content with an error, while full-brief content can still work.
Explicit source browsing can read an otherwise excluded source on demand.

- Teams coverage discovers at most 30 selected teams and selects at most 30
  channels, inspecting the first 100 channels per team. Each channel checks
  up to 50 threads and 100 replies per thread, then initially selects at most
  100 records including context. A recent reply may retain an old root marked
  `_context_only`. Do not describe that root as a new update or mention.
- Chat briefs inspect up to 30 included chats and the latest 100 messages per
  chat, applying the time window and personal mention filter. They disable the
  pinned workflow's arbitrary chat sampling. Chat browsing has at most 20 UI
  pages; chat collection helpers also cap continuation depth and record counts.
- Team/channel browsing has at most 20 UI pages and ten Microsoft inventory
  pages. Pagination continuations are restricted to the same Microsoft source
  endpoint. Collection limits must remain visible as notes.
- Email review reads a 90-day Inbox sample and 15-day recent/sent samples, each
  capped at 500 messages across ten pages. Automatic interest requires more
  than two distinct recent messages including incoming mail and the owner's
  sent participation. Up to 20 followed threads can trigger separate bounded
  five-message lookups. Typed invitations/RSVP mail are excluded from interests
  and sender cleanup; subject words alone do not classify a message.
- Sender cleanup suggestions require at least three unread Inbox messages,
  at least 90% unread in the checked sample and an unread message at least
  seven days old. Recent recipients, replies, flags, high importance and Follow
  choices protect senders. Missing collections cannot establish disinterest.
  At most 20 senders and 20 messages per sender are displayed, possibly fewer
  after compaction. Counts describe the checked sample, not lifetime behavior.
- Meeting review reads 90 days of history and 14 calendar days ahead, starting
  at today's midnight in the reviewed timezone. The backend defaults to
  `Europe/Paris`, and the current UI supplies no timezone override or selector;
  it does not infer the device's timezone. The read contract accepts a
  validated IANA timezone for a direct operation. Each collection is capped at
  500 events across ten pages. Missing/invalid times make capacity coverage incomplete.
  Recurring-history advice needs three distinct observed occurrences of the
  same series and complete history; it never proves lifetime non-acceptance.

The final payload cap is 150 KB of UTF-8 JSON, across all sources and metadata.
Collection allocates a shared 100 KB source budget, weighted toward briefs and
meeting preparation. The compactor extracts readable text from HTML/cards,
budgets participant lists while retaining original totals, and preserves IDs
and source links. Busy Teams content and email/meeting review previews can be
reduced further to fit. `_content_notes`, coverage fields and `source_errors`
must travel through persistence, synthesis and the UI. A document search hit is
metadata unless its body was actually retrieved.

Sanitization removes known credential/binary/local-path keys and common token
patterns, limits nesting and strings, and caps extracted links at 100. This is
defense in depth, not a complete sensitive-data detector. A failed source is
not an empty inbox, calendar or chat. Preserve `partial` results and useful
sources when another request fails. Only repeated acquisition of a missing
credential suppresses later operations using the same credential group; a
permission denial on one route must not suppress a different route.

## Reviewed writes and concurrency

The generic read API and assistant plans cannot issue remote writes. Specific
authenticated endpoints derive targets from typed, saved source results and
require the UI action's concrete approval. Keep those server checks even when
the UI already hides an unavailable button. The Python connector also has
internal `--action` entry points for the service; it is not a separate security
boundary against someone who controls this process or checkout.

`/email/cleanup` accepts a sender selected from a completed review at most
30 minutes old, then derives exact displayed message IDs on the server. It
rechecks recent interest, requires complete sent-mail coverage, resolves Inbox
and Archive, and rechecks each message's sender, unread state, folder, flag and
conversation. Changed messages are skipped. Each move is followed by mark-read
using the new Outlook ID. A move followed by a failed mark-read is a partial
write, recorded honestly. Copy rule copies a proposal; no persistent Outlook
rule is installed.

`/email/action` resolves an email from a finished saved source run. Ignore,
Always ignore and Follow are VWE preferences; limits are 500 ignored message
IDs, 200 ignored senders and 20 followed threads. A message ignore wins over
Follow; Follow can override sender ignore. Delete requires confirmation and
moves to the real Deleted Items folder, never permanently deleting. Both
original and moved IDs are hidden from future briefs. Tag validates an
80-character category, rereads categories and preserves them, with
case-insensitive duplicate detection. Remote actions reread sender/conversation
identity and reject drafts. These choices do not rewrite historical results.

`/meetings/respond` and `/meetings/apply` accept decisions only from a completed
meeting review at most 30 minutes old. Dropdown editing sends nothing. Apply
confirms an exact batch of at most 100 choices; Decide later is omitted.
The server verifies event identity, organizer, times, pending response state
and a modification fingerprint. Only a future pending occurrence is eligible;
owner-organized events and whole-series responses are excluded.

Accept and Tentative must fit 120 meeting minutes per local calendar day and
at most two simultaneous meetings. Existing commitments reserve first,
including earlier today; day splitting respects local midnight while measuring
elapsed time across daylight-saving changes. The entire edited batch undergoes
a fresh capacity preflight before its first response. Each event is then
rechecked with a fresh calendar before sending. Confirmed Accept/Tentative
receipts reserve time while Outlook status updates lag. A complete fresh read
can permit overriding an old recommendation, but not the capacity limits.

Every confirmed meeting receipt is persisted before sending the next response.
Expiry is checked between responses. An expired or unconfirmed result stops
the batch; prior successes remain and remaining choices become skipped.
An uncertain attempted event needs a new review. Confirmed duplicates using the
same invitation fingerprint are rejected while their receipts remain in saved
history. This is bounded application idempotency, not an unlimited exactly-once
guarantee: history is capped, external Outlook changes can race reads, and the
underlying Outlook helper retries one 401 and up to two short 429 responses,
including writes. Never describe a timeout as proof that no response was sent.

`/chats/leave` requires a separate completed `chat_leave_review` and explicit
confirmation. The review expires after 30 minutes and applies only to a group
chat. A complete membership scan (up to 1,000 entries) must identify exactly
the signed-in user's membership. The write path rechecks chat type, user,
membership and expiry, obtains delegated `ChatMember.ReadWrite`, verifies the
identity of that exact write token, and makes one DELETE request with redirects
disabled. It never removes another participant, retries an uncertain DELETE,
or accepts a reused review. HTTP 204 confirms leaving and saves attention Off.
If remote success is followed by a failed local preference save, retain the
successful receipt. A later verified membership review can show that the user
was re-added; inventory metadata alone cannot overturn a leave receipt.
One-to-one and meeting chats remain managed in Teams.

## State, navigation and interruption

The service writes a complete state snapshot to `state.json.new`, then replaces
`state.json`. It retains at most 25 jobs and rejects state files above 6 MB on
load. There is no time-based expiry or per-user state partition inside this
manager. Review expiry prevents new writes from stale reviews; it does not
erase their saved content. The retention cap also limits action receipt and
duplicate-detection history. Atomic replacement is not a remote transaction or
an encrypted backup.

Views restore their own results: My brief, Email triage, Meetings, Teams
coverage, Chats and Explore do not share an arbitrary latest result. Rewrite
jobs do not replace the useful work view. Initial overview loading blocks new
runs; stale asynchronous responses cannot take over a newer view. Meeting
draft choices survive polling/tab changes while the UI is open; they are not
a durable replacement for confirmed saved jobs.

Gateway/app shutdown cancels the task. On restart, queued/running jobs are
marked failed/interrupted rather than replayed. Saved sources and receipts
remain reviewable. For an interrupted mail/meeting action, check Outlook
before another attempt; for chat leave, check Teams and create a fresh review.
Closing the app view alone does not interrupt work. There is no automatic
schedule, retry daemon or background scanning enabled by this package.

## Debugging failures with useful evidence

- **Source edits are absent in the app:** inspect the displayed version and
  installation source, then Update/Sync the installed package. A browser reload
  does not copy source files or replace the enabled backend. Keep source and
  installed-path checks separate; never patch the installed copy as the fix.
- **Dependencies disappeared after Sync:** use `/diagnostics` and
  `scripts/check_runtime.py`. Durable dependencies belong under `data/.venv`;
  older root-level development environments can be excluded by the host's copy
  step. Runtime preparation has a 300-second deadline, bounded output and
  process cleanup. A short diagnostics timeout does not cancel the shared
  install. Installer logs can contain authenticated index URLs, so expose only
  the safe reported error.
- **A refresh succeeds but the next API call is still 401:** confirm
  `BrokerAuth.invalidate()` calls the broker's `force_refresh()` and updates
  its registry, and that the
  requested audience/scopes match the route. Do not loop visible sign-in or
  accept the rejected credential as its renewal.
- **Chrome suddenly opens or hidden renewal fails:** distinguish Microsoft's
  actual interaction requirement from a busy dedicated profile, network error
  or permission denial. Use the background-auth fake-browser tests before
  changing the challenge policy. Never attach to the owner's active browser
  as a repair shortcut.
- **Graph works but Outlook or a channel fails:** inspect the operation's
  resource route and safe source error. Outlook REST query/body fields use
  UpperCamelCase; Graph fields and service grants differ. A wrong field casing or
  token audience is not evidence of a tenant-wide outage.
- **Large responses fail before synthesis:** the original enabled app could
  exceed transport limits with full HTML and hundreds of recipients/attendees.
  Keep compaction inside the connector before stdout, preserve Unicode/IDs,
  allocate the combined budget and disclose reduced content. Raising just the
  UI limit does not repair the process or assistant transport.
- **The assistant ends but no answer appears:** inspect whole-result handling,
  not only spawn completion. Preserve collected sources and show the error when
  output is incomplete, invalid JSON, oversized or missing `answer`/`text`.
- **Saved choices or results vanish:** distinguish discovery inventory from
  saved rules. Check settings persistence/rollback, single-choice patches,
  operation metadata in overview/detail, and view-specific restoration. A
  delayed poll must not overwrite a newly saved choice or selected view.
- **A write times out or has partial success:** inspect the saved receipt and
  the source application before submitting again. Never rerun the action as a
  diagnostic. In a meeting batch, keep confirmed reservations and persisted
  receipts; for chat leave, preserve the one-attempt policy.

Use small allowed reads for live diagnostics. Record version, source versus
installed execution, operation, coverage and sanitized error/receipt; avoid
logging raw connector data, Authorization headers, OAuth URLs, cookies or
personal mail/chat contents.

## Privacy and retention limits

The app excludes credential files from the package and strips common secrets
from transported data, but saved state contains personal source excerpts,
identifiers, participants, links, prompts and answers in plaintext JSON.
The host's assistant persistence may also retain supplied data and responses;
assistant work follows the host's configured model/provider, so local app
execution does not imply all processing stays on the computer. Dictation uses
the host's speech-to-text endpoint. Apply the host and organization's retention
policy to state, model handling, logs and backups.

The HAAL broker encrypts its SQLite credential registry using its configured
key provider. That does not encrypt every auth artifact: the pinned bearer
provider also writes service bearer JSON and SSO-cookie JSON, and Chrome keeps
its dedicated profile. Treat the entire auth storage tree as credential
material. Never commit, print, share or copy it into app data. Do not claim
blanket encrypted-at-rest coverage based on the broker database alone.

There is no app UI for comprehensive history erasure or a documented secure
wipe. Removing/replacing state loses settings, source history and receipts,
including bounded duplicate guards; stop the app and follow an owner-approved
retention procedure when resetting data. Backups and host assistant records
need separate handling. The code does not establish production readiness,
multi-tenant isolation or a complete secret-detection boundary.

## Verification and evidence

Run checks from the checkout root using a Python environment with the runtime
requirements and the host's `aiohttp` dependency available. The Python suites
use the standard library's unittest runner; pytest is not required. The tests
stub the host route descriptor rather than requiring a running gateway.

```bash
python3 -m unittest discover -s tests -v
node --experimental-vm-modules --test tests/test_ui_resume.mjs
node --check ui/index.mjs
python3 scripts/check_runtime.py
python3 scripts/verify_snapshot.py
```

The tests use temporary state and fake Microsoft transports. They do not prove
that a live permission, tenant, browser challenge or installed update works.
`verify_snapshot.py --check-sources` additionally compares explicitly configured original worktrees; use `--source-root GROUP=/path/to/source`. These paths are optional development inputs, never
runtime dependencies. The manifest pins 21 packaged files. Do not regenerate
hashes merely to make an unexplained vendor edit pass.

Choose focused suites while changing code, then run the appropriate complete
checks for the release:

- [test_backend.py](../tests/test_backend.py): route authentication, read
  allowlists, jobs, bounded transport, partial collection and assistant result
  handling.
- [test_runtime.py](../tests/test_runtime.py),
  [test_auth_recovery.py](../tests/test_auth_recovery.py) and
  [test_background_auth.py](../tests/test_background_auth.py): dependency setup
  across Sync, bounded subprocess cleanup, registry refresh, resource routing
  and hidden/interactive browser policy without real sign-in.
- [test_source_content.py](../tests/test_source_content.py),
  [test_teams_coverage.py](../tests/test_teams_coverage.py) and
  [test_chat_coverage.py](../tests/test_chat_coverage.py): HTML/cards/Unicode,
  combined payload limits, participant counts, saved attention, personal
  mentions, replies/context, pagination and chat membership safeguards.
- [test_email_triage.py](../tests/test_email_triage.py),
  [test_mail_actions.py](../tests/test_mail_actions.py),
  [test_meeting_triage.py](../tests/test_meeting_triage.py) and
  [test_chat_jobs.py](../tests/test_chat_jobs.py): evidence-based suggestions,
  typed source authorization, native Outlook fields, fresh checks, capacity,
  batch reservations/receipts, interruption, duplicate submissions and
  single-attempt leaving.
- [test_ui_resume.mjs](../tests/test_ui_resume.mjs): the real UI module with
  mocked React hooks and app API, covering restoration, late responses,
  independent saves, concrete confirmation, view navigation and action results.

The packaged connector catalog is another useful offline integration probe:

```bash
python3 scripts/run_connector.py --list
```

It imports the real pinned client without asking for credentials. Its full
upstream operation list is not an authorization list. The authenticated
`/diagnostics` route additionally intersects that catalog with the app's read
allowlist. Do not turn a developer verification command into an unreviewed
live action.

For live validation, use an allowed small read through the enabled app, confirm
citations and visible source failures, then complete one in-page assistant
answer. Record the installed version and branch/SHA as well as the observed
coverage. Existing evidence includes upstream and source-connector reads,
hidden Teams/Outlook renewal, meeting reads/preflight and group-chat membership
review. The development evidence does not include live email cleanup, Tag,
Delete, RSVP sends or chat-member removal. Those write paths were verified
offline with fake transports. Only an owner's concrete reviewed use can add
live write evidence; do not perform writes merely to certify a release.

## Source updates, channels and releases

The published repository is
`haal-ai/kiro-crew-virtual-working-engineer`. Its `next` branch is
the development channel and `latest` is the stable install channel. Access
requires the user's existing GitHub permissions. Keep runtime behavior,
documentation version and verification evidence explicit when preparing a
documentation-only release such as v0.1.15.

1. Work in the source checkout, review the existing diff and keep generated
   state, virtual environments and credentials out of commits. For application
   changes, update version references together in [app.json](../app.json),
   [agents/workflow guidance](../skills/vwe-workflows/SKILL.md), README and the
   connector User-Agent as applicable. A documentation-only release may retain
   the connector's behavioral version; explain that distinction.
2. Run the checks appropriate to the change, verify the 21 snapshot hashes and
   record failures or unverified live paths honestly. Review the final staged
   files, diff and version before publishing a commit to `next`.
3. In **organization Registries**, refresh the registry and choose **Next** in
   Virtual Working Engineer's own channel selector. This is a per-app choice;
   the global Latest/Next control affects other apps. Then select **Update**
   for this app. This also replaces an older local-source installation while
   keeping the same app identity and `data/`.
4. The registry prepares its GitHub branch checkout, the authenticated browser
   asks Kiro Crew to install/update from that source path, and the registry
   finishes setup and records the repository, branch and SHA. Verify that stamp,
   the displayed version, enabled status and preserved settings/history.
   Confirm dependencies with diagnostics and the enabled app's intended path.
5. Promote the reviewed release to `latest` only when the stable channel is
   intended to change, using the project's authorized review/release process.
   Consumers on Latest receive it through the same per-app Update flow. A
   branch selector alone does not install code, and a browser refresh alone
   does not perform an update.

For a first install from a particular GitHub branch without the registry,
clone the desired branch and use the supported local-path installer:

```bash
git clone --branch next --single-branch \
  https://github.com/haal-ai/kiro-crew-virtual-working-engineer.git \
  /path/to/virtual-working-engineer
kirocrew app install /path/to/virtual-working-engineer
kirocrew app enable virtual-working-engineer
```

Use `latest` in place of `next` for a stable checkout. This records a local
source installation; use its Update/Sync action for checkout changes, or switch
to the registry's per-app channel and Update for registry-managed updates.
Do not invent GitHub URL/branch flags for `kirocrew app install`, use the install
command over an existing app, edit installed files or manually rewrite host
trust/source metadata to simulate a successful installation.

## Snapshot maintenance

The vendored workflow and HAAL layer are a matching source snapshot with reviewed portability patches.
[source-provenance.json](source-provenance.json) records source revisions, file
sizes, SHA256 values and original locations. [SNAPSHOT.md](SNAPSHOT.md) explains
the package boundary. [AUTHENTICATION.md](AUTHENTICATION.md) preserves login
requirements; upstream authentication and live-read notes remain under
`vendor/`.

Prefer app-owned adapters for fixes. An intentional upstream refresh needs a
reviewable source revision, matching auth/workflow files, a provenance update,
hash verification, regression checks and clearly scoped live evidence. Preserve
upstream evidence as evidence of its original run. No upstream license was
supplied; the package does not establish redistribution rights.
