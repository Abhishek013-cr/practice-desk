import { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorBox, Spinner } from './ui'

// Shows one page of the ORIGINAL document (rendered server-side after an authorisation check)
// with highlighted regions. Boxes are normalised [x0, y0, x1, y1] in 0..1 page coordinates.
export default function PageViewer({ workspaceId, documentId, page, highlights = [], pageCount, onPageChange, maxHeight = '75vh' }) {
  const [url, setUrl] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let revoked = null
    let cancelled = false
    setUrl(null)
    setError(null)
    api
      .blob(`/api/workspaces/${workspaceId}/documents/${documentId}/pages/${page}/image`)
      .then((b) => {
        if (cancelled) return
        revoked = URL.createObjectURL(b)
        setUrl(revoked)
      })
      .catch((e) => !cancelled && setError(e))
    return () => {
      cancelled = true
      if (revoked) URL.revokeObjectURL(revoked)
    }
  }, [workspaceId, documentId, page])

  return (
    <div>
      {pageCount > 1 && onPageChange && (
        <div className="mb-2 flex items-center gap-2 text-sm">
          <button className="btn-secondary" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>‹ Prev</button>
          <span>Page {page} of {pageCount}</span>
          <button className="btn-secondary" disabled={page >= pageCount} onClick={() => onPageChange(page + 1)}>Next ›</button>
        </div>
      )}
      <ErrorBox error={error} />
      {!url && !error && <Spinner label="Rendering page…" />}
      {url && (
        <div className="overflow-auto rounded border border-slate-200 bg-slate-100" style={{ maxHeight }}>
          <div className="relative inline-block w-full">
            <img src={url} alt={`Page ${page}`} className="block w-full" />
            {highlights.map((h, i) =>
              h.bbox ? (
                <div
                  key={i}
                  title={h.label || ''}
                  className={`absolute rounded-sm border-2 ${h.color || 'border-amber-500 bg-amber-300/30'}`}
                  style={{
                    left: `${h.bbox[0] * 100}%`,
                    top: `${h.bbox[1] * 100}%`,
                    width: `${(h.bbox[2] - h.bbox[0]) * 100}%`,
                    height: `${(h.bbox[3] - h.bbox[1]) * 100}%`,
                  }}
                  ref={(el) => i === 0 && h.scroll && el && el.scrollIntoView({ block: 'center' })}
                />
              ) : null,
            )}
          </div>
        </div>
      )}
    </div>
  )
}

export async function openOriginal(workspaceId, documentId) {
  // fetch with the bearer token, then open as a blob URL (direct links need auth and are rejected)
  const b = await api.blob(`/api/workspaces/${workspaceId}/documents/${documentId}/file`)
  const url = URL.createObjectURL(b)
  window.open(url, '_blank', 'noopener')
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
