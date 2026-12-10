import { useEffect, useMemo, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Background, Controls, ReactFlow, useEdgesState, useNodesState, type Edge, type Node } from '@xyflow/react'
import { api } from '../api/client'
import type { GraphNode } from '../api/types'
import { Empty, ErrorBox, Json, PageHead } from '../components/ui'

const PALETTE = ['#216b4f', '#4569a8', '#a36a13', '#bd5252', '#7a52b3', '#2a8a96', '#8a8a2a', '#c4577f', '#5a6b73', '#3c9a5f']

export default function KnowledgeGraph() {
  const qc = useQueryClient()
  const [label, setLabel] = useState('')
  const stats = useQuery({ queryKey: ['graph-stats'], queryFn: api.graphStats })
  const g = useQuery({ queryKey: ['graph', label], queryFn: () => api.graph({ label, limit: 200 }) })
  const docs = useQuery({ queryKey: ['kdocs'], queryFn: api.knowledgeDocs })
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([])
  const [sel, setSel] = useState<GraphNode | null>(null)
  const fileRef = useRef<HTMLInputElement>(null)
  const labels = useMemo(() => Object.keys(stats.data?.labels || {}), [stats.data])
  const color = (l: string) => PALETTE[Math.max(0, labels.indexOf(l)) % PALETTE.length]
  const up = useMutation({
    mutationFn: (f: File) => api.uploadKnowledge(f),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['kdocs'] }); qc.invalidateQueries({ queryKey: ['graph'] }); qc.invalidateQueries({ queryKey: ['graph-stats'] }) },
  })

  useEffect(() => {
    if (!g.data) return
    const n = g.data.nodes.length, cols = Math.ceil(Math.sqrt(n || 1))
    setNodes(g.data.nodes.map((x, i) => {
      const a = (i / n) * Math.PI * 2, R = 120 + n * 9
      return {
        id: x.id,
        position: n > 12 ? { x: R * Math.cos(a) + R, y: R * Math.sin(a) + R } : { x: (i % cols) * 190, y: Math.floor(i / cols) * 110 },
        data: { label: x.name || x.label },
        style: { background: color(x.label), color: '#fff', border: 'none', borderRadius: 10, fontSize: 13, padding: 8, width: 'auto', minWidth: 80 },
      }
    }))
    setEdges(g.data.edges.map(e => ({ id: e.id, source: e.source, target: e.target, label: e.type, labelStyle: { fontSize: 12 } })))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [g.data, labels.join()])

  return (
    <>
      <PageHead title="Knowledge Graph" sub="Organisation, roles, skills, candidates, agents, runs and documents">
        <input ref={fileRef} type="file" accept=".md,.txt,.pdf" hidden onChange={e => { const f = e.target.files?.[0]; if (f) up.mutate(f); e.target.value = '' }} />
        <button className="btn primary" onClick={() => fileRef.current?.click()} disabled={up.isPending}>{up.isPending ? 'Uploading…' : 'Upload knowledge document'}</button>
      </PageHead>
      <ErrorBox error={g.error || stats.error || up.error} />
      {up.isSuccess && <div className="ok-box">Document indexed.</div>}
      <div className="row" style={{ marginBottom: 12 }}>
        <select style={{ width: 200 }} value={label} onChange={e => setLabel(e.target.value)}><option value="">All labels</option>{labels.map(l => <option key={l}>{l}</option>)}</select>
        {labels.map(l => (
          <span key={l} className="badge" style={{ background: '#fff', border: '1px solid var(--line)', color: '#333' }}>
            <span style={{ width: 9, height: 9, borderRadius: 3, background: color(l), display: 'inline-block' }} />{l} {stats.data?.labels[l]}
          </span>
        ))}
        {stats.data && <span className="muted small">{stats.data.relationships} relationships</span>}
      </div>
      <div className="grid" style={{ gridTemplateColumns: '1fr 280px', height: 'calc(100vh - 290px)', minHeight: 420 }}>
        <div className="card" style={{ padding: 0, overflow: 'hidden' }}>
          {g.data && g.data.nodes.length === 0 ? <Empty>Graph is empty.</Empty> : (
            <ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} fitView
              onNodeClick={(_, n) => setSel(g.data?.nodes.find(x => x.id === n.id) || null)}><Background /><Controls /></ReactFlow>
          )}
        </div>
        <div className="card" style={{ overflow: 'auto' }}>
          <h3>{sel ? sel.name || sel.id : 'Node detail'}</h3>
          {sel ? <><span className="badge" style={{ background: color(sel.label), color: '#fff' }}>{sel.label}</span><Json v={sel.props} /></> : <span className="muted small">Click a node.</span>}
          <h3 style={{ marginTop: 20 }}>Documents</h3>
          {!docs.data?.length ? <span className="muted small">None uploaded.</span> : docs.data.map((d: any, i: number) => <div key={d.id ?? i} className="small" style={{ padding: '3px 0' }}>{d.name ?? d.filename ?? d.title ?? JSON.stringify(d)}</div>)}
        </div>
      </div>
    </>
  )
}
