import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import { Empty, ErrorBox, Json, Loading, PageHead, fmt } from '../components/ui'

const LIMIT = 25
export default function Audit() {
  const [entity, setEntity] = useState(''); const [action, setAction] = useState(''); const [page, setPage] = useState(0)
  const q = useQuery({ queryKey: ['audit', entity, action, page], queryFn: () => api.audit({ entity_type: entity, action, limit: LIMIT, offset: page * LIMIT }) })
  const verify = useMutation({ mutationFn: api.verifyAudit })
  const total = q.data?.total || 0
  return (
    <>
      <PageHead title="Audit" sub="Append-only, hash-chained event log">
        <button className="btn primary" onClick={() => verify.mutate()} disabled={verify.isPending}>Verify chain</button>
      </PageHead>
      <ErrorBox error={q.error || verify.error} />
      {verify.data && (verify.data.valid
        ? <div className="ok-box">Chain valid — {verify.data.checked} events checked.</div>
        : <div className="err">Chain INVALID — tampering detected ({verify.data.checked} events checked).</div>)}
      <div className="card">
        <div className="row" style={{ marginBottom: 12 }}>
          <input style={{ width: 200 }} placeholder="Entity type (e.g. run)" value={entity} onChange={e => { setEntity(e.target.value); setPage(0) }} />
          <input style={{ width: 200 }} placeholder="Action (e.g. approval.decide)" value={action} onChange={e => { setAction(e.target.value); setPage(0) }} />
        </div>
        {q.isLoading && <Loading />}
        {q.data && q.data.items.length === 0 && <Empty>No audit events.</Empty>}
        {q.data && q.data.items.length > 0 && (
          <div className="table-wrap"><table><thead><tr><th>Time</th><th>Actor</th><th>Action</th><th>Entity</th><th>Details</th><th>Hash</th></tr></thead><tbody>
            {q.data.items.map(e => (
              <tr key={e.id}><td>{fmt(e.ts)}</td><td>{e.actor}</td><td>{e.action}</td><td>{e.entity_type}<div className="muted small">{e.entity_id?.slice(0, 8)}</div></td>
                <td><details><summary className="small muted">view</summary><Json v={e.details} /></details></td>
                <td className="muted small" title={e.hash}>{e.hash?.slice(0, 10)}…</td></tr>
            ))}
          </tbody></table></div>
        )}
        <div className="row" style={{ marginTop: 12 }}>
          <button className="btn small" disabled={page === 0} onClick={() => setPage(page - 1)}>Prev</button>
          <span className="muted small">Page {page + 1} of {Math.max(1, Math.ceil(total / LIMIT))} · {total} events</span>
          <button className="btn small" disabled={(page + 1) * LIMIT >= total} onClick={() => setPage(page + 1)}>Next</button>
        </div>
      </div>
    </>
  )
}
