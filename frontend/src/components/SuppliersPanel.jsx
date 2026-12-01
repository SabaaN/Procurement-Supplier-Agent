import { useEffect, useState } from 'react'
import { getDevices, getSuppliers, suppliersCsvUrl } from '../api'
import { mailtoUrl, safeUrl, shortDate, telUrl } from '../format'
import './HistoryPanel.css'
import './SuppliersPanel.css'

/** Every seller the agent has found across your searches, from the product memory. */
export default function SuppliersPanel({ open, onClose }) {
  const [devices, setDevices] = useState([])
  const [filters, setFilters] = useState({ q: '', device_type: '', country: '' })
  const [typed, setTyped] = useState({ q: '', country: '' })
  const [state, setState] = useState({ items: [], loading: false, error: null })

  // Esc closes the panel
  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open, onClose])

  useEffect(() => {
    if (open && devices.length === 0) getDevices().then(setDevices).catch(() => {})
  }, [open, devices.length])

  // typing waits a moment before searching
  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => ({ ...f, ...typed })), 250)
    return () => clearTimeout(t)
  }, [typed])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    setState((s) => ({ ...s, loading: true, error: null }))
    getSuppliers(filters)
      .then((r) => !cancelled && setState({ items: r.suppliers, loading: false, error: null }))
      .catch((e) => !cancelled && setState({ items: [], loading: false, error: e.message }))
    return () => {
      cancelled = true
    }
  }, [open, filters])

  if (!open) return null

  const label = Object.fromEntries(devices.map((d) => [d.key, d.label]))
  const filtering = filters.q || filters.device_type || filters.country
  const { items, loading, error } = state

  return (
    <>
      <div className="drawer__backdrop" onClick={onClose} />
      <aside className="drawer drawer--wide" role="dialog" aria-label="Suppliers">
        <div className="drawer__head">
          <h2>Suppliers</h2>
          <button type="button" className="btn" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="muted suppliers__intro">
          Every seller the agent has found in your searches, most often in your results first.
        </p>

        <div className="suppliers__filters">
          <input
            type="search"
            placeholder="Company or website"
            aria-label="Company or website"
            value={typed.q}
            onChange={(e) => setTyped((t) => ({ ...t, q: e.target.value }))}
          />
          <select
            aria-label="Device type"
            value={filters.device_type}
            onChange={(e) => setFilters((f) => ({ ...f, device_type: e.target.value }))}
          >
            <option value="">All devices</option>
            {devices.map((d) => (
              <option key={d.key} value={d.key}>
                {d.label}
              </option>
            ))}
          </select>
          <input
            type="search"
            placeholder="Country, e.g. Pakistan"
            aria-label="Country"
            value={typed.country}
            onChange={(e) => setTyped((t) => ({ ...t, country: e.target.value }))}
          />
          <a className="btn" href={suppliersCsvUrl(filters)} download>
            Export CSV
          </a>
        </div>

        {error && (
          <p className="banner banner--error" role="alert">
            {error}
          </p>
        )}
        {!error && !loading && items.length === 0 && (
          <p className="muted">
            {filtering
              ? 'No suppliers match these filters.'
              : 'No suppliers yet. Run a search, and the sellers it finds will appear here.'}
          </p>
        )}

        {items.length > 0 && (
          <>
            <p className="muted suppliers__count">
              {items.length} {items.length === 1 ? 'supplier' : 'suppliers'}
            </p>
            <ul className="suppliers">
              {items.map((s) => (
                <li key={s.domain} className="supplier">
                  <div className="supplier__top">
                    <div>
                      <div className="supplier__name">{s.name}</div>
                      <a href={safeUrl(s.website) ?? undefined} target="_blank" rel="noreferrer noopener">
                        {s.domain}
                      </a>
                    </div>
                    <div className="supplier__vendor">{s.vendor ?? <span className="muted">Country unknown</span>}</div>
                  </div>

                  <div className="supplier__facts">
                    <span>Sells {s.devices.map((d) => label[d] ?? d).join(', ')}</span>
                    <span>
                      {s.products} {s.products === 1 ? 'product' : 'products'} found
                    </span>
                    <span>
                      In results {s.times_shown} {s.times_shown === 1 ? 'time' : 'times'}
                    </span>
                    <span>Last seen {shortDate(s.last_seen)}</span>
                  </div>

                  {(s.emails.length > 0 || s.phones.length > 0) && (
                    <div className="supplier__contacts">
                      {s.emails.map((e) => {
                        const href = mailtoUrl(e)
                        return href ? (
                          <a key={e} href={href}>
                            {e}
                          </a>
                        ) : (
                          <span key={e}>{e}</span>
                        )
                      })}
                      {s.phones.map((ph) => {
                        const href = telUrl(ph)
                        return href ? (
                          <a key={ph} href={href}>
                            {ph}
                          </a>
                        ) : (
                          <span key={ph}>{ph}</span>
                        )
                      })}
                    </div>
                  )}

                  {s.examples.length > 0 && (
                    <ul className="supplier__examples">
                      {s.examples.map((x) => (
                        <li key={x.url}>
                          <a href={safeUrl(x.url) ?? undefined} target="_blank" rel="noreferrer noopener">
                            {x.title || x.url}
                          </a>
                        </li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </>
        )}
      </aside>
    </>
  )
}
