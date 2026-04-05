import logging
import re
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlparse, urljoin, urldefrag

import requests
from bs4 import BeautifulSoup

import config

log = logging.getLogger(__name__)

SEED_PATHS = [
    "/",
    "/champagnes/",
    "/champagnes-cuvees/",
    "/champagnes-et-cuvees/",
    "/maison/",
    "/maison/famille/",
    "/maison/histoire/",
    "/maison/caves/",
    "/maison/vignoble/",
    "/e-shop/",
    "/shop/",
    "/visites/",
]

KNOWN_PRODUCT_PATHS = [
    "/champagnes-et-cuvees/cuvee-royale-brut/",
    "/champagnes-et-cuvees/cuvee-royale-brut-rose/",
    "/champagnes-et-cuvees/cuvee-royale-brut-blanc-de-blancs/",
    "/champagnes-et-cuvees/cuvee-royale-brut-nature/",
    "/champagnes-et-cuvees/cuvee-royale-demi-sec/",
    "/champagnes-et-cuvees/cuvee-royale-vintage-2018/",
    "/champagnes-et-cuvees/cuvee-ciergelot-2020/",
    "/champagnes-et-cuvees/la-cote-a-bras-2016/",
    "/champagnes-et-cuvees/josephine-2014/",
    "/champagnes-et-cuvees/cuvee-200/",
    "/champagnes-et-cuvees/josephine-2004/",
    "/champagnes-et-cuvees/josephine-2008/",
    "/champagnes-et-cuvees/josephine-2012/",
    "/champagnes-et-cuvees/cuvee-royale-vintage-2009/",
    "/champagnes-et-cuvees/cuvee-royale-vintage-2012/",
    "/champagnes-et-cuvees/cuvee-royale-vintage-2013/",
    "/champagnes-et-cuvees/cuvee-royale-2015/",
    "/champagnes-et-cuvees/la-cote-a-bras-2008/",
    "/champagnes-et-cuvees/la-cote-a-bras-2009/",
    "/champagnes-et-cuvees/la-cote-a-bras-2010/",
    "/champagnes-et-cuvees/la-cote-a-bras-2011/",
    "/champagnes-et-cuvees/la-cote-a-bras-2012/",
    "/champagnes-et-cuvees/la-cote-a-bras-2013/",
    "/champagnes-et-cuvees/la-cote-a-bras-2014/",
    "/champagnes-et-cuvees/la-cote-a-bras-2015-2/",
]

# Paths that are merchandise/accessories, not champagne products
MERCHANDISE_SLUGS = {
    "verres-absolus", "6-verres", "carafe", "affiches", "affiche",
    "bougie", "tote-bag", "porte-cle", "casquette", "tablier",
    "couteau", "cartes-postales", "coffret", "caisse", "bon-cadeau",
}


def _strip_qs_and_fragment(url: str) -> str:
    parsed = urlparse(url)
    clean = parsed._replace(query="", fragment="")
    return clean.geturl().rstrip("/")


def _extract_links(html: str, base_url: str) -> set[str]:
    soup = BeautifulSoup(html, "lxml")
    links = set()
    root_netloc = urlparse(config.BASE_URL).netloc
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("javascript:", "mailto:", "tel:", "#")):
            continue
        absolute = urljoin(base_url, href)
        absolute = urldefrag(absolute)[0]
        parsed = urlparse(absolute)
        if parsed.netloc and parsed.netloc != root_netloc:
            continue
        links.add(absolute)
    return links


def _fetch_simple(url: str) -> str | None:
    try:
        resp = requests.get(
            url,
            headers={"User-Agent": config.USER_AGENT},
            timeout=config.REQUEST_TIMEOUT,
        )
        if resp.status_code == 200:
            return resp.text
    except requests.RequestException as e:
        log.warning("Failed to fetch %s: %s", url, e)
    return None


def _fetch_with_playwright(url: str) -> str | None:
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            context = browser.new_context(user_agent=config.USER_AGENT)
            context.add_cookies([
                {"name": "age_verified", "value": "1", "domain": ".josephperrier.com", "path": "/"},
                {"name": "age-verified", "value": "1", "domain": ".josephperrier.com", "path": "/"},
                {"name": "agegate", "value": "1", "domain": ".josephperrier.com", "path": "/"},
            ])
            page = context.new_page()
            page.goto(url, timeout=config.PLAYWRIGHT_TIMEOUT, wait_until="networkidle")
            page.wait_for_timeout(2000)
            for selector in [
                "button:has-text('Yes')", "button:has-text('OUI')",
                "button:has-text('Enter')", "button:has-text('Entrer')",
            ]:
                try:
                    btn = page.locator(selector).first
                    if btn.is_visible(timeout=1000):
                        btn.click()
                        page.wait_for_load_state("networkidle", timeout=10000)
                        break
                except Exception:
                    continue
            html = page.content()
            browser.close()
            return html
    except Exception as e:
        log.warning("Playwright discovery fetch failed for %s: %s", url, e)
        return None


