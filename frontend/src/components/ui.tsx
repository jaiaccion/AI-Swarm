import { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api } from '../api/client'

export const Badge = ({ s }: { s?: string | null }) => s ? <span className={`badge ${s}`}>{String(s).replace(/_/g, ' ')}</span> : null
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

/** Global model (chosen in Settings). Shape kept: {provider, model, ready} */
export function useModelChoice() {
  const st = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const ms = useQuery({ queryKey: ['models'], queryFn: api.models })
  const id = st.data?.active_model ?? null
  const opt = (ms.data || []).find(m => m.id === id)
  return { el: null as ReactNode, id, label: opt?.label ?? id ?? '', provider: opt?.provider ?? '', model: opt?.model ?? '', ready: !!id && !!opt?.configured, set: (_v: string) => {} }
}
export function ModelPicker({ choice }: { choice: ReturnType<typeof useModelChoice> }) {
  return (
    <div className="muted small" style={{ minWidth: 160 }}>
      Model: <b>{choice.label || 'not selected'}</b> · <Link to="/settings">change in Settings</Link>
    </div>
  )
}
