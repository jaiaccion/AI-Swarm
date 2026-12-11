# Teams Integration Plan (2026-12-11)

Decisions: real-time C#/.NET media bot (Graph Communications Calling SDK, application-hosted media, Azure Windows VM); candidates mixed (guests/anonymous + internal); hosting in company Azure; keep current username/password login inside the panel (no Teams SSO).

## 0. Shared contracts (all builders follow exactly)

### Env vars
| Name | Used by | Meaning |
|---|---|---|
| `BOT_SERVICE_URL` | backend | Base URL of bot control API, e.g. `https://bot.example.com:9441` |
| `BOT_SHARED_SECRET` | backend + bot | One secret both directions (>=32 chars) |
| `TEAMS_APP_ID`, `TEAMS_BOT_APP_ID`, `PUBLIC_HOST` | teams package script | manifest placeholders |
| `TEAMS_FRAME_ANCESTORS` | nginx/backend | default `https://teams.microsoft.com https://*.teams.microsoft.com https://*.office.com https://*.cloud.microsoft https://*.skype.com` |
| `BOT_VAD_SILENCE_MS`=700, `BOT_VAD_MAX_MS`=8000, `BOT_VAD_RMS`=500 | backend | utterance segmenter |

Bot appsettings: `AppId, AppSecret, TenantId, ServiceDnsName, CertificateThumbprint, InstancePublicPort, InstanceInternalPort=8445, MediaPort=8445, CallSignalingPort=9441, BackendWsUrl` (e.g. `wss://api.example.com/api/ws/interview/{iid}/bot-audio`), `SharedSecret`.

### Bot control REST (backend -> bot), header `X-Bot-Secret: <BOT_SHARED_SECRET>`, else 401
- `POST /calls/join` `{"joinUrl": str, "interviewId": str, "interviewerAadId": str|null}` -> 202 `{"callId": str, "state": "establishing"}`; 400 bad URL; 409 already joined for interview.
- `DELETE /calls/{callId}` -> 204.
- `GET /calls/{callId}` -> `{"callId","interviewId","state":"establishing|established|terminated","recording":bool,"participants":[{"msi":int,"aadId":str|null,"displayName":str,"kind":"internal|guest|anonymous"}],"error":str|null}`.
- `GET /health` -> 200 `{"ok":true}` (no secret).

### Backend REST (frontend -> backend, normal JWT)
- `POST /interview/interviews/{iid}/teams/join` `{"join_url": str, "interviewer_aad_id": str|null}` -> `{"call_id","state"}`; stored in in-memory `TEAMS_CALLS[iid]`; audit `teams.join`.
- `POST .../teams/leave` -> `{"state":"terminated"}`; audit `teams.leave`.
- `GET .../teams/status` -> bot GET payload + `{"audio_connected":bool,"last_audio_at":iso|null}`.
- If `BOT_SERVICE_URL` unset -> 503 "Teams bot not configured".

### Bot audio WebSocket (bot -> backend)
URL `/api/ws/interview/{iid}/bot-audio?secret=<BOT_SHARED_SECRET>` (also header `X-Bot-Secret`); constant-time compare; bad -> close 4401.
Text frames (JSON):
- `{"type":"hello","callId","interviewerAadId","organizerAadId"}` (first)
- `{"type":"participant","msi":int,"aadId":str|null,"displayName":str,"kind":"internal|guest|anonymous","role":"organizer|presenter|attendee"}`
- `{"type":"participant_left","msi":int}`
- `{"type":"recording","status":"recording|stopped"}`
- `{"type":"bye"}`
Binary frames, little-endian, one frame per WS message:
- 0-3 magic `TAUD` (0x54 0x41 0x55 0x44); 4 version=1; 5 flags (bit0 speech, informational); 6-9 uint32 msi; 10-17 uint64 ts ms (unix); 18-19 uint16 payload_len; payload raw PCM 16 kHz 16-bit mono (normally 640 bytes = 20 ms).
- Bot sends no audio until it has sent `recording/recording`.
Role mapping (backend): aadId == interviewerAadId -> interviewer; else if interviewerAadId null and (role=="organizer" or aadId==organizerAadId) -> interviewer; everyone else -> candidate. Audio from MSI not in roster buffered as unknown, mapped to candidate after 2 s.

### Browser events
Existing (`segment`, `relabel`, suggestions etc.) unchanged. New: `{"type":"bot_status","state","recording","participants":[...]}`, `{"type":"transcribing","speaker"}`. Browser may send `{"type":"subscribe"}` = listen only, no capture.

