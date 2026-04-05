import requests
from urllib.parse import urlparse, urljoin, urldefrag
import urllib.robotparser
from bs4 import BeautifulSoup
import time
import threading
import queue
import csv
import re
import os
from collections import defaultdict, Counter
import config

# Allowed content types (we strip charset when checking)
ALLOWED_CONTENT_PREFIXES = [
    "text/html",
    "application/pdf",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "image/",
    # add others if needed
]

# Excluded file extensions typically not to crawl
FILTER_EXTENSIONS = re.compile(
    r".*\.(css|js|json|xml|rss|svgz|woff|woff2|ttf|ico|mp3|mp4|zip|gz|rar|exe|rss|rss2)$", re.I
)


def strip_fragment(url):
    # remove #fragment
    u, _ = urldefrag(url)
    return u


def normalize_url(base, link):
    if not link:
        return None
    link = link.strip()
    if link.startswith("javascript:") or link.startswith("mailto:") or link.startswith("tel:"):
        return None
    try:
        joined = urljoin(base, link)
    except Exception:
        return None
    joined = strip_fragment(joined)
    joined = joined.replace(",", "-")
    return joined


class WineCrawler:
    def __init__(self, root_url, site_name,
                 politeness_delay=config.REQUEST_DELAY,
                 output_dir="."):
        self.root_url = root_url.rstrip("/")
        self.site_name = site_name
        self.max_pages = int(max_pages)
        self.max_depth = int(max_depth)
        self.num_threads = int(num_threads)
        self.politeness = float(politeness_delay)
        self.output_dir = output_dir

        parsed = urlparse(self.root_url)
        self.root_netloc = parsed.netloc.lower()
        if self.root_netloc.startswith("www."):
            bare = self.root_netloc[4:]
            self.allowed_netlocs = {self.root_netloc, bare}
        else:
            self.allowed_netlocs = {self.root_netloc, "www." + self.root_netloc}

        self.to_visit = queue.Queue()
        self.to_visit.put((self.root_url, 0))
        self.seen_urls = set() 
        self.seen_urls.add(self.root_url)

        self.lock = threading.Lock()
        self.fetch_count = 0
        self.fetch_count_lock = threading.Lock()

        # For politeness per host
        self.host_locks = defaultdict(threading.Lock)
        self.host_last_access = defaultdict(lambda: 0.0)

        # robots
        self.robots = urllib.robotparser.RobotFileParser()
        robots_url = urljoin(self.root_url, "/robots.txt")
        try:
            self.robots.set_url(robots_url)
            self.robots.read()
        except Exception:
            pass


    def is_in_site(self, url):
        p = urlparse(url)
        if not p.scheme.startswith("http"):
            return False
        netloc = p.netloc.lower()
        return netloc in self.allowed_netlocs

    def should_visit(self, url):
        if not url:
            return False
        p = urlparse(url)
        if not p.scheme.startswith("http"):
            return False
        if not self.is_in_site(url):
            return False
        path = p.path.lower()
        if FILTER_EXTENSIONS.match(path):
            return False
        return True

    def obey_robots(self, url):
        try:
            return self.robots.can_fetch("*", url)
        except Exception:
            return True

    def _host_wait(self, host):
        # per-host politeness
        with self.host_locks[host]:
            elapsed = time.time() - self.host_last_access[host]
            if elapsed < self.politeness:
                wait = self.politeness - elapsed
                time.sleep(wait)
            self.host_last_access[host] = time.time()

    def _record_encountered_url(self, url):
        ok = "OK" if self.is_in_site(url) else "N_OK"
        with self.lock:
            self.encountered_urls_list.append((url, ok))
            if url not in self.unique_urls_set:
                self.unique_urls_set.add(url)
                if ok == "OK":
                    self.unique_within_set.add(url)
                else:
                    self.unique_outside_set.add(url)
            # write to urls CSV (including repeats)
            self.urls_writer.writerow([url, ok])
            self.urls_file.flush()

    def _record_fetch(self, url, status):
        with self.fetch_count_lock:
            # Only count fetches that we attempted for in-site URLs
            self.fetch_count += 1
        with self.lock:
            self.status_counter[status] += 1
            self.fetch_writer.writerow([url, status])
            self.fetch_file.flush()

    def _record_visit(self, url, size_bytes, outlinks_count, content_type):
        with self.lock:
            # save for visit.csv
            ct_clean = content_type.split(";")[0].strip() if content_type else ""
            self.content_types[ct_clean] += 1
            # size buckets
            if size_bytes < 1024:
                self.size_buckets["< 1KB"] += 1
            elif size_bytes < 10 * 1024:
                self.size_buckets["1KB ~ <10KB"] += 1
            elif size_bytes < 100 * 1024:
                self.size_buckets["10KB ~ <100KB"] += 1
            elif size_bytes < 1024 * 1024:
                self.size_buckets["100KB ~ <1MB"] += 1
            else:
                self.size_buckets[">= 1MB"] += 1

            self.total_outgoing_links += outlinks_count
            self.visit_writer.writerow([url, str(size_bytes), str(outlinks_count), ct_clean])
            self.visit_file.flush()

    def fetch_worker(self):
        session = requests.Session()
        headers = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.6 Safari/605.1.15'}
        while True:
            try:
                url, depth = self.to_visit.get(timeout=3)
            except queue.Empty:
                return
            if self.fetch_count >= self.max_pages:
                self.to_visit.task_done()
                return
            # Always record encountered (this records only when discovered; root recorded separately on scheduling)
            # For fetch list we only log attempts for in-site URLs scheduled via should_visit; so not here.
            # Obey robots.txt
            if not self.obey_robots(url):
                # treat as aborted - 403 equivalent for counting
                self._record_fetch(url, 403)
                self.to_visit.task_done()
                continue

            # politeness per host
            parsed = urlparse(url)
            host = parsed.netloc
            self._host_wait(host)

            # attempt fetch (no redirects so we can count 3xx)
            try:
                resp = session.get(url, headers=headers, timeout=15, allow_redirects=False, stream=True)
                status = resp.status_code
            except requests.RequestException as e:
                status = "ERR"
                self._record_fetch(url, status)
                self.to_visit.task_done()
                continue

            # record fetch
            self._record_fetch(url, status)

            # If redirect and Location header points to something, add that target to encountered list
            if 300 <= status < 400:
                loc = resp.headers.get("Location")
                if loc:
                    loc_abs = normalize_url(url, loc)
                    if loc_abs:
                        # record encountered URL (the redirect target)
                        self._record_encountered_url(loc_abs)
                        # if in site and not seen and depth < max_depth, schedule it
                        if self.should_visit(loc_abs) and depth < self.max_depth:
                            with self.lock:
                                if loc_abs not in self.seen_urls and self.fetch_count < self.max_pages:
                                    self.seen_urls.add(loc_abs)
                                    self.to_visit.put((loc_abs, depth + 1))
                # treat 3xx as aborted/failed per assignment; do not follow automatically here
                self.to_visit.task_done()
                continue

            if status == 200:
                content_type = resp.headers.get("Content-Type", "").split(";")[0].strip()
                # Only record as visit if content-type is one of allowed types (text/html, application/pdf, image/..., doc)
                allowed = False
                for prefix in ALLOWED_CONTENT_PREFIXES:
                    if content_type.startswith(prefix) or (prefix.endswith("/") and content_type.startswith(prefix[:-1])):
                        allowed = True
                        break
                # Some servers may omit content type; assume HTML if url has no extension
                if not content_type:
                    allowed = True  # let it through for further checks

                # read content (for size and for html parsing)
                try:
                    # read all content
                    data = resp.content
                    size_bytes = len(data) if data is not None else 0
                except Exception:
                    data = b""
                    size_bytes = 0

                outlinks_count = 0
                if content_type.startswith("text/html") or (not content_type and b"<html" in (data[:2048].lower() if data else b"")):
                    # parse html and extract links
                    try:
                        soup = BeautifulSoup(data, "lxml")
                    except Exception:
                        soup = BeautifulSoup(data, "html.parser")
                    links = []
                    for a in soup.find_all("a", href=True):
                        href = a.get("href")
                        normalized = normalize_url(url, href)
                        if normalized:
                            links.append(normalized)
                            # record encountered each time we see it (including repeats)
                            self._record_encountered_url(normalized)
                            # schedule if in-site and not seen
                            if self.should_visit(normalized) and depth < self.max_depth:
                                with self.lock:
                                    if normalized not in self.seen_urls and self.fetch_count < self.max_pages:
                                        self.seen_urls.add(normalized)
                                        self.to_visit.put((normalized, depth + 1))
                    outlinks_count = len(links)
                else:
                    # not html: do not parse further. But if resource is a link to another page, we still
                    # record encountered earlier when link discovered.
                    outlinks_count = 0

                # If final content-type is allowed by assignment, add to visit.csv
                if allowed:
                    # For content_type, strip encoding
                    ct_clean = content_type.split(";")[0].strip() if content_type else ""
                    self._record_visit(url, size_bytes, outlinks_count, ct_clean)
                # else we fetched but will not include visit row (assignment clarifies visit.csv holds success with known content types)
            else:
                # non-200 already recorded in fetch
                pass

            self.to_visit.task_done()

    def start(self, initial_pause=0):
        # Record the root url as encountered
        self._record_encountered_url(self.root_url)

        # The seed should be scheduled only if should_visit == True
        if self.should_visit(self.root_url):
            # note: already added to queue in __init__
            pass
        else:
            print("Root URL judged not visitable by should_visit(); aborting.")
            return

        # start threads
        threads = []
        for i in range(self.num_threads):
            t = threading.Thread(target=self.fetch_worker, daemon=True)
            t.start()
            threads.append(t)

        # wait for queue to drain or until fetch_count reaches max_pages
        try:
            while True:
                # If we've reached fetch_count >= max_pages, signal threads to stop by not allowing more puts.
                if self.fetch_count >= self.max_pages:
                    break
                alive = any(t.is_alive() for t in threads)
                if not alive:
                    break
                time.sleep(0.5)
                # If queue is empty and all threads idle, stop
                if self.to_visit.empty():
                    # give threads a moment to finish
                    if not any(t.is_alive() for t in threads):
                        break
                    # else wait a little more
                    time.sleep(1)
                    if self.to_visit.empty():
                        break
        except KeyboardInterrupt:
            print("Interrupted by user")
        finally:
            # wait for all threads to exit gracefully
            for t in threads:
                t.join(timeout=1)

            # close csv files
            self.fetch_file.close()
            self.visit_file.close()
            self.urls_file.close()

            # generate report
            self.generate_report()


if __name__ == "__main__":
    # ---- USER CONFIGURE BELOW ----
    root_url = "https://www.usatoday.com"   # change this to your assigned root_url
    site_name = "usatoday"                  # change to match the naming in the assignment
    max_pages = 20000                      # assignment requires 20,000
    max_depth = 16
    num_threads = 7
    politeness_delay = 2.5                 # seconds
    output_dir = "./crawl_output"         # output directory
    # -------------------------------

    # For quick testing set smaller max_pages:
    # max_pages = 100

    crawler = NewsCrawler(root_url=root_url, site_name=site_name,
                          max_pages=max_pages, max_depth=max_depth,
                          num_threads=num_threads, politeness_delay=politeness_delay,
                          output_dir=output_dir)
    crawler.start()
