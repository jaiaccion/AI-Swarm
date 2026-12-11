# Teams deployment

Prerequisite: everything in `TEAMS_IT_REQUEST.md` is delivered.

## 1. Backend + frontend (Azure)
1. Build and push the existing Dockerfiles (backend, frontend) to Azure Container Registry.
2. Run on Azure Container Apps (or App Service for Containers). **Enable WebSockets** (App Service: Configuration > General > Web sockets On; Container Apps: supported, set ingress to HTTP and session timeouts generous). Use Azure Database for PostgreSQL (flexible server) for `DATABASE_URL`.
3. Public hostnames `app.<domain>` (frontend) and `api.<domain>` (backend) with managed certificates.
4. Backend env vars: existing app settings plus
   - `BOT_SERVICE_URL=https://bot.<domain>:9441`
   - `BOT_SHARED_SECRET=<random >=32 chars>` (generate: `python -c "import secrets;print(secrets.token_urlsafe(48))"`)
   - `TEAMS_FRAME_ANCESTORS` (optional; default allows Teams/Office hosts)
   - `BOT_VAD_SILENCE_MS=700`, `BOT_VAD_MAX_MS=8000`, `BOT_VAD_RMS=500` (optional tuning)
5. Frontend/nginx must set `Content-Security-Policy: frame-ancestors` from `TEAMS_FRAME_ANCESTORS` for `/teams/*`.

## 2. Bot VM
1. Import the PFX into `LocalMachine\My`; grant the service account read access to the private key (certlm.msc > Manage Private Keys). Note the thumbprint.
2. Install the .NET 8 ASP.NET Core Hosting Bundle (or publish self-contained), copy the published output (`dotnet publish teams-bot/src/TeamsMediaBot -c Release -r win-x64`) to `C:\teams-bot`.
3. Edit `appsettings.json` (or set `Bot__*` environment variables): `AppId, AppSecret, TenantId, ServiceDnsName=bot.<domain>, CertificateThumbprint, InstancePublicPort=8445, InstanceInternalPort=8445, MediaPort=8445, CallSignalingPort=9441, BackendWsUrl=wss://api.<domain>/api/ws/interview/{iid}/bot-audio, SharedSecret` (identical to `BOT_SHARED_SECRET`).
4. Open Windows Firewall for TCP 9441, TCP/UDP 8445.
5. Install and start the service (see `teams-bot/README.md`). Verify `https://bot.<domain>:9441/health`.
6. Azure Bot > Channels > Teams > Calling webhook = `https://bot.<domain>:9441/api/calling`.

## 3. Teams app package
```
set TEAMS_APP_ID=<new guid for the Teams app>
set TEAMS_BOT_APP_ID=<bot App ID>
set PUBLIC_HOST=app.<domain>
python teams/package.py
```
Upload `teams/dist/app.zip` (Teams > Apps > Manage your apps > Upload a custom app, or admin center > Manage apps > Upload new app).

## 4. Smoke test
1. Schedule a Teams meeting; add the app to the meeting (Meeting options / + in the meeting tab bar); open the side panel.
2. Log in with the panel's username/password; link or create the interview.
3. Join with two speakers: the interviewer and a candidate (try an external guest and an anonymous user).
4. Click Start. Bot joins; admit it from the lobby if prompted. Confirm the recording banner appears.
5. Both speak; check transcript speaker labels (interviewer vs candidate) and that suggestions appear.
6. Click Stop; the bot must leave the meeting and `GET /calls/{id}` shows `terminated`.

Troubleshooting: bot logs in `C:\teams-bot\logs`; backend `GET /interview/interviews/{iid}/teams/status` shows `audio_connected`/`last_audio_at`. Join returns 400 for short `/meet/` links; use the full meetup-join link from the meeting.
