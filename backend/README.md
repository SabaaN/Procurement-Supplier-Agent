# Procurement & Supplier Agent: backend

## Setup

```bash
cd backend
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run

```bash
pytest -v          # unit tests (graph tests need langgraph)
python run_demo.py # one camera search through the stub graph
```

## Layout

```
app/devices/   what each device type is: criteria, spec, form fields (+ registry)
app/graph/     state, nodes (plain functions), build.py (LangGraph wiring), progress events
tests/
```

## Quick and Detailed search

The buyer picks one on the form; Quick is the default (`DEFAULT_SEARCH_MODE`).

| | Quick | Detailed |
|---|---|---|
| Saved products (last 7 days) | checked first; often instant | skipped: always a fresh web search |
| Attempts | 1, plus 1 more if needed to show 5 products | up to 3, plus 2 more if needed to show 7 products |
| Web searches per attempt | 3 | 3 to 5 |
| Pages read per attempt | up to 8, no followed links | up to 12, plus 12 followed product links |
| Page text sent to the model | 6,000 characters | 10,000 characters |
| Products shown (at least) | 5 | 7 |
| Time limit per page download | 5 seconds | 8 seconds |
| Time limit for all of an attempt's downloads | 12 seconds | 20 seconds |

Quick's limits are set with `QUICK_MIN_RESULTS`, `QUICK_MAX_ATTEMPTS`, `QUICK_MAX_ATTEMPTS_FOR_MIN`, `QUICK_QUERIES`,
`QUICK_MAX_PAGES`, `QUICK_MAX_FOLLOWED`, `QUICK_PAGE_CHARS` and `QUICK_SEARCH_DEPTH`. Detailed uses the settings
in the table below, plus `DETAILED_PAGE_CHARS` (10000) and `DETAILED_SEARCH_DEPTH` (`basic`; `advanced` costs
2 Tavily credits per search instead of 1).

## How the match score works

Plain Python (`app/graph/scoring.py`), from 0 to 100, in three parts weighted 50 / 30 / 20:

| Part | How it is scored |
|---|---|
| Preferences (50) | Flexible and Nice-to-have specs the page meets (a close one counts half), plus the preferred brand, if chosen |
| Price (30) | Against the cheapest result: each 1% dearer loses 1%, twice the price or more scores nothing. A price within the maximum budget keeps at least half. No price on the page counts as half (unknown, not bad) |
| Page detail (20) | Each warning removes a quarter; a missing price is not counted again here |

A part that doesn't apply is left out and the others scaled up, so with no preferences and no brand the score
ranks by price and page detail only; the results then say so. A closest match loses 15 points for each thing it
misses. Hovering a score shows what it is made of.

## Tuning how wide a search is (backend/.env)

These apply to Detailed search.

| Variable | Default | What it does |
|---|---|---|
| `MAX_PAGE_CHARS` | `8000` | Page text kept per downloaded page (the longer of this and each mode's page length is kept; each mode then trims it). Spec tables and the price box are kept first. |
| `EXTRACTION_CACHE_DAYS` | `7` | How long what the model read off a page is reused before reading it again. Prices in results can be up to this old; lower it if prices move fast. Downloads still refresh daily (no model call). |
| `GROQ_REASONING_EFFORT` | `low` | For gpt-oss models: how much hidden reasoning before each answer. Those tokens count towards Groq's daily limit, and reading specs off a page needs little. `medium`/`high` for more care, empty for Groq's default. |
| `GROQ_FALLBACK_MODEL` | `openai/gpt-oss-120b` | When a model hits Groq's daily token limit, calls move to this one (it has its own allowance). When every model is out, the search stops reading pages, keeps what it has, and says when to try again. Empty turns the backup off. |
| `MAX_PAGES_PER_ATTEMPT` | `12` | Pages read per search attempt (up to 3 attempts, or 5 when needed to show `MIN_RESULTS` products). More pages = more results, but each page is one Groq call; lower it if the progress panel shows many "failed" extractions. |
| `FLEXIBLE_TOLERANCE` | `0.2` | How far short a **Flexible** number may be: `0.2` means 5 MP flexible accepts 4 MP and up. |
| `BUDGET_TOLERANCE` | `0.15` | With **Flexible budget** ticked, products up to 15% over the maximum are kept, flagged. |
| `CHEAP_RATIO` | `0.5` | Products cheaper than the minimum are kept; below half of it they are flagged "unusually cheap". |
| `CLOSEST_MATCHES` | `5` | When nothing matches fully, this many closest products are shown, each saying what it misses. `0` turns this off. |
| `MIN_RESULTS` | `7` | Every search shows at least this many products: full matches first, then the closest ones (each saying what it misses). |
| `MAX_ATTEMPTS` | `3` | Attempts that look for `MIN_RESULTS` full matches. |
| `MAX_ATTEMPTS_FOR_MIN` | `5` | Extra, broader attempts allowed only while fewer than `MIN_RESULTS` products can be shown at all. |
| `MIN_QUERIES` / `MAX_QUERIES` | `3` / `5` | Web searches per attempt. Fewer from the model are topped up from templates. Each is 1 Tavily credit. |
| `LISTING_LINKS_PER_PAGE` | `4` | Product links read from each shop listing page ("5MP cameras – 24 items"). |
| `MAX_FOLLOWED_PER_ATTEMPT` | `12` | Cap on listing links read per attempt (each is one Groq call). |
| `STRICT_REQUIREMENTS` | `0` | `0`: a required spec the page doesn't mention keeps the product, flagged "not found on page" and ranked lower. `1`: such products are dropped. A product whose page shows it *fails* a requirement is always dropped. |

The Filter step in the progress panel lists why products were dropped, e.g. `3 of 9 products kept (dropped: 5 price outside budget, 1 frame rate: does not meet requirement)`.

### Must have, Flexible, Nice to have

Every spec in the form has three levels:

- **Must have**: the product is dropped if its page shows it fails.
- **Flexible**: close is fine. Numbers up to `FLEXIBLE_TOLERANCE` short are kept as close matches
  (marked ≈ and ranked below full matches); other values that differ are kept as compromises.
  Flexible specs are left out of the web searches, so pages for nearby values are found too.
- **Nice to have**: only affects the ranking.

Camera searches prioritize **industrial / machine-vision cameras** and also include ordinary digital,
photo/video, webcam, action and CCTV/security cameras. Camera products from any of these categories can be returned.

### Device types

**Camera**: all camera categories, with industrial / machine-vision cameras prioritized. **Encoder**: industrial rotary encoders (incremental or
absolute, solid or hollow shaft). Video encoders, hobby rotary knobs (KY-040, EC11) and linear encoders are
recognised on the page and skipped as "wrong kind of product".

**Photoelectric sensor**: industrial photoelectric sensors (through-beam, retro-reflective, diffuse,
background suppression, fiber optic). Proximity sensors, light curtains, PIR motion detectors and hobby IR
modules are skipped as "wrong kind of product". Specs: sensing method, sensing distance (a minimum, in mm;
"2 m" or "20 cm" on a page is converted), output, light-on / dark-on (sensors with a selector count for
either), light source, housing, connection, your supply voltage, response time (a maximum, in ms) and IP rating.

**PLC**: PLC CPUs (compact, modular, micro). I/O or expansion modules on their own, HMI panels,
programming cables, VFDs and hobby boards are skipped as "wrong kind of product". Specs: PLC type, digital and analog inputs and outputs built into the CPU (minimums), output type (relay,
transistor sink / NPN, transistor source / PNP; "transistor" without sink or source is flagged, not
guessed), power supply, communication (all of the ports ticked), high-speed counter (kHz), pulse outputs
(axes) and expandable. The brand and series (e.g. Siemens, S7-1200) are read and shown in results but are not search requirements.

**QR code scanner**: 2D scanners that read QR codes (handheld, presentation / desktop, fixed mount, OEM
scan engine). 1D-only laser or CCD barcode scanners, barcode printers, RFID readers, payment terminals and
apps are skipped as "wrong kind of product". Specs: scanner type, codes it reads (all of the ones ticked:
QR Code, Data Matrix, PDF417, Aztec, DotCode, MaxiCode, 1D barcodes), reads phone screens, interface (any of
the ones ticked), finest code (a maximum, in mil: smaller reads smaller codes), reading distance (a minimum,
in mm; "30 cm" on a page is converted) and IP rating.

**NVR**: network video recorders for IP cameras (standalone, PoE, mini, and hybrid recorders that take IP
cameras). Analog-only DVRs, CCTV kits sold with cameras, PoE switches and hard drives are skipped as "wrong kind
of product". Specs: channels, max camera resolution (MP; "4K" counts as 8 MP), incoming bandwidth (Mbps), PoE
ports (also read from model codes ending /16P or -16P when the page doesn't say), HDD bays, max capacity per HDD
(TB; a "total" is split across the bays), video compression (all ticked; H.265+ includes H.265), 4K HDMI output,
RAID, ONVIF, smart features (all ticked: face recognition, ANPR, perimeter protection, people & vehicle detection)
and alarm inputs/outputs. The brand is read and shown but is not a search requirement.

**Power supply**: industrial switching power supplies (SMPS) for panels and machines: DIN-rail, enclosed /
panel, open-frame, adapter and rack types, AC-DC or DC-DC. Bench / lab supplies, UPS units, inverters, chargers,
PC power supplies, plain transformers and constant-current LED drivers are skipped as "wrong kind of product".
Specs: output voltage (must match), output current and power (minimums; when a page gives two of volts, amps and
watts, the third is worked out), input (single-phase AC, three-phase AC or DC), your input voltage (must fall in
its input range, e.g. 230 or 400), mounting, efficiency and IP rating. The brand is read and shown but is not a
search requirement.

**Network switch**: Ethernet switches: unmanaged, smart and managed, PoE switches for cameras, industrial DIN-rail,
rack and desktop. Routers, Wi-Fi access points, media converters, PoE injectors, KVM and electrical switches are
skipped as "wrong kind of product". Specs: Ethernet ports (RJ45, minimum; "16 PoE + 2 uplink" counts 18), port
speed (this speed or faster; a 10G fibre uplink doesn't make the RJ45 ports 10G), PoE ports, PoE budget (W) and
SFP (fibre) ports (minimums), management (this level or more: unmanaged, smart / web-managed, managed L2, managed
L3), mounting, industrial grade (rated to -20 °C or colder, or sold as industrial), dual power input and ring
redundancy (ERPS, MRP...). The brand is read and shown but is not a search requirement.

**NAS**: network-attached storage, desktop or rackmount, sold diskless or with drives (Synology, QNAP, Asustor,
TerraMaster, WD My Cloud, Buffalo, UGREEN, TrueNAS). NVRs and DVRs, DAS and USB enclosures, external hard drives,
drives sold on their own (WD Red, IronWolf), NAS add-ons (expansion units, rails, RAM, network cards), routers,
servers and cloud storage are skipped as "wrong kind of product". Specs: drive bays, drives included (the form
starts on Diskless, Must have: diskless and populated prices can't be compared; choose Any to see both, each
marked "Diskless" or "Drives included"), installed capacity (raw TB, before RAID; only for NAS with drives), form
factor, network speed (its fastest port, this speed or faster), network ports, RAM (installed), RAID level (must
support it), M.2 NVMe slots, PCIe slot, hot-swappable bays, redundant power supply and IP camera channels (its
surveillance software). The brand is read and shown but is not a search requirement.

Encoder specs: encoder type, resolution (PPR for incremental, single-turn bits for absolute), multi-turn,
output / interface, shaft type, shaft or bore diameter, housing diameter (a maximum: the space it must fit),
your supply voltage (kept when it falls inside the encoder's range), max speed and IP rating.

To add another device, write a module like `app/devices/encoder.py` (criteria, spec, extraction model,
normalisation, checks, form fields) and register it in `app/devices/__init__.py`. Its checks use the
comparisons in `app/devices/compare.py`; the search, filter, ranking, form, results and CSV pick it up
automatically. No frontend change is needed. A form field can start on a value with `default` and
`default_level` (e.g. NAS: Drives included = Diskless, Must have), and a product can carry short `badges` shown
next to its title.

### Speed

On Groq's free tier, each model may use 8,000 tokens a minute, and reading one page takes about
3,000. That limit, not the code, sets how fast a search runs. To get the most out of it:

- **Pacing** (`GROQ_TOKENS_PER_MINUTE`, default 8000): the tokens each model used in the last minute
  are counted, and a call waits just long enough for room instead of hitting the limit and failing
  the page. Set it to 0 on a paid plan.
- **Both models** (`GROQ_SPREAD_MODELS`, default 1): when the main model has no room this minute,
  the page goes to `GROQ_FALLBACK_MODEL`, which has its own allowance. That makes page reading about
  twice as fast for the same number of tokens. The total for the day is shared across both models'
  daily allowances. Set it to 0 to keep the backup only for when the main model's daily allowance
  runs out.
- **Searches and downloads**: the planned queries run on Tavily at the same time. Pages download
  10 at a time (`FETCH_WORKERS`), a site gets 8 seconds to answer (`FETCH_TIMEOUT`) and robots.txt
  gets 4 seconds.
- **Reading while downloading**: each page goes to the model as soon as it has downloaded, instead of
  after the whole attempt's downloads. When a page turns out to be a shop listing, its product links start
  downloading at once and are read as they arrive, while the other pages are still being read
  (`read_pages` in `app/graph/nodes.py`).
- **Slow websites**: each page has a time limit from start to finish (`QUICK_PAGE_SECONDS` 5,
  `DETAILED_PAGE_SECONDS` 8), so a site that sends its page slowly can't hold up a search. Pages still
  downloading when the attempt's time limit runs out (`QUICK_STEP_SECONDS` 12, `DETAILED_STEP_SECONDS` 20)
  are skipped for that attempt. A site that times out twice (`SLOW_SITE_FAILURES`) is skipped for 24 hours
  (`SLOW_SITE_HOURS`); a site that answers is taken off the list, and big marketplaces (Alibaba, Daraz,
  Made-in-China...) are never listed. Set a time limit to `0`, or `SLOW_SITE_FAILURES=0`, to turn it off.
  `debug_search.py` lists the sites that timed out.

### Saving model calls

Before a page goes to the model, `app/services/triage.py` skips the obvious ones in plain Python:
blog, news, guide, company and policy pages (by their address), pages that never mention the device
and show no price, and shop listings (many product links and prices), whose product links are followed
directly. The progress panel counts them as "skipped without a model call". When unsure, the page is read.

### Shipping time

The results table shows a **Shipping time** column whenever at least one result has one, and the CSV always
has it. It holds the delivery or lead time as the page writes it, e.g.
"Delivery: 3-5 working days", "Ships in 2 weeks", "Lead time 4-6 weeks". It is read from the downloaded
page in Python (`app/services/shipping.py`): no model call, no tokens. A product's own lead time is
preferred over a store-wide delivery promise; return, refund and warranty periods are ignored. It is empty
when the page states none, or when the site only works it out in the browser (e.g. from your location).

### Product memory: saved products, suppliers and price history

Every product the agent reads is saved (`app/services/catalog.py`), with its price each time it is seen.
None of this uses the model.

- **Saved products first.** A new search first checks the products read in the last
  `CATALOG_MAX_AGE_DAYS` days (default 7). They go through the same filter and scoring as fresh ones. When at
  least 5 match, the search finishes at once: no web search and no Groq tokens. Otherwise the web is searched
  as usual and the saved matches are added in. Results from memory say "Saved result, checked 3 days ago".
  Quick search uses them; Detailed search skips them. `CATALOG_FIRST=0` turns this off.
- **Suppliers.** The Suppliers button lists every seller found, one per website: name, country, contacts,
  what they sell, how many products were found and how often they made it into results. Filter by name,
  device or country, and export to CSV (`/api/suppliers`, `/api/suppliers.csv`).
- **Price history.** When a product's price differs from the last time it was seen, the result says so,
  e.g. "12% lower than on 3 Nov"; hover for the last few prices. The CSV has a Price change column, and
  `/api/price-history?url=...` returns every price seen for a page.

### Vendor

The **Vendor** column says where the seller is selling from, e.g. "Pakistan (Lahore)" or "China (Shenzhen)".
It is read from the page in Python (`app/services/vendor.py`),
never by the model, so it costs no tokens. The clues, strongest first: the seller's address in the
page's structured data, a single-country marketplace (Made-in-China.com, IndiaMART...), an address on
the page (footers included), an international phone number, a country website (.pk, .cn, .co.uk) and
"ships from". "Made in" and "place of origin" describe the product, not the seller, so they don't count.
A page with no clues shows "Unknown" rather than a guess.

### Seller country

**Seller country** on the form (Any country / Pakistan / China) sends `"seller_country": "China"` (the older
`"pakistan_only": true` still works and means Pakistan). The country comes before the currency: with China chosen
and a PKR budget, searches still aim at Chinese suppliers, and prices are still converted to PKR for comparison.
Then (`app/services/seller_country.py`):

- every search query names the country (China: "... manufacturer China", "... supplier Alibaba"; Pakistan:
  "... price in Pakistan", Karachi, Lahore), and Tavily is asked to prefer results from there;
- a seller counts only when its page shows evidence, checked in Python. Pakistan: a .pk website, a Pakistani
  phone number (+92 / 03xx), a price in PKR (or "Rs" with no sign of India), or an address in a Pakistani city
  (`app/services/pakistan.py`). China: the Vendor column's detection, i.e. a Chinese address, a +86 number, a .cn
  website or Made-in-China.com; Alibaba, AliExpress and DHgate count unless a page clearly shows another country.
  "We ship to ..." never counts;
- pages without that evidence are skipped before the model reads them, and products without it are dropped
  ("No sign the seller is in China"); sellers elsewhere are never shown as closest matches.

The CSV's **Seller in Pakistan** column lists the Pakistani evidence found for each product; the **Vendor**
column shows every seller's country.

With **Any country**, no search names a country, city or local marketplace, whatever the budget currency: the
currency only lets prices be compared.

### Preferred brand

With a preferred brand chosen, the agent writes the brand's searches itself, plainly ("Cognex 5 MP camera"),
with no price words and no country unless a seller country is chosen, and runs them first so their pages are
read first. Quick search has one (`QUICK_BRAND_QUERIES`), Detailed two (`DETAILED_BRAND_QUERIES`); with any
seller country accepted, Detailed's second one searches only the maker's own website (e.g. cognex.com; the list
is `MAKER_SITES` in `app/services/brands.py`). The other searches name no brand, so other brands still turn up.
Products of the preferred brand come first within each group of results, and the brand counts as one of the
buyer's preferences in the match score.
