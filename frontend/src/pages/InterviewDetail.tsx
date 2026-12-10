import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api, openWs } from '../api/client'
import { Badge, Empty, ErrorBox, Json, Loading, ModelPicker, PageHead, num, useModelChoice } from '../components/ui'

type Tab = 'screening' | 'live' | 'evaluation'

function RunTokens({ id }: { id?: string }) {
  const r = useQuery({ queryKey: ['run', id], queryFn: () => api.run(id!), enabled: !!id, refetchInterval: q => (['completed', 'failed', 'cancelled'].includes((q.state.data as any)?.status) ? false : 4000) })
  if (!id) return null
  return r.data ? <span className="muted small">Run <Link to={`/runs/${id}`}>{id.slice(0, 8)}</Link> · <Badge s={r.data.status} /> · {num(r.data.tokens_total)} tokens used</span> : null
}

function Screening({ iv, choice }: { iv: any; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const [runId, setRunId] = useState<string>()
  const m = useMutation({ mutationFn: () => api.screen(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: r => { setRunId(r.id); qc.invalidateQueries({ queryKey: ['interview', iv.id] }) } })
  const s = iv.screening
  const gaps = s?.gaps ?? s?.skill_gaps
  const plan = s?.question_plan ?? s?.questions
  return (
    <div className="card">
      <div className="row"><ModelPicker choice={choice} /><button className="btn primary" disabled={!choice.ready || m.isPending} onClick={() => m.mutate()}>{m.isPending ? 'Starting…' : 'Run screening'}</button><RunTokens id={runId ?? iv.run_ids?.[0]} /></div>
      <ErrorBox error={m.error} />
      {!s ? <Empty>No screening result yet.</Empty> : (
        <div style={{ marginTop: 14 }}>
          {s.fit_score !== undefined && <div className="stat" style={{ marginBottom: 12 }}><span className="l">Fit score</span><span className="v">{s.fit_score}</span></div>}
          {Array.isArray(gaps) && <><label className="f">Gaps</label><ul>{gaps.map((g: any, i: number) => <li key={i}>{typeof g === 'string' ? g : JSON.stringify(g)}</li>)}</ul></>}
          {Array.isArray(plan) && <><label className="f">Question plan</label><ol>{plan.map((q: any, i: number) => <li key={i}>{typeof q === 'string' ? q : (q.question ?? JSON.stringify(q))}</li>)}</ol></>}
          <details><summary className="muted small">Raw screening output</summary><Json v={s} /></details>
        </div>
      )}
    </div>
  )
}

function Live({ iv, choice }: { iv: any; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const [speaker, setSpeaker] = useState<'interviewer' | 'candidate'>('candidate')
  const [text, setText] = useState('')
  const [rec, setRec] = useState(false)
  const [wsErr, setWsErr] = useState('')
  const [extra, setExtra] = useState<string[]>([])
  const ws = useRef<WebSocket | null>(null); const mr = useRef<MediaRecorder | null>(null); const speakerRef = useRef(speaker)
  speakerRef.current = speaker
  const refresh = () => qc.invalidateQueries({ queryKey: ['interview', iv.id] })
  const segs = iv.segments || []; const sugg = iv.suggestions || []
  const add = useMutation({ mutationFn: () => api.addSegment(iv.id, { speaker, text }), onSuccess: () => { setText(''); refresh() } })
  const suggest = useMutation({ mutationFn: () => api.suggest(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: r => { setExtra(r.suggestions); refresh() } })

  const stop = () => { mr.current?.state !== 'inactive' && mr.current?.stop(); mr.current?.stream.getTracks().forEach(t => t.stop()); ws.current?.close(); setRec(false) }
  useEffect(() => () => stop(), []) // eslint-disable-line
  const start = async () => {
    setWsErr('')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const sock = openWs(`/ws/interview/${iv.id}/audio`)
      sock.onmessage = ev => {
        try { const m = JSON.parse(ev.data); if (m.type === 'error') setWsErr(typeof m.data === 'string' ? m.data : JSON.stringify(m.data)); else if (m.type === 'suggestions') setExtra(m.data); refresh() } catch { /* ignore */ }
      }
      sock.onerror = () => setWsErr('Audio WebSocket error - use typed transcript instead.')
      sock.onclose = () => setRec(false)
      await new Promise<void>((res, rej) => { sock.onopen = () => res(); setTimeout(() => rej(new Error('Audio socket timeout')), 5000) })
      ws.current = sock
      // restart the recorder every ~4s so each chunk is a standalone, decodable webm file
      const cycle = () => {
        if (!stream.active || sock.readyState !== WebSocket.OPEN) return
        const r = new MediaRecorder(stream, { mimeType: 'audio/webm;codecs=opus' })
        mr.current = r
        r.ondataavailable = e => { if (e.data.size > 0 && sock.readyState === WebSocket.OPEN) sock.send(e.data) }
        r.onstop = () => { if (stream.active && sock.readyState === WebSocket.OPEN) cycle() }
        r.start(); setTimeout(() => r.state !== 'inactive' && r.stop(), 4000)
      }
      cycle(); setRec(true)
    } catch (e) { setWsErr((e as Error).message || 'Microphone unavailable - use typed transcript.'); stop() }
  }
  const allSugg = [...sugg.map((s: any) => s.text), ...extra.filter(e => !sugg.some((s: any) => s.text === e))]

  return (
    <div className="grid g2">
      <div className="card">
        <div className="row"><h3 style={{ margin: 0 }}>Transcript</h3><span className="spacer" />
          <select style={{ width: 140 }} value={speaker} onChange={e => setSpeaker(e.target.value as any)}><option value="candidate">Candidate</option><option value="interviewer">Interviewer</option></select>
          <button className={'btn ' + (rec ? 'danger' : 'primary')} onClick={() => (rec ? stop() : start())}>{rec ? '■ Stop mic' : '● Record'}</button></div>
        {wsErr && <div className="err" style={{ marginTop: 10 }}>{wsErr}</div>}
        {rec && <div className="ok-box" style={{ marginTop: 10 }}>Recording - audio sent in ~4s chunks.</div>}
        <div className="chat" style={{ margin: '14px 0' }}>
          {segs.length === 0 && <Empty>No transcript yet.</Empty>}
          {segs.map((s: any) => <div key={s.id} className={`bubble ${s.speaker}`}><div className="muted small">{s.speaker}</div>{s.text}</div>)}
        </div>
        <div className="row"><input style={{ flex: 1 }} placeholder={`Type what the ${speaker} said…`} value={text} onChange={e => setText(e.target.value)} onKeyDown={e => e.key === 'Enter' && text.trim() && add.mutate()} />
          <button className="btn" disabled={!text.trim() || add.isPending} onClick={() => add.mutate()}>Add</button></div>
        <ErrorBox error={add.error} />
      </div>
      <div className="card">
        <div className="row"><h3 style={{ margin: 0 }}>Suggestions</h3><span className="spacer" /><ModelPicker choice={choice} />
          <button className="btn primary" disabled={!choice.ready || suggest.isPending} onClick={() => suggest.mutate()}>{suggest.isPending ? 'Thinking…' : 'Get suggestions'}</button></div>
        <ErrorBox error={suggest.error} />
        <div style={{ marginTop: 14 }}>
          {allSugg.length === 0 ? <Empty>No suggestions yet.</Empty> : allSugg.map((t, i) => <div key={i} className="pal-item" style={{ cursor: 'default' }}>{t}</div>)}
        </div>
      </div>
    </div>
  )
}

function Evaluation({ iv, choice }: { iv: any; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const [runId, setRunId] = useState<string>()
  const m = useMutation({ mutationFn: () => api.evaluate(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: r => { setRunId(r.id); qc.invalidateQueries({ queryKey: ['interview', iv.id] }) } })
  const e = iv.evaluation; const comps = e?.competencies ?? e?.scores
  const rec = iv.report?.recommendation ?? e?.recommendation
  return (
    <div className="card">
      <div className="row"><ModelPicker choice={choice} /><button className="btn primary" disabled={!choice.ready || m.isPending} onClick={() => m.mutate()}>{m.isPending ? 'Starting…' : 'Run evaluation'}</button><RunTokens id={runId ?? iv.run_ids?.[iv.run_ids.length - 1]} /></div>
      <ErrorBox error={m.error} />
      <div style={{ marginTop: 14 }}>
        <div className="row"><span className="muted">Approval status:</span>
          {['approved', 'rejected'].includes(iv.status) ? <Badge s={iv.status} /> : iv.status === 'evaluated' ? <><Badge s="pending" /><Link to="/approvals">Review in Approvals</Link></> : <span className="muted small">not yet requested</span>}</div>
        {!e ? <Empty>No evaluation yet.</Empty> : (
          <>
            {rec && <p><b>Recommendation:</b> {typeof rec === 'string' ? rec : JSON.stringify(rec)}</p>}
            {Array.isArray(comps) && (
              <table><thead><tr><th>Competency</th><th>Score</th><th>Confidence</th><th>Evidence</th></tr></thead><tbody>
                {comps.map((c: any, i: number) => <tr key={i}><td>{c.name ?? c.competency}</td><td><b>{c.score}</b></td><td>{c.confidence}</td><td>{c.evidence}</td></tr>)}
              </tbody></table>
            )}
            <details style={{ marginTop: 12 }}><summary className="muted small">Raw evaluation / report</summary><Json v={{ evaluation: e, report: iv.report }} /></details>
          </>
        )}
      </div>
    </div>
  )
}

export default function InterviewDetail() {
  const { id = '' } = useParams()
  const [tab, setTab] = useState<Tab>('screening')
  const q = useQuery({ queryKey: ['interview', id], queryFn: () => api.interview(id), refetchInterval: 5000 })
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: api.jobs })
  const cands = useQuery({ queryKey: ['candidates'], queryFn: api.candidates })
  const choice = useModelChoice()
  const iv = q.data
  if (q.isLoading) return <Loading />
  return (
    <>
      <PageHead title={iv ? `${cands.data?.find(c => c.id === iv.candidate_id)?.name ?? 'Candidate'} · ${jobs.data?.find(j => j.id === iv.job_id)?.title ?? 'Job'}` : 'Interview'} sub="Use-case workspace: screening, live copilot, evaluation">
        {iv && <Badge s={iv.status} />}<Link className="btn" to="/interviews">Back</Link>
      </PageHead>
      <ErrorBox error={q.error} />
      {iv && (
        <>
          <div className="tabs">
            {([['screening', 'Screening'], ['live', 'Live Copilot'], ['evaluation', 'Evaluation']] as [Tab, string][]).map(([k, l]) => <button key={k} className={'tab' + (tab === k ? ' active' : '')} onClick={() => setTab(k)}>{l}</button>)}
          </div>
          {tab === 'screening' && <Screening iv={iv} choice={choice} />}
          {tab === 'live' && <Live iv={iv} choice={choice} />}
          {tab === 'evaluation' && <Evaluation iv={iv} choice={choice} />}
        </>
      )}
    </>
  )
}
