"""Offline API integration tests; never start lifespan or use the production DB."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import main
from app.models import Base, News, RelatedSource
from app.schemas import AnalysisUpdate


NOW = datetime(2026, 11, 13, 1, 30)
CONTENT = (
    "Engineers completed the bridge prototype on Thursday. "
    "The team tested the structure under heavy loads. "
    "Officials announced that the next trial will begin in December."
)
AUTH = {"X-Pipeline-Token": "test-token"}
BATCH_PATH = "/api/pipeline/batch_update"


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    yield factory
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db(session_factory):
    with session_factory() as session:
        yield session


@pytest.fixture
def client(session_factory, monkeypatch):
    def isolated_get_db():
        with session_factory() as session:
            yield session

    def forbidden_production_operation(*_args, **_kwargs):
        pytest.fail("Test attempted lifespan, production DB, or network pipeline work")

    async def forbidden_fetch(*_args, **_kwargs):
        forbidden_production_operation()

    monkeypatch.setattr(main.settings, "pipeline_token", "test-token")
    monkeypatch.setattr(main.settings, "public_full_text", False)
    monkeypatch.setattr(main, "utcnow", lambda: NOW)
    monkeypatch.setattr(main, "init_db", forbidden_production_operation)
    monkeypatch.setattr(main, "fetch_once", forbidden_fetch)
    monkeypatch.setattr(main, "process_locally", forbidden_production_operation)
    previous_overrides = main.app.dependency_overrides.copy()
    main.app.dependency_overrides[main.get_db] = isolated_get_db
    # Do NOT use `with TestClient(...)`: that would enter production lifespan.
    test_client = TestClient(main.app)
    try:
        yield test_client
    finally:
        test_client.close()
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous_overrides)


@pytest.fixture
def analysis_factory():
    def make(news_id, **changes):
        category = changes.get("primary_category", "Semiconductors & AI")
        payload = {
            "news_id": news_id,
            "primary_category": category,
            "sub_tags": ["Infrastructure", "Research"],
            "entities": ["Acme Institute"],
            "summary_bullets": [
                "Engineers completed the bridge prototype on Thursday.",
                "The team tested the structure under heavy loads.",
                "Officials announced that the next trial will begin in December.",
            ],
            "importance_level": "P2",
            "market_sentiment": "中性" if category in {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"} else None,
            "related_tickers": [] if category in {"US Stocks", "HK Stocks"} else None,
        }
        payload.update(changes)
        return payload

    return make


@pytest.fixture
def news_factory(db, analysis_factory):
    sequence = 0

    def make(*, status="pending", **changes):
        nonlocal sequence
        sequence += 1
        analysis_keys = set(analysis_factory(0)) - {"news_id"}
        analysis_changes = {key: changes.pop(key) for key in list(changes) if key in analysis_keys}
        values = {
            "title": f"Article number {sequence}",
            "url": f"https://example.test/articles/{sequence}",
            "media_name": "Test Media",
            "content": CONTENT,
            "content_origin": "article",
            "published_at": NOW - timedelta(hours=1),
            "fetched_at": NOW,
            "updated_at": NOW,
            "status": status,
        }
        if status == "processed":
            analysis = AnalysisUpdate.model_validate(analysis_factory(0, **analysis_changes))
            values.update(analysis.model_dump(mode="json", exclude={"news_id"}))
            values["processed_by"] = "manus"
        else:
            assert not analysis_changes, "Pending fixture must not carry an analysis"
        values.update(changes)
        article = News(**values)
        db.add(article)
        db.commit()
        return article

    return make


@pytest.fixture
def snapshot(session_factory):
    """Read persisted state in a fresh session, avoiding stale fixture identity maps."""
    def take():
        with session_factory() as session:
            return (
                session.execute(select(*News.__table__.columns).order_by(News.id)).all(),
                session.execute(select(*RelatedSource.__table__.columns).order_by(RelatedSource.id)).all(),
            )

    return take


def listed_ids(response):
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


def submit(client, payloads):
    return client.post(BATCH_PATH, headers=AUTH, json=payloads)


def test_public_list_and_detail_only_expose_processed_news(client, news_factory):
    pending = news_factory()
    processed = news_factory(status="processed")
    response = client.get("/api/news")
    assert listed_ids(response) == [processed.id]
    body = response.json()
    assert (body["total"], body["page"], body["limit"]) == (1, 1, 20)
    assert "content" not in body["items"][0]
    assert body["items"][0]["related_sources"][0]["url"] == processed.url
    assert body["items"][0]["fetched_at"].endswith(("Z", "+00:00"))
    detail = client.get(f"/api/news/{processed.id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == processed.id
    assert detail.json()["content"] == ""
    assert client.get(f"/api/news/{pending.id}").status_code == 404
    assert client.get("/api/news/999999").status_code == 404


def test_detail_full_text_is_an_explicit_setting(client, news_factory, monkeypatch):
    article = news_factory(status="processed")
    monkeypatch.setattr(main.settings, "public_full_text", True)
    response = client.get(f"/api/news/{article.id}")
    assert response.status_code == 200
    assert response.json()["content"] == CONTENT


def test_combined_filters_and_stable_pagination(client, news_factory):
    common = {"status": "processed", "sub_tags": ["Infrastructure", "Research"]}
    first = news_factory(**common, title="Bridge completed", importance_level="P1")
    second = news_factory(**common, title="Battery project", importance_level="P2")
    third = news_factory(**common, title="Bridge and battery project", importance_level="P2")
    news_factory(**common, title="Bridge rumor")
    news_factory(**common, title="Battery cancelled")
    news_factory(**common, title="Bridge project", primary_category="Central Banks & Macro")
    news_factory(**common, title="Bridge project", importance_level="P3")
    news_factory(status="processed", title="Bridge project", sub_tags=["Infrastructure planning", "Research"])
    news_factory(title="Bridge project")
    params = {
        "category": "Semiconductors & AI", "importance": "P1,P2", "tag": "Infrastructure",
        "include_keywords": "bridge,battery", "exclude_keywords": "rumor,cancelled", "limit": 2,
    }
    page_one = client.get("/api/news", params={**params, "page": 1})
    page_two = client.get("/api/news", params={**params, "page": 2})
    assert listed_ids(page_one) == [third.id, second.id]
    assert listed_ids(page_two) == [first.id]
    assert page_one.json()["total"] == page_two.json()["total"] == 3
    assert page_two.json()["page"] == 2
    assert listed_ids(client.get("/api/news", params={**params, "page": 1})) == [third.id, second.id]
    assert listed_ids(client.get("/api/news", params={**params, "page": 3})) == []


@pytest.mark.parametrize("field", ["title", "content", "summary_bullets", "sub_tags", "entities"])
def test_keyword_search_covers_every_document_field(client, news_factory, field):
    needle = "UniqueNeedle"
    changes = {field: needle if field in {"title", "content"} else [needle, "Other value"]}
    if field == "content":
        changes[field] = f"The team reported {needle} on Thursday. " + CONTENT
    elif field == "summary_bullets":
        changes[field] = [f"The team reported {needle}.", "A second factual sentence.", "A third factual sentence."]
    matching = news_factory(status="processed", **changes)
    other = news_factory(status="processed")
    assert listed_ids(client.get("/api/news", params={"include_keywords": needle.lower()})) == [matching.id]
    assert listed_ids(client.get("/api/news", params={"exclude_keywords": needle.lower()})) == [other.id]


@pytest.mark.parametrize("tag", ["AI", "ai"])
def test_tag_filter_is_exact_not_a_substring(client, news_factory, tag):
    subtag_match = news_factory(status="processed", sub_tags=["AI", "Research"], entities=[])
    entity_match = news_factory(status="processed", entities=["AI"])
    news_factory(status="processed", sub_tags=["AI research", "Research"], entities=["OpenAI"])
    news_factory(status="processed", title="AI only in the headline", entities=[])
    assert listed_ids(client.get("/api/news", params={"tag": tag})) == [entity_match.id, subtag_match.id]


@pytest.mark.parametrize("literal", ["%", "10%", "_", "build_v2"])
def test_keywords_escape_percent_and_underscore_in_include_and_exclude(client, news_factory, literal):
    percent = news_factory(status="processed", title="Profit 10% growth")
    underscore = news_factory(status="processed", title="Release build_v2 ready")
    percent_decoy = news_factory(status="processed", title="Profit 100 growth")
    underscore_decoy = news_factory(status="processed", title="Release buildXv2 ready")
    matching = percent if "%" in literal else underscore
    ordered = [underscore_decoy.id, percent_decoy.id, underscore.id, percent.id]
    assert listed_ids(client.get("/api/news", params={"include_keywords": literal})) == [matching.id]
    assert listed_ids(client.get("/api/news", params={"exclude_keywords": literal})) == [i for i in ordered if i != matching.id]


@pytest.mark.parametrize("params", [
    {"category": "invalid"}, {"importance": "P9"}, {"importance": "P1,P9"},
    {"page": 0}, {"limit": 0}, {"limit": 101},
    {"include_keywords": ",".join(f"term{i}" for i in range(21))},
    {"exclude_keywords": "x" * 101},
])
def test_list_rejects_invalid_filters(client, params):
    assert client.get("/api/news", params=params).status_code == 422


@pytest.mark.parametrize("method,path,payload", [
    ("get", "/api/pipeline/pending", None),
    ("post", "/api/pipeline/fetch", {}),
    ("post", BATCH_PATH, []),
    ("post", "/api/pipeline/process_local", None),
])
@pytest.mark.parametrize("headers", [{}, {"X-Pipeline-Token": "wrong-token"}])
def test_all_internal_routes_require_authentication(client, method, path, payload, headers):
    kwargs = {"headers": headers}
    if payload is not None:
        kwargs["json"] = payload
    response = getattr(client, method)(path, **kwargs)
    assert response.status_code == 401


def test_pending_cursor_pagination_is_ascending_and_skips_processed(client, news_factory):
    first = news_factory()
    processed = news_factory(status="processed")
    second = news_factory()
    third = news_factory()
    response = client.get("/api/pipeline/pending", headers=AUTH, params={"limit": 2})
    assert response.status_code == 200
    assert [item["id"] for item in response.json()] == [first.id, second.id]
    assert response.json()[0]["content"] == CONTENT
    next_page = client.get("/api/pipeline/pending", headers=AUTH, params={"after_id": second.id, "limit": 2})
    assert next_page.status_code == 200
    assert [item["id"] for item in next_page.json()] == [third.id]
    after_gap = client.get("/api/pipeline/pending", headers=AUTH, params={"after_id": processed.id})
    assert [item["id"] for item in after_gap.json()] == [second.id, third.id]
    assert client.get("/api/pipeline/pending", headers=AUTH, params={"after_id": third.id}).json() == []


@pytest.mark.parametrize("params", [{"after_id": -1}, {"limit": 0}, {"limit": 501}])
def test_pending_rejects_invalid_pagination(client, params):
    assert client.get("/api/pipeline/pending", headers=AUTH, params=params).status_code == 422


def test_valid_batch_processes_all_items(client, news_factory, analysis_factory, session_factory):
    first, second = news_factory(), news_factory()
    response = submit(client, [analysis_factory(first.id), analysis_factory(second.id, primary_category="Central Banks & Macro")])
    assert response.status_code == 200, response.text
    assert response.json() == {"updated": 2, "news_ids": [first.id, second.id]}
    with session_factory() as session:
        for article in session.scalars(select(News).order_by(News.id)):
            assert article.status == "processed"
            assert article.processed_by == "manus"
            assert article.updated_at >= NOW
    assert set(listed_ids(client.get("/api/news"))) == {first.id, second.id}


@pytest.mark.parametrize("invalid", [
    {"sub_tags": ["Only one"]},
    {"sub_tags": ["One", "Two", "Three", "Four"]},
    {"sub_tags": ["Research", " Research "]},
    {"sub_tags": ["Research", " "]},
    {"primary_category": "Central Banks & Macro", "market_sentiment": "positive"},
])
def test_entire_batch_is_validated_before_any_write(client, news_factory, analysis_factory, snapshot, invalid):
    first, second = news_factory(), news_factory()
    before = snapshot()
    response = submit(client, [analysis_factory(first.id), analysis_factory(second.id, **invalid)])
    assert response.status_code == 422, response.text
    assert snapshot() == before
    assert listed_ids(client.get("/api/news")) == []


def test_missing_ids_return_404_and_leave_valid_items_unchanged(client, news_factory, analysis_factory, snapshot):
    article = news_factory()
    before = snapshot()
    response = submit(client, [analysis_factory(article.id), analysis_factory(article.id + 1000)])
    assert response.status_code == 404
    assert response.json()["detail"]["missing_news_ids"] == [article.id + 1000]
    assert snapshot() == before


def test_duplicate_ids_return_422_without_writes(client, news_factory, analysis_factory, snapshot):
    article = news_factory()
    before = snapshot()
    response = submit(client, [analysis_factory(article.id), analysis_factory(article.id)])
    assert response.status_code == 422
    assert snapshot() == before


def test_conflicting_processed_item_returns_409_without_partial_update(client, news_factory, analysis_factory, snapshot):
    pending = news_factory()
    processed = news_factory(status="processed")
    before = snapshot()
    response = submit(client, [analysis_factory(pending.id), analysis_factory(processed.id, importance_level="P0")])
    assert response.status_code == 409
    assert response.json()["detail"]["news_id"] == processed.id
    assert snapshot() == before
    assert listed_ids(client.get("/api/news")) == [processed.id]


def test_identical_retry_succeeds_without_mutating_persisted_state(client, news_factory, analysis_factory, snapshot):
    article = news_factory()
    payload = [analysis_factory(article.id)]
    first = submit(client, payload)
    assert first.status_code == 200
    after_first = snapshot()
    retry = submit(client, payload)
    assert retry.status_code == 200
    assert retry.json() == first.json() == {"updated": 1, "news_ids": [article.id]}
    assert snapshot() == after_first


def test_identical_processed_retry_can_share_a_batch_with_new_analysis(client, news_factory, analysis_factory):
    processed = news_factory(status="processed")
    pending = news_factory()
    response = submit(client, [analysis_factory(processed.id), analysis_factory(pending.id)])
    assert response.status_code == 200, response.text
    assert response.json()["news_ids"] == [processed.id, pending.id]
    assert set(listed_ids(client.get("/api/news"))) == {processed.id, pending.id}


@pytest.mark.parametrize("changes", [
    {"primary_category": "Geopolitics"},
    {"primary_category": "Semiconductors & AI"},
    {"primary_category": "Central Banks & Macro", "market_sentiment": "利好"},
    {"primary_category": "Commodities", "market_sentiment": "利空"},
    {"primary_category": "US Stocks", "market_sentiment": "利空", "related_tickers": []},
    {"primary_category": "HK Stocks", "market_sentiment": "利好", "related_tickers": ["0700.HK", "9988.HK"]},
    {"primary_category": "US Stocks", "related_tickers": ["NVDA", "0700.HK"]},
])
def test_valid_category_conditional_null_rules(client, news_factory, analysis_factory, changes):
    article = news_factory()
    response = submit(client, [analysis_factory(article.id, **changes)])
    assert response.status_code == 200, response.text
    detail = client.get(f"/api/news/{article.id}").json()
    assert detail["primary_category"] == changes["primary_category"]
    if changes["primary_category"] not in {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"}:
        assert detail["market_sentiment"] is None
    if changes["primary_category"] not in {"US Stocks", "HK Stocks"}:
        assert detail["related_tickers"] is None


@pytest.mark.parametrize("changes,omitted", [
    ({"primary_category": "Central Banks & Macro", "market_sentiment": None}, None),
    ({"primary_category": "Commodities", "market_sentiment": None}, None),
    ({"primary_category": "US Stocks", "market_sentiment": None}, None),
    ({"primary_category": "HK Stocks", "market_sentiment": None}, None),
    ({"primary_category": "Central Banks & Macro"}, "market_sentiment"),
    ({"primary_category": "Commodities"}, "market_sentiment"),
    ({"primary_category": "US Stocks"}, "market_sentiment"),
    ({"primary_category": "HK Stocks"}, "market_sentiment"),
    ({"primary_category": "US Stocks", "related_tickers": None}, None),
    ({"primary_category": "HK Stocks", "related_tickers": None}, None),
    ({"primary_category": "US Stocks"}, "related_tickers"),
    ({"primary_category": "Semiconductors & AI", "market_sentiment": "中性"}, None),
    ({"primary_category": "Geopolitics", "related_tickers": []}, None),
    ({"primary_category": "Central Banks & Macro", "related_tickers": []}, None),
    ({"primary_category": "Commodities", "related_tickers": []}, None),
    ({"primary_category": "US Stocks", "related_tickers": ["nvda"]}, None),
])
def test_invalid_category_conditional_null_rules_are_atomic(client, news_factory, analysis_factory, snapshot, changes, omitted):
    first, second = news_factory(), news_factory()
    payload = analysis_factory(second.id, **changes)
    if omitted:
        payload.pop(omitted)
    before = snapshot()
    response = submit(client, [analysis_factory(first.id), payload])
    assert response.status_code == 422, response.text
    assert snapshot() == before


def test_nonfinancial_optional_null_fields_may_be_omitted(client, news_factory, analysis_factory):
    article = news_factory()
    payload = analysis_factory(article.id)
    payload.pop("market_sentiment")
    payload.pop("related_tickers")
    assert submit(client, [payload]).status_code == 200


def test_empty_batch_is_rejected(client, snapshot):
    before = snapshot()
    assert submit(client, []).status_code == 422
    assert snapshot() == before


def test_trending_uses_last_24_hours_processed_only_and_unique_tags_per_article(client, news_factory, db):
    first = news_factory(status="processed", sub_tags=["Bridge", "Shared"], entities=["Shared", "Acme"])
    # Legacy/imported duplicates must still count once per article.
    first.sub_tags = ["Bridge", "Bridge", "Shared"]
    db.commit()
    news_factory(status="processed", sub_tags=["Shared", "Battery"], entities=["Shared"])
    news_factory(status="processed", fetched_at=NOW - timedelta(hours=24), sub_tags=["Boundary", "Shared"], entities=[])
    news_factory(status="processed", fetched_at=NOW - timedelta(hours=24, microseconds=1), sub_tags=["OldOnly", "Shared"], entities=[])
    pending = news_factory()
    pending.sub_tags, pending.entities = ["PendingOnly", "Shared"], ["PendingEntity"]
    db.commit()
    response = client.get("/api/tags/trending")
    assert response.status_code == 200
    assert response.json() == {
        "window_hours": 24,
        "time_basis": "fetched_at",
        "items": [
            {"tag": "Shared", "count": 3},
            {"tag": "Acme", "count": 1},
            {"tag": "Battery", "count": 1},
            {"tag": "Boundary", "count": 1},
            {"tag": "Bridge", "count": 1},
        ],
    }


def test_empty_trending_returns_an_empty_list(client):
    assert client.get("/api/tags/trending").json()["items"] == []


def test_list_news_supports_since_until_media_name_and_min_sources(client, news_factory, db):
    a1 = news_factory(status="processed", media_name="CNBC", fetched_at=NOW - timedelta(hours=3))
    a2 = news_factory(status="processed", media_name="RTHK", fetched_at=NOW - timedelta(hours=1))
    db.add(RelatedSource(news_id=a1.id, url="https://example.test/extra-reuters", media_name="Reuters", discovered_at=NOW))
    db.commit()

    # Inverted date range rejected with 422
    bad = client.get("/api/news", params={"since": NOW.isoformat(), "until": (NOW - timedelta(hours=2)).isoformat()})
    assert bad.status_code == 422

    since_resp = client.get("/api/news", params={"since": (NOW - timedelta(hours=2)).isoformat() + "Z"})
    assert listed_ids(since_resp) == [a2.id]

    media_resp = client.get("/api/news", params={"media_name": "reuters"})
    assert listed_ids(media_resp) == [a1.id]

    min_src_resp = client.get("/api/news", params={"min_sources": 2})
    assert listed_ids(min_src_resp) == [a1.id]


def test_list_news_lang_uses_cached_translation_without_writing(client, news_factory, db):
    from app.models import ArticleTranslation
    from app.translation_cache import VERSION, source_hash

    article = news_factory(status="processed", title="English headline")
    db.add(
        ArticleTranslation(
            news_id=article.id,
            lang="zh-Hant",
            source_hash=source_hash(article.title, article.summary_bullets),
            engine_version=VERSION,
            title="繁中快訊標題",
            summary_bullets=["重點一。", "重點二。", "重點三。"],
            translated_at=NOW,
            is_machine=True,
        )
    )
    db.commit()

    resp = client.get("/api/news", params={"lang": "zh-Hant"})
    assert resp.status_code == 200
    item = resp.json()["items"][0]
    assert item["title"] == "繁中快訊標題"
    assert item["summary_bullets"] == ["重點一。", "重點二。", "重點三。"]


def test_mysql_tag_condition_uses_json_table_without_content_load():
    from types import SimpleNamespace
    from sqlalchemy.dialects import mysql

    fake_db = SimpleNamespace(bind=SimpleNamespace(dialect=SimpleNamespace(name="mysql")))
    clause = main.tag_condition(fake_db, "NVIDIA")
    compiled = str(clause.compile(dialect=mysql.dialect()))
    assert "JSON_TABLE" in compiled
    assert "news.sub_tags" in compiled
    assert "news.entities" in compiled
    assert "news.content" not in compiled

