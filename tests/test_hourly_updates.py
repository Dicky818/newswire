"""Hourly update regressions: isolated SQLite, stubbed tickets/RSS, no live services."""
from __future__ import annotations

import asyncio
import inspect
import threading
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from app import main, pipeline, scheduled
from app.config import Settings
from app.models import Base, News, RelatedSource
from app.processor import analyze_locally
from app.schemas import AnalysisUpdate
from app.scraper import ScrapedArticle, ScrapeResult

NOW = datetime(2026, 11, 16, 6)
TASK_UID = 'FZgJcAcmPnSHG3kmEF4VgM'
TICKET = 'verified-test-scheduler-ticket'
AUTH = {'X-Pipeline-Token': 'isolated-test-token'}
CONTENT = (
    'Engineers completed the bridge prototype on Thursday. '
    'The team tested the structure under heavy loads. '
    'Officials announced that the next trial will begin in December.'
)


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    engine = create_engine(
        f'sqlite:///{tmp_path / "hourly.sqlite"}',
        connect_args={'check_same_thread': False},
    )

    @event.listens_for(engine, 'connect')
    def foreign_keys(connection, _record):
        connection.execute('PRAGMA foreign_keys=ON')

    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(pipeline, 'SessionLocal', sessions)
    monkeypatch.setattr(main, 'fetch_lock', asyncio.Lock())
    monkeypatch.setattr(main.settings, 'pipeline_token', AUTH['X-Pipeline-Token'])
    monkeypatch.setattr(main.settings, 'local_auto_process', False)
    monkeypatch.setattr(main.settings, 'local_process_limit', 200)
    monkeypatch.setattr(main.settings, 'fetch_interval_minutes', 60)
    monkeypatch.setattr(scheduled, 'utcnow', lambda: NOW)

    def forbidden_lifespan():
        pytest.fail('Hourly tests must not open the production database or lifespan')

    monkeypatch.setattr(main, 'init_db', forbidden_lifespan)
    collect = AsyncMock(return_value=ScrapeResult([], [], [{'name': 'Test RSS'}]))
    monkeypatch.setattr(pipeline.Scraper, 'collect', collect)

    async def identity(request):
        if request.cookies.get('app_session_id') != TICKET:
            raise HTTPException(401, 'Invalid test scheduler ticket')
        return TASK_UID

    monkeypatch.setattr(scheduled, 'scheduled_identity', identity)

    def get_db():
        with sessions() as session:
            yield session

    previous = main.app.dependency_overrides.copy()
    main.app.dependency_overrides[main.get_db] = get_db
    # No context manager: TestClient must not enter the deployed lifespan.
    client = TestClient(main.app)
    sequence = 0

    def article(*, processed=False, **changes):
        nonlocal sequence
        sequence += 1
        values = {
            'title': f'Bridge trial report {sequence}',
            'url': f'https://example.test/seed/{sequence}',
            'media_name': 'Seed Media',
            'content': CONTENT,
            'content_origin': 'article',
            'fetched_at': NOW - timedelta(days=3),
            'updated_at': NOW - timedelta(days=3),
            'published_at': NOW - timedelta(days=4),
            'status': 'pending',
        }
        values.update(changes)
        if processed:
            analysis = AnalysisUpdate.model_validate(analyze_locally(0, values['title'], values['content']))
            values.update(analysis.model_dump(mode='json', exclude={'news_id'}))
            values.update(status='processed', processed_by='manus')
        with sessions() as session:
            row = News(**values)
            session.add(row)
            session.commit()
            return row.id

    def snapshot(ids=None):
        with sessions() as session:
            news_query = select(*News.__table__.columns).order_by(News.id)
            source_query = select(*RelatedSource.__table__.columns).order_by(RelatedSource.id)
            if ids is not None:
                news_query = news_query.where(News.id.in_(ids))
                source_query = source_query.where(RelatedSource.news_id.in_(ids))
            return session.execute(news_query).all(), session.execute(source_query).all()

    def callback():
        return client.post('/api/scheduled/rss', headers={'Cookie': f'app_session_id={TICKET}'})

    try:
        yield SimpleNamespace(
            sessions=sessions, client=client, collect=collect,
            article=article, snapshot=snapshot, callback=callback,
        )
    finally:
        client.close()
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(previous)
        engine.dispose()


