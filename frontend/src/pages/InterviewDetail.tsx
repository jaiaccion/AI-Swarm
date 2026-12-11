import React, { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { api } from '../api/client'
import { useLiveCapture } from '../components/useLiveCapture'
import CandidateForm from '../components/CandidateForm'
import type { Interview, LiveItem, RubricItem } from '../api/types'

/** Suggestion item as stored by the server: status new|asked|stale, stable id. */
export type LiveItemX = LiveItem & { id?: string; status?: 'new' | 'asked' | 'stale' }
import { Badge, Empty, ErrorBox, Json, Loading, PageHead, num, useModelChoice } from '../components/ui'

type Tab = 'details' | 'ats' | 'recording' | 'live' | 'rubric' | 'evaluation'

function RunTokens({ id }: { id?: string }) {
  const r = useQuery({ queryKey: ['run', id], queryFn: () => api.run(id!), enabled: !!id, refetchInterval: q => (['completed', 'failed', 'cancelled'].includes((q.state.data as any)?.status) ? false : 4000) })
  if (!id) return null
  return r.data ? <span className="muted small">Run <Link to={`/runs/${id}`}>{id.slice(0, 8)}</Link> · <Badge s={r.data.status} /> · {num(r.data.tokens_total)} tokens used</span> : null
}

const DIFF_CLS: Record<string, string> = { easy: 'completed', medium: 'pending', hard: 'failed' }
export const DiffBadge = ({ d }: { d?: string | null }) => (d ? <span className={`badge ${DIFF_CLS[d] ?? ''}`}>{d}</span> : null)
const chip = (bg: string, fg: string): React.CSSProperties => ({ display: 'inline-block', margin: '0 6px 6px 0', padding: '3px 9px', borderRadius: 14, background: bg, color: fg, fontSize: 12.5 })

function AtsTab({ iv, choice }: { iv: Interview; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const [runId, setRunId] = useState<string>()
  const run = useQuery({ queryKey: ['run', runId], queryFn: () => api.run(runId!), enabled: !!runId, refetchInterval: q => (['completed', 'failed', 'cancelled'].includes((q.state.data as any)?.status) ? false : 2000) })
  const m = useMutation({ mutationFn: () => api.ats(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: r => { setRunId(r.id) } })
  const st = run.data?.status
  const busy = m.isPending || (!!runId && !!st && !['completed', 'failed', 'cancelled'].includes(st))
  useEffect(() => { if (st === 'completed') { const f = () => { qc.invalidateQueries({ queryKey: ['interview', iv.id] }); qc.invalidateQueries({ queryKey: ['interviews'] }) }; f(); const t = setTimeout(f, 1500); return () => clearTimeout(t) } }, [st]) // eslint-disable-line
  const a = iv.ats
  const noResume = !(iv.candidate?.resume_text || '').trim()
  return (
    <div className="card">
      <div className="row">
        <button className="btn primary" disabled={!choice.ready || busy || noResume} onClick={() => m.mutate()}>{busy ? 'Analyzing…' : a ? 'Re-analyze profile' : 'Analyze profile'}</button>
        <RunTokens id={runId} /></div>
      <div className="muted small" style={{ marginTop: 6 }}>Compares the resume with the job description and skills. Not run automatically: click the button (uses the model chosen in Settings).</div>
      {noResume && <div className="warn-box" style={{ marginTop: 10 }}>Add the candidate's resume in the Details tab first.</div>}
      {iv.ats_stale && <div className="warn-box" style={{ marginTop: 10 }}>The job changed after this analysis; re-analyze to refresh.</div>}
      <ErrorBox error={m.error} />
      {st === 'failed' && <div className="err" style={{ marginTop: 10 }}>{run.data?.error || 'The analysis failed.'}</div>}
      {!a ? <Empty>No ATS analysis yet.</Empty> : (
        <div style={{ marginTop: 16 }}>
          <div className="row" style={{ alignItems: 'center', gap: 24 }}>
            <div className="stat"><span className="l">Base ATS score</span><span className="v" style={{ fontSize: 56, lineHeight: 1 }}>{a.ats_score}<span className="muted" style={{ fontSize: 20 }}> /100</span></span></div>
            <div><div className="muted small">Detected level</div><b style={{ textTransform: 'capitalize' }}>{a.detected_level ?? 'unknown'}</b>{a.years_experience != null && <span className="muted small"> · ~{a.years_experience} yrs</span>}</div>
            <div><div className="muted small">Suggested starting difficulty</div><DiffBadge d={a.suggested_start_difficulty} /></div>
          </div>
          {a.summary && <p style={{ marginTop: 12 }}>{a.summary}</p>}
          <label className="f">Score breakdown (weighted total computed by the application)</label>
          {a.breakdown.map(r => (
            <div key={r.key} style={{ marginBottom: 10 }}>
              <div className="row"><span>{r.label}</span><span className="muted small">weight {r.weight}%</span><span className="spacer" /><b>{r.score}</b></div>
              <div className="bar" style={{ margin: '4px 0' }}><i style={{ width: `${r.score}%` }} /></div>
              {r.note && <div className="muted small">{r.note}</div>}
            </div>
          ))}
          <div className="grid g2" style={{ marginTop: 12 }}>
            <div><label className="f">Matched keywords</label>{a.matched_keywords.length ? a.matched_keywords.map(k => <span key={k} style={chip('#eef5ec', '#4f7a40')}>{k}</span>) : <span className="muted small">none</span>}</div>
            <div><label className="f">Missing keywords</label>{a.missing_keywords.length ? a.missing_keywords.map(k => <span key={k} style={chip('#fbefed', '#b2574d')}>{k}</span>) : <span className="muted small">none</span>}</div>
          </div>
          <div className="grid g2" style={{ marginTop: 12 }}>
            <div><label className="f">Strengths</label><ul>{a.strengths.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
            <div><label className="f">Gaps</label><ul>{a.gaps.map((x, i) => <li key={i}>{x}</li>)}</ul></div>
          </div>
        </div>
      )}
    </div>
  )
}

type Speaker = 'interviewer' | 'candidate'

export function SuggestionCard({ it, compact }: { it: LiveItemX; compact?: boolean }) {
  const asked = it.status === 'asked'
  return (
    <div className={compact ? 'cc-card' : 'card'} style={compact ? { opacity: asked ? 0.6 : 1 } : { marginBottom: 10, boxShadow: 'none', background: '#fbfcfb', opacity: asked ? 0.6 : 1 }}>
      <div style={{ fontWeight: 600, textDecoration: asked ? 'line-through' : 'none' }}>{it.question}{asked && <span className="badge completed" style={{ marginLeft: 8, textDecoration: 'none', display: 'inline-block' }}>asked</span>}</div>
      <div className="row" style={{ margin: '6px 0', gap: 8 }}><DiffBadge d={it.difficulty} />{it.competency && <span className="muted small">{it.competency}</span>}</div>
      {!compact && it.why && <div className="muted small">{it.why}</div>}
      {it.sample_answer && <details style={{ marginTop: 6 }}><summary className="small">Expected answer</summary><div className="small" style={{ whiteSpace: 'pre-wrap', marginTop: 4 }}>{it.sample_answer}</div></details>}
    </div>
  )
}

export function ListenButton({ cap, small }: { cap: ReturnType<typeof useLiveCapture>; small?: boolean }) {
  const cls = small ? 'btn small ' : 'btn '
  return (
    <div className="row" style={{ gap: 8 }}>
      {cap.listening
        ? <button className={cls + 'danger'} onClick={cap.stopListening}>Stop</button>
        : <button className={cls + 'primary'} disabled={cap.starting || cap.elsewhere} onClick={cap.startListening}>{cap.starting ? 'Starting…' : 'Start listening'}</button>}
      {cap.mode && <span className={'badge ' + (cap.mode === 'dual' ? 'completed' : 'pending')} title={cap.mode === 'dual' ? 'Microphone = interviewer, shared call audio = candidate' : 'One microphone: the AI labels who is speaking'}>{cap.mode === 'dual' ? 'mic + call audio' : 'mic only · AI labels speakers'}</span>}
    </div>
  )
}

export function Live({ iv, choice }: { iv: Interview; choice: ReturnType<typeof useModelChoice> }) {
  const qc = useQueryClient()
  const [speaker, setSpeaker] = useState<Speaker>('candidate')
  const [text, setText] = useState('')
  const [auto, setAuto] = useState(true)
  const cap = useLiveCapture(iv.id, { auto })
  const { wsErr, thinking, elsewhere } = cap
  const chat = useRef<HTMLDivElement>(null)
  const refresh = () => qc.invalidateQueries({ queryKey: ['interview', iv.id] })
  const segs = iv.segments || []
  const cp = iv.copilot
  const sets = cp?.sets ?? []
  const cur = sets[sets.length - 1]
  const curItems = ((cur?.items ?? []) as LiveItemX[]).filter(x => x.status !== 'stale')
  const level = cp?.level ?? iv.ats?.detected_level
  const add = useMutation({ mutationFn: () => api.addSegment(iv.id, { speaker, text }), onSuccess: () => { setText(''); refresh() } })
  const suggest = useMutation({ mutationFn: () => api.suggest(iv.id, { provider: choice.provider, model: choice.model }), onSuccess: () => qc.invalidateQueries({ queryKey: ['interview', iv.id] }) })
  const flip = useMutation({
    mutationFn: async (turn: { ids: string[]; speaker: Speaker }) => { for (const id of turn.ids) await api.patchSegment(iv.id, id, { speaker: turn.speaker === 'candidate' ? 'interviewer' : 'candidate' }) },
    onSuccess: () => qc.invalidateQueries({ queryKey: ['interview', iv.id] }),
  })

  // consecutive same-speaker fragments are shown (and flipped) as one turn
  const turns: { ids: string[]; speaker: Speaker; text: string; time: string }[] = []
  for (const s of segs) {
    const t = turns[turns.length - 1]
    if (t && t.speaker === s.speaker) { t.ids.push(s.id); t.text += ' ' + s.text } else turns.push({ ids: [s.id], speaker: s.speaker, text: s.text, time: s.time })
  }
  useEffect(() => { chat.current?.scrollTo({ top: chat.current.scrollHeight }) }, [segs.length, segs[segs.length - 1]?.text])

  return (
    <div className="grid g2">
      <div className="card">
        <div className="row"><h3 style={{ margin: 0 }}>Capture</h3><span className="spacer" />
          <button className="btn small" title="Small window to keep next to Teams/Zoom" onClick={() => window.open(`/interviews/${iv.id}/copilot`, `swarm-copilot-${iv.id}`, 'popup=yes,width=440,height=900')}>Open compact view</button></div>
        {elsewhere && <div className="warn-box" style={{ marginTop: 8 }}>Audio is being captured in another window (e.g. the compact view). This window only observes.</div>}
        <div style={{ marginTop: 8 }}><ListenButton cap={cap} /></div>
        <div className="muted small" style={{ marginTop: 8 }}>One click captures your microphone (interviewer) and the Teams/Zoom/Meet audio (candidate): in the share dialog pick the call tab or the entire screen and tick “Share audio”; the video is discarded. If you cancel or no audio is shared, it listens with the microphone only and the AI labels who is speaking; click a turn to flip it. Use headphones so the candidate's voice does not leak into your mic.</div>
        {cap.notice && <div className="warn-box" style={{ marginTop: 8 }}>{cap.notice}</div>}
        {wsErr && <div className="err" style={{ marginTop: 10 }}>{wsErr}</div>}
        <div className="row" style={{ margin: '12px 0 4px' }}><h3 style={{ margin: 0 }}>Transcript</h3><span className="spacer" />
          <select style={{ width: 130 }} value={speaker} onChange={e => setSpeaker(e.target.value as Speaker)}><option value="candidate">Candidate</option><option value="interviewer">Interviewer</option></select></div>
        <div className="chat" ref={chat} style={{ margin: '10px 0', maxHeight: 420, overflowY: 'auto' }}>
          {turns.length === 0 && <Empty>No transcript yet.</Empty>}
          {turns.map((t, k) => (
            <div key={t.ids[0] + k} className={`bubble ${t.speaker}`}>
              <div className="row" style={{ gap: 8 }}><span className="muted small">{t.time}</span>
                <button className="btn small ghost" title="Wrong speaker? Flip" onClick={() => flip.mutate({ ids: t.ids, speaker: t.speaker })}>{t.speaker} ⇄</button></div>
              {t.text}
            </div>
          ))}
        </div>
        <div className="row"><input style={{ flex: 1 }} placeholder={`Type what the ${speaker} said…`} value={text} onChange={e => setText(e.target.value)} onKeyDown={e => e.key === 'Enter' && text.trim() && add.mutate()} />
          <button className="btn" disabled={!text.trim() || add.isPending} onClick={() => add.mutate()}>Add</button></div>
        <ErrorBox error={add.error || flip.error} />
      </div>
      <div className="card">
        <div className="row"><h3 style={{ margin: 0 }}>Suggested follow-ups</h3>{level && <span className="badge pending">level: {level}</span>}<span className="spacer" />
          <button className="btn primary" disabled={!choice.ready || suggest.isPending || thinking} onClick={() => suggest.mutate()}>{suggest.isPending || thinking ? 'Thinking…' : 'Refresh suggestions'}</button></div>
        <label className="row small muted" style={{ marginTop: 8, gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={auto} onChange={e => setAuto(e.target.checked)} />Suggest automatically when the candidate finishes an answer</label>
        <ErrorBox error={suggest.error} />
        <div style={{ marginTop: 12 }}>
          {curItems.length === 0 ? <Empty>No suggestions yet. They appear after the candidate's first answer, or click Refresh.</Empty> : curItems.map((it, i) => <SuggestionCard key={it.id ?? i} it={it} />)}
        </div>
        {sets.length > 1 && (
          <details style={{ marginTop: 8 }}><summary className="muted small">Earlier suggestions ({sets.length - 1})</summary>
            {sets.slice(0, -1).reverse().map(st => (
              <div key={st.id} style={{ margin: '8px 0', paddingLeft: 8, borderLeft: '2px solid #e4e9e6' }}>
                {(st.items as LiveItemX[]).map((it, i) => <div key={i} className="small" style={{ marginBottom: 4, opacity: it.status === 'stale' ? 0.5 : 1, textDecoration: it.status === 'asked' ? 'line-through' : 'none' }}><DiffBadge d={it.difficulty} /> {it.question}{it.status === 'asked' && ' (asked)'}</div>)}
              </div>
            ))}
          </details>
        )}
        {(cp?.asked?.length ?? 0) > 0 && (
          <details style={{ marginTop: 8 }}><summary className="muted small">Questions asked so far ({cp!.asked.length})</summary>
            <table style={{ marginTop: 6 }}><tbody>{cp!.asked.map(a => <tr key={a.key}><td className="small">{a.question}{(a as any).own_question && <span className="badge pending" style={{ marginLeft: 6 }}>own question</span>}</td><td><DiffBadge d={a.difficulty} /></td><td className="small">{a.quality != null ? `${a.quality}/5` : '—'}</td></tr>)}</tbody></table>
          </details>
        )}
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
        <p className="muted small">Each line is tagged with who said it, so the evaluation scores only the <b>candidate's</b> answers (your questions are used as context). If a line has the wrong speaker, click its label to flip it.</p>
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
        <div className="row"><button className="btn primary" disabled={!choice.ready || m.isPending || iv.status === 'evaluating'} onClick={() => m.mutate()}>{m.isPending || iv.status === 'evaluating' ? 'Evaluating…' : e ? 'Re-run evaluation' : 'Run evaluation'}</button><RunTokens id={runId ?? iv.run_ids?.[iv.run_ids.length - 1]} /></div>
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
              {e.level_demonstrated && <p className="row" style={{ gap: 8 }}><b>Level demonstrated:</b> <span className="badge pending">{e.level_demonstrated}</span>{e.role_level && <span className="muted small">role expects {e.role_level} · candidate {e.level_vs_role ?? '—'} the role level</span>}</p>}
              {e.summary && <p>{e.summary}</p>}
              {Array.isArray(comps) && (
                <table><thead><tr><th>Competency</th>{rubricScored && <th>Weight</th>}<th>Score {rubricScored ? '(1-5)' : ''}</th><th>Confidence</th><th>Evidence (candidate)</th></tr></thead><tbody>
                  {comps.map((c: any, i: number) => <tr key={i}><td><b>{c.name ?? c.competency}</b>{c.reasoning && <div className="muted small">{c.reasoning}</div>}{c.note && <div className="small" style={{ color: 'var(--amber)' }}>{c.note}</div>}</td>{rubricScored && <td>{c.weight}%</td>}<td><b>{c.score}</b>{c.question_weighted_score != null && <div className="muted small">difficulty-weighted {c.question_weighted_score} over {c.questions} q</div>}</td><td>{c.confidence}</td><td><Evidence c={c} /></td></tr>)}
                </tbody></table>
              )}
              {Array.isArray(e.question_breakdown) && e.question_breakdown.length > 0 && (
                <div style={{ marginTop: 14 }}><label className="f">Per-question breakdown (harder questions weigh more)</label>
                  <table><thead><tr><th>Time</th><th>Question</th><th>Difficulty</th><th>Answer (1-5)</th><th>Note</th></tr></thead><tbody>
                    {e.question_breakdown.map((q: any) => <tr key={q.i}><td className="small">{q.time}</td><td>{q.question}{q.competency && <div className="muted small">{q.competency}</div>}</td><td><DiffBadge d={q.difficulty} />{q.difficulty_source === 'model' && <div className="muted small">model-classified</div>}</td><td><b>{q.quality}</b></td><td className="small">{q.note}</td></tr>)}
                  </tbody></table></div>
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
  const [search] = useSearchParams()
  const [tab, setTab] = useState<Tab>((search.get('tab') as Tab) || 'details')
  const q = useQuery({ queryKey: ['interview', id], queryFn: () => api.interview(id), refetchInterval: 5000 })
  const choice = useModelChoice()
  const iv = q.data
  if (q.isLoading) return <Loading />
  const tabs: [Tab, string][] = [['details', 'Details'], ['ats', 'Profile / ATS'], ['recording', 'Recording'], ['live', 'Live Copilot'], ['rubric', 'Rubric'], ['evaluation', 'Evaluation']]
  return (
    <>
      <PageHead title={iv ? `${iv.candidate?.name ?? 'Candidate'} · ${iv.job?.title ?? 'Job'}` : 'Interview'} sub="Details, profile/ATS, recording, live copilot, rubric and evaluation">
        {iv && <Badge s={iv.status} />}<Link className="btn" to="/interviews">Back</Link>
      </PageHead>
      <ErrorBox error={q.error} />
      {iv && iv.job && iv.candidate && (
        <>
          <div className="tabs">{tabs.map(([k, l]) => <button key={k} className={'tab' + (tab === k ? ' active' : '')} onClick={() => setTab(k)}>{l}</button>)}</div>
          {tab === 'details' && <Details iv={iv} />}
          {tab === 'ats' && <AtsTab iv={iv} choice={choice} />}
          {tab === 'recording' && <RecordingTab iv={iv} choice={choice} />}
          {tab === 'live' && <Live iv={iv} choice={choice} />}
          {tab === 'rubric' && <RubricTab iv={iv} choice={choice} />}
          {tab === 'evaluation' && <Evaluation iv={iv} choice={choice} />}
        </>
      )}
    </>
  )
}
