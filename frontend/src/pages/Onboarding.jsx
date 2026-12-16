import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from '../api'
import { useAuth } from '../auth'
import { ErrorBox } from '../components/ui'

// A new account has no access to any firm. Here the user either creates a practice
// (multi-person firm or one-person solo practice) or joins one with an invitation code.
export default function Onboarding() {
  const { firms, refresh } = useAuth()
  const navigate = useNavigate()
  const [name, setName] = useState('')
  const [solo, setSolo] = useState(false)
  const [code, setCode] = useState('')
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)

  const createFirm = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const f = await api.post('/api/firms', { name, solo })
      await refresh()
      navigate(`/firms/${f.id}`)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const accept = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError(null)
    try {
      const r = await api.post('/api/invitations/accept', { code })
      await refresh()
      navigate(`/firms/${r.firm.id}`)
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <h1 className="text-xl font-semibold">Set up your practice</h1>
      {firms.length === 0 && <p className="text-sm text-slate-600">Your account is not part of any firm yet. Signing up never grants access to an existing firm.</p>}
      <ErrorBox error={error} />
      <div className="grid gap-4 md:grid-cols-2">
        <form className="card space-y-3" onSubmit={createFirm}>
          <h2 className="font-semibold">Create a practice</h2>
          <div><label className="label" htmlFor="fname">Practice name</label><input id="fname" className="input" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} /></div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={solo} onChange={(e) => setSolo(e.target.checked)} /> Solo practice (just me)</label>
          <p className="text-xs text-slate-500">You become the owner. Owners and admins create client workspaces and assign accountants.</p>
          <button className="btn-primary" disabled={busy}>Create practice</button>
        </form>
        <form className="card space-y-3" onSubmit={accept}>
          <h2 className="font-semibold">Join with an invitation</h2>
          <div><label className="label" htmlFor="code">Invitation code</label><input id="code" className="input" required value={code} onChange={(e) => setCode(e.target.value)} /></div>
          <p className="text-xs text-slate-500">Codes are issued by a firm owner/admin for your email address.</p>
          <button className="btn-secondary" disabled={busy}>Join firm</button>
        </form>
      </div>
    </div>
  )
}
