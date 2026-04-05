# Joseph Perrier Winery Scraper — Agent Plan & README

> **Timeline:** ~1.5 working days  
> **Deliverables:** Working scraper + SQLite DB + Streamlit inspector + 10-min video walkthrough  
> **Stack:** Python · Playwright · BeautifulSoup · SQLite (via SQLAlchemy) · Streamlit

---

## 0 — Review & Decisions Before You Code

### 0.1 PostgreSQL vs SQLite — Use SQLite

**Verdict: SQLite. No contest at this timeline.**

| Concern | SQLite | PostgreSQL |
|---|---|---|
| Setup time | Zero — ships with Python | 15–30 min (install, create DB, create user, configure) |
| Portability | Single `.db` file, easy to demo, share, or commit | Requires a running server |
| Deployment for demo | `streamlit run app.py` — done | Need Docker Compose or a hosted PG instance |
| ORM code difference | None — SQLAlchemy abstracts it | Identical models, different connection string |
| Risk at 1.5 days | Low | Medium (debugging connection issues, pg_hba, etc.) |
| "Upgrade later" cost | Change one connection string | — |

PostgreSQL adds zero value for a single-winery scrape with <50 rows. If the evaluator asks "why not Postgres?", the answer is: the schema and ORM layer are DB-agnostic via SQLAlchemy — swapping to Postgres is a one-line connection-string change. Mention this in the video.

### 0.2 Schema Review — Feasible, With Adjustments

Your proposed schema is solid. Below are specific changes and additions, field by field.

#### `winery` — Good as-is, add a few fields

```
id              INTEGER PRIMARY KEY
name            TEXT NOT NULL            -- "Joseph Perrier"
slug            TEXT UNIQUE              -- "joseph-perrier"
description     TEXT                     -- from /en/ or /en/maison/ about block
founded_year    INTEGER                  -- 1825 (explicitly on the site)
country         TEXT                     -- "France"
region          TEXT                     -- "Champagne"
appellation     TEXT                     -- "Châlons-en-Champagne" (sub-region)
website_url     TEXT                     -- "https://www.josephperrier.com"
source_url      TEXT                     -- the specific page you scraped from
created_at      DATETIME DEFAULT NOW
updated_at      DATETIME DEFAULT NOW
```

**Why `founded_year`?** It's prominently featured ("1825") and valuable for product discovery / commerce contexts. `appellation` is standard wine-industry terminology and present on the site.

#### `product_cuvee` — Restructure tasting notes, add fields

```
id                  INTEGER PRIMARY KEY
winery_id           INTEGER NOT NULL REFERENCES winery(id)
name                TEXT NOT NULL        -- "Cuvée Royale Brut"
subtitle            TEXT                 -- "Blanc de Blancs" (replaces `subname`)
collection          TEXT                 -- "Cuvée Royale" | "Parcellaire" | "Joséphine" | "Cuvée 200"
category            TEXT                 -- "brut" | "brut nature" | "demi-sec" | "rosé" | "vintage" | "prestige"
vintage             INTEGER              -- NULL for NV, e.g. 2018
is_vintage          BOOLEAN DEFAULT 0    -- explicit flag, cleaner than checking vintage != NULL
blend               TEXT                 -- "40% Chardonnay, 40% Pinot Noir, 20% Meunier"
dosage              TEXT                 -- "Brut", "Brut Nature", "Demi-Sec"
grape_varieties     TEXT                 -- JSON list: ["Chardonnay","Pinot Noir","Meunier"]
reserve_wine_pct    TEXT                 -- "15% reserve wines" (found on some pages)
aging_duration      TEXT                 -- "5 years", "7 years in cellar"
alcohol_pct         REAL                 -- if present (rarely shown)
description         TEXT                 -- main product description paragraph
tasting_eye         TEXT                 -- "To the eye" section
tasting_nose        TEXT                 -- "On the nose" section
tasting_palate      TEXT                 -- "In the mouth" section
food_pairing        TEXT                 -- "Food & wine pairing" section
awards_json         TEXT                 -- JSON: [{"source":"Decanter","score":"95"},...]
price_eur           REAL                 -- from e-shop if scrapeable
bottle_sizes_json   TEXT                 -- JSON: ["75cl","150cl","37.5cl"]
source_url          TEXT                 -- canonical product page URL
created_at          DATETIME DEFAULT NOW
updated_at          DATETIME DEFAULT NOW
```