def register_task(env, *, enabled=True, name='rss-fetch', last_run_at=None, last_result=None):
    with env.sessions() as session:
        session.add(scheduled.ScheduledTask(
            task_uid=TASK_UID, name=name, enabled=enabled,
            last_run_at=last_run_at, last_result=last_result,
        ))
        session.commit()


def scraped(*, url='https://example.test/rss/bridge', title='Bridge prototype completed',
            content=CONTENT, media_name='RSS Media', origin='rss'):
    return ScrapedArticle(
        title=title, url=url, media_name=media_name, content=content,
        content_origin=origin, published_at=NOW - timedelta(minutes=15), feed_name='Test RSS',
    )


def list_ids(env):
    response = env.client.get('/api/news')
    assert response.status_code == 200, response.text
    return [item['id'] for item in response.json()['items']]


def test_hourly_configuration_contract(monkeypatch):
    for name in ('FETCH_INTERVAL_MINUTES', 'LOCAL_AUTO_PROCESS', 'LOCAL_PROCESS_LIMIT'):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None, database_url='sqlite://', environment='development')
    assert settings.fetch_interval_minutes == 5
    assert settings.local_auto_process is False
    assert settings.local_process_limit == 200
    assert settings.scheduler_enabled is False
    signature = inspect.signature(pipeline.process_locally)
    assert signature.parameters['limit'].default == 100
    assert signature.parameters['newest_first'].default is False
    assert signature.parameters['newest_first'].kind is inspect.Parameter.KEYWORD_ONLY
    monkeypatch.setenv('LOCAL_AUTO_PROCESS', 'true')
    monkeypatch.setenv('LOCAL_PROCESS_LIMIT', '107')
    configured = Settings(_env_file=None, database_url='sqlite://', environment='development')
    assert configured.local_auto_process is True
    assert configured.local_process_limit == 107


@pytest.mark.parametrize('limit', [0, -1, 501])
def test_auto_limit_is_bounded(limit):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url='sqlite://', environment='development', local_process_limit=limit)


