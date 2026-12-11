import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { api, setToken } from '../api/client'
import { Icon } from './icons'
import ErrorBoundary from './ErrorBoundary'
import ModelGate from './ModelGate'

const groups: { label: string; items: [string, string, string][] }[] = [
  { label: 'Overview', items: [['/', 'Dashboard', 'dashboard']] },
  { label: 'Build', items: [['/agents', 'Agent Studio', 'agent'], ['/swarms', 'Swarm Designer', 'swarm']] },
  { label: 'Operate', items: [['/runs', 'Run Console', 'run'], ['/interviews', 'Interviews', 'interview'], ['/approvals', 'Approvals', 'approval']] },
  { label: 'Govern', items: [['/audit', 'Audit', 'audit']] },
  { label: 'Platform', items: [['/integrations', 'Integrations', 'plug'], ['/settings', 'Settings', 'settings']] },
]

export default function Layout() {
  const nav = useNavigate()
  const [menu, setMenu] = useState(false)
  const [drawer, setDrawer] = useState(false)
  const loc = useLocation()
  useEffect(() => setDrawer(false), [loc.pathname])
  const me = useQuery({ queryKey: ['me'], queryFn: api.me, retry: false })
  const pending = useQuery({ queryKey: ['approvals', 'pending'], queryFn: () => api.approvals('pending'), refetchInterval: 15000, retry: false })
  const count = pending.data?.length || 0
  const logout = () => { setToken(null); nav('/login') }
  return (
    <>
      {drawer && <div className="scrim" onClick={() => setDrawer(false)} />}
      <aside className={'sidebar' + (drawer ? ' open' : '')}>
        <div className="brand">
          <svg className="brand-symbol" viewBox="0 0 24 26" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 2l9 5v10l-9 5-9-5V7z" /><circle cx="12" cy="12" r="3" fill="currentColor" /></svg>
          <span className="brand-name">Swarm</span>
        </div>
        <div className="org-switch"><span className="org-logo">S</span><span>Swarm Platform</span></div>
        {groups.map(g => (
          <div key={g.label}>
            <div className="sidebar-label">{g.label}</div>
            {g.items.map(([to, label, icon]) => (
              <NavLink key={to} to={to} end={to === '/'} className={({ isActive }) => 'nav-link' + (isActive ? ' active' : '')}>
                <Icon n={icon} /><span>{label}</span>
                {to === '/approvals' && count > 0 && <span className="nav-count">{count}</span>}
              </NavLink>
            ))}
          </div>
        ))}
      </aside>
      <div className="layout">
        <header className="topbar">
          <button className="btn hamburger" aria-label="Open menu" onClick={() => setDrawer(d => !d)}>☰</button>
          <span className="muted topbar-title">Interview Evaluator pack</span><span className="spacer" />
          <div className="user-menu">
            <button className="btn" onClick={() => setMenu(!menu)}>{me.data?.username || 'admin'} ▾</button>
            {menu && <div className="menu"><div className="muted small" style={{ padding: '6px 11px' }}>{me.data?.roles?.join(', ')}</div><button onClick={logout}>Log out</button></div>}
          </div>
        </header>
        <main className="main"><ErrorBoundary key={loc.pathname}><Outlet /></ErrorBoundary></main>
        <ModelGate />
      </div>
    </>
  )
}
