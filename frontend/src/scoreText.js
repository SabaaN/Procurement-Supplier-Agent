// The explanation shown when hovering a match score (see backend/app/graph/scoring.py)

const WARNING_NAMES = {
  currency_unknown: 'currency not stated',
  price_missing: 'no price',
  price_not_found_on_page: 'no price',
}

function warningName(w) {
  return WARNING_NAMES[w] ?? w.replace(/_/g, ' ')
}

function count(n) {
  return Number.isInteger(n) ? String(n) : n.toFixed(1)
}

/** Lines explaining a product's score, or [] for results saved before scores were explained. */
export function scoreLines(p) {
  const d = p.score_detail
  if (!d || !d.basis) return []
  const lines = []
  if (d.basis === 'preferences') {
    let line = `Preferences: ${count(d.preferences_met)} of ${d.preferences_of} met`
    if (d.brand) line += ` (${d.brand_matched ? 'is' : 'not'} ${d.brand})`
    lines.push(line)
  } else {
    lines.push('No preferences set: ranked by price and page detail')
  }
  if (!d.price_known) {
    lines.push('Price: not on the page (counted as neutral)')
  } else {
    const above = d.price_above_cheapest ?? 0
    let line = above <= 0.005 ? 'Price: the cheapest result' : `Price: ${Math.round(above * 100)}% above the cheapest`
    if (d.within_budget === true) line += ', within budget'
    if (d.within_budget === false) line += ', over budget'
    lines.push(line)
  }
  const warnings = d.warnings ?? []
  lines.push(warnings.length ? `${warnings.length} warning${warnings.length > 1 ? 's' : ''}: ${warnings.map(warningName).join('; ')}` : 'No warnings')
  if (d.near_miss_penalty) lines.push(`Not an exact match: −${d.near_miss_penalty} points`)
  return lines
}

/** True when no product was scored against the buyer's preferences (none were set). */
export function rankedWithoutPreferences(products) {
  return products.length > 0 && products.every((p) => p.score_detail?.basis === 'price_and_detail')
}
