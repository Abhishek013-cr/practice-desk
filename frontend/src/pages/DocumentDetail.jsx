import { useCallback, useEffect, useMemo, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { api, money } from '../api'
import PageViewer, { openOriginal } from '../components/PageViewer'
import { Empty, ErrorBox, Spinner, StatusBadge, Tabs } from '../components/ui'

function SourceButton({ anchor, onShow }) {
  if (!anchor) return null
  return (
    <button className="ml-1 rounded bg-slate-100 px-1 text-[11px] text-indigo-700 hover:bg-indigo-100" onClick={() => onShow(anchor)} title={anchor.text}>
      p.{anchor.page}
    </button>
  )
}

function Field({ label, field, onShow, render }) {
  return (
    <div className="flex justify-between gap-2 border-b border-slate-100 py-1 text-sm">
      <span className="text-slate-500">{label}</span>
      <span className="text-right">
        {field ? (render ? render(field) : field.value) : <span className="italic text-slate-400">not found (null)</span>}
        {field && <SourceButton anchor={field.anchor} onShow={onShow} />}
      </span>
    </div>
  )
}

export default function DocumentDetail() {
  const { workspaceId, docId } = useParams()
  const [doc, setDoc] = useState(null)
  const [ex, setEx] = useState(null)
  const [error, setError] = useState(null)
  const [tab, setTab] = useState('invoice')
  const [page, setPage] = useState(1)
  const [highlights, setHighlights] = useState([])
  const [showFlags, setShowFlags] = useState(true)

  const load = useCallback(async () => {
    try {
      const d = await api.get(`/api/workspaces/${workspaceId}/documents/${docId}`)
      setDoc(d)
      if (d.extraction_status === 'done') {
        const e = await api.get(`/api/workspaces/${workspaceId}/documents/${docId}/extraction`)
        setEx(e)
        if (!e.invoice) setTab((t) => (t === 'invoice' ? 'pages' : t))
      }
      setError(null)
    } catch (e) {
      setError(e)
    }
  }, [workspaceId, docId])
  useEffect(() => { load() }, [load])
  useEffect(() => {
    if (!doc || !['queued', 'processing'].includes(doc.status)) return
    const t = setInterval(load, 2500)
    return () => clearInterval(t)
  }, [doc, load])

  const show = (anchor, color) => {
    setPage(anchor.page)
    setHighlights([{ bbox: anchor.bbox, label: anchor.text, scroll: true, color }])
  }

  const pageData = ex?.pages?.find((p) => p.page_number === page)
  const flagHighlights = useMemo(
    () => (showFlags && pageData ? pageData.flags.filter((f) => f.severity === 'review').map((f) => ({ bbox: f.bbox, label: f.message, color: 'border-red-500 bg-red-300/20' })) : []),
    [showFlags, pageData],
  )

  const downloadJson = async () => {
    const b = await api.blob(`/api/workspaces/${workspaceId}/documents/${docId}/extraction?download=true`)
    const url = URL.createObjectURL(b)
    const a = document.createElement('a')
    a.href = url
    a.download = `${doc.filename}.extraction.json`
    a.click()
    URL.revokeObjectURL(url)
  }

  if (error && !doc) return <ErrorBox error={error} onRetry={load} />
  if (!doc) return <Spinner />
  const inv = ex?.invoice

  const tabs = [
    ...(inv ? [{ id: 'invoice', label: 'Invoice data' }] : []),
    { id: 'parties', label: 'Parties & GSTIN', count: ex?.parties?.length },
    { id: 'pages', label: 'Transcription' },
    { id: 'tables', label: 'Tables', count: ex?.tables_summary?.length },
    { id: 'flags', label: 'Warnings & review', count: (ex?.warnings?.length || 0) + (ex?.review_flags?.length || 0) + (ex?.annotations?.length || 0) },
    { id: 'status', label: 'Processing log' },
    { id: 'json', label: 'JSON' },
  ]

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Link to={`/w/${workspaceId}/documents`} className="text-sm text-indigo-700">← Documents</Link>
        <h1 className="text-lg font-semibold">{doc.filename}</h1>
        <StatusBadge status={doc.status} />
        <span className="text-xs text-slate-500">extraction <StatusBadge status={doc.extraction_status} /> indexing <StatusBadge status={doc.index_status} /></span>
        <div className="ml-auto flex gap-2">
          <button className="btn-secondary" onClick={() => openOriginal(workspaceId, docId).catch(setError)}>Open original</button>
          {ex && <button className="btn-secondary" onClick={downloadJson}>Export JSON</button>}
          {doc.status === 'failed' && <button className="btn-primary" onClick={() => api.post(`/api/workspaces/${workspaceId}/documents/${docId}/retry`).then(load).catch(setError)}>Retry</button>}
        </div>
      </div>
      <ErrorBox error={error} />
      {doc.error_message && <ErrorBox error={`Failed in ${doc.error_stage}: ${doc.error_message}`} />}
      {!ex && doc.status !== 'failed' && <Spinner label={`Waiting for extraction (${doc.status})…`} />}

      {ex && (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="card">
            <div className="mb-2 flex flex-wrap items-center gap-2 text-xs text-slate-500">
              <span>Page {page}: method <b>{pageData?.method}</b>{pageData?.rotation_applied ? `, rotated ${pageData.rotation_applied}°` : ''}</span>
              <label className="ml-auto flex items-center gap-1"><input type="checkbox" checked={showFlags} onChange={(e) => setShowFlags(e.target.checked)} /> show review regions</label>
            </div>
            <PageViewer workspaceId={workspaceId} documentId={docId} page={page} pageCount={ex.page_count}
              onPageChange={(p) => { setPage(p); setHighlights([]) }} highlights={[...highlights, ...flagHighlights]} />
          </div>

          <div className="card min-w-0">
            <Tabs tabs={tabs} active={tab} onChange={setTab} />

            {tab === 'invoice' && inv && (
              <div className="space-y-3">
                <div>
                  <Field label="Document kind" field={{ value: inv.document_kind }} onShow={show} />
                  <Field label="Vendor (supplier)" field={inv.vendor} onShow={show} />
                  <Field label="Invoice number" field={inv.invoice_number} onShow={show} />
                  <Field label="Invoice date" field={inv.invoice_date} onShow={show} render={(f) => `${f.value} (printed "${f.raw}")`} />
                  <Field label="Currency" field={inv.currency} onShow={show} />
                  <Field label="Bill-to" field={inv.bill_to} onShow={show} />
                  {inv.document_kind === 'credit_note' && <Field label="Original invoice reference" field={inv.original_invoice_ref} onShow={show} />}
                  <Field label="Reported total (as printed)" field={inv.reported_total} onShow={show} render={(f) => <b>{f.raw}</b>} />
                </div>
                {inv.warnings.length > 0 && (
                  <div className="rounded-md border border-amber-300 bg-amber-50 p-2 text-sm text-amber-900" data-testid="invoice-warnings">
                    {inv.warnings.map((w, i) => <div key={i}>⚠ {w}</div>)}
                  </div>
                )}
                <div>
                  <div className="label">Reconciliation checks</div>
                  {inv.reconciliation.map((c, i) => (
                    <div key={i} className="text-sm">
                      <span className={c.status === 'ok' ? 'text-emerald-700' : c.status === 'mismatch' ? 'font-semibold text-red-700' : 'text-slate-400'}>{c.status}</span>{' '}
                      {c.check.replaceAll('_', ' ')}{c.page ? ` (page ${c.page})` : ''}
                      {c.expected !== undefined && ` — computed ${money(c.expected)}, printed ${money(c.found)}, difference ${money(c.difference)}`}
                      {c.formula && <span className="text-xs text-slate-500"> [{c.formula}]</span>}
                    </div>
                  ))}
                </div>
                <div className="overflow-x-auto">
                  <div className="label">Line items ({inv.line_item_count}) — sum {money(inv.line_items_sum)}</div>
                  <table className="w-full text-xs">
                    <thead><tr className="text-slate-500"><th className="table-cell">Description</th><th className="table-cell">Qty</th><th className="table-cell">Unit price</th><th className="table-cell">Amount</th><th className="table-cell">Src</th></tr></thead>
                    <tbody>
                      {inv.line_items.map((it) => (
                        <tr key={it.row_id} className={it.arithmetic_ok === false ? 'bg-red-50' : ''}>
                          <td className="table-cell">{it.description ?? <i className="text-slate-400">null</i>}{it.sku ? <span className="text-slate-400"> · {it.sku}</span> : ''}</td>
                          <td className="table-cell">{it.quantity ?? <i className="text-slate-400">null</i>} {it.unit || ''}</td>
                          <td className="table-cell">{it.unit_price === null ? <i className="text-slate-400">null</i> : money(it.unit_price)}</td>
                          <td className="table-cell">{it.amount === null ? <i className="text-slate-400">null</i> : money(it.amount)}</td>
                          <td className="table-cell"><SourceButton anchor={it.anchor} onShow={show} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="text-sm">
                  {inv.subtotal && <div>Subtotal ({inv.subtotal.label}): {inv.subtotal.raw}<SourceButton anchor={inv.subtotal.anchor} onShow={show} /></div>}
                  {inv.taxes.map((t, i) => <div key={i}>Tax ({t.label}): {t.raw}<SourceButton anchor={t.anchor} onShow={show} /></div>)}
                  {inv.charges.map((t, i) => <div key={i}>Charge ({t.label}): {t.raw}<SourceButton anchor={t.anchor} onShow={show} /></div>)}
                </div>
              </div>
            )}

            {tab === 'parties' && (
              ex.parties.length === 0 ? <Empty title="No parties detected">No supplier / bill-to / registrant blocks were found on this document.</Empty> : (
                <div className="space-y-2">
                  {ex.parties.map((p, i) => (
                    <div key={i} className="rounded border border-slate-200 p-2 text-sm">
                      <div className="font-semibold">{p.role_label}: {p.name}<SourceButton anchor={p.anchor} onShow={show} /></div>
                      <div className="text-xs text-slate-600">
                        GSTIN: {p.gstin ? <>{p.gstin} {p.gstin_format_valid ? '(valid format)' : '(non-standard format, kept as printed)'}<SourceButton anchor={p.gstin_anchor} onShow={show} /></> : 'not printed for this party'}
                      </div>
                      {p.trade_name && <div className="text-xs text-slate-600">Trade name: {p.trade_name}</div>}
                      {p.activity && <div className="text-xs text-slate-600">Activity: {p.activity}</div>}
                      <div className="text-xs text-slate-400">from “{p.heading}” on page(s) {p.pages.join(', ')}</div>
                    </div>
                  ))}
                </div>
              )
            )}

            {tab === 'pages' && pageData && (
              <div className="max-h-[70vh] overflow-y-auto font-mono text-xs">
                {pageData.lines.map((l) => (
                  <div key={l.id} onClick={() => setHighlights([{ bbox: l.bbox, scroll: true }])}
                    className={`cursor-pointer border-b border-slate-50 px-1 py-0.5 hover:bg-indigo-50 ${l.kind === 'annotation' ? 'text-blue-700' : ''} ${l.review ? 'bg-red-50' : ''} ${l.kind?.startsWith('table') ? 'text-slate-700' : ''}`}>
                    <span className="mr-2 text-slate-300">{l.id}</span>
                    {l.kind === 'annotation' && <span className="mr-1 rounded bg-blue-100 px-1 text-[10px]">handwritten/annotation</span>}
                    {l.source === 'ocr' && <span className="mr-1 text-[10px] text-slate-400">ocr {l.confidence?.toFixed(2)}</span>}
                    {l.text}
                  </div>
                ))}
              </div>
            )}

            {tab === 'tables' && (
              ex.tables_summary.length === 0 ? <Empty title="No tables detected" /> : (
                <div className="max-h-[70vh] space-y-3 overflow-auto">
                  <p className="text-xs text-slate-500">Total rows across pages: {ex.tables_summary.reduce((a, t) => a + t.rows, 0)}</p>
                  {ex.pages.map((p) => p.tables.map((t) => (
                    <div key={t.id}>
                      <div className="label">Page {p.page_number} · {t.id} · {t.rows.length} rows</div>
                      <table className="w-full text-[11px]">
                        <thead><tr className="bg-slate-50">{t.header.map((h, i) => <th key={i} className="table-cell">{h}</th>)}</tr></thead>
                        <tbody>
                          {t.rows.map((r) => (
                            <tr key={r.id} className="cursor-pointer hover:bg-indigo-50" onClick={() => show({ page: p.page_number, bbox: r.bbox, text: r.cells.join(' | ') })}>
                              {r.cells.map((c, i) => <td key={i} className="table-cell">{c}</td>)}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )))}
                </div>
              )
            )}

            {tab === 'flags' && (
              <div className="space-y-2 text-sm">
                {ex.warnings.length === 0 && ex.review_flags.length === 0 && ex.annotations.length === 0 && <Empty title="No warnings" />}
                {ex.warnings.map((w, i) => <div key={i} className="rounded border border-amber-300 bg-amber-50 p-2">⚠ {w}</div>)}
                {ex.annotations.map((f, i) => (
                  <div key={`a${i}`} className="rounded border border-blue-200 bg-blue-50 p-2">
                    ✎ {f.message}<SourceButton anchor={{ ...f, page: f.page }} onShow={(a) => show(a, 'border-blue-600 bg-blue-300/30')} />
                  </div>
                ))}
                {ex.review_flags.map((f, i) => (
                  <div key={`r${i}`} className="rounded border border-red-200 bg-red-50 p-2">
                    <b>Needs review ({f.type.replaceAll('_', ' ')})</b>: {f.message}
                    {f.ocr_candidate && <div className="text-xs text-slate-600">Machine guess withheld from the transcription: “{f.ocr_candidate}” (confidence {f.confidence})</div>}
                    <SourceButton anchor={{ page: f.page, bbox: f.bbox, text: f.message }} onShow={(a) => show(a, 'border-red-600 bg-red-300/30')} />
                  </div>
                ))}
              </div>
            )}

            {tab === 'status' && (
              <div className="space-y-1 text-sm">
                <div>Job attempts: {doc.job?.attempts}/{doc.job?.max_attempts} · searchable chunks: {doc.chunks.published} (generation {doc.chunks.published_generation ?? '—'})</div>
                <div className="text-xs text-slate-500">OCR pages: {ex.ocr_pages.length ? ex.ocr_pages.join(', ') : 'none (native text)'} · extraction time {ex.processing_seconds}s</div>
                {doc.events.map((e, i) => (
                  <div key={i} className="border-b border-slate-100 py-1 text-xs"><span className="text-slate-400">{new Date(e.at).toLocaleTimeString()}</span> <b>{e.event}</b> {e.detail}</div>
                ))}
              </div>
            )}

            {tab === 'json' && (
              <pre className="max-h-[70vh] overflow-auto rounded bg-slate-900 p-2 text-[11px] text-slate-100">
                {JSON.stringify({ ...ex, pages: ex.pages.map((p) => ({ ...p, lines: p.lines.slice(0, 5), note: `${p.lines.length} lines (truncated here; full data in Export JSON)` })) }, null, 2)}
              </pre>
            )}
          </div>
        </div>
      )}
      {!ex && doc.events && (
        <div className="card text-sm">
          <div className="label">Processing log</div>
          {doc.events.map((e, i) => <div key={i} className="text-xs"><b>{e.event}</b> {e.detail}</div>)}
        </div>
      )}
    </div>
  )
}
