"""Offline deduplication integration tests with isolated SQLite metadata."""
from __future__ import annotations

from datetime import datetime, timedelta

import numpy as np
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app import deduplicator
from app.deduplicator import Deduplicator, comparison_text, ingest_articles
from app.models import Base, News, RelatedSource
from app.schemas import AnalysisUpdate
from app.scraper import ScrapedArticle


NOW = datetime(2026, 11, 13, 1, 30)
TITLE = "Engineers complete a new bridge prototype"
CONTENT = (
    "Engineers completed the bridge prototype on Thursday. "
    "The team tested the structure under heavy loads. "
    "Officials announced that the next trial will begin in December."
)


@pytest.fixture
def db(monkeypatch):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(connection, _record):
        connection.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(engine)
    monkeypatch.setattr(deduplicator, "utcnow", lambda: NOW)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def article_factory():
    sequence = 0

    def make(**changes):
        nonlocal sequence
        sequence += 1
        values = {
            "title": TITLE,
            "url": f"https://example.test/scraped/{sequence}",
            "media_name": f"Test Media {sequence}",
            "content": CONTENT,
            "content_origin": "article",
            "published_at": NOW - timedelta(hours=1),
            "feed_name": "test-feed",
        }
        values.update(changes)
        return ScrapedArticle(**values)

    return make


@pytest.fixture
def news_factory(db):
    sequence = 0

    def make(*, status="pending", **changes):
        nonlocal sequence
        sequence += 1
        values = {
            "title": TITLE,
            "url": f"https://example.test/stored/{sequence}",
            "media_name": f"Stored Media {sequence}",
            "content": CONTENT,
            "content_origin": "article",
            "published_at": NOW - timedelta(hours=1),
            "fetched_at": NOW,
            "updated_at": NOW,
            "status": status,
        }
        if status == "processed":
            analysis = AnalysisUpdate.model_validate({
                "news_id": 0,
                "primary_category": "Semiconductors & AI",
                "sub_tags": ["Infrastructure", "Research"],
                "entities": ["Acme Institute"],
                "summary_bullets": [
                    "Engineers completed the bridge prototype on Thursday.",
                    "The team tested the structure under heavy loads.",
                    "Officials announced that the next trial will begin in December.",
                ],
                "importance_level": "P2",
                "market_sentiment": None,
                "related_tickers": None,
            })
            values.update(analysis.model_dump(mode="json", exclude={"news_id"}))
            values["processed_by"] = "manus"
        values.update(changes)
        article = News(**values)
        db.add(article)
        db.commit()
        return article

    return make


def sources_for(db, news_id):
    return list(db.scalars(select(RelatedSource).where(RelatedSource.news_id == news_id).order_by(RelatedSource.id)))


def news_count(db):
    return db.scalar(select(func.count()).select_from(News))


def test_identical_text_at_a_different_url_merges_and_preserves_both_sources(db, news_factory, article_factory):
    original = news_factory()
    incoming = article_factory()
    result = ingest_articles(db, [incoming])[0]
    assert result["action"] == "merged"
    assert result["news_id"] == original.id
    assert result["similarity"] > 0.80
    assert news_count(db) == 1
    sources = sources_for(db, original.id)
    assert len(sources) == 2
    assert {source.url: source.media_name for source in sources} == {
        original.url: original.media_name,
        incoming.url: incoming.media_name,
    }
    db.refresh(original)
    assert original.url != incoming.url
    assert original.title == TITLE
    assert original.content == CONTENT
    assert original.status == "pending"


def test_repeated_original_url_does_not_create_duplicate_article_or_source(db, article_factory):
    incoming = article_factory()
    first = ingest_articles(db, [incoming])[0]
    second = ingest_articles(db, [incoming])[0]
    assert first["action"] == "created"
    assert second == {"action": "existing_url", "news_id": first["news_id"], "url": incoming.url}
    assert news_count(db) == 1
    sources = sources_for(db, first["news_id"])
    assert len(sources) == 1
    assert sources[0].url == incoming.url
    assert sources[0].media_name == incoming.media_name


def test_repeated_merged_url_does_not_add_a_second_related_source(db, news_factory, article_factory):
    original = news_factory()
    incoming = article_factory()
    assert ingest_articles(db, [incoming])[0]["action"] == "merged"
    repeated = ingest_articles(db, [incoming])[0]
    assert repeated["action"] == "existing_url"
    assert repeated["news_id"] == original.id
    assert news_count(db) == 1
    assert len(sources_for(db, original.id)) == 2


def test_new_articles_are_candidates_for_later_items_in_the_same_batch(db, article_factory):
    first, second = article_factory(), article_factory()
    result = ingest_articles(db, [first, second, first])
    assert [item["action"] for item in result] == ["created", "merged", "existing_url"]
    assert {item["news_id"] for item in result} == {result[0]["news_id"]}
    assert news_count(db) == 1
    assert {source.url for source in sources_for(db, result[0]["news_id"])} == {first.url, second.url}


