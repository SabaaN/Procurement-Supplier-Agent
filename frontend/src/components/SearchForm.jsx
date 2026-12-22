import { useEffect, useState } from 'react'
import { ApiError, createSearch, getDeviceForm, getDevices } from '../api'
import { buildCriteria, errorSummary, fieldErrors } from '../criteria'
import FieldRow from './FieldRow'
import './SearchForm.css'

const CURRENCIES = ['PKR', 'USD', 'EUR', 'GBP', 'AED', 'CNY']

// "" = anywhere. The chosen country comes before the currency: searches aim at sellers there.
const SELLER_COUNTRIES = [
  ['', 'Any country'],
  ['Pakistan', 'Pakistan'],
  ['China', 'China'],
]
const COUNTRY_HELP = {
  Pakistan:
    'Only sellers that show they are in Pakistan: a .pk website, a Pakistani phone number, a price in PKR or an address in a Pakistani city.',
  China:
    'Only Chinese manufacturers and suppliers: a Chinese address, a +86 phone number, a .cn website, or Made-in-China.com, Alibaba and similar marketplaces.',
}

const SEARCH_MODES = [
  {
    key: 'quick',
    label: 'Quick',
    help: 'Quick: checks products from recent searches first, then one short web search (a second only if needed). At least 5 products.',
    time: 'Quick searches are often instant when recent results match, otherwise under a minute or two.',
  },
  {
    key: 'detailed',
    label: 'Detailed',
    help: 'Detailed: a fresh web search for current prices, reading more pages and more of each page, and searching again until at least 7 products are found. Slower, and uses more tokens.',
    time: 'A detailed search usually takes a few minutes.',
  },
]