**Key changes from your draft:**
- `subname`/`cuvée_name` → `subtitle` (clearer, avoids encoding issues in column names)
- `tasting_notes` (single blob) → split into `tasting_eye`, `tasting_nose`, `tasting_palate`, `food_pairing` — the site explicitly uses these 4 sections on every product page, so storing them separately is a huge win for structured queries
- Added `collection` — the site organizes cuvées into collections (Cuvée Royale, Parcellaire, Joséphine, Cuvée 200), distinct from `category`
- Added `awards_json` — the Vintage 2018 page shows Decanter, Suckling, Robinson scores; this is high-value commerce data
- Added `grape_varieties` as JSON — enables filtering by grape
- Added `is_vintage` — cleaner queries than `WHERE vintage IS NOT NULL`
- Dropped `size` (singular) → `bottle_sizes_json` (multiple sizes exist per cuvée)
- Dropped `canonical_url` — redundant with `source_url`; use `source_url` consistently

#### `media` — Good, minor tweaks

```
id              INTEGER PRIMARY KEY
entity_type     TEXT NOT NULL CHECK(entity_type IN ('winery','product'))
entity_id       INTEGER NOT NULL
media_type      TEXT NOT NULL CHECK(media_type IN ('image','video'))
url             TEXT NOT NULL
alt_text        TEXT
caption         TEXT
source_page_url TEXT
sort_order      INTEGER DEFAULT 0
width           INTEGER                  -- if extractable from img attributes
height          INTEGER                  -- if extractable from img attributes
created_at      DATETIME DEFAULT NOW
```

**Changes:** Added `width`/`height` — often present in `<img>` tags or URL parameters. Useful for commerce (knowing if you have a hero image vs thumbnail). Added `CHECK` constraints for data integrity.

#### `source_page` — Keep it, simplify slightly

```
id              INTEGER PRIMARY KEY
url             TEXT UNIQUE NOT NULL
page_type       TEXT CHECK(page_type IN ('home','about','collection','product','blog','visit','shop','other'))
title           TEXT
status_code     INTEGER
fetched_at      DATETIME
raw_html_path   TEXT                     -- path to saved HTML snapshot
content_hash    TEXT                     -- SHA-256 of body content
```

**Changes:** Expanded `page_type` enum to match actual site sections. Added `raw_html_path` — you mentioned saving HTML snapshots for debugging; track the path here.

### 0.3 Site-Specific Intelligence (From Inspection)

These observations should inform your scraper logic:

1. **Age gate:** The site has a date-of-birth popup. Playwright must dismiss it before scraping. Look for a cookie like `age_verified` or click-through the modal.

2. **URL patterns are inconsistent:** Product pages appear under BOTH `/en/champagnes-et-cuvees/` AND `/en/champagnes-and-cuvees/`. Your URL normalization must handle both — treat them as equivalent paths, deduplicate by product name.

3. **WooCommerce / WordPress:** The site runs on WordPress (evident from URL params like `?v=0b3b97fa6688`, cookie consent, cart system). This means:
   - There may be JSON-LD `Product` schema on product pages — check `<script type="application/ld+json">`
   - WP REST API *might* be exposed at `/wp-json/wp/v2/` — worth a quick check, could shortcut scraping entirely
   - Product page URLs sometimes include `?attribute_conditionnement=bouteille+(75+cl)` — strip query params for canonical URLs

4. **Product page structure is highly consistent:** Every cuvée page has the same sections — description, "to the eye", "on the nose", "in the mouth", "food & wine pairing". Parse by heading text.

5. **Collections page** at `/en/champagnes-cuvees/` links to all product pages — use this as your discovery entry point rather than sitemaps.

