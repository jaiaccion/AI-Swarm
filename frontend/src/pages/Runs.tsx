import { useEffect, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, openWs } from '../api/client'
import type { Step } from '../api/types'
import { Badge, Empty, ErrorBox, Json, Loading, Modal, ModelPicker, PageHead, fmt, num, parseJson, useModelChoice } from '../components/ui'

function StartModal({ onClose }: { onClose: () => void }) {
  const nav = useNavigate(); const qc = useQueryClient()
  const swarms = useQuery({ queryKey: ['swarms'], queryFn: api.swarms })
  const choice = useModelChoice()
  const [sw, setSw] = useState(''); const [input, setInput] = useState('{\n  \n}'); const [perr, setPerr] = useState('')
  const m = useMutation({
    mutationFn: (i: any) => api.startRun({ swarm_id: sw || swarms.data![0].id, input: i, provider: choice.provider, model: choice.model }),
    onSuccess: r => { qc.invalidateQueries({ queryKey: ['runs'] }); nav(`/runs/${r.id}`); onClose() },
  })
  const go = () => { const p = parseJson(input); if (!p.ok) return setPerr(p.error); setPerr(''); m.mutate(p.v) }
  return (
    <Modal title="Start run" onClose={onClose}>
      <label className="f">Swarm</label>
      <select value={sw} onChange={e => setSw(e.target.value)}>{swarms.data?.map(s => <option key={s.id} value={s.id}>{s.name} ({s.status})</option>)}</select>
      <label className="f">Provider / model</label><ModelPicker choice={choice} />
      <label className="f">Input (JSON)</label><textarea rows={8} value={input} onChange={e => setInput(e.target.value)} />
      {perr && <div className="err" style={{ marginTop: 8 }}>{perr}</div>}<ErrorBox error={m.error || swarms.error} />
      <button className="btn primary" style={{ marginTop: 14 }} onClick={go} disabled={m.isPending || !choice.ready || !swarms.data?.length}>Start</button>
    </Modal>
  )
}