export default function SearchForm({ onStarted }) {
  const [devices, setDevices] = useState([])
  const [device, setDevice] = useState('')
  const [form, setForm] = useState(null) // { key, label, fields } for the chosen device
  const [values, setValues] = useState({})
  const [levels, setLevels] = useState({})
  const [flexibleBudget, setFlexibleBudget] = useState(false)
  const [sellerCountry, setSellerCountry] = useState('')
  const [preferredBrand, setPreferredBrand] = useState('') // each device has its own brands: reset on change
  const [searchMode, setSearchMode] = useState('quick')
  const [currency, setCurrency] = useState('PKR')
  const [notes, setNotes] = useState('')
  const [errors, setErrors] = useState({})
  const [message, setMessage] = useState(null)
  const [submitting, setSubmitting] = useState(false)

  // The dropdown comes from the backend; the first enabled device is selected.
  useEffect(() => {
    getDevices()
      .then((list) => {
        setDevices(list)
        const first = list.find((d) => d.enabled)
        if (first) setDevice(first.key)
      })
      .catch((e) => setMessage(`Could not reach the server: ${e.message}`))
  }, [])

  // The inputs come from the backend too, per device.
  useEffect(() => {
    if (!device) return
    let cancelled = false
    setForm(null)
    setValues({})
    setPreferredBrand('')
    setLevels({})
    setFlexibleBudget(false)
    setErrors({})
    getDeviceForm(device)
      .then((f) => {
        if (cancelled) return
        setForm(f)
        // fields that start on a value, e.g. a NAS's Drives included: Diskless, Must have
        const start = f.fields.filter((x) => x.default != null)
        setValues(Object.fromEntries(start.map((x) => [x.name, x.default])))
        setLevels(Object.fromEntries(start.filter((x) => x.default_level).map((x) => [x.name, x.default_level])))
      })
      .catch((e) => !cancelled && setMessage(`Could not load the form: ${e.message}`))
    return () => {
      cancelled = true
    }
  }, [device])

  const setValue = (name, v) => {
    setValues((prev) => ({ ...prev, [name]: v }))
    setErrors((prev) => ({ ...prev, [name]: undefined }))
  }
  const setLevel = (name, level) => setLevels((prev) => ({ ...prev, [name]: level }))

  async function handleSubmit(e) {
    e.preventDefault()
    setErrors({})
    setMessage(null)
    setSubmitting(true)
    try {
      const criteria = buildCriteria({
        fields: form.fields,
        values,
        levels,
        currency,
        notes,
        flexibleBudget,
        sellerCountry,
        preferredBrand,
        searchMode,
      })
      const { id } = await createSearch(device, criteria)
            onStarted({ id, device, deviceLabel: form.label, fields: form.fields, criteria })
    } catch (err) {
      if (err instanceof ApiError && err.status === 422) {
        const found = fieldErrors(err.detail)
        setErrors(found)
        setMessage(errorSummary(found, form.fields))
      } else {
        setMessage(err.message)
      }
    } finally {
      setSubmitting(false)
    }
  }

  const specFields = form ? form.fields.filter((f) => f.has_required_toggle) : []
  // the preferred brand is shown with the search options, not with the budget
  const brandField = form ? form.fields.find((f) => f.name === 'preferred_brand') : null
  const budgetFields = form ? form.fields.filter((f) => !f.has_required_toggle && f.name !== 'preferred_brand') : []
  const rowProps = (f) => ({
    field: f,
    value: values[f.name],
    level: levels[f.name],
    error: errors[f.name],
    onChange: setValue,
    onLevel: setLevel,
  })

  return (
    <form className="card form" onSubmit={handleSubmit} noValidate>
      <div className="form__device">
        <span className="form__label" id="device-label">
          What are you looking for?
        </span>
        <div className="devices" role="radiogroup" aria-labelledby="device-label">
          {devices.map((d) => (
            <label
              key={d.key}
              className={`device${device === d.key ? ' device--on' : ''}${d.enabled ? '' : ' device--off'}`}
              title={d.enabled ? undefined : 'Coming soon'}
            >
              <input
                type="radio"
                name="device"
                value={d.key}
                checked={device === d.key}
                disabled={!d.enabled}
                onChange={() => setDevice(d.key)}
              />
              {d.label}
            </label>
          ))}
        </div>

        <div className="form__options">
          <label className="form__country">
            Seller country
            <select value={sellerCountry} onChange={(e) => setSellerCountry(e.target.value)}>
              {SELLER_COUNTRIES.map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {brandField && (
            <label className="form__country">
              Preferred brand
              <select value={preferredBrand} onChange={(e) => setPreferredBrand(e.target.value)}>
                <option value="">Any brand</option>
                {brandField.options.map((b) => (
                  <option key={b} value={b}>
                    {b}
                  </option>
                ))}
              </select>
            </label>
          )}
          <fieldset className="segmented">
            <legend>Search type</legend>
            {SEARCH_MODES.map((m) => (
              <label key={m.key} className="segmented__option">
                <input
                  type="radio"
                  name="search-mode"
                  value={m.key}
                  checked={searchMode === m.key}
                  onChange={() => setSearchMode(m.key)}
                />
                <span>{m.label}</span>
              </label>
            ))}
          </fieldset>
        </div>
        <p className="field__help form__optionhelp">{SEARCH_MODES.find((m) => m.key === searchMode).help}</p>
        {(sellerCountry || preferredBrand) && (
          <p className="field__help form__optionhelp">
            {preferredBrand &&
              `${preferredBrand} products are searched for and shown first; other brands still appear. `}
            {sellerCountry && `${COUNTRY_HELP[sellerCountry]} Prices are still shown in your currency. `}
          </p>
        )}
      </div>

      {!form && !message && <p className="muted">Loading form…</p>}

      {form && (
        <>
          <section className="form__section">
            <h2>Specifications</h2>
            <p className="form__lede">Fill in only what matters. Anything left blank is ignored.</p>
            <div className="form__grid">
              {specFields.map((f) => (
                <FieldRow key={f.name} {...rowProps(f)} />
              ))}
            </div>
          </section>

          <section className="form__section">
            <h2>Budget and quantity</h2>
            <div className="form__grid">
              <div className="field">
                <div className="field__head">
                  <label htmlFor="currency">Currency</label>
                </div>
                <select id="currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
                  {CURRENCIES.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              </div>
              {budgetFields.map((f) => (
                <FieldRow key={f.name} {...rowProps(f)} />
              ))}
            </div>
            {values.budget_max !== undefined && values.budget_max !== '' && (
              <label className="chip form__flexbudget">
                <input
                  type="checkbox"
                  checked={flexibleBudget}
                  onChange={(e) => setFlexibleBudget(e.target.checked)}
                />
                Flexible budget: also show products up to 15% over the maximum (flagged)
              </label>
            )}
            <p className="field__help form__budgethelp">
              Cheaper than the minimum is always fine; very cheap offers are flagged.
            </p>
          </section>

          <section className="form__section">
            <h2>Anything else?</h2>
            <textarea
              rows="3"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="e.g. must ship to Karachi, prefer authorised distributors"
            />
          </section>
        </>
      )}

      {message && (
        <p className="banner banner--error" role="alert">
          {message}
        </p>
      )}

      <div className="form__actions">
        <p className="muted">
          {SEARCH_MODES.find((m) => m.key === searchMode).time}
        </p>
        <button className="btn btn--primary" type="submit" disabled={!form || submitting}>
          {submitting ? 'Starting…' : 'Find products'}
        </button>
      </div>
    </form>
  )
}