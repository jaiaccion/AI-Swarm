import type * as T from './types'

export const API_URL: string = (import.meta.env.VITE_API_URL as string) || 'http://localhost:8000/api'
export const WS_URL = API_URL.replace(/^http/, 'ws')
const KEY = 'swarm_token'
export const getToken = () => localStorage.getItem(KEY)
export const setToken = (t: string | null) => (t ? localStorage.setItem(KEY, t) : localStorage.removeItem(KEY))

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
  if (res.status === 401 && !path.startsWith('/auth/login')) {
    setToken(null)
    if (!location.pathname.startsWith('/login')) location.href = '/login'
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
  testAgent: (id: string, b: { input: any; provider: string; model: string }) => post<{ output: any; tokens: number; latency_ms: number }>(`/agents/${id}/test`, b),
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
  startRun: (b: { swarm_id: string; input: any; provider: string; model: string }) => post<T.Run>('/runs', b),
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

  jobs: () => get<T.Job[]>('/interview/jobs'),
  createJob: (b: Partial<T.Job>) => post<T.Job>('/interview/jobs', b),
  candidates: () => get<T.Candidate[]>('/interview/candidates'),
  createCandidate: (b: { name: string; email: string; resume_text?: string }) => post<T.Candidate>('/interview/candidates', b),
  createCandidateFile: (name: string, email: string, file: File) => {
    const f = new FormData(); f.append('name', name); f.append('email', email); f.append('resume', file)
    return req<T.Candidate>('POST', '/interview/candidates', f, true)
  },
  interviews: () => get<T.Interview[]>('/interview/interviews'),
  interview: (id: string) => get<T.Interview>(`/interview/interviews/${id}`),
  createInterview: (b: { job_id: string; candidate_id: string }) => post<T.Interview>('/interview/interviews', b),
  screen: (id: string, b: { provider: string; model: string }) => post<T.Run>(`/interview/interviews/${id}/screen`, b),
  addSegment: (id: string, b: { speaker: string; text: string }) => post(`/interview/interviews/${id}/segments`, b),
  suggest: (id: string, b: { provider: string; model: string }) => post<{ suggestions: string[]; run_id: string }>(`/interview/interviews/${id}/suggest`, b),
  evaluate: (id: string, b: { provider: string; model: string }) => post<T.Run>(`/interview/interviews/${id}/evaluate`, b),
}

export function openWs(path: string): WebSocket {
  return new WebSocket(`${WS_URL}${path}?token=${encodeURIComponent(getToken() || '')}`)
}
