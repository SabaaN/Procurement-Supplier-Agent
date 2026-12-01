import './ProgressStrip.css'

// While a search runs: one spinner and "Working on it…". The step-by-step detail stays in the
// backend log. A failed search still shows its error, and a dropped connection says so.
export default function ProgressStrip({ stream }) {
  const { status, error, reconnecting } = stream

  if (status === 'done' && !error) return null

  return (
    <section className="card progress">
      {status !== 'done' && status !== 'failed' && (
        <div className="progress__working" role="status" aria-live="polite">
          <span className="loader" aria-hidden="true" />
          <span>{reconnecting ? 'Connection lost, reconnecting…' : 'Working on it…'}</span>
        </div>
      )}

      {(error || status === 'failed') && (
        <p className="banner banner--error" role="alert">
          {error || 'The search stopped before it finished. Please try again.'}
        </p>
      )}
    </section>
  )
}
