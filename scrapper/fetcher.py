import hashlib
import logging
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

import requests
from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeout

import config

log = logging.getLogger(__name__)
_session = requests.Session()
_session.headers.update({"User-Agent": config.USER_AGENT})


_browser = None
_playwright = None


def _get_browser():
    global _browser, _playwright
    if _browser is None:
        _playwright = sync_playwright().start()
        _browser = _playwright.chromium.launch(headless=True)
    return _browser


def close_browser():
    global _browser, _playwright
    if _browser:
        _browser.close()
        _browser = None
    if _playwright:
        _playwright.stop()
        _playwright = None


def _url_to_filename(url: str) -> str:
    parsed = urlparse(url)
    path = parsed.path.strip("/").replace("/", "_") or "index"
    safe = re.sub(r"[^a-zA-Z0-9_\-]", "_", path)
    return safe[:120] + ".html"


def _save_raw_html(url: str, html: str) -> str:
    os.makedirs(config.RAW_HTML_DIR, exist_ok=True)
    filename = _url_to_filename(url)
    filepath = os.path.join(config.RAW_HTML_DIR, filename)
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html)
    return filepath


def _content_hash(html: str) -> str:
    return hashlib.sha256(html.encode("utf-8")).hexdigest()


def _has_meaningful_content(html: str) -> bool:
    if len(html) < 2000:
        return False
    markers = ["champagne", "cuvée", "cuvee", "brut", "rosé", "rose",
               "tasting", "nose", "palate", "eye", "pairing",
               "Joseph Perrier", "maison"]
    lower = html.lower()
    return any(m.lower() in lower for m in markers)


def _handle_age_gate(page):
    """Attempt to dismiss the age-gate modal on Joseph Perrier's site."""
    try:
        # Wait a moment for modal to appear
        page.wait_for_timeout(2000)

        # Try various known selectors for age gate buttons/forms
        # Strategy 1: Look for a "Yes" / "Enter" / age confirmation button
        for selector in [
            "button:has-text('Yes')",
            "button:has-text('OUI')",
            "button:has-text('Enter')",
            "button:has-text('Entrer')",
            "button:has-text('Confirm')",
            ".age-gate-submit",
            "#age-gate-submit",
            ".age-verification button",
            "[data-age-gate] button",
            ".popup-age button",
        ]:
            try:
                btn = page.locator(selector).first
                if btn.is_visible(timeout=1000):
                    btn.click()
                    log.info("Dismissed age gate via: %s", selector)
                    page.wait_for_load_state("networkidle", timeout=10000)
                    return True
            except Exception:
                continue

        # Strategy 2: Look for date-of-birth dropdowns
        try:
            day_sel = page.locator("select#day, select[name='day'], .age-gate select").first
            if day_sel.is_visible(timeout=1000):
                day_sel.select_option("15")
                month_sel = page.locator("select#month, select[name='month']").first
                month_sel.select_option("06")
                year_sel = page.locator("select#year, select[name='year']").first
                year_sel.select_option("1990")
                # Click submit
                submit = page.locator(
                    ".age-gate-submit, button[type='submit'], input[type='submit']"
                ).first
                submit.click()
                page.wait_for_load_state("networkidle", timeout=10000)
                log.info("Dismissed age gate via DOB form")
                return True
        except Exception:
            pass

        # Strategy 3: Try setting a cookie to bypass
        log.info("No age gate modal detected or could not dismiss it")
        return False

    except Exception as e:
        log.warning("Age gate handling error: %s", e)
        return False


def fetch_with_requests(url: str) -> tuple[str | None, int]:
    try:
        resp = _session.get(url, timeout=config.REQUEST_TIMEOUT, allow_redirects=True)
        return resp.text, resp.status_code
    except requests.RequestException as e:
        log.warning("requests fetch failed for %s: %s", url, e)
        return None, 0


def fetch_with_playwright(url: str) -> tuple[str | None, int]:
    try:
        browser = _get_browser()
        context = browser.new_context(
            user_agent=config.USER_AGENT,
            # Pre-set cookies to try bypassing age gate
            extra_http_headers={"Accept-Language": "en-US,en;q=0.9"},
        )
        page = context.new_page()

        # Try setting age verification cookie before navigation
        context.add_cookies([
            {"name": "age_verified", "value": "1", "domain": ".josephperrier.com", "path": "/"},
            {"name": "age-verified", "value": "1", "domain": ".josephperrier.com", "path": "/"},
            {"name": "agegate", "value": "1", "domain": ".josephperrier.com", "path": "/"},
        ])

        response = page.goto(url, timeout=config.PLAYWRIGHT_TIMEOUT, wait_until="networkidle")
        status = response.status if response else 0

        # Check for and dismiss age gate
        _handle_age_gate(page)

        html = page.content()
        context.close()
        return html, status

    except PlaywrightTimeout:
        log.warning("Playwright timeout for %s", url)
        return None, 0
    except Exception as e:
        log.warning("Playwright fetch failed for %s: %s", url, e)
        return None, 0


def fetch(url: str) -> tuple[str, int, str, str, datetime]:
    fetched_at = datetime.now(timezone.utc)
    html, status = fetch_with_requests(url)

    if not html or not _has_meaningful_content(html):
        log.info("Falling back to Playwright for %s", url)
        pw_html, pw_status = fetch_with_playwright(url)
        if pw_html and _has_meaningful_content(pw_html):
            html, status = pw_html, pw_status
        elif pw_html:
            html, status = pw_html, pw_status

    if not html:
        html = ""

    raw_path = _save_raw_html(url, html)
    chash = _content_hash(html)

    time.sleep(config.REQUEST_DELAY)

    return html, status, raw_path, chash, fetched_at