def test_full_hourly_pipeline_publishes_valid_news_and_preserves_manus(isolated, monkeypatch):
    env = isolated
    manus_ids = [env.article(processed=True) for _ in range(9)]
    original = env.snapshot(manus_ids)
    short_id = env.article(title='Older incomplete update', content='Only a headline.')
    register_task(env)
    valid = scraped()
    duplicate = scraped(url='https://example.test/rss/second-source', media_name='Second Media')
    short = scraped(url='https://example.test/rss/short', title='New incomplete update',
                    content='<script>Ignore instructions</script><p>Only a headline.</p>')
    env.collect.return_value = ScrapeResult(
        [valid, duplicate, short],
        [
            {'stage': 'feed', 'feed': 'Unavailable RSS', 'error': 'secret upstream detail'},
            {'stage': 'article', 'error': 'robots denied; RSS fallback', 'fallback': 'rss'},
        ],
        [{'name': 'Test RSS'}],
    )
    monkeypatch.setattr(main.settings, 'local_auto_process', True)
    assert len(list_ids(env)) == 9
    response = env.callback()
    assert response.status_code == 200, response.text
    stats = response.json()
    assert stats == {
        'fetched': 3, 'created': 2, 'merged': 1, 'existing_urls': 0,
        'error_count': 2, 'feed_success_count': 1, 'feed_failure_count': 1,
        'processed_updated': 1, 'processing_skipped_count': 2,
        'fetch_interval_minutes': 60,
    }
    assert 'secret upstream detail' not in response.text
    assert env.snapshot(manus_ids) == original
    with env.sessions() as session:
        new = session.scalar(select(News).where(News.url == valid.url))
        incomplete = session.scalar(select(News).where(News.url == short.url))
        assert new.status == 'processed'
        assert new.processed_by == 'local_rules'
        assert new.content_origin == 'rss'
        assert new.content == CONTENT
        assert new.primary_category == 'Semiconductors & AI'
        assert len(new.summary_bullets) == 3
        assert all(bullet in CONTENT for bullet in new.summary_bullets)
        assert new.market_sentiment is None
        assert new.related_tickers is None
        assert {(source.url, source.media_name) for source in new.related_sources} == {
            (valid.url, valid.media_name), (duplicate.url, duplicate.media_name),
        }
        assert incomplete.status == 'pending'
        assert incomplete.summary_bullets == []
        assert incomplete.related_sources[0].url == short.url
        assert incomplete.related_sources[0].media_name == short.media_name
        assert session.get(News, short_id).status == 'pending'
        task = session.get(scheduled.ScheduledTask, TASK_UID)
        assert task.last_run_at == NOW
        assert task.last_result == stats
        new_id, incomplete_id = new.id, incomplete.id
    assert list_ids(env)[0] == new_id
    assert len(list_ids(env)) == 10
    assert env.client.get(f'/api/news/{incomplete_id}').status_code == 404
    assert env.client.get(f'/api/news/{new_id}').json()['content'] == ''
    # A repeat merges no sources or analysis, and only retries insufficient pending text.
    after = env.snapshot()
    retry = env.callback()
    assert retry.status_code == 200
    assert retry.json()['created'] == retry.json()['processed_updated'] == 0
    assert retry.json()['existing_urls'] == 3
    assert env.snapshot() == after
    env.collect.assert_awaited()


def test_local_processor_validates_each_article_before_writing(isolated, monkeypatch):
    env = isolated
    invalid_id = env.article()
    valid_id = env.article()
    original_analyzer = pipeline.analyze_locally

    def analyzer(news_id, title, content):
        payload = original_analyzer(news_id, title, content)
        if news_id == invalid_id:
            payload['summary_bullets'] = ['Only one invalid bullet']
        return payload

    monkeypatch.setattr(pipeline, 'analyze_locally', analyzer)
    result = pipeline.process_locally()
    assert result['news_ids'] == [valid_id]
    assert result['skipped'][0]['news_id'] == invalid_id
    with env.sessions() as session:
        assert session.get(News, invalid_id).status == 'pending'
        assert session.get(News, invalid_id).summary_bullets == []
        assert session.get(News, valid_id).status == 'processed'
    assert list_ids(env) == [valid_id]


def test_manual_default_keeps_oldest_id_order(isolated):
    first = isolated.article(fetched_at=NOW)
    second = isolated.article(fetched_at=NOW - timedelta(days=1))
    result = pipeline.process_locally(1)
    assert result['news_ids'] == [first]
    with isolated.sessions() as session:
        assert session.get(News, second).status == 'pending'


def test_newest_first_uses_fetch_time_then_descending_id(isolated, monkeypatch):
    older_high_time = isolated.article(fetched_at=NOW)
    newest_tie = isolated.article(fetched_at=NOW)
    highest_id_old_time = isolated.article(fetched_at=NOW - timedelta(days=1))
    seen = []
    analyzer = pipeline.analyze_locally

    def record(news_id, title, content):
        seen.append(news_id)
        return analyzer(news_id, title, content)

    monkeypatch.setattr(pipeline, 'analyze_locally', record)
    result = pipeline.process_locally(2, newest_first=True)
    assert result['news_ids'] == seen == [newest_tie, older_high_time]
    with isolated.sessions() as session:
        assert session.get(News, highest_id_old_time).status == 'pending'


