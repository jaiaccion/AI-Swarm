import { ReactNode, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

export const Badge = ({ s }: { s: string }) => <span className={`badge ${s}`}>{s.replace(/_/g, ' ')}</span>
export const ErrorBox = ({ error }: { error: unknown }) =>
  error ? <div className="err">{(error as Error).message || String(error)}</div> : null
export const Empty = ({ children }: { children: ReactNode }) => <div className="empty">{children}</div>
export const Loading = () => <div className="empty">Loading…</div>

export function PageHead({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) {
  return <div className="page-head"><div><h1>{title}</h1>{sub && <p>{sub}</p>}</div><div className="row">{children}</div></div>
}
export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  return (
    <div className="modal-bg" onMouseDown={e => e.target === e.currentTarget && onClose()}>
      <div className={'modal' + (wide ? ' wide' : '')}>
        <div className="row"><h2>{title}</h2><span className="spacer" /><button className="btn ghost small" onClick={onClose}>Close</button></div>
        {children}
      </div>
    </div>
  )
}
export const Json = ({ v }: { v: any }) =>
  v === null || v === undefined ? <span className="muted small">—</span> : <pre className="json">{typeof v === 'string' ? v : JSON.stringify(v, null, 2)}</pre>

export function fmt(d?: string | null) { return d ? new Date(d).toLocaleString() : '—' }
export const num = (n?: number) => (n ?? 0).toLocaleString()

export function parseJson(text: string): { ok: true; v: any } | { ok: false; error: string } {
  try { return { ok: true, v: text.trim() ? JSON.parse(text) : {} } } catch (e) { return { ok: false, error: 'Invalid JSON: ' + (e as Error).message } }
}

/** Provider/model chooser; unconfigured models are disabled. value = "provider::model" */
export function useModelChoice() {
  const q = useQuery({ queryKey: ['models'], queryFn: api.models })
  const [val, setVal] = useState('')
  const models = q.data || []
  const first = models.find(m => m.configured)
  const cur = val || (first ? `${first.provider}::${first.model}` : '')
  const [provider, model] = cur.split('::')
  const el = (
    <select value={cur} onChange={e => setVal(e.target.value)}>
      {models.length === 0 && <option value="">No models available</option>}
      {models.map(m => (
        <option key={m.provider + m.model} value={`${m.provider}::${m.model}`} disabled={!m.configured}>
          {m.provider} / {m.model}{m.configured ? '' : ' — add key in .env'}
        </option>
      ))}
    </select>
  )
  return { el, provider: provider || '', model: model || '', ready: !!cur, set: setVal }
}
export function ModelPicker({ choice }: { choice: ReturnType<typeof useModelChoice> }) {
  return <div style={{ minWidth: 230 }}>{choice.el}</div>
}
