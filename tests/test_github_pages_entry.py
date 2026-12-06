from html.parser import HTMLParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/Dicky818/newswire"
ENTRY = ROOT / "index.html"
APP_CONFIG = ROOT / "app.config.ts"
DOCKERFILE = ROOT / "Dockerfile"
I18N = ROOT / "app" / "i18n.py"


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
        if tag == "a" and attributes.get("href"):
            self.links.append(attributes.get("href"))


def test_github_pages_entry_uses_github_without_manus_redirect():
    html = ENTRY.read_text(encoding="utf-8")
    page = EntryParser()
    page.feed(html)
    assert page.language == "zh-Hant"
    assert page.refreshes == []
    assert REPO_URL in page.links
    assert f"{REPO_URL}/blob/main/README.md" in page.links
    assert f"{REPO_URL}/blob/main/DEPLOYMENT.md" in page.links
    assert "manus" not in html.lower()
    assert all("manus" not in href.lower() for href in page.links)


def test_website_config_and_frontend_contain_no_manus_links():
    config_text = APP_CONFIG.read_text(encoding="utf-8")
    dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
    i18n_text = I18N.read_text(encoding="utf-8")
    assert "manus" not in config_text.lower()
    assert "/assets/favicon.svg" in config_text
    assert "manus.space" not in dockerfile_text.lower()
    assert "manus" not in i18n_text.lower()