6. **Awards** appear as badges/text on some product pages (e.g., Vintage 2018 shows Decanter, Suckling, Robinson scores). These are high-value structured data worth extracting.

7. **E-shop** at `/en/shop/` or `/en/e-shop/` has prices and bottle size variants — scrape these separately and join to products by name.

8. **Images:** Product bottle images are typically served from the WordPress media library. Expect URLs like `josephperrier.com/wp-content/uploads/...`.

9. **Videos:** The site may embed YouTube or Vimeo iframes on some pages (about/visits). Check for `<iframe>` with video sources.

10. **French legal disclaimers** appear on every page ("ALCOHOL ABUSE IS DANGEROUS..."). Strip these from descriptions during normalization.

---

## 1 — Project Structure

```
joseph-perrier-scraper/
├── README.md
├── requirements.txt
├── config.py                 # base URL, DB path, timeouts, user-agent
├── models.py                 # SQLAlchemy ORM models (all 4 tables)
├── scraper/
│   ├── __init__.py
│   ├── discovery.py          # URL discovery: sitemap + crawl
│   ├── fetcher.py            # requests + Playwright fallback
│   ├── parser.py             # BeautifulSoup extraction per page type
│   ├── normalizer.py         # URL normalization, dedup, data cleaning
│   └── pipeline.py           # orchestrates discover → fetch → parse → normalize → store
├── db.py                     # engine, session, create_all
├── inspect_app.py            # Streamlit dashboard
├── run.py                    # CLI entry point
├── data/
│   ├── joseph_perrier.db     # SQLite database (generated)
│   └── raw_html/             # saved HTML snapshots (generated)
└── tests/                    # optional — only if time permits
    └── test_parser.py
```

---

## 2 — Implementation Steps (Ordered by Priority)

### Phase 1: Foundation (3–4 hours)

#### Step 1: Environment & Dependencies
```bash
python -m venv venv && source venv/bin/activate
pip install sqlalchemy beautifulsoup4 requests playwright streamlit lxml
playwright install chromium
```

Create `requirements.txt`:
```
sqlalchemy>=2.0
beautifulsoup4>=4.12
requests>=2.31
playwright>=1.40
streamlit>=1.30
lxml>=5.0
```

#### Step 2: Config (`config.py`)
```python
BASE_URL = "https://www.josephperrier.com"
ENGLISH_PREFIX = "/en/"
DB_PATH = "data/joseph_perrier.db"
RAW_HTML_DIR = "data/raw_html"
REQUEST_DELAY = 1.5          # seconds between requests — be polite
USER_AGENT = "JosephPerrierScraper/1.0 (educational project)"
REQUEST_TIMEOUT = 15
PLAYWRIGHT_TIMEOUT = 30000   # ms
```

#### Step 3: Models (`models.py`)
Implement all 4 tables as SQLAlchemy ORM classes exactly matching the schema in section 0.2 above. Use `declarative_base()`. Include `__repr__` methods for debugging.

#### Step 4: Database Setup (`db.py`)
```python
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from models import Base
from config import DB_PATH

engine = create_engine(f"sqlite:///{DB_PATH}", echo=False)
Session = sessionmaker(bind=engine)

def init_db():
    Base.metadata.create_all(engine)
```

### Phase 2: Scraper Core (5–6 hours)

#### Step 5: Discovery (`scraper/discovery.py`)

**Strategy — use the collections page as the primary entry point:**

1. Fetch `https://www.josephperrier.com/en/` — extract all `<a href>` links
2. Fetch `https://www.josephperrier.com/en/champagnes-cuvees/` — extract product links
3. Also try fetching `/sitemap.xml` or `/sitemap_index.xml` — if it exists, parse it and filter for `/en/` URLs
4. Crawl key section pages: `/en/maison/famille/`, `/en/e-shop/`, `/en/shop/`
5. Deduplicate URLs, strip query parameters (especially `?v=...`), keep only `/en/` paths
6. Classify each URL by page type using path patterns:
   - `/en/champagnes-et-cuvees/*` or `/en/champagnes-and-cuvees/*` → `product`
   - `/en/champagnes-cuvees/` → `collection`
   - `/en/maison/*` or `/en/` → `about` / `home`
   - `/en/e-shop/` or `/en/shop/` → `shop`
   - `/en/*-actualite/` or `/en/jojomag/` → `blog`
   - Everything else → `other`

