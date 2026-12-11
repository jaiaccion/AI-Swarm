import { DragEvent, useCallback, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Background, Controls, Handle, MiniMap, Position, ReactFlow, ReactFlowProvider, addEdge, useEdgesState, useNodesState, useReactFlow, type Connection, type Edge, type Node, type NodeProps } from '@xyflow/react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import type { NodeType, Swarm } from '../api/types'
import { Badge, Empty, ErrorBox, Modal, ModelPicker, PageHead, fmt, parseJson, useModelChoice } from '../components/ui'

const TYPES: NodeType[] = ['moderator', 'approval', 'parallel', 'join', 'async', 'condition']

function SwNode({ data }: NodeProps) {
  const d = data as any
  return (
    <div className={`sw-node ${d.type}`}>
      <Handle type="target" position={Position.Left} />
      <small>{d.type}</small>{d.label}{d.agent_key && <div style={{ fontSize: 12, opacity: 0.7 }}>{d.agent_key}</div>}
      <Handle type="source" position={Position.Right} />
    </div>
  )
}
const nodeTypes = { sw: SwNode }

function toFlow(s: Swarm): { nodes: Node[]; edges: Edge[] } {
  return {
    nodes: (s.definition?.nodes || []).map(n => ({ id: n.id, type: 'sw', position: n.position || { x: 0, y: 0 }, data: { type: n.type, label: n.label, agent_key: n.agent_key, config: n.config ?? {} } })),
    edges: (s.definition?.edges || []).map(e => ({ id: e.id, source: e.source, target: e.target, label: e.condition, data: { condition: e.condition } })),
  }
}

