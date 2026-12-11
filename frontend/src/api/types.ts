export type Json = any
export interface User { username: string; roles: string[] }
export interface Health { status: string; postgres: string; neo4j: string; ollama: string; groq: string; gemini: string; anthropic: string; openai: string; speech: string }
export interface ProviderSetting { id: string; model: string; configured: boolean; daily_budget: number; used_today: number }
export interface Settings { providers: ProviderSetting[]; speech_engine: 'local' | 'groq'; active_model: string | null }
export interface LlmModel { id: string; label: string; provider: string; model: string; configured: boolean }
export interface Agent {
  id: string; key: string; name: string; role: string; description: string; system_prompt: string
  tools: string[]; default_provider: string; default_model: string; input_schema: Json; output_schema: Json
  pack: string; version: number; status: 'draft' | 'pending_approval' | 'published'; updated_at: string
}
export type NodeType = 'agent' | 'moderator' | 'approval' | 'parallel' | 'join' | 'async' | 'condition'
export interface SwarmNode { id: string; type: NodeType; label: string; agent_key?: string; config?: Json; position: { x: number; y: number } }
export interface SwarmEdge { id: string; source: string; target: string; condition?: string }
export interface Swarm {
  id: string; key: string; name: string; description: string; pack: string; version: number; status: string
  definition: { nodes: SwarmNode[]; edges: SwarmEdge[] }; updated_at: string
}
export interface ToolCall { tool: string; args: Json; result_preview: string }
export interface Step {
  id: string; run_id: string; node_id: string; agent_key: string; label: string
  status: 'pending' | 'running' | 'completed' | 'failed' | 'skipped' | 'waiting'
  input: Json; output: Json; tokens: number; latency_ms: number; started_at: string; finished_at: string
  error: string | null; tool_calls: ToolCall[]
}
export interface Run {
  id: string; swarm_id: string; swarm_name: string
  status: 'queued' | 'running' | 'waiting_approval' | 'completed' | 'failed' | 'cancelled'
  provider: string; model: string; input: Json; output: Json; tokens_total: number
  started_at: string; finished_at: string; error: string | null; steps?: Step[]
}
export interface Approval {
  id: string; type: 'final_verdict' | 'agent_publish' | 'swarm_publish'; status: 'pending' | 'approved' | 'rejected'
  title: string; summary: string; payload: Json; run_id?: string; entity_id?: string
  requested_at: string; decided_at: string; decided_by: string; comment: string
}
export interface AuditEvent { id: string; ts: string; actor: string; action: string; entity_type: string; entity_id: string; details: Json; hash: string; prev_hash: string }
export interface Dashboard {
  agents: number; swarms: number; runs_total: number; runs_active: number; approvals_pending: number
  recent_runs: Run[]; token_usage: { provider: string; tokens_today: number; budget: number }[]
}
export interface GraphNode { id: string; label: string; name: string; props: Json }
export interface GraphEdge { id: string; source: string; target: string; type: string }
export interface McpTool { name: string; description: string; input_schema: Json }
export interface McpServer { id: string; name: string; description: string; transport: string; status: 'ok' | 'down'; tools: McpTool[]; allowed_agents: string[] }
export interface Level { [k: string]: string }
export interface RubricItem { name: string; weight: number; description: string; levels: Level }
export interface Job { id: string; title: string; description: string; skills: string[]; rubric: RubricItem[] | null; rubric_effective: RubricItem[]; rubric_is_default: boolean; jd_filename: string; fingerprint: string; created_at: string }
export interface Candidate { id: string; name: string; email: string; resume_text: string; created_at: string }
export interface Segment { id: string; speaker: 'interviewer' | 'candidate'; text: string; ts: string; source: string; start_sec: number | null; time: string }
export interface Suggestion { id: string; text: string; ts: string }
export type Difficulty = 'easy' | 'medium' | 'hard'
export interface LiveItem { question: string; why: string; difficulty: Difficulty; competency: string; sample_answer: string }
export interface LiveSet { id: string; ts: string; reason: string; level: string | null; items: LiveItem[] }
export interface AskedQ { key: string; question: string; difficulty: Difficulty; competency: string; quality: number | null; note: string | null; from_suggestion?: boolean; time?: string }
export interface Copilot { sets: LiveSet[]; asked: AskedQ[]; summary: string; level: string | null }
export interface AtsRow { key: string; label: string; score: number; weight: number; note: string }
export interface Ats {
  ats_score: number; breakdown: AtsRow[]; matched_keywords: string[]; missing_keywords: string[]; strengths: string[]; gaps: string[]
  detected_level: 'junior' | 'mid' | 'senior' | null; suggested_start_difficulty: Difficulty; summary: string; years_experience: number | null
  job_fingerprint?: string; run_id?: string; analyzed_at?: string
}
export interface Recording { status: 'none' | 'uploaded' | 'converting' | 'transcribing' | 'labeling' | 'done' | 'failed'; stage?: string; percent?: number; filename?: string; size?: number; duration_sec?: number | null; segments?: number; error?: string | null; warnings?: string[] }
export interface CompareRow { name: string; weight: number; ai: number | null; human: number | null; diff: number | null; disagree: boolean }
export interface Comparison { rows: CompareRow[]; compared: number; avg_abs_diff: number | null; agreement_pct: number | null; disagreements: string[]; human_overall: number | null; recommendation: string | null }
export interface HumanScores { scores: Record<string, number>; recommendation?: string | null; notes?: string; by?: string; at?: string }
export interface Accuracy { interviews: number; avg_agreement_pct: number | null; avg_abs_diff: number | null; disagreements: number; recommendation_match_pct: number | null; items: { interview_id: string; candidate: string; job: string; agreement_pct: number; disagreements: number }[] }
export interface Interview {
  id: string; job_id: string; candidate_id: string
  status: 'scheduled' | 'screened' | 'live' | 'transcribed' | 'evaluating' | 'completed' | 'evaluated' | 'approved' | 'rejected'
  screening: Json; evaluation: Json; report: Json; run_ids: string[]; created_at: string
  ats: Ats | null; ats_stale?: boolean; copilot?: Copilot
  job: Job | null; candidate: Candidate | null; evaluation_stale: boolean; screening_stale: boolean
  human_scores: HumanScores | null; recording: Recording | null; comparison: Comparison | null
  segments?: Segment[]; suggestions?: Suggestion[]; job_reused?: boolean; job_forked?: boolean
}
export interface AgentUsage { swarm_id: string; name: string; key: string; status: string; nodes: { id: string; type: string; agent?: string; label: string }[]; edges: { source: string; target: string }[] }