**Important:** Keep a `set()` of visited URLs to avoid re-fetching.

#### Step 6: Fetcher (`scraper/fetcher.py`)

```
fetch(url) → (html_string, status_code)
```

1. First attempt with `requests.get()` (fast, low overhead)
2. Check if the HTML body contains meaningful content (not just the age gate)
3. If content is thin or JavaScript-dependent → fall back to Playwright:
   - Launch headless Chromium
   - Handle the age gate: wait for the DOB modal, fill in a valid adult date, submit
   - Wait for page content to load (`networkidle` or specific selectors)
   - Return `page.content()`
4. Save raw HTML to `data/raw_html/{url_slug}.html`
5. Log the `source_page` record (URL, status code, fetch timestamp, content hash)
6. **Respect rate limits:** `time.sleep(config.REQUEST_DELAY)` between requests

**Age gate handling (critical):**
```python
# Pseudocode for Playwright age gate
page.goto(url)
# Check for age gate modal
if page.locator(".age-gate-modal").is_visible():
    page.select_option("#day", "15")
    page.select_option("#month", "06")
    page.select_option("#year", "1990")
    page.click("#age-gate-submit")
    page.wait_for_load_state("networkidle")
```

The exact selectors will need to be determined by inspecting the page. The age gate might also be cookie-based — try setting `age_verified=1` or similar cookie before navigating.

#### Step 7: Parser (`scraper/parser.py`)

Build separate parsing functions per page type. All return dictionaries.

**`parse_product_page(html, url) → dict`**

This is the most important parser. Extract:

```python
{
    "name": "",           # from <h1> or og:title
    "subtitle": "",       # secondary heading if present
    "collection": "",     # from breadcrumb or page section
    "category": "",       # infer from name/URL: "brut", "rosé", "demi-sec", etc.
    "vintage": None,      # extract year from name (regex: r'\b(19|20)\d{2}\b')
    "description": "",    # first paragraph / main description block
    "blend": "",          # look for "Blend" or "Assemblage" label
    "dosage": "",         # from name or structured data
    "grape_varieties": [],
    "reserve_wine_pct": "",
    "aging_duration": "",
    "tasting_eye": "",    # section after "to the eye" / "à l'œil"
    "tasting_nose": "",   # section after "on the nose" / "au nez"
    "tasting_palate": "", # section after "in the mouth" / "en bouche"
    "food_pairing": "",   # section after "food & wine pairing"
    "awards": [],         # list of {source, score} dicts
    "images": [],         # list of image URLs from the page
    "videos": [],         # list of video URLs (YouTube/Vimeo embeds)
    "price_eur": None,    # if on the page
    "bottle_sizes": [],   # e.g. ["75cl", "150cl"]
}
```

**Parsing strategy for tasting notes:**
The site uses consistent headings like "to the eye", "on the nose", "in the mouth", "food & wine pairing". Find these heading elements and grab the text content between them.

```python
# Pseudocode
sections = {}
headings = soup.find_all(['h2', 'h3', 'h4', 'strong'])
for i, h in enumerate(headings):
    text = h.get_text(strip=True).lower()
    if 'eye' in text or 'œil' in text:
        sections['tasting_eye'] = get_text_until_next_heading(h)
    elif 'nose' in text or 'nez' in text:
        sections['tasting_nose'] = get_text_until_next_heading(h)
    # ... etc
```

**Also check for JSON-LD:**
```python
scripts = soup.find_all('script', type='application/ld+json')
for script in scripts:
    data = json.loads(script.string)
    if data.get('@type') == 'Product':
        # Extract name, description, image, offers, etc.
```

**`parse_winery_page(html, url) → dict`**

Extract from home page and about/family page:
- Name, description, founded year (look for "1825")
- Region info ("Châlons-en-Champagne", "Champagne")
- Key personnel if visible
- Hero images