def _try_sitemap(base_url: str) -> set[str]:
    urls = set()
    for path in ["/sitemap.xml", "/sitemap_index.xml"]:
        sitemap_url = base_url.rstrip("/") + path
        html = _fetch_simple(sitemap_url)
        if not html:
            continue
        try:
            root = ET.fromstring(html)
            ns = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
            for sitemap in root.findall(".//sm:sitemap/sm:loc", ns):
                sub_url = sitemap.text.strip()
                sub_html = _fetch_simple(sub_url)
                if sub_html:
                    try:
                        sub_root = ET.fromstring(sub_html)
                        for loc in sub_root.findall(".//sm:url/sm:loc", ns):
                            urls.add(loc.text.strip())
                    except ET.ParseError:
                        pass
            for loc in root.findall(".//sm:url/sm:loc", ns):
                urls.add(loc.text.strip())
        except ET.ParseError:
            log.warning("Could not parse sitemap at %s", sitemap_url)
    return urls


def _probe_known_products(base_url: str) -> set[str]:
    valid = set()
    for path in KNOWN_PRODUCT_PATHS:
        url = base_url.rstrip("/") + path
        try:
            resp = requests.head(
                url,
                headers={"User-Agent": config.USER_AGENT},
                timeout=config.REQUEST_TIMEOUT,
                allow_redirects=True,
            )
            if resp.status_code == 200:
                valid.add(resp.url)
                log.info("  Found product: %s", path)
            time.sleep(0.3)
        except requests.RequestException:
            continue
    return valid


def _is_merchandise(url: str) -> bool:
    slug = urlparse(url).path.rstrip("/").split("/")[-1]
    return any(m in slug for m in MERCHANDISE_SLUGS)


def classify_url(url: str) -> str:
    path = urlparse(url).path.lower().rstrip("/")

    if path in ("", "/"):
        return "home"

    if re.search(r"^/maison", path):
        return "about"

    # Product pages: individual champagne under /champagnes-et-cuvees/{slug}
    if re.search(r"^/champagnes-et-cuvees/.+", path):
        if _is_merchandise(url):
            return "shop"
        return "product"

    # Collection/showcase listing pages
    if re.search(r"^/champagnes(-et-cuvees|-cuvees|-and-cuvees)?/?$", path):
        return "collection"

    if re.search(r"^/(e-shop|shop)", path):
        return "shop"

    if re.search(r"^/(jojo-mag|jojo-chefs|actualite|blog)", path):
        return "blog"

    if re.search(r"^/(visites|pavillon)", path):
        return "visit"

    return "other"


def discover_urls() -> list[tuple[str, str]]:
    all_raw_urls: set[str] = set()

    # 1. Crawl seed pages
    for seed_path in SEED_PATHS:
        seed_url = config.BASE_URL.rstrip("/") + seed_path
        log.info("Fetching seed page: %s", seed_url)
        html = _fetch_simple(seed_url)
        if html:
            links = _extract_links(html, seed_url)
            all_raw_urls.update(links)
            all_raw_urls.add(seed_url)

    # 2. Parse sitemap (this is the most reliable source)
    log.info("Checking sitemap...")
    sitemap_urls = _try_sitemap(config.BASE_URL)
    all_raw_urls.update(sitemap_urls)
    log.info("Sitemap yielded %d URLs", len(sitemap_urls))

    # 3. If no product pages found yet, try Playwright on collections page
    product_found = any(
        "/champagnes-et-cuvees/" in u and urlparse(u).path.rstrip("/").count("/") >= 2
        for u in all_raw_urls
    )
    if not product_found:
        log.info("No product links found via requests/sitemap. Trying Playwright...")
        for coll_path in ["/champagnes-cuvees/", "/champagnes-et-cuvees/", "/champagnes/"]:
            coll_url = config.BASE_URL.rstrip("/") + coll_path
            html = _fetch_with_playwright(coll_url)
            if html:
                links = _extract_links(html, coll_url)
                all_raw_urls.update(links)

    # 4. Probe known product paths as a safety net
    log.info("Probing known product paths...")
    known_urls = _probe_known_products(config.BASE_URL)
    all_raw_urls.update(known_urls)

    # 5. Normalize and filter to same-domain pages
    root_netloc = urlparse(config.BASE_URL).netloc
    cleaned_urls: set[str] = set()
    for url in all_raw_urls:
        normalized = _strip_qs_and_fragment(url)
        parsed = urlparse(normalized)
        if parsed.netloc and parsed.netloc != root_netloc:
            continue
        # Skip wp-admin, wp-content, wp-json, feed, etc.
        path = parsed.path.lower()
        if any(skip in path for skip in ["/wp-admin", "/wp-content", "/wp-json",
                                          "/feed", "/xmlrpc", "/wp-login",
                                          ".php", "/cart", "/checkout", "/my-account"]):
            continue
        cleaned_urls.add(normalized)

    # 6. Classify each URL
    results = []
    for url in sorted(cleaned_urls):
        page_type = classify_url(url)
        results.append((url, page_type))

    log.info("Discovered %d pages", len(results))
    for ptype in ("home", "about", "collection", "product", "shop", "blog", "visit", "other"):
        count = sum(1 for _, t in results if t == ptype)
        if count:
            log.info("  %s: %d", ptype, count)

    return results
