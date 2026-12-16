# Teams Integration Checklist — Plan A1 (start here)

Decided 2026-12-11. Supersedes the bot/VM approach in TEAMS_PLAN.md / TEAMS_IT_REQUEST.md / TEAMS_DEPLOY.md for the
pilot (those stay as reference for a later company-wide rollout).

## Goal
- The **AI Copilot** app is installed in my Teams (desktop app on my laptop, my company account). Later 2–3 more
  interviewers via an Entra group.
- Not every meeting is an interview, so the app is **on demand**: it is always in my Teams, and only when I click it
  does it open and show live outputs.
- Real time: while I interview, the transcript (interviewer vs candidate) and live suggestions appear in the app.

## How it works (A1 — no bot, no VM)
1. **Always available:** a **personal tab** = icon in the Teams left bar (like Calendar; first under "…", right-click > Pin). It opens the **full web app**.
2. **In a meeting:** I click **+ (Apps)** in the meeting toolbar → **AI Copilot** → it opens as a **side panel** next to
   the meeting. (Teams only lets meeting apps be added per meeting, by a click; nothing is auto-added to every meeting.)
3. The panel **auto quick-starts** a session for that meeting (no candidate picking; add details later) → click **Start listening ↗**.
4. A small **Edge/Chrome window** opens (`https://<APP_HOST>/capture/<interviewId>`), because Teams blocks recording
   speaker output from inside Teams. Choose the Teams window/screen and tick **Share system audio** → Start.
   - Microphone = **interviewer** (my voice), labelled `0x01`.
   - Speaker/system audio = **candidate**, labelled `0x02`.
   (Already implemented in `frontend/src/components/useLiveCapture.ts` and the live WebSocket.)
5. Live transcript + suggestions show **only in the Teams side panel**; the browser window only records. Minimise the capture
   window; close it or click Stop to end.

Limitation: if several people are on the call, everyone except me is labelled "candidate".

---

## Part A — What to ask IT

### A1. Message to send
> Hi, for the AI Interview Copilot pilot (me now, later 2–3 users in Entra group `<group name>`), please:
> 1. Create a Teams **App setup policy** with **Upload custom apps = On** and assign it to me (later the group).
>    Optionally pin the app in that policy once uploaded.
> 2. Make sure the Meeting policy allows apps in meetings for me / the group.
> 3. Provide HTTPS hosting for our web app and API (WebSockets enabled) — Azure Container Apps / App Service +
>    Azure Database for PostgreSQL — or permission to run it from my laptop through Microsoft Dev Tunnels for the demo.
> 4. (Only if we add Teams single sign-on later) an Entra app registration — not needed now; we use our own login.
>
> If direct upload is not allowed I will use Teams > Apps > Manage your apps > **Submit an app to your org**.

No bot, Azure Bot, VM, TLS certificate or Graph calling permissions are needed for this plan.

### A2. Details I must get back from IT (fill in as received)

| # | Item | Needed for | Value |
|---|---|---|---|
| 1 | Confirmation: **Upload custom apps = On** for my account | uploading app.zip | yes / no |
| 2 | Confirmation: apps allowed in meetings (Meeting policy) | side panel in meetings | yes / no |
| 3 | **Web app URL** `<APP_HOST>` (e.g. `copilot.<domain>` or the Azure URL) | Teams manifest + panel | |
| 4 | **API URL** `<API_HOST>`, WebSockets on | live transcript | |
| 5 | Azure subscription / resource group I can deploy to, or who deploys | deployment | |
| 6 | **Database connection string** (PostgreSQL) | backend | (store securely, not in git) |
| 7 | Container registry name (if Azure) | deployment | |
| 8 | Entra **group** name/ID for the 2–3 pilot users (later) | wider pilot | |
| 9 | (Demo on laptop instead) OK to use Microsoft Dev Tunnels / ngrok | local demo | yes / no |

Must-haves to build `app.zip`: **#1 and #3** (or #9 with a tunnel URL).

---

## Part B — Development to finish BEFORE IT replies

| # | Task | Status |
|---|---|---|
| B-1 | Manifest: **personal tab** (left-bar icon) → full web app `https://{{PUBLIC_HOST}}/` | done |
| B-2 | Manifest: keep `configurableTabs` with context `meetingSidePanel` (+ `meetingChatTab`, `meetingDetailsTab`) | done |
| B-3 | Manifest: `bots` removed; `package.py` adds it only if `--bot-app-id` is given | done |
| B-4 | Manifest `validDomains` includes `<APP_HOST>` (and `<API_HOST>` if different) | done (template) |
| B-5 | Teams panel: auto **quick-start** session per meeting (+ New session) and **Start listening ↗** → opens `/capture/<iid>` via `app.openLink` | done (build passes) |
| B-6 | `/capture/<iid>` recorder page (`CapturePage.tsx`): own sign-in, mic + system audio, Stop; shows no answers | done (build passes) |
| B-7 | Panel shows live transcript + suggestions (CopilotCompact observe mode) | done, not yet tested end-to-end |
| B-8 | Login works inside the Teams iframe (cookies/token storage in iframe; `frame-ancestors` allows Teams) | verify |
| B-9 | Rebuild `teams/dist/app.zip` (done with placeholders); validate in Teams Developer Portal | partly |
| B-10 | Local dry run (`/teams/panel?mock=1`, `/capture/<iid>`); needs Postgres up (`docker compose up -d`) | todo — panel login renders; backend blocked on DB |

---

## Part C — What I do once IT replies

1. **Deploy** backend + frontend (Docker images in repo) to `<APP_HOST>` / `<API_HOST>` with `DATABASE_URL=<#6>`,
   WebSockets on. Or for the demo: run locally + Dev Tunnel and use the tunnel URL as `<APP_HOST>`.
2. **Build the package** (keep the same app GUID for every rebuild; bump `version` in the template each re-upload):
   ```powershell
   $appId = [guid]::NewGuid()
   python teams/package.py --app-id $appId --public-host <APP_HOST>   # no --bot-app-id for plan A1
   ```
   Output: `teams/dist/app.zip`.
3. **Install:** Teams > Apps > Manage your apps > Upload an app > **Upload a custom app** > `teams/dist/app.zip`
   (or *Submit an app to your org* and wait for approval). Pin it in the left bar.
4. **Test:**
   1. Open the app from the left bar → log in → create a test interview.
   2. Join a Teams meeting with a colleague as the candidate → **+ Apps** → AI Copilot → side panel opens.
   3. Click **Start listening** → browser window opens → share Teams window/screen with **system audio** → Start.
   4. Talk; check the panel shows interviewer/candidate transcript and live suggestions.
   5. Stop; check the interview record in the app.

## Troubleshooting
| Symptom | Check |
|---|---|
| Can't upload app.zip | Custom app upload not yet enabled for my account (#1) |
| Panel is blank | `<APP_HOST>` in `validDomains`; `frame-ancestors` allows Teams hosts; valid HTTPS |
| Login loops in panel | third-party cookie/storage in iframe; use token in storage, not cookies |
| No candidate audio | "Share system audio" not ticked; shared a tab instead of screen/window |
| No interviewer audio | mic permission denied in the capture window; wrong input device |
| Panel not updating | API WebSocket blocked; WebSockets off on host |