## WP-T1 Teams app + frontend panel
Files: `teams/` (new), `frontend/src/pages/TeamsConfig.tsx`, `frontend/src/pages/TeamsPanel.tsx`, `frontend/src/lib/teams.ts`, `frontend/src/App.tsx` routes, `frontend/nginx.conf`, `frontend/vite.config.ts`, `frontend/src/api/client.ts` (token getter + teams endpoints), `frontend/src/pages/CopilotCompact.tsx` (add `mode` prop only), `frontend/package.json`.
1. `teams/manifest.template.json` schema/manifestVersion 1.17, id `{{APP_ID}}`; configurableTabs `[{configurationUrl:"https://{{PUBLIC_HOST}}/teams/config", canUpdateConfiguration:true, scopes:["groupChat","team"], context:["meetingSidePanel","meetingChatTab","meetingDetailsTab"]}]`; bots `[{botId:"{{BOT_APP_ID}}", scopes:["groupChat","team"], supportsCalling:true, supportsVideo:false}]`; validDomains `["{{PUBLIC_HOST}}"]`; no webApplicationInfo. Icons color.png 192x192, outline.png 32x32 (generate with Python stdlib/zlib PNG writer). `teams/package.py` (stdlib) fills placeholders from env/args, validates JSON, writes `teams/dist/app.zip`.
2. Routes `/teams/config`, `/teams/panel` outside main Layout/ModelGate, no sidebar. Add `@microsoft/teams-js` ^2.
3. `teams.ts`: `app.initialize()`, `app.getContext()` -> meeting.id, chat.id, user.id (AAD object id), user.tenant.id; join URL via `meeting.getMeetingDetails()` (try/catch) else ask user to paste meeting link. `?mock=1` outside Teams -> mock context.
4. Config page: `pages.config.registerOnSaveHandler` -> `setConfig({contentUrl:"https://<host>/teams/panel", entityId:"copilot", suggestedDisplayName:"AI Copilot"})`, `setValidityState(true)`.
5. Panel: inline login form if no token (no popup/redirect); token in localStorage with in-memory fallback (try/catch) — client.ts reads via shared getter. Link: pick existing interview or Quick session (same as AI Copilot button); remember iid per meeting.id. Start AI Copilot -> POST teams/join `{join_url, interviewer_aad_id: context.user.id}`, poll teams/status every 3 s until established; badges "Waiting for bot…/Recording"; Stop -> teams/leave. Then `<CopilotCompact id={iid} mode="bot" />`: in bot mode opens existing `/ws/interview/{iid}/audio?token=` socket, sends `{"type":"subscribe"}`, never captures, hides Start listening. Fit 320 px.
6. Headers: `Content-Security-Policy: frame-ancestors 'self' <TEAMS_FRAME_ANCESTORS>` in nginx and Vite dev; no X-Frame-Options. Backend CORS must allow PUBLIC_HOST (WP-T2).
7. `npm run build` passes; `/teams/panel?mock=1` works locally with fake bot.

## WP-T2 Backend
Files: `backend/packs/interview/pack.py`, new `backend/packs/interview/teams.py`, `backend/app/config.py`, `backend/app/main.py` (CORS only), `.env.example`, `docker-compose.yml` (env passthrough), `backend/tests/test_teams.py`, `backend/scripts/fake_bot.py`.
1. Settings: bot_service_url, bot_shared_secret, bot_vad_silence_ms/max_ms/rms, teams_frame_ancestors, public_host (CORS add `https://{public_host}`).
2. Refactor LiveSession to a per-interview hub: `HUB[iid] -> LiveSession` with `sinks: set[WebSocket]`; `send(msg)` fans out, drops dead sinks. Existing `ws_audio` attaches its socket as a sink and feeds chunks exactly as today (existing browser capture unchanged). A socket that only sends `subscribe` is a pure listener. Session lives while any sink or bot connected; cleaned up 60 s after both gone. `handle_chunk(tag, data, recv, mime="audio/webm", exact=False)`: when exact, store labeled with given speaker, skip call-silence heuristic, echo suppression and LLM labelling.
3. `teams.py`: `parse_frame(bytes)->Frame(msi, ts_ms, flags, pcm)` (ValueError on bad magic/version/length); `build_frame` for tests/fake bot; `RoleMapper(interviewer_aad, organizer_aad).update(msg)`, `.role(msi)`; `Segmenter(silence_ms, max_ms, rms)` per MSI: `push(ts, pcm)->list[bytes]`, speech if frame RMS >= threshold, close on silence_ms trailing silence or max_ms, drop <300 ms speech, `flush()`, plus timer flush when no frames for silence_ms (Teams stops sending frames for silent speakers); `pcm_to_wav(pcm, 16000)`; `BotClient` (httpx, X-Bot-Secret, 10 s).
4. WS `/ws/interview/{iid}/bot-audio` (mounted like existing ws_router, so also under /api): secret check; hub session `bot_connected=True`; text -> RoleMapper + broadcast bot_status; binary -> parse -> segmenter -> per utterance `session.handle_chunk(role, pcm_to_wav(u), recv, mime="audio/wav", exact=True)` with semaphore 3, order kept per speaker; update last_audio_at; on disconnect flush + broadcast bot_status terminated.
5. REST endpoints from section 0.
6. Tests (no network): frame round trip + malformed; segmenter (tone+700 ms silence -> 1 utterance; 10 s continuous -> split at 8 s; blip dropped); role mapping (explicit AAD, organizer fallback, guest null AAD, unknown MSI timeout); WS rejects bad secret. All existing tests pass.
7. `scripts/fake_bot.py`: two WAVs (interviewer, candidate), sends hello/participant/recording, streams 20 ms frames real time -> full local pipeline test without Teams.

