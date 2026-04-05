import json
import logging
from datetime import datetime, timezone

from db import Session, init_db
from schema import Winery, ProductCuvee, Media, SourcePage
from scrapper.discovery import discover_urls
from scrapper.fetcher import fetch, close_browser
from scrapper.parser import parse_product_page, parse_winery_page, parse_vineyard_page, parse_shop_page
from scrapper.normalizer import normalize_product, normalize_text, normalize_url, deduplicate_products, translate_text

import config

log = logging.getLogger(__name__)


def _upsert_winery(session) -> Winery:
    """Create or return the single Joseph Perrier winery record."""
    winery = session.query(Winery).filter_by(name="Joseph Perrier").first()
    if not winery:
        winery = Winery(
            name="Joseph Perrier",
            slug="joseph-perrier",
            country="France",
            region="Champagne",
            website_url=config.BASE_URL,
            source_url=config.BASE_URL + "/",
        )
        session.add(winery)
        session.flush()
        log.info("Created winery record: %s (id=%d)", winery.name, winery.id)
    return winery


def _update_winery(session, winery: Winery, data: dict):
    """Update winery fields from parsed data if we have better data."""
    if data.get("description") and (not winery.description or len(data["description"]) > len(winery.description)):
        cleaned = normalize_text(data["description"])
        winery.description = translate_text(cleaned)
    if data.get("founded_year") and not winery.founded_year:
        winery.founded_year = data["founded_year"]
    if data.get("appellation") and not winery.appellation:
        winery.appellation = data["appellation"]
    winery.updated_at = datetime.now(timezone.utc)


def _update_winery_vineyard(session, winery: Winery, data: dict):
    if data.get("vineyard_hectares") and not winery.vineyard_hectares:
        winery.vineyard_hectares = data["vineyard_hectares"]
    if data.get("vineyard_villages") and not winery.vineyard_villages_json:
        winery.vineyard_villages_json = json.dumps(data["vineyard_villages"])
    if data.get("grape_varieties") and not winery.winery_grape_varieties_json:
        winery.winery_grape_varieties_json = json.dumps(data["grape_varieties"])
    if data.get("certifications") and not winery.certifications_json:
        winery.certifications_json = json.dumps(data["certifications"])
    if data.get("sustainability_notes") and (not winery.sustainability_notes or
            len(data["sustainability_notes"]) > len(winery.sustainability_notes)):
        winery.sustainability_notes = translate_text(normalize_text(data["sustainability_notes"]))
    if data.get("terroir_description") and (not winery.terroir_description or
            len(data["terroir_description"]) > len(winery.terroir_description)):
        winery.terroir_description = translate_text(normalize_text(data["terroir_description"]))
    winery.updated_at = datetime.now(timezone.utc)
    log.info("Updated winery vineyard data: %.0f ha, %d villages, %d grape varieties, %d certifications",
             winery.vineyard_hectares or 0,
             len(data.get("vineyard_villages", [])),
             len(data.get("grape_varieties", [])),
             len(data.get("certifications", [])))


def _upsert_product(session, winery_id: int, data: dict) -> ProductCuvee | None:
    """Insert or update a product record. Dedup by name."""
    name = data.get("name", "").strip()
    if not name:
        log.warning("Skipping product with no name from %s", data.get("source_url"))
        return None

    product = session.query(ProductCuvee).filter_by(
        winery_id=winery_id, name=name
    ).first()

    if product:
        for field in ("subtitle", "collection", "category", "blend", "dosage",
                      "description", "tasting_eye", "tasting_nose", "tasting_palate",
                      "food_pairing", "reserve_wine_pct", "aging_duration"):
            new_val = data.get(field, "")
            old_val = getattr(product, field, "") or ""
            if new_val and len(new_val) > len(old_val):
                setattr(product, field, new_val)
        if data.get("vintage") and not product.vintage:
            product.vintage = data["vintage"]
            product.is_vintage = True
        if data.get("price_eur") and not product.price_eur:
            product.price_eur = data["price_eur"]
        if data.get("grape_varieties"):
            product.grape_varieties = json.dumps(data["grape_varieties"])
        if data.get("awards"):
            product.awards_json = json.dumps(data["awards"])
        if data.get("bottle_sizes"):
            product.bottle_sizes_json = json.dumps(data["bottle_sizes"])
        product.updated_at = datetime.now(timezone.utc)
        log.info("Updated product: %s", name)
    else:
        product = ProductCuvee(
            winery_id=winery_id,
            name=name,
            subtitle=data.get("subtitle", ""),
            collection=data.get("collection", ""),
            category=data.get("category", ""),
            vintage=data.get("vintage"),
            is_vintage=data.get("vintage") is not None,
            blend=data.get("blend", ""),
            dosage=data.get("dosage", ""),
            grape_varieties=json.dumps(data.get("grape_varieties", [])),
            reserve_wine_pct=data.get("reserve_wine_pct", ""),
            aging_duration=data.get("aging_duration", ""),
            alcohol_pct=data.get("alcohol_pct"),
            description=data.get("description", ""),
            tasting_eye=data.get("tasting_eye", ""),
            tasting_nose=data.get("tasting_nose", ""),
            tasting_palate=data.get("tasting_palate", ""),
            food_pairing=data.get("food_pairing", ""),
            awards_json=json.dumps(data.get("awards", [])),
            price_eur=data.get("price_eur"),
            bottle_sizes_json=json.dumps(data.get("bottle_sizes", [])),
            source_url=data.get("source_url", ""),
        )
        session.add(product)
        session.flush()
        log.info("Created product: %s (id=%d)", name, product.id)

    return product


