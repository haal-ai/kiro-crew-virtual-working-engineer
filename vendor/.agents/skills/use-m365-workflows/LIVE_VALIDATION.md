# Read-only live validation — 14 October 2026

## Correction to the initial Graph-only results

The first test used the Graph token captured from One Outlook Web and reported
several missing permissions. That was an incomplete evaluation of VWE. The
existing VWE Microsoft-client acquisition path supplies a different Graph grant
and a separate Outlook/Exchange grant. With those credentials, mail/calendar
reads worked through both Graph and Outlook REST, and channel-content reads
worked through Graph. No new app consent or permission escalation was used.

The workflow and shared platform were then corrected and retested through the
normal VWE auth facade, without injecting credentials from the test harness.

## Confirmed through the corrected workflow

- Email listing (five sampled messages), individual reading, search (three
  sampled results), and mail-folder listing.
- Calendar view (ten sampled events) and individual event reading.
- Contacts (two entries returned) and contact-folder listing (empty).
- Teams chats and group-message reads, team/channel listing and channel content.
- SharePoint site search (three sites), lists and pages (three sampled entries
  each), plus document-library browsing and work OneDrive search/metadata.
- Downloading a Markdown document and a PowerPoint linked in an accessible
  Teams chat, then extracting text in the test host for an agent brief.
- A daily brief with five emails, five events and two selected chat digests,
  and no source errors.
- Profile/directory lookup and online-meeting metadata.
- Planner plan discovery for three sampled teams returned no plans; this
  establishes successful plan discovery, not task-content access.

## Constraints and unverified operations

All sends/replies, remote draft creation, read-state changes, moves/deletes,
calendar responses/updates, record writes, uploads and sharing changes were
excluded. Test HTTP sessions rejected mutating requests. Auth-session and
encrypted local credential-cache maintenance were allowed.

Mail attachment content, shared/delegated mailbox/calendar access, Planner task
content (no sampled plans), and write operations remain unverified. The initial
Graph transcript endpoint required `OnlineMeetingTranscript.Read.All`, which
that credential lacked; alternate transcript/artifact paths were not evaluated.
The existing EWS rule and inbox read requests returned HTTP 403, while Outlook
REST read operations succeeded. Do not generalize one service's denial to VWE.

The final facade/routing test recorded eighteen read-only API requests and zero
mutations. An earlier service-specific test recorded nine read-only requests,
including the two EWS denials. The initial Graph-only results remain scratch
evidence but are superseded for the successful routes above.

## Implementation corrections

- Graph/Exchange audience selection is explicit; no arbitrary token fallback.
- Individual resource credentials are validated for expiry and requested scopes.
- Adding Exchange credentials preserves existing Graph credentials, including
  client-specific chat/meeting scopes, in the platform's encrypted store.
- Outlook REST JSON/OData fields use UpperCamelCase; results are normalized to the
  workflow's common shape. Literal filter values are preserved.
- Mail/calendar/contacts use Outlook REST; channels/sites/Planner use the
  appropriate Graph credential. Explicit Graph URLs retain Graph auth.
- Unsupported team/channel `$top` query options were removed, with local limits.
- Short rate-limit delays are respected, and download exceptions hide temporary
  redirect credentials.
- Daily briefs preserve available sources, report errors and omit chat system
  events; denied sources must never be reported as empty mail or calendars.

## Environment

Auth implementation lives in the isolated HAAL Platform branch
`vwe-service-credentials`; the VWE facade/routing changes are in
`vwe-microsoft-capabilities`. The VWE CLI was tested with `HAAL_PLATFORM_SRC`
pointing to that platform worktree's `src/`. Install/update Platform alongside
VWE before deploying these changes. The original checkouts were not modified.

The Mac's corporate SharePoint certificate was not trusted by the standard
Requests CA bundle. For testing, `REQUESTS_CA_BUNDLE` combined the normal public
roots with public certificates installed in macOS's System keychain. TLS
verification remained enabled; no system trust settings or private keys changed.
