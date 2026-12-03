import { useCallback, useEffect, useState } from 'react'
import { getDeviceForm, getSearch } from './api'
import HistoryPanel from './components/HistoryPanel'
import ProgressStrip from './components/ProgressStrip'
import ResultsTable from './components/ResultsTable'
import SearchForm from './components/SearchForm'
import SearchSummary from './components/SearchSummary'
import SuppliersPanel from './components/SuppliersPanel'
import { useHashRoute } from './hooks/useHashRoute'
import { useResults } from './hooks/useResults'
import { useSearchStream } from './hooks/useSearchStream'
import './App.css'

export default function App() {
  const [urlId, go] = useHashRoute()
  const [search, setSearch] = useState(null)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [suppliersOpen, setSuppliersOpen] = useState(false)
  const [loadError, setLoadError] = useState(null)

  const stream = useSearchStream(search ? search.id : null)
  const results = useResults(search ? search.id : null, stream.status)
  const finished = stream.status === 'done' || stream.status === 'failed'

  // The URL is the source of truth: whenever its id changes, show that search.
  useEffect(() => {
    setLoadError(null)
    if (urlId == null) {
      setSearch(null)
      return
    }
    if (search && String(search.id) === String(urlId)) return // already showing it
    let cancelled = false
    ;(async () => {
      try {
        const saved = await getSearch(urlId)
        const device = saved.device ?? saved.device_type
        const form = await getDeviceForm(device)
        if (cancelled) return
        setSearch({
          id: saved.id ?? urlId,
          device,
          deviceLabel: form.label ?? device,
          fields: form.fields,
          criteria: saved.criteria ?? saved.raw_criteria ?? {},
        })
      } catch (e) {
        if (cancelled) return
        setLoadError(`Could not open search #${urlId}: ${e.message}`)
        setSearch(null)
      }
    })()
    return () => {
      cancelled = true
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlId])

  // A new search from the form: remember it in the URL too.
  const started = useCallback(
    (s) => {
      setSearch(s)
      go(s.id)
    },
    [go],
  )

  const openFromHistory = (id) => {
    setHistoryOpen(false)
    go(id)
  }

  return (
    <div className="page">
      <div className="ambient-scene" aria-hidden="true">
        <span className="ambient-shape ambient-shape--ring" />
        <span className="ambient-shape ambient-shape--diamond" />
        <span className="ambient-shape ambient-shape--orb" />
        <span className="ambient-shape ambient-shape--grid" />
        <span className="ambient-shape ambient-shape--ring-small" />
        <span className="ambient-shape ambient-shape--square" />
        <span className="ambient-shape ambient-shape--triangle" />
        <span className="ambient-shape ambient-shape--plus" />
        <span className="ambient-shape ambient-shape--satellite" />
      </div>
      <header className="page__header">
        <div className="page__identity">
          <div className="brand-mark" aria-hidden="true"><span>◎</span></div>
          <div className="page__copy">
            <span className="eyebrow">Procurement intelligence · Pakistan</span>
          <h1>Procurement &amp; Supplier Agent</h1>
          <p>Find, compare and rank industrial devices against your requirements.</p>
          </div>
        </div>
        <nav className="page__actions" aria-label="Main navigation">
          <span className="live-pill"><i /> Live sourcing</span>
          <button type="button" className="btn btn--quiet" onClick={() => setSuppliersOpen(true)}>
            Suppliers
          </button>
          <button type="button" className="btn btn--quiet" onClick={() => setHistoryOpen(true)}>
            Past searches
          </button>
        </nav>
      </header>

      <main className="page__main">
        {loadError && (
          <p className="banner banner--error" role="alert">
            {loadError}
          </p>
        )}

        {search ? (
          <SearchSummary search={search} onNew={() => go(null)} />
        ) : (
          <SearchForm onStarted={started} />
        )}

        {search && <ProgressStrip stream={stream} />}

        {search && finished && (
          <ResultsTable search={search} results={results} />
        )}
      </main>

      <footer className="page__footer">
        <div className="footer__brand">
          <span className="footer__mark" aria-hidden="true">P</span>
          <div>
            <strong>Procurement &amp; Supplier Agent</strong>
            <span>Smarter sourcing starts here.</span>
          </div>
        </div>
        <div className="footer__meta">
          <span>Procurement intelligence</span>
          <i aria-hidden="true" />
          <span>Pakistan</span>
          <i aria-hidden="true" />
          <span>© {new Date().getFullYear()}</span>
        </div>
      </footer>

      <HistoryPanel
        open={historyOpen}
        onClose={() => setHistoryOpen(false)}
        onPick={openFromHistory}
        currentId={search ? search.id : null}
      />
      <SuppliersPanel open={suppliersOpen} onClose={() => setSuppliersOpen(false)} />
    </div>
  )
}
