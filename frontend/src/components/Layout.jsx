import { useEffect, useState } from 'react'
import { Link, NavLink, Outlet, useNavigate, useParams } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'

// App shell. The active firm and client workspace are always visible in the top bar.
export default function Layout() {
  const { user, firms, logout } = useAuth()
  const { firmId: firmParam, workspaceId } = useParams()
  const navigate = useNavigate()
  const [ws, setWs] = useState(null)
  const [workspaces, setWorkspaces] = useState([])

  useEffect(() => {
    setWs(null)
    if (workspaceId) api.get(`/api/workspaces/${workspaceId}`).then(setWs).catch(() => setWs({ error: true }))
  }, [workspaceId])

  const firmId = firmParam || ws?.firm_id
  const firm = firms.find((f) => f.id === firmId)

  useEffect(() => {
    if (firmId) api.get(`/api/firms/${firmId}/workspaces`).then(setWorkspaces).catch(() => setWorkspaces([]))
  }, [firmId, workspaceId])

  const nav = ({ isActive }) => `rounded px-2 py-1 text-sm ${isActive ? 'bg-indigo-50 font-semibold text-indigo-700' : 'text-slate-600 hover:text-slate-900'}`

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-2">
          <Link to="/" className="font-bold text-indigo-700">Practice Desk</Link>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-slate-400">Firm</span>
            <select
              className="input w-auto py-1"
              value={firmId || ''}
              onChange={(e) => e.target.value && navigate(`/firms/${e.target.value}`)}
              aria-label="Active firm"
            >
              <option value="">Select firm…</option>
              {firms.map((f) => (
                <option key={f.id} value={f.id}>{f.name} ({f.role})</option>
              ))}
            </select>
            {firmId && (
              <>
                <span className="text-slate-400">Client</span>
                <select
                  className="input w-auto py-1"
                  value={workspaceId || ''}
                  onChange={(e) => e.target.value ? navigate(`/w/${e.target.value}/documents`) : navigate(`/firms/${firmId}`)}
                  aria-label="Active client workspace"
                >
                  <option value="">All clients…</option>
                  {workspaces.map((w) => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </select>
              </>
            )}
          </div>
          <div className="ml-auto flex items-center gap-3 text-sm">
            <span className="text-slate-600">{user?.full_name} <span className="text-slate-400">({user?.email})</span></span>
            <button className="btn-secondary" onClick={async () => { await logout(); navigate('/login') }}>Log out</button>
          </div>
        </div>
        {workspaceId && (
          <div className="border-t border-slate-100 bg-indigo-50/50">
            <div className="mx-auto flex max-w-7xl flex-wrap items-center gap-3 px-4 py-1.5">
              {ws?.error ? (
                <span className="text-sm text-red-700">You do not have access to this client workspace.</span>
              ) : (
                <span className="text-sm" data-testid="active-context">
                  Active: <b>{ws?.firm_name || firm?.name || '…'}</b> › client <b>{ws?.name || '…'}</b>
                  <span className="ml-2 rounded bg-white px-1.5 text-xs text-slate-500">your role: {ws?.role}</span>
                </span>
              )}
              <nav className="ml-auto flex gap-1">
                <NavLink to={`/w/${workspaceId}/documents`} className={nav}>Documents</NavLink>
                <NavLink to={`/w/${workspaceId}/chat`} className={nav}>Ask / Chat</NavLink>
              </nav>
            </div>
          </div>
        )}
        {!workspaceId && firmId && (
          <div className="border-t border-slate-100">
            <nav className="mx-auto flex max-w-7xl gap-1 px-4 py-1.5">
              <NavLink end to={`/firms/${firmId}`} className={nav}>Client workspaces</NavLink>
              {firm && ['owner', 'admin'].includes(firm.role) && <NavLink to={`/firms/${firmId}/members`} className={nav}>Members & access</NavLink>}
              <NavLink to="/onboarding" className={nav}>New firm / join</NavLink>
            </nav>
          </div>
        )}
      </header>
      <main className="mx-auto max-w-7xl px-4 py-4">
        <Outlet />
      </main>
    </div>
  )
}
