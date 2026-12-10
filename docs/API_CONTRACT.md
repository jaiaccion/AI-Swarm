# API Contract (backend ⇄ frontend)

Base URL: `http://localhost:8000/api`. JSON. Auth: `Authorization: Bearer <jwt>` on all routes except `/auth/login` and `/health`.
WebSocket auth: `?token=<jwt>`. Errors: `{ "detail": "message" }` with proper status.
IDs are UUID strings. Timestamps ISO-8601 UTC.

## Auth
- `POST /auth/login` `{username,password}` → `{access_token, user:{username, roles:["admin","interviewer","approver"]}}`
- `GET /auth/me` → user

## Health / settings
- `GET /health` → `{status, postgres, neo4j, ollama, groq, gemini, anthropic, openai, speech}` each `"ok"|"down"|"not_configured"`
- `GET /settings` → `{providers:[{id:"groq"|"gemini"|"ollama"|"anthropic"|"openai", model, configured:bool, daily_budget, used_today}], speech_engine:"local"|"groq"}`
- `PUT /settings` `{speech_engine?, budgets?:{groq?:int,gemini?:int,anthropic?:int,openai?:int}}`
- `GET /llm/models` → `[{provider, model, configured}]` (anthropic: claude-sonnet-5-5, claude-opus-5-5, claude-haiku-5-5; openai: gpt-5, gpt-5-mini; `configured:false` until the key in `.env` is not a `REPLACE_WITH...` placeholder)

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
- `POST /interview/interviews/{id}/suggest` `{provider, model}` → `{suggestions:[string], set:LiveSet, run_id:null}` (manual "Refresh suggestions"; see Live copilot v3)
- `POST /interview/interviews/{id}/evaluate` `{provider, model}` → starts swarm `interview-evaluation` (ends at approval gate), returns Run
- `WS /ws/interview/{id}/audio?token=` see "Live copilot v3" below (the v1 protocol of unprefixed chunks still works).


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


## Live copilot v3, ATS and providers
**Providers.** `anthropic` (Messages API) and `openai` (Chat Completions) join groq/gemini/ollama in the LLM gateway with the same metering, daily budgets (`ANTHROPIC_DAILY_TOKEN_BUDGET`, `OPENAI_DAILY_TOKEN_BUDGET`), 429/5xx retry and audit. Keys/models come from `.env` (`ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `OPENAI_API_KEY`, `OPENAI_MODEL`); a value starting with `REPLACE_WITH` means not configured.

**Profile / ATS.** `POST /interview/interviews/{id}/ats` `{provider, model}` -> Run (swarm `interview-ats`, agent `ats_analyzer`); 400 when the candidate has no resume. Result is stored on the interview (`ats`, `ats_stale`) and also exposed in the list:
`ats: {ats_score 0-100 (weighted total computed in code), breakdown:[{key,label,score,weight,note}] (skills_match 35, experience_relevance 25, seniority_fit 15, education_certifications 10, keyword_match 15; keyword score computed from the keyword lists), matched_keywords (verified against the resume text), missing_keywords, strengths, gaps, detected_level:"junior|mid|senior", suggested_start_difficulty:"easy|medium|hard", years_experience, summary, job_fingerprint, run_id, analyzed_at}`. `POST .../screen` (old screening swarm) remains but the UI no longer uses it.

**Audio WebSocket** `WS /ws/interview/{id}/audio?token=`.
- Client -> server binary: each frame is one standalone webm/opus chunk (~4 s). **Prefix byte `0x01` = interviewer stream (microphone), `0x02` = candidate stream (call audio from getDisplayMedia)**, followed by the audio bytes. Unprefixed frames (first byte not 1/2) = single-mic mode: the speaker is labelled by the `speaker_labeling` agent from context.
- Client -> server text (JSON): `{type:"config", provider, model, auto?:bool, speaker?:"interviewer|candidate"|null}` (any time; `speaker` forces one speaker for unprefixed frames, legacy) and `{type:"refresh"}` (force a suggestion run).
- Server -> client: `{type:"segment", data:{id, speaker, text, ts, merged, source}}` (a `merged:true` message carries the full text of the turn that was extended; upsert by `id`), `{type:"relabel", data:[{id, speaker}]}` (single-mic labelling result), `{type:"suggestions", data:[string], set:LiveSet, level}`, `{type:"status", data:{suggesting:bool, reason}}`, `{type:"error", data}`.
- Server behaviour: chunks of each stream are transcribed in order (speech engine from Settings; Groq Whisper recommended), empty/very short/hallucinated ("Thank you.", repeated loops) chunks are dropped, consecutive same-speaker fragments (< 12 s apart, dual-stream) are merged into one segment. Suggestions run automatically when the candidate finished an answer (the interviewer stream starts, or 3.5 s without new candidate text) with >= 6 new candidate words, at most one run per 12 s and one at a time (`auto:false` disables).

`LiveSet = {id, ts, reason:"manual|pause|interviewer_started", level, items:[{question, why, difficulty:"easy|medium|hard", competency, sample_answer}]}` (2-3 items; agent `live_followup`, replaces `question_generation`).
Interview detail adds `copilot: {sets:[LiveSet] (last 25), asked:[{key, question, difficulty, competency, quality 1-5|null, note, from_suggestion, time}], summary (rolling summary of older turns), summary_upto, level}`. `asked` records every interviewer question with its difficulty (the suggestion's difficulty when the interviewer used a suggestion, otherwise LLM-classified) and the answer quality; the evaluator reads it (turns carry `difficulty`/`competency`).

**Evaluation (additions).** Evaluator input turns are `{i, question, answer, time, difficulty?, competency?}`; it also sees the ATS (`detected_level`). Output adds: `question_breakdown:[{i, question, time, difficulty, difficulty_source:"live|model", competency, quality 1-5, note}]`, `difficulty_profile:{easy|medium|hard:{count, avg_quality}}`, `level_demonstrated`, `role_level` (from ATS), `level_vs_role:"below|meets|above"`. Competencies with matching questions carry `llm_score`, `question_weighted_score` (difficulty weights easy 1 / medium 2 / hard 3) and `questions`; `score` is their mean. `overall_score` remains the weighted mean computed in code. The report repeats `question_breakdown`, `level_demonstrated`, `role_level`, `level_vs_role`.
