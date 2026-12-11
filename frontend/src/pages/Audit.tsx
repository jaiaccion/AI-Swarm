import { Fragment, useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { Empty, ErrorBox, Json, Loading, PageHead, fmt } from '../components/ui'

const day = (ts?: string) => (ts ? new Date(ts).toLocaleDateString() : '—')
const time = (ts?: string) => (ts ? new Date(ts).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : '—')

export default function Audit() {
  const [open, setOpen] = useState<string | null>(null)
  const [tech, setTech] = useState(false)
  const list = useQuery({ queryKey: ['interviews'], queryFn: api.interviews })
  // who created each interview, from the audit log
  const created = useQuery({ queryKey: ['audit', 'interview-actors'], queryFn: () => api.audit({ entity_type: 'interview', limit: 500, offset: 0 }) })
  const actor: Record<string, string> = {}
  for (const e of [...(created.data?.items || [])].reverse()) if (e.entity_id && !actor[e.entity_id]) actor[e.entity_id] = e.actor
  const rows = [...(list.data || [])].sort((a, b) => (b.created_at || '').localeCompare(a.created_at || ''))

  return (
    <>
      <PageHead title="Audit" sub="Every interview conversation: who ran it, when, the transcript and the evaluation">
        <button className="btn" onClick={() => setTech(!tech)}>{tech ? 'Hide technical log' : 'Technical log'}</button>
      </PageHead>
      <ErrorBox error={list.error} />
      <div className="card">
        {list.isLoading && <Loading />}
        {list.data && rows.length === 0 && <Empty>No interviews yet.</Empty>}
        {rows.length > 0 && (
          <div className="table-wrap"><table><thead><tr><th>Date</th><th>Time</th><th>Actor</th><th>Conversation</th></tr></thead><tbody>
            {rows.map(iv => (
              <Fragment key={iv.id}>
                <tr style={{ cursor: 'pointer' }} onClick={() => setOpen(open === iv.id ? null : iv.id)}>
                  <td>{day(iv.created_at)}</td><td>{time(iv.created_at)}</td><td>{actor[iv.id] || 'admin'}</td>
                  <td><b>{iv.candidate?.name ?? 'Candidate'}</b> · {iv.job?.title ?? 'Job'} <span className="muted small">{open === iv.id ? '▾' : '▸'}</span></td>
                </tr>
                {open === iv.id && <tr><td colSpan={4}><Conversation id={iv.id} /></td></tr>}
              </Fragment>
            ))}
          </tbody></table></div>
        )}
      </div>
      {tech && <TechLog />}
    </>
  )
}

function Conversation({ id }: { id: string }) {
  const q = useQuery({ queryKey: ['interview', id], queryFn: () => api.interview(id) })
  if (q.isLoading) return <Loading />
  if (q.error) return <ErrorBox error={q.error} />
  const iv = q.data!
  const e: any = iv.evaluation
  const segs = iv.segments || []
  return (
    <div className="grid g2" style={{ alignItems: 'start' }}>
      <div>
        <label className="f">Transcript</label>
        {segs.length === 0 ? <Empty>No transcript.</Empty> : (
          <div style={{ maxHeight: 420, overflow: 'auto' }}>
            {segs.map(s => <div key={s.id} className={`bubble ${s.speaker}`}><span className="muted small">{s.time} · {s.speaker}</span><div>{s.text}</div></div>)}
          </div>
        )}
      </div>
      <div>
        <label className="f">Evaluation report</label>
        {!e ? <Empty>Not evaluated.</Empty> : (
          <>
            <p><b>Overall:</b> {e.overall_score ?? '—'}/5 · <b>Recommendation:</b> {String(e.recommendation ?? iv.report?.recommendation ?? '—').replace(/_/g, ' ')}
              {e.level_demonstrated && <> · <b>Level:</b> {e.level_demonstrated}{e.role_level && ` (role expects ${e.role_level})`}</>}</p>
            {e.summary && <p>{e.summary}</p>}
            {Array.isArray(e.competencies) && <table><thead><tr><th>Competency</th><th>Score</th></tr></thead><tbody>
              {e.competencies.map((c: any, i: number) => <tr key={i}><td>{c.name ?? c.competency}</td><td><b>{c.score}</b></td></tr>)}</tbody></table>}
          </>
        )}
        <p style={{ marginTop: 10 }}><Link to={`/interviews/${id}`}>Open full interview →</Link></p>
      </div>
    </div>
  )
}

const LIMIT = 25
function TechLog() {
  const [page, setPage] = useState(0)
  const q = useQuery({ queryKey: ['audit', page], queryFn: () => api.audit({ limit: LIMIT, offset: page * LIMIT }) })
  const verify = useMutation({ mutationFn: api.verifyAudit })
  const total = q.data?.total || 0
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <div className="row"><h3 style={{ margin: 0 }}>Technical log</h3><span className="spacer" />
        <button className="btn small" onClick={() => verify.mutate()} disabled={verify.isPending}>Verify integrity</button></div>
      {verify.data && (verify.data.valid ? <div className="ok-box">Log intact — {verify.data.checked} events checked.</div>
        : <div className="err">Log tampering detected ({verify.data.checked} events checked).</div>)}
      {q.data && <table><thead><tr><th>Date / time</th><th>Actor</th><th>Event</th><th></th></tr></thead><tbody>
        {q.data.items.map(e => <tr key={e.id}><td>{fmt(e.ts)}</td><td>{e.actor}</td><td>{e.action}</td>
          <td><details><summary className="small muted">view</summary><Json v={e.details} /></details></td></tr>)}
      </tbody></table>}
      <div className="row" style={{ marginTop: 12 }}>
        <button className="btn small" disabled={page === 0} onClick={() => setPage(page - 1)}>Prev</button>
        <span className="muted small">Page {page + 1} of {Math.max(1, Math.ceil(total / LIMIT))}</span>
        <button className="btn small" disabled={(page + 1) * LIMIT >= total} onClick={() => setPage(page + 1)}>Next</button>
      </div>
    </div>
  )
}
