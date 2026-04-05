import json
import logging
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

log = logging.getLogger(__name__)


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _text(el) -> str:
    """Safely extract stripped text from an element or None."""
    if el is None:
        return ""
    return el.get_text(separator=" ", strip=True)


def _get_text_until_next_heading(el) -> str:
    """Collect all text nodes after `el` until the next heading element."""
    parts = []
    for sibling in el.next_siblings:
        if isinstance(sibling, Tag) and sibling.name in ("h1", "h2", "h3", "h4", "h5", "strong"):
            break
        text = _text(sibling) if isinstance(sibling, Tag) else str(sibling).strip()
        if text:
            parts.append(text)
    return " ".join(parts).strip()


def _find_section_by_keywords(soup: BeautifulSoup, keywords: list[str]) -> str:
    """
    Find a heading containing any of the keywords and return text until next heading.
    Searches h2, h3, h4, strong, and also div/span with certain classes.
    """
    for tag in soup.find_all(["h2", "h3", "h4", "h5", "strong", "p"]):
        tag_text = _text(tag).lower()
        if any(kw in tag_text for kw in keywords):
            text = _get_text_until_next_heading(tag)
            if not text:
                parent = tag.parent
                if parent:
                    text = _text(parent)
                    heading_text = _text(tag)
                    if heading_text and text.startswith(heading_text):
                        text = text[len(heading_text):].strip()
            return text
    return ""


def _extract_json_ld(soup: BeautifulSoup) -> dict | None:
    """Extract JSON-LD Product schema if present."""
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string)
            if isinstance(data, list):
                for item in data:
                    if item.get("@type") == "Product":
                        return item
            elif isinstance(data, dict):
                if data.get("@type") == "Product":
                    return data
                for item in data.get("@graph", []):
                    if item.get("@type") == "Product":
                        return item
        except (json.JSONDecodeError, TypeError):
            continue
    return None


def _extract_images(soup: BeautifulSoup, base_url: str) -> list[dict]:
    """Extract all meaningful images from the page."""
    images = []
    seen_urls = set()
    for img in soup.find_all("img"):
        src = img.get("src") or img.get("data-src") or img.get("data-lazy-src")
        if not src:
            continue
        src = urljoin(base_url, src)
        if any(skip in src.lower() for skip in
               ["pixel", "tracking", "spacer", "1x1", "favicon", ".svg", "gravatar"]):
            continue
        if src in seen_urls:
            continue
        seen_urls.add(src)

        width = img.get("width")
        height = img.get("height")
        images.append({
            "url": src,
            "alt_text": img.get("alt", ""),
            "width": int(width) if width and width.isdigit() else None,
            "height": int(height) if height and height.isdigit() else None,
        })
    return images


def _extract_videos(soup: BeautifulSoup, base_url: str) -> list[str]:
    """Extract video URLs from iframes (YouTube/Vimeo embeds)."""
    videos = []
    for iframe in soup.find_all("iframe"):
        src = iframe.get("src") or ""
        if any(host in src for host in ["youtube.com", "youtu.be", "vimeo.com"]):
            videos.append(urljoin(base_url, src))
    for video in soup.find_all("video"):
        src = video.get("src")
        if src:
            videos.append(urljoin(base_url, src))
        for source in video.find_all("source"):
            src = source.get("src")
            if src:
                videos.append(urljoin(base_url, src))
    return videos


def _extract_awards(soup: BeautifulSoup) -> list[dict]:
    """Try to extract award/rating badges from the page."""
    awards = []
    text = soup.get_text()
    award_patterns = [
        (r"Decanter[:\s]*(\d{2,3})", "Decanter"),
        (r"James\s+Suckling[:\s]*(\d{2,3})", "James Suckling"),
        (r"Jancis\s+Robinson[:\s]*([\d.]+)", "Jancis Robinson"),
        (r"Wine\s+Spectator[:\s]*(\d{2,3})", "Wine Spectator"),
        (r"Robert\s+Parker[:\s]*(\d{2,3})", "Robert Parker"),
        (r"Wine\s+Advocate[:\s]*(\d{2,3})", "Wine Advocate"),
    ]
    for pattern, source in award_patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            awards.append({"source": source, "score": match.group(1)})
    return awards


