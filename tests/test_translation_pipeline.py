import asyncio
from contextlib import contextmanager
from types import SimpleNamespace
import threading
import pytest
from app import pipeline, translation_cache
from app.config import Settings


@contextmanager
def fake_session():
    yield object()


def stub_fetch(monkeypatch):
    async def collect(self, feeds, maximum):
        return SimpleNamespace(articles=[], feeds=[{'name': 'Valid feed'}], errors=[])
    monkeypatch.setattr(pipeline.Scraper, 'collect', collect)
    monkeypatch.setattr(pipeline, 'SessionLocal', fake_session)
    monkeypatch.setattr(pipeline, 'ingest_articles', lambda *args: [])


@pytest.mark.asyncio
async def test_enabled_hourly_translation_uses_worker_thread(monkeypatch):
    stub_fetch(monkeypatch)
    main_thread = threading.get_ident()
    calls = []
    def populate(limit, *, budget_seconds):
        calls.append((limit, budget_seconds, threading.get_ident()))
        return {'updated': 2, 'failed': [], 'deferred': 1}
    monkeypatch.setattr(translation_cache, 'populate_translations', populate)
    settings = Settings(_env_file=None, database_url='sqlite://', environment='development',
                        translation_enabled=True, translation_limit=8, translation_budget_seconds=12,
                        local_auto_process=False)
    result = await pipeline.fetch_once(settings, 1)
    assert result['translations'] == {'updated': 2, 'failed': [], 'deferred': 1}
    assert calls[0][:2] == (8, 12)
    assert calls[0][2] != main_thread
    assert result['created'] == 0


@pytest.mark.asyncio
async def test_disabled_hourly_translation_never_runs_model(monkeypatch):
    stub_fetch(monkeypatch)
    monkeypatch.setattr(translation_cache, 'populate_translations', lambda *args, **kwargs: pytest.fail('Translation is disabled'))
    settings = Settings(_env_file=None, database_url='sqlite://', environment='development',
                        translation_enabled=False, local_auto_process=False)
    result = await pipeline.fetch_once(settings, 1)
    assert 'translations' not in result


@pytest.mark.asyncio
async def test_translation_failure_is_safe_and_source_fetch_survives(monkeypatch):
    stub_fetch(monkeypatch)
    def fail(*args, **kwargs):
        raise RuntimeError('sensitive exception must not leak')
    monkeypatch.setattr(translation_cache, 'populate_translations', fail)
    settings = Settings(_env_file=None, database_url='sqlite://', environment='development',
                        translation_enabled=True, local_auto_process=False)
    result = await pipeline.fetch_once(settings, 1)
    assert result['feeds']
    assert result['translations']['updated'] == 0
    assert result['translations']['failed'] == [{'reason': 'Translation preparation unavailable'}]
    assert 'sensitive' not in repr(result)
