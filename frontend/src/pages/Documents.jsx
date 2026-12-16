import { useCallback, useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, formatBytes } from '../api'
import { Empty, ErrorBox, Spinner, StatusBadge, Success } from '../components/ui'

export default function Documents() {
  const { workspaceId } = useParams()
  const [docs, setDocs] = useState(null)
  const [config, setConfig] = useState(null)
  const [error, setError] = useState(null)
  const [results, setResults] = useState(null)
  const [busy, setBusy] = useState(false)
  const [drag, setDrag] = useState(false)
  const [simulate, setSimulate] = useState('')
  const [msg, setMsg] = useState(null)
  const input = useRef(null)

  const load = useCallback(() => {
    api.get(`/api/workspaces/${workspaceId}/documents`).then((d) => { setDocs(d); setError(null) }).catch(setError)
  }, [workspaceId])

  useEffect(() => {
    setDocs(null)
    setResults(null)
    load()
    api.get('/api/config').then(setConfig).catch(() => {})
  }, [load])

  // poll while anything is still in flight
  useEffect(() => {
    if (!docs || !docs.some((d) => d.status === 'queued' || d.status === 'processing')) return
    const t = setInterval(load, 2500)
    return () => clearInterval(t)
  }, [docs, load])

  const upload = async (fileList) => {
    const files = Array.from(fileList || [])
    if (!files.length) return
    setBusy(true)
    setError(null)
    setMsg(null)
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    if (simulate) fd.append('simulate', simulate)
    try {
      const r = await api.upload(`/api/workspaces/${workspaceId}/documents`, fd)
      setResults(r.results)
      load()
    } catch (e) {
      setError(e)
    } finally {
      setBusy(false)
      if (input.current) input.current.value = ''
    }
  }

  const retry = async (d) => {
    setMsg(null)
    try {
      await api.post(`/api/workspaces/${workspaceId}/documents/${d.id}/retry`)
      setMsg(`Retry queued for ${d.filename}.`)
      load()
    } catch (e) {
      setError(e)
    }
  }

  const remove = async (d) => {
    if (!window.confirm(`Delete ${d.filename}? It will no longer be searchable.`)) return
    try {
      await api.del(`/api/workspaces/${workspaceId}/documents/${d.id}`)
      setMsg(`${d.filename} deleted.`)
      load()
    } catch (e) {
      setError(e)
    }
  }

  const pdfCount = docs?.filter((d) => d.content_type === 'application/pdf').length ?? 0

  return (
    <div className="space-y-4">
      <div
        className={`card border-2 border-dashed text-center ${drag ? 'border-indigo-500 bg-indigo-50' : 'border-slate-300'}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true) }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); upload(e.dataTransfer.files) }}
      >
        <p className="font-medium">Drag & drop PDF, PNG or JPEG files here</p>
        <p className="text-xs text-slate-500">
          {config ? `Up to ${config.max_files_per_batch} files per batch, ${config.max_upload_mb} MB each, ${config.max_pdfs_per_workspace} PDFs per client workspace (${pdfCount} used), PDFs up to ${config.max_pdf_pages} pages.` : ''}
        </p>
        <div className="mt-3 flex flex-wrap items-center justify-center gap-2">
          <input ref={input} type="file" multiple accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" className="hidden" id="file-input" onChange={(e) => upload(e.target.files)} />
          <label htmlFor="file-input" className="btn-primary cursor-pointer">{busy ? 'Uploading…' : 'Choose files'}</label>
          {config?.fault_injection && (
            <select className="input w-auto" value={simulate} onChange={(e) => setSimulate(e.target.value)} title="Demo only: inject a failure to show retries and recovery">
              <option value="">Normal processing</option>
              <option value="extraction_transient">Demo: transient extraction failure (1x)</option>
              <option value="indexing_transient">Demo: indexing fails once after partial write</option>
              <option value="indexing_persistent">Demo: indexing fails until retries exhausted</option>
            </select>
          )}
        </div>
      </div>

      <ErrorBox error={error} onRetry={load} />
      <Success>{msg}</Success>
      {results && (
        <div className="card text-sm">
          <div className="mb-1 font-semibold">Upload results</div>
          {results.map((r, i) => (
            <div key={i} className="flex flex-wrap gap-2 border-b border-slate-100 py-1">
              <span className="font-medium">{r.filename}</span>
              <span className={r.status === 'accepted' ? 'text-emerald-700' : r.status === 'duplicate' ? 'text-amber-700' : 'text-red-700'}>{r.status}</span>
              {r.document_id && <span className="font-mono text-xs text-slate-500">doc {r.document_id.slice(0, 8)}</span>}
              {r.error && <span className="text-slate-600">— {r.error}</span>}
            </div>
          ))}
        </div>
      )}

      {!docs ? <Spinner /> : docs.length === 0 ? (
        <Empty title="No documents yet">Upload invoices, scans, registers or agreements to get started.</Empty>
      ) : (
        <div className="card overflow-x-auto p-0">
          <table className="w-full text-sm">
            <thead>
              <tr className="bg-slate-50 text-xs uppercase text-slate-500">
                <th className="table-cell">Document</th><th className="table-cell">Status</th><th className="table-cell">Extraction</th>
                <th className="table-cell">Indexing</th><th className="table-cell">Type / pages</th><th className="table-cell">Attempts</th><th className="table-cell" />
              </tr>
            </thead>
            <tbody>
              {docs.map((d) => (
                <tr key={d.id} data-testid="doc-row">
                  <td className="table-cell">
                    <Link className="font-medium text-indigo-700 hover:underline" to={`/w/${workspaceId}/documents/${d.id}`}>{d.filename}</Link>
                    <div className="text-xs text-slate-500">{formatBytes(d.size_bytes)} · sha256 {d.sha256.slice(0, 10)}… · {new Date(d.created_at).toLocaleString()}</div>
                    {d.error_message && <div className="text-xs text-red-700">Failed in <b>{d.error_stage}</b>: {d.error_message}</div>}
                    {d.status !== 'failed' && d.job?.last_error && <div className="text-xs text-amber-700">Last attempt failed: {d.job.last_error} (retrying automatically)</div>}
                  </td>
                  <td className="table-cell"><StatusBadge status={d.status} />{d.searchable && <div className="text-xs text-emerald-700">searchable</div>}</td>
                  <td className="table-cell"><StatusBadge status={d.extraction_status} /></td>
                  <td className="table-cell"><StatusBadge status={d.index_status} /></td>
                  <td className="table-cell text-xs">{d.doc_type || '—'}{d.page_count ? ` · ${d.page_count} p` : ''}</td>
                  <td className="table-cell text-xs">{d.job ? `${d.job.attempts}/${d.job.max_attempts}` : '—'}</td>
                  <td className="table-cell whitespace-nowrap">
                    {d.status === 'failed' && <button className="btn-secondary mr-1" onClick={() => retry(d)}>Retry</button>}
                    {d.status !== 'processing' && <button className="btn-danger" onClick={() => remove(d)}>Delete</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}
