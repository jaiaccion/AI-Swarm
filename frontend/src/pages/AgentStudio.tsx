import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { Agent } from '../api/types'
import { Badge, Empty, ErrorBox, Json, ModelPicker, PageHead, fmt, num, parseJson, useModelChoice } from '../components/ui'

const blank = { name: '', key: '', role: '', description: '', system_prompt: '', tools: [] as string[], default_provider: 'groq', default_model: '', input_schema: {}, output_schema: {} }

export default function AgentStudio() {
  const qc = useQueryClient()
  const list = useQuery({ queryKey: ['agents'], queryFn: api.agents })
  const servers = useQuery({ queryKey: ['mcp'], queryFn: api.mcpServers })
  const models = useQuery({ queryKey: ['models'], queryFn: api.models })
  const [sel, setSel] = useState<string>('new')
  const [f, setF] = useState<any>(blank)
  const [inS, setInS] = useState('{}'); const [outS, setOutS] = useState('{}')
  const [msg, setMsg] = useState('')
  const versions = useQuery({ queryKey: ['agent-versions', sel], queryFn: () => api.agentVersions(sel), enabled: sel !== 'new' })
  const tools = (servers.data || []).flatMap(s => s.tools.map(t => ({ name: t.name, server: s.name })))

  useEffect(() => {
    const a = list.data?.find(x => x.id === sel)
    if (a) { setF(a); setInS(JSON.stringify(a.input_schema ?? {}, null, 2)); setOutS(JSON.stringify(a.output_schema ?? {}, null, 2)) }
    else if (sel === 'new') { setF(blank); setInS('{}'); setOutS('{}') }
    setMsg('')
  }, [sel, list.data])

  const save = useMutation({
    mutationFn: () => {
      const i = parseJson(inS), o = parseJson(outS)
      if (!i.ok) throw new Error(i.error)
      if (!o.ok) throw new Error(o.error)
      const body = { ...f, input_schema: i.v, output_schema: o.v }
      return sel === 'new' ? api.createAgent(body) : api.updateAgent(sel, body)
    },
    onSuccess: a => { qc.invalidateQueries({ queryKey: ['agents'] }); setSel(a.id); setMsg('Saved as draft.') },
  })
  const publish = useMutation({
    mutationFn: () => api.publishAgent(sel),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['agents'] }); qc.invalidateQueries({ queryKey: ['approvals'] }); setMsg('Publish requested - pending approval in the Approvals queue.') },
  })
  const del = useMutation({ mutationFn: () => api.deleteAgent(sel), onSuccess: () => { qc.invalidateQueries({ queryKey: ['agents'] }); setSel('new') } })
  const set = (k: string, v: any) => setF({ ...f, [k]: v })
  const toggleTool = (t: string) => set('tools', f.tools.includes(t) ? f.tools.filter((x: string) => x !== t) : [...f.tools, t])
  const providers = Array.from(new Set((models.data || []).map(m => m.provider)))

  return (
    <>
      <PageHead title="Agent Studio" sub="Define agents, test them, and publish with approval">
        <button className="btn primary" onClick={() => setSel('new')}>+ New agent</button>
      </PageHead>
      <ErrorBox error={list.error} />
      <div className="split">
        <div className="card" style={{ padding: 10 }}>
          {list.data?.length === 0 && <Empty>No agents yet.</Empty>}
          {list.data?.map(a => (
            <div key={a.id} className={'list-item' + (sel === a.id ? ' active' : '')} onClick={() => setSel(a.id)}>
              <b>{a.name}</b><span className="muted small">{a.role} · v{a.version}</span><Badge s={a.status} />
            </div>
          ))}
        </div>
        <div>
          <div className="card">
            <h3>{sel === 'new' ? 'New agent' : f.name}</h3>
            <ErrorBox error={save.error || publish.error || del.error} />
            {msg && <div className="ok-box">{msg}</div>}
            <div className="grid g2">
              <div><label className="f">Name</label><input value={f.name} onChange={e => set('name', e.target.value)} /></div>
              <div><label className="f">Key</label><input value={f.key} onChange={e => set('key', e.target.value)} placeholder="resume_screener" /></div>
              <div><label className="f">Role</label><input value={f.role} onChange={e => set('role', e.target.value)} /></div>
              <div><label className="f">Description</label><input value={f.description} onChange={e => set('description', e.target.value)} /></div>
              <div><label className="f">Default provider</label>
                <select value={f.default_provider} onChange={e => set('default_provider', e.target.value)}>{(providers.length ? providers : ['groq', 'gemini', 'ollama', 'anthropic', 'openai']).map(p => <option key={p}>{p}</option>)}</select></div>
              <div><label className="f">Default model</label>
                <select value={f.default_model} onChange={e => set('default_model', e.target.value)}><option value="">(provider default)</option>
                  {(models.data || []).filter(m => m.provider === f.default_provider).map(m => <option key={m.model}>{m.model}</option>)}</select></div>
            </div>
            <label className="f">System prompt</label><textarea rows={8} value={f.system_prompt} onChange={e => set('system_prompt', e.target.value)} />
            <label className="f">Tools (from MCP servers)</label>
            <div className="row">
              {tools.length === 0 && <span className="muted small">No tools available (backend/MCP not reachable).</span>}
              {tools.map(t => (
                <label key={t.name} className="badge" style={{ cursor: 'pointer', background: f.tools.includes(t.name) ? '#d2e9ba' : undefined }}>
                  <input type="checkbox" style={{ width: 'auto', margin: 0 }} checked={f.tools.includes(t.name)} onChange={() => toggleTool(t.name)} />{t.name} <span className="muted">({t.server})</span>
                </label>
              ))}
            </div>
            <div className="grid g2">
              <div><label className="f">Input schema (JSON)</label><textarea rows={5} value={inS} onChange={e => setInS(e.target.value)} /></div>
              <div><label className="f">Output schema (JSON)</label><textarea rows={5} value={outS} onChange={e => setOutS(e.target.value)} /></div>
            </div>
            <div className="row" style={{ marginTop: 16 }}>
              <button className="btn primary" onClick={() => save.mutate()} disabled={save.isPending}>Save draft</button>
              {sel !== 'new' && <button className="btn lime" onClick={() => publish.mutate()} disabled={publish.isPending || f.status === 'pending_approval'}>
                {f.status === 'pending_approval' ? 'Pending approval…' : 'Publish'}</button>}
              {sel !== 'new' && <button className="btn danger" onClick={() => confirm('Delete this agent?') && del.mutate()}>Delete</button>}
              {sel !== 'new' && <Badge s={f.status} />}
            </div>
          </div>
          {sel !== 'new' && <TestPanel id={sel} />}
          {sel !== 'new' && (
            <div className="card" style={{ marginTop: 16 }}>
              <h3>Versions</h3>
              {!versions.data?.length ? <Empty>No versions recorded.</Empty> : (
                <table><thead><tr><th>Version</th><th>Status</th><th>Created</th></tr></thead><tbody>
                  {versions.data.map((v: Agent, i: number) => <tr key={v.id ?? i}><td>v{v.version}</td><td>{v.status && <Badge s={v.status} />}</td><td>{fmt((v as any).created_at ?? v.updated_at)}</td></tr>)}
                </tbody></table>
              )}
            </div>
          )}
        </div>
      </div>
    </>
  )
}

function TestPanel({ id }: { id: string }) {
  const choice = useModelChoice()
  const [input, setInput] = useState('{\n  \n}')
  const [perr, setPerr] = useState('')
  const m = useMutation({ mutationFn: (i: any) => api.testAgent(id, { input: i, provider: choice.provider, model: choice.model }) })
  const run = () => { const p = parseJson(input); if (!p.ok) return setPerr(p.error); setPerr(''); m.mutate(p.v) }
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h3>Test panel</h3>
      <div className="row"><ModelPicker choice={choice} /><button className="btn primary" onClick={run} disabled={m.isPending || !choice.ready}>{m.isPending ? 'Running…' : 'Run test'}</button></div>
      <label className="f">Input (JSON)</label><textarea rows={5} value={input} onChange={e => setInput(e.target.value)} />
      {perr && <div className="err">{perr}</div>}<ErrorBox error={m.error} />
      {m.data && <><label className="f">Output · {num(m.data.tokens)} tokens · {m.data.latency_ms} ms</label><Json v={m.data.output} /></>}
    </div>
  )
}
