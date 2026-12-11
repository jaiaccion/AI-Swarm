import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import CandidateForm from '../components/CandidateForm'
import { Badge, Empty, ErrorBox, Modal, PageHead, fmt } from '../components/ui'

function NewCandidate({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient(); const nav = useNavigate()
  const m = useMutation({ mutationFn: (f: FormData) => api.intake(f), onSuccess: i => { qc.invalidateQueries({ queryKey: ['interviews'] }); nav(`/interviews/${i.id}`) } })
  return (
    <Modal title="New candidate" onClose={onClose} wide>
      <p className="muted" style={{ marginTop: 0 }}>Creates the candidate, the job (reused when the same title and description already exist) and a scheduled interview.</p>
      <CandidateForm submitLabel="Create candidate" pending={m.isPending} error={m.error} onSubmit={f => m.mutate(f)} />
    </Modal>
  )
}

function QuickCopilot() {
  const qc = useQueryClient(); const nav = useNavigate()
  const m = useMutation({
    mutationFn: () => {
      const f = new FormData()
      const when = new Date().toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' })
      f.append('name', `Quick session ${when}`)
      f.append('job_title', 'General interview')
      f.append('job_description', 'Quick AI Copilot session started without candidate details. General interview: assess the candidate on the topics the interviewer asks about. Add the real job description and resume in the Details tab for sharper suggestions and evaluation.')
      return api.intake(f)
    },
    onSuccess: i => { qc.invalidateQueries({ queryKey: ['interviews'] }); nav(`/interviews/${i.id}?tab=live`) },
  })
  return <>
    <button className="btn lime" title="Start a live session now; add candidate details later if you want" onClick={() => m.mutate()} disabled={m.isPending}>{m.isPending ? 'Starting…' : 'AI Copilot'}</button>
    {m.error && <ErrorBox error={m.error} />}
  </>
}

export default function Interviews() {
  const [modal, setModal] = useState(false)
  const ints = useQuery({ queryKey: ['interviews'], queryFn: api.interviews, refetchInterval: 10000 })
  const acc = useQuery({ queryKey: ['accuracy'], queryFn: api.accuracy })
  const a = acc.data
  return (
    <>
      <PageHead title="Interviews" sub="Candidates, jobs and interview workspaces">
        <QuickCopilot />
        <button className="btn primary" onClick={() => setModal(true)}>+ Candidate</button>
      </PageHead>
      <ErrorBox error={ints.error} />
      <div className="grid g4" style={{ marginBottom: 16 }}>
        <div className="card stat"><span className="l">Interviews</span><span className="v">{ints.data?.length ?? '—'}</span></div>
        <div className="card stat"><span className="l">AI vs human agreement</span><span className="v">{a?.avg_agreement_pct != null ? `${a.avg_agreement_pct}%` : '—'}</span></div>
        <div className="card stat"><span className="l">Interviews compared</span><span className="v">{a?.interviews ?? 0}</span></div>
        <div className="card stat"><span className="l">Disagreements (≥2 pts)</span><span className="v">{a?.disagreements ?? 0}</span></div>
      </div>
      <div className="card">
        <h3>Candidates</h3>
        {ints.data?.length === 0 ? <Empty>No candidates yet. Click “+ Candidate” to add one with a job description.</Empty> : (
          <table><thead><tr><th>Candidate</th><th>Job</th><th>ATS score</th><th>Status</th><th>Created</th><th /></tr></thead><tbody>
            {ints.data?.map(i => <tr key={i.id}><td><b>{i.candidate?.name}</b><div className="muted small">{i.candidate?.email}</div></td><td>{i.job?.title}</td><td>{i.ats ? <><b>{i.ats.ats_score}</b><span className="muted small"> /100{i.ats.detected_level ? ` · ${i.ats.detected_level}` : ''}</span></> : <span className="muted small">not analyzed</span>}</td><td><Badge s={i.status} /></td><td>{fmt(i.created_at)}</td><td><Link to={`/interviews/${i.id}`}>Open</Link></td></tr>)}
          </tbody></table>
        )}
      </div>
      {modal && <NewCandidate onClose={() => setModal(false)} />}
    </>
  )
}
