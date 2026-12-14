import { useEffect, useState } from 'react'
import { formatDuration } from '../duration'
import { useSearchHistory } from '../hooks/useSearchHistory'
import './HistoryPanel.css'

const STATUS_LABEL = { done: 'Finished', failed: 'Failed', running: 'Running', pending: 'Running' }

function when(value) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  // "3 Dec 2026, 11:38 AM"
  const day = d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' })
  return `${day}, ${d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' })}`
}

export default function HistoryPanel({ open, onClose, onPick, currentId }) {
  const { items, loading, error, clearSearches } = useSearchHistory(open)
  const [clearing, setClearing] = useState(false)
  const [clearError, setClearError] = useState(null)

  async function handleClear() {
    setClearing(true)
    setClearError(null)
    try {
      await clearSearches()
    } catch (e) {
      setClearError(e.message)
    } finally {
      setClearing(false)
    }
  }

  // Esc closes the panel
  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  if (!open) return null

  return (
    <>
      <div className="drawer__backdrop" onClick={onClose} />
      <aside className="drawer" role="dialog" aria-label="Search history">
        <div className="drawer__head">
          <h2>Past searches</h2>
          <div className="drawer__actions">
            {items.length > 0 && (
              <button type="button" className="btn" onClick={handleClear} disabled={clearing || loading}>
                {clearing ? 'Clearing…' : 'Clear searches'}
              </button>
            )}
            <button type="button" className="btn" onClick={onClose}>Close</button>
          </div>
        </div>

        {loading && <p className="muted">Loading…</p>}
        {error && (
          <p className="banner banner--error" role="alert">
            {error}
          </p>
        )}
        {clearError && <p className="banner banner--error" role="alert">{clearError}</p>}
        {!loading && !error && items.length === 0 && <p className="muted">No searches yet.</p>}

        <ul className="history">
          {items.map((s) => {
            const status = s.status ?? ''
            const budget = s.criteria?.budget_max
            return (
              <li key={s.id}>
                <button
                  type="button"
                  className={`history__item${String(s.id) === String(currentId) ? ' history__item--current' : ''}`}
                  onClick={() => onPick(s.id)}
                >
                  <span className="history__top">
                    <strong>{s.device_label ?? 'Search'}</strong>
                    <span className={`history__status history__status--${status}`}>
                      {STATUS_LABEL[status] ?? status}
                    </span>
                  </span>
                  {s.specs && <span className="history__specs">{s.specs}</span>}
                  <span className="muted history__meta">
                    {when(s.created_at)}
                    {s.criteria?.search_mode && ` · ${s.criteria.search_mode === 'detailed' ? 'Detailed' : 'Quick'}`}
                    {budget != null && ` · budget up to ${budget} ${s.criteria?.currency ?? ''}`}
                    {s.product_count != null && ` · ${s.product_count} results`}
                    {formatDuration(s.duration_seconds) && ` · took ${formatDuration(s.duration_seconds)}`}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
      </aside>
    </>
  )
}
