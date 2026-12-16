import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { getToken } from '../api/client'
import { useLiveCapture } from '../components/useLiveCapture'
import { ListenButton } from './InterviewDetail'
import { LoginForm } from './TeamsPanel'

/** Recorder window opened from the Teams panel (plan A1). Captures mic (interviewer) + shared system audio (candidate);
 *  results are shown in the Teams panel, not here. */
function Recorder({ id }: { id: string }) {
  const cap = useLiveCapture(id, { auto: true })
  return (
    <div className="cc-wrap">
      <b>AI Copilot recorder</b>
      <div className="small muted">Click Start, choose the <b>Teams window or entire screen</b> and tick <b>Share system audio</b>. Then minimise this window; answers appear in the Teams panel. Keep it open until the interview ends.</div>
      <ListenButton cap={cap} />
      {cap.mode && <div className="small">{cap.mode === 'dual' ? 'Recording: microphone = interviewer, call audio = candidate' : 'Recording microphone only (no call audio shared)'}</div>}
      {cap.notice && <div className="warn-box small">{cap.notice}</div>}
      {cap.wsErr && <div className="err small">{cap.wsErr}</div>}
    </div>
  )
}

export default function CapturePage() {
  const { id = '' } = useParams()
  const [authed, setAuthed] = useState(!!getToken())
  return authed ? <Recorder id={id} /> : <LoginForm onDone={() => setAuthed(true)} />
}