def parse_product_page(html: str, url: str) -> dict:
    """
    Parse a product/cuvée page.

    Returns a dict with all product fields for the schema.
    """
    soup = _soup(html)
    data = {
        "name": "",
        "subtitle": "",
        "collection": "",
        "category": "",
        "vintage": None,
        "description": "",
        "blend": "",
        "dosage": "",
        "grape_varieties": [],
        "reserve_wine_pct": "",
        "aging_duration": "",
        "alcohol_pct": None,
        "tasting_eye": "",
        "tasting_nose": "",
        "tasting_palate": "",
        "food_pairing": "",
        "awards": [],
        "images": [],
        "videos": [],
        "price_eur": None,
        "bottle_sizes": [],
        "source_url": url,
    }

    ### Name (prefer og:title — H1 often truncates the full product name)
    h1 = soup.find("h1")
    og = soup.find("meta", property="og:title")
    if og and og.get("content"):
        name = og["content"]
        # Strip common suffixes like "- Champagne Joseph Perrier"
        for suffix in [" - Champagne Joseph Perrier", " – Champagne Joseph Perrier",
                       " | Champagne Joseph Perrier", " | Joseph Perrier"]:
            if name.endswith(suffix):
                name = name[: -len(suffix)]
        data["name"] = name.strip()
    elif h1:
        data["name"] = _text(h1)

    ### Subtitle (look for h2/h3 immediately after h1)
    if h1:
        subtitle_el = h1.find_next_sibling(["h2", "h3", "p"])
        if subtitle_el and subtitle_el.name in ("h2", "h3"):
            data["subtitle"] = _text(subtitle_el)

    ### Collection (from breadcrumb)
    breadcrumb = soup.find("nav", class_=re.compile(r"breadcrumb", re.I))
    if not breadcrumb:
        breadcrumb = soup.find(class_=re.compile(r"breadcrumb", re.I))
    if breadcrumb:
        crumbs = breadcrumb.find_all("a")
        for crumb in crumbs:
            crumb_text = _text(crumb).lower()
            if any(c in crumb_text for c in ["cuvée royale", "cuvee royale", "joséphine",
                                              "josephine", "parcellaire", "cuvée 200", "cuvee 200"]):
                data["collection"] = _text(crumb)
                break

    ### Description
    og_desc = soup.find("meta", property="og:description")
    if og_desc:
        data["description"] = og_desc.get("content", "")
    for p in soup.find_all("p"):
        text = _text(p)
        if len(text) > 80 and not any(skip in text.lower() for skip in
                                       ["alcohol abuse", "cookie", "javascript"]):
            data["description"] = text
            break

    ### Tasting Notes
    data["tasting_eye"] = _find_section_by_keywords(
        soup, ["to the eye", "à l'œil", "a l'oeil", "the eye"]
    )
    data["tasting_nose"] = _find_section_by_keywords(
        soup, ["on the nose", "au nez", "the nose"]
    )
    data["tasting_palate"] = _find_section_by_keywords(
        soup, ["in the mouth", "en bouche", "the mouth", "on the palate", "palate"]
    )
    data["food_pairing"] = _find_section_by_keywords(
        soup, ["food & wine", "food and wine", "food pairing", "accord", "pairing"]
    )

    ### Blend
    data["blend"] = _find_section_by_keywords(
        soup, ["blend", "assemblage", "grape composition"]
    )

    ### Dosage
    data["dosage"] = _find_section_by_keywords(
        soup, ["dosage"]
    )

    ### Grape varieties
    grape_text = data["blend"] or ""
    known_grapes = ["Chardonnay", "Pinot Noir", "Meunier", "Pinot Meunier"]
    found_grapes = [g for g in known_grapes if g.lower() in grape_text.lower()]
    data["grape_varieties"] = found_grapes

    ### Reserve wine
    data["reserve_wine_pct"] = _find_section_by_keywords(
        soup, ["reserve wine", "vins de réserve"]
    )

    data["aging_duration"] = _find_section_by_keywords(
    ### Aging
        soup, ["aging", "ageing", "vieillissement", "cellar", "cave"]
    )

    ### Awards
    data["awards"] = _extract_awards(soup)

    ### Images
    data["images"] = _extract_images(soup, url)

    ### Videos
    data["videos"] = _extract_videos(soup, url)

    ### JSON-LD enrichment
    ld = _extract_json_ld(soup)
    if ld:
        if not data["name"] and ld.get("name"):
            data["name"] = ld["name"]
        if not data["description"] and ld.get("description"):
            data["description"] = ld["description"]
        offers = ld.get("offers", {})
        if isinstance(offers, dict) and offers.get("price"):
            try:
                data["price_eur"] = float(offers["price"])
            except (ValueError, TypeError):
                pass
        if isinstance(offers, list):
            for offer in offers:
                if offer.get("price"):
                    try:
                        data["price_eur"] = float(offer["price"])
                        break
                    except (ValueError, TypeError):
                        pass

    return data


