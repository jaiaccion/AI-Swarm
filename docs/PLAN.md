# Swarm Platform — Plan (v1: Interview Evaluator)

AI-SDLC flow: **Spec → Plan → Build → Test → Deploy (Docker)**. One branch, all features, phase gates below.

## 1. Goal
A reusable platform to create AI agents, compose them into swarms coordinated by a Moderator, run them
(sequential / parallel / async), gate risky outputs with human approval, and audit everything.
v1 use case: **Interview Evaluator**. Migration (use case 2) is designed for, not built.

Success for v1: every run fully traced; zero final verdicts or agent/swarm publishes without approval;
token usage tracked per run; new use case addable by config (agents + swarm + MCP tools), no core code change.

## 2. Decisions
| Area | Choice |
|---|---|
| Orchestration | LangGraph (swarm JSON compiled to a StateGraph; Postgres checkpointer for resume/approval interrupts) |
| LLMs | Groq, Gemini, Ollama llama3.2 — user picks model per run; token budget per provider enforced |
| Speech | Local faster-whisper (default) or Groq Whisper, configurable |
| Storage | Postgres (platform data, runs, audit, checkpoints) + Neo4j (knowledge graph) |
| Integrations | Own MCP servers (Python MCP SDK) |
| Backend | Python 3.11, FastAPI, SQLAlchemy + Alembic, WebSockets |
| Frontend | React + Vite + TypeScript, React Flow (designer + graph), prototype theme (DM Sans/Manrope, green palette) |
| Auth | Single local admin (admin + interviewer + approver rights) |
| Deploy | docker-compose: api, web, postgres, neo4j, ollama, mcp servers |
| Secrets | `.env` only (GROQ_API_KEY, GEMINI_API_KEY); never sent to UI |

## 3. Architecture
```
React UI ──REST/WS──> FastAPI
                       ├─ Registry (agents, swarms, versions)
                       ├─ Swarm Runtime (LangGraph compiler + Moderator)
                       │     ├─ LLM Gateway (Groq/Gemini/Ollama, token meter, budgets)
                       │     └─ MCP Client ──> MCP servers: speech, knowledge(RAG), candidates, reports
                       ├─ Approval service (LangGraph interrupt → queue → resume)
                       ├─ Audit log (append-only, hash-chained)
                       └─ Graph sync ──> Neo4j
                      Postgres
```

**Platform-generic core vs use-case packs.** Core knows nothing about interviews. A *use-case pack*
(`packs/interview/`) contributes: agent definitions, swarm templates, prompts, MCP servers, UI panels
(e.g. live copilot screen). Migration later = `packs/migration/`.

### Swarm definition (what the visual canvas saves)
```json
{ "id":"interview-eval", "version":3,
  "nodes":[{"id":"screen","type":"agent","agent":"resume_screener"},
           {"id":"eval","type":"agent","agent":"evaluator"},
           {"id":"report","type":"agent","agent":"reporter"},
           {"id":"gate","type":"approval","policy":"final_verdict"}],
  "edges":[{"from":"screen","to":"eval"},{"from":"eval","to":"report"},{"from":"report","to":"gate"}] }
```
Node types: `agent`, `moderator`, `approval`, `parallel` (fan-out/fan-in), `async` (fire-and-continue), `condition`.

### Agent definition
name, role, system prompt, allowed MCP tools (permissions), default model, input/output schema, version, status (draft/published).

## 4. Interview swarm (v1 agents)
Moderator coordinates; reuses logic from `interview_assistant_final_v9 1`.
1. **Context agent** — builds interview context from JD, candidate, role.
2. **Resume/JD screener** — fit score, gaps, question plan. *(new)*
3. **Role analysis** — skills/competencies rubric.
4. **Retrieval** — RAG over knowledge MCP.
5. **Turn analysis** (live) — analyses each transcript turn.
6. **Question generation** (live) — suggested follow-ups.
7. **Evaluation** — score per competency with evidence + confidence.
8. **Report** — final report + hire recommendation → **approval gate**.

Flows: Pre-interview (1→2,3 parallel→4), Live (transcript stream → 5→6 async loop), Post (7→8→approval).

## 5. Sections (all functional in v1)
- **Dashboard** — counts, active runs, pending approvals, token usage by provider.
- **Agent Studio** — CRUD agents, prompt, tools, model, test-run; publish requires approval.
- **Swarm Designer** — React Flow canvas, drag agents/gates, validate, version; publish requires approval.
- **Run Console** — start run (choose model), live step timeline over WS, inputs/outputs/tokens per step, retry/cancel.
- **Interview workspace** — upload resume/JD, live copilot (mic + transcript + suggestions), evaluation view.
- **Approvals** — queue, diff/preview, approve/reject with comment; resumes the LangGraph run.
- **Audit** — filterable, immutable log of every action, tool call and decision.
- **Knowledge Graph** — Neo4j view: org, roles, skills, candidates, agents, swarms, runs, memory.
- **Integrations** — MCP servers list, health, tools exposed, which agents may use them.
- **Settings** — providers, token budgets, speech engine.

## 6. Data model (Postgres)
agents, agent_versions, swarms, swarm_versions, runs, run_steps, approvals, audit_events,
mcp_servers, llm_usage, candidates, jobs, interviews, transcript_segments, evaluations, reports, settings.
Neo4j nodes: Organization, Role, Skill, Candidate, Interview, Agent, Swarm, Run, Tool, Document; synced from Postgres events.

## 7. Project layout
```
swarm-platform/
  docs/            PLAN.md, ARCHITECTURE.md, DECISIONS.md, TASKS.md
  backend/app/     api/ core/(runtime, llm, mcp, approvals, audit, graph) db/ models/
  packs/interview/ agents/ swarms/ prompts/ mcp_servers/
  frontend/src/    theme/ components/ pages/ api/
  docker-compose.yml  .env.example
```

## 8. Build phases (gate = it runs + smoke test)
1. **Foundation** — repo, docker-compose (postgres, neo4j, ollama), FastAPI skeleton, DB migrations, React shell with prototype theme + nav.
2. **LLM gateway + MCP** — Groq/Gemini/Ollama adapters, token meter/budgets; MCP servers: speech, knowledge, candidates, reports.
3. **Runtime** — agent/swarm registry, JSON→LangGraph compiler, Moderator, parallel/async nodes, run tracing + WS events.
4. **Approvals & Audit** — interrupt/resume, approval queue, hash-chained audit.
5. **Interview pack** — port 7 agents + screener, three swarm templates, interview workspace + live copilot.
6. **Studio & Designer** — Agent Studio, React Flow Swarm Designer, versioning/publish flow.
7. **Knowledge Graph + Dashboard + Integrations UI.**
8. **Test & deploy** — smoke/API tests for runtime, approvals, interview flow; full docker-compose up; README.

## 9. Risks
- Groq/Gemini free-tier limits → budgets, per-run model choice, Ollama fallback message.
- Local Whisper/Ollama speed on laptop → Groq Whisper option, small models.
- Scope is large for one pass → phases build on each other; each gate leaves a running app.
- Candidate data privacy → local storage only, no keys in UI, audit of every access.

## 10. Open items (assumed unless you change them)
- API keys in `.env`; candidate data stays local.
- Knowledge docs from `packs/interview/knowledge/` as today.