**`parse_shop_page(html, url) → list[dict]`**

Extract product names and prices from the e-shop listing. Return list of `{name, price_eur, url}` for later joining with product records.

#### Step 8: Normalizer (`scraper/normalizer.py`)

```python
def normalize_url(url: str) -> str:
    """Strip query params (?v=..., ?attribute_...), fragments, trailing slashes."""

def normalize_text(text: str) -> str:
    """Strip legal disclaimers, excess whitespace, normalize unicode."""

def deduplicate_products(products: list[dict]) -> list[dict]:
    """Merge duplicates by canonical URL or by name similarity."""

def infer_category(name: str, url: str) -> str:
    """Map product name/URL to category: brut, rosé, vintage, demi-sec, prestige, etc."""

def extract_vintage_year(name: str) -> int | None:
    """Regex for 4-digit year in product name."""
```

**Legal disclaimer patterns to strip:**
```python
STRIP_PATTERNS = [
    r"ALCOHOL ABUSE IS DANGEROUS.*?MODERATION\.?",
    r"Sale of alcoholic beverages.*?prohibited\.?",
    r"To access the JOSEPH PERRIER website.*?date of birth",
    r"Proof of the buyer.*?online sale\.?",
    r"CODE DE LA SANTÉ.*?L\.3353-3",
]
```

### Phase 3: Pipeline & Storage (2–3 hours)

#### Step 9: Pipeline (`scraper/pipeline.py`)

This is the orchestrator. It should be runnable as a single function:

```python
def run_pipeline():
    init_db()
    session = Session()

    # 1. Discover URLs
    urls = discover_urls()   # returns list of (url, page_type)
    log(f"Discovered {len(urls)} English pages")

    # 2. Upsert winery record (there's only one)
    winery = upsert_winery(session)

    # 3. Fetch & parse each URL
    for url, page_type in urls:
        html, status = fetch(url)
        log_source_page(session, url, page_type, status, html)

        if page_type == 'product':
            data = parse_product_page(html, url)
            data = normalize_product(data)
            product = upsert_product(session, winery.id, data)
            upsert_media(session, 'product', product.id, data['images'], data['videos'], url)

        elif page_type in ('home', 'about'):
            data = parse_winery_page(html, url)
            update_winery(session, winery, data)
            upsert_media(session, 'winery', winery.id, data.get('images', []), [], url)

        elif page_type == 'shop':
            items = parse_shop_page(html, url)
            update_prices(session, items)

        session.commit()

    # 4. Final dedup pass
    deduplicate_media(session)
    session.commit()
    session.close()
    log("Pipeline complete")
```

**Upsert strategy:** Use `session.merge()` or check-then-insert by `source_url` or `name` to make the pipeline idempotent (safe to re-run).

#### Step 10: CLI Entry Point (`run.py`)

```python
import argparse
from scraper.pipeline import run_pipeline
from db import init_db

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Joseph Perrier Winery Scraper")
    parser.add_argument("--reset", action="store_true", help="Drop and recreate all tables")
    parser.add_argument("--discover-only", action="store_true", help="Only discover URLs, don't scrape")
    args = parser.parse_args()

    if args.reset:
        # drop existing DB file
        ...
    run_pipeline(discover_only=args.discover_only)
```

### Phase 4: Streamlit Inspector (2–3 hours)

#### Step 11: Dashboard (`inspect_app.py`)

Build a simple multi-tab Streamlit app:

**Tab 1 — Winery Overview:**
- Show winery name, description, founded year, region
- Display winery images in a grid

**Tab 2 — Products / Cuvées:**
- Table with all products: name, collection, category, vintage, price
- Click a row to expand: full tasting notes, blend, awards
- Filter sidebar: by collection, by category, vintage yes/no
- Show product images

**Tab 3 — Media:**
- Gallery view of all images grouped by entity
- Video links listed
- Filter by entity type (winery/product)

**Tab 4 — Source Pages:**
- Table of all crawled URLs with status code, page type, fetch timestamp
- Shows content hash for change detection

**Tab 5 — Export:**
- CSV download buttons for each table
- JSON export option