@pytest.mark.parametrize("status", ["pending", "processed"])
def test_text_older_than_24_hours_is_excluded_and_creates_new_article(db, news_factory, article_factory, status):
    old = news_factory(status=status, fetched_at=NOW - timedelta(hours=24, microseconds=1))
    incoming = article_factory()
    result = ingest_articles(db, [incoming])[0]
    assert result["action"] == "created"
    assert result["news_id"] != old.id
    assert news_count(db) == 2
    assert [source.url for source in sources_for(db, old.id)] == [old.url]
    assert [source.url for source in sources_for(db, result["news_id"])] == [incoming.url]


def test_exact_24_hour_cutoff_is_included(db, news_factory, article_factory):
    boundary = news_factory(fetched_at=NOW - timedelta(hours=24))
    result = ingest_articles(db, [article_factory()])[0]
    assert result["action"] == "merged"
    assert result["news_id"] == boundary.id
    assert news_count(db) == 1


def test_same_url_is_still_idempotent_even_when_article_is_older_than_window(db, news_factory, article_factory):
    old = news_factory(fetched_at=NOW - timedelta(days=2))
    result = ingest_articles(db, [article_factory(url=old.url)])[0]
    assert result["action"] == "existing_url"
    assert result["news_id"] == old.id
    assert news_count(db) == 1
    assert len(sources_for(db, old.id)) == 1


@pytest.mark.parametrize("matching_status", ["pending", "processed"])
def test_recent_pending_and_processed_articles_are_both_compared(db, news_factory, article_factory, matching_status):
    unrelated_status = "processed" if matching_status == "pending" else "pending"
    unrelated = news_factory(
        status=unrelated_status,
        title="Parliament votes on a diplomatic treaty",
        content=(
            "Parliament approved the diplomatic treaty on Monday. "
            "The foreign minister announced a meeting with ambassadors. "
            "Officials said the agreement will take effect next month."
        ),
    )
    matching = news_factory(status=matching_status)
    matcher = Deduplicator(db)
    assert {item.id for item in matcher.candidates} == {matching.id, unrelated.id}
    result = ingest_articles(db, [article_factory()])[0]
    assert result["action"] == "merged"
    assert result["news_id"] == matching.id
    assert news_count(db) == 2
    db.refresh(matching)
    assert matching.status == matching_status
    assert len(sources_for(db, matching.id)) == 2
    assert len(sources_for(db, unrelated.id)) == 1


def test_chinese_text_without_spaces_matches_using_character_ngrams(db, news_factory, article_factory):
    title = "工程团队完成新型跨江大桥原型测试"
    original_content = (
        "工程团队宣布完成新型跨江大桥原型测试并取得预期结果。"
        "研究人员使用重型设备验证结构的承载能力并发布试验报告。"
        "项目负责人表示下一阶段施工将在十二月正式开始。"
    )
    original = news_factory(title=title, content=original_content)
    incoming = article_factory(title=title, content=original_content.replace("预期结果", "良好结果"))
    result = ingest_articles(db, [incoming])[0]
    assert result["action"] == "merged"
    assert result["news_id"] == original.id
    assert result["similarity"] > 0.80
    assert news_count(db) == 1
    assert len(sources_for(db, original.id)) == 2


@pytest.mark.parametrize("score,should_match", [(0.799999, False), (0.80, False), (0.800001, True)])
def test_similarity_must_be_strictly_greater_than_point_eight(db, news_factory, monkeypatch, score, should_match):
    original = news_factory()
    monkeypatch.setattr(deduplicator, "cosine_similarity", lambda *_args: np.array([[score]]))
    matched, observed_score = Deduplicator(db).match(TITLE, CONTENT)
    assert observed_score == score
    assert (matched is not None) is should_match
    if should_match:
        assert matched.id == original.id


def test_real_float_equality_at_the_threshold_does_not_match(db, news_factory):
    """Use the actual repeatable matrix score, not an assumed exact 1.0."""
    original = news_factory()
    matcher = Deduplicator(db)
    matched, score = matcher.match(TITLE, CONTENT)
    assert matched.id == original.id
    assert score == pytest.approx(1.0)
    matcher.threshold = score
    equal_match, repeated_score = matcher.match(TITLE, CONTENT)
    assert repeated_score == score
    assert equal_match is None


def test_no_candidates_returns_no_match_and_zero_similarity(db):
    assert Deduplicator(db).match(TITLE, CONTENT) == (None, 0.0)


def test_empty_comparison_vocabulary_is_handled_without_exception(db, news_factory):
    news_factory(title="", content="")
    assert Deduplicator(db).match("", "") == (None, 0.0)


def test_comparison_text_normalizes_case_whitespace_and_uses_only_first_paragraph():
    content = "\n  First  lead sentence. Second sentence. Third sentence.  \n\nTail paragraph is different."
    assert comparison_text("  BRIDGE\tUPDATE  ", content) == (
        "bridge update first lead sentence. second sentence. third sentence."
    )


def test_original_source_hook_does_not_duplicate_an_explicit_source(db):
    original = News(
        title=TITLE, url="https://example.test/explicit", media_name="Original Media",
        content=CONTENT, content_origin="article", status="pending", fetched_at=NOW,
    )
    original.related_sources.append(RelatedSource(url=original.url, media_name=original.media_name, discovered_at=NOW))
    db.add(original)
    db.commit()
    assert len(sources_for(db, original.id)) == 1