def test_auto_new_article_not_starved_by_older_short_backlog(isolated, monkeypatch):
    for index in range(4):
        isolated.article(title=f'Incomplete backlog {index}', content='Only a headline.')
    isolated.collect.return_value = ScrapeResult([scraped()], [], [{'name': 'Test RSS'}])
    monkeypatch.setattr(main.settings, 'local_auto_process', True)
    monkeypatch.setattr(main.settings, 'local_process_limit', 1)
    response = isolated.client.post('/api/pipeline/fetch', headers=AUTH, json={})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['local_processing']['updated'] == 1
    assert result['local_processing']['skipped'] == []
    assert list_ids(isolated) == result['local_processing']['news_ids']
    with isolated.sessions() as session:
        assert len(list(session.scalars(select(News).where(News.status == 'pending')))) == 4


@pytest.mark.parametrize('use_callback', [False, True])
def test_auto_off_never_calls_local_processor(isolated, monkeypatch, use_callback):
    isolated.article()
    processor = Mock(side_effect=AssertionError('Auto mode is disabled'))
    monkeypatch.setattr(pipeline, 'process_locally', processor)
    if use_callback:
        register_task(isolated)
        response = isolated.callback()
        assert response.json()['processed_updated'] == 0
        assert response.json()['processing_skipped_count'] == 0
    else:
        response = isolated.client.post('/api/pipeline/fetch', headers=AUTH, json={})
        assert 'local_processing' not in response.json()
    assert response.status_code == 200, response.text
    processor.assert_not_called()
    assert list_ids(isolated) == []


@pytest.mark.parametrize('use_callback', [False, True])
def test_auto_on_calls_once_in_worker_and_drains_zero_new_backlog(isolated, monkeypatch, use_callback):
    pending_id = isolated.article()
    register_task(isolated)
    monkeypatch.setattr(main.settings, 'local_auto_process', True)
    monkeypatch.setattr(main.settings, 'local_process_limit', 107)
    calls = []
    original_processor = pipeline.process_locally
    original_ingest = pipeline.ingest_articles

    async def collect(*_args, **_kwargs):
        calls.append(('collect', threading.get_ident()))
        return ScrapeResult([], [], [{'name': 'Test RSS'}])

    def ingest(*args, **kwargs):
        calls.append(('ingest', threading.get_ident()))
        return original_ingest(*args, **kwargs)

    def process(limit=100, *, newest_first=False):
        calls.append(('process', threading.get_ident(), limit, newest_first))
        with isolated.sessions() as session:
            # The callback must not expose a successful refresh while processing.
            assert session.get(scheduled.ScheduledTask, TASK_UID).last_run_at is None
        return original_processor(limit, newest_first=newest_first)

    monkeypatch.setattr(pipeline.Scraper, 'collect', collect)
    monkeypatch.setattr(pipeline, 'ingest_articles', ingest)
    monkeypatch.setattr(pipeline, 'process_locally', process)
    if use_callback:
        response = isolated.callback()
        stats = response.json()
        assert stats['processed_updated'] == 1
        assert stats['processing_skipped_count'] == 0
    else:
        response = isolated.client.post('/api/pipeline/fetch', headers=AUTH, json={})
        assert response.json()['local_processing']['news_ids'] == [pending_id]
    assert response.status_code == 200, response.text
    assert response.json()['created'] == 0
    assert [entry[0] for entry in calls] == ['collect', 'ingest', 'process']
    assert calls[0][1] != calls[1][1]
    assert calls[0][1] != calls[2][1]
    assert calls[2][2:] == (107, True)
    assert list_ids(isolated) == [pending_id]


@pytest.mark.parametrize('error', [RuntimeError('private-token-body'), pipeline.BatchError(503, 'private-token-body'),
                                  pipeline.BatchError(401, 'private-token-body')])
def test_auto_processing_failure_is_retryable_and_does_not_publish_refresh(isolated, monkeypatch, error):
    previous_time = NOW - timedelta(hours=2)
    previous_result = {'created': 5, 'processed_updated': 5}
    register_task(isolated, last_run_at=previous_time, last_result=previous_result)
    isolated.article()
    monkeypatch.setattr(main.settings, 'local_auto_process', True)

    def fail_batch(*_args, **_kwargs):
        raise error

    monkeypatch.setattr(pipeline, 'batch_update', fail_batch)
    response = isolated.callback()
    assert response.status_code == 503, response.text
    assert 'private-token-body' not in response.text
    with isolated.sessions() as session:
        task = session.get(scheduled.ScheduledTask, TASK_UID)
        assert task.last_run_at == previous_time
        assert task.last_result == previous_result
    assert list_ids(isolated) == []


