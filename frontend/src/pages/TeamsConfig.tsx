import { useEffect, useState } from 'react'
import { pages } from '@microsoft/teams-js'
import { initTeams, isMock } from '../lib/teams'

export default function TeamsConfig() {
  const [err, setErr] = useState('')
  useEffect(() => {
    if (isMock()) return
    initTeams().then(() => {
      pages.config.registerOnSaveHandler(h => {
        pages.config.setConfig({ contentUrl: `${location.origin}/teams/panel`, entityId: 'copilot', suggestedDisplayName: 'AI Copilot' })
          .then(() => h.notifySuccess()).catch(e => h.notifyFailure(String(e)))
      })
      pages.config.setValidityState(true)
    }).catch(e => setErr(e.message))
  }, [])
  return (
    <div className="cc-wrap">
      <h3>AI Copilot</h3>
      <p className="muted small">Adds the live interview copilot to this meeting. Click Save, then open the AI Copilot panel in the meeting, sign in and press Start.</p>
      {err && <div className="err small">{err}</div>}
    </div>
  )
}
