// Quote requests: a ready-to-send email (or WhatsApp message) to a supplier, built from a template.
// Nothing is sent from here: the buyer's own email app or WhatsApp opens with the message filled in.
// The budget is never put in the message.

const STORE_DETAILS = 'procurement-quote-details'
const STORE_REQUESTED = 'procurement-quote-requested'

const number = (n) => (Number.isInteger(n) ? n.toLocaleString() : String(n))

/** The first email address in a cell like "sales@a.com; info@a.com". */
export function firstEmail(text) {
  const m = String(text || '').match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i)
  return m ? m[0] : null
}

/** A Pakistani mobile number in international form for wa.me ("923001234567"), or null.
 *  '+92 300 1234567', '0092-300-1234567' and '0300 1234567' all work; landlines don't. */
export function whatsappNumber(text) {
  for (const part of String(text || '').split(/[;,/]|\s{2,}/)) {
    const digits = part.replace(/[^\d+]/g, '').replace(/^\+/, '').replace(/^00/, '')
    if (/^923\d{9}$/.test(digits)) return digits
    if (/^03\d{9}$/.test(digits)) return `92${digits.slice(1)}`
  }
  return null
}

/** The specs the buyer asked for, one line each: "Output current: at least 10 A". */
export function specLines(criteria, fields) {
  const lines = []
  for (const f of fields || []) {
    const c = criteria?.[f.name]
    if (!f.has_required_toggle || !c || c.value === undefined || c.value === null || c.value === '') continue
    let value
    if (f.kind === 'number') {
      const bound = f.name.startsWith('min_') ? 'at least ' : f.name.startsWith('max_') ? 'at most ' : ''
      value = `${c.flexible ? 'about ' : bound}${number(c.value)}${f.unit ? ` ${f.unit}` : ''}`
    } else if (f.kind === 'multiselect') {
      value = c.value.join(', ')
    } else if (f.kind === 'toggle') {
      value = 'yes'
    } else {
      value = String(c.value)
    }
    const preferred = !c.required && !c.flexible ? ' (preferred)' : ''
    lines.push(`${f.label}: ${value}${preferred}`)
  }
  return lines
}

/** { subject, body } for one or more products from the same supplier. me: { name, company, city, phone }. */
export function buildQuote({ products, criteria, fields, quantity, me = {} }) {
  const qty = quantity || 1
  const first = products[0] || {}
  const subject =
    products.length === 1
      ? `Quotation request: ${first.title || 'your product'} (qty ${number(qty)})`
      : `Quotation request: ${products.length} items`
  const company = first.company_name || first.supplier
  const items = products
    .map((p, i) => {
      const lines = [`${products.length > 1 ? `${i + 1}. ` : ''}${p.title || 'Product'}`]
      if (p.part_number) lines.push(`   Model: ${p.part_number}`)
      const link = p.product_link || p.source_url
      if (link) lines.push(`   Link: ${link}`)
      lines.push(`   Quantity: ${number(qty)}`)
      return lines.join('\n')
    })
    .join('\n\n')
  const specs = specLines(criteria, fields)
  const delivery = me.city ? `Delivery cost and time to ${me.city}` : 'Delivery cost and time to our location'
  const signature = [me.name, me.company, me.city, me.phone].filter(Boolean)

  const body = [
    `Dear ${company || 'Sir / Madam'},`,
    '',
    `We would like a quotation for the following${products.length > 1 ? ' items' : ''}:`,
    '',
    items,
    ...(specs.length ? ['', 'Our requirements:', ...specs.map((s) => `- ${s}`)] : []),
    '',
    'Please include:',
    '- Unit price, and any discount for quantity',
    '- Availability and lead time',
    `- ${delivery}`,
    '- Payment terms and how long the quotation is valid',
    '',
    'Thank you,',
    ...(signature.length ? signature : ['']),
  ]
  return { subject, body: body.join('\n').trimEnd() }
}

export const mailtoHref = (to, subject, body) =>
  `mailto:${encodeURIComponent(to)}?subject=${encodeURIComponent(subject)}&body=${encodeURIComponent(body)}`

export const whatsappHref = (number, subject, body) =>
  `https://wa.me/${number}?text=${encodeURIComponent(`${subject}\n\n${body}`)}`

/** Products in the results from the same supplier: same email, or else the same website. */
export function sameSupplier(product, products) {
  const email = firstEmail(product.email)?.toLowerCase()
  const host = (u) => {
    try {
      return new URL(u).hostname.replace(/^www\./, '')
    } catch {
      return null
    }
  }
  const site = host(product.source_url)
  return products.filter((p) => {
    const e = firstEmail(p.email)?.toLowerCase()
    return email ? e === email : site && host(p.source_url) === site
  })
}

// ---- remembered in this browser: the buyer's details, and which products were asked about ----

function read(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback
  } catch {
    return fallback
  }
}

function write(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value))
  } catch {
    // storage unavailable: it still works for this visit
  }
}

export const loadDetails = () => read(STORE_DETAILS, { name: '', company: '', city: '', phone: '' })
export const saveDetails = (me) => write(STORE_DETAILS, me)

const keyOf = (p) => p.product_link || p.source_url || p.title
export const loadRequested = () => read(STORE_REQUESTED, {})

/** Remember that these products were asked about today; returns the updated map. */
export function markRequested(products) {
  const all = { ...loadRequested() }
  const today = new Date().toISOString()
  for (const p of products) all[keyOf(p)] = today
  write(STORE_REQUESTED, all)
  return all
}

export const requestedAt = (requested, p) => requested[keyOf(p)] || null