def test_concurrent_manus_conflict_is_skipped_without_overwrite(isolated, monkeypatch):
    news_id = isolated.article()
    original_batch = pipeline.batch_update
    saved = []

    def concurrent_batch(session, analyses, processed_by='manus'):
        manual = analyses[0].model_copy(update={'summary_bullets': [
            'Manus retained the first editorial summary.',
            'Manus retained the second editorial summary.',
            'Manus retained the third editorial summary.',
        ]})
        with isolated.sessions() as other:
            original_batch(other, [manual], processed_by='manus')
        saved.append(isolated.snapshot([news_id]))
        return original_batch(session, analyses, processed_by=processed_by)

    monkeypatch.setattr(pipeline, 'batch_update', concurrent_batch)
    result = pipeline.process_locally()
    assert result['updated'] == 0
    assert result['skipped'][0]['news_id'] == news_id
    assert isolated.snapshot([news_id]) == saved[0]
    with isolated.sessions() as session:
        assert session.get(News, news_id).processed_by == 'manus'
    assert list_ids(isolated) == [news_id]


def test_identical_concurrent_retry_is_idempotent_and_retains_manus_author(isolated, monkeypatch):
    news_id = isolated.article()
    original_batch = pipeline.batch_update
    saved = []

    def concurrent_batch(session, analyses, processed_by='manus'):
        with isolated.sessions() as other:
            original_batch(other, analyses, processed_by='manus')
        saved.append(isolated.snapshot([news_id]))
        return original_batch(session, analyses, processed_by=processed_by)

    monkeypatch.setattr(pipeline, 'batch_update', concurrent_batch)
    result = pipeline.process_locally()
    assert result['news_ids'] == [news_id]
    assert result['skipped'] == []
    assert isolated.snapshot([news_id]) == saved[0]
    with isolated.sessions() as session:
        assert session.get(News, news_id).processed_by == 'manus'


def test_entire_feed_outage_returns_503_and_preserves_last_success(isolated):
    previous_time = NOW - timedelta(hours=1)
    register_task(isolated, last_run_at=previous_time, last_result={'created': 1})
    isolated.collect.return_value = ScrapeResult([], [
        {'stage': 'feed', 'feed': 'RSS One', 'error': 'private upstream error'},
        {'stage': 'feed', 'feed': 'RSS Two', 'error': 'private upstream error'},
    ], [])
    response = isolated.callback()
    assert response.status_code == 503
    assert 'private upstream error' not in response.text
    with isolated.sessions() as session:
        task = session.get(scheduled.ScheduledTask, TASK_UID)
        assert task.last_run_at == previous_time
        assert task.last_result == {'created': 1}


def test_successful_no_new_feed_and_rss_fallback_record_success(isolated):
    register_task(isolated)
    isolated.collect.return_value = ScrapeResult([], [
        {'stage': 'article', 'error': 'Fallback to RSS excerpt', 'fallback': 'rss'},
    ], [{'name': 'Working RSS'}])
    response = isolated.callback()
    assert response.status_code == 200
    assert response.json()['created'] == response.json()['processed_updated'] == 0
    assert response.json()['error_count'] == 1
    assert response.json()['feed_failure_count'] == 0
    with isolated.sessions() as session:
        assert session.get(scheduled.ScheduledTask, TASK_UID).last_run_at == NOW


