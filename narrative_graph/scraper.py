"""Stage 1: scrape wiki pages into clean paragraphs.

We use the MediaWiki ``action=parse`` API (which every Fandom wiki exposes) to get each page's
rendered HTML, then BeautifulSoup to strip everything that isn't prose: infoboxes, tables,
reference markers, navigation boxes, and so on.

Crawling is breadth-first from a few seed pages, following links to other articles, with a
delay between requests and retries with exponential backoff. Every page is cached as JSON in
``data/raw/`` so re-running never re-downloads what we already have.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections import deque
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable

import requests
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

USER_AGENT = "NarrativeGraphBot/1.0 (student research project; https://github.com/abangalore13)"

# Elements that never contain narrative prose.
NOISE_SELECTORS = [
    "aside",                 # Fandom "portable infobox"
    "table",                 # infoboxes, navboxes, data tables
    "figure", ".thumb",      # images and captions
    "sup.reference", ".reference",
    ".mw-editsection",       # "[edit]" links
    ".toc", "#toc",          # table of contents
    ".navbox", ".noprint",
    "style", "script",
]

MIN_PARAGRAPH_CHARS = 40
_CITATION = re.compile(r"\[\d+\]|\[citation needed\]", re.IGNORECASE)
_WHITESPACE = re.compile(r"\s+")


@dataclass
class WikiPage:
    title: str
    paragraphs: list[str]
    links: list[str]
    categories: list[str]

    @property
    def is_character(self) -> bool:
        """Heuristic: wikis tag character articles with categories like 'Hobbits' or 'Characters'."""
        keywords = {"character", "characters", "hobbits", "elves", "dwarves", "men", "wizards",
                    "maiar", "people", "orcs", "kings", "queens"}
        return any(word in keywords for c in self.categories for word in c.lower().split())

    @property
    def is_event(self) -> bool:
        keywords = {"battles", "wars", "events", "battle", "war", "sieges", "conflicts"}
        return any(word in keywords for c in self.categories for word in c.lower().split())


def clean_html(html: str) -> list[str]:
    """Return the readable paragraphs from a rendered wiki page."""
    soup = BeautifulSoup(html, "lxml")
    for selector in NOISE_SELECTORS:
        for node in soup.select(selector):
            node.decompose()

    paragraphs = []
    for p in soup.find_all("p"):
        text = _CITATION.sub("", p.get_text(" "))
        text = _WHITESPACE.sub(" ", text).strip()
        text = re.sub(r"\s+([.,;:!?)])", r"\1", text)  # "word ." -> "word."
        text = re.sub(r"\(\s+", "(", text)
        if len(text) >= MIN_PARAGRAPH_CHARS:
            paragraphs.append(text)
    return paragraphs


class WikiScraper:
    def __init__(
        self,
        api_url: str,
        cache_dir: Path,
        delay_s: float = 1.0,
        max_retries: int = 4,
        session: requests.Session | None = None,
    ) -> None:
        self.api_url = api_url
        self.cache_dir = cache_dir
        self.delay_s = delay_s
        self.max_retries = max_retries
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    # ---------- caching ----------

    def _cache_path(self, title: str) -> Path:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_")
        return self.cache_dir / f"{slug}.json"

    def load_cached(self) -> list[WikiPage]:
        pages = []
        for path in sorted(self.cache_dir.glob("*.json")):
            pages.append(WikiPage(**json.loads(path.read_text(encoding="utf-8"))))
        return pages

    # ---------- fetching ----------

    def _get(self, params: dict) -> dict:
        """GET the API with retries: exponential backoff on network errors, 429 and 5xx."""
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = self.session.get(self.api_url, params=params, timeout=15)
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise requests.HTTPError(f"HTTP {resp.status_code}", response=resp)
                resp.raise_for_status()
                return resp.json()
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                retryable = status is None or status == 429 or status >= 500
                if not retryable or attempt == self.max_retries:
                    raise
                wait = 2 ** (attempt - 1)
                log.warning("Request failed (%s); retry %d in %ds", exc, attempt, wait)
                time.sleep(wait)
        raise RuntimeError("unreachable")

    def fetch_page(self, title: str) -> WikiPage | None:
        """Fetch one article. Returns None if it doesn't exist."""
        data = self._get({
            "action": "parse",
            "page": title,
            "prop": "text|links|categories",
            "redirects": 1,
            "format": "json",
            "formatversion": 2,
        })
        if "error" in data:
            log.info("Skipping %r: %s", title, data["error"].get("info", data["error"]))
            return None

        parsed = data["parse"]
        return WikiPage(
            title=parsed["title"],  # canonical title after following redirects
            paragraphs=clean_html(parsed["text"]),
            links=[l["title"] for l in parsed.get("links", []) if l.get("ns") == 0 and l.get("exists")],
            categories=[c["category"].replace("_", " ") for c in parsed.get("categories", [])],
        )

    # ---------- crawling ----------

    def crawl(self, seeds: Iterable[str], max_pages: int) -> list[WikiPage]:
        """Breadth-first crawl from the seed titles, caching every page fetched."""
        queue: deque[str] = deque(seeds)
        seen: set[str] = set(queue)
        pages: list[WikiPage] = []

        while queue and len(pages) < max_pages:
            title = queue.popleft()
            cache = self._cache_path(title)
            if cache.exists():
                page = WikiPage(**json.loads(cache.read_text(encoding="utf-8")))
            else:
                try:
                    page = self.fetch_page(title)
                except requests.RequestException as exc:
                    log.warning("Giving up on %r: %s", title, exc)
                    continue
                finally:
                    time.sleep(self.delay_s)  # be polite to the wiki's servers
                if page is None:
                    continue
                self._cache_path(page.title).write_text(
                    json.dumps(asdict(page), ensure_ascii=False, indent=1), encoding="utf-8")

            pages.append(page)
            log.info("[%d/%d] %s (%d paragraphs)", len(pages), max_pages, page.title, len(page.paragraphs))
            for link in page.links:
                if link not in seen:
                    seen.add(link)
                    queue.append(link)
        return pages
