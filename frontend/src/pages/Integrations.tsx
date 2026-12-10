import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { api } from '../api/client'
import type { McpServer, McpTool } from '../api/types'
import { Badge, Empty, ErrorBox, Json, Loading, Modal, PageHead, parseJson } from '../components/ui'

function TestTool({ server, tool, onClose }: { server: McpServer; tool: McpTool; onClose: () => void }) {
  const [args, setArgs] = useState(JSON.stringify(Object.fromEntries(Object.keys(tool.input_schema?.properties || {}).map(k => [k, ''])), null, 2))
  const [perr, setPerr] = useState('')
  const m = useMutation({ mutationFn: (a: any) => api.callTool(server.id, tool.name, a) })
  const run = () => { const p = parseJson(args); if (!p.ok) return setPerr(p.error); setPerr(''); m.mutate(p.v) }
  return (
    <Modal title={`Test ${tool.name}`} onClose={onClose}>
      <p className="muted">{tool.description}</p>
      <label className="f">Arguments (JSON)</label><textarea rows={6} value={args} onChange={e => setArgs(e.target.value)} />
      {perr && <div className="err">{perr}</div>}<ErrorBox error={m.error} />
      <button className="btn primary" style={{ marginTop: 12 }} onClick={run} disabled={m.isPending}>{m.isPending ? 'Calling…' : 'Call tool'}</button>
      {m.data && <><label className="f">Result</label><Json v={m.data.result} /></>}
    </Modal>
  )
}

export default function Integrations() {
  const q = useQuery({ queryKey: ['mcp'], queryFn: api.mcpServers })
  const [t, setT] = useState<{ s: McpServer; tool: McpTool } | null>(null)
  return (
    <>
      <PageHead title="Integrations" sub="MCP servers and exposed tools" />
      <ErrorBox error={q.error} />
      {q.isLoading && <Loading />}
      {q.data && q.data.length === 0 && <Empty>No MCP servers registered.</Empty>}
      <div className="grid g2">
        {q.data?.map(s => (
          <div className="card" key={s.id}>
            <div className="row"><h3 style={{ margin: 0 }}>{s.name}</h3><Badge s={s.status} /><span className="spacer" /><span className="muted small">{s.transport}</span></div>
            <p className="muted">{s.description}</p>
            <label className="f">Tools</label>
            {s.tools.length === 0 && <span className="muted small">No tools.</span>}
            {s.tools.map(tool => (
              <div key={tool.name} className="row" style={{ padding: '6px 0', borderBottom: '1px solid #f0f3f1' }}>
                <div><b>{tool.name}</b><div className="muted small">{tool.description}</div></div><span className="spacer" />
                <button className="btn small" onClick={() => setT({ s, tool })}>Test tool</button>
              </div>
            ))}
            <label className="f">Allowed agents</label>
            <div className="row">{s.allowed_agents.length ? s.allowed_agents.map(a => <span className="badge" key={a}>{a}</span>) : <span className="muted small">None</span>}</div>
          </div>
        ))}
      </div>
      {t && <TestTool server={t.s} tool={t.tool} onClose={() => setT(null)} />}
    </>
  )
}
