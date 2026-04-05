# Joseph Perrier Data Ingestion

A structured data scraper for the [Joseph Perrier](https://www.josephperrier.com) champagne winery website. It crawls the site, extracts product data (cuvees, tasting notes, awards, images, prices) and vineyard information (hectares, villages, grape varieties, certifications), translates all French content to English, and stores everything in a normalized SQLite database. A Streamlit dashboard is included for browsing and exporting the scraped data.

**Stack:** Python, Playwright, BeautifulSoup, SQLAlchemy, SQLite, Streamlit, deep-translator

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

## Usage

```bash
# Full scrape: discover URLs, fetch pages, parse, translate, and store to DB
python run.py

# Reset the database and re-scrape from scratch
python run.py --reset

# Only discover and list URLs without fetching or parsing
python run.py --discover-only

# Enable debug-level logging
python run.py --verbose
```

## Inspecting Results

```bash
# Launch the Streamlit dashboard
streamlit run inspect_app.py

# Quick DB checks
sqlite3 data/joseph_perrier.db "SELECT name, collection, category, vintage FROM product_cuvee;"
sqlite3 data/joseph_perrier.db "SELECT vineyard_hectares, certifications_json FROM winery;"
sqlite3 data/joseph_perrier.db "SELECT COUNT(*) FROM media WHERE media_type='image';"
sqlite3 data/joseph_perrier.db "SELECT url, page_type, status_code FROM source_page;"
```

## Project Structure

```
joseph-perrier-data-ingestion/
├── config.py
├── schema.py
├── db.py
├── run.py
├── inspect_app.py
├── scrapper/
│   ├── __init__.py
│   ├── discovery.py
│   ├── fetcher.py
│   ├── parser.py
│   ├── normalizer.py
│   └── pipeline.py
├── data/
│   ├── joseph_perrier.db
│   └── raw_html/
├── requirements.txt
└── README_AGENT_PLAN.md
```

### File Descriptions

**`config.py`** -- Central configuration: base URL, DB file path, raw HTML directory, request delay, user-agent string, and timeout values.

**`schema.py`** -- SQLAlchemy ORM models for all four database tables: `Winery`, `ProductCuvee`, `Media`, and `SourcePage`. Defines columns, types, constraints, relationships, and defaults. The `Winery` model includes vineyard-specific fields (hectares, villages, grape varieties, certifications, sustainability notes, terroir description).

**`db.py`** -- Database engine and session setup. Creates the `data/` and `data/raw_html/` directories on import. Exposes `init_db()` to create all tables and `reset_db()` to drop and recreate the database.

**`run.py`** -- CLI entry point. Parses `--reset`, `--discover-only`, and `--verbose` flags, configures logging, and kicks off the pipeline.

**`inspect_app.py`** -- Streamlit dashboard for browsing winery data, products, media, and source pages. Five tabs: Winery Overview (metrics, vineyard/terroir section with villages and grape varieties, certifications, sustainability notes, and images), Products (filterable by collection/category/vintage with expandable detail views showing tasting notes, awards, grape varieties, and product images), Media (image gallery and video list with entity/type filters), Source Pages (crawled URL table with status code bar chart), and Export (per-table CSV download + full JSON export).

**`scrapper/discovery.py`** -- URL discovery module. Crawls seed pages (homepage, collections, about, shop, vignoble) via `requests`, parses `/sitemap.xml` (including sub-sitemaps for posts, pages, and products), falls back to Playwright for JS-rendered pages, and probes 25 known product URL paths as a safety net. Classifies each discovered URL into a page type (home, about, collection, product, shop, blog, visit, other). Filters out merchandise/accessories (glasses, carafes, gift boxes) so only champagne products are ingested. Note: the site uses root-level French paths (e.g., `/champagnes-et-cuvees/cuvee-royale-brut/`) with no language prefix -- the `/en/` prefix exists but serves identical French content.

**`scrapper/fetcher.py`** -- Page fetcher. Tries `requests.get()` first for speed; if the returned HTML is thin or missing content, falls back to Playwright with headless Chromium. Handles the site's age-gate modal via cookie injection, button-click detection, and date-of-birth form filling. Saves every fetched page as raw HTML to `data/raw_html/`, computes a SHA-256 content hash, and enforces a polite delay between requests.

**`scrapper/parser.py`** -- BeautifulSoup extraction logic, one function per page type. `parse_product_page` extracts name (from `og:title`, which is more reliable than the H1 on this site), subtitle, tasting notes (eye/nose/palate/pairing), blend, grape varieties, awards (via regex), images, videos, and JSON-LD structured data. `parse_winery_page` extracts winery name, description, founded year, and region. `parse_vineyard_page` extracts vineyard hectares, village names, grape varieties (primary and heritage), certifications (HVE3, VDC, ISO 22000, vegan -- sourced from meta description and body text), sustainability notes, and terroir description. `parse_shop_page` extracts product names, prices, and bottle sizes from WooCommerce listings and JSON-LD.

**`scrapper/normalizer.py`** -- Data cleaning and translation utilities. Normalizes URLs (strips query params, fragments, and trailing slashes; canonicalizes French/English path variants). Strips legal disclaimers from text. Translates French text to English via Google Translate (`deep_translator`). Infers product category (brut, rose, prestige, etc.) and collection (Cuvee Royale, Josephine, Parcellaire, Cuvee 200) from name and URL before translation. Extracts vintage year via regex. Deduplicates products by normalized name, keeping the richer record.

**`scrapper/pipeline.py`** -- Orchestrator that ties everything together: calls discovery to find URLs, filters to actionable page types (skips blog posts and language variants), fetches each page, routes to the appropriate parser by page type (with special vineyard parsing for `/vignoble` URLs), normalizes and translates the output, and upserts records into the database. Handles winery, product, media, and source page records with idempotent writes. Prints a summary at the end.

**`data/joseph_perrier.db`** -- Generated SQLite database file.

**`data/raw_html/`** -- Saved HTML snapshots of every fetched page, used for debugging and change detection.

## Database Schema

Four tables, all managed via SQLAlchemy ORM:

- **`winery`** -- Single row for Joseph Perrier. Name, slug, description (translated to English), founded year (1825), country, region, appellation, vineyard hectares (24), vineyard villages (JSON array), winery grape varieties (JSON array with primary/heritage types), certifications (JSON array: HVE3, VDC, ISO 22000, Vegan), sustainability notes, terroir description, website URL, source URL, timestamps.
- **`product_cuvee`** -- One row per champagne cuvee. Name, subtitle, collection, category, vintage, blend, dosage, grape varieties (JSON), tasting notes (eye/nose/palate/pairing as separate columns), awards (JSON), price, bottle sizes (JSON), source URL, timestamps. All text fields translated to English. Foreign key to `winery.id`.
- **`media`** -- Images and videos linked to either a winery or product. Polymorphic via `entity_type` + `entity_id`. Stores URL, alt text, dimensions, sort order, and source page URL.
- **`source_page`** -- Every crawled URL with its page type, HTTP status code, fetch timestamp, raw HTML file path, and content hash (SHA-256).

## Design Decisions

- **SQLite over PostgreSQL** -- Zero setup, single-file portability, trivial to demo. The SQLAlchemy ORM layer is DB-agnostic; switching to Postgres is a one-line connection string change in `db.py`.
- **French-to-English translation** -- The site serves all content in French (the `/en/` URL prefix exists but returns identical French content). All text fields are translated to English via `deep_translator` (Google Translate) after parsing. Product names are kept as-is since they are proper nouns. Category/collection inference runs on the original French text + URL slugs before translation.
- **Vineyard data as winery columns** -- Vineyard info (hectares, villages, grape varieties, certifications, sustainability, terroir) is stored directly on the winery record rather than in separate tables, since there is only one winery. The `/maison/vignoble` page is parsed by a dedicated `parse_vineyard_page` function that extracts structured data from paragraphs, meta descriptions, and regex patterns.
- **Tasting notes split into four columns** -- The site uses consistent sections (eye, nose, palate, pairing) on every product page, so storing them separately enables structured queries rather than requiring free-text search on a single blob.
- **requests + Playwright dual strategy** -- Most pages load fine with a plain HTTP GET. Playwright is only used when the response is thin (age gate, JS-rendered content), keeping the scrape fast while still handling dynamic pages.
- **og:title over H1 for product names** -- The H1 on product pages is often truncated (e.g., just "cuvee royale" for multiple products). The `og:title` meta tag reliably contains the full product name, so the parser uses it as the primary name source.
- **Known product paths as fallback** -- The collections page may be JS-rendered or gated. A hardcoded list of known product URLs (validated via HEAD requests) ensures the scraper finds all cuvees even if dynamic discovery fails.
- **Merchandise filtering** -- The e-shop contains accessories (glasses, carafes, gift boxes) alongside champagnes. Discovery filters these out by slug matching so only actual champagne products are ingested.
- **Pipeline filters to actionable pages** -- Of the ~200 URLs discovered via sitemap and seed crawling, only ~60 are actionable (product, home, about, shop, collection, visit). Blog posts, language variants, and other pages are skipped during fetch/parse to keep the scrape fast.
