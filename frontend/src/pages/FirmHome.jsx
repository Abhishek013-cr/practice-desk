import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api } from '../api'
import { Empty, ErrorBox, Spinner, Success } from '../components/ui'

export default function FirmHome() {
  const { firmId } = useParams()
  const [firm, setFirm] = useState(null)
  const [error, setError] = useState(null)
  const [name, setName] = useState('')
  const [msg, setMsg] = useState(null)

  const load = useCallback(() => {
    setError(null)
    api.get(`/api/firms/${firmId}`).then(setFirm).catch(setError)
  }, [firmId])
  useEffect(load, [load])

  const create = async (e) => {
    e.preventDefault()
    setMsg(null)
    try {
      const w = await api.post(`/api/firms/${firmId}/workspaces`, { name })
      setName('')
      setMsg(`Client workspace "${w.name}" created.`)
      load()
    } catch (err) {
      setError(err)
    }
  }

  if (error && !firm) return <ErrorBox error={error} onRetry={load} />
  if (!firm) return <Spinner />
  const manager = ['owner', 'admin'].includes(firm.role)

  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">{firm.name}</h1>
        <p className="text-sm text-slate-500">{firm.is_solo ? 'Solo practice' : 'Accounting firm'} · your role: <b>{firm.role}</b></p>
      </div>
      <ErrorBox error={error} />
      <Success>{msg}</Success>
      {manager && (
        <form onSubmit={create} className="card flex flex-wrap items-end gap-2">
          <div className="flex-1"><label className="label" htmlFor="wsname">New client workspace</label><input id="wsname" className="input" required minLength={2} value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Acme Traders" /></div>
          <button className="btn-primary">Create workspace</button>
        </form>
      )}
      {firm.workspaces.length === 0 ? (
        <Empty title="No client workspaces available">
          {manager ? 'Create the first client workspace above.' : 'Ask your firm owner or admin to assign you to a client.'}
        </Empty>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 lg:grid-cols-3">
          {firm.workspaces.map((w) => (
            <div key={w.id} className="card">
              <h3 className="font-semibold">{w.name}</h3>
              <p className="mt-1 text-xs text-slate-500">
                {Object.entries(w.document_counts).map(([k, v]) => `${v} ${k}`).join(' · ') || 'No documents yet'} · index v{w.index_version}
              </p>
              <div className="mt-3 flex gap-2">
                <Link className="btn-primary" to={`/w/${w.id}/documents`}>Documents</Link>
                <Link className="btn-secondary" to={`/w/${w.id}/chat`}>Ask questions</Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
