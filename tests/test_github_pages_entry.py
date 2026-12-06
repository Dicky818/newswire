from html.parser import HTMLParser
from pathlib import Path


SITE_URL = "https://newswire-qbwe2ady.manus.space/"
ENTRY = Path(__file__).resolve().parents[1] / "index.html"


class EntryParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refreshes = []
        self.links = []
        self.language = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "html":
            self.language = attributes.get("lang")
        if tag == "meta" and (attributes.get("http-equiv") or "").lower() == "refresh":
            self.refreshes.append(attributes.get("content"))
        if tag == "a":
            self.links.append(attributes.get("href"))


def test_github_pages_entry_redirects_to_dynamic_site_with_a_fallback_link():
    page = EntryParser()
    page.feed(ENTRY.read_text(encoding="utf-8"))
    assert page.language == "zh-Hant"
    assert page.refreshes == [f"0; url={SITE_URL}"]
    assert SITE_URL in page.links
