"""SSR integration tests: isolated SQLite, no production lifespan, no real network."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from html.parser import HTMLParser
from urllib.parse import parse_qs, parse_qsl, urlsplit

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main, website
from app.models import Base, News, RelatedSource
from app.schemas import AnalysisUpdate

NOW = datetime(2026, 11, 13, 2, 0)
RAW_SECRET = "RAW_SOURCE_TEXT_MUST_NEVER_BE_RENDERED"
BULLETS = ["工程團隊完成橋樑原型。", "測試涵蓋重載條件，結果以來源報告為準。", "下一階段試驗預計於十二月展開。"]


@dataclass
class Node:
    tag: str
    attrs: dict
    children: list = field(default_factory=list)
    parent: Node | None = None

    @property
    def text(self):
        return "".join(child.text if isinstance(child, Node) else child for child in self.children)


class Document(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = Node("document", {})
        self.stack = [self.root]
        self.nodes = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        node = Node(tag, dict(attrs), parent=self.stack[-1])
        self.stack[-1].children.append(node)
        self.nodes.append(node)
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)

    def find(self, tag=None, **attrs):
        return [node for node in self.nodes if (tag is None or node.tag == tag) and all(node.attrs.get(key) == value for key, value in attrs.items())]

    def one(self, tag=None, **attrs):
        result = self.find(tag, **attrs)
        assert len(result) == 1, (tag, attrs, len(result))
        return result[0]

    @property
    def news_ids(self):
        return [int(node.attrs["data-news-id"]) for node in self.find("article") if "data-news-id" in node.attrs]


@pytest.fixture
def session_factory():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)

    @event.listens_for(engine, "connect")
    def foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def news_factory(session_factory):
    sequence = 0

    def make(*, status="processed", **changes):
        nonlocal sequence
        sequence += 1
        category = changes.get("primary_category", "Semiconductors & AI")
        values = {
            "title": f"Bridge dispatch {sequence}", "url": f"https://example.test/story/{sequence}",
            "media_name": "Test Wire", "content": RAW_SECRET, "content_origin": "article",
            "published_at": NOW - timedelta(hours=1), "fetched_at": NOW, "updated_at": NOW,
            "status": status,
        }
        if status == "processed":
            analysis = {
                "news_id": 0, "primary_category": category, "importance_level": "P2",
                "sub_tags": ["Infrastructure", "Research"], "entities": ["Acme Institute"],
                "summary_bullets": BULLETS,
                "market_sentiment": "中性" if category in {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"} else None,
                "related_tickers": [] if category in {"US Stocks", "HK Stocks"} else None,
            }
            for key in analysis:
                if key in changes:
                    analysis[key] = changes[key]
            values.update(AnalysisUpdate.model_validate(analysis).model_dump(mode="json", exclude={"news_id"}))
            values["processed_by"] = "manus"
        values.update(changes)
        with session_factory() as db:
            article = News(**values)
            db.add(article)
            db.commit()
            return article

    return make


@pytest.fixture
def client(session_factory, monkeypatch):
    def isolated_get_db():
        with session_factory() as db:
            yield db

    def forbidden(*_args, **_kwargs):
        pytest.fail("Website test attempted production DB, lifespan, or pipeline work")

    async def forbidden_fetch(*_args, **_kwargs):
        forbidden()

    monkeypatch.delenv("PUBLIC_SITE_URL", raising=False)
    monkeypatch.setattr(main, "init_db", forbidden)
    monkeypatch.setattr(main, "fetch_once", forbidden_fetch)
    monkeypatch.setattr(main, "process_locally", forbidden)
    monkeypatch.setattr(main, "utcnow", lambda: NOW)
    monkeypatch.setattr(main.settings, "pipeline_token", "PIPELINE_TOKEN_MUST_NOT_LEAK")
    monkeypatch.setattr(main.settings, "public_full_text", True)
    assert website.get_db is main.get_db
    previous = main.app.dependency_overrides.copy()
    main.app.dependency_overrides[main.get_db] = isolated_get_db
    # Deliberately do not enter TestClient as a context manager: no lifespan.
    class EnglishClient(TestClient):
        default_language = "en"

        def get(self, url, **kwargs):
            params = dict(parse_qsl(urlsplit(str(url)).query))
            params.update(kwargs.pop("params", None) or {})
            if self.default_language:
                params.setdefault("lang", self.default_language)
            return super().get(url, params=params, **kwargs)

    # Default httpx params replace URL queries, so merge explicitly for paging.
    test_client = EnglishClient(main.app)
    try:
        yield test_client
    finally:
        test_client.close()
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous)


def html_response(response, status=200):
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("text/html")
    assert "RAW_SOURCE_TEXT_MUST_NEVER_BE_RENDERED" not in response.text
    assert "PIPELINE_TOKEN_MUST_NOT_LEAK" not in response.text
    assert "x-frame-options" not in response.headers
    assert "frame-ancestors" not in response.headers.get("content-security-policy", "")
    return Document(response.text)


def test_homepage_is_content_bearing_server_html(client, news_factory):
    pending = news_factory(status="pending", title="Pending invisible headline")
    older = news_factory(title="Older processed headline", fetched_at=NOW - timedelta(hours=1))
    newest = news_factory(title="Latest public headline")
    response = client.get("/")
    doc = html_response(response)
    assert doc.news_ids == [newest.id, older.id]
    assert pending.id not in doc.news_ids
    assert "Latest public headline" in response.text
    assert BULLETS[0] in response.text
    assert "Pending invisible headline" not in response.text
    assert doc.one("h1").text == "Latest briefing."
    assert doc.one("html").attrs["lang"] == "en"
    assert doc.one("form").attrs["method"] == "get"
    assert doc.one("form").attrs["action"] == "/"
    assert "The news. Not the algorithm." in doc.root.text
    assert doc.one("a", **{"class": "skip-link"}).attrs["href"] == "#main"
    assert doc.find("a", href=f"/news/{newest.id}?limit=20&lang=en")
    assert "Newest fetched first" in doc.root.text
    assert "UTC" in doc.root.text


def test_metadata_without_public_origin_never_guesses_host(client, news_factory):
    news_factory()
    response = client.get("/", headers={"Host": "internal-secret-host.test", "X-Forwarded-Host": "also-internal.test"})
    doc = html_response(response)
    assert doc.one("title").text == "Latest briefing — NewsWire"
    assert doc.one("meta", name="description").attrs["content"]
    assert doc.one("meta", property="og:title").attrs["content"]
    assert doc.one("meta", property="og:description").attrs["content"]
    assert doc.one("meta", name="twitter:card").attrs["content"] == "summary_large_image"
    assert not doc.find("link", rel="canonical")
    assert not doc.find("meta", property="og:url")
    assert not doc.find("meta", property="og:image")
    assert "internal-secret-host" not in response.text


def test_configured_absolute_metadata_in_initial_html(client, news_factory, monkeypatch):
    monkeypatch.setenv("PUBLIC_SITE_URL", "https://news.example.test/")
    article = news_factory(title="Objective bridge report")
    doc = html_response(client.get(f"/news/{article.id}"))
    assert doc.one("link", rel="canonical").attrs["href"] == f"https://news.example.test/news/{article.id}?lang=en"
    assert doc.one("meta", property="og:url").attrs["content"] == f"https://news.example.test/news/{article.id}?lang=en"
    assert doc.one("meta", property="og:type").attrs["content"] == "article"
    assert doc.one("meta", property="og:image").attrs["content"] == "https://news.example.test/assets/share.png"
    assert doc.one("meta", name="twitter:image").attrs["content"] == "https://news.example.test/assets/share.png"
    assert BULLETS[0] in doc.one("meta", name="description").attrs["content"]
    assert "Objective bridge report" in doc.one("title").text


@pytest.mark.parametrize("origin", ["javascript:alert(1)", "https://user:pass@example.test", "//internal.test", "https://example.test/?token=secret", "http://example.test/ bad"])
def test_invalid_public_origins_are_omitted(client, monkeypatch, origin):
    monkeypatch.setenv("PUBLIC_SITE_URL", origin)
    doc = html_response(client.get("/"))
    assert not doc.find("link", rel="canonical")
    assert not doc.find("meta", property="og:url")


def test_detail_three_objective_bullets_sources_and_entities(client, news_factory, session_factory):
    article = news_factory()
    with session_factory() as db:
        db.add(RelatedSource(news_id=article.id, url="https://another.example.test/report?a=1&b=2", media_name="Another Wire", discovered_at=NOW))
        db.commit()
    doc = html_response(client.get(f"/news/{article.id}"))
    summary = doc.one("ul", **{"class": "summary-bullets"})
    bullets = [node for node in doc.find("li") if node.parent is summary]
    assert len(bullets) == 3
    assert [node.text.strip()[2:].strip() for node in bullets] == BULLETS
    assert summary.attrs["lang"] == "zh-Hant"
    assert doc.one("h1").text == article.title
    sources = doc.find("a", target="_blank")
    assert {node.attrs["href"] for node in sources} == {article.url, "https://another.example.test/report?a=1&b=2"}
    for link in sources:
        assert set(link.attrs["rel"].split()) >= {"noopener", "noreferrer"}
    assert "Acme Institute" in doc.root.text
    assert doc.find("a", href="/?tag=Acme+Institute&lang=en")
    assert not doc.find("section", **{"class": "context-block market-context"})
    assert "Full source text is not reproduced here." in doc.root.text
    assert doc.one("button", id="copy-link").attrs["type"] == "button"
    assert doc.one("div", id="share-fallback")


@pytest.mark.parametrize("category,sentiment,tickers", [
    ("Central Banks & Macro", "利好", None),
    ("Commodities", "利空", None),
    ("US Stocks", "利空", ["NVDA", "0700.HK"]),
    ("HK Stocks", "利好", ["0700.HK", "9988.HK"]),
])
def test_financial_context_is_category_conditional(client, news_factory, category, sentiment, tickers):
    article = news_factory(primary_category=category, market_sentiment=sentiment, related_tickers=tickers)
    doc = html_response(client.get(f"/news/{article.id}"))
    assert doc.one("span", **{"class": "sentiment"}).attrs["data-sentiment"] == sentiment
    assert {"利好": "Positive", "利空": "Negative", "中性": "Neutral"}[sentiment] in doc.root.text
    assert doc.one("section", **{"class": "context-block market-context"})
    if category in {"US Stocks", "HK Stocks"}:
        for ticker in tickers:
            assert ticker in doc.root.text
        assert "Related tickers" in doc.root.text
    else:
        assert "Related tickers" not in doc.root.text


def test_rss_detail_labels_material_limits_and_unknown_publication(client, news_factory):
    article = news_factory(content_origin="rss", published_at=None)
    doc = html_response(client.get(f"/news/{article.id}"))
    assert "RSS excerpt" in doc.root.text
    assert "not the full article" in doc.root.text
    assert "Not supplied by source" in doc.root.text


def test_combined_filters_are_real_and_preserved_across_navigation_and_pages(client, news_factory):
    first = news_factory(title="Bridge completed", importance_level="P1")
    second = news_factory(title="Battery project", importance_level="P2")
    third = news_factory(title="Bridge battery project", importance_level="P2")
    news_factory(title="Bridge rumor")
    news_factory(title="Battery cancelled")
    news_factory(title="Bridge project", primary_category="Central Banks & Macro")
    news_factory(title="Bridge project", importance_level="P3")
    news_factory(title="Bridge project", sub_tags=["Infrastructure planning", "Research"])
    news_factory(status="pending", title="Bridge pending")
    params = {"category": "Semiconductors & AI", "importance": "P1,P2", "tag": "Infrastructure", "include_keywords": "bridge,battery", "exclude_keywords": "rumor,cancelled", "limit": "2", "lang": "en"}
    doc = html_response(client.get("/", params=params))
    assert doc.news_ids == [third.id, second.id]
    next_href = doc.one("a", rel="next").attrs["href"]
    assert parse_qs(urlsplit(next_href).query) == {key: [value] for key, value in {**params, "page": "2"}.items()}
    second_page = html_response(client.get(next_href))
    assert second_page.news_ids == [first.id]
    assert parse_qs(urlsplit(second_page.one("a", rel="prev").attrs["href"]).query) == {key: [value] for key, value in params.items()}
    for key in ("importance", "tag", "include_keywords", "exclude_keywords", "limit"):
        assert doc.one("input", name=key).attrs["value"] == params[key]
    engineering_links = doc.find("a", **{"aria-current": "page"})
    link = next(node for node in engineering_links if node.attrs["href"].startswith("/category/semiconductors-ai"))
    category_query = parse_qs(urlsplit(link.attrs["href"]).query)
    assert category_query == {key: [value] for key, value in params.items() if key != "category"}
    assert html_response(client.get(link.attrs["href"])).news_ids == [third.id, second.id]


@pytest.mark.parametrize("slug,name", website.CATEGORIES)
def test_each_real_category_desk(client, news_factory, slug, name):
    matching = news_factory(primary_category=name)
    other_name = "Central Banks & Macro" if name != "Central Banks & Macro" else "Semiconductors & AI"
    news_factory(primary_category=other_name)
    doc = html_response(client.get(f"/category/{slug}"))
    assert doc.news_ids == [matching.id]
    assert doc.one("form").attrs["action"] == f"/category/{slug}"
    assert doc.one("title").text == f"{name} — NewsWire"
    assert not doc.find("select", name="category")
    nav_link = doc.one("a", **{"aria-current": "page"})
    assert nav_link.text == name
    assert nav_link.attrs["href"].startswith(f"/category/{slug}")


def test_exact_tag_matches_entities_not_substrings(client, news_factory):
    tag_match = news_factory(sub_tags=["AI", "Research"], entities=[])
    entity_match = news_factory(entities=["AI"])
    news_factory(sub_tags=["AI research", "Research"], entities=["OpenAI"])
    assert html_response(client.get("/", params={"tag": "ai"})).news_ids == [entity_match.id, tag_match.id]


def test_trending_counts_global_processed_recent_unique_topics(client, news_factory):
    news_factory(sub_tags=["Bridge", "Shared"], entities=["Shared", "Acme"])
    news_factory(sub_tags=["Battery", "Shared"], entities=["Shared"])
    news_factory(fetched_at=NOW - timedelta(hours=25), sub_tags=["OldOnly", "Shared"], entities=[])
    news_factory(status="pending", sub_tags=["PendingOnly"], entities=["Hidden"])
    doc = html_response(client.get("/", params={"category": "Central Banks & Macro"}))
    assert not doc.news_ids
    assert "Shared2 stories" in "".join(node.text for node in doc.find("ol", **{"class": "trending-list"}))
    assert "OldOnly" not in doc.root.text
    assert "PendingOnly" not in doc.root.text
    assert "last" in doc.root.text.lower()
    assert "fetch time, not publication" in doc.root.text


@pytest.mark.parametrize("params", [{"category": "invalid"}, {"importance": "P9"}, {"importance": "P1,P9"}, {"importance": ","}, {"page": "0"}, {"page": "two"}, {"limit": "0"}, {"limit": "101"}, {"limit": "twenty"}, {"tag": "x" * 101}, {"include_keywords": ",".join(f"term{i}" for i in range(21))}, {"exclude_keywords": "x" * 101}])
def test_invalid_filters_are_html_422_with_reset(client, params):
    doc = html_response(client.get("/", params=params), 422)
    assert "A small adjustment" in doc.one("h1").text
    assert doc.one("meta", name="robots").attrs["content"] == "noindex, follow"
    assert "Reset filters" in doc.root.text


@pytest.mark.parametrize("limit", [1, 100])
def test_page_size_boundaries(client, news_factory, limit):
    news_factory()
    assert len(html_response(client.get("/", params={"limit": limit})).news_ids) == 1


def test_empty_filtered_and_out_of_range_pages_are_clear(client, news_factory):
    assert "next briefing is still taking shape" in html_response(client.get("/")).root.text
    news_factory()
    assert "No stories match these filters" in html_response(client.get("/", params={"tag": "NoMatch"})).root.text
    doc = html_response(client.get("/", params={"page": 9, "limit": 1, "tag": "Infrastructure"}))
    assert "beyond the briefing" in doc.root.text
    assert doc.find("a", href="/?tag=Infrastructure&limit=1&lang=en")


def test_missing_pending_and_unknown_routes_are_real_404(client, news_factory, monkeypatch):
    pending = news_factory(status="pending")
    monkeypatch.setenv("PUBLIC_SITE_URL", "https://news.example.test")
    for path in (f"/news/{pending.id}", "/news/999999", "/category/not-a-desk"):
        doc = html_response(client.get(path), 404)
        assert "404" in doc.root.text
        assert not doc.find("link", rel="canonical")
        assert doc.one("meta", name="robots").attrs["content"] == "noindex, follow"
    for path in ("/not-a-route", "/news/not-a-number", "/news/-1", "/category", "/news"):
        assert client.get(path).status_code == 404


def test_untrusted_article_and_filter_text_is_escaped(client, news_factory):
    attack = '<script>alert("xss")</script>'
    article = news_factory(title=attack, summary_bullets=[attack, BULLETS[1], BULLETS[2]], sub_tags=[attack, "Research"], entities=['<img src=x onerror=alert(1)>'], media_name='<svg onload=alert(1)>')
    for path in ("/", f"/news/{article.id}"):
        response = client.get(path)
        doc = html_response(response)
        assert attack in doc.root.text
        assert attack not in response.text
        assert "&lt;script&gt;" in response.text
        assert not doc.find("img")
        scripts = doc.find("script")
        assert len(scripts) == 1
        assert scripts[0].attrs["src"] == "/assets/app.js"
    response = client.get("/", params={"tag": '\"><svg onload=alert(1)>'})
    doc = html_response(response)
    assert doc.one("input", name="tag").attrs["value"] == '\"><svg onload=alert(1)>'
    assert '\"><svg onload=alert(1)>' not in response.text


def test_unsafe_source_schemes_do_not_become_links(client, news_factory, session_factory):
    article = news_factory(url="javascript:alert(1)")
    with session_factory() as db:
        db.add(RelatedSource(news_id=article.id, url="data:text/html,<script>alert(1)</script>", media_name="Unsafe source", discovered_at=NOW))
        db.commit()
    doc = html_response(client.get(f"/news/{article.id}"))
    assert not doc.find("a", target="_blank")
    assert "Source link unavailable" in doc.root.text
    assert all(not node.attrs.get("href", "").startswith(("javascript:", "data:")) for node in doc.find("a"))


def test_about_explains_nonpersonalized_source_based_no_llm_api(client):
    doc = html_response(client.get("/about"))
    assert "non-personalized" in doc.root.text
    assert "does not call an external LLM API" in doc.root.text
    assert "source" in doc.root.text
    assert "UTC" in doc.root.text
    assert "P0" in doc.root.text and "P3" in doc.root.text
    assert "Supabase" not in doc.root.text


def test_manifest_is_complete_json_and_matches_router(client):
    for endpoint in ("/routes.json", "/manus-routes.json"):
        response = client.get(endpoint)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("application/json")
        assert response.json() == website.route_manifest()
        paths = {entry["path"] for entry in response.json()["routes"]}
        assert paths == {"/", "/about", "/changelog", "/news/:id"} | {f"/category/{slug}" for slug, _ in website.CATEGORIES}
        assert len(paths) == len(response.json()["routes"]) == 10
        assert all(set(entry) == {"path", "title"} for entry in response.json()["routes"])
        assert not any(path.startswith(("/api/", "/assets/")) for path in paths)


@pytest.mark.parametrize("path,content_type", [("/assets/style.css", "text/css"), ("/assets/app.js", "javascript"), ("/assets/favicon.svg", "image/svg+xml"), ("/assets/share.png", "image/png"), ("/assets/fonts/newsreader-latin.woff2", "font/woff2"), ("/favicon.ico", "image/svg+xml")])
def test_static_assets_are_real_files_not_html_shell(client, path, content_type):
    response = client.get(path)
    assert response.status_code == 200
    assert content_type in response.headers["content-type"]
    assert response.content
    if path.endswith(".png"):
        assert response.content.startswith(b"\x89PNG\r\n\x1a\n")
    if path.endswith(".woff2"):
        assert response.content.startswith(b"wOF2")
