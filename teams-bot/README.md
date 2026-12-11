# Teams Media Bot

C# / .NET 8 application-hosted media bot. It joins a Teams meeting by join URL, marks the call as recording (compliance banner), receives **unmixed per-speaker** 16 kHz PCM, and streams it to the backend over a WebSocket as `TAUD` frames. Control API and wire format: `docs/TEAMS_PLAN.md` section 0.

## Layout
- `src/TeamsMediaBot/` - ASP.NET Core host (Kestrel HTTPS on 9441), `BotService` (Graph client, join), `CallSession` (roster, audio, recording, leave), `BackendSocket` (WS + backoff + roster replay), `TaudFrame`, `JoinUrlParser`, `ParticipantClassifier` (the last three are pure and unit-tested).
- `tests/TeamsMediaBot.Tests/` - xunit tests for the pure classes (run on any OS: `dotnet test tests/TeamsMediaBot.Tests`).

## NuGet versions (consistent release train, checked on nuget.org 2026-12-11)
| Package | Version |
|---|---|
| Microsoft.Graph.Communications.Calls / .Calls.Media / .Client | 1.2.0.18774 |
| Microsoft.Skype.Bots.Media | 1.34.0.2-preview (what Calls.Media 1.2.0.18774 depends on for net8.0; latest stable on nuget is 1.31.0.180, older train) |
| Microsoft.IdentityModel.Protocols.OpenIdConnect, System.IdentityModel.Tokens.Jwt | 8.3.0 |
| Serilog.AspNetCore / Serilog.Sinks.File | 8.0.3 / 6.0.0 |

Calls.Media 1.2.0.18774 has a net8.0 target group, so .NET 8 is fine. The media package is a preview; re-check before go-live.

## Requirements
Windows Server 2022 (the media platform is Windows-only), .NET 8 SDK (build) or ASP.NET Core 8 Hosting/Runtime x64 (run), public IP, DNS name, publicly trusted PFX imported into `LocalMachine\My` with the private key accessible to the service account.

## Configure (`appsettings.json`, section `Bot`)
`AppId, AppSecret, TenantId, ServiceDnsName, CertificateThumbprint, InstancePublicPort (8445), InstanceInternalPort (8445), MediaPort (8445), CallSignalingPort (9441), BackendWsUrl ("wss://api.example.com/api/ws/interview/{iid}/bot-audio"), SharedSecret (>=32 chars, same as backend BOT_SHARED_SECRET)`.
Override secrets via environment variables (`Bot__AppSecret`, `Bot__SharedSecret`) instead of editing the file.

## Build / publish / run
```
dotnet publish src/TeamsMediaBot -c Release -r win-x64 -o C:\teams-bot
sc.exe create TeamsMediaBot binPath= "C:\teams-bot\TeamsMediaBot.exe" start= auto
sc.exe start TeamsMediaBot
```
Check `https://<ServiceDnsName>:9441/health` -> `{"ok":true}`. Logs: console and `logs/teams-bot-YYYYMMDD.log` (14 days). Secrets and audio are never logged.

## Behaviour
Join -> `Established` -> `UpdateRecordingStatusAsync(Recording)` -> `recording` message -> audio forwarded. Leave (`DELETE /calls/{id}`), remote termination, or being alone >60 s -> `NotRecording`, `DeleteAsync`, `bye`, WS closed, media disposed. If recording status update fails, no audio is sent and `error` is set on `GET /calls/{id}`.

## Limitations
Only `/l/meetup-join/...` links with a `context` param are parsed (short `/meet/` links return 400). Cannot be tested without a Teams tenant, Azure Bot with calling, and a Windows host with public IP.
