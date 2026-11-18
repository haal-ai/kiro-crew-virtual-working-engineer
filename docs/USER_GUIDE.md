# Virtual Working Engineer user guide

Virtual Working Engineer (VWE) 0.1.15 is a **proof of concept** for reviewing
Microsoft 365 work in Kiro Crew. It runs when you ask, saves its results locally,
and creates no automatic schedule. Read the coverage notes and open the linked
originals before acting on a summary.

Recorded live checks cover source reads and background sign-in renewal in the
existing Mac/Chrome environment; the owner has also confirmed a working brief
in the enabled app. Offline tests cover workflows and confirmation checks.
Other operating systems and real Outlook or Teams changes are not established
by that evidence. Development checks did not send meeting responses, tag or
move real mail, or leave a group chat. See [the validation record](../README.md)
and [snapshot scope](SNAPSHOT.md).

## Get started

1. Open **organization Registries**, refresh the organization registry, and install
   **Virtual Working Engineer**. The private package uses your existing organization
   GitHub access. Installation prepares its dependencies automatically.
2. Enable **virtual-working-engineer** in Kiro Crew. If Kiro Crew reports that
   the app is untrusted, review it in **Settings > Security > Third-party apps**.
3. Open **Working Engineer**. Keep your existing Microsoft 365 sign-in and
   account access available; VWE does not ask you to paste credentials.

The app needs system Google Chrome and the existing Microsoft authentication
setup, including access to the operating system keyring. Installation prepares
the app's Python dependencies. It does not install a Microsoft account or grant
access to additional sources.

VWE tries to renew Microsoft sign-in in a hidden Chrome window first. If
Microsoft requires sign-in or MFA, complete the visible authentication window.
It allows up to two minutes. Routine renewal uses the dedicated authentication
profile and does not navigate your existing tabs. A cancelled sign-in can be
retried with a new app run. Network and permission failures appear as source
errors and do not automatically open a visible sign-in window.

See [authentication help](AUTHENTICATION.md) for prerequisites and
[the project README](../README.md) for installation and update details.

For an existing installation, use **Update** on the app in **organization
Registries**. The app's channel selector chooses **Latest** for the stable
channel or **Next** for development updates. Reloading the app page alone does
not install an update. Updates preserve app data, including saved choices and
history.

## Build and return to a brief

1. Open **My brief**.
2. In **Your brief sources**, choose **Email**, **Calendar**, and **Teams** as
   needed. Keep at least one selected. These settings save automatically.
3. Choose a **Time window** of 1, 3, 7, or 14 days. Email interests and invitation
   review have their own windows, described below.
4. Select **Build my brief**. Read the summary, expand its source sections, and
   use **Open original** links to check the full material.

After a completed run, **Refresh my brief** collects fresh information. Use it
after changing sources or attention choices; a saved brief keeps the information
and choices used when it ran. Large messages and participant lists may be
shortened. Notes identify omissions, and the originals contain the full content.

Work continues in the background when you switch views or leave the app.
Reopening restores active work, or the latest saved result. **History** lists
recent work with its time and status; select an entry to reopen it.
**View progress** returns to an active run. Each view restores its own results;
opening a view does not start a new scan. If the Kiro Crew gateway shuts down,
an active run can be interrupted and must be started again.

## Choose Teams and chat attention

**Teams coverage** controls teams and channels. **Chats** controls conversations
separately. Both use these choices:

- **Handle in Teams** leaves the source out of automatic briefs.
- **Mentions of me** includes messages with a direct mention of your Microsoft
  user ID. A matching display name or a whole-team mention does not qualify.
- **Include in brief** includes recent messages even when nobody mentions you.

In **Teams coverage**, select **Browse teams**, choose a default for a team,
then **Browse channels** to make channel exceptions. A channel uses its team's
default until you choose an exception. Select **Use team setting (…)** to
remove that exception. **Saved choices** counts stored team defaults and
channel overrides; **Available teams** describes the current inventory page.
Use **Next teams** or **Next channels** to browse later pages when offered.

In **Chats**, select **Browse chats**, then choose attention for each
conversation. Use **Next chats** for later pages. For a known conversation,
paste its Teams chat link under **Find a specific chat**, then select
**Find chat**. **Read chat** opens its messages without adding it to your brief.

Unselected teams and chats default to **Handle in Teams**. Existing explicitly
selected conversations remain included. Each choice saves separately. Wait for
**Saved**; if **Not saved** appears, use **Retry save**. A failed change keeps
the previously saved value. Keep **Teams** on in **Your brief sources** and
select **Refresh my brief** to use the saved choices.

