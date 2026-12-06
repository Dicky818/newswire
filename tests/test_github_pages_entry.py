from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import crawl_static_news  # noqa: E402

REPO_URL = "https://github.com/Dicky818/newswire"
ENTRY = ROOT / "index.html"
NEWS_DATA = ROOT / "data" / "news.json"
WORKFLOW = ROOT / ".github" / "workflows" / "crawl-news.yml"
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


def test_github_pages_entry_displays_news_with_github_links_and_no_manus():
    html = ENTRY.read_text(encoding="utf-8")
    page = EntryParser()
    page.feed(html)
    assert page.language == "zh-Hant"
    assert page.refreshes == []
    assert REPO_URL in page.links
    assert f"{REPO_URL}/blob/main/README.md" in page.links
    assert f"{REPO_URL}/blob/main/DEPLOYMENT.md" in page.links
    assert "./data/news.json" in html
    assert "REFRESH_INTERVAL_SEC = 5 * 60" in html
    assert "manus" not in html.lower()
    assert all("manus" not in href.lower() for href in page.links)


def test_website_config_and_frontend_contain_no_manus_links():
    config_text = APP_CONFIG.read_text(encoding="utf-8")
    dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
    i18n_text = I18N.read_text(encoding="utf-8")
    assert "manus" not in config_text.lower()
    assert "/assets/favicon.svg" in config_text
    assert "manus.space" not in dockerfile_text.lower()
    assert "FETCH_INTERVAL_MINUTES=5" in dockerfile_text
    assert "manus" not in i18n_text.lower()


def test_version_history_tab_follows_categories():
    html = ENTRY.read_text(encoding="utf-8")
    nav_fn = html.split("function renderCategoryNav()", 1)[1].split("function renderCrawlerSidebar()", 1)[0]
    cat_loop_pos = nav_fn.index("for (const cat of CATEGORIES)")
    changelog_pos = nav_fn.index("t('changelog')")
    assert cat_loop_pos < changelog_pos
    assert "changelog: '版本歷程'" in html
    assert "changelog: 'Version history'" in html
    assert "#/changelog" in html

    base_html = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
    assert base_html.index("{% for slug, name in categories %}") < base_html.index("'/changelog'")
    changelog_tpl = (ROOT / "app" / "templates" / "changelog.html").read_text(encoding="utf-8")
    assert "manus" not in changelog_tpl.lower()


def test_github_actions_workflow_crawls_every_5_minutes():
    workflow_text = WORKFLOW.read_text(encoding="utf-8")
    assert "cron: '*/5 * * * *'" in workflow_text
    assert "scripts/crawl_static_news.py" in workflow_text
    assert "actions/deploy-pages@v4" in workflow_text


def test_static_news_json_has_valid_processed_articles_without_full_text():
    payload = json.loads(NEWS_DATA.read_text(encoding="utf-8"))
    assert payload["crawl_interval_minutes"] == 5
    assert payload["source_repo"] == REPO_URL
    assert payload["total"] == len(payload["items"])
    assert payload["total"] >= 1
    assert len(payload["feeds"]) == 5
    for item in payload["items"]:
        assert item["status"] == "processed"
        assert "content" not in item
        assert len(item["summary_bullets"]) == 3
        assert item["primary_category"] in crawl_static_news.VALID_CATEGORIES
        assert item["importance_level"] in crawl_static_news.VALID_IMPORTANCE


def test_crawl_static_news_merges_and_deduplicates_without_external_llm():
    now = datetime(2026, 12, 6, 5, 30, 0, tzinfo=timezone.utc)
    existing = [
        {
            "id": 10,
            "title": "Existing bridge story",
            "url": "https://example.com/bridge?utm_source=rss",
            "media_name": "Seed News",
            "content_origin": "article",
            "published_at": "2026-12-06T04:00:00Z",
            "fetched_at": "2026-12-06T05:00:00Z",
            "updated_at": "2026-12-06T05:00:00Z",
            "status": "processed",
            "primary_category": "Engineering",
            "sub_tags": ["Bridge", "Infrastructure"],
            "entities": ["Ministry of Transport"],
            "summary_bullets": [
                "Engineers completed load testing on the new river bridge.",
                "The project spans two kilometers across the northern channel.",
                "Officials expect public traffic to open early next quarter.",
            ],
            "importance_level": "P2",
            "market_sentiment": None,
            "related_tickers": None,
            "processed_by": "local_rules",
            "related_sources": [
                {
                    "url": "https://example.com/bridge",
                    "media_name": "Seed News",
                    "discovered_at": "2026-12-06T05:00:00Z",
                }
            ],
        }
    ]
    raw_articles = [
        # Duplicate canonical URL (should be counted as existing_urls)
        crawl_static_news.RawArticle(
            title="Existing bridge story",
            url="https://example.com/bridge?utm_campaign=dup",
            media_name="Seed News",
            content="Duplicate content that should be ignored.",
            content_origin="article",
            published_at="2026-12-06T04:00:00Z",
            feed_name="sciencedaily-construction",
        ),
        # New valid article (should be analyzed locally and added)
        crawl_static_news.RawArticle(
            title="NVIDIA shares rise after quarterly earnings beat",
            url="https://example.com/nvda-q4",
            media_name="Market Wire",
            content=(
                "NVIDIA shares rose after the company reported quarterly earnings above market expectations. "
                "Data center revenue increased significantly compared with the same period last year. "
                "Executives said demand for accelerator chips remained strong across cloud customers."
            ),
            content_origin="article",
            published_at="2026-12-06T05:10:00Z",
            feed_name="ft-markets",
        ),
        # Too short (should be skipped rather than fabricated)
        crawl_static_news.RawArticle(
            title="Brief stub",
            url="https://example.com/stub",
            media_name="Short Feed",
            content="Only one short line.",
            content_origin="rss",
            published_at="2026-12-06T05:15:00Z",
            feed_name="bbc-world",
        ),
    ]

    items, stats = crawl_static_news.merge_and_process(existing, raw_articles, now=now)
    assert stats["existing_urls"] == 1
    assert stats["created"] == 1
    assert stats["skipped"] == 1
    assert len(items) == 2
    assert items[0]["id"] == 11
    assert items[0]["primary_category"] == "Stock Market"
    assert items[0]["related_tickers"] == ["NVDA"]
    assert len(items[0]["summary_bullets"]) == 3
    assert items[1]["id"] == 10

    trending = crawl_static_news.compute_trending(items, now)
    assert trending["window_hours"] == 24
    assert any(entry["tag"] == "Bridge" for entry in trending["items"])
