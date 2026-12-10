# Starting the Swarm Platform

Prerequisites: Docker Desktop running, Ollama running on the laptop (`ollama list` shows `llama3.2`).
Secrets live in `.env` (Groq, Gemini, Anthropic, OpenAI keys, admin login). Never commit it.

## Everyday start (PowerShell)
```powershell
cd "C:\Users\JaiBhortake\Desktop\AI Swarm\swarm-platform"
docker compose up -d
```
Open http://localhost:8080 → login `admin` / `pass@123`. API docs: http://localhost:8000/docs

## Useful commands
| Task | Command |
|---|---|
| Status of containers | `docker compose ps` |
| Health of all services | `curl.exe http://localhost:8000/api/health` |
| Backend logs (live) | `docker compose logs -f backend` |
| Stop everything (keeps data) | `docker compose down` |
| Rebuild after code changes | `docker compose up -d --build` |
| Rebuild only backend / frontend | `docker compose up -d --build backend` / `... frontend` |
| Restart backend after editing `.env` | `docker compose up -d backend` |
| Wipe ALL data (DB, graph, caches) | `docker compose down -v` |
| Neo4j browser | http://localhost:7474 (neo4j / value of NEO4J_PASSWORD) |
| Apply DB migrations manually (also automatic at start) | `docker compose exec backend alembic upgrade head` |
| New migration after changing models | `cd backend; alembic revision --autogenerate -m "interview: ..."` (needs the venv + Postgres up) |
| Smoke tests | `docker compose exec backend python -m pytest -q tests` |

## Ports (change in `.env`)
Frontend 8080 (`FRONTEND_HOST_PORT`) · Backend 8000 · Postgres 5433 (`POSTGRES_HOST_PORT`) · Neo4j 7474/7687 ·
Ollama = laptop's own on 11434. No laptop Ollama? `docker compose --profile ollama up -d` and set
`DOCKER_OLLAMA_URL=http://ollama:11434`, then `docker compose exec ollama ollama pull llama3.2`.

## Models
Pick provider/model on every AI action in the UI. Configured: Groq `openai/gpt-oss-120b`,
Gemini `gemini-3.5-flash`, Ollama `llama3.2`. Speech: Settings → local Whisper (free, slower) or Groq Whisper (fast).
Groq free tier ≈ 8k tokens/min: long evaluations pause and retry automatically.

Claude and OpenAI need keys in `.env`: `ANTHROPIC_API_KEY` (model `ANTHROPIC_MODEL`, e.g. claude-sonnet-5-5) and `OPENAI_API_KEY` (`OPENAI_MODEL`, e.g. gpt-5). Replace the `REPLACE_WITH_...` placeholder, then `docker compose up -d backend`. Until then they appear disabled ("add key in .env") in every model picker and in Settings.

## Corporate network note
Your network re-signs HTTPS traffic to Google with a company root CA. It is exported to
`backend/certs/corporate-root-ca.crt` (gitignored) and trusted inside the backend image. If you change networks/laptops,
replace that file and rebuild the backend.

## Database migrations
The backend applies Alembic migrations on every start (existing databases are stamped automatically on the first start after
upgrading; nothing is recreated or deleted). See README, *Database migrations*.

## Dev mode without Docker (optional)
```powershell
docker compose up -d postgres neo4j
cd backend; .\.venv\Scripts\Activate.ps1; uvicorn app.main:app --port 8000
```
```powershell
cd frontend; npm run dev
```
