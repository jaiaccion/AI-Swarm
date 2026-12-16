import { Navigate, Route, Routes } from 'react-router-dom'
import { getToken } from './api/client'
import Layout from './components/Layout'
import Login from './pages/Login'
import Dashboard from './pages/Dashboard'
import AgentStudio from './pages/AgentStudio'
import SwarmDesigner from './pages/SwarmDesigner'
import Runs from './pages/Runs'
import Interviews from './pages/Interviews'
import InterviewDetail from './pages/InterviewDetail'
import Approvals from './pages/Approvals'
import Audit from './pages/Audit'
import Integrations from './pages/Integrations'
import Settings from './pages/Settings'
import { useParams } from 'react-router-dom'
import TeamsConfig from './pages/TeamsConfig'
import TeamsPanel from './pages/TeamsPanel'
import CopilotCompact from './pages/CopilotCompact'
import CapturePage from './pages/CapturePage'

function Guard({ children }: { children: JSX.Element }) {
  return getToken() ? children : <Navigate to="/login" replace />
}
function CompactRoute() {
  const { id = '' } = useParams()
  return <CopilotCompact id={id} />
}
export default function App() {
  return (
    <Routes>
      <Route path="/teams/config" element={<TeamsConfig />} />
      <Route path="/teams/panel" element={<TeamsPanel />} />
      <Route path="/capture/:id" element={<CapturePage />} />
      <Route path="/login" element={<Login />} />
      <Route path="interviews/:id/copilot" element={<Guard><CompactRoute /></Guard>} />
      <Route element={<Guard><Layout /></Guard>}>
        <Route index element={<Dashboard />} />
        <Route path="agents" element={<AgentStudio />} />
        <Route path="swarms" element={<SwarmDesigner />} />
        <Route path="runs" element={<Runs />} />
        <Route path="runs/:id" element={<Runs />} />
        <Route path="interviews" element={<Interviews />} />
        <Route path="interviews/:id" element={<InterviewDetail />} />
        <Route path="approvals" element={<Approvals />} />
        <Route path="audit" element={<Audit />} />
        <Route path="integrations" element={<Integrations />} />
        <Route path="settings" element={<Settings />} />
      </Route>
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}
