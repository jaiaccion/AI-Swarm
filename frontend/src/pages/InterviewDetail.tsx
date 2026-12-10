import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams } from 'react-router-dom'
import { api, openWs } from '../api/client'
import CandidateForm from '../components/CandidateForm'
import type { Interview, RubricItem } from '../api/types'
import { Badge, Empty, ErrorBox, Json, Loading, ModelPicker, PageHead, num, useModelChoice } from '../components/ui'

type Tab = 'details' | 'screening' | 'recording' | 'live' | 'rubric' | 'evaluation'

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

function Details({ iv }: { iv: Interview }) {
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const m = useMutation({
    mutationFn: (f: FormData) => api.updateInterview(iv.id, f),
    onSuccess: r => { setMsg(r.job_forked ? 'Saved. The job was shared with other interviews, so this interview now has its own copy.' : 'Saved.'); qc.invalidateQueries({ queryKey: ['interview', iv.id] }); qc.invalidateQueries({ queryKey: ['interviews'] }) },
  })
  const j = iv.job!, c = iv.candidate!
  return (
    <div className="card">
      <h3>Candidate and job</h3>
      {(iv.evaluation_stale || iv.screening_stale) && <div className="warn-box">The job changed after the last {iv.evaluation_stale ? 'evaluation' : 'screening'}. The previous result is kept; re-run it to use the new job details.</div>}
      {msg && <div className="ok-box">{msg}</div>}
      <CandidateForm key={iv.job_id + c.id + j.fingerprint + c.name} submitLabel="Save changes" pending={m.isPending} error={m.error} jdFilename={j.jd_filename}
        initial={{ name: c.name, email: c.email, job_title: j.title, job_description: j.description, skills: j.skills.join(', '), resume_text: c.resume_text }}
        onSubmit={f => { setMsg(''); m.mutate(f) }} />
    </div>
  )
}

