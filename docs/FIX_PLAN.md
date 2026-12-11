# Fix plan (2026-12-11)

## Shared contract
- Model option ids (fixed): groq, claude, codex, gemini, qwen, llama3.2
  - groq -> (groq, settings.groq_model); claude -> (anthropic, settings.anthropic_model); codex -> (openai, settings.openai_model); gemini -> (gemini, settings.gemini_model); qwen -> (ollama, "qwen2.5"); llama3.2 -> (ollama, "llama3.2")
- Global model stored as SettingKV(key="active_model", value={"id": "<option id>"}).
- Backend helper in gateway.py: `async def resolve_model(provider: str|None, model: str|None) -> tuple[str,str]` — provider given -> return (provider, model or default_model(provider)); else read active_model and map; none set -> raise ProviderNotConfigured("No global model selected — choose one in Settings").
- GET /api/llm/models returns exactly the 6 entries: [{id,label,provider,model,configured}]. Ollama ones configured only if /api/tags lists the tag.
- GET/PUT /api/settings include active_model: str|null.
- Frontend `useModelChoice()` in ui.tsx keeps shape {provider, model, ready} but returns global model from /settings. `ModelPicker` becomes read-only badge (same export name).
- Frontend api.startRun(swarm_id, input) with provider/model optional; api.agentUsage(aid) -> GET /agents/{aid}/usage returning [{swarm_id,name,key,status,nodes:[{id,type,agent,label}],edges:[{source,target}]}].

## WP-A backend platform
Files: backend/app/core/llm/gateway.py, backend/app/api/system.py, backend/app/api/runs.py, backend/app/core/runtime/executor.py, backend/app/api/registry.py, backend/tests/test_models.py (new)
1. gateway: MODEL_OPTIONS + resolve_model; rewrite list_models to 6 options (no Groq live listing, no arbitrary Ollama tags e.g. nomic).
2. system.py: active_model in SettingsIn (validate) + get_settings; persist + audit.
3. runs.py: provider optional, resolve_model before start; ProviderNotConfigured -> 400.
4. executor.py: create_run validates >=1 node and agent keys resolve, clear RunError; never use agent default_provider/model.
5. registry.py: test_agent provider optional via resolve_model; _versions guard null created_at; new GET /agents/{aid}/usage; consistent auth deps.

## WP-B frontend platform
Files: frontend/src/components/ui.tsx, frontend/src/api/client.ts, frontend/src/api/types.ts, frontend/src/App.tsx, frontend/src/components/Layout.tsx, frontend/src/pages/Settings.tsx, AgentStudio.tsx, SwarmDesigner.tsx, Runs.tsx, Dashboard.tsx (if it has pickers), delete KnowledgeGraph.tsx, new components/ModelGate.tsx, components/ErrorBoundary.tsx
1. ui.tsx useModelChoice from settings; ModelPicker -> read-only "Model: X · change in Settings".
2. client.ts additions above.
3. ModelGate: modal chooser of 6 options when active_model null.
4. Settings: Model section (6 radio cards with configured status).
5. ErrorBoundary around routes keyed by pathname.
6. Remove Knowledge Graph route/nav/page.
7. AgentStudio bug: setF({...blank,...a, tools: a.tools ?? [], input_schema ?? {}, output_schema ?? {}}); guard s.tools ?? []; remove default provider/model fields and TestPanel picker; add read-only "How it's used" card (prompt, tools, per-swarm read-only ReactFlow from api.agentUsage).
8. SwarmDesigner: collapsible plain-language explainer + "Run now" modal (JSON input) -> api.startRun -> navigate /runs/:id.
9. Runs: remove picker.

## WP-C interview pack
Files: backend/packs/interview/pack.py, live.py, recording.py, _common.py (mcp_servers), prompts/live_followup.md, agents/live_followup.json, frontend/src/pages/InterviewDetail.tsx, CopilotCompact.tsx, components/useLiveCapture.ts, new backend/scripts/simulate_recording.py
1. Global model: LLMIn provider optional; every handler calls gateway.resolve_model; LiveSession resolves at WS start.
2. One "Start listening" button: mic + getDisplayMedia (stop video track); cancel/no audio -> single-mic fallback with LLM labelling. One Stop. Mode badge. Remove call-audio buttons and ModelPickers.
3. Adaptive follow-ups: is_question(); latest_interviewer_question(); assemble_context adds live.current {question, answer, matched_suggestion_id, own_question} and live.unasked; apply_result marks asked/stale, own_question; similar() bidirectional containment + difflib >=0.6.
4. Prompt: follow-ups grounded in actual latest interviewer question + answer; drop stale unasked; never repeat asked. Agent input schema adds current, unasked.
5. maybe_trigger: force run once per interviewer question after candidate answer >= MIN_ANSWER_WORDS; parenthesize condition; send item status.
6. Frontend: asked badge/strike-through, hide stale, "own question" on log.
7. Logic: record own questions without assessment; skim _common.py scoring (clamp, zero weight sum).
8. simulate_recording.py: Windows SAPI TTS (two voices) for 3 ~5-min two-speaker interviews, noise mixed into #3 via ffmpeg anoisesrc; login, create test interview, upload via existing endpoint, poll, print speaker-label accuracy + evaluation summary.
