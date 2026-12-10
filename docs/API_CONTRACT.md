# API Contract (backend ⇄ frontend)

Base URL: `http://localhost:8000/api`. JSON. Auth: `Authorization: Bearer <jwt>` on all routes except `/auth/login` and `/health`.
WebSocket auth: `?token=<jwt>`. Errors: `{ "detail": "message" }` with proper status.
IDs are UUID strings. Timestamps ISO-8601 UTC.

## Auth
- `POST /auth/login` `{username,password}` → `{access_token, user:{username, roles:["admin","interviewer","approver"]}}`
- `GET /auth/me` → user

## Health / settings
- `GET /health` → `{status, postgres, neo4j, ollama, groq, gemini, speech}` each `"ok"|"down"|"not_configured"`
- `GET /settings` → `{providers:[{id:"groq"|"gemini"|"ollama", model, configured:bool, daily_budget, used_today}], speech_engine:"local"|"groq"}`
- `PUT /settings` `{speech_engine?, budgets?:{groq?:int,gemini?:int}}`
- `GET /llm/models` → `[{provider, model, configured}]`

## Dashboard
- `GET /dashboard` → `{agents, swarms, runs_total, runs_active, approvals_pending, recent_runs:[Run], token_usage:[{provider, tokens_today, budget}]}`

## Agents (Agent Studio)
Agent: `{id, key, name, role, description, system_prompt, tools:[string], default_provider, default_model, input_schema, output_schema, pack, version, status:"draft"|"pending_approval"|"published", updated_at}`
- `GET /agents`, `GET /agents/{id}`, `POST /agents`, `PUT /agents/{id}` (edits create draft), `DELETE /agents/{id}`
- `POST /agents/{id}/publish` → creates approval (type `agent_publish`), status → `pending_approval`
- `POST /agents/{id}/test` `{input:object, provider, model}` → `{output, tokens, latency_ms}`
- `GET /agents/{id}/versions`

## Swarms (Swarm Designer)
Swarm: `{id, key, name, description, pack, version, status, definition:{nodes:[Node], edges:[Edge]}, updated_at}`
Node: `{id, type:"agent"|"moderator"|"approval"|"parallel"|"join"|"async"|"condition", label, agent_key?, config?:object, position:{x,y}}`
Edge: `{id, source, target, condition?:string}`
- `GET /swarms`, `GET /swarms/{id}`, `POST /swarms`, `PUT /swarms/{id}`, `DELETE /swarms/{id}`
- `POST /swarms/{id}/validate` → `{valid, errors:[string]}`
- `POST /swarms/{id}/publish` → approval (type `swarm_publish`)
- `GET /swarms/{id}/versions`

## Runs (Run Console)
Run: `{id, swarm_id, swarm_name, status:"queued"|"running"|"waiting_approval"|"completed"|"failed"|"cancelled", provider, model, input, output, tokens_total, started_at, finished_at, error}`
Step: `{id, run_id, node_id, agent_key, label, status:"pending"|"running"|"completed"|"failed"|"skipped"|"waiting", input, output, tokens, latency_ms, started_at, finished_at, error, tool_calls:[{tool, args, result_preview}]}`
- `POST /runs` `{swarm_id, input:object, provider, model}` → Run
- `GET /runs?status=&swarm_id=`, `GET /runs/{id}` → `Run & {steps:[Step]}`
- `POST /runs/{id}/cancel`, `POST /runs/{id}/retry`
- `WS /ws/runs/{id}` events: `{type:"run_status"|"step_started"|"step_completed"|"step_failed"|"log"|"approval_required", data}`

## Approvals
Approval: `{id, type:"final_verdict"|"agent_publish"|"swarm_publish", status:"pending"|"approved"|"rejected", title, summary, payload, run_id?, entity_id?, requested_at, decided_at, decided_by, comment}`
- `GET /approvals?status=`, `GET /approvals/{id}`
- `POST /approvals/{id}/decide` `{decision:"approve"|"reject", comment}` → resumes run / publishes entity

## Audit
AuditEvent: `{id, ts, actor, action, entity_type, entity_id, details, hash, prev_hash}`
- `GET /audit?entity_type=&action=&limit=&offset=` → `{items, total}`
- `GET /audit/verify` → `{valid, checked}`

## Knowledge graph
- `GET /graph?label=&limit=` → `{nodes:[{id,label,name,props}], edges:[{id,source,target,type}]}`
- `GET /graph/stats` → `{labels:{Label:count}, relationships:int}`
- `POST /knowledge/documents` (multipart file .md/.txt/.pdf) → indexes into RAG + graph Document node
- `GET /knowledge/documents`

