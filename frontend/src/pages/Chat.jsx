import { useCallback, useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'
import { api } from '../api'
import PageViewer, { openOriginal } from '../components/PageViewer'
import { Empty, ErrorBox, Modal, Spinner } from '../components/ui'

function AnswerText({ text, onCite }) {
  // render "[n]" markers as clickable citation chips; keep line breaks
  return (
    <div className="whitespace-pre-wrap text-sm leading-relaxed">
      {text.split(/(\[\d+\])/g).map((part, i) => {
        const m = part.match(/^\[(\d+)\]$/)
        return m ? (
          <button key={i} className="mx-0.5 rounded bg-indigo-100 px-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-200" onClick={() => onCite(Number(m[1]))}>[{m[1]}]</button>
        ) : <span key={i}>{part}</span>
      })}
    </div>
  )
}

export default function Chat() {
  const { workspaceId } = useParams()
  const [sessions, setSessions] = useState(null)
  const [active, setActive] = useState(null)
  const [messages, setMessages] = useState([])
  const [docs, setDocs] = useState([])
  const [filter, setFilter] = useState('')
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(null)
  const [citation, setCitation] = useState(null)
  const bottom = useRef(null)

  const loadSessions = useCallback(async () => {
    const s = await api.get(`/api/workspaces/${workspaceId}/chats`)
    setSessions(s)
    return s
  }, [workspaceId])

  // switching client workspace resets everything: chat context is never carried across clients
  useEffect(() => {
    setActive(null)
    setMessages([])
    setFilter('')
    setSessions(null)
    setError(null)
    loadSessions().then((s) => s[0] && setActive(s[0].id)).catch(setError)
    api.get(`/api/workspaces/${workspaceId}/documents`).then(setDocs).catch(() => setDocs([]))
  }, [workspaceId, loadSessions])

  useEffect(() => {
    if (!active) return
    api.get(`/api/workspaces/${workspaceId}/chats/${active}/messages`).then(setMessages).catch(setError)
  }, [active, workspaceId])

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: 'smooth' }) }, [messages])

  const newChat = async () => {
    const s = await api.post(`/api/workspaces/${workspaceId}/chats`, {})
    await loadSessions()
    setActive(s.id)
    setMessages([])
    return s.id
  }

  const ask = async (e) => {
    e?.preventDefault()
    if (!question.trim()) return
    setBusy(true)
    setError(null)
    try {
      const sid = active || (await newChat())
      const q = question
      setMessages((m) => [...m, { id: `tmp-${Date.now()}`, role: 'user', content: q, payload: { document_id: filter || null } }])
      setQuestion('')
      const reply = await api.post(`/api/workspaces/${workspaceId}/chats/${sid}/messages`, { question: q, document_id: filter || null })
      setMessages((m) => [...m, reply])
      loadSessions()
    } catch (err) {
      setError(err)
    } finally {
      setBusy(false)
    }
  }

  const ready = docs.filter((d) => d.status === 'ready')
  const processing = docs.filter((d) => d.status === 'queued' || d.status === 'processing')
  const docName = (id) => docs.find((d) => d.id === id)?.filename || 'a document'

  return (
    <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
      <aside className="card h-fit space-y-2 p-3">
        <button className="btn-primary w-full justify-center" onClick={() => newChat().catch(setError)}>New chat</button>
        {!sessions ? <Spinner /> : sessions.length === 0 ? <p className="text-xs text-slate-500">No chats yet in this client.</p> : sessions.map((s) => (
          <button key={s.id} onClick={() => setActive(s.id)} className={`block w-full truncate rounded px-2 py-1 text-left text-sm ${active === s.id ? 'bg-indigo-50 font-semibold text-indigo-700' : 'hover:bg-slate-50'}`}>{s.title === 'New chat' ? 'Untitled chat' : s.title}</button>
        ))}
        <p className="pt-2 text-[11px] text-slate-400">Chats are private to you and to this client workspace.</p>
      </aside>

      <section className="card flex min-h-[70vh] flex-col">
        <div className="mb-2 flex flex-wrap items-center gap-2 text-sm">
          <label className="label mb-0" htmlFor="docfilter">Ask about</label>
          <select id="docfilter" className="input w-auto" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">All Ready documents in this client ({ready.length})</option>
            {ready.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}
          </select>
          {processing.length > 0 && <span className="text-xs text-amber-700">{processing.length} document(s) still processing — not searchable until Ready; answers use Ready documents only.</span>}
        </div>

        <div className="flex-1 space-y-3 overflow-y-auto">
          {messages.length === 0 && (
            <Empty title="Ask a plain-language question">
              Answers quote the indexed documents with page citations. If the documents do not support an answer you will see “Not found in the indexed documents.”
            </Empty>
          )}
          {messages.map((m) => m.role === 'user' ? (
            <div key={m.id} className="ml-auto max-w-[85%] rounded-lg bg-indigo-600 px-3 py-2 text-sm text-white">
              {m.content}
              {m.payload?.document_id && <div className="text-[11px] opacity-80">about: {docName(m.payload.document_id)}</div>}
            </div>
          ) : (
            <div key={m.id} className="max-w-[95%] rounded-lg border border-slate-200 bg-white px-3 py-2" data-testid="answer">
              <AnswerText text={m.content} onCite={(n) => setCitation(m.payload.citations.find((c) => c.n === n))} />
              {m.payload?.citations?.length > 0 && (
                <div className="mt-2 space-y-1 border-t border-slate-100 pt-2">
                  {m.payload.citations.map((c) => (
                    <button key={c.n} onClick={() => setCitation(c)} className="block w-full rounded px-1 text-left text-xs hover:bg-indigo-50" data-testid="citation">
                      <b className="text-indigo-700">[{c.n}]</b> {c.filename} · page {c.page}{c.section ? ` · ${c.section}` : ''}
                      <div className="truncate text-slate-500">“{c.text}”</div>
                    </button>
                  ))}
                </div>
              )}
              {m.payload?.meta && (
                <div className="mt-1 flex flex-wrap gap-2 text-[11px] text-slate-400">
                  <span className={`rounded px-1 font-semibold ${m.payload.meta.cache === 'HIT' ? 'bg-emerald-100 text-emerald-800' : 'bg-slate-100 text-slate-600'}`} data-testid="cache-badge">cache {m.payload.meta.cache}</span>
                  <span>{m.payload.meta.latency_ms} ms</span>
                  <span>index v{m.payload.meta.index_version}</span>
                  <span>mode {m.payload.mode}</span>
                </div>
              )}
            </div>
          ))}
          {busy && <Spinner label="Searching the indexed documents…" />}
          <div ref={bottom} />
        </div>

        <ErrorBox error={error} />
        <form onSubmit={ask} className="mt-2 flex gap-2">
          <input className="input" value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="e.g. Who supplied the steel, and what GSTIN belongs to the manufacturer?" aria-label="Question" />
          <button className="btn-primary" disabled={busy || !question.trim()}>Ask</button>
        </form>
      </section>

      {citation && (
        <Modal wide title={`[${citation.n}] ${citation.filename} — page ${citation.page}`} onClose={() => setCitation(null)}>
          <div className="grid gap-4 md:grid-cols-[1fr_320px]">
            <PageViewer workspaceId={workspaceId} documentId={citation.document_id} page={citation.page} highlights={[{ bbox: citation.bbox, scroll: true }]} maxHeight="70vh" />
            <div className="space-y-2 text-sm">
              {citation.section && <div><div className="label">Section</div>{citation.section}</div>}
              <div><div className="label">Cited passage</div><div className="rounded bg-amber-50 p-2">{citation.text}</div></div>
              {citation.context && <div><div className="label">Surrounding context</div><div className="whitespace-pre-wrap rounded bg-slate-50 p-2 text-xs">{citation.context}</div></div>}
              <button className="btn-secondary" onClick={() => openOriginal(workspaceId, citation.document_id).catch(setError)}>Open original file</button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  )
}
