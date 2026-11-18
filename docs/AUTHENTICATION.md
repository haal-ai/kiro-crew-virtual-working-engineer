# Existing Microsoft 365 authentication

This app reuses the updated VWE authentication facade and its matching vendored
HAAL Platform broker. It does not introduce a new login service or ask the user
to copy credentials into the app.

## What must already be available

- A user account with access to the Microsoft 365 sources being requested.
- Python dependencies from the app's `requirements.txt`.
- The existing HAAL Platform authentication setup, including its operating
  system keyring access. The broker's default credential storage location is
  `~/.haal-platform/auth/`; this package does not copy that directory.
- System Google Chrome, controlled through the existing Playwright dependency.
  No separate Chromium browser is downloaded by this package.

## Background renewal and sign-in

The app renews credentials in hidden Chrome first, using the platform-owned
authentication profile and its saved SSO session. Routine renewal does not
change desktop focus or navigate an existing user tab. Background attempts
have a 20-second deadline.

A visible Chrome window opens only when Microsoft explicitly requires
interaction or displays a stable sign-in challenge. Complete SSO or MFA in
that window. The app allows up to 120 seconds and closes its own authentication
window afterwards. A cancelled sign-in is not reopened repeatedly within the
same connector operation; a new app run can try again.

Connectivity errors, busy authentication profiles, missing permissions and
unusable credentials alone do not establish a need for user interaction.
Those failures remain source errors, without bringing a browser forward.

The retained VWE profile helper also references
`~/.productivity-tool/user_profile.json`. The package includes no account
profile, credential store, cookie file, private key, browser profile, or other
runtime data. Authentication and broker-managed credential-cache updates stay
in their existing locations.

## Resource credentials

The facade keeps the existing Graph and Outlook/Exchange credentials separate.
The workflow chooses its credential by resource and operation. A token working
for chat or files is not assumed to cover mail, calendar, or channel content.
The source broker uses the existing SSO/grants and does not request new consent
or escalate permissions.

The vendored `AUTH_REQUIREMENTS.md` documents the operation-specific permission
families. The vendored `LIVE_VALIDATION.md` records source workflow results and
their unverified operations. These are source evidence, not an app-install or
app-readiness certificate. An unavailable source must be reported as an error,
not silently rendered as an empty inbox, calendar, or channel.

## TLS

TLS verification remains enabled. The source live test needed a CA bundle that
combined public roots with public certificates in the Mac's System keychain
for corporate SharePoint. If this machine needs that same trust chain, supply
its existing approved CA bundle through `REQUESTS_CA_BUNDLE`. The package does
not change operating system trust or extract private keys.

## Live validation

1. Enable the installed app through the owner's authenticated Kiro Crew app
   management surface.
2. Use a small read-only email/calendar retrieval or a specific Teams channel
   and SharePoint/OneDrive search for which the account already has access.
3. Confirm that the response includes source references and that denied sources
   appear as explicit errors.
4. Complete one brief through the app's own background assistant and confirm
   that its result appears inside the app.

Do not use sends, deletes, uploads, or sharing changes as a validation probe.
Completion means both the data retrieval and the enabled-app result path worked.
