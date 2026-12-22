import { useState } from 'react'
import { createPortal } from 'react-dom'
import { downloadDatasheet } from '../api'
import { scoreLines } from '../scoreText'
import { companyName, daysAgo, hostname, mailtoUrl, money, safeUrl, scoreTone, shortDate, telUrl } from '../format'

/** "12% lower than on 3 Nov", with the last few prices on hover. */
function PriceChange({ product }) {
  const change = product.price_change
  if (!change) return null
  const down = change.pct < 0
  const history = (product.price_history || [])
    .map((pt) => `${shortDate(pt.seen_at)}: ${money(pt.price, pt.currency)}`)
    .join('\n')
  return (
    <div className={`price__change price__change--${down ? 'down' : 'up'}`} title={history || undefined}>
      {down ? '↓' : '↑'} {Math.abs(change.pct)}% {down ? 'lower' : 'higher'} than on {shortDate(change.since)}
    </div>
  )
}

/** Downloads the PDF through the backend; if that fails, says why and offers the original link. */
function DatasheetCell({ searchId, product }) {
  const [state, setState] = useState({ busy: false, error: null })
  const original = safeUrl(product.datasheet_url)
  if (!original) return <span className="muted">Not found</span>

  const download = async () => {
    setState({ busy: true, error: null })
    try {
      await downloadDatasheet(searchId, product.id)
      setState({ busy: false, error: null })
    } catch (e) {
      setState({ busy: false, error: e.message })
    }
  }

  return (
    <div className="datasheet">
      <button type="button" className="btn btn--sm" onClick={download} disabled={state.busy}>
        {state.busy ? 'Downloading…' : 'Download PDF'}
      </button>
      {state.error && (
        <span className="datasheet__error" role="alert">
          {state.error}
        </span>
      )}
      <a className="muted datasheet__link" href={original} target="_blank" rel="noreferrer noopener">
        {state.error ? 'Try opening it on the supplier site' : 'Open original'}
      </a>
    </div>
  )
}

function Meter({ value, tone }) {
  return (
    <div className="meter">
      <div className={`meter__fill meter__fill--${tone}`} style={{ width: `${Math.round(value * 100)}%` }} />
    </div>
  )
}