def parse_winery_page(html: str, url: str) -> dict:
    """
    Parse the winery home/about page.

    Returns a dict with winery fields.
    """
    soup = _soup(html)
    data = {
        "name": "Joseph Perrier",
        "description": "",
        "founded_year": None,
        "country": "France",
        "region": "Champagne",
        "appellation": "",
        "images": [],
        "source_url": url,
    }

    ### Name
    og_name = soup.find("meta", property="og:site_name")
    if og_name:
        data["name"] = og_name.get("content", data["name"])

    ### Description
    og_desc = soup.find("meta", property="og:description")
    if og_desc:
        data["description"] = og_desc.get("content", "")

    for p in soup.find_all("p"):
        text = _text(p)
        if len(text) > 100 and not any(skip in text.lower() for skip in
                                        ["alcohol abuse", "cookie", "javascript"]):
            if len(text) > len(data["description"]):
                data["description"] = text

    ### Founded Year
    page_text = soup.get_text()
    year_match = re.search(r"\b1825\b", page_text)
    if year_match:
        data["founded_year"] = 1825
    else:
        match = re.search(r"(?:founded|since|depuis|créée?)\s+(?:in\s+)?(\d{4})", page_text, re.I)
        if match:
            data["founded_year"] = int(match.group(1))

    ### Appellation
    if "châlons" in page_text.lower() or "chalons" in page_text.lower():
        data["appellation"] = "Châlons-en-Champagne"

    ### Images
    data["images"] = _extract_images(soup, url)

    return data


def parse_vineyard_page(html: str, url: str) -> dict:
    soup = _soup(html)
    data = {
        "vineyard_hectares": None,
        "vineyard_villages": [],
        "grape_varieties": [],
        "certifications": [],
        "sustainability_notes": "",
        "terroir_description": "",
        "images": [],
        "source_url": url,
    }

    # Include meta description content for cert detection (HVE3/VDC live there)
    page_text = soup.get_text(" ", strip=True)
    meta_desc = soup.find("meta", attrs={"name": "description"})
    if meta_desc and meta_desc.get("content"):
        page_text = meta_desc["content"] + " " + page_text
    og_desc = soup.find("meta", property="og:description")
    if og_desc and og_desc.get("content"):
        page_text = og_desc["content"] + " " + page_text

    paragraphs = []
    for p in soup.find_all("p"):
        t = _text(p)
        if len(t) > 30 and not any(skip in t.lower() for skip in
                                    ["alcohol", "cookie", "javascript", "politique",
                                     "mineur", "santé publique", "modération"]):
            paragraphs.append(t)

    ### Hectares
    ha_match = re.search(r"(\d+)\s*ha\b", page_text, re.I)
    if ha_match:
        data["vineyard_hectares"] = float(ha_match.group(1))

    ### Villages — extract from the paragraph mentioning hectares/vignes
    for p in paragraphs:
        if "ha " in p.lower() or "vignes" in p.lower() or "hectar" in p.lower():
            village_match = re.search(r"\(([A-ZÀ-Ý][a-zà-ÿ]+(?:[\s,]+(?:et\s+)?[A-ZÀ-Ý]?[a-zà-ÿ]+)*)\)", p)
            if village_match:
                raw = village_match.group(1)
                # Split on commas and " et " (French "and")
                parts = re.split(r",\s*|\s+et\s+", raw)
                data["vineyard_villages"] = [v.strip() for v in parts if v.strip()]
            break

    ### Grape varieties
    known_main = ["Chardonnay", "Pinot Noir", "Meunier", "Pinot Meunier"]
    known_heritage = ["Arbane", "Petit Meslier", "Pinot Blanc", "Pinot Gris"]
    all_known = known_main + known_heritage
    for grape in all_known:
        if grape.lower() in page_text.lower():
            entry = {"name": grape, "type": "heritage" if grape in known_heritage else "primary"}
            data["grape_varieties"].append(entry)

    ### Certifications — search across page_text (includes meta description)
    cert_patterns = [
        (r"HVE\s*3", "HVE3 (High Environmental Value)"),
        (r"VDC\b|Viticulture\s+Durable\s+en\s+Champagne", "VDC (Sustainable Viticulture in Champagne)"),
        (r"ISO\s*22000", "ISO 22000 (Food Safety)"),
        (r"(?:certification\s+)?vegan\b", "Vegan"),
    ]
    for pattern, label in cert_patterns:
        if re.search(pattern, page_text, re.I):
            data["certifications"].append(label)

    ### Sustainability notes — paragraph about sustainable practices
    for p in paragraphs:
        low = p.lower()
        if any(kw in low for kw in ["durable", "sustainable", "environnement",
                                     "biodiversit", "enherbement", "grassing"]):
            if len(p) > len(data["sustainability_notes"]):
                data["sustainability_notes"] = p

    ### Terroir description — opening paragraph about the vineyard soul/philosophy
    #   Exclude the sustainability paragraph to avoid duplication
    for p in paragraphs:
        if p == data["sustainability_notes"]:
            continue
        low = p.lower()
        if any(kw in low for kw in ["vignoble", "terroir", "vineyard",
                                     "savoir-faire", "raisins", "grapes",
                                     "âme", "soul", "inspiration"]):
            if len(p) > len(data["terroir_description"]):
                data["terroir_description"] = p

    ### Images
    data["images"] = _extract_images(soup, url)

    return data