## Integrations (MCP)
- `GET /mcp/servers` → `[{id, name, description, transport, status:"ok"|"down", tools:[{name, description, input_schema}], allowed_agents:[string]}]`
- `POST /mcp/servers/{id}/tools/{tool}/call` `{args}` → `{result}` (admin test)

## Interview pack
Job: `{id, title, description, skills:[string], created_at}`; Candidate: `{id, name, email, resume_text, created_at}`
Interview: `{id, job_id, candidate_id, status:"scheduled"|"screened"|"live"|"completed"|"evaluated"|"approved"|"rejected", screening, evaluation, report, run_ids:[string], created_at}`
- `GET/POST /interview/jobs`, `GET/POST /interview/candidates` (POST candidates accepts multipart with resume file, or JSON with resume_text)
- `GET/POST /interview/interviews` `{job_id, candidate_id}`, `GET /interview/interviews/{id}` → `& {segments:[{id, speaker:"interviewer"|"candidate", text, ts}], suggestions:[{id,text,ts}]}`
- `POST /interview/interviews/{id}/screen` `{provider, model}` → starts swarm `interview-screening`, returns Run
- `POST /interview/interviews/{id}/segments` `{speaker, text}` (manual/typed transcript)
- `POST /interview/interviews/{id}/suggest` `{provider, model}` → `{suggestions:[string], run_id}`
- `POST /interview/interviews/{id}/evaluate` `{provider, model}` → starts swarm `interview-evaluation` (ends at approval gate), returns Run
- `WS /ws/interview/{id}/audio?token=` client sends binary audio chunks (webm/opus, ~4s); server sends `{type:"segment", data:{speaker,text,ts}}`, `{type:"suggestions", data:[string]}`, `{type:"error", data}`


## Interview pack additions (v2)
Status values: `scheduled, screened, live, transcribed, evaluating, evaluated, approved, rejected` (+ legacy `completed`).
Interview objects now also carry `job` (with `rubric`, `rubric_effective`, `rubric_is_default`, `fingerprint`), `candidate`, `recording`, `human_scores`,
`comparison`, `evaluation_stale`, `screening_stale`; segments carry `source` (live|typed|recording), `start_sec`, `time` (mm:ss).
- `POST /interview/interviews/intake` multipart or JSON: `name, email, job_title, job_description | jd_file(.pdf/.docx/.txt/.md), skills (comma list, optional; blank = heuristic extraction), resume_text | resume(file)` -> interview detail (+`job_reused`). Job is reused when title (case-insens.) and JD text match.
- `PUT /interview/interviews/{id}` same fields, all optional (unsent = unchanged). A job shared with other interviews is forked first (`job_forked: true`). Previous evaluation is kept; `evaluation_stale` becomes true.
- `PUT /interview/interviews/{id}/rubric` `{rubric:[{name,weight,description,levels:{"1".."5"}}] | null}` (null = default); weights normalised to 100.
- `POST /interview/interviews/{id}/rubric/suggest` `{provider, model}` -> `{rubric}` (not saved; agent `rubric_builder`).
- `PUT /interview/interviews/{id}/segments/{sid}` `{speaker?, text?}` (flip speaker).
- `POST /interview/interviews/{id}/recording?provider=&model=` multipart `file` (mp3,wav,m4a,webm,mp4,mov,ogg,flac,aac; max `MAX_RECORDING_MB`=500, `MAX_RECORDING_MINUTES`=180) -> 202 recording state. `GET .../recording` -> `{status: none|uploaded|converting|transcribing|labeling|done|failed, stage, percent, filename, size, duration_sec, segments, warnings[], error}`. `POST .../recording/relabel` `{provider, model}` re-runs speaker labelling (agent `speaker_labeling`).
- `PUT /interview/interviews/{id}/human-scores` `{scores:{competency: 1-5|null}, recommendation?, notes?}` (audited `interview.human_scores`).
- `GET /interview/accuracy` -> `{interviews, avg_agreement_pct, avg_abs_diff, disagreements, recommendation_match_pct, items[]}`.
- Evaluation output: `competencies[{name, weight, score 1-5, confidence, evidence[], evidence_refs[{quote,time}], reasoning}]`, `overall_score` (weighted, computed in code), `scale:"1-5"`, `coverage`, `not_assessed`, `rubric`, `job_fingerprint`. `comparison`: `{rows[{name,weight,ai,human,diff,disagree}], agreement_pct, avg_abs_diff, disagreements[], human_overall}`; disagree = |diff| >= 2, agreement = 100*(1-mean|diff|/4).