export default function ResultRow({ product: p, searchId, showShipping, currency, quantity, requestedAt, onQuote }) {
  const link = safeUrl(p.product_link || p.source_url)
  const mailto = mailtoUrl(p.email)
  const tel = telUrl(p.contact_no)
  const tone = scoreTone(p.match_score ?? 0)
  const why = scoreLines(p)
  const whyId = `why-${p.id ?? p.rank ?? p.source_url}`
  // the explanation is drawn on the page itself, not inside the table, so rows and scrolling can't cover or cut it
  const [whyAt, setWhyAt] = useState(null)
  const showWhy = (e) => {
    if (!why.length) return
    const r = e.currentTarget.getBoundingClientRect()
    const below = window.innerHeight - r.bottom > 150
    setWhyAt({
      left: Math.min(r.left + window.scrollX, window.scrollX + document.documentElement.clientWidth - 320),
      top: below ? r.bottom + window.scrollY + 8 : r.top + window.scrollY - 8,
      above: !below,
    })
  }
  const hideWhy = () => setWhyAt(null)
  const closeNotes = p.close_notes ?? []
  const misses = p.misses ?? []

  return (
    <tr className="row">

      <td className="cell cell--rank" data-label="Rank">
        {p.rank}
      </td>

      <td className="cell cell--product" data-label="">
        {link ? (
          <a className="product__title" href={link} target="_blank" rel="noreferrer noopener">
            {p.title}
          </a>
        ) : (
          <span className="product__title">{p.title}</span>
        )}
        {p.brand_preferred && <span className="product__brand">Preferred brand</span>}
        {(p.badges ?? []).map((b) => (
          <span key={b} className="product__badge">
            {b}
          </span>
        ))}
        {p.near_miss && misses.length > 0 && (
          <div className="nearmiss">Not an exact match: {misses.join('; ')}</div>
        )}
        {!p.near_miss && closeNotes.length > 0 && <div className="closenote">≈ {closeNotes.join('; ')}</div>}
      </td>

      <td className="cell cell--score" data-label="Match">
        <div
          className="score"
          tabIndex={why.length ? 0 : undefined}
          aria-describedby={why.length ? whyId : undefined}
          onMouseEnter={showWhy}
          onFocus={showWhy}
          onMouseLeave={hideWhy}
          onBlur={hideWhy}
        >
          <span className="score__num">{Math.round(p.match_score ?? 0)}</span>
          <Meter value={(p.match_score ?? 0) / 100} tone={tone} />
          {/* screen readers get the explanation through aria-describedby, even when it isn't shown */}
          {why.length > 0 && (
            <span id={whyId} className="visually-hidden">
              {why.join('. ')}
            </span>
          )}
        </div>
        {whyAt &&
          createPortal(
            <div className="score__why" role="tooltip" style={{ top: whyAt.top, left: whyAt.left, transform: whyAt.above ? 'translateY(-100%)' : undefined }} aria-hidden="true">
              {why.map((line) => (
                <div key={line}>{line}</div>
              ))}
            </div>,
            document.body,
          )}
      </td>

      <td className="cell cell--price" data-label="Price">
        {p.price_buyer != null ? (
          <>
            <div className="price__unit">{money(p.price_buyer, currency)}</div>
            {p.fx_rate && (
              <div className="muted price__note">
                {money(p.price, p.currency)} at {p.fx_rate}
              </div>
            )}
            {p.total_cost != null && quantity > 1 && (
              <div className="muted price__note">
                {quantity} units: {money(p.total_cost, currency)}
              </div>
            )}
          </>
        ) : p.price != null ? (
          <>
            <div className="price__unit">{money(p.price, p.currency)}</div>
            <div className="muted price__note">not converted</div>
          </>
        ) : (
          <span className="muted">No price found</span>
        )}
        <PriceChange product={p} />
        {p.from_catalog && p.checked_at && (
          <div className="muted price__note" title="Found by an earlier search. Tick 'Search the web again' to re-check.">
            Saved result, checked {daysAgo(p.checked_at)}
          </div>
        )}
      </td>

      <td className="cell cell--company" data-label="Company name">
        {companyName(p)}
      </td>

      <td className="cell cell--contact" data-label="Email">
        {p.email ? mailto ? <a href={mailto}>{p.email}</a> : p.email : <span className="muted">—</span>}
      </td>

      <td className="cell cell--contact cell--phone" data-label="Contact no">
        {p.contact_no ? tel ? <a href={tel}>{p.contact_no}</a> : p.contact_no : <span className="muted">—</span>}
      </td>

      <td className="cell cell--link" data-label="Product link">
        {link ? (
          <a href={link} target="_blank" rel="noreferrer noopener" title={link}>
            {hostname(link) || 'Open'} ↗
          </a>
        ) : (
          <span className="muted">—</span>
        )}
      </td>

      <td className="cell cell--datasheet" data-label="Datasheet">
        <DatasheetCell searchId={searchId} product={p} />
      </td>

      {showShipping && (
        <td className="cell cell--shipping" data-label="Shipping time">
          {p.shipping_time || <span className="muted">—</span>}
        </td>
      )}

      <td className="cell cell--vendor" data-label="Vendor">
        {p.vendor ? p.vendor : <span className="muted">Unknown</span>}
      </td>

      <td className="cell cell--quote" data-label="Quote">
        <div className="quote__cell">
          {requestedAt ? (
            <>
              <span className="quote__done">Requested {shortDate(requestedAt)}</span>
              <button type="button" className="quote__again" onClick={onQuote}>
                Ask again
              </button>
            </>
          ) : (
            <button type="button" className="btn btn--small" onClick={onQuote} aria-label={`Request a quote: ${p.title}`}>
              Request quote
            </button>
          )}
        </div>
      </td>
    </tr>
  )
}
