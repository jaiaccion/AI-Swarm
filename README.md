# Swarm Platform

Create AI agents, compose them into swarms with a Moderator, run them (sequential / parallel / async), gate risky
outputs with human approval, and audit everything. v1 use case: **Interview Evaluator** (`backend/packs/interview`).
See `docs/PLAN.md` and `docs/API_CONTRACT.md`.

Login: **admin / pass@123** (single admin user with admin + interviewer + approver rights; change in `.env`).

## Configuration (`.env`, never committed)
- `GROQ_API_KEY` - Groq (LLM + Whisper). Already set.
- **`GEMINI_API_KEY` - put your Gemini key here** (`REPLACE_WITH_GEMINI_KEY` means "not configured").
- `SPEECH_ENGINE=local|groq` (also switchable in Settings). `local` needs the optional ML deps (included in Docker).
- Keys are only read by the backend; the API never returns them.
- Note: the Groq model `llama-3.3-70b-versatile` set in `.env` may not be enabled for your key; pick another model per run
  (`GET /api/llm/models` lists what your key can use, e.g. `openai/gpt-oss-120b`) or change `GROQ_MODEL`.

## Run with Docker
```powershell
cd swarm-platform
docker compose up -d --build
docker compose exec ollama ollama pull llama3.2     # once, for the local model
```
Frontend http://localhost:5173 - API http://localhost:8000/api (docs: http://localhost:8000/docs) - Neo4j browser http://localhost:7474

## Run locally (Windows PowerShell)
```powershell
cd swarm-platform
docker compose up -d postgres neo4j                 # databases only
cd backend
py -3.11 -m venv .venv                              # 3.11-3.13 work
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pip install -r requirements-ml.txt                  # optional: local Whisper + embedding RAG
uvicorn app.main:app --port 8000                    # no --reload on Windows: MCP servers are subprocesses
```
Frontend: `cd frontend; npm install; npm run dev` (http://localhost:5173).
If a local PostgreSQL service already owns port 5432, start the container on another port
(`$env:POSTGRES_HOST_PORT=5433; docker compose up -d postgres`) and set `DATABASE_URL` to `...@localhost:5433/swarm`
in your shell.

Tests (no DB/LLM needed): `cd backend; pytest -q`

## How it fits together
- `backend/app/core/runtime`: swarm JSON -> LangGraph (agent, moderator, approval/interrupt, parallel, join, async, condition),
  run + step tracing, WebSocket events. `core/llm`: Groq/Gemini/Ollama gateway with token metering and daily budgets.
  `core/mcp`: stdio MCP client. `core/audit`: hash-chained append-only log. `core/graph`: Neo4j sync (optional).
- `backend/packs/<name>/pack.json` plugs a use case in (agents, swarms, prompts, MCP servers, API router, hooks).
  A future `packs/migration` loads the same way; core never imports pack code.
- Approvals: final verdicts pause the run (`waiting_approval`); agent/swarm publishes create approvals.