def parse_shop_page(html: str, url: str) -> list[dict]:
    """
    Parse the e-shop/shop page for product prices and bottle sizes.

    Returns a list of {name, price_eur, bottle_sizes, url} dicts.
    """
    soup = _soup(html)
    items = []

    product_els = soup.find_all(class_=re.compile(r"product", re.I))
    if not product_els:
        product_els = soup.find_all("li", class_=re.compile(r"product", re.I))

    for el in product_els:
        item = {"name": "", "price_eur": None, "bottle_sizes": [], "url": ""}

        ### Name
        title_el = el.find(["h2", "h3", "h4", "a"])
        if title_el:
            item["name"] = _text(title_el)

        ### Price
        price_el = el.find(class_=re.compile(r"price|amount", re.I))
        if price_el:
            price_text = _text(price_el)
            price_match = re.search(r"[\d,.]+", price_text.replace(",", "."))
            if price_match:
                try:
                    item["price_eur"] = float(price_match.group())
                except ValueError:
                    pass

        ### Link
        link_el = el.find("a", href=True)
        if link_el:
            item["url"] = urljoin(url, link_el["href"])

        ### Bottle Sizes (from variant selectors if present)
        for option in el.find_all("option"):
            opt_text = _text(option)
            size_match = re.search(r"(\d+\.?\d*)\s*(cl|ml|l)\b", opt_text, re.I)
            if size_match:
                item["bottle_sizes"].append(size_match.group(0))

        if item["name"]:
            items.append(item)

    ### Also try JSON-LD for shop products
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string)
            products = []
            if isinstance(data, list):
                products = data
            elif isinstance(data, dict):
                products = data.get("@graph", [data])

            for prod in products:
                if prod.get("@type") != "Product":
                    continue
                item = {
                    "name": prod.get("name", ""),
                    "price_eur": None,
                    "bottle_sizes": [],
                    "url": prod.get("url", ""),
                }
                offers = prod.get("offers", {})
                if isinstance(offers, dict) and offers.get("price"):
                    try:
                        item["price_eur"] = float(offers["price"])
                    except (ValueError, TypeError):
                        pass
                if item["name"]:
                    if not any(existing["name"] == item["name"] for existing in items):
                        items.append(item)
        except (json.JSONDecodeError, TypeError):
            continue

    return items