## WP-T3 C# media bot + docs
Folder `teams-bot/` (`TeamsMediaBot.sln`, `src/TeamsMediaBot/`, `README.md`), plus `docs/TEAMS_IT_REQUEST.md`, `docs/TEAMS_DEPLOY.md`.
1. .NET 8, `RuntimeIdentifier win-x64`, `PlatformTarget x64`. Pin `Microsoft.Graph.Communications.Calls`, `.Calls.Media`, `.Client`, `Microsoft.Skype.Bots.Media` to one consistent release (check NuGet; record in README). If it doesn't support net8, fall back to what Microsoft samples use and record it. Base on microsoftgraph/microsoft-graph-comms-samples (PolicyRecordingBot unmixed audio/roster; EchoBot/TeamsRecordingBot ASP.NET Core hosting).
2. Kestrel HTTPS on CallSignalingPort 9441 (cert by thumbprint). `POST /api/calling` Graph notification webhook; control API from section 0 behind X-Bot-Secret middleware; MediaPlatformSettings (ApplicationId, CertificateThumbprint, InstanceInternalPort 8445, InstancePublicPort, InstancePublicIPAddress resolved from ServiceDnsName, ServiceFqdn).
3. Join: parse join URL -> (ChatInfo, MeetingInfo/OrganizerMeetingInfo with organizer AAD id + tenant) like sample `JoinInfo.ParseJoinURL`; `AudioSocketSettings{StreamDirections=Recvonly, SupportedAudioFormat=Pcm16K, ReceiveUnmixedMeetingAudio=true}`; `JoinMeetingParameters(chatInfo, meetingInfo, mediaSession){TenantId}`; `client.Calls().AddAsync`; store callId -> {interviewId, interviewerAadId, organizerAadId}.
4. Participants: `call.Participants.OnUpdated`; audio MediaStreams SourceId = MSI; Info.Identity.User -> internal (tenant mismatch -> guest); guest/anonymous identity -> anonymous (aadId null); Application -> skip. Send participant/participant_left.
5. Audio: `AudioSocket.AudioMediaReceived` -> `e.Buffer.UnmixedAudioBuffers` -> copy bytes -> TAUD frame -> bounded Channel (drop oldest) -> one ClientWebSocket per call to BackendWsUrl ({iid} substituted, secret header + query); reconnect backoff 1/2/5/10 s and resend roster. Always dispose buffer.
6. Compliance: when Established call `UpdateRecordingStatusAsync(Recording)`; forward audio only after success; send `recording`. Leave: NotRecording, DeleteAsync, send bye, close WS, dispose media. Tear down on remote termination or bot alone >60 s.
7. Logging: IGraphLogger -> console + rolling file; structured ILogger with callId/interviewId; never log secret or audio.
8. README: Windows Server 2022, .NET 8 SDK, cert in LocalMachine\My, `dotnet publish -c Release -r win-x64`, run as Windows service, appsettings, `GET /health`.
9. `docs/TEAMS_IT_REQUEST.md`: app registration + Graph application permissions with admin consent: Calls.JoinGroupCall.All, Calls.JoinGroupCallAsGuest.All, Calls.AccessMedia.All (OnlineMeetings.Read.All optional); client secret. Azure Bot (single tenant, same App ID, Teams channel, calling enabled, webhook `https://<bot-dns>:9441/api/calling` or 443). VM Windows Server 2022 D4s_v5+ (4+ vCPU), static public IP, DNS `bot.<domain>`, publicly trusted TLS cert (PFX). NSG: TCP 443/9441 signaling, TCP 8445 media control, UDP 8445/media range, RDP admin IPs only. Public HTTPS hosts for frontend+backend. Teams admin center: custom app upload/org catalog, app setup policy for interviewers, meeting policy allowing apps; recording banner. Legal: candidate consent, retention, DPIA. Not a compliance-recording policy — ad-hoc join; bot may need lobby admission for guests.
10. `docs/TEAMS_DEPLOY.md`: Container Apps/App Service for backend + frontend (existing Dockerfiles, Azure Postgres, env vars, WebSockets on); VM + cert + bot + appsettings; Azure Bot webhook; set BOT_SERVICE_URL/BOT_SHARED_SECRET/PUBLIC_HOST; `python teams/package.py` -> upload app.zip; smoke test (meeting, add app, log in, link, Start, admit bot, two speakers incl. guest, check speakers + suggestions, Stop -> bot leaves).

## Sequencing
Parallel against section 0; nobody edits another WP's files. Integration: T2 + fake_bot, then T1 vs fake bot, then T3 on Azure.

## Cannot be tested locally
Graph media SDK (needs Windows Server, public IP, trusted cert, Azure Bot calling, Teams tenant); real Teams iframe behaviour (storage partitioning, getMeetingDetails, side panel); guest lobby, recording banner, admin policies. Testable locally: framing, segmenter, roles, hub fan-out, panel via `?mock=1` + `fake_bot.py`.
