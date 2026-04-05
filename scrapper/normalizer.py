import logging
import re
from urllib.parse import urlparse, urlunparse

from deep_translator import GoogleTranslator

log = logging.getLogger(__name__)

_translator = GoogleTranslator(source="fr", target="en")

STRIP_PATTERNS = [
    re.compile(r"ALCOHOL ABUSE IS DANGEROUS.*?MODERATION\.?", re.IGNORECASE | re.DOTALL),
    re.compile(r"Sale of alcoholic beverages.*?prohibited\.?", re.IGNORECASE | re.DOTALL),
    re.compile(r"To access the JOSEPH PERRIER website.*?date of birth", re.IGNORECASE | re.DOTALL),
    re.compile(r"Proof of the buyer.*?online sale\.?", re.IGNORECASE | re.DOTALL),
    re.compile(r"CODE DE LA SANTÉ.*?L\.3353-3", re.IGNORECASE | re.DOTALL),
    re.compile(r"L['']ABUS D['']ALCOOL.*?MODÉRATION\.?", re.IGNORECASE | re.DOTALL),
    re.compile(r"La vente d['']alcool.*?interdite\.?", re.IGNORECASE | re.DOTALL),
]


def normalize_url(url: str) -> str:
    """Strip query params, fragments, trailing slashes, and canonicalize paths."""
    parsed = urlparse(url)
    clean = parsed._replace(query="", fragment="")
    result = urlunparse(clean).rstrip("/")
    # Canonicalize English path variant to the French one used by the site
    result = result.replace("/champagnes-and-cuvees/", "/champagnes-et-cuvees/")
    # Strip any /en/ prefix if present (site doesn't use language prefixes in URLs)
    result = re.sub(r"(https?://[^/]+)/en/", r"\1/", result)
    return result


def normalize_text(text: str) -> str:
    """Strip legal disclaimers, excess whitespace, normalize unicode."""
    if not text:
        return ""
    for pattern in STRIP_PATTERNS:
        text = pattern.sub("", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def translate_text(text: str) -> str:
    if not text or len(text.strip()) < 3:
        return text
    try:
        # Google Translate has a 5000 char limit per request
        if len(text) > 4500:
            chunks = []
            sentences = re.split(r"(?<=[.!?])\s+", text)
            current = ""
            for s in sentences:
                if len(current) + len(s) + 1 > 4500:
                    if current:
                        chunks.append(_translator.translate(current))
                    current = s
                else:
                    current = (current + " " + s).strip()
            if current:
                chunks.append(_translator.translate(current))
            return " ".join(chunks)
        return _translator.translate(text)
    except Exception as e:
        log.warning("Translation failed for text (len=%d): %s", len(text), e)
        return text


def translate_dict_fields(data: dict, fields: list[str]) -> dict:
    for field in fields:
        val = data.get(field, "")
        if val and isinstance(val, str) and val.strip():
            data[field] = translate_text(val)
    return data


def deduplicate_products(products: list[dict]) -> list[dict]:
    """
    Merge duplicate products by canonical URL or by name similarity.

    If two products share the same normalized name, keep the one with more data.
    """
    seen = {}
    for p in products:
        key = _product_key(p)
        if key in seen:
            existing = seen[key]
            # Keep the version with more populated fields
            if _data_richness(p) > _data_richness(existing):
                seen[key] = p
        else:
            seen[key] = p
    return list(seen.values())


def _product_key(product: dict) -> str:
    """Generate a dedup key from the product name."""
    name = product.get("name", "").lower().strip()
    # Normalize common variations
    name = name.replace("cuvée", "cuvee").replace("joséphine", "josephine")
    name = re.sub(r"[^a-z0-9\s]", "", name)
    name = re.sub(r"\s+", " ", name).strip()
    return name


def _data_richness(product: dict) -> int:
    """Count how many fields have meaningful data."""
    count = 0
    for k, v in product.items():
        if k in ("source_url",):
            continue
        if isinstance(v, str) and v.strip():
            count += 1
        elif isinstance(v, list) and v:
            count += 1
        elif isinstance(v, (int, float)) and v is not None:
            count += 1
    return count


def infer_category(name: str, url: str) -> str:
    """Map product name/URL to a category."""
    combined = (name + " " + url).lower()

    if "brut nature" in combined or "brut-nature" in combined:
        return "brut nature"
    if "demi-sec" in combined or "demi sec" in combined:
        return "demi-sec"
    if "blanc de blancs" in combined or "blanc-de-blancs" in combined:
        return "blanc de blancs"
    if "rosé" in combined or "rose" in combined:
        return "rosé"
    if "joséphine" in combined or "josephine" in combined:
        return "prestige"
    if "parcellaire" in combined or "ciergelot" in combined or "cote-a-bras" in combined or "côte à bras" in combined:
        return "parcellaire"
    if "cuvée 200" in combined or "cuvee 200" in combined or "cuvee-200" in combined:
        return "anniversary"
    if re.search(r"vintage\b", combined) or re.search(r"millésim", combined):
        return "vintage"
    if "brut" in combined:
        return "brut"
    return "other"


def infer_collection(name: str, url: str) -> str:
    """Infer the collection from product name/URL."""
    combined = (name + " " + url).lower()

    if "joséphine" in combined or "josephine" in combined:
        return "Joséphine"
    if "parcellaire" in combined or "ciergelot" in combined or "cote-a-bras" in combined or "côte à bras" in combined:
        return "Parcellaire"
    if "cuvée 200" in combined or "cuvee 200" in combined or "cuvee-200" in combined:
        return "Cuvée 200"
    if "cuvée royale" in combined or "cuvee royale" in combined or "cuvee-royale" in combined:
        return "Cuvée Royale"
    return ""


def extract_vintage_year(name: str) -> int | None:
    """Extract a 4-digit year from the product name."""
    match = re.search(r"\b(19|20)\d{2}\b", name)
    if match:
        return int(match.group(0))
    return None


def normalize_product(data: dict) -> dict:
    """Apply all normalizations to a parsed product dict."""
    data["name"] = normalize_text(data.get("name", ""))
    data["description"] = normalize_text(data.get("description", ""))
    data["tasting_eye"] = normalize_text(data.get("tasting_eye", ""))
    data["tasting_nose"] = normalize_text(data.get("tasting_nose", ""))
    data["tasting_palate"] = normalize_text(data.get("tasting_palate", ""))
    data["food_pairing"] = normalize_text(data.get("food_pairing", ""))
    data["blend"] = normalize_text(data.get("blend", ""))
    data["dosage"] = normalize_text(data.get("dosage", ""))
    data["reserve_wine_pct"] = normalize_text(data.get("reserve_wine_pct", ""))
    data["aging_duration"] = normalize_text(data.get("aging_duration", ""))

    # Infer category/collection BEFORE translation (uses French names + URL slugs)
    name = data.get("name", "")
    url = data.get("source_url", "")

    if not data.get("category"):
        data["category"] = infer_category(name, url)
    if not data.get("collection"):
        data["collection"] = infer_collection(name, url)
    if data.get("vintage") is None:
        data["vintage"] = extract_vintage_year(name)
    if data.get("source_url"):
        data["source_url"] = normalize_url(data["source_url"])

    # Translate French text fields to English (skip name — product names are proper nouns)
    translate_dict_fields(data, [
        "description", "tasting_eye", "tasting_nose", "tasting_palate",
        "food_pairing", "blend", "dosage", "reserve_wine_pct", "aging_duration",
    ])

    return data