def _upsert_media(session, entity_type: str, entity_id: int,
                   images: list[dict], videos: list[str], source_url: str):
    """Insert media records, skipping duplicates by URL."""
    for i, img in enumerate(images):
        url = img if isinstance(img, str) else img.get("url", "")
        if not url:
            continue
        existing = session.query(Media).filter_by(url=url, entity_id=entity_id).first()
        if existing:
            continue
        media = Media(
            entity_type=entity_type,
            entity_id=entity_id,
            media_type="image",
            url=url,
            alt_text=img.get("alt_text", "") if isinstance(img, dict) else "",
            width=img.get("width") if isinstance(img, dict) else None,
            height=img.get("height") if isinstance(img, dict) else None,
            source_page_url=source_url,
            sort_order=i,
        )
        session.add(media)

    for i, vid_url in enumerate(videos):
        existing = session.query(Media).filter_by(url=vid_url, entity_id=entity_id).first()
        if existing:
            continue
        media = Media(
            entity_type=entity_type,
            entity_id=entity_id,
            media_type="video",
            url=vid_url,
            source_page_url=source_url,
            sort_order=i,
        )
        session.add(media)


def _log_source_page(session, url: str, page_type: str, status_code: int,
                      raw_html_path: str, content_hash: str, fetched_at):
    """Insert or update a source_page record."""
    normalized = normalize_url(url)
    sp = session.query(SourcePage).filter_by(url=normalized).first()
    if sp:
        sp.status_code = status_code
        sp.fetched_at = fetched_at
        sp.raw_html_path = raw_html_path
        sp.content_hash = content_hash
    else:
        sp = SourcePage(
            url=normalized,
            page_type=page_type,
            status_code=status_code,
            fetched_at=fetched_at,
            raw_html_path=raw_html_path,
            content_hash=content_hash,
        )
        session.add(sp)


def _update_prices(session, winery_id: int, shop_items: list[dict]):
    """Match shop items to existing products and update prices."""
    for item in shop_items:
        if not item.get("name") or not item.get("price_eur"):
            continue
        products = session.query(ProductCuvee).filter_by(winery_id=winery_id).all()
        item_name = item["name"].lower().strip()
        for product in products:
            if product.name.lower().strip() in item_name or item_name in product.name.lower().strip():
                if not product.price_eur:
                    product.price_eur = item["price_eur"]
                    log.info("Updated price for %s: €%.2f", product.name, item["price_eur"])
                if item.get("bottle_sizes"):
                    product.bottle_sizes_json = json.dumps(item["bottle_sizes"])
                break


def run_pipeline(discover_only: bool = False):
    """
    Main pipeline: discover URLs, fetch, parse, normalize, store.
    """
    init_db()
    session = Session()

    try:
        ### Discover URLs
        log.info("=== Starting URL discovery ===")
        urls = discover_urls()
        log.info("Discovered %d English pages", len(urls))

        if discover_only:
            for url, ptype in urls:
                print(f"  [{ptype:10s}] {url}")
            return

        ### Upsert winery record
        winery = _upsert_winery(session)
        session.commit()

        ### Fetch & parse each URL (skip 'other' pages — blog posts, language variants)
        actionable_types = {"home", "about", "collection", "product", "shop", "visit"}
        urls = [(u, t) for u, t in urls if t in actionable_types]
        log.info("=== Starting fetch & parse (%d actionable pages) ===", len(urls))
        for i, (url, page_type) in enumerate(urls, 1):
            log.info("[%d/%d] Fetching [%s] %s", i, len(urls), page_type, url)

            try:
                html, status, raw_path, chash, fetched_at = fetch(url)
            except Exception as e:
                log.error("Fetch error for %s: %s", url, e)
                continue

            _log_source_page(session, url, page_type, status, raw_path, chash, fetched_at)

            if not html:
                log.warning("No HTML content for %s", url)
                session.commit()
                continue

            try:
                if page_type == "product":
                    data = parse_product_page(html, url)
                    data = normalize_product(data)
                    product = _upsert_product(session, winery.id, data)
                    if product:
                        _upsert_media(session, "product", product.id,
                                      data.get("images", []), data.get("videos", []), url)

                elif page_type in ("home", "about"):
                    # Vignoble page gets special vineyard parsing
                    if "/vignoble" in url:
                        vdata = parse_vineyard_page(html, url)
                        _update_winery_vineyard(session, winery, vdata)
                        _upsert_media(session, "winery", winery.id,
                                      vdata.get("images", []), [], url)
                    data = parse_winery_page(html, url)
                    _update_winery(session, winery, data)
                    _upsert_media(session, "winery", winery.id,
                                  data.get("images", []), [], url)

                elif page_type == "shop":
                    items = parse_shop_page(html, url)
                    _update_prices(session, winery.id, items)

            except Exception as e:
                log.error("Parse error for %s: %s", url, e)

            session.commit()

        ### Summary
        product_count = session.query(ProductCuvee).count()
        media_count = session.query(Media).count()
        page_count = session.query(SourcePage).count()
        log.info("=== Pipeline complete ===")
        log.info("  Winery: %s (founded %s, %.0f ha)", winery.name, winery.founded_year, winery.vineyard_hectares or 0)
        log.info("  Products: %d", product_count)
        log.info("  Media: %d", media_count)
        log.info("  Source pages: %d", page_count)

    finally:
        session.close()
        close_browser()