function RecordingTab({ iv, choice }: { iv: Interview; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const file = useRef<HTMLInputElement>(null)
  const st = useQuery({ queryKey: ['recording', iv.id], queryFn: () => api.recording(iv.id), refetchInterval: q => (['uploaded', 'converting', 'transcribing', 'labeling'].includes((q.state.data as any)?.status) ? 1500 : false) })
  const r = st.data ?? iv.recording ?? { status: 'none' as const }
  const active = ['uploaded', 'converting', 'transcribing', 'labeling'].includes(r.status)
  const refresh = () => { qc.invalidateQueries({ queryKey: ['recording', iv.id] }); qc.invalidateQueries({ queryKey: ['interview', iv.id] }) }
  const up = useMutation({ mutationFn: () => api.uploadRecording(iv.id, file.current!.files![0], choice.provider, choice.model), onSuccess: refresh })
  const rl = useMutation({ mutationFn: () => api.relabel(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: refresh })
  const flip = useMutation({ mutationFn: (s: { id: string; speaker: string }) => api.patchSegment(iv.id, s.id, { speaker: s.speaker }), onSuccess: refresh })
  const segs = (iv.segments || []).filter(s => s.source === 'recording')
  useEffect(() => { if (r.status === 'done' || r.status === 'failed') qc.invalidateQueries({ queryKey: ['interview', iv.id] }) }, [r.status]) // eslint-disable-line
  return (
    <div className="grid" style={{ gap: 16 }}>
      <div className="card">
        <h3>Upload interview recording</h3>
        <p className="muted" style={{ marginTop: 0 }}>Audio or video (mp3, wav, m4a, webm, mp4, mov, ogg). It is converted to 16 kHz mono, split into 10 minute parts, transcribed, and speakers are labelled by an AI agent. Uploading again replaces the previous recording transcript.</p>
        <div className="row">
          <input type="file" ref={file} accept=".mp3,.wav,.m4a,.webm,.mp4,.mov,.ogg,.flac,.aac" style={{ width: 'auto' }} disabled={active} />
          <ModelPicker choice={choice} />
          <button className="btn primary" disabled={active || up.isPending || !choice.ready} onClick={() => file.current?.files?.length ? up.mutate() : up.reset()}>{up.isPending ? 'Uploading…' : 'Upload and analyse'}</button>
        </div>
        <div className="muted small" style={{ marginTop: 6 }}>The model is used for speaker labelling. Speech engine comes from Settings.</div>
        <ErrorBox error={up.error || st.error} />
        {r.status !== 'none' && (
          <div style={{ marginTop: 14 }}>
            <div className="row"><b>{r.filename}</b><Badge s={r.status} /><span className="muted small">{r.stage}</span><span className="spacer" /><span>{r.percent ?? 0}%</span></div>
            <div className="progress" style={{ marginTop: 8 }}><i style={{ width: `${r.percent ?? 0}%` }} /></div>
            {r.duration_sec ? <div className="muted small" style={{ marginTop: 6 }}>{Math.round(r.duration_sec / 60 * 10) / 10} min · {r.segments ?? 0} segments</div> : null}
            {r.status === 'failed' && <div className="err" style={{ marginTop: 10 }}>{r.error}</div>}
            {r.warnings?.map((w, i) => <div key={i} className="warn-box" style={{ marginTop: 10 }}>{w}</div>)}
          </div>
        )}
      </div>
      <div className="card">
        <div className="row"><h3 style={{ margin: 0 }}>Labelled transcript</h3><span className="spacer" />
          {segs.length > 0 && <button className="btn" disabled={active || rl.isPending || !choice.ready} onClick={() => rl.mutate()}>Re-run speaker labelling</button>}</div>
        <p className="muted small">Wrong speaker? Click the label to flip it. Only the candidate's answers are scored in the evaluation.</p>
        <ErrorBox error={flip.error || rl.error} />
        {segs.length === 0 ? <Empty>No recording transcript yet.</Empty> : (
          <div className="chat" style={{ maxHeight: 460 }}>
            {segs.map(s => (
              <div key={s.id} className={`bubble ${s.speaker}`}>
                <div className="row" style={{ gap: 8 }}><span className="muted small">{s.time}</span>
                  <button className="btn small ghost" title="Flip speaker" onClick={() => flip.mutate({ id: s.id, speaker: s.speaker === 'candidate' ? 'interviewer' : 'candidate' })}>{s.speaker} ⇄</button></div>
                {s.text}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function RubricTab({ iv, choice }: { iv: Interview; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const base = iv.job!.rubric_effective
  const [rows, setRows] = useState<RubricItem[]>(base)
  const [dirty, setDirty] = useState(false)
  useEffect(() => { if (!dirty) setRows(base) }, [iv.job!.fingerprint]) // eslint-disable-line
  const upd = (i: number, p: Partial<RubricItem>) => { setRows(rows.map((r, k) => k === i ? { ...r, ...p } : r)); setDirty(true) }
  const total = rows.reduce((a, r) => a + (Number(r.weight) || 0), 0)
  const save = useMutation({ mutationFn: (r: RubricItem[] | null) => api.saveRubric(iv.id, r), onSuccess: () => { setDirty(false); qc.invalidateQueries({ queryKey: ['interview', iv.id] }) } })
  const sug = useMutation({ mutationFn: () => api.suggestRubric(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: r => { setRows(r.rubric); setDirty(true) } })
  return (
    <div className="card">
      <div className="row"><h3 style={{ margin: 0 }}>Scoring rubric</h3>{iv.job!.rubric_is_default && !dirty && <span className="badge pending">default rubric</span>}<span className="spacer" />
        <ModelPicker choice={choice} />
        <button className="btn" disabled={!choice.ready || sug.isPending} onClick={() => sug.mutate()}>{sug.isPending ? 'Suggesting…' : 'Suggest rubric from JD'}</button></div>
      <p className="muted small">Each competency is scored 1-5 against its level descriptors. Weights are percentages (normalised to 100 on save). The overall score is the weighted average, computed by the application.</p>
      <ErrorBox error={sug.error || save.error} />
      {rows.map((r, i) => (
        <div key={i} className="card" style={{ marginBottom: 12, boxShadow: 'none', background: '#fbfcfb' }}>
          <div className="row">
            <input style={{ flex: 1, minWidth: 200 }} placeholder="Competency name" value={r.name} onChange={e => upd(i, { name: e.target.value })} />
            <input style={{ width: 90 }} type="number" min={0} value={r.weight} onChange={e => upd(i, { weight: Number(e.target.value) })} /><span className="muted">%</span>
            <button className="btn danger small" onClick={() => { setRows(rows.filter((_, k) => k !== i)); setDirty(true) }}>Remove</button>
          </div>
          <input style={{ marginTop: 8 }} placeholder="What is assessed" value={r.description} onChange={e => upd(i, { description: e.target.value })} />
          <div className="grid" style={{ gridTemplateColumns: 'repeat(5,minmax(0,1fr))', gap: 8, marginTop: 8 }}>
            {['1', '2', '3', '4', '5'].map(l => <div key={l}><label className="f" style={{ margin: '0 0 4px' }}>Level {l}</label><textarea rows={3} style={{ fontFamily: 'inherit' }} value={r.levels?.[l] ?? ''} onChange={e => upd(i, { levels: { ...r.levels, [l]: e.target.value } })} /></div>)}
          </div>
        </div>
      ))}
      <div className="row">
        <button className="btn" onClick={() => { setRows([...rows, { name: '', weight: 10, description: '', levels: { '1': '', '2': '', '3': '', '4': '', '5': '' } }]); setDirty(true) }}>+ Competency</button>
        <span className={total === 100 ? 'muted' : ''} style={total === 100 ? {} : { color: 'var(--amber)' }}>Total weight: {Math.round(total * 100) / 100}%</span><span className="spacer" />
        <button className="btn ghost" onClick={() => save.mutate(null)}>Reset to default</button>
        <button className="btn primary" disabled={save.isPending || !dirty || !rows.length} onClick={() => save.mutate(rows)}>Save rubric</button>
      </div>
    </div>
  )
}

const RECS = ['', 'strong_hire', 'hire', 'no_hire', 'strong_no_hire']

function HumanCheck({ iv }: { iv: Interview }) {
  const qc = useQueryClient()
  const rubric = (iv.evaluation?.rubric as RubricItem[] | undefined) ?? iv.job!.rubric_effective
  const [sc, setSc] = useState<Record<string, string>>(() => Object.fromEntries(Object.entries(iv.human_scores?.scores ?? {}).map(([k, v]) => [k, String(v)])))
  const [rec, setRec] = useState(iv.human_scores?.recommendation ?? '')
  const [notes, setNotes] = useState(iv.human_scores?.notes ?? '')
  const m = useMutation({
    mutationFn: () => api.saveHuman(iv.id, { scores: Object.fromEntries(rubric.map(r => [r.name, sc[r.name] ? Number(sc[r.name]) : null])), recommendation: rec || null, notes }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['interview', iv.id] }); qc.invalidateQueries({ queryKey: ['accuracy'] }) },
  })
  const cmp = iv.comparison
  return (
    <div className="card" style={{ marginTop: 16 }}>
      <h3>Your scores (human check)</h3>
      <p className="muted small" style={{ marginTop: 0 }}>Score each competency 1-5 yourself, then compare with the AI. Saved scores are audited.</p>
      <table><thead><tr><th>Competency</th><th>Weight</th><th style={{ width: 110 }}>Your score</th></tr></thead><tbody>
        {rubric.map(r => <tr key={r.name}><td>{r.name}</td><td>{r.weight}%</td><td><select value={sc[r.name] ?? ''} onChange={e => setSc({ ...sc, [r.name]: e.target.value })}><option value="">—</option>{[1, 2, 3, 4, 5].map(n => <option key={n}>{n}</option>)}</select></td></tr>)}
      </tbody></table>
      <div className="grid g2" style={{ marginTop: 8 }}>
        <div><label className="f">Your recommendation (optional)</label><select value={rec} onChange={e => setRec(e.target.value)}>{RECS.map(x => <option key={x} value={x}>{x ? x.replace(/_/g, ' ') : '—'}</option>)}</select></div>
        <div><label className="f">Notes</label><input value={notes} onChange={e => setNotes(e.target.value)} /></div>
      </div>
      <ErrorBox error={m.error} />
      <button className="btn primary" style={{ marginTop: 12 }} disabled={m.isPending || !Object.values(sc).some(Boolean)} onClick={() => m.mutate()}>Save my scores</button>
      {cmp && <CompareTable cmp={cmp} />}
      {iv.human_scores && !cmp && iv.evaluation && <p className="muted small">Comparison needs a rubric-scored (1-5) evaluation; re-run the evaluation.</p>}
    </div>
  )
}

export function CompareTable({ cmp }: { cmp: NonNullable<Interview['comparison']> }) {
  return (
    <div style={{ marginTop: 16 }}>
      <div className="row"><h3 style={{ margin: 0 }}>AI vs human</h3><span className="spacer" />
        <span className="badge completed">Agreement {cmp.agreement_pct ?? '—'}%</span><span className="muted small">avg difference {cmp.avg_abs_diff ?? '—'} pts · human overall {cmp.human_overall ?? '—'}</span></div>
      <table style={{ marginTop: 8 }}><thead><tr><th>Competency</th><th>AI</th><th>Human</th><th>Difference</th></tr></thead><tbody>
        {cmp.rows.map(r => <tr key={r.name} className={r.disagree ? 'dis' : ''}><td>{r.name}</td><td>{r.ai ?? '—'}</td><td>{r.human ?? '—'}</td><td>{r.diff == null ? '—' : (r.diff > 0 ? '+' : '') + r.diff}{r.disagree && ' ⚠ disagreement'}</td></tr>)}
      </tbody></table>
    </div>
  )
}

export function Evidence({ c }: { c: any }) {
  const refs = c.evidence_refs as { quote: string; time: string }[] | undefined
  if (refs?.length) return <>{refs.map((r, i) => <div key={i} className="small"><span className="muted">[{r.time}]</span> “{r.quote}”</div>)}</>
  return <>{(Array.isArray(c.evidence) ? c.evidence : [c.evidence]).filter(Boolean).map((e: string, i: number) => <div key={i} className="small">“{e}”</div>)}</>
}

function Evaluation({ iv, choice }: { iv: Interview; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const [runId, setRunId] = useState<string>()
  const m = useMutation({ mutationFn: () => api.evaluate(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: r => { setRunId(r.id); qc.invalidateQueries({ queryKey: ['interview', iv.id] }) } })
  const e = iv.evaluation; const comps = e?.competencies ?? e?.scores
  const rec = iv.report?.recommendation ?? e?.recommendation
  const rubricScored = e?.scale === '1-5'
  return (
    <>
      <div className="card">
        <div className="row"><ModelPicker choice={choice} /><button className="btn primary" disabled={!choice.ready || m.isPending || iv.status === 'evaluating'} onClick={() => m.mutate()}>{m.isPending || iv.status === 'evaluating' ? 'Evaluating…' : e ? 'Re-run evaluation' : 'Run evaluation'}</button><RunTokens id={runId ?? iv.run_ids?.[iv.run_ids.length - 1]} /></div>
        <ErrorBox error={m.error} />
        {iv.evaluation_stale && <div className="warn-box" style={{ marginTop: 12 }}>The job description, skills or rubric changed after this evaluation. The previous result is kept below; re-run the evaluation to apply the changes.</div>}
        <div style={{ marginTop: 14 }}>
          <div className="row"><span className="muted">Approval status:</span>
            {['approved', 'rejected'].includes(iv.status) ? <Badge s={iv.status} /> : iv.status === 'evaluated' ? <><Badge s="pending" /><Link to="/approvals">Review in Approvals</Link></> : <span className="muted small">not yet requested</span>}</div>
          {!e ? <Empty>No evaluation yet. Evaluation scores only the candidate's answers against the rubric.</Empty> : (
            <>
              <div className="row" style={{ margin: '12px 0' }}>
                <div className="stat"><span className="l">Overall (weighted, /5)</span><span className="v">{e.overall_score ?? '—'}</span></div>
                {rec && <span style={{ marginLeft: 24 }}><b>Recommendation:</b> {String(rec).replace(/_/g, ' ')}</span>}
                {e.coverage != null && <span className="muted small">rubric coverage {Math.round(e.coverage * 100)}%</span>}
              </div>
              {e.summary && <p>{e.summary}</p>}
              {Array.isArray(comps) && (
                <table><thead><tr><th>Competency</th>{rubricScored && <th>Weight</th>}<th>Score {rubricScored ? '(1-5)' : ''}</th><th>Confidence</th><th>Evidence (candidate)</th></tr></thead><tbody>
                  {comps.map((c: any, i: number) => <tr key={i}><td><b>{c.name ?? c.competency}</b>{c.reasoning && <div className="muted small">{c.reasoning}</div>}{c.note && <div className="small" style={{ color: 'var(--amber)' }}>{c.note}</div>}</td>{rubricScored && <td>{c.weight}%</td>}<td><b>{c.score}</b></td><td>{c.confidence}</td><td><Evidence c={c} /></td></tr>)}
                </tbody></table>
              )}
              {e.not_assessed?.length > 0 && <p className="muted small">Not assessed (no evidence): {e.not_assessed.join(', ')}</p>}
              <details style={{ marginTop: 12 }}><summary className="muted small">Raw evaluation / report</summary><Json v={{ evaluation: e, report: iv.report }} /></details>
            </>
          )}
        </div>
      </div>
      <HumanCheck iv={iv} key={iv.human_scores?.at ?? 'new'} />
    </>
  )
}

export default function InterviewDetail() {
  const { id = '' } = useParams()
  const [tab, setTab] = useState<Tab>('details')
  const q = useQuery({ queryKey: ['interview', id], queryFn: () => api.interview(id), refetchInterval: 5000 })
  const choice = useModelChoice()
  const iv = q.data
  if (q.isLoading) return <Loading />
  const tabs: [Tab, string][] = [['details', 'Details'], ['screening', 'Screening'], ['recording', 'Recording'], ['live', 'Live Copilot'], ['rubric', 'Rubric'], ['evaluation', 'Evaluation']]
  return (
    <>
      <PageHead title={iv ? `${iv.candidate?.name ?? 'Candidate'} · ${iv.job?.title ?? 'Job'}` : 'Interview'} sub="Details, screening, recording, live copilot, rubric and evaluation">
        {iv && <Badge s={iv.status} />}<Link className="btn" to="/interviews">Back</Link>
      </PageHead>
      <ErrorBox error={q.error} />
      {iv && iv.job && iv.candidate && (
        <>
          <div className="tabs">{tabs.map(([k, l]) => <button key={k} className={'tab' + (tab === k ? ' active' : '')} onClick={() => setTab(k)}>{l}</button>)}</div>
          {tab === 'details' && <Details iv={iv} />}
          {tab === 'screening' && <>{iv.screening_stale && <div className="warn-box">The job changed after this screening; re-run it to refresh.</div>}<Screening iv={iv} choice={choice} /></>}
          {tab === 'recording' && <RecordingTab iv={iv} choice={choice} />}
          {tab === 'live' && <Live iv={iv} choice={choice} />}
          {tab === 'rubric' && <RubricTab iv={iv} choice={choice} />}
          {tab === 'evaluation' && <Evaluation iv={iv} choice={choice} />}
        </>
      )}
    </>
  )
}
