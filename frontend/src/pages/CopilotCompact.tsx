import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { useLiveCapture } from '../components/useLiveCapture'
import { DiffBadge } from './InterviewDetail'
import { ErrorBox, Loading, ModelPicker, useModelChoice } from '../components/ui'

/** Compact "Copilot only" view for a small window next to Teams/Zoom. No sidebar. Polls the interview every 3 s, so it also
 *  works as a pure observer while capture runs in another window (see useLiveCapture's cross-window lock). */
export default function CopilotCompact({ id }: { id: string }) {
  const qc = useQueryClient()
  const choice = useModelChoice()
  const [auto, setAuto] = useState(true)
  const q = useQuery({ queryKey: ['interview', id], queryFn: () => api.interview(id), refetchInterval: 3000 })
  const { on, wsErr, thinking, elsewhere, startMic, shareCall, stopKind } = useLiveCapture(id, { provider: choice.provider, model: choice.model, auto })
  const suggest = useMutation({ mutationFn: () => api.suggest(id, { provider: choice.provider, model: choice.model }), onSuccess: () => qc.invalidateQueries({ queryKey: ['interview', id] }) })
  const chat = useRef<HTMLDivElement>(null)
  const iv = q.data
  const segs = iv?.segments ?? []
  useEffect(() => { chat.current?.scrollTo({ top: chat.current.scrollHeight }) }, [segs.length, segs[segs.length - 1]?.text])
  if (q.isLoading) return <Loading />
  if (!iv) return <div className="cc-wrap"><ErrorBox error={q.error} /></div>

  const turns: { speaker: string; text: string }[] = []
  for (const s of segs) {
    const t = turns[turns.length - 1]
    if (t && t.speaker === s.speaker) t.text += ' ' + s.text; else turns.push({ speaker: s.speaker, text: s.text })
  }
  const items = (iv.copilot?.sets ?? []).slice(-1)[0]?.items?.slice(0, 3) ?? []
  const dual = on.mic || on.call
  const chip = (v: boolean, label: string) => <span className={'badge ' + (v ? 'completed' : 'skipped')}>{label}{v ? ' on' : ''}</span>
  return (
    <div className="cc-wrap">
      <div className="row" style={{ gap: 8 }}>
        <b className="cc-title">{iv.candidate?.name ?? 'Candidate'}</b><span className="spacer" />
        <span className="muted small">{iv.copilot?.level ?? iv.ats?.detected_level ?? ''}</span>
      </div>
      {elsewhere && <div className="warn-box small">Capturing in another window; this one only observes.</div>}
      <div className="cc-capture">
        <div className="row" style={{ gap: 6 }}>
          <button className={'btn small ' + (on.mic ? 'danger' : 'primary')} disabled={on.single || elsewhere} onClick={() => (on.mic ? stopKind('mic') : startMic('mic'))}>{on.mic ? 'Stop mic' : 'Mic'}</button>
          <button className={'btn small ' + (on.call ? 'danger' : 'primary')} disabled={on.single || elsewhere} onClick={() => (on.call ? stopKind('call') : shareCall())}>{on.call ? 'Stop call' : 'Call audio'}</button>
          <button className={'btn small ' + (on.single ? 'danger' : '')} disabled={dual || elsewhere} onClick={() => (on.single ? stopKind('single') : startMic('single'))}>{on.single ? 'Stop' : 'Single mic'}</button>
        </div>
        <div className="row" style={{ gap: 6 }}>{chip(on.mic, 'mic')}{chip(on.call, 'call')}{chip(on.single, 'single')}</div>
      </div>
      {wsErr && <div className="err small">{wsErr}</div>}
      <div className="row" style={{ gap: 6 }}>
        <ModelPicker choice={choice} />
        <button className="btn small primary" disabled={!choice.ready || suggest.isPending || thinking} onClick={() => suggest.mutate()}>{suggest.isPending || thinking ? 'Thinking…' : 'Refresh'}</button>
      </div>
      <label className="row small muted" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={auto} onChange={e => setAuto(e.target.checked)} />Auto-suggest (only when capturing here)</label>
      <ErrorBox error={suggest.error} />
      <div className="cc-cards">
        {items.length === 0 && <div className="empty small">No suggestions yet.</div>}
        {items.map((it, i) => (
          <div key={i} className="cc-card">
            <div style={{ fontWeight: 600 }}>{it.question}</div>
            <div className="row" style={{ gap: 6, margin: '4px 0' }}><DiffBadge d={it.difficulty} />{it.competency && <span className="muted small">{it.competency}</span>}</div>
            {it.sample_answer && <details><summary className="small">Expected answer</summary><div className="small" style={{ whiteSpace: 'pre-wrap', marginTop: 4 }}>{it.sample_answer}</div></details>}
          </div>
        ))}
      </div>
      <div className="muted small" style={{ marginTop: 4 }}>Last turns</div>
      <div className="cc-chat" ref={chat}>
        {turns.length === 0 && <div className="muted small">No transcript yet.</div>}
        {turns.slice(-4).map((t, k) => <div key={k} className={`bubble ${t.speaker} small`} style={{ maxWidth: '94%' }}>{t.text.length > 280 ? '…' + t.text.slice(-280) : t.text}</div>)}
      </div>
    </div>
  )
}
