import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import { Badge, Empty, ErrorBox, Loading, PageHead, fmt, num } from '../components/ui'

export default function Dashboard() {
  const q = useQuery({ queryKey: ['dashboard'], queryFn: api.dashboard, refetchInterval: 10000 })
  const ap = useQuery({ queryKey: ['approvals', 'pending'], queryFn: () => api.approvals('pending') })
  const d = q.data
  return (
    <>
      <PageHead title="Dashboard" sub="Platform overview" />
      <ErrorBox error={q.error} />
      {q.isLoading && <Loading />}
      {d && (
        <>
          <div className="grid g4" style={{ marginBottom: 16 }}>
            {([['Agents', d.agents], ['Swarms', d.swarms], ['Runs (active / total)', `${d.runs_active} / ${d.runs_total}`], ['Pending approvals', d.approvals_pending]] as [string, any][]).map(([l, v]) => (
              <div className="card stat" key={l}><span className="l">{l}</span><span className="v">{v}</span></div>
            ))}
          </div>
          <div className="grid g2">
            <div className="card">
              <h3>Recent runs</h3>
              {d.recent_runs.length === 0 ? <Empty>No runs yet.</Empty> : (
                <table><thead><tr><th>Swarm</th><th>Status</th><th>Tokens</th><th>Started</th></tr></thead><tbody>
                  {d.recent_runs.map(r => <tr key={r.id}><td><Link to={`/runs/${r.id}`}>{r.swarm_name}</Link></td><td><Badge s={r.status} /></td><td>{num(r.tokens_total)}</td><td>{fmt(r.started_at)}</td></tr>)}
                </tbody></table>
              )}
            </div>
            <div className="card">
              <h3>Pending approvals</h3>
              {!ap.data?.length ? <Empty>Nothing waiting.</Empty> : ap.data.slice(0, 6).map(a => (
                <div key={a.id} className="row" style={{ padding: '8px 0', borderBottom: '1px solid #f0f3f1' }}>
                  <div><Link to="/approvals">{a.title}</Link><div className="muted small">{a.type.replace('_', ' ')} · {fmt(a.requested_at)}</div></div>
                </div>
              ))}
            </div>
          </div>
          <div className="card" style={{ marginTop: 16 }}>
            <h3>Token usage today vs budget</h3>
            {d.token_usage.length === 0 ? <Empty>No usage recorded.</Empty> : d.token_usage.map(t => (
              <div key={t.provider} style={{ marginBottom: 14 }}>
                <div className="row"><b>{t.provider}</b><span className="spacer" /><span className="muted small">{num(t.tokens_today)} / {t.budget ? num(t.budget) : 'unlimited'}</span></div>
                <div className="bar"><i style={{ width: `${t.budget ? Math.min(100, (t.tokens_today / t.budget) * 100) : 0}%` }} /></div>
              </div>
            ))}
          </div>
        </>
      )}
    </>
  )
}