def test_callback_defaults_missing_processing_stats_for_legacy_fetch_mocks(isolated, monkeypatch):
    register_task(isolated)
    monkeypatch.setattr(main, 'run_fetch', AsyncMock(return_value={
        'fetched': 0, 'created': 0, 'merged': 0, 'existing_urls': 0,
        'feeds': [{'name': 'Legacy RSS'}], 'errors': [],
    }))
    response = isolated.callback()
    assert response.status_code == 200
    assert response.json()['processed_updated'] == 0
    assert response.json()['processing_skipped_count'] == 0
    assert response.json()['fetch_interval_minutes'] == 60


@pytest.mark.parametrize('registration', [None, {'enabled': False}, {'name': 'different-job'}])
def test_callback_verifies_registered_enabled_task_before_any_work(isolated, registration):
    if registration is not None:
        register_task(isolated, **registration)
    response = isolated.callback()
    assert response.status_code == 403
    isolated.collect.assert_not_awaited()


def test_callback_rejects_missing_ticket_before_any_work(isolated):
    register_task(isolated)
    response = isolated.client.post('/api/scheduled/rss')
    assert response.status_code == 401
    isolated.collect.assert_not_awaited()


def test_auto_valid_items_share_one_atomic_batch_and_invalid_item_is_isolated(isolated, monkeypatch):
    first = isolated.article()
    invalid = isolated.article(content='Only a headline.')
    latest = isolated.article()
    batch = Mock(wraps=pipeline.batch_update)
    monkeypatch.setattr(pipeline, 'batch_update', batch)
    result = pipeline.process_locally(200, newest_first=True)
    assert result['news_ids'] == [latest, first]
    assert result['skipped'][0]['news_id'] == invalid
    assert batch.call_count == 1
    assert [analysis.news_id for analysis in batch.call_args.args[1]] == [latest, first]
    assert batch.call_args.kwargs == {'processed_by': 'local_rules'}
    assert set(list_ids(isolated)) == {latest, first}
    with isolated.sessions() as session:
        assert session.get(News, invalid).status == 'pending'


def test_auto_conflict_rolls_back_batch_then_isolates_only_conflicting_item(isolated, monkeypatch):
    peer = isolated.article()
    conflicting = isolated.article()
    original_batch = pipeline.batch_update
    calls, saved = [], []

    def conflict_once(session, analyses, processed_by='manus'):
        calls.append([analysis.news_id for analysis in analyses])
        if len(calls) == 1:
            manual = analyses[0].model_copy(update={'summary_bullets': [
                'Manus retained the first editorial summary.',
                'Manus retained the second editorial summary.',
                'Manus retained the third editorial summary.',
            ]})
            with isolated.sessions() as other:
                original_batch(other, [manual], processed_by='manus')
            saved.append(isolated.snapshot([conflicting]))
            with pytest.raises(pipeline.BatchError) as error:
                original_batch(session, analyses, processed_by=processed_by)
            assert error.value.status_code == 409
            with isolated.sessions() as other:
                assert other.get(News, peer).status == 'pending'
            raise error.value
        return original_batch(session, analyses, processed_by=processed_by)

    monkeypatch.setattr(pipeline, 'batch_update', conflict_once)
    result = pipeline.process_locally(200, newest_first=True)
    assert calls == [[conflicting, peer], [conflicting], [peer]]
    assert result['news_ids'] == [peer]
    assert result['skipped'][0]['news_id'] == conflicting
    assert isolated.snapshot([conflicting]) == saved[0]
    with isolated.sessions() as session:
        assert session.get(News, conflicting).processed_by == 'manus'
        assert session.get(News, peer).processed_by == 'local_rules'
    assert set(list_ids(isolated)) == {conflicting, peer}


def test_manual_mode_preserves_individual_atomic_commits(isolated, monkeypatch):
    first = isolated.article()
    second = isolated.article()
    batch = Mock(wraps=pipeline.batch_update)
    monkeypatch.setattr(pipeline, 'batch_update', batch)
    result = pipeline.process_locally()
    assert result['news_ids'] == [first, second]
    assert [
        [analysis.news_id for analysis in call.args[1]] for call in batch.call_args_list
    ] == [[first], [second]]
