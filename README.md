# Procurement & Supplier Agent

Finds industrial products for sale on the web, checks them against your specifications, and lists the best
matches with prices, supplier contacts, datasheets and where the seller is, ready to export to CSV.

You pick a device type, fill in only the specs that matter, and the agent searches the web, reads the
product pages, keeps what fits, and ranks it. It is built for buying in Pakistan, and can also search only
Chinese sellers.

## What it does

- **Searches the web for you.** It plans search queries from your specs (Tavily), downloads the pages and
  follows product links from shop category pages.
- **Reads product pages.** A Groq model reads each page and pulls out the specs; prices, contacts,
  datasheets, shipping time and the seller's country are read in plain Python.
- **Checks every spec.** Each spec is a **Must have**, **Flexible** (nearby values are fine) or **Nice to
  have**. Products that miss a must-have are dropped; if nothing matches fully, the closest products are
  shown instead.
- **Converts prices** to your currency and checks them against your budget, with an optional flexible budget.
- **Ranks results** by how well they match, how good the price is, and how complete the page was.
- **Shows what you need to buy:** company name, email, phone, product link, datasheet (PDF download),
  shipping time, the seller's country (Vendor) and a price change since the product was last seen.
- **Exports to CSV**, with every spec in its own column.
- **Seller country:** limit a search to sellers in Pakistan or in China. The country comes before your
  currency: a China search with a PKR budget still looks for Chinese suppliers, with prices shown in PKR.
- **Remembers what it found.** Products read in the last 7 days are checked first, so repeat searches are
  often instant and use no tokens. The **Suppliers** panel lists every seller found so far, and **Past
  searches** reopens earlier results.

## Device types

| Device | Specs you can set |
|---|---|
| Camera | resolution, frame rate, shutter, colour, scan type, sensor format, interface, lens mount, bit depth, hardware trigger |
| Encoder | type, resolution, multi-turn, output / interface, shaft and bore, housing diameter, supply voltage, max speed, IP rating |
| Photoelectric sensor | sensing method, distance, output, light-on / dark-on, light source, housing, connection, supply voltage, response time, IP rating |
| PLC | type, digital and analog inputs and outputs, output type, power supply, communication, high-speed counter, pulse outputs, expandable |
| QR code scanner | type, codes it must read, phone screens, interface, finest code, reading distance, IP rating |
| NVR | channels, camera resolution, bandwidth, PoE ports, HDD bays and size, compression, 4K HDMI, RAID, ONVIF, smart features, alarm I/O |
| Power supply | output voltage, current, power, input type, your input voltage, mounting, efficiency, IP rating |
| Network switch | Ethernet ports, port speed, PoE ports, PoE budget, SFP (fibre) ports, management, mounting, industrial grade, dual power input, ring redundancy |

