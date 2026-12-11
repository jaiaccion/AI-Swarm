import { useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, openWs } from '../api/client'
import { useLiveCapture } from '../components/useLiveCapture'
import { ListenButton, SuggestionCard } from './InterviewDetail'
import type { LiveItemX } from './InterviewDetail'
import { ErrorBox, Loading, useModelChoice } from '../components/ui'

/** Compact "Copilot only" view for a small window next to Teams/Zoom. No sidebar. Polls the interview every 3 s, so it also
 *  works as a pure observer while capture runs in another window (see useLiveCapture's cross-window lock). */
export default function CopilotCompact({ id, mode = 'browser' }: { id: string; mode?: 'browser' | 'bot' }) {
  const qc = useQueryClient()
  const choice = useModelChoice()
  const [auto, setAuto] = useState(true)
  const q = useQuery({ queryKey: ['interview', id], queryFn: () => api.interview(id), refetchInterval: 3000 })
  const cap = useLiveCapture(id, { auto })
  const { wsErr, thinking, elsewhere } = cap
  const suggest = useMutation({ mutationFn: () => api.suggest(id, { provider: choice.provider, model: choice.model }), onSuccess: () => qc.invalidateQueries({ queryKey: ['interview', id] }) })
  const bot = mode === 'bot'
  // bot mode: listen-only socket; audio comes from the Teams bot, this window never captures
  useEffect(() => {
    if (!bot) return
    let ws: WebSocket | null = null, stopped = false, timer: any, tries = 0
    const connect = () => {
      if (stopped) return
      ws = openWs(`/ws/interview/${id}/audio`)
      ws.onopen = () => { tries = 0; ws?.send(JSON.stringify({ type: 'subscribe' })) }
      ws.onmessage = () => qc.invalidateQueries({ queryKey: ['interview', id] })
      ws.onclose = () => { if (!stopped) timer = setTimeout(connect, Math.min(1000 * 2 ** tries++, 15000)) }
      ws.onerror = () => ws?.close()
    }
    connect()
    return () => { stopped = true; clearTimeout(timer); ws?.close() }
  }, [bot, id]) // eslint-disable-line
  const chat = useRef<HTMLDivElement>(null)
  const iv = q.data
  const segs = iv?.segments ?? []
  useEffect(() => { chat.current?.scrollTo({ top: chat.current.scrollHeight }) }, [segs.length, segs[segs.length - 1]?.text])
  if (q.isLoading) return <Loading />
  if (!iv) return <div className="cc-wrap"><ErrorBox error={q.error} /></div>

  const secs = (t: string) => { const [m, x] = (t || '0:0').split(':'); return (+m || 0) * 60 + (+x || 0) }
  const turns: { speaker: string; text: string; last: number }[] = []
  for (const s of segs) {
    const t = turns[turns.length - 1], at = secs(s.time)
    if (t && t.speaker === s.speaker && at - t.last <= 3) { t.text += ' ' + s.text; t.last = at } else turns.push({ speaker: s.speaker, text: s.text, last: at })
  }
  const items = (((iv.copilot?.sets ?? []).slice(-1)[0]?.items ?? []) as LiveItemX[]).filter(x => x.status !== 'stale').slice(0, 3)
  return (
    <div className="cc-wrap">
      <div className="row" style={{ gap: 8 }}>
        <b className="cc-title">{iv.candidate?.name ?? 'Candidate'}</b><span className="spacer" />
        <span className="muted small">{iv.copilot?.level ?? iv.ats?.detected_level ?? ''}</span>
      </div>
      {!bot && elsewhere && <div className="warn-box small">Capturing in another window; this one only observes.</div>}
      {!bot && <div className="cc-capture"><ListenButton cap={cap} small /></div>}
      {!bot && cap.notice && <div className="warn-box small">{cap.notice}</div>}
      {wsErr && <div className="err small">{wsErr}</div>}
      <div className="row" style={{ gap: 6 }}>
        <button className="btn small primary" disabled={!choice.ready || suggest.isPending || thinking} onClick={() => suggest.mutate()}>{suggest.isPending || thinking ? 'Thinking…' : 'Refresh'}</button>
      </div>
      <label className="row small muted" style={{ gap: 6 }}><input type="checkbox" style={{ width: 'auto' }} checked={auto} onChange={e => setAuto(e.target.checked)} />Auto-suggest (only when capturing here)</label>
      <ErrorBox error={suggest.error} />
      <div className="cc-cards">
        {items.length === 0 && <div className="empty small">No suggestions yet.</div>}
        {items.map((it, i) => <SuggestionCard key={it.id ?? i} it={it} compact />)}
      </div>
      <div className="muted small" style={{ marginTop: 4 }}>Last turns</div>
      <div className="cc-chat" ref={chat}>
        {turns.length === 0 && <div className="muted small">No transcript yet.</div>}
        {turns.slice(-4).map((t, k) => <div key={k} className={`bubble ${t.speaker} small`} style={{ maxWidth: '94%' }}>{t.text.length > 280 ? '…' + t.text.slice(-280) : t.text}</div>)}
      </div>
    </div>
  )
}
