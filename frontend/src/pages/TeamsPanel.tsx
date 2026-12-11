import { FormEvent, useEffect, useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, getToken, setToken } from '../api/client'
import type { TeamsStatus } from '../api/client'
import { ErrorBox } from '../components/ui'
import CopilotCompact from './CopilotCompact'
import { getJoinUrl, getMeetingIid, getTeamsContext, setMeetingIid } from '../lib/teams'
import type { TeamsCtx } from '../lib/teams'

function LoginForm({ onDone }: { onDone: () => void }) {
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

function Session({ ctx }: { ctx: TeamsCtx }) {
  const qc = useQueryClient()
  const [iid, setIid] = useState<string | null>(() => getMeetingIid(ctx.meetingId))
  const [joinUrl, setJoinUrl] = useState('')
  const [active, setActive] = useState(false)
  const [status, setStatus] = useState<TeamsStatus | null>(null)
  const [err, setErr] = useState<unknown>()
  const ivs = useQuery({ queryKey: ['interviews'], queryFn: api.interviews })
  const pick = (v: string | null) => { setIid(v); setMeetingIid(ctx.meetingId, v) }
  const quick = useMutation({ mutationFn: () => api.intake(quickForm()), onSuccess: i => { qc.invalidateQueries({ queryKey: ['interviews'] }); pick(i.id) }, onError: setErr })
  useEffect(() => { getJoinUrl().then(u => u && setJoinUrl(u)) }, [])

  // poll status while active; also pick up an already running call after reload
  useEffect(() => {
    if (!iid) return
    let stop = false
    const tick = async () => {
      try {
        const s = await api.teamsStatus(iid)
        if (stop) return
        setStatus(s); setActive(s.state === 'establishing' || s.state === 'established')
      } catch { /* not joined / not configured */ }
    }
    tick()
    const t = setInterval(tick, 3000)
    return () => { stop = true; clearInterval(t) }
  }, [iid])

  const start = useMutation({
    mutationFn: () => api.teamsJoin(iid!, { join_url: joinUrl.trim(), interviewer_aad_id: ctx.userAadId }),
    onSuccess: () => { setErr(undefined); setActive(true); setStatus({ state: 'establishing' }) }, onError: setErr,
  })
  const stop = useMutation({ mutationFn: () => api.teamsLeave(iid!), onSuccess: () => { setActive(false); setStatus(null) }, onError: setErr })

  if (!iid) {
    const list = ivs.data ?? []
    return (
      <div className="cc-wrap">
        <b>Link this meeting to a session</b>
        <button className="btn lime" disabled={quick.isPending} onClick={() => quick.mutate()}>{quick.isPending ? 'Starting…' : 'Quick session'}</button>
        <label className="f small muted">or an existing interview</label>
        <select value="" onChange={e => e.target.value && pick(e.target.value)}>
          <option value="">Select…</option>
          {list.map(i => <option key={i.id} value={i.id}>{i.candidate?.name ?? i.id.slice(0, 8)}{i.job?.title ? ` - ${i.job.title}` : ''}</option>)}
        </select>
        <ErrorBox error={err} />
      </div>
    )
  }
  const est = status?.state === 'established'
  const badge = !active ? null : !est ? 'Waiting for bot…' : status?.recording ? 'Recording' : 'Joined, not recording yet'
  return (
    <div>
      <div className="cc-wrap" style={{ paddingBottom: 0 }}>
        <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
          {!active
            ? <button className="btn small primary" disabled={start.isPending || !joinUrl.trim()} onClick={() => start.mutate()}>{start.isPending ? 'Starting…' : 'Start AI Copilot'}</button>
            : <button className="btn small" disabled={stop.isPending} onClick={() => stop.mutate()}>Stop</button>}
          {badge && <span className={`small ${status?.recording ? '' : 'muted'}`}>{badge}</span>}
          <span className="spacer" />
          <button className="btn small" onClick={() => pick(null)} title="Link a different interview">Change</button>
        </div>
        {!active && !joinUrl && <input placeholder="Paste the meeting link" value={joinUrl} onChange={e => setJoinUrl(e.target.value)} />}
        {!active && <div className="small muted" style={{ marginTop: 6 }}>No Teams bot set up? <a href={`${window.location.origin}/interviews/${iid}?tab=live`} target="_blank" rel="noreferrer">Open capture in your browser ↗</a>, click <b>Start listening</b> and share the Teams tab/screen with audio. Transcript and suggestions appear here.</div>}
        {status?.error && <div className="err small">{status.error}</div>}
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
