import { useRef, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate } from 'react-router-dom'
import { api } from '../api/client'
import { Badge, Empty, ErrorBox, Modal, PageHead, fmt } from '../components/ui'

function JobModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState({ title: '', description: '', skills: '' })
  const m = useMutation({
    mutationFn: () => api.createJob({ title: f.title, description: f.description, skills: f.skills.split(',').map(s => s.trim()).filter(Boolean) }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['jobs'] }); onClose() },
  })
  return (
    <Modal title="New job" onClose={onClose}>
      <label className="f">Title</label><input value={f.title} onChange={e => setF({ ...f, title: e.target.value })} />
      <label className="f">Description / JD</label><textarea rows={6} value={f.description} onChange={e => setF({ ...f, description: e.target.value })} />
      <label className="f">Skills (comma separated)</label><input value={f.skills} onChange={e => setF({ ...f, skills: e.target.value })} />
      <ErrorBox error={m.error} />
      <button className="btn primary" style={{ marginTop: 14 }} onClick={() => m.mutate()} disabled={!f.title || m.isPending}>Create job</button>
    </Modal>
  )
}

function CandidateModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient()
  const [f, setF] = useState({ name: '', email: '', resume_text: '' })
  const file = useRef<HTMLInputElement>(null)
  const m = useMutation({
    mutationFn: () => {
      const up = file.current?.files?.[0]
      return up ? api.createCandidateFile(f.name, f.email, up) : api.createCandidate(f)
    },
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['candidates'] }); onClose() },
  })
  return (
    <Modal title="New candidate" onClose={onClose}>
      <label className="f">Name</label><input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} />
      <label className="f">Email</label><input value={f.email} onChange={e => setF({ ...f, email: e.target.value })} />
      <label className="f">Resume file (pdf / txt / md)</label><input type="file" ref={file} accept=".pdf,.txt,.md,.doc,.docx" />
      <label className="f">…or paste resume text</label><textarea rows={8} value={f.resume_text} onChange={e => setF({ ...f, resume_text: e.target.value })} />
      <ErrorBox error={m.error} />
      <button className="btn primary" style={{ marginTop: 14 }} onClick={() => m.mutate()} disabled={!f.name || m.isPending}>Create candidate</button>
    </Modal>
  )
}

function InterviewModal({ onClose }: { onClose: () => void }) {
  const qc = useQueryClient(); const nav = useNavigate()
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: api.jobs })
  const cands = useQuery({ queryKey: ['candidates'], queryFn: api.candidates })
  const [job, setJob] = useState(''); const [cand, setCand] = useState('')
  const m = useMutation({
    mutationFn: () => api.createInterview({ job_id: job || jobs.data![0].id, candidate_id: cand || cands.data![0].id }),
    onSuccess: i => { qc.invalidateQueries({ queryKey: ['interviews'] }); nav(`/interviews/${i.id}`) },
  })
  return (
    <Modal title="Create interview" onClose={onClose}>
      <label className="f">Job</label><select value={job} onChange={e => setJob(e.target.value)}>{jobs.data?.map(j => <option key={j.id} value={j.id}>{j.title}</option>)}</select>
      <label className="f">Candidate</label><select value={cand} onChange={e => setCand(e.target.value)}>{cands.data?.map(c => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
      <ErrorBox error={m.error || jobs.error || cands.error} />
      <button className="btn primary" style={{ marginTop: 14 }} onClick={() => m.mutate()} disabled={!jobs.data?.length || !cands.data?.length || m.isPending}>Create</button>
    </Modal>
  )
}

export default function Interviews() {
  const [modal, setModal] = useState<'job' | 'cand' | 'int' | null>(null)
  const jobs = useQuery({ queryKey: ['jobs'], queryFn: api.jobs })
  const cands = useQuery({ queryKey: ['candidates'], queryFn: api.candidates })
  const ints = useQuery({ queryKey: ['interviews'], queryFn: api.interviews })
  const jn = (id: string) => jobs.data?.find(j => j.id === id)?.title ?? id.slice(0, 8)
  const cn = (id: string) => cands.data?.find(c => c.id === id)?.name ?? id.slice(0, 8)
  return (
    <>
      <PageHead title="Interviews" sub="Jobs, candidates and interview workspaces">
        <button className="btn" onClick={() => setModal('job')}>+ Job</button>
        <button className="btn" onClick={() => setModal('cand')}>+ Candidate</button>
        <button className="btn primary" onClick={() => setModal('int')}>+ Interview</button>
      </PageHead>
      <ErrorBox error={ints.error || jobs.error || cands.error} />
      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Interviews</h3>
        {ints.data?.length === 0 ? <Empty>No interviews yet. Create a job and a candidate first.</Empty> : (
          <table><thead><tr><th>Candidate</th><th>Job</th><th>Status</th><th>Created</th><th /></tr></thead><tbody>
            {ints.data?.map(i => <tr key={i.id}><td>{cn(i.candidate_id)}</td><td>{jn(i.job_id)}</td><td><Badge s={i.status} /></td><td>{fmt(i.created_at)}</td><td><Link to={`/interviews/${i.id}`}>Open</Link></td></tr>)}
          </tbody></table>
        )}
      </div>
      <div className="grid g2">
        <div className="card"><h3>Jobs</h3>
          {jobs.data?.length === 0 && <Empty>No jobs.</Empty>}
          {jobs.data?.map(j => <div key={j.id} style={{ padding: '8px 0', borderBottom: '1px solid #f0f3f1' }}><b>{j.title}</b><div className="row" style={{ marginTop: 4 }}>{j.skills.map(s => <span className="badge" key={s}>{s}</span>)}</div></div>)}
        </div>
        <div className="card"><h3>Candidates</h3>
          {cands.data?.length === 0 && <Empty>No candidates.</Empty>}
          {cands.data?.map(c => <div key={c.id} style={{ padding: '8px 0', borderBottom: '1px solid #f0f3f1' }}><b>{c.name}</b> <span className="muted small">{c.email}</span><div className="muted small">{c.resume_text ? `${c.resume_text.length} chars of resume` : 'No resume'}</div></div>)}
        </div>
      </div>
      {modal === 'job' && <JobModal onClose={() => setModal(null)} />}
      {modal === 'cand' && <CandidateModal onClose={() => setModal(null)} />}
      {modal === 'int' && <InterviewModal onClose={() => setModal(null)} />}
    </>
  )
}
