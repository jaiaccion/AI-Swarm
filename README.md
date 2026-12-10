# Swarm Platform

**A platform where a team of AI agents works together to automate a business process — with a human approving anything important.**

The first business use case is the **Interview Evaluator**: it screens a candidate against a job description, helps the
interviewer live, analyses an interview recording, scores the candidate against a rubric, and sends the verdict to a
human for approval. The platform is built so more use cases (e.g. data migration) can be added later as "packs".

---

## 1. Key ideas (in plain words)

| Term | Meaning |
|---|---|
| **Agent** | One AI worker with a single job (e.g. "Evaluator"). It has a prompt, a model, and a list of tools it may use. |
| **Swarm** | A team of agents plus the order they work in — one after another, in parallel, or in the background. |
| **Moderator** | A coordinating agent that can plan and summarise the swarm's work. |
| **Run** | One execution of a swarm. Every step, its input/output and tokens are recorded. |
| **Approval** | A pause where a human must approve before anything becomes final (hiring verdicts, publishing agents/swarms). |
| **Audit log** | A tamper-proof record of every action, AI call, tool call and decision. |
| **MCP server** | A safe "connector" that gives agents tools (speech-to-text, knowledge search, candidate data, reports). |
| **Knowledge graph** | A map (Neo4j) of how roles, skills, candidates, interviews, agents and runs relate. |
| **Pack** | A plug-in that adds one business use case (agents, swarms, tools, screens). `backend/packs/interview` is the first. |

## 2. What you can do

**Interviews (the use case)**
1. **+ Candidate** — one form: candidate name/email, job title, job description (paste or upload PDF/DOCX/TXT), resume (paste or upload).
2. Open the interview. Tabs:
   - **Details** — edit candidate, job title, JD (or re-upload) at any time.
   - **Screening** — AI fit score, skill gaps and a question plan.
   - **Recording** — upload an interview recording (audio or video, up to ~60 min). It is transcribed, and an agent
     labels who is speaking (interviewer / candidate). You can correct any label.
   - **Live Copilot** — record with the mic (or type) during the interview; get suggested follow-up questions.
   - **Rubric** — competencies with weights and 1–5 level descriptions. Click *Suggest rubric* to generate one from the JD, then edit.
   - **Evaluation** — AI scores each competency 1–5 using **only the candidate's answers**, with quoted evidence and
     timestamps. The overall score is calculated by code from the rubric weights. You can enter **your own scores** to
     see where you and the AI agree or disagree.
3. **Approvals** — approve or reject the verdict. Nothing is final until a human approves.

**Platform**
- **Dashboard** — agents, swarms, runs, pending approvals, token use vs daily budget.
- **Agent Studio** — create/edit agents, test them, publish (needs approval).
- **Swarm Designer** — drag-and-drop canvas to build workflows (agents, parallel, join, async, condition, approval steps).
- **Run Console** — start any swarm with the model you choose and watch each step live.
- **Audit** — full history; *Verify chain* proves nothing was altered.
- **Knowledge Graph** — explore the graph; upload reference documents the agents use.
- **Integrations** — the MCP servers, their tools, and which agents may use them.
- **Settings** — providers, token budgets, speech engine (local Whisper or Groq Whisper).

**Choosing an AI model:** every AI action has a model dropdown — Groq, Gemini or Ollama (runs on your laptop, free).
Groq and Gemini have token limits, so you choose per run.

## 3. Getting started

### Requirements
- Docker Desktop
- Ollama on your laptop with `llama3.2` (`ollama pull llama3.2`) — optional, for the free local model
- Keys in `swarm-platform/.env` (copy `.env.example` to `.env` and fill in `GROQ_API_KEY`, `GEMINI_API_KEY`)

### Start (Docker — recommended)
```powershell
cd swarm-platform
docker compose up -d --build     # first time / after code changes
docker compose up -d             # every other time (or press Start in Docker Desktop)
```
Open **http://localhost:8080** → login **admin / pass@123** (change in `.env`).

Stop: `docker compose down` (data is kept). More commands: see [START.md](START.md).

### Start for development (without Docker for the app)
```powershell
docker compose up -d postgres neo4j          # databases only
cd backend; .\.venv\Scripts\Activate.ps1; uvicorn app.main:app --port 8000
cd frontend; npm run dev                      # in a second terminal
```
First time only: `python -m venv .venv; pip install -r requirements.txt` in `backend`, and `npm install` in `frontend`.

## 4. How it is built

```
React UI (frontend/)  ──REST + WebSocket──>  FastAPI (backend/app)
                                               ├─ Runtime: swarm JSON → LangGraph (parallel, async, approval pauses)
                                               ├─ LLM gateway: Groq / Gemini / Ollama, token metering + budgets
                                               ├─ MCP client → MCP servers (speech, knowledge, candidates, reports)
                                               ├─ Approvals + hash-chained Audit log
                                               └─ Knowledge graph sync → Neo4j
                                             Postgres (all data)
```

| Folder | What's inside |
|---|---|
| `backend/app/core` | Generic platform: runtime, LLM gateway, MCP, approvals, audit, graph, pack loader |
| `backend/packs/interview` | Interview use case: agents (JSON + prompts), swarms, MCP servers, API routes, recording pipeline |
| `frontend/src` | React pages, components, API client, theme |
| `docs/` | `PLAN.md` (design), `API_CONTRACT.md` (every endpoint) |

**Adding a new use case:** create `backend/packs/<name>/` with a `pack.json`, agent and swarm definitions, prompts
and (optionally) MCP servers and API routes. It loads automatically on startup — no core code changes.

Tech: Python 3.11, FastAPI, LangGraph, SQLAlchemy, Postgres, Neo4j, MCP SDK, faster-whisper / Groq Whisper, ffmpeg ·
React 18, TypeScript, Vite, React Flow.

## 5. Good to know
- **Corporate network:** if HTTPS is inspected by a company proxy, put its root certificate (`.crt`) in `backend/certs/` and rebuild.
- **Groq free tier** allows ~8k tokens/minute; long evaluations pause and retry automatically.
- **Tests:** `docker compose exec backend python -m pytest -q tests`
- **Before real hiring use:** add SSO and proper user roles, HTTPS, data-retention rules, candidate consent, and compare
  AI scores with human scores (the Human vs AI check helps) to validate accuracy and fairness.