**Run with:**
```bash
streamlit run inspect_app.py
```

### Phase 5: Polish & Video Prep (2–3 hours)

#### Step 12: Error Handling & Logging

- Add `try/except` around every fetch and parse call
- Use Python `logging` module with INFO level to console, DEBUG to file
- Log: URLs discovered, pages fetched, products extracted, media found, errors
- Handle: connection timeouts, missing elements, malformed HTML, empty pages

#### Step 13: Edge Cases to Handle

- Products with multiple bottle sizes (same product, different URLs with `?attribute_conditionnement=...`)
- Products appearing under both `/champagnes-et-cuvees/` and `/champagnes-and-cuvees/`
- Pages that are entirely JS-rendered (need Playwright)
- Empty pages or redirect pages
- Blog/article pages that aren't product data — skip gracefully

#### Step 14: README Polish

Add to the project README:
- How to install and run
- Architecture diagram (text-based is fine)
- Schema overview
- Design decisions and tradeoffs
- What you'd do with more time (Postgres, API layer, full-text search, image downloading, etc.)

#### Step 15: Video Script Outline (10 minutes)

```
0:00–1:30  Context & goal
           - What is this? Why structured data from a winery site?
           - Use case: product discovery, commerce, search

1:30–3:00  Architecture walkthrough
           - Show the 5-layer diagram
           - Explain tech stack choices (especially SQLite decision)

3:00–5:00  Schema design
           - Walk through each table
           - Explain tasting notes split, awards JSON, collection vs category
           - Show the ERD or a simple diagram

5:00–7:00  Live demo
           - Run the scraper (or show pre-recorded run if site is slow)
           - Show logs: discovery → fetching → parsing
           - Open the SQLite DB, show populated tables

7:00–9:00  Streamlit dashboard
           - Walk through each tab
           - Show filtering, product details, media gallery
           - Export a CSV

9:00–10:00 Tradeoffs & what's next
           - What you'd do with more time
           - Postgres migration path
           - Additional data: reviews, inventory, multi-language
```

---

## 3 — Architecture Diagram

```
┌─────────────────────────────────────────────────────┐
│                     DISCOVERY                        │
│  /en/ homepage ──→ collect internal links             │
│  /en/champagnes-cuvees/ ──→ product page links       │
│  /sitemap.xml ──→ all /en/ URLs (if available)       │
│  Classify: product | about | shop | blog | other     │
└──────────────────────┬──────────────────────────────┘
                       ▼
┌─────────────────────────────────────────────────────┐
│                      FETCH                           │
│  requests.get() ──→ fast path                        │
│  Playwright ──→ fallback (JS pages, age gate)        │
│  Save raw HTML → data/raw_html/                      │
│  Log to source_page table                            │
└──────────────────────┬──────────────────────────────┘
                       ▼
┌─────────────────────────────────────────────────────┐
│                      PARSE                           │
│  BeautifulSoup per page type:                        │
│  • product → name, tasting notes, blend, images...   │
│  • winery  → description, history, images...         │
│  • shop    → prices, bottle sizes                    │
│  Also check for JSON-LD structured data              │
└──────────────────────┬──────────────────────────────┘
                       ▼
┌─────────────────────────────────────────────────────┐
│                    NORMALIZE                         │
│  Strip legal disclaimers                             │
│  Normalize URLs (strip ?v=, query params)            │
│  Deduplicate by canonical URL / name                 │
│  Infer category from name/URL                        │
│  Extract vintage year from name                      │
│  Convert relative URLs → absolute                    │
└──────────────────────┬──────────────────────────────┘
                       ▼
┌─────────────────────────────────────────────────────┐
│                 STORE + INSPECT                      │
│  SQLAlchemy ORM → SQLite                             │
│  Tables: winery | product_cuvee | media | source_page│
│  Streamlit dashboard → browse, filter, export CSV    │
└─────────────────────────────────────────────────────┘
```

---

## 4 — Known Products to Expect

Based on site inspection, you should capture at minimum these cuvées:

| Product | Collection | Category | Vintage |
|---|---|---|---|
| Cuvée Royale Brut | Cuvée Royale | Brut | NV |
| Cuvée Royale Brut Rosé | Cuvée Royale | Rosé | NV |
| Cuvée Royale Brut Blanc de Blancs | Cuvée Royale | Blanc de Blancs | NV |
| Cuvée Royale Brut Nature | Cuvée Royale | Brut Nature | NV |
| Cuvée Royale Demi-Sec | Cuvée Royale | Demi-Sec | NV |
| Cuvée Royale Vintage 2018 | Cuvée Royale | Vintage | 2018 |
| Joséphine 2004 | Joséphine | Prestige | 2004 |
| Joséphine 2008 | Joséphine | Prestige | 2008 |
| Joséphine 2014 | Joséphine | Prestige | 2014 |
| Le Ciergelot 2020 | Parcellaire | Parcellaire | 2020 |
| La Côte à Bras | Parcellaire | Parcellaire | — |
| Cuvée 200 | Cuvée 200 | Anniversary | 2015 |

Use this as a validation checklist after your scrape completes.

---

## 5 — Risk Mitigations

| Risk | Mitigation |
|---|---|
| Age gate blocks scraping | Handle in Playwright; try cookie injection first |
| Site is heavily JS-rendered | Default to Playwright for product pages after testing `requests` |
| URL inconsistency (`champagnes-et-cuvees` vs `champagnes-and-cuvees`) | Normalize both to a canonical form; dedup by product name |
| Rate limiting / blocking | Use 1.5s delay, proper User-Agent, respect robots.txt |
| Missing data fields | Use `NULL` — schema should allow NULLs on all optional fields |
| Scraper takes too long for demo | Pre-run and cache; demo from saved DB + show a few live fetches |
| Streamlit complexity | Start minimal — one table per tab — add filters only if time allows |

---

## 6 — Time Budget

| Block | Hours | What |
|---|---|---|
| Setup + Schema + Models | 2 | venv, config, SQLAlchemy models, DB init |
| Discovery + Fetcher | 3 | URL crawling, requests + Playwright, age gate |
| Parser | 3 | Product page parser (most effort here), winery parser |
| Normalizer + Pipeline | 2 | Data cleaning, orchestration, idempotent upserts |
| Streamlit Dashboard | 2.5 | 5 tabs, filters, CSV export |
| Polish + Error Handling | 1.5 | Logging, edge cases, README |
| Video Recording | 1.5 | Script, record, light edit |
| **Total** | **~15.5** | Fits in 1.5 working days (12–16 hrs) |

**If running behind:** Cut the Streamlit dashboard to 2 tabs (Products + Media) and skip blog/article pages. The evaluator cares about schema design and data extraction quality more than dashboard polish.

---

## 7 — Commands Cheat Sheet

```bash
# Setup
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
playwright install chromium

# Run scraper
python run.py                    # full pipeline
python run.py --reset            # drop DB and re-scrape
python run.py --discover-only    # just list URLs

# Inspect results
streamlit run inspect_app.py     # open dashboard

# Quick DB check
sqlite3 data/joseph_perrier.db "SELECT name, collection, category, vintage FROM product_cuvee;"
sqlite3 data/joseph_perrier.db "SELECT COUNT(*) FROM media WHERE media_type='image';"
sqlite3 data/joseph_perrier.db "SELECT url, page_type, status_code FROM source_page;"
```

---

## 8 — What You'd Do With More Time

Mention these in the video to show depth of thinking:

- **PostgreSQL migration** — one connection string change via SQLAlchemy
- **Image downloading** — save actual image files, not just URLs; generate thumbnails
- **Full-text search** — SQLite FTS5 or Postgres tsvector on tasting notes
- **Multi-language support** — scrape French pages too, link translations
- **REST API layer** — FastAPI on top of the DB for programmatic access
- **Change detection** — re-scrape periodically, use content_hash to detect updates
- **Data validation** — Pydantic models for parse output, schema tests
- **CI/CD** — GitHub Actions to run scraper on schedule
- **Price history tracking** — append-only price table with timestamps