Every device also has budget, currency, quantity and free-text notes. Adding a device type is one Python file
in `backend/app/devices/` (see [Adding a device type](#adding-a-device-type)).

## How a search works

```
your specs -> saved products from the last 7 days (enough matches? done)
           -> plan queries -> web search -> download pages -> read each page -> convert prices
           -> check specs and budget -> too few matches? widen the search (up to 3 attempts)
           -> rank -> results
```

Pages that are obviously not product pages, or from sellers outside the chosen country, are skipped before
the model reads them, to save tokens.

## Requirements

- Python 3.11 or newer
- Node.js 20.19+ or 22+ (for the Vite frontend)
- Two free API keys:
  - **Groq** (the model that reads pages): <https://console.groq.com>
  - **Tavily** (web search): <https://tavily.com>

## Setup

### 1. Backend

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

Create `backend/.env` with your keys:

```env
GROQ_API_KEY=your-groq-key
TAVILY_API_KEY=your-tavily-key

# optional: these are the defaults
GROQ_MODEL_SMALL=openai/gpt-oss-20b
GROQ_FALLBACK_MODEL=openai/gpt-oss-120b
```

`.env` is in `.gitignore`: never commit your keys.

Start the API:

```bash
uvicorn app.main:app --reload --port 8000
```

### 2. Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Open <http://localhost:5173>. The frontend sends `/api` requests to the backend on port 8000.

## Using it

1. Pick the device type at the top of the form.
2. Choose a **Seller country** if you only want sellers in Pakistan or China.
3. Fill in the specs you care about and set each one to Must have, Flexible or Nice to have. Leave the rest
   blank.
4. Add a budget and quantity if you have them, and click **Find products**.

A fresh web search usually takes 1 to 3 minutes; a repeat search answered from saved products is often
instant. Tick **Search the web again** to skip saved products and re-check prices.

Results show how long the search took. Use **Export CSV** to download them, **Suppliers** to browse every
seller found so far (with its own CSV export), and **Past searches** to reopen earlier results.

## Staying within Groq's free tier

On Groq's free tier, each model gets about 8,000 tokens a minute and 200,000 a day, and reading one page
takes about 3,000. The app is built around that:

- calls wait for room under the per-minute limit instead of failing, and spread across both models;
- model readings are cached for 7 days and pages for 24 hours, so repeat searches cost nothing;
- saved products answer repeat searches without any web search at all;
- obvious non-product pages are skipped before the model sees them;
- when a model's daily allowance runs out, the backup model takes over; when both are out, the search keeps
  what it has and says when to try again.

## Settings

Everything below is optional and goes in `backend/.env`. The defaults suit the free tier.

| Setting | Default | What it does |
|---|---|---|
| `GROQ_MODEL_SMALL` | `openai/gpt-oss-20b` | Model that plans queries and reads pages |
| `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-120b` | Backup model: used when the main one is at its limit |
| `GROQ_TOKENS_PER_MINUTE` | `8000` | Groq's per-minute limit per model; `0` turns pacing off (paid plans) |
| `GROQ_SPREAD_MODELS` | `1` | Use both models in turn for speed; `0` keeps the backup for the daily limit only |
| `GROQ_REASONING_EFFORT` | `low` | How much the model thinks before answering |
| `MAX_PAGES_PER_ATTEMPT` | `12` | Pages read per search attempt |
| `MAX_FOLLOWED_PER_ATTEMPT` | `12` | Product links followed from shop category pages |
| `MAX_PAGE_CHARS` | `6000` | Page text sent to the model; lower uses fewer tokens |
| `FETCH_WORKERS` / `FETCH_TIMEOUT` | `10` / `8` | Parallel downloads, and seconds to wait for a site |
| `FLEXIBLE_TOLERANCE` | `0.2` | How near a Flexible spec may be (20%: 5 MP accepts 4 MP) |
| `BUDGET_TOLERANCE` | `0.15` | How far over budget a flexible budget may go |
| `CLOSEST_MATCHES` | `5` | Products shown when nothing matches fully |
| `STRICT_REQUIREMENTS` | `0` | `1`: drop products whose page doesn't mention a must-have spec (by default they're kept, flagged and ranked lower) |
| `EXTRACTION_CACHE_DAYS` | `7` | How long a page's reading is reused |
| `CATALOG_FIRST` / `CATALOG_MAX_AGE_DAYS` | `1` / `7` | Check saved products first, and how old they may be |
| `SKIP_DOMAINS` | social media, Wikipedia... | Sites that never sell products: never read |

[backend/README.md](backend/README.md) explains each feature and setting in detail.

## Tests

```bash
cd backend
pytest -q
```

The tests use fake search results and fake model answers, so they need no API keys and use no tokens.

## Project layout

```
backend/
  app/
    main.py          the API: searches, results, CSV export, suppliers, datasheets
    devices/         one file per device type: specs, form fields, how pages are read and checked
    graph/           the search pipeline (LangGraph): plan, search, read, filter, rank
    services/        web search, page download, Groq calls, prices, contacts, seller country, memory
  tests/
frontend/
  src/
    components/      the search form, results table, Suppliers and Past searches panels
    hooks/           search progress and results
```

## Adding a device type

Create `backend/app/devices/<device>.py` with the device's criteria, spec, the fields the model fills in,
how Python normalises them, and the checks (copy `qr_scanner.py` or `nvr.py` as a starting point), then add
it to `DEVICES` in `backend/app/devices/__init__.py`. The search, filter, ranking, form, results and CSV pick
it up automatically; no frontend change is needed.

## Credits

Exchange rates by [Rates By Exchange Rate API](https://www.exchangerate-api.com). Web search by
[Tavily](https://tavily.com); page reading by models served on [Groq](https://groq.com).
