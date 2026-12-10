import { FormEvent, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, setToken } from '../api/client'
import { ErrorBox } from '../components/ui'

export default function Login() {
  const nav = useNavigate()
  const [u, setU] = useState('admin'); const [p, setP] = useState('pass@123')
  const [err, setErr] = useState<unknown>(); const [busy, setBusy] = useState(false)
  const submit = async (e: FormEvent) => {
    e.preventDefault(); setBusy(true); setErr(undefined)
    try { const r = await api.login(u, p); setToken(r.access_token); nav('/') } catch (x) { setErr(x) } finally { setBusy(false) }
  }
  return (
    <div className="login-wrap">
      <form className="login-card" onSubmit={submit}>
        <h1 style={{ fontSize: 28 }}>Swarm Platform</h1>
        <p className="muted">Sign in to continue</p>
        <ErrorBox error={err} />
        <label className="f">Username</label><input value={u} onChange={e => setU(e.target.value)} autoFocus />
        <label className="f">Password</label><input type="password" value={p} onChange={e => setP(e.target.value)} />
        <button className="btn primary" style={{ width: '100%', marginTop: 20 }} disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </div>
  )
}
