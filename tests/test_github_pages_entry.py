from datetime import datetime, timezone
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
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
APP_CONFIG = ROOT / "app.config.ts"
DOCKERFILE = ROOT / "Dockerfile"
I18N = ROOT / "app" / "i18n.py"
MODEL_MANIFEST = ROOT / "scripts" / "translation_models.json"
PREPARE_MODELS = ROOT / "scripts" / "prepare_translation_models.py"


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
    for slug in ("us-stocks", "hk-stocks", "central-banks-macro", "geopolitics", "semiconductors-ai", "commodities"):
        assert f"slug: '{slug}'" in html
    assert "sort-heat-btn" in html and "sort-chrono-btn" in html
    assert "score_breakdown" in html
    assert "localizedItem" in html
    assert "original-content" in html
    assert "state.category = '';" in html


def test_website_config_and_frontend_contain_no_manus_links():
    config_text = APP_CONFIG.read_text(encoding="utf-8")
    dockerfile_text = DOCKERFILE.read_text(encoding="utf-8")
    i18n_text = I18N.read_text(encoding="utf-8")
    assert "manus" not in config_text.lower()
    assert "/assets/favicon.svg" in config_text
    assert "manus.space" not in dockerfile_text.lower()
    assert "FETCH_INTERVAL_MINUTES=5" in dockerfile_text
    assert "manus" not in i18n_text.lower()


def test_translation_models_use_canonical_argos_urls():
    manifest_text = MODEL_MANIFEST.read_text(encoding="utf-8")
    prepare_text = PREPARE_MODELS.read_text(encoding="utf-8")
    assert "manuscdn.com" not in manifest_text.lower()
    assert "manuscdn.com" not in prepare_text.lower()
    specs = json.loads(manifest_text)
    assert {spec["pair"] for spec in specs} == {"en_zh", "zh_en"}
    for spec in specs:
        assert spec["url"].startswith("https://argos-net.com/v1/")
        assert spec["source_url"].startswith("https://argos-net.com/v1/")
    assert "https://argos-net.com/v1/" in prepare_text


def test_version_history_tab_follows_categories():
    html = ENTRY.read_text(encoding="utf-8")
    nav_fn = html.split("function renderCategoryNav()", 1)[1].split("function renderCrawlerSidebar()", 1)[0]
    cat_loop_pos = nav_fn.index("for (const cat of CATEGORIES)")
    changelog_pos = nav_fn.index("t('changelog')")
    assert cat_loop_pos < changelog_pos
    assert "changelog: '版本歷程'" in html
    assert "changelog: 'Version history'" in html
    assert "#/changelog" in html
    assert "v2.0.0-alpha" in html

    base_html = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
    assert base_html.index("{% for slug, name in categories %}") < base_html.index("'/changelog'")
    changelog_tpl = (ROOT / "app" / "templates" / "changelog.html").read_text(encoding="utf-8")
    assert "manus" not in changelog_tpl.lower()


def test_github_actions_workflows_hardened_and_orphan_data_branch():
    workflow_text = WORKFLOW.read_text(encoding="utf-8")
    assert "cron: '*/5 * * * *'" in workflow_text
    assert "contents: write" in workflow_text
    assert "git checkout --orphan data" in workflow_text
    assert "mkdir -p _state\n" not in workflow_text or "git worktree add --detach _state HEAD" in workflow_text
    assert "origin HEAD:refs/heads/data" in workflow_text
    assert "scripts/prepare_translation_models.py" in workflow_text
    assert "scripts/crawl_static_news.py" in workflow_text
    assert "--translate" in workflow_text
    assert "--seen-file _state/data/seen_urls.json" in workflow_text
    assert "actions/deploy-pages@v4" in workflow_text

    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "pytest -q -p no:cacheprovider" in ci_text


