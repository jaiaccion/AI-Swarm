# IT Request: Microsoft Teams interview bot

Copy/paste this to IT. Tenant: `<TENANT_ID>`. Owner: `<name/team>`.

## What and why
We are building an interview assistant that listens to Teams interview meetings, transcribes the interviewer and the candidate separately (candidates may be external guests or anonymous), and shows live suggestions to the interviewer in a Teams side panel. This needs (1) a bot that joins meetings as a participant and receives per-speaker audio, (2) a custom Teams app that shows our web panel in the meeting, and (3) hosting in our Azure subscription. The bot announces recording using the standard Teams recording banner. This is an ad-hoc join bot, not a tenant-wide compliance-recording policy.

## 1. Microsoft Entra app registration
Create app registration `Interview Teams Bot`, **single tenant**. Send us: Application (client) ID, Directory (tenant) ID, and a client secret (24 months; or a certificate). Add these **Microsoft Graph, Application** permissions and **grant admin consent**:
- `Calls.JoinGroupCall.All`
- `Calls.JoinGroupCallAsGuest.All`
- `Calls.AccessMedia.All`
- `OnlineMeetings.Read.All` (optional; only to read meeting details, can be skipped for phase 1)

If your tenant restricts bots from reading meetings via an Application Access Policy, also run `New-CsApplicationAccessPolicy` / `Grant-CsApplicationAccessPolicy` for the app ID (only needed for OnlineMeetings.* APIs).

## 2. Azure Bot resource
- Type: Azure Bot, **Single Tenant**, using the **same App ID** as above (existing app registration).
- Channels: enable **Microsoft Teams**; on the Teams channel > Calling tab: **Enable calling**, webhook URL `https://bot.<domain>:9441/api/calling` (or 443 if you prefer to expose 443).
- Messaging endpoint can be left as a placeholder (we use no chat messages).

## 3. Windows VM for the media bot
- Windows Server 2022, size D4s_v5 or larger (4+ vCPU), Premium SSD, in our subscription/region `<region>`.
- **Static public IP** (Standard SKU) and DNS record `bot.<domain>` pointing at it.
- **Publicly trusted TLS certificate** for `bot.<domain>` (PFX with private key; not self-signed; renewal owner needed).
- Network security group inbound:
  - TCP 443 and TCP 9441 from Internet (Teams signaling webhook)
  - TCP 8445 (media control)
  - UDP 8445 and the media port range we specify at install (default: UDP 8445 only) from Internet
  - RDP 3389 from admin IPs only
- Outbound: Internet (Graph, Teams media relays, login.microsoftonline.com, our backend over 443).

## 4. Hosting for the web app and backend
Public HTTPS hostnames (`app.<domain>` for frontend, `api.<domain>` for backend, WebSockets enabled), Azure Database for PostgreSQL, container hosting (Container Apps or App Service). Details in TEAMS_DEPLOY.md.

## 5. Teams admin center
- Allow custom app upload (or publish `app.zip` to the org app catalog).
- App setup policy for interviewers that pins/installs the app.
- Meeting policy allowing bots/apps in meetings for interviewers; allow anonymous/external users to join meetings if candidates are external, and confirm lobby settings (bot may need admission from the organizer; guests may need lobby admission).
- Recording/transcription banner: confirm the bot's recording notice is displayed to all participants.

## 6. Legal / compliance (needs sign-off)
Candidate consent wording and notice, retention period for audio/transcripts, data location, DPIA / privacy review, and who may access results.

## What we need back
App (client) ID, tenant ID, client secret, Azure Bot resource name, VM public IP + DNS name, PFX + password (or thumbprint if installed on VM), RDP access, Teams admin confirmation of items in section 5.
