import { useEffect, useMemo, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import {
  buildQuote,
  firstEmail,
  loadDetails,
  mailtoHref,
  sameSupplier,
  saveDetails,
  whatsappHref,
  whatsappNumber,
} from '../quote'
import './QuoteDialog.css'

/** A quote request to one supplier: the email is written here and sent from the buyer's own email app
 *  (or WhatsApp). Nothing is sent by this app. */
export default function QuoteDialog({ product, products, search, onClose, onSent }) {
  const others = useMemo(() => sameSupplier(product, products).filter((p) => p !== product), [product, products])
  const [extra, setExtra] = useState(() => new Set())
  const [me, setMe] = useState(loadDetails)
  const [detailsOpen, setDetailsOpen] = useState(() => !loadDetails().name)
  const [edited, setEdited] = useState(null) // { subject, body } once the buyer types in them
  const [copied, setCopied] = useState(false)
  const dialog = useRef(null)

  const chosen = [product, ...others.filter((p) => extra.has(p))]
  const draft = buildQuote({
    products: chosen,
    criteria: search.criteria,
    fields: search.fields,
    quantity: search.criteria.quantity,
    me,
  })
  const subject = edited?.subject ?? draft.subject
  const body = edited?.body ?? draft.body
  const to = firstEmail(product.email)
  const wa = whatsappNumber(product.contact_no)

  useEffect(() => {
    dialog.current?.focus()
    const onKey = (e) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  const setDetail = (key, value) => {
    const next = { ...me, [key]: value }
    setMe(next)
    saveDetails(next)
    setEdited(null) // the signature changed: rebuild the message
  }

  const toggleExtra = (p) => {
    setExtra((prev) => {
      const next = new Set(prev)
      next.has(p) ? next.delete(p) : next.add(p)
      return next
    })
    setEdited(null)
  }

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`${subject}\n\n${body}`)
      setCopied(true)
      onSent(chosen)
      setTimeout(() => setCopied(false), 2000)
    } catch {
      setCopied(false)
    }
  }

  // drawn on the page itself, so no card's styling can clip or move it
  return createPortal(
    <>
      <div className="dialog__backdrop" onClick={onClose} />
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="quote-title" tabIndex={-1} ref={dialog}>
        <div className="dialog__head">
          <h2 id="quote-title">Request a quote</h2>
          <button type="button" className="btn btn--quiet" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="muted dialog__lede">
          Opens in your own email app, ready to send. Nothing is sent until you press Send there.
        </p>

        <div className="quote__to">
          <span className="quote__label">To</span>
          {to ? <span>{to}</span> : <span className="muted">No email found on the page: copy the message instead.</span>}
        </div>

        {others.length > 0 && (
          <fieldset className="quote__others">
            <legend className="quote__label">Also ask this supplier about</legend>
            {others.map((p) => (
              <label key={p.source_url || p.title} className="chip">
                <input type="checkbox" checked={extra.has(p)} onChange={() => toggleExtra(p)} />
                {p.title}
              </label>
            ))}
          </fieldset>
        )}

        <details className="quote__details" open={detailsOpen} onToggle={(e) => setDetailsOpen(e.currentTarget.open)}>
          <summary>Your details{me.name ? `: ${[me.name, me.company].filter(Boolean).join(', ')}` : ''}</summary>
          <p className="muted">Added to the end of every quote request. Saved in this browser only.</p>
          <div className="quote__grid">
            {[
              ['name', 'Your name'],
              ['company', 'Company'],
              ['city', 'City (for delivery)'],
              ['phone', 'Phone'],
            ].map(([key, label]) => (
              <label key={key} className="quote__field">
                {label}
                <input type="text" value={me[key]} onChange={(e) => setDetail(key, e.target.value)} />
              </label>
            ))}
          </div>
        </details>

        <label className="quote__field">
          Subject
          <input type="text" value={subject} onChange={(e) => setEdited({ subject: e.target.value, body })} />
        </label>
        <label className="quote__field">
          Message
          <textarea rows={14} value={body} onChange={(e) => setEdited({ subject, body: e.target.value })} />
        </label>
        <p className="muted quote__note">Your budget is never included. Edit anything before sending.</p>

        <div className="dialog__actions">
          {to && (
            <a className="btn btn--primary" href={mailtoHref(to, subject, body)} onClick={() => onSent(chosen)}>
              Open in email app
            </a>
          )}
          {wa && (
            <a
              className="btn"
              href={whatsappHref(wa, subject, body)}
              target="_blank"
              rel="noreferrer noopener"
              onClick={() => onSent(chosen)}
            >
              WhatsApp
            </a>
          )}
          <button type="button" className={`btn${to ? '' : ' btn--primary'}`} onClick={copy}>
            {copied ? 'Copied' : 'Copy message'}
          </button>
        </div>
      </div>
    </>,
    document.body,
  )
}
