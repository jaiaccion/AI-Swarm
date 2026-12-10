import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import type { Approval } from '../api/types'
import { CompareTable, Evidence } from './InterviewDetail'
import { Badge, Empty, ErrorBox, Json, Loading, PageHead, fmt } from '../components/ui'

function Report({ p }: { p: any }) {
  const r = p?.report ?? p
  const iid = p?.input?.interview_id as string | undefined
  const iv = useQuery({ queryKey: ['interview', iid], queryFn: () => api.interview(iid!), enabled: !!iid })
  if (!r || typeof r !== 'object') return <Json v={p} />
  const comps = r.competencies ?? r.scores
  return (
    <div>
      {r.recommendation && <p><b>Recommendation:</b> <Badge s={String(r.recommendation).toLowerCase().includes('no') ? 'rejected' : 'approved'} /> {String(r.recommendation).replace(/_/g, ' ')}</p>}
      {r.overall_score != null && <p><b>Overall score (weighted, /5):</b> {r.overall_score}</p>}
      {r.summary && <p>{String(r.summary)}</p>}
      {Array.isArray(comps) && (
        <table><thead><tr><th>Competency</th><th>Weight</th><th>Score</th><th>Confidence</th><th>Evidence</th></tr></thead><tbody>
          {comps.map((c: any, i: number) => <tr key={i}><td>{c.name ?? c.competency}</td><td>{c.weight != null ? `${c.weight}%` : ''}</td><td>{c.score}</td><td>{c.confidence}</td><td><Evidence c={c} /></td></tr>)}
        </tbody></table>
      )}
      {iv.data?.comparison && <CompareTable cmp={iv.data.comparison} />}
      {iv.data && !iv.data.comparison && <p className="muted small">No human scores entered yet (Interviews, Evaluation tab).</p>}
      <details style={{ marginTop: 10 }}><summary className="muted small">Raw payload</summary><Json v={p} /></details>
    </div>
  )
}

export default function Approvals() {
  const qc = useQueryClient()
  const [tab, setTab] = useState<'pending' | 'decided'>('pending')
  const [sel, setSel] = useState<Approval | null>(null)
  const [comment, setComment] = useState('')
  const list = useQuery({ queryKey: ['approvals', 'all'], queryFn: () => api.approvals(), refetchInterval: 10000 })
  const items = (list.data || []).filter(a => (tab === 'pending') === (a.status === 'pending'))
  const dec = useMutation({
    mutationFn: ({ d }: { d: 'approve' | 'reject' }) => api.decide(sel!.id, d, comment),
    onSuccess: a => { setSel(a); setComment(''); qc.invalidateQueries({ queryKey: ['approvals'] }) },
  })
  return (
    <>
      <PageHead title="Approvals" sub="Human gates for verdicts and publishing" />
      <ErrorBox error={list.error} />
      <div className="tabs">
        {(['pending', 'decided'] as const).map(t => <button key={t} className={'tab' + (tab === t ? ' active' : '')} onClick={() => setTab(t)}>{t}</button>)}
      </div>
      <div className="split">
        <div className="card" style={{ padding: 10 }}>
          {list.isLoading && <Loading />}
          {!list.isLoading && items.length === 0 && <Empty>No {tab} approvals.</Empty>}
          {items.map(a => (
            <div key={a.id} className={'list-item' + (sel?.id === a.id ? ' active' : '')} onClick={() => { setSel(a); dec.reset() }}>
              <b>{a.title}</b><span className="muted small">{a.type.replace('_', ' ')} · {fmt(a.requested_at)}</span><Badge s={a.status} />
            </div>
          ))}
        </div>
        <div className="card">
          {!sel ? <Empty>Select an approval to review.</Empty> : (
            <>
              <div className="row"><h3 style={{ margin: 0 }}>{sel.title}</h3><Badge s={sel.status} /></div>
              <p className="muted">{sel.summary}</p>
              {sel.type === 'final_verdict' ? <Report p={sel.payload} /> : <><div className="muted small">{sel.type === 'swarm_publish' ? 'Swarm definition to publish' : 'Agent definition to publish'}</div><Json v={sel.payload} /></>}
              {sel.status === 'pending' ? (
                <>
                  <ErrorBox error={dec.error} />
                  <label className="f">Comment</label>
                  <textarea rows={3} value={comment} onChange={e => setComment(e.target.value)} />
                  <div className="row" style={{ marginTop: 12 }}>
                    <button className="btn primary" disabled={dec.isPending} onClick={() => dec.mutate({ d: 'approve' })}>Approve</button>
                    <button className="btn danger" disabled={dec.isPending} onClick={() => dec.mutate({ d: 'reject' })}>Reject</button>
                  </div>
                </>
              ) : <p className="small muted" style={{ marginTop: 14 }}>Decided by {sel.decided_by} on {fmt(sel.decided_at)}{sel.comment ? ` — "${sel.comment}"` : ''}</p>}
            </>
          )}
        </div>
      </div>
    </>
  )
}
