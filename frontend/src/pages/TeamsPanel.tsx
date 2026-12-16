import { FormEvent, useEffect, useRef, useState } from 'react'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api, getToken, setToken } from '../api/client'
import { ErrorBox } from '../components/ui'
import CopilotCompact from './CopilotCompact'
import { getMeetingIid, getTeamsContext, openExternal, setMeetingIid } from '../lib/teams'
import type { TeamsCtx } from '../lib/teams'

export function LoginForm({ onDone }: { onDone: () => void }) {
  const [u, setU] = useState(''); const [p, setP] = useState('')
  const [err, setErr] = useState<unknown>(); const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(undefined)
    try { const r = await api.login(u, p); setToken(r.access_token); onDone() } catch (x) { setErr(x) } finally { setBusy(false) }
  }
  return (
    <form className="cc-wrap" onSubmit={submit}>
      <b>Sign in to AI Copilot</b>
      <ErrorBox error={err} />
      <input placeholder="Username" value={u} onChange={e => setU(e.target.value)} autoFocus />
      <input type="password" placeholder="Password" value={p} onChange={e => setP(e.target.value)} />
      <button className="btn primary" disabled={busy || !u}>{busy ? 'Signing in…' : 'Sign in'}</button>
    </form>
  )
}

function quickForm() {
  const f = new FormData()
  const when = new Date().toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
  f.append('name', `Quick session ${when}`)
  f.append('job_title', 'General interview')
  f.append('job_description', 'Quick AI Copilot session started without candidate details. General interview: assess the candidate on the topics the interviewer asks about. Add the real job description and resume in the Details tab for sharper suggestions and evaluation.')
  return f
}

/** Plan A1: no bot. Opening the panel quick-starts a session for this meeting. "Start listening" opens /capture/<iid>
 *  in the system browser (Teams blocks system-audio capture in tabs); this panel only observes and shows live output. */
function Session({ ctx }: { ctx: TeamsCtx }) {
  const qc = useQueryClient()
  const [iid, setIid] = useState<string | null>(() => getMeetingIid(ctx.meetingId))
  const [err, setErr] = useState<unknown>()
  const pick = (v: string | null) => { setIid(v); setMeetingIid(ctx.meetingId, v) }
  const quick = useMutation({ mutationFn: () => api.intake(quickForm()), onSuccess: i => { qc.invalidateQueries({ queryKey: ['interviews'] }); pick(i.id) }, onError: setErr })
  const asked = useRef(false)
  useEffect(() => { if (!iid && !asked.current) { asked.current = true; quick.mutate() } }, [iid]) // eslint-disable-line

  if (!iid) return (
    <div className="cc-wrap">
      <span className="muted small">{quick.isPending ? 'Starting session…' : 'No session'}</span>
      {quick.isError && <button className="btn small primary" onClick={() => quick.mutate()}>Retry</button>}
      <ErrorBox error={err} />
    </div>
  )
  const captureUrl = `${window.location.origin}/capture/${iid}`
  return (
    <div>
      <div className="cc-wrap" style={{ paddingBottom: 0 }}>
        <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
          <button className="btn small primary" onClick={() => openExternal(captureUrl)}>Start listening ↗</button>
          <span className="spacer" />
          <button className="btn small" disabled={quick.isPending} onClick={() => { asked.current = true; quick.mutate() }} title="Start a fresh session for this meeting">New session</button>
        </div>
        <div className="small muted" style={{ marginTop: 6 }}>Opens a browser window: share the Teams window/screen with <b>Share system audio</b> ticked. Minimise it; answers appear here.</div>
        <ErrorBox error={err} />
      </div>
      <CopilotCompact id={iid} mode="bot" />
    </div>
  )
}

export default function TeamsPanel() {
  const [ctx, setCtx] = useState<TeamsCtx | null>(null)
  const [err, setErr] = useState('')
  const [authed, setAuthed] = useState(!!getToken())
  const started = useRef(false)
  useEffect(() => {
    if (started.current) return; started.current = true
    getTeamsContext().then(setCtx).catch(e => setErr(e.message))
  }, [])
  // an expired token makes API calls 401; client clears it, so re-check periodically
  useEffect(() => { const t = setInterval(() => setAuthed(!!getToken()), 2000); return () => clearInterval(t) }, [])
  if (err) return <div className="cc-wrap"><div className="err small">{err}</div></div>
  if (!ctx) return <div className="cc-wrap muted small">Loading…</div>
  if (!authed) return <LoginForm onDone={() => setAuthed(true)} />
  return <Session ctx={ctx} />
}
