import { useEffect, useState } from 'react'
import { getResults } from '../api'

/** Loads the ranked products once the search has finished. */
export function useResults(searchId, streamStatus) {
  const [state, setState] = useState({ products: [], loading: false, error: null, duration: null })

  useEffect(() => {
    setState({ products: [], loading: false, error: null, duration: null })
    if (!searchId || (streamStatus !== 'done' && streamStatus !== 'failed')) return
    let cancelled = false
    setState((s) => ({ ...s, loading: true }))
    getResults(searchId)
      .then(
        (r) =>
          !cancelled &&
          setState({ products: r.products, loading: false, error: null, duration: r.search?.duration_seconds ?? null }),
      )
      .catch((e) => !cancelled && setState({ products: [], loading: false, error: e.message, duration: null }))
    return () => {
      cancelled = true
    }
  }, [searchId, streamStatus])

  return state
}
