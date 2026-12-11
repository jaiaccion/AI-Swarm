import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { ModelOptions, useSetModel } from '../components/ModelGate'
import { Badge, ErrorBox, Loading, PageHead, num } from '../components/ui'

export default function Settings() {
  const qc = useQueryClient()
  const s = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const h = useQuery({ queryKey: ['health'], queryFn: api.health, refetchInterval: 20000 })
  const [budgets, setBudgets] = useState<Record<string, string>>({})
  const save = useMutation({ mutationFn: api.putSettings, onSuccess: () => qc.invalidateQueries({ queryKey: ['settings'] }) })
  const setModel = useSetModel()
  const saveBudgets = () => {
    const b: Record<string, number> = {}
    Object.entries(budgets).forEach(([k, v]) => { if (v !== '' && !isNaN(+v)) b[k] = +v })
    save.mutate({ budgets: b })
  }
  return (
    <>
      <PageHead title="Settings" sub="Providers, budgets, speech engine and health" />
      <ErrorBox error={s.error || save.error} />
      {s.isLoading && <Loading />}
      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Model</h3>
        <p className="muted small">One global model used by every agent, swarm and the interview copilot.</p>
        <ErrorBox error={setModel.error} />
        <ModelOptions value={s.data?.active_model ?? null} onPick={id => setModel.mutate(id)} />
      </div>
      <div className="grid g2">
        <div className="card">
          <h3>LLM providers</h3>
          {s.data?.providers.map(p => (
            <div key={p.id} style={{ marginBottom: 16 }}>
              <div className="row"><b>{p.id}</b><span className="muted small">{p.model}</span><span className="spacer" /><Badge s={p.configured ? 'ok' : 'not_configured'} /></div>
              {!p.configured && <div className="muted small">Add the API key in .env to enable.</div>}
              <div className="bar" style={{ margin: '6px 0' }}><i style={{ width: `${p.daily_budget ? Math.min(100, p.used_today / p.daily_budget * 100) : 0}%` }} /></div>
              <div className="row small muted"><span>{num(p.used_today)} / {p.daily_budget ? num(p.daily_budget) : 'unlimited'} tokens today</span><span className="spacer" />
                {p.id !== 'ollama' && <input style={{ width: 130 }} type="number" placeholder="New daily budget" value={budgets[p.id] ?? ''} onChange={e => setBudgets({ ...budgets, [p.id]: e.target.value })} />}</div>
            </div>
          ))}
          <button className="btn primary" onClick={saveBudgets} disabled={save.isPending}>Save budgets</button>
        </div>
        <div className="card">
          <h3>Speech engine</h3>
          <select value={s.data?.speech_engine || 'local'} onChange={e => save.mutate({ speech_engine: e.target.value })}>
            <option value="local">Local (faster-whisper)</option><option value="groq">Groq Whisper</option>
          </select>
          <h3 style={{ marginTop: 24 }}>Health checks</h3>
          <ErrorBox error={h.error} />
          {h.data && Object.entries(h.data).map(([k, v]) => <div key={k} className="row" style={{ padding: '6px 0', borderBottom: '1px solid #f0f3f1' }}><span style={{ textTransform: 'capitalize' }}>{k}</span><span className="spacer" /><Badge s={v} /></div>)}
        </div>
      </div>
    </>
  )
}
