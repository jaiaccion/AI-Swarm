import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api } from '../api/client'
import { ErrorBox, Modal } from './ui'

export function ModelOptions({ value, onPick }: { value: string | null; onPick: (id: string) => void }) {
  const ms = useQuery({ queryKey: ['models'], queryFn: api.models })
  return (
    <div className="grid g2">
      {(ms.data || []).map(m => (
        <label key={m.id} className="card" style={{ padding: 12, cursor: m.configured ? 'pointer' : 'not-allowed', opacity: m.configured ? 1 : 0.55, outline: value === m.id ? '2px solid #4a8f2a' : undefined }}>
          <div className="row">
            <input type="radio" style={{ width: 'auto', margin: 0 }} name="active_model" checked={value === m.id} disabled={!m.configured} onChange={() => onPick(m.id)} />
            <b>{m.label}</b><span className="spacer" />
            <span className={'badge ' + (m.configured ? 'ok' : 'not_configured')}>{m.configured ? 'ready' : 'not configured'}</span>
          </div>
          <div className="muted small">{m.provider} / {m.model}</div>
        </label>
      ))}
    </div>
  )
}

export function useSetModel() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: (id: string) => api.putSettings({ active_model: id }), onSuccess: () => qc.invalidateQueries({ queryKey: ['settings'] }) })
}

/** Blocks the app with a chooser until a global model is selected. */
export default function ModelGate() {
  const st = useQuery({ queryKey: ['settings'], queryFn: api.settings })
  const set = useSetModel()
  if (!st.data || st.data.active_model) return null
  return (
    <Modal title="Choose the model for all agents" onClose={() => { /* required choice */ }} wide>
      <p className="muted">Every agent and swarm uses one global model. You can change it later in Settings.</p>
      <ErrorBox error={set.error} />
      <ModelOptions value={null} onPick={id => set.mutate(id)} />
    </Modal>
  )
}
