import type * as T from './types'

const RAW_API: string = (import.meta.env.VITE_API_URL as string) || 'http://localhost:8000/api'
// a relative value ("/api") means: same host as the page (nginx proxies it), so one public URL serves UI + API
export const API_URL: string = RAW_API.startsWith('/') ? window.location.origin + RAW_API : RAW_API
export const WS_URL = API_URL.replace(/^http/, 'ws')
const KEY = 'swarm_token'
let memToken: string | null = null // fallback when localStorage is blocked (e.g. Teams iframe storage partitioning)
export const getToken = (): string | null => { try { return localStorage.getItem(KEY) ?? memToken } catch { return memToken } }
export const setToken = (t: string | null) => {
  memToken = t
  try { t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY) } catch { /* ignore */ }
}
export interface TeamsStatus { callId?: string; call_id?: string; state: string; recording?: boolean; participants?: { msi: number; aadId: string | null; displayName: string; kind: string }[]; error?: string | null; audio_connected?: boolean; last_audio_at?: string | null }

export class ApiError extends Error { constructor(public status: number, msg: string) { super(msg) } }

async function req<R = any>(method: string, path: string, body?: any, form = false): Promise<R> {
  const headers: Record<string, string> = {}
  const tok = getToken()
  if (tok) headers.Authorization = `Bearer ${tok}`
  if (body !== undefined && !form) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(API_URL + path, { method, headers, body: body === undefined ? undefined : form ? body : JSON.stringify(body) })
  } catch {
    throw new ApiError(0, `Cannot reach the API at ${API_URL}. Is the backend running?`)
  }
  if (res.status === 401 && !path.startsWith('/auth/login') && !/\/(versions|usage)$/.test(path)) {
    setToken(null)
    if (!location.pathname.startsWith('/login') && !location.pathname.startsWith('/teams/') && !location.pathname.startsWith('/capture/')) location.href = '/login'
  }
  if (!res.ok) {
    let msg = res.statusText
    try { const j = await res.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail ?? j) } catch { /* ignore */ }
    throw new ApiError(res.status, msg)
  }
  if (res.status === 204) return undefined as R
  return res.json()
}
const get = <R = any>(p: string) => req<R>('GET', p)
const post = <R = any>(p: string, b?: any) => req<R>('POST', p, b ?? {})
const put = <R = any>(p: string, b: any) => req<R>('PUT', p, b)
const del = <R = any>(p: string) => req<R>('DELETE', p)
const qs = (o: Record<string, any>) => {
  const p = new URLSearchParams()
  Object.entries(o).forEach(([k, v]) => { if (v !== undefined && v !== '' && v !== null) p.set(k, String(v)) })
  const s = p.toString(); return s ? '?' + s : ''
}

