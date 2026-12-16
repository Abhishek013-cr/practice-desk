import { useCallback, useEffect, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { ErrorBox, Spinner, Success } from '../components/ui'

export default function Members() {
  const { firmId } = useParams()
  const { firms, user } = useAuth()
  const myRole = firms.find((f) => f.id === firmId)?.role
  const [members, setMembers] = useState(null)
  const [workspaces, setWorkspaces] = useState([])
  const [invites, setInvites] = useState([])
  const [ops, setOps] = useState(null)
  const [error, setError] = useState(null)
  const [msg, setMsg] = useState(null)
  const [inv, setInv] = useState({ email: '', role: 'accountant', workspace_id: '' })
  const [code, setCode] = useState(null)

  const load = useCallback(async () => {
    setError(null)
    try {
      const [m, w, i, o] = await Promise.all([
        api.get(`/api/firms/${firmId}/members`),
        api.get(`/api/firms/${firmId}/workspaces`),
        api.get(`/api/firms/${firmId}/invitations`),
        api.get(`/api/firms/${firmId}/ops`),
      ])
      setMembers(m)
      setWorkspaces(w)
      setInvites(i)
      setOps(o)
    } catch (e) {
      setError(e)
    }
  }, [firmId])
  useEffect(() => { load() }, [load])

  const act = async (fn, okMsg) => {
    setError(null)
    setMsg(null)
    try {
      await fn()
      setMsg(okMsg)
      load()
    } catch (e) {
      setError(e)
    }
  }

  const invite = (e) => {
    e.preventDefault()
    act(async () => {
      const r = await api.post(`/api/firms/${firmId}/invitations`, { ...inv, workspace_id: inv.workspace_id || null })
      setCode(r)
      setInv({ email: '', role: 'accountant', workspace_id: '' })
    }, 'Invitation created. Share the code with the invitee privately.')
  }

  if (!members && !error) return <Spinner />
  return (
    <div className="space-y-4">
      <h1 className="text-xl font-semibold">Members & access</h1>
      <ErrorBox error={error} onRetry={load} />
      <Success>{msg}</Success>
      {code && (
        <div className="card border-indigo-200 bg-indigo-50 text-sm">
          Invitation for <b>{code.email}</b> ({code.role}). Code (shown once): <code className="rounded bg-white px-2 py-0.5 font-mono" data-testid="invite-code">{code.code}</code>
        </div>
      )}
      {members && (
        <div className="card overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="text-xs uppercase text-slate-500"><th className="table-cell">Member</th><th className="table-cell">Role</th><th className="table-cell">Client workspaces</th><th className="table-cell">Assign</th><th className="table-cell" /></tr></thead>
            <tbody>
              {members.map((m) => (
                <tr key={m.user_id}>
                  <td className="table-cell">{m.full_name}<div className="text-xs text-slate-500">{m.email}</div></td>
                  <td className="table-cell">
                    {m.role === 'owner' || m.user_id === user.id ? m.role : (
                      <select className="input w-auto py-0.5" value={m.role} onChange={(e) => act(() => api.patch(`/api/firms/${firmId}/members/${m.user_id}`, { role: e.target.value }), 'Role updated.')}>
                        {(myRole === 'owner' ? ['admin', 'accountant', 'client'] : ['accountant', 'client']).map((r) => <option key={r}>{r}</option>)}
                        {myRole !== 'owner' && m.role === 'admin' && <option>admin</option>}
                      </select>
                    )}
                  </td>
                  <td className="table-cell">
                    {m.workspaces === 'all' ? <span className="text-slate-500">all (manager)</span> : m.workspaces.length === 0 ? <span className="text-amber-700">none assigned</span> : (
                      <div className="flex flex-wrap gap-1">
                        {m.workspaces.map((w) => (
                          <span key={w.id} className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 text-xs">
                            {w.name}
                            <button title="Remove assignment" className="text-red-600" onClick={() => act(() => api.del(`/api/workspaces/${w.id}/assignments/${m.user_id}`), 'Assignment removed.')}>×</button>
                          </span>
                        ))}
                      </div>
                    )}
                  </td>
                  <td className="table-cell">
                    {m.workspaces !== 'all' && (
                      <select className="input w-auto py-0.5" value="" onChange={(e) => e.target.value && act(() => api.post(`/api/workspaces/${e.target.value}/assignments`, { user_id: m.user_id }), 'Assigned.')}>
                        <option value="">Assign to…</option>
                        {workspaces.filter((w) => !m.workspaces.some((x) => x.id === w.id)).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
                      </select>
                    )}
                  </td>
                  <td className="table-cell">
                    {m.role !== 'owner' && m.user_id !== user.id && (
                      <button className="btn-danger" onClick={() => act(() => api.del(`/api/firms/${firmId}/members/${m.user_id}`), 'Member removed.')}>Remove</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <form className="card grid gap-2 md:grid-cols-4" onSubmit={invite}>
        <h2 className="font-semibold md:col-span-4">Invite a person</h2>
        <div><label className="label" htmlFor="iemail">Email</label><input id="iemail" className="input" type="email" required value={inv.email} onChange={(e) => setInv({ ...inv, email: e.target.value })} /></div>
        <div><label className="label" htmlFor="irole">Role</label>
          <select id="irole" className="input" value={inv.role} onChange={(e) => setInv({ ...inv, role: e.target.value })}>
            {myRole === 'owner' && <option value="admin">admin</option>}
            <option value="accountant">accountant</option>
            <option value="client">client user</option>
          </select>
        </div>
        <div><label className="label" htmlFor="iws">Client workspace {inv.role === 'client' ? '(required)' : '(optional)'}</label>
          <select id="iws" className="input" value={inv.workspace_id} required={inv.role === 'client'} onChange={(e) => setInv({ ...inv, workspace_id: e.target.value })}>
            <option value="">—</option>
            {workspaces.map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        </div>
        <div className="flex items-end"><button className="btn-primary">Create invitation</button></div>
      </form>

      {invites.length > 0 && (
        <div className="card text-sm">
          <h2 className="mb-2 font-semibold">Invitations</h2>
          {invites.map((i) => <div key={i.id} className="border-b border-slate-100 py-1">{i.email} · {i.role} · {i.accepted ? 'accepted' : `pending (expires ${new Date(i.expires_at).toLocaleDateString()})`}</div>)}
        </div>
      )}

      {ops && (
        <div className="card text-sm">
          <h2 className="mb-2 font-semibold">Processing & cache signals (this firm)</h2>
          <div className="grid gap-2 md:grid-cols-3">
            <div><div className="label">Documents by status</div>{Object.entries(ops.firm_documents).map(([k, v]) => <div key={k}>{k}: {v}</div>)}</div>
            <div><div className="label">Job queue</div><div>oldest eligible queued job: {ops.queue.queue_age_seconds}s</div>{Object.entries(ops.queue).filter(([k]) => k !== 'queue_age_seconds').map(([k, v]) => <div key={k}>{k}: {v.count}</div>)}</div>
            <div><div className="label">Search cache (this API process)</div><div>entries {ops.cache.entries}/{ops.cache.max_entries}, TTL {ops.cache.ttl_seconds}s</div><div>hits {ops.cache.hits} · misses {ops.cache.misses} · purged {ops.cache.purged}</div></div>
          </div>
        </div>
      )}
    </div>
  )
}