Attention settings do not change Teams membership or messages. You can still
read a chat or channel on demand when its attention is **Handle in Teams**.
Mention-only channel reads include direct mentions in replies; an older parent
message may appear as **Thread context**. If VWE cannot establish your identity
for mention matching, it reports the error instead of guessing.

Saved settings support up to 1,000 team defaults, 5,000 channel exceptions, and
1,000 chat choices within a combined 500 KB storage limit. Reading has smaller limits:
a brief checks up to 30 selected teams, 30 channels, and 30 included chats.
Channel discovery checks the first 100 channels per team. Channel reads check
up to 50 recent threads and 100 replies per thread, initially retaining up to
100 message records per channel; brief reads check up to 100 messages per chat.
Content limits can reduce the final selection further. Read the limit notes
and open or read the affected source separately for the remaining information.

## Leave a group chat

1. In **Chats**, find the group and select **Review leaving chat**. This reads
   the chat and checks your own membership without changing it.
2. Check the reviewed group and the effect of leaving. The review is valid for
   30 minutes. Select **Confirm leave chat** only when you want to remove
   yourself from that group in Microsoft Teams.
3. Read the result. A confirmed leave stops including the chat in future briefs.
   Someone may need to add you again to return.

This action removes only your membership. One-to-one and meeting chats are
managed in Teams. Changing attention never leaves a chat. Microsoft must allow
the membership change; if permission is missing, VWE reports it. If the outcome
is uncertain, check Teams and review again before retrying. VWE does not
automatically repeat an uncertain leave action. **Check membership again** can
check a chat after a recorded leave.

## Review email

Open **Email triage** and select **Review my email**. Opening the view later
restores that saved review; select **Review my email** again for a fresh scan.

The scan checks up to 500 messages across at most 10 pages in each collection:
90 days of Inbox mail, 15 days of recent mail, and 15 days of sent mail. It
highlights conversations with more than two distinct messages in 15 days,
including incoming mail and a reply from you, plus conversations you explicitly
follow. Microsoft-identified meeting invitations and RSVP messages are reviewed
in **Meetings** instead.

Sender suggestions need at least three unread Inbox messages, at least 90%
unread in the checked sample, and an unread message at least seven days old.
Recent replies, recent recipients, flagged or high-importance mail, and followed
conversations protect senders from cleanup suggestions. Current read status
does not establish that you have never read or cared about a sender's mail.
Failed reads suppress sender suggestions.

The review shows up to 20 active conversations and 20 sender suggestions, with
up to 20 cleanup messages per sender. Content limits can reduce those previews.
Counts describe the larger checked sample. Review the source links and coverage
notes; this is not a complete history of your inbox or reading.

**Copy rule** copies a proposed rule for future mail from that exact sender:
move it to Archive and mark it read. You must create or maintain the rule in
Outlook yourself. VWE does not create Outlook rules.

For existing messages, select **Review cleanup**, inspect the exact list, then
select **Archive and mark read** to approve that set. This changes Outlook and
the saved scan must be no more than 30 minutes old. Run **Review my email**
again if it expires. Before acting, VWE checks recent mail again and skips
messages whose sender, unread state, folder, flag, or conversation interest has
changed. The result lists moves, read-state changes, skips, and failures. A move
can succeed while marking it read fails; check the reported outcome in Outlook.

## Use actions on an email

Expand a brief's email sources or read an email in **Explore** to use its
source card. Each action applies to that saved email or its identified
conversation or sender:

- **Ignore** hides that one message from future VWE briefs and filtered mail
  results. It leaves Outlook unchanged. **Undo ignore** restores it.
- **Always ignore** hides mail from that exact sender in future VWE results.
  It saves an app preference and creates no Outlook rule. **Stop ignoring
  sender** restores it.
- **Follow** follows that conversation in VWE, even below the automatic
  three-message threshold. VWE still checks only the rolling 15-day window,
  using up to five messages per followed thread when it is absent from the
  recent sample. **Unfollow** stops following. It does not send a message.
- **Tag** lets you type or dictate an Outlook category name, up to 80
  characters. **Apply category** adds it to that email while preserving its
  existing categories. It does not create a category color or master definition.
- **Delete** opens a review of the subject and sender. **Move to Deleted
  Items** confirms a recoverable Outlook folder move. **Cancel delete** closes
  the review. This is not permanent deletion.

Ignore for one message takes precedence over Follow. Following removes Ignore
from the selected message and can override Always ignore for that conversation.
Always ignore removes Follow from the selected conversation. Following also
protects its sender from sender cleanup.

