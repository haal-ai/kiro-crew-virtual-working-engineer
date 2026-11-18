# Microsoft 365 resource access requirements

The CLI uses service-specific credentials cached by HAAL Platform. Outlook REST
(`outlook.office.com/api/v2.0`) requires an Exchange/Outlook-audience credential;
Graph (`graph.microsoft.com`) requires a Graph-audience credential. Graph tokens
issued to different Microsoft clients can have different permission sets. In
the live test, the first captured One Outlook Graph token did not expose mail,
calendar or channel content, but the existing VWE Microsoft-client grants did.
Those initial Graph errors were not evidence that VWE could not do the work.

`auth_diagnostics` accepts `service=outlook` or `service=teams` and decodes the
available JWT claims locally, returning audience, client ID, expiry and scopes;
it never returns the token. JWT claim
decoding is diagnostic only and does not validate the token signature. A
successful request still depends on endpoint support, tenant policy, user
access, and consent. A 403 means the current token/account cannot perform that
operation through that particular credential/service; it does not establish
that another already-authorized VWE service cannot do it. The platform's
resource acquisition uses existing SSO and `prompt=none`; it does not attempt
new consent or scope escalation. Tokens are persisted by the encrypted broker.

Mail, mail folders/drafts/attachments, calendar events and contacts use Outlook
REST with UpperCamelCase wire fields. Channel content, sites and Planner use the
appropriately issued Teams Graph credential. Chat, file and meeting metadata
queries retain their separate Graph credential. Free/busy uses Graph. EWS is
also present in the existing VWE tools but returned HTTP 403 in this test; that
does not affect the working Outlook REST route.

Use the narrowest delegated permissions that cover the operations actually
enabled. Common Graph permission families are:

| Capability | Typical delegated permissions |
|---|---|
| Email read/search, folders, attachments | `Mail.Read` |
| Email draft, move/read-state changes | `Mail.ReadWrite` |
| Send approved email draft | `Mail.Send` |
| Calendar search/read | `Calendars.Read` (shared calendars may require `Calendars.Read.Shared`) |
| Calendar event writes / RSVP | `Calendars.ReadWrite` (shared calendars may require `Calendars.ReadWrite.Shared`) |
| Free/busy lookup | `Calendars.Read` or `Schedule.Read.All`, depending on the endpoint and users requested |
| Contacts | `Contacts.Read`; contact writes require `Contacts.ReadWrite` |
| Organization directory lookup | `User.ReadBasic.All` or a more privileged directory permission, depending on selected fields |
| Teams chats | `Chat.ReadBasic`, `Chat.Read`, and write permissions such as `ChatMessage.Send` / `Chat.ReadWrite` as needed |
| Teams channels | `Team.ReadBasic.All`, `Channel.ReadBasic.All`, `ChannelMessage.Read.All`; writes may require `ChannelMessage.Send` or `Channel.Create` |
| Planner | `Tasks.Read` / `Tasks.ReadWrite`; discovering plans may also require group access such as `Group.Read.All` |
| OneDrive / SharePoint files | `Files.Read.All` for broad reading; `Files.ReadWrite.All` for file writes |
| SharePoint sites, lists and pages | `Sites.Read.All` for reads; `Sites.ReadWrite.All` for writes (list/page endpoints may have additional restrictions) |
| Teams meeting transcripts | `OnlineMeetingTranscript.Read.All` plus tenant transcript access policy; this permission requires admin consent |

These are starting points, not a tenant-specific consent prescription. Some
Microsoft Graph operations require admin consent or additional resource-specific
policies. For example, transcript access requires the tenant to allow Graph
transcript access, and creating SharePoint pages supports only selected web
parts. Ask the Microsoft 365 administrator to approve only the documented
delegated scopes required for the chosen workflows.

References: [Microsoft Graph permissions reference](https://learn.microsoft.com/en-us/graph/permissions-reference),
[SharePoint page creation](https://learn.microsoft.com/en-us/graph/api/sitepage-create?view=graph-rest-1.0),
[meeting transcript permissions](https://learn.microsoft.com/en-us/graph/api/onlinemeeting-list-transcripts?view=graph-rest-beta).
