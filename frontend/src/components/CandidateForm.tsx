import { useRef, useState } from 'react'
import { ErrorBox } from './ui'

export interface CandidateValues { name: string; email: string; job_title: string; job_description: string; skills: string; resume_text: string }
export const emptyCandidate: CandidateValues = { name: '', email: '', job_title: '', job_description: '', skills: '', resume_text: '' }

/** Shared by "+ Candidate" and the interview edit panel. Calls onSubmit with ready-to-send multipart FormData. */
export default function CandidateForm({ initial = emptyCandidate, submitLabel, pending, error, onSubmit, jdFilename }: {
  initial?: CandidateValues; submitLabel: string; pending: boolean; error: unknown; jdFilename?: string; onSubmit: (f: FormData) => void
}) {
  const [v, setV] = useState(initial)
  const jd = useRef<HTMLInputElement>(null); const cv = useRef<HTMLInputElement>(null)
  const set = (k: keyof CandidateValues) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  const submit = () => {
    const f = new FormData()
    ;(Object.keys(v) as (keyof CandidateValues)[]).forEach(k => f.append(k, v[k]))
    const j = jd.current?.files?.[0]; const r = cv.current?.files?.[0]
    if (j) f.append('jd_file', j)
    if (r) f.append('resume', r)
    onSubmit(f)
  }
  const jdFile = !!jd.current?.files?.length
  return (
    <>
      <div className="grid g2" style={{ gap: 12 }}>
        <div><label className="f">Candidate name *</label><input value={v.name} onChange={set('name')} /></div>
        <div><label className="f">Email</label><input value={v.email} onChange={set('email')} /></div>
      </div>
      <label className="f">Job title *</label><input value={v.job_title} onChange={set('job_title')} />
      <label className="f">Job description * (paste text or upload a file)</label>
      <textarea rows={7} value={v.job_description} onChange={set('job_description')} placeholder="Paste the job description here…" />
      <div className="row" style={{ marginTop: 6 }}>
        <input type="file" ref={jd} accept=".pdf,.docx,.txt,.md" style={{ width: 'auto' }} />
        <span className="muted small">{jdFilename ? `Last uploaded: ${jdFilename}. ` : ''}An uploaded file replaces the pasted text{jdFile ? '' : ' (.pdf, .docx, .txt, .md)'}.</span>
      </div>
      <label className="f">Required skills (optional, comma separated; blank = auto-detect from the JD)</label>
      <input value={v.skills} onChange={set('skills')} placeholder="Python, SQL, System design" />
      <label className="f">Resume (paste text or upload .pdf / .docx / .txt)</label>
      <textarea rows={6} value={v.resume_text} onChange={set('resume_text')} placeholder="Paste the resume text…" />
      <div style={{ marginTop: 6 }}><input type="file" ref={cv} accept=".pdf,.docx,.txt,.md" style={{ width: 'auto' }} /></div>
      <ErrorBox error={error} />
      <button className="btn primary" style={{ marginTop: 14 }} disabled={pending || !v.name.trim() || !v.job_title.trim() || (!v.job_description.trim() && !jdFile)} onClick={submit}>
        {pending ? 'Saving…' : submitLabel}
      </button>
    </>
  )
}