**Saved email choices** in **Email triage** lets you **Restore sender**,
**Stop following**, or **Restore email**. Limits are 500 ignored messages,
200 ignored senders, and 20 followed conversations. These preferences affect
new reads and briefs; historical results remain saved. Check each action's
status before acting again. Changes to Outlook require the direct controls
above; a request to the assistant cannot perform them.

## Review meeting invitations

Open **Meetings**, then **Review invitations**. The review checks 90 days of
calendar history and 14 local calendar days ahead, with up to 500 entries and
10 pages per collection. It shows the reviewed time, coverage errors, reasons,
and **Projected daily load**.

Recommendations use simple rules: a specific one-off subject and agenda can
suggest Accept; a vague invitation, especially with at least ten attendees,
can suggest Tentative. A recurring invitation can suggest Decline when at
least three distinct occurrences of that series were observed without an
acceptance in the 90-day history and the history check was complete. Missing
history does not establish that you never accepted a series.

Each **Your decision** starts with its recommendation. Choose **Accept**,
**Tentative**, **Decline**, or **Decide later**. Editing a choice sends nothing;
Decide later sends nothing. Select **Apply decisions**, review the exact
meetings, times, organizers, and responses, then select **Send N responses** to
confirm. **Cancel decisions** returns without sending.

VWE checks a limit of 120 meeting minutes per day and two simultaneous meetings.
The current app uses **Paris time (Europe/Paris)** for calendar day boundaries;
there is no timezone selector in this version. Accept and Tentative both reserve
time. Existing accepted, tentative,
and owner-organized commitments reserve capacity first, including meetings
earlier today. Meetings you organize keep priority and cannot be answered here.
Existing overload is disclosed; VWE does not reschedule it. These limits apply
to responses sent through VWE, not changes made elsewhere in Outlook.

Your edited choices are checked together, then each response is checked again
against the current invitation and calendar before sending. An incomplete
calendar check blocks Accept and Tentative. Responses apply to individual
pending future occurrences, not a whole recurring series. Existing responses
are preserved. Results distinguish sent, failed, and skipped decisions.
If a response is interrupted or unconfirmed, check Outlook before reviewing
invitations again. VWE does not automatically replay the batch.

## Explore and ask the assistant

In **Explore**, select **Email**, **Calendar**, **Teams conversations**,
**Teams channels**, **OneDrive files**, **SharePoint sites**, or **Contacts**,
then **Read sources**. Type a query for email, files, or sites. An empty email
query shows recent mail. Calendar browsing covers the next seven days. Use
the returned controls to read email or conversations, browse channels, sites,
and lists, or **Prepare meeting**. **Find a document** opens OneDrive search.
Document search results can be metadata rather than document contents.

For a request such as "What should I prepare for this week?", type in the main
request box and select **Ask my assistant**. It reads a bounded selection of
supported sources and returns an answer with links. It can write a local reply
draft in the answer. It cannot send the draft, create remote drafts, upload,
share, or carry out the reviewed Outlook and Teams actions for you.
**Summarize results** can summarize a completed source read.

Use the microphone's **Dictate** control in a supported input to speak instead
of typing. Allow microphone access, then select **Stop recording** when done;
recording also stops after 90 seconds. VWE transcribes and tidies the text.
Review and edit it before selecting an action. Dictation alone does not submit
the request. If tidying fails, the transcript stays available. You can always
type when microphone access or transcription is unavailable.

## When information is unavailable

Source errors and coverage notes explain missing information. Available results
are preserved when another source fails. Missing access does not mean an empty
inbox, calendar, or channel.

- For a Microsoft sign-in challenge, complete the app's visible sign-in window,
  then retry the read if needed. If you cancelled it, start a new run.
- For denied access or missing permission, check that you can open the source
  with the same account in Microsoft 365. Different sources can require
  different existing permissions, so one working source does not prove access
  to another. The app does not grant those permissions.
- For a network failure or busy authentication profile, resolve the reported
  issue and retry. These failures do not by themselves open visible sign-in.
- For dependency or Chrome errors, check the prerequisites in
  [authentication help](AUTHENTICATION.md) and the setup steps in
  [the README](../README.md#prepare-dependencies).
- For sampling or shortened-content notes, read the affected source separately
  or open its original. A narrower brief window may reduce the amount to read.
- If the assistant fails, the collected source results remain available.
  Inspect them and retry the request or **Summarize results** when available.

After fixing a source issue, run the review or **Refresh my brief** again.
Saved results do not update themselves.