function Designer() {
  const qc = useQueryClient()
  const { screenToFlowPosition } = useReactFlow()
  const swarms = useQuery({ queryKey: ['swarms'], queryFn: api.swarms })
  const agents = useQuery({ queryKey: ['agents'], queryFn: api.agents })
  const [sel, setSel] = useState('new')
  const [meta, setMeta] = useState({ name: '', key: '', description: '' })
  const [nodes, setNodes, onNodesChange] = useNodesState<Node>([])
  const [edges, setEdges, onEdgesChange] = useEdgesState<Edge>([])
  const [cur, setCur] = useState<string | null>(null)
  const [cfg, setCfg] = useState('{}')
  const [msg, setMsg] = useState<{ ok: boolean; t: string } | null>(null)
  const idc = useRef(1)
  const [help, setHelp] = useState(false)
  const [runOpen, setRunOpen] = useState(false)
  const versions = useQuery({ queryKey: ['swarm-versions', sel], queryFn: () => api.swarmVersions(sel), enabled: sel !== 'new' })

  useEffect(() => {
    const s = swarms.data?.find(x => x.id === sel)
    if (s) { const f = toFlow(s); setNodes(f.nodes); setEdges(f.edges); setMeta({ name: s.name, key: s.key, description: s.description }) }
    else if (sel === 'new') { setNodes([]); setEdges([]); setMeta({ name: '', key: '', description: '' }) }
    setCur(null); setMsg(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sel, swarms.data])

  const onConnect = useCallback((c: Connection) => setEdges(es => addEdge({ ...c, id: `e${Date.now()}` }, es)), [setEdges])
  const curNode = nodes.find(n => n.id === cur)
  useEffect(() => { if (curNode) setCfg(JSON.stringify((curNode.data as any).config ?? {}, null, 2)) }, [cur]) // eslint-disable-line

  const onDrop = (e: DragEvent) => {
    e.preventDefault()
    const raw = e.dataTransfer.getData('application/swarm'); if (!raw) return
    const p = JSON.parse(raw)
    const id = `n${Date.now()}_${idc.current++}`
    setNodes(ns => ns.concat({ id, type: 'sw', position: screenToFlowPosition({ x: e.clientX, y: e.clientY }), data: { type: p.type, label: p.label, agent_key: p.agent_key, config: {} } }))
  }
  const patch = (k: string, v: any) => setNodes(ns => ns.map(n => (n.id === cur ? { ...n, data: { ...n.data, [k]: v } } : n)))
  const applyCfg = () => { const p = parseJson(cfg); if (!p.ok) return setMsg({ ok: false, t: p.error }); patch('config', p.v); setMsg({ ok: true, t: 'Node config applied.' }) }
  const removeNode = () => { setNodes(ns => ns.filter(n => n.id !== cur)); setEdges(es => es.filter(e => e.source !== cur && e.target !== cur)); setCur(null) }

  const definition = () => ({
    nodes: nodes.map(n => { const d = n.data as any; return { id: n.id, type: d.type, label: d.label, agent_key: d.agent_key, config: d.config, position: n.position } }),
    edges: edges.map(e => ({ id: e.id, source: e.source, target: e.target, condition: (e.data as any)?.condition || undefined })),
  })
  const save = useMutation({
    mutationFn: () => { const b = { ...meta, definition: definition() } as any; return sel === 'new' ? api.createSwarm(b) : api.updateSwarm(sel, b) },
    onSuccess: s => { qc.invalidateQueries({ queryKey: ['swarms'] }); setSel(s.id); setMsg({ ok: true, t: 'Saved.' }) },
  })
  const validate = useMutation({
    mutationFn: async () => {
      if (sel === 'new') throw new Error('Save the swarm first.')
      await api.updateSwarm(sel, { ...meta, definition: definition() } as any)
      return api.validateSwarm(sel)
    },
    onSuccess: r => setMsg({ ok: r.valid, t: r.valid ? 'Swarm is valid.' : r.errors.join(' • ') }),
  })
  const publish = useMutation({
    mutationFn: () => api.publishSwarm(sel),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['swarms'] }); qc.invalidateQueries({ queryKey: ['approvals'] }); setMsg({ ok: true, t: 'Publish requested - pending approval.' }) },
  })
  const curSwarm = swarms.data?.find(s => s.id === sel)
  const setEdgeCond = (id: string) => {
    const c = prompt('Edge condition (leave empty for none)', '')
    if (c === null) return
    setEdges(es => es.map(e => (e.id === id ? { ...e, label: c, data: { condition: c } } : e)))
  }
  const drag = (e: DragEvent, p: object) => { e.dataTransfer.setData('application/swarm', JSON.stringify(p)); e.dataTransfer.effectAllowed = 'move' }

  return (
    <>
      <PageHead title="Swarm Designer" sub="Compose agents and gates on a canvas">
        <select style={{ width: 220 }} value={sel} onChange={e => setSel(e.target.value)}>
          <option value="new">+ New swarm</option>{swarms.data?.map(s => <option key={s.id} value={s.id}>{s.name} (v{s.version})</option>)}
        </select>
        <button className="btn" onClick={() => validate.mutate()}>Validate</button>
        <button className="btn primary" onClick={() => save.mutate()}>Save</button>
        <button className="btn" disabled={sel === 'new'} onClick={() => setRunOpen(true)}>Run now</button>
        <button className="btn lime" disabled={sel === 'new' || curSwarm?.status === 'pending_approval'} onClick={() => publish.mutate()}>Publish</button>
      </PageHead>
      <ErrorBox error={swarms.error || save.error || validate.error || publish.error} />
      {msg && <div className={msg.ok ? 'ok-box' : 'err'}>{msg.t}</div>}
      <div className="card" style={{ marginBottom: 12, padding: 12 }}>
        <div className="row"><b>What is a swarm?</b><span className="spacer" /><button className="btn ghost small" onClick={() => setHelp(!help)}>{help ? 'Hide' : 'Show'}</button></div>
        {help && (
          <div className="small" style={{ marginTop: 8, lineHeight: 1.6 }}>
            A swarm is a workflow made of agents. Each box is a step; arrows say what runs next. Drag agents and gates from the left onto the canvas, connect them, then Save.
            <ul style={{ margin: '6px 0 0 18px' }}>
              <li><b>Agent</b> - an AI worker that does one job and passes its result on.</li>
              <li><b>Moderator</b> - reviews or arbitrates between other agents.</li>
              <li><b>Approval</b> - pauses for a human to approve before continuing.</li>
              <li><b>Parallel / Join</b> - run branches at the same time, then wait for all to finish.</li>
              <li><b>Async</b> - start a step without waiting for it.</li>
              <li><b>Condition</b> - choose a path; double-click an arrow to set its condition.</li>
            </ul>
            Use Validate to check it, Run now to try it, and Publish to request approval.
          </div>
        )}
      </div>
      {runOpen && <RunNow swarmId={sel} onClose={() => setRunOpen(false)} />}
      <div className="row" style={{ marginBottom: 12 }}>
        <input style={{ width: 220 }} placeholder="Name" value={meta.name} onChange={e => setMeta({ ...meta, name: e.target.value })} />
        <input style={{ width: 180 }} placeholder="key" value={meta.key} onChange={e => setMeta({ ...meta, key: e.target.value })} />
        <input style={{ width: 320 }} placeholder="Description" value={meta.description} onChange={e => setMeta({ ...meta, description: e.target.value })} />
        {curSwarm && <Badge s={curSwarm.status} />}
      </div>
      <div className="dgrid">
        <div className="card" style={{ padding: 12, overflow: 'auto' }}>
          <label className="f" style={{ marginTop: 0 }}>Agents</label>
          {agents.data?.length === 0 && <span className="muted small">No agents.</span>}
          {agents.data?.map(a => <div key={a.id} className="pal-item" draggable onDragStart={e => drag(e, { type: 'agent', label: a.name, agent_key: a.key })}>{a.name}</div>)}
          <label className="f">Nodes</label>
          {TYPES.map(t => <div key={t} className="pal-item" draggable onDragStart={e => drag(e, { type: t, label: t[0].toUpperCase() + t.slice(1) })}>{t}</div>)}
        </div>
        <div className="card" style={{ padding: 0, overflow: 'hidden' }} onDrop={onDrop} onDragOver={e => { e.preventDefault(); e.dataTransfer.dropEffect = 'move' }}>
          <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onConnect={onConnect}
            onNodeClick={(_, n) => setCur(n.id)} onPaneClick={() => setCur(null)} onEdgeDoubleClick={(_, e) => setEdgeCond(e.id)} deleteKeyCode={['Backspace', 'Delete']} fitView>
            <Background /><Controls /><MiniMap pannable />
          </ReactFlow>
        </div>
        <div className="card" style={{ padding: 14, overflow: 'auto' }}>
          <h3>{curNode ? 'Node config' : 'Properties'}</h3>
          {!curNode ? <span className="muted small">Select a node. Double-click an edge to set a condition. Press Delete to remove the selection.</span> : (
            <>
              <label className="f" style={{ marginTop: 0 }}>Type</label>
              <div><span className={`sw-node ${(curNode.data as any).type}`} style={{ display: 'inline-block', minWidth: 0 }}>{(curNode.data as any).type}</span></div>
              <label className="f">Label</label><input value={(curNode.data as any).label} onChange={e => patch('label', e.target.value)} />
              {(curNode.data as any).type === 'agent' && (
                <>
                  <label className="f">Agent</label>
                  <select value={(curNode.data as any).agent_key || ''} onChange={e => patch('agent_key', e.target.value)}>
                    <option value="">—</option>{agents.data?.map(a => <option key={a.id} value={a.key}>{a.name}</option>)}
                  </select>
                </>
              )}
              <label className="f">Config (JSON)</label><textarea rows={6} value={cfg} onChange={e => setCfg(e.target.value)} />
              <div className="row" style={{ marginTop: 10 }}>
                <button className="btn small primary" onClick={applyCfg}>Apply</button>
                <button className="btn small danger" onClick={removeNode}>Remove node</button>
              </div>
            </>
          )}
          {sel !== 'new' && (
            <>
              <h3 style={{ marginTop: 22 }}>Versions</h3>
              {!versions.data?.length ? <Empty>None.</Empty> : versions.data.map((v: any, i: number) => <div key={v.id ?? i} className="small" style={{ padding: '4px 0' }}>v{v.version} · {v.status} · {fmt(v.created_at ?? v.updated_at)}</div>)}
            </>
          )}
        </div>
      </div>
    </>
  )
}

function RunNow({ swarmId, onClose }: { swarmId: string; onClose: () => void }) {
  const nav = useNavigate()
  const choice = useModelChoice()
  const [input, setInput] = useState('{\n  \n}'); const [perr, setPerr] = useState('')
  const m = useMutation({ mutationFn: (i: any) => api.startRun({ swarm_id: swarmId, input: i }), onSuccess: r => { nav(`/runs/${r.id}`); onClose() } })
  const go = () => { const p = parseJson(input); if (!p.ok) return setPerr(p.error); setPerr(''); m.mutate(p.v) }
  return (
    <Modal title="Run swarm now" onClose={onClose}>
      <ModelPicker choice={choice} />
      <label className="f">Input (JSON)</label><textarea rows={8} value={input} onChange={e => setInput(e.target.value)} />
      {perr && <div className="err" style={{ marginTop: 8 }}>{perr}</div>}<ErrorBox error={m.error} />
      <button className="btn primary" style={{ marginTop: 14 }} onClick={go} disabled={m.isPending || !choice.ready}>{m.isPending ? 'Starting…' : 'Run'}</button>
    </Modal>
  )
}

export default function SwarmDesigner() { return <ReactFlowProvider><Designer /></ReactFlowProvider> }
