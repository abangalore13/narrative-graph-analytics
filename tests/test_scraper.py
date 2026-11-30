from pathlib import Path

import pytest
import requests

from narrative_graph import scraper as scraper_mod
from narrative_graph.scraper import WikiPage, WikiScraper, clean_html

FIXTURE = Path(__file__).parent / "fixtures" / "sample_page.html"


def test_clean_html_keeps_only_prose():
    paragraphs = clean_html(FIXTURE.read_text())
    assert paragraphs == [
        "Frodo Baggins was a hobbit of the Shire who carried the One Ring to Mount Doom.",
        "Gandalf visited Frodo at Bag End and warned him about the Ring.",
        "Samwise Gamgee followed Frodo (loyally) through Mordor, and the two hobbits were rarely apart.",
    ]


def test_category_heuristics():
    frodo = WikiPage("Frodo Baggins", [], [], ["Hobbits", "Ring-bearers"])
    war = WikiPage("War of the Ring", [], [], ["Wars", "Third Age"])
    shire = WikiPage("The Shire", [], [], ["Settlements", "Regions"])  # "men" inside a word must not match
    assert frodo.is_character and not frodo.is_event
    assert war.is_event and not war.is_character
    assert not shire.is_character


class FakeResponse:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload or {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}", response=self)


class FakeSession:
    """Serves a tiny 4-page wiki. 'Gandalf' fails once with a 503 to exercise the retry."""

    WIKI = {
        "Frodo Baggins": ["Gandalf", "Samwise Gamgee", "Missing Page"],
        "Gandalf": ["Frodo Baggins", "Saruman"],
        "Samwise Gamgee": ["Frodo Baggins"],
        "Saruman": ["Gandalf"],
    }

    def __init__(self):
        self.headers = {}
        self.calls = []
        self.failed_once = False

    def get(self, url, params, timeout):
        title = params["page"]
        self.calls.append(title)
        if title == "Gandalf" and not self.failed_once:
            self.failed_once = True
            return FakeResponse(503)
        if title not in self.WIKI:
            return FakeResponse(200, {"error": {"code": "missingtitle", "info": "The page does not exist."}})
        return FakeResponse(200, {"parse": {
            "title": title,
            "text": f"<p>{title} is a character who appears in many chapters of the story.</p>",
            "links": [{"ns": 0, "title": t, "exists": True} for t in self.WIKI[title]],
            "categories": [{"category": "Characters"}],
        }})


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(scraper_mod.time, "sleep", lambda s: None)


def test_crawl_is_breadth_first_retries_and_skips_missing(tmp_path):
    session = FakeSession()
    s = WikiScraper("https://example/api.php", tmp_path, delay_s=0, session=session)
    pages = s.crawl(["Frodo Baggins"], max_pages=10)

    assert [p.title for p in pages] == ["Frodo Baggins", "Gandalf", "Samwise Gamgee", "Saruman"]
    assert session.calls.count("Gandalf") == 2          # 503, then success
    assert "Missing Page" in session.calls               # tried, skipped
    assert len(list(tmp_path.glob("*.json"))) == 4
    assert session.headers["User-Agent"].startswith("NarrativeGraphBot")


def test_crawl_respects_max_pages_and_uses_cache(tmp_path):
    first = FakeSession()
    WikiScraper("x", tmp_path, delay_s=0, session=first).crawl(["Frodo Baggins"], max_pages=2)

    second = FakeSession()
    pages = WikiScraper("x", tmp_path, delay_s=0, session=second).crawl(["Frodo Baggins"], max_pages=2)
    assert len(pages) == 2
    assert second.calls == []  # everything came from the cache


def test_load_cached_round_trip(tmp_path):
    WikiScraper("x", tmp_path, delay_s=0, session=FakeSession()).crawl(["Frodo Baggins"], max_pages=10)
    cached = WikiScraper("x", tmp_path).load_cached()
    assert {p.title for p in cached} == {"Frodo Baggins", "Gandalf", "Samwise Gamgee", "Saruman"}
