# Use the AI Copilot inside Teams yourself (no IT, no bot)

Side panel in your Teams meetings + audio captured by the app in your browser. No Entra ID permissions or admin consent.

## 0. Check you are allowed
Teams → **Apps** (left bar) → **Manage your apps** (bottom). If you see **Upload an app** → **Upload a custom app**, you can continue. If not, custom app upload is disabled for you; ask IT only for "custom app upload (sideloading) for my account".

## 1. Start the app
```powershell
cd "C:\Users\JaiBhortake\Desktop\AI Swarm\swarm-platform"
docker compose up -d
```
Check http://localhost:8080 opens (UI and API both go through port 8080 now).

## 2. Give it a public HTTPS address (tunnel)
Teams cannot load `localhost`. Use Microsoft Dev Tunnels (sign in with your work account):
```powershell
winget install Microsoft.devtunnel
devtunnel user login
devtunnel host -p 8080 --allow-anonymous
```
Copy the `https://xxxx-8080.inc1.devtunnels.ms` URL it prints. Keep this window open during interviews.
(Alternative: `cloudflared tunnel --url http://localhost:8080`.) A free tunnel URL changes each time you restart it unless you create a persistent tunnel (`devtunnel create` + `devtunnel port create -p 8080`), so prefer that to avoid re-uploading the app.

Open `<tunnel-url>` in a browser once to confirm the login page loads.

## 3. Build the Teams app package
Generate an app id once (keep it; reuse it for updates):
```powershell
python -c "import uuid;print(uuid.uuid4())"
```
Then:
```powershell
python teams\package.py --panel-only --app-id <your-guid> --public-host <tunnel-host-without-https>
```
This writes `teams\dist\app.zip`.

## 4. Upload it to Teams
Teams → **Apps** → **Manage your apps** → **Upload an app** → **Upload a custom app** → pick `teams\dist\app.zip` → **Add**.
(Or: https://dev.teams.microsoft.com → Apps → Import app → Preview in Teams.)

## 5. Add it to an interview meeting
1. Open the meeting in Teams calendar → **Join** (or, before it starts, open the meeting chat).
2. Click **Apps / +** in the meeting toolbar → choose **AI Copilot** → **Save**.
3. The side panel opens: log in (admin / your app login) → **Quick session** or pick the candidate's interview.

## 6. Capture audio (browser)
A Teams side panel cannot hear the meeting, so capture runs in your browser:
1. In the panel click **Open capture in your browser ↗** (opens the interview's Live tab).
2. Click **Start listening** → allow the mic → in the share dialog:
   - Teams **on the web**: choose the Teams **tab** and tick **Share tab audio** (best).
   - Teams **desktop**: choose **Entire screen** and tick **Share system audio**.
3. Transcript and suggestions now appear both in the browser and in the Teams side panel.

## 7. After the interview
Stop listening; run **Evaluation** in the interview page.

## Updating the app
After changing the tunnel URL or the app: re-run step 3 with the **same app id**, then Manage your apps → AI Copilot → **Update**.

## Limits
- Only you see the app (custom upload is per user). To give it to other interviewers, IT publishes it to the org catalog.
- The candidate doesn't see the panel. Tell candidates the interview is transcribed.
- For audio fully inside Teams (no browser tab), the bot path is needed: see `TEAMS_IT_REQUEST.md`.