export const api = {
  login: (username: string, password: string) => post<{ access_token: string; user: T.User }>('/auth/login', { username, password }),
  me: () => get<T.User>('/auth/me'),
  health: () => get<T.Health>('/health'),
  settings: () => get<T.Settings>('/settings'),
  putSettings: (b: any) => put<T.Settings>('/settings', b),
  models: () => get<T.LlmModel[]>('/llm/models'),
  dashboard: () => get<T.Dashboard>('/dashboard'),

  agents: () => get<T.Agent[]>('/agents'),
  agent: (id: string) => get<T.Agent>(`/agents/${id}`),
  createAgent: (b: Partial<T.Agent>) => post<T.Agent>('/agents', b),
  updateAgent: (id: string, b: Partial<T.Agent>) => put<T.Agent>(`/agents/${id}`, b),
  deleteAgent: (id: string) => del(`/agents/${id}`),
  publishAgent: (id: string) => post<T.Approval>(`/agents/${id}/publish`),
  testAgent: (id: string, b: { input: any; provider?: string; model?: string }) => post<{ output: any; tokens: number; latency_ms: number }>(`/agents/${id}/test`, b),
  agentUsage: (id: string) => get<T.AgentUsage[]>(`/agents/${id}/usage`),
  agentVersions: (id: string) => get<any[]>(`/agents/${id}/versions`),

  swarms: () => get<T.Swarm[]>('/swarms'),
  swarm: (id: string) => get<T.Swarm>(`/swarms/${id}`),
  createSwarm: (b: Partial<T.Swarm>) => post<T.Swarm>('/swarms', b),
  updateSwarm: (id: string, b: Partial<T.Swarm>) => put<T.Swarm>(`/swarms/${id}`, b),
  deleteSwarm: (id: string) => del(`/swarms/${id}`),
  validateSwarm: (id: string) => post<{ valid: boolean; errors: string[] }>(`/swarms/${id}/validate`),
  publishSwarm: (id: string) => post<T.Approval>(`/swarms/${id}/publish`),
  swarmVersions: (id: string) => get<any[]>(`/swarms/${id}/versions`),

  runs: (f: { status?: string; swarm_id?: string } = {}) => get<T.Run[]>('/runs' + qs(f)),
  run: (id: string) => get<T.Run>(`/runs/${id}`),
  startRun: (b: { swarm_id: string; input: any; provider?: string; model?: string }) => post<T.Run>('/runs', b),
  cancelRun: (id: string) => post<T.Run>(`/runs/${id}/cancel`),
  retryRun: (id: string) => post<T.Run>(`/runs/${id}/retry`),

  approvals: (status?: string) => get<T.Approval[]>('/approvals' + qs({ status })),
  approval: (id: string) => get<T.Approval>(`/approvals/${id}`),
  decide: (id: string, decision: 'approve' | 'reject', comment: string) => post<T.Approval>(`/approvals/${id}/decide`, { decision, comment }),

  audit: (f: { entity_type?: string; action?: string; limit?: number; offset?: number }) => get<{ items: T.AuditEvent[]; total: number }>('/audit' + qs(f)),
  verifyAudit: () => get<{ valid: boolean; checked: number }>('/audit/verify'),

  graph: (f: { label?: string; limit?: number }) => get<{ nodes: T.GraphNode[]; edges: T.GraphEdge[] }>('/graph' + qs(f)),
  graphStats: () => get<{ labels: Record<string, number>; relationships: number }>('/graph/stats'),
  knowledgeDocs: () => get<any[]>('/knowledge/documents'),
  uploadKnowledge: (file: File) => { const f = new FormData(); f.append('file', file); return req('POST', '/knowledge/documents', f, true) },

  mcpServers: () => get<T.McpServer[]>('/mcp/servers'),
  callTool: (id: string, tool: string, args: any) => post<{ result: any }>(`/mcp/servers/${id}/tools/${encodeURIComponent(tool)}/call`, { args }),

  interviews: () => get<T.Interview[]>('/interview/interviews'),
  interview: (id: string) => get<T.Interview>(`/interview/interviews/${id}`),
  intake: (f: FormData) => req<T.Interview>('POST', '/interview/interviews/intake', f, true),
  updateInterview: (id: string, f: FormData) => req<T.Interview>('PUT', `/interview/interviews/${id}`, f, true),
  saveRubric: (id: string, rubric: T.RubricItem[] | null) => put<T.Interview>(`/interview/interviews/${id}/rubric`, { rubric }),
  suggestRubric: (id: string, b: { provider: string; model: string }) => post<{ rubric: T.RubricItem[] }>(`/interview/interviews/${id}/rubric/suggest`, b),
  saveHuman: (id: string, b: { scores: Record<string, number | null>; recommendation?: string | null; notes?: string }) => put<T.Interview>(`/interview/interviews/${id}/human-scores`, b),
  accuracy: () => get<T.Accuracy>('/interview/accuracy'),
  patchSegment: (id: string, sid: string, b: { speaker?: string; text?: string }) => put(`/interview/interviews/${id}/segments/${sid}`, b),
  recording: (id: string) => get<T.Recording>(`/interview/interviews/${id}/recording`),
  uploadRecording: (id: string, file: File, provider: string, model: string) => { const f = new FormData(); f.append('file', file); return req<T.Recording>('POST', `/interview/interviews/${id}/recording${qs({ provider, model })}`, f, true) },
  relabel: (id: string, b: { provider: string; model: string }) => post<T.Recording>(`/interview/interviews/${id}/recording/relabel`, b),
  screen: (id: string, b: { provider: string; model: string }) => post<T.Run>(`/interview/interviews/${id}/screen`, b),
  addSegment: (id: string, b: { speaker: string; text: string }) => post(`/interview/interviews/${id}/segments`, b),
  suggest: (id: string, b: { provider: string; model: string }) => post<{ suggestions: string[]; set: T.LiveSet; run_id: string | null }>(`/interview/interviews/${id}/suggest`, b),
  ats: (id: string, b: { provider: string; model: string }) => post<T.Run>(`/interview/interviews/${id}/ats`, b),
  teamsJoin: (id: string, b: { join_url: string; interviewer_aad_id: string | null }) => post<{ call_id: string; state: string }>(`/interview/interviews/${id}/teams/join`, b),
  teamsLeave: (id: string) => post<{ state: string }>(`/interview/interviews/${id}/teams/leave`),
  teamsStatus: (id: string) => get<TeamsStatus>(`/interview/interviews/${id}/teams/status`),
  evaluate: (id: string, b: { provider: string; model: string }) => post<T.Run>(`/interview/interviews/${id}/evaluate`, b),
}

export function openWs(path: string): WebSocket {
  return new WebSocket(`${WS_URL}${path}?token=${encodeURIComponent(getToken() || '')}`)
}

/** WebSocket that reconnects with backoff until close() is called. onMessage receives parsed JSON. */
export function openWsRetry(path: string, onMessage: (m: any) => void, onState?: (live: boolean) => void) {
  let ws: WebSocket | null = null, stopped = false, tries = 0, timer: any
  const connect = () => {
    if (stopped) return
    ws = openWs(path)
    ws.onopen = () => { tries = 0; onState?.(true) }
    ws.onmessage = ev => { try { onMessage(JSON.parse(ev.data)) } catch { /* ignore */ } }
    ws.onclose = () => { onState?.(false); if (!stopped) timer = setTimeout(connect, Math.min(1000 * 2 ** tries++, 15000)) }
    ws.onerror = () => ws?.close()
  }
  connect()
  return { close: () => { stopped = true; clearTimeout(timer); ws?.close() } }
}