export function StepCard({ s }: { s: Step }) {
  const [open, setOpen] = useState(s.status === 'failed')
  return (
    <div className="step">
      <div className="step-h" onClick={() => setOpen(!open)}>
        <span className={`dot ${s.status}`} /><b>{s.label || s.node_id}</b><span className="muted small">{s.agent_key}</span><span className="spacer" />
        <span className="muted small">{num(s.tokens)} tok · {s.latency_ms ?? 0} ms</span><Badge s={s.status} /><span>{open ? '▾' : '▸'}</span>
      </div>
      {open && (
        <div className="step-b">
          <div><label className="f">Input</label><Json v={s.input} /></div>
          <div><label className="f">Output</label><Json v={s.output} /></div>
          {s.error && <div style={{ gridColumn: '1/-1' }} className="err">{s.error}</div>}
          {s.tool_calls?.length > 0 && (
            <div style={{ gridColumn: '1/-1' }}><label className="f">Tool calls</label>
              {s.tool_calls.map((t, i) => <div key={i} className="small" style={{ marginBottom: 6 }}><b>{t.tool}</b> <code>{JSON.stringify(t.args)}</code><div className="muted">{t.result_preview}</div></div>)}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

function Detail({ id }: { id: string }) {
  const qc = useQueryClient(); const nav = useNavigate()
  const q = useQuery({ queryKey: ['run', id], queryFn: () => api.run(id) })
  const [live, setLive] = useState(false)
  useEffect(() => {
    let ws: WebSocket | null = null
    try {
      ws = openWs(`/ws/runs/${id}`)
      ws.onopen = () => setLive(true); ws.onclose = () => setLive(false)
      ws.onmessage = () => qc.invalidateQueries({ queryKey: ['run', id] })
    } catch { /* ignore */ }
    const t = setInterval(() => { const st = qc.getQueryData<any>(['run', id])?.status; if (st === 'running' || st === 'queued') qc.invalidateQueries({ queryKey: ['run', id] }) }, 5000)
    return () => { ws?.close(); clearInterval(t) }
  }, [id, qc])
  const cancel = useMutation({ mutationFn: () => api.cancelRun(id), onSuccess: () => q.refetch() })
  const retry = useMutation({ mutationFn: () => api.retryRun(id), onSuccess: r => nav(`/runs/${r.id}`) })
  const r = q.data
  if (q.isLoading) return <Loading />
  if (!r) return <ErrorBox error={q.error} />
  const active = ['queued', 'running', 'waiting_approval'].includes(r.status)
  return (
    <div className="card">
      <div className="row">
        <h3 style={{ margin: 0 }}>{r.swarm_name}</h3><Badge s={r.status} />{live && <span className="badge running">live</span>}<span className="spacer" />
        {active && <button className="btn danger small" onClick={() => cancel.mutate()}>Cancel</button>}
        {['failed', 'cancelled', 'completed'].includes(r.status) && <button className="btn small" onClick={() => retry.mutate()}>Retry</button>}
      </div>
      <div className="muted small" style={{ margin: '6px 0 14px' }}>{r.provider}/{r.model} · {num(r.tokens_total)} tokens · {fmt(r.started_at)} → {fmt(r.finished_at)}</div>
      <ErrorBox error={cancel.error || retry.error} />
      {r.error && <div className="err">{r.error}</div>}
      {r.status === 'waiting_approval' && <div className="ok-box">Waiting for a human decision. <Link to="/approvals">Open approvals</Link></div>}
      <h3>Steps</h3>
      {!r.steps?.length ? <Empty>No steps yet.</Empty> : r.steps.map(s => <StepCard key={s.id} s={s} />)}
      <div className="grid g2" style={{ marginTop: 14 }}>
        <div><label className="f">Run input</label><Json v={r.input} /></div>
        <div><label className="f">Run output</label><Json v={r.output} /></div>
      </div>
    </div>
  )
}

export default function Runs() {
  const { id } = useParams()
  const [status, setStatus] = useState(''); const [swarm, setSwarm] = useState(''); const [modal, setModal] = useState(false)
  const nav = useNavigate()
  const swarms = useQuery({ queryKey: ['swarms'], queryFn: api.swarms })
  const list = useQuery({ queryKey: ['runs', status, swarm], queryFn: () => api.runs({ status, swarm_id: swarm }), refetchInterval: 8000 })
  return (
    <>
      <PageHead title="Run Console" sub="Start, watch and manage swarm runs"><button className="btn primary" onClick={() => setModal(true)}>+ Start run</button></PageHead>
      <ErrorBox error={list.error} />
      <div className="split" style={{ gridTemplateColumns: '400px 1fr' }}>
        <div className="card" style={{ padding: 12 }}>
          <div className="row" style={{ marginBottom: 10 }}>
            <select style={{ width: 150 }} value={status} onChange={e => setStatus(e.target.value)}>
              <option value="">All statuses</option>{['queued', 'running', 'waiting_approval', 'completed', 'failed', 'cancelled'].map(s => <option key={s}>{s}</option>)}
            </select>
            <select style={{ width: 170 }} value={swarm} onChange={e => setSwarm(e.target.value)}>
              <option value="">All swarms</option>{swarms.data?.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </div>
          {list.isLoading && <Loading />}
          {list.data?.length === 0 && <Empty>No runs.</Empty>}
          {list.data?.map(r => (
            <div key={r.id} className={'list-item' + (r.id === id ? ' active' : '')} onClick={() => nav(`/runs/${r.id}`)}>
              <div className="row"><b>{r.swarm_name}</b><span className="spacer" /><Badge s={r.status} /></div>
              <span className="muted small">{r.provider}/{r.model} · {num(r.tokens_total)} tok · {fmt(r.started_at)}</span>
            </div>
          ))}
        </div>
        {id ? <Detail id={id} key={id} /> : <div className="card"><Empty>Select a run to see its timeline.</Empty></div>}
      </div>
      {modal && <StartModal onClose={() => setModal(false)} />}
    </>
  )
}