def test_static_news_json_has_valid_processed_articles_without_full_text():
    payload = json.loads(NEWS_DATA.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert payload["crawl_interval_minutes"] == 5
    assert payload["source_repo"] == REPO_URL
    assert payload["total"] == len(payload["items"])
    assert payload["total"] >= 1
    assert len(payload["feeds"]) == 16
    for item in payload["items"]:
        assert item["status"] == "processed"
        assert "content" not in item
        assert len(item["summary_bullets"]) == 3
        assert item["primary_category"] in crawl_static_news.VALID_CATEGORIES
        assert item["importance_level"] in crawl_static_news.VALID_IMPORTANCE
        assert isinstance(item.get("regions"), list) and item["regions"]
        assert isinstance(item.get("score_breakdown"), dict)
        assert {"total", "severity", "convergence", "velocity", "recency"} <= set(item["score_breakdown"])


def test_feeds_inventory_uses_verified_working_sources():
    feeds = json.loads((ROOT / "feeds.json").read_text(encoding="utf-8"))
    assert len(feeds) == 16
    assert all(f.get("enabled", True) for f in feeds)
    by_name = {f["name"]: f for f in feeds}
    for required in ("cnbc-earnings", "cnbc-markets", "rthk-finance-zh", "rthk-finance-en", "rigzone-news"):
        assert required in by_name
    all_urls = " ".join(f["url"] for f in feeds)
    assert "finance.yahoo.com/news/rssindex" not in all_urls
    assert "mining.com/feed/" not in all_urls
    assert "news.google.com/rss/" not in all_urls
    assert by_name["rthk-finance-zh"]["url"].startswith("https://rthk9.rthk.hk/")


def test_web_warroom_structure_xss_guards_and_workflows():
    web_dir = ROOT / "web"
    assert (web_dir / "package.json").is_file()
    assert (web_dir / "tsconfig.json").is_file()
    assert (web_dir / "vite.config.ts").is_file()
    assert (web_dir / "index.html").is_file()
    assert "manus" not in (web_dir / "index.html").read_text(encoding="utf-8").lower()
    for ts_file in (web_dir / "src").rglob("*.ts"):
        content = ts_file.read_text(encoding="utf-8")
        assert "innerHTML" not in content, f"innerHTML forbidden in {ts_file}"
        assert "outerHTML" not in content, f"outerHTML forbidden in {ts_file}"
        assert "manus.space" not in content.lower()
        assert "manuscdn.com" not in content.lower()
    releases = json.loads((ROOT / "config" / "releases.json").read_text(encoding="utf-8"))
    assert releases and releases[0]["version"] == "v2.2.0"
    readme_text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "v2.2.0" in readme_text
    assert "manus.space" not in readme_text.lower()
    assert "manuscdn.com" not in readme_text.lower()
    ci_text = CI_WORKFLOW.read_text(encoding="utf-8")
    assert "web-build:" in ci_text and "npm --prefix web run build" in ci_text
    assert "workers-check:" in ci_text and "npm --prefix workers test" in ci_text
    crawl_text = WORKFLOW.read_text(encoding="utf-8")
    assert "npm --prefix web run build" in crawl_text and "cp -r web/dist/* _site/" in crawl_text


def test_canonical_url_strips_extended_tracking_parameters():
    cleaned = crawl_static_news.canonical_url(
        "https://example.com/story?utm_source=rss&syn-1234=1&at_medium=RSS&fbclid=abc&gclid=xyz&ref=top&ocid=ms&keep=42#frag"
    )
    assert cleaned == "https://example.com/story?keep=42"


def test_crawl_static_news_merges_deduplicates_scores_and_archives(tmp_path):
    now = datetime(2026, 12, 24, 12, 0, 0, tzinfo=timezone.utc)
    existing = [
        {
            "id": 10,
            "title": "Existing bridge story",
            "url": "https://example.com/bridge?utm_source=rss&at_medium=RSS",
            "media_name": "Seed News",
            "content_origin": "article",
            "published_at": "2026-12-24T10:00:00Z",
            "fetched_at": "2026-12-24T11:00:00Z",
            "updated_at": "2026-12-24T11:00:00Z",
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
                    "discovered_at": "2026-12-24T11:00:00Z",
                }
            ],
        }
    ]
    raw_articles = [
        # Duplicate canonical URL (should be counted as existing_urls)
        crawl_static_news.RawArticle(
            title="Existing bridge story",
            url="https://example.com/bridge?utm_campaign=dup&fbclid=zzz",
            media_name="Seed News",
            content="Duplicate content that should be ignored.",
            content_origin="article",
            published_at="2026-12-24T10:00:00Z",
            feed_name="sciencedaily-construction",
        ),
        # New valid article (should be analyzed locally and added)
        crawl_static_news.RawArticle(
            title="NVIDIA shares rise after quarterly earnings beat",
            url="https://example.com/nvda-q4?syn-999=1",
            media_name="Market Wire",
            content=(
                "NVIDIA shares rose after the company reported quarterly earnings above market expectations. "
                "Data center revenue increased significantly compared with the same period last year. "
                "Executives said demand for accelerator chips remained strong across cloud customers."
            ),
            content_origin="article",
            published_at="2026-12-24T11:10:00Z",
            feed_name="ft-markets",
        ),
        # Too short (should be skipped rather than fabricated)
        crawl_static_news.RawArticle(
            title="Brief stub",
            url="https://example.com/stub",
            media_name="Short Feed",
            content="Only one short line.",
            content_origin="rss",
            published_at="2026-12-24T11:15:00Z",
            feed_name="bbc-world",
        ),
    ]

    items, stats = crawl_static_news.merge_and_process(existing, raw_articles, now=now)
    assert stats["existing_urls"] == 1
    assert stats["created"] == 1
    assert stats["skipped"] == 1
    assert len(items) == 2
    by_id = {it["id"]: it for it in items}
    assert by_id[11]["primary_category"] == "US Stocks"
    assert by_id[11]["related_tickers"] == ["NVDA"]
    assert by_id[11]["url"] == "https://example.com/nvda-q4"
    assert len(by_id[11]["summary_bullets"]) == 3
    assert isinstance(by_id[11]["score_breakdown"], dict)
    assert by_id[10]["primary_category"] == "Semiconductors & AI"

    trending = crawl_static_news.compute_trending(items, now)
    assert trending["window_hours"] == 24
    assert any(entry["tag"] == "Bridge" for entry in trending["items"])

    # Verify rolling monthly archive write helper
    archive_dir = tmp_path / "archive"
    crawl_static_news.write_archive([by_id[10]], archive_dir)
    archive_file = archive_dir / "2026-12.json"
    assert archive_file.is_file()
    archived = json.loads(archive_file.read_text(encoding="utf-8"))
    assert len(archived["items"]) == 1 and archived["items"][0]["id"] == 10
