import { useMemo, useState } from 'react'
import { formatDuration } from '../duration'
import { exportUrl } from '../api'
import { loadRequested, markRequested, requestedAt } from '../quote'
import QuoteDialog from './QuoteDialog'
import { SORT_OPTIONS, sortProducts } from '../results'
import ResultRow from './ResultRow'
import { rankedWithoutPreferences } from '../scoreText'
import './ResultsTable.css'

const HEADERS = [
  { key: 'rank', label: '#' },
  { key: 'title', label: 'Product' },
  { key: 'score', label: 'Match' },
  { key: 'price', label: 'Price' },
  { key: 'supplier', label: 'Company name' },
]
const DEFAULT_DIR = { score: 'desc' } // best first; everything else starts ascending

export default function ResultsTable({ search, results }) {
  const { products, loading, error } = results
  const took = formatDuration(results.duration)
  const [sort, setSort] = useState({ key: 'rank', dir: 'asc' })
  const [quoteFor, setQuoteFor] = useState(null) // the product whose quote request is open
  const [requested, setRequested] = useState(loadRequested)

  const shown = useMemo(() => sortProducts(products, sort), [products, sort])
  const currency = search.criteria.currency
  const quantity = search.criteria.quantity ?? 1
  const converted = products.some((p) => p.fx_rate)

  const toggleSort = (key) =>
    setSort((s) =>
      s.key === key ? { key, dir: s.dir === 'asc' ? 'desc' : 'asc' } : { key, dir: DEFAULT_DIR[key] ?? 'asc' },
    )
  const ariaSort = (key) => (sort.key !== key ? 'none' : sort.dir === 'asc' ? 'ascending' : 'descending')

  if (loading) return <section className="card muted">Loading results…</section>

  const showShipping = products.some((p) => p.shipping_time)

  return (
    <section className="results">
      {error && (
        <p className="banner banner--error" role="alert">
          {error}
        </p>
      )}

      {products.length === 0 ? (
        !error && (
          <div className="card">
            <strong>No products found.</strong>
            <p className="muted">
              The agent couldn't read any matching product pages. Try marking specs as Flexible, or setting a
              flexible budget.
            </p>
            {took && <p className="results__time">Time taken for results: {took}</p>}
          </div>
        )
      ) : (
        <>
          {products.every((p) => p.near_miss) && (
            <div className="banner banner--warn" role="status">
              <strong>No exact matches – these are the closest options.</strong> Each one says what it misses.
              Mark that spec as Flexible, or widen the budget, to search around it.
            </div>
          )}
          {products.some((p) => p.near_miss) && !products.every((p) => p.near_miss) && (
            <div className="banner banner--warn" role="status">
              <strong>
                {products.filter((p) => !p.near_miss).length} exact{' '}
                {products.filter((p) => !p.near_miss).length === 1 ? 'match' : 'matches'}, plus the closest options.
              </strong>{' '}
              Products marked "Not an exact match" say what they miss.
            </div>
          )}
          <div className="results__toolbar">
            <div>
              <h2 className="results__title">
                {products.length} {products.length === 1 ? 'product' : 'products'}
              </h2>
              {took && <p className="results__time">Time taken for results: {took}</p>}
            </div>

            {/* phones have no clickable headers, so they sort from here */}
            <label className="sortpick">
              Sort by
              <select
                value={`${sort.key}:${sort.dir}`}
                onChange={(e) => {
                  const [key, dir] = e.target.value.split(':')
                  setSort({ key, dir })
                }}
              >
                {SORT_OPTIONS.flatMap((o) => [
                  <option key={`${o.key}:asc`} value={`${o.key}:asc`}>{`${o.label} (low to high)`}</option>,
                  <option key={`${o.key}:desc`} value={`${o.key}:desc`}>{`${o.label} (high to low)`}</option>,
                ])}
              </select>
            </label>

            <a className="btn results__export" href={exportUrl(search.id)} download>
              Export CSV
            </a>
          </div>

          {/* shown only when at least one result states a shipping time (read from the page, no model call) */}
          {rankedWithoutPreferences(products) && (
            <p className="table__note">
              No preferences or preferred brand were set, so the score ranks products by price and page detail,
              not by how well they match. Hover a score to see what it is made of.
            </p>
          )}
          <div className="card table-card">
            <table className="table">
              <thead>
                <tr>
                  {HEADERS.slice(0, 2).map((h) => (
                    <th key={h.key} aria-sort={ariaSort(h.key)}>
                      <button type="button" className="th-btn" onClick={() => toggleSort(h.key)}>
                        {h.label}
                        {sort.key === h.key && <span aria-hidden="true">{sort.dir === 'asc' ? ' ▲' : ' ▼'}</span>}
                      </button>
                    </th>
                  ))}
                  {HEADERS.slice(2).map((h) => (
                    <th key={h.key} aria-sort={ariaSort(h.key)}>
                      <button type="button" className="th-btn" onClick={() => toggleSort(h.key)}>
                        {h.label}
                        {sort.key === h.key && <span aria-hidden="true">{sort.dir === 'asc' ? ' ▲' : ' ▼'}</span>}
                      </button>
                    </th>
                  ))}
                  <th>Email</th>
                  <th>Contact no</th>
                  <th>Product link</th>
                  <th>Datasheet</th>
                  {showShipping && <th>Shipping time</th>}
                  <th>Vendor</th>
                  <th>Quote</th>
                </tr>
              </thead>
              <tbody>
                {shown.map((p) => (
                  <ResultRow
                    key={p.id}
                    product={p}
                    searchId={search.id}
                    showShipping={showShipping}
                    currency={currency}
                    quantity={quantity}
                    requestedAt={requestedAt(requested, p)}
                    onQuote={() => setQuoteFor(p)}
                  />
                ))}
              </tbody>
            </table>
            {quoteFor && (
              <QuoteDialog
                product={quoteFor}
                products={products}
                search={search}
                onClose={() => setQuoteFor(null)}
                onSent={(asked) => setRequested(markRequested(asked))}
              />
            )}
          </div>

          {/* {converted && (
            <p className="muted results__credit">
              Exchange rates by <a href="https://www.exchangerate-api.com">Rates By Exchange Rate API</a>.
            </p>
          )} */}
        </>
      )}
    </section>
  )
}