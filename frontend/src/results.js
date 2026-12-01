export const SORT_OPTIONS = [
  { key: 'rank', label: 'Rank' },
  { key: 'score', label: 'Match score' },
  { key: 'price', label: 'Price' },
  { key: 'supplier', label: 'Company' },
  { key: 'title', label: 'Name' },
]

const VALUE = {
  rank: (p) => p.rank,
  score: (p) => p.match_score,
  price: (p) => p.price_buyer,
  supplier: (p) => (p.company_name || p.supplier || '').toLowerCase() || null,
  title: (p) => (p.title || '').toLowerCase(),
}

/** Sorted copy. Missing values (e.g. no price) always go last, whichever direction. */
export function sortProducts(products, { key, dir }) {
  const get = VALUE[key]
  const factor = dir === 'asc' ? 1 : -1
  return [...products].sort((a, b) => {
    const x = get(a)
    const y = get(b)
    if (x == null && y == null) return 0
    if (x == null) return 1
    if (y == null) return -1
    return x < y ? -factor : x > y ? factor : 0
  })
}