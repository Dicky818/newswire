"""Offline translation contracts; never access the injected database or models."""
from contextlib import contextmanager
from datetime import datetime
import json
import sys
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, event, insert, select, update
from sqlalchemy.orm import Session, sessionmaker

from app import translation_cache as cache
from app.models import ArticleTranslation, Base, News, RelatedSource
from app.schemas import NewsOut
from scripts import translate_news


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    engine = create_engine('sqlite:///' + str(tmp_path / 'translations.sqlite'))
    @event.listens_for(engine, 'connect')
    def foreign_keys(connection, record):
        connection.execute('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(cache, 'SessionLocal', factory)
    yield engine, factory
    engine.dispose()


def seed(factory, news_id=1, title='Original title', bullets=None, status='processed', fetched_at=None):
    with factory() as db:
        db.add(News(id=news_id, title=title, summary_bullets=bullets or ['First point', 'Second point', 'Third point'],
                    url=f'https://example.test/{news_id}', media_name='Test', content='Original article content',
                    status=status, primary_category='Semiconductors & AI' if status == 'processed' else None,
                    importance_level='P2' if status == 'processed' else None,
                    fetched_at=fetched_at or datetime(2026, 1, news_id if news_id <= 28 else 1),
                    updated_at=datetime(2026, 1, 1)))
        db.commit()


class Translator:
    version = cache.VERSION
    def __init__(self):
        self.calls = []
    def translate_many(self, texts, target_lang):
        self.calls.append((list(texts), target_lang))
        if target_lang == 'en':
            return [text if not cache._CHINESE.search(text) else 'English translation' for text in texts]
        return [text if not cache._ENGLISH.search(text) else '繁體中文翻譯' for text in texts]


def pairs(factory):
    with factory() as db:
        return {row.lang: row for row in db.scalars(select(ArticleTranslation).where(ArticleTranslation.news_id == 1))}


def snapshot(factory):
    with factory() as db:
        return ([tuple(row) for row in db.execute(select(*News.__table__.columns).order_by(News.id))],
                [tuple(row) for row in db.execute(select(*RelatedSource.__table__.columns).order_by(RelatedSource.id))])


def test_hash_depends_only_on_exact_title_and_ordered_three_bullets():
    bullets = ['第一點', '第二點', '第三點']
    original = cache.source_hash('中文標題', bullets)
    assert len(original) == 64
    assert cache.source_hash('中文標題', list(bullets)) == original
    assert cache.source_hash('另一標題', bullets) != original
    assert cache.source_hash('中文標題', bullets[::-1]) != original
    assert cache.source_hash('中文標題 ', bullets) != original


@pytest.mark.parametrize('title,bullets', [('', ['1', '2', '3']), ('T', []), ('T', ['1', '2']),
    ('T', ['1', '2', '3', '4']), ('T', ['1', None, '3']), ('T', ['1', ' ', '3']), ('T', ('1', '2', '3'))])
def test_source_hash_rejects_invalid_source(title, bullets):
    with pytest.raises(ValueError):
        cache.source_hash(title, bullets)


@pytest.mark.parametrize('title,bullets,native_lang', [
    ('English original', ['English first', 'English second', 'English third'], 'en'),
    ('繁體標題', ['第一點', '第二點', '第三點'], 'zh-Hant'),
])
def test_both_languages_native_copy_flags_and_preserved_originals(isolated, title, bullets, native_lang):
    _, factory = isolated
    seed(factory, title=title, bullets=bullets)
    before = snapshot(factory)
    engine = Translator()
    result = cache.populate_translations(translator=engine)
    assert result == {'updated': 1, 'cached': 0, 'failed': [], 'deferred': 0}
    rows = pairs(factory)
    assert set(rows) == {'en', 'zh-Hant'}
    assert rows[native_lang].title == title and rows[native_lang].summary_bullets == bullets
    assert rows[native_lang].is_machine is False
    assert rows['en' if native_lang == 'zh-Hant' else 'zh-Hant'].is_machine is True
    assert rows['en'].translated_at == rows['zh-Hant'].translated_at
    assert rows['en'].translated_at.tzinfo is None
    assert engine.calls == [([title, *bullets], 'zh-Hant'), ([title, *bullets], 'en')]
    assert snapshot(factory) == before


def test_mixed_source_marks_entire_item_if_any_field_needs_translation(isolated):
    _, factory = isolated
    seed(factory, title='中文', bullets=['中文摘要', 'English bullet', '中文'])
    cache.populate_translations(translator=Translator())
    assert all(row.is_machine for row in pairs(factory).values())


def test_repeat_cache_hit_never_instantiates_engine_or_changes_timestamps(isolated, monkeypatch):
    _, factory = isolated
    seed(factory)
    cache.populate_translations(translator=Translator())
    before = {lang: row.translated_at for lang, row in pairs(factory).items()}
    def forbidden():
        pytest.fail('A fresh cache must not instantiate an offline engine')
    monkeypatch.setitem(sys.modules, 'app.offline_translation', SimpleNamespace(OfflineTranslator=forbidden))
    assert cache.populate_translations() == {'updated': 0, 'cached': 1, 'failed': [], 'deferred': 0}
    assert before == {lang: row.translated_at for lang, row in pairs(factory).items()}


def test_empty_or_only_pending_scan_never_instantiates_engine(isolated, monkeypatch):
    _, factory = isolated
    def forbidden():
        pytest.fail('No valid work must not load the engine')
    monkeypatch.setitem(sys.modules, 'app.offline_translation', SimpleNamespace(OfflineTranslator=forbidden))
    assert cache.populate_translations()['updated'] == 0
    seed(factory, status='pending')
    assert cache.populate_translations()['updated'] == 0
    assert pairs(factory) == {}


def test_default_engine_constructed_once_with_no_arguments(isolated, monkeypatch):
    _, factory = isolated
    seed(factory)
    seed(factory, 2)
    created = []
    def constructor():
        created.append(Translator())
        return created[-1]
    monkeypatch.setitem(sys.modules, 'app.offline_translation', SimpleNamespace(OfflineTranslator=constructor))
    assert cache.populate_translations()['updated'] == 2
    assert len(created) == 1 and len(created[0].calls) == 4


def test_timestamp_changes_keep_hash_but_changed_source_invalidates(isolated):
    _, factory = isolated
    seed(factory)
    cache.populate_translations(translator=Translator())
    with factory() as db:
        article = db.get(News, 1)
        original_hash = cache.source_hash(article.title, article.summary_bullets)
        article.updated_at = datetime(2026, 3, 1)
        db.commit()
        assert cache.source_hash(article.title, article.summary_bullets) == original_hash
        assert cache.load_translations(db, [article], 'en')
        article.summary_bullets = ['New first', 'Second point', 'Third point']
        db.commit()
        assert cache.load_translations(db, [article], 'en') == {}
    translator = Translator()
    assert cache.populate_translations(translator=translator)['updated'] == 1
    assert len(translator.calls) == 2
    assert all(row.source_hash != original_hash for row in pairs(factory).values())


def test_get_is_bulk_read_only_supports_schema_and_does_not_autoflush(isolated):
    engine, factory = isolated
    seed(factory)
    seed(factory, 2)
    cache.populate_translations(translator=Translator())
    with factory() as db:
        articles = list(db.scalars(select(News).order_by(News.id)))
        items = [NewsOut.model_validate(article) for article in articles]
        # This pending dirty value must not be flushed by GET.
        articles[0].media_name = 'Uncommitted caller edit'
        statements = []
        def capture(conn, cursor, statement, params, context, many):
            statements.append(statement)
        event.listen(engine, 'before_cursor_execute', capture)
        try:
            translations = cache.load_translations(db, items, 'zh-Hant')
        finally:
            event.remove(engine, 'before_cursor_execute', capture)
        assert set(translations) == {1, 2}
        assert len(statements) == 1 and statements[0].lstrip().upper().startswith('SELECT')
        assert 'LIMIT' in statements[0] and 'article_translations' in statements[0]
        assert 'news.content' not in statements[0] and 'translated_at' not in statements[0]
        assert set(translations[1]) == {'title', 'summary_bullets', 'translation_is_machine'}
        assert articles[0] in db.dirty
        db.rollback()
    with factory() as db:
        assert db.get(News, 1).media_name == 'Test'


@pytest.mark.parametrize('lang', ['fr', '', 'zh', 'EN'])
def test_unsupported_language_is_read_only_miss(isolated, lang):
    engine, factory = isolated
    with factory() as db:
        assert cache.load_translations(db, [SimpleNamespace(id=1, title='T', summary_bullets=['1','2','3'])], lang) == {}
        assert not db.in_transaction()


@pytest.mark.parametrize('changes', [
    {'engine_version': 'old-version'}, {'source_hash': '0' * 64}, {'title': ' '},
    {'summary_bullets': ['one', 'two']}, {'summary_bullets': ['one', None, 'three']},
    {'summary_bullets': {'not': 'a list'}}, {'summary_bullets': ['one', '', 'three']},
    {'summary_bullets': json.dumps(['one', 'two', 'three'])},
])
def test_get_defensively_rejects_corrupt_or_outdated_rows(isolated, changes):
    _, factory = isolated
    seed(factory)
    cache.populate_translations(translator=Translator())
    with factory() as db:
        db.execute(update(ArticleTranslation).where(ArticleTranslation.lang == 'en').values(**changes))
        db.commit()
        assert cache.load_translations(db, [db.get(News, 1)], 'en') == {}
    translator = Translator()
    assert cache.populate_translations(translator=translator)['updated'] == 1
    # An unaffected fresh pair must never be inferred again.
    assert [lang for _, lang in translator.calls] == ['en']


def test_read_helper_empty_or_bad_articles_has_no_query(isolated):
    _, factory = isolated
    with factory() as db:
        assert cache.load_translations(db, [], 'en') == {}
        assert cache.load_translations(db, [SimpleNamespace(id=1, title='T', summary_bullets=[])], 'en') == {}
        assert not db.in_transaction()


@pytest.mark.parametrize('bad_output', [[], ['1','2','3'], ['1','2','3','4','5'],
    ['1','2','3',' '], ['1',None,'3','4'], ('1','2','3','4')])
def test_bad_second_language_is_atomic_and_other_articles_continue(isolated, bad_output):
    _, factory = isolated
    seed(factory)
    seed(factory, 2, title='Bad output article')
    class Broken(Translator):
        def translate_many(self, texts, target_lang):
            if texts[0] == 'Bad output article' and target_lang == 'en':
                return bad_output
            return super().translate_many(texts, target_lang)
    result = cache.populate_translations(translator=Broken())
    assert result['updated'] == 1
    assert result['failed'] == [{'news_id': 2, 'reason': 'invalid_translation_output'}]
    with factory() as db:
        assert list(db.scalars(select(ArticleTranslation.news_id).where(ArticleTranslation.news_id == 2))) == []
    assert set(pairs(factory)) == {'en', 'zh-Hant'}


def test_transient_error_is_sanitized_isolated_and_retryable(isolated):
    _, factory = isolated
    seed(factory)
    seed(factory, 2, title='Bad article')
    class Broken(Translator):
        def translate_many(self, texts, target_lang):
            if texts[0] == 'Bad article':
                raise RuntimeError('mysql://user:secret-password@host private-original-text')
            return super().translate_many(texts, target_lang)
    result = cache.populate_translations(translator=Broken())
    assert result['updated'] == 1
    assert result['failed'] == [{'news_id': 2, 'reason': 'translation_failed'}]
    assert 'secret' not in json.dumps(result) and 'private-original' not in json.dumps(result)
    assert cache.populate_translations(translator=Translator())['updated'] == 1


def test_invalid_source_and_wrong_engine_version_never_write(isolated):
    _, factory = isolated
    seed(factory)
    with factory() as db:
        db.execute(update(News).values(summary_bullets=['only one']))
        db.commit()
    engine = Translator()
    assert cache.populate_translations(translator=engine)['failed'] == [{'news_id': 1, 'reason': 'invalid_source'}]
    assert engine.calls == [] and pairs(factory) == {}
    with factory() as db:
        db.execute(update(News).values(summary_bullets=['1','2','3']))
        db.commit()
    engine.version = 'wrong'
    assert cache.populate_translations(translator=engine)['failed'] == [{'news_id': 1, 'reason': 'engine_version_mismatch'}]
    assert pairs(factory) == {}


def test_translation_has_no_open_db_session_or_transaction(isolated, monkeypatch):
    engine, factory = isolated
    seed(factory)
    active = []
    class TrackedSession(Session):
        def __enter__(self):
            active.append(self)
            return super().__enter__()
        def __exit__(self, *args):
            try:
                return super().__exit__(*args)
            finally:
                active.remove(self)
    monkeypatch.setattr(cache, 'SessionLocal', sessionmaker(bind=engine, class_=TrackedSession))
    class Checked(Translator):
        def translate_many(self, texts, target_lang):
            assert active == []
            assert engine.pool.checkedout() == 0
            return super().translate_many(texts, target_lang)
    assert cache.populate_translations(translator=Checked())['updated'] == 1
    assert active == []


def test_concurrent_source_change_is_revalidated_and_never_overwritten(isolated):
    _, factory = isolated
    seed(factory)
    class Changed(Translator):
        def translate_many(self, texts, target_lang):
            if not self.calls:
                with factory() as db:
                    db.execute(update(News).where(News.id == 1).values(title='Concurrent new source'))
                    db.commit()
            return super().translate_many(texts, target_lang)
    result = cache.populate_translations(translator=Changed())
    assert result['failed'] == [{'news_id': 1, 'reason': 'source_changed'}]
    assert result['updated'] == 0 and pairs(factory) == {}
    with factory() as db:
        assert db.get(News, 1).title == 'Concurrent new source'


def test_source_becoming_pending_during_translation_never_gets_cache(isolated):
    _, factory = isolated
    seed(factory)
    class Changed(Translator):
        def translate_many(self, texts, target_lang):
            with factory() as db:
                db.execute(update(News).values(status='pending'))
                db.commit()
            return super().translate_many(texts, target_lang)
    assert cache.populate_translations(translator=Changed())['failed'] == [{'news_id': 1, 'reason': 'source_changed'}]
    assert pairs(factory) == {}


def test_transaction_failure_rolls_back_both_language_rows(isolated):
    _, factory = isolated
    seed(factory)
    def fail_second(mapper, connection, target):
        if target.lang == 'en':
            raise RuntimeError('password-secret insertion failed')
    event.listen(ArticleTranslation, 'after_insert', fail_second)
    try:
        result = cache.populate_translations(translator=Translator())
    finally:
        event.remove(ArticleTranslation, 'after_insert', fail_second)
    assert result['failed'] == [{'news_id': 1, 'reason': 'cache_write_failed'}]
    assert result['updated'] == 0 and pairs(factory) == {}
    assert cache.populate_translations(translator=Translator())['updated'] == 1


def test_failed_second_update_preserves_previous_complete_cache(isolated):
    _, factory = isolated
    seed(factory)
    cache.populate_translations(translator=Translator())
    before = {lang: (row.source_hash, row.translated_at) for lang, row in pairs(factory).items()}
    with factory() as db:
        db.execute(update(News).values(title='Changed title'))
        db.commit()
    def fail_second(mapper, connection, target):
        if target.lang == 'en':
            raise RuntimeError('secret update failure')
    event.listen(ArticleTranslation, 'after_update', fail_second)
    try:
        assert cache.populate_translations(translator=Translator())['updated'] == 0
    finally:
        event.remove(ArticleTranslation, 'after_update', fail_second)
    assert before == {lang: (row.source_hash, row.translated_at) for lang, row in pairs(factory).items()}
    with factory() as db:
        assert cache.load_translations(db, [db.get(News, 1)], 'en') == {}


def test_existing_parallel_writer_cache_is_not_overwritten(isolated):
    _, factory = isolated
    seed(factory)
    class Parallel(Translator):
        def translate_many(self, texts, target_lang):
            if not self.calls:
                assert cache.populate_translations(translator=Translator())['updated'] == 1
            return super().translate_many(texts, target_lang)
    assert cache.populate_translations(translator=Parallel()) == {'updated': 0, 'cached': 1, 'failed': [], 'deferred': 0}


def test_shared_process_and_database_write_locks_are_used(isolated, monkeypatch):
    from app import deduplicator
    _, factory = isolated
    seed(factory)
    calls = []
    @contextmanager
    def process_lock():
        calls.append('process-enter')
        yield
        calls.append('process-exit')
    @contextmanager
    def database_lock(db):
        assert not db.new and not db.dirty and not db.in_transaction()
        calls.append('db-enter')
        yield
        calls.append('db-exit')
    monkeypatch.setattr(deduplicator, 'WRITE_LOCK', process_lock())
    monkeypatch.setattr(cache, 'write_lock', database_lock)
    assert cache.populate_translations(translator=Translator())['updated'] == 1
    assert calls == ['process-enter','db-enter','db-exit','process-exit']


def test_limit_selects_missing_not_cached_newest_and_after_id(isolated):
    _, factory = isolated
    seed(factory)
    seed(factory, 2)
    seed(factory, 3)
    translator = Translator()
    assert cache.populate_translations(1, translator=translator) == {'updated': 1, 'cached': 0, 'failed': [], 'deferred': 2}
    with factory() as db:
        assert set(db.scalars(select(ArticleTranslation.news_id))) == {3}
    assert cache.populate_translations(1, translator=translator, after_id=1) == {'updated': 1, 'cached': 1, 'failed': [], 'deferred': 0}
    assert cache.populate_translations(1, translator=translator)['updated'] == 1


def test_budget_is_checked_between_articles_and_zero_means_unlimited(isolated, monkeypatch):
    _, factory = isolated
    seed(factory)
    seed(factory, 2)
    ticks = iter([0, 0, 2])
    monkeypatch.setattr(cache.time, 'monotonic', lambda: next(ticks))
    assert cache.populate_translations(translator=Translator(), budget_seconds=1) == {'updated': 1, 'cached': 0, 'failed': [], 'deferred': 1}
    # A zero deadline must not even read the clock.
    monkeypatch.setattr(cache.time, 'monotonic', lambda: pytest.fail('Zero budget is unlimited'))
    assert cache.populate_translations(translator=Translator(), budget_seconds=0)['updated'] == 1


def test_scan_is_bounded_to_500_source_articles(isolated):
    _, factory = isolated
    with factory() as db:
        db.execute(insert(News), [dict(id=i, title='T', summary_bullets=['1','2','3'],
            url=f'https://example.test/{i}', media_name='T', content='C', status='processed',
            primary_category='Semiconductors & AI', importance_level='P2', fetched_at=datetime(2026,1,1))
            for i in range(1, 506)])
        db.commit()
    assert cache.populate_translations(1, translator=Translator())['deferred'] == 499
    with factory() as db:
        assert set(db.scalars(select(ArticleTranslation.news_id))) == {505}


@pytest.mark.parametrize('options', [{'limit': 0}, {'limit': 501}, {'limit': True}, {'limit': 1.5},
    {'after_id': -1}, {'after_id': True}, {'budget_seconds': -1}, {'budget_seconds': float('nan')},
    {'budget_seconds': float('inf')}, {'budget_seconds': True}])
def test_invalid_worker_limits_rejected_without_db(options, monkeypatch):
    monkeypatch.setattr(cache, 'SessionLocal', lambda: pytest.fail('Invalid inputs touched DB'))
    with pytest.raises(ValueError):
        cache.populate_translations(**options)


def test_cli_arguments_and_summary_only(monkeypatch, capsys):
    calls = []
    def worker(limit, **options):
        calls.append((limit, options))
        return {'updated': 3, 'failed': [], 'deferred': 0}
    monkeypatch.setattr(translate_news, 'populate_translations', worker)
    assert translate_news.main(['--limit', '500', '--after-id', '8', '--budget-seconds', '0']) == 0
    assert calls == [(500, {'after_id': 8, 'budget_seconds': None})]
    assert json.loads(capsys.readouterr().out) == {'updated': 3, 'failed': [], 'deferred': 0}


def test_cli_driver_failures_never_expose_payload_or_credentials(monkeypatch, capsys):
    def failure(*args, **kwargs):
        raise RuntimeError('mysql://user:password-secret@host original-news-text')
    monkeypatch.setattr(translate_news, 'populate_translations', failure)
    assert translate_news.main([]) == 1
    captured = capsys.readouterr()
    assert 'secret' not in captured.err and 'original-news-text' not in captured.err
    assert captured.out == ''


@pytest.mark.parametrize('fail', [False, True])
def test_owned_engine_closed_in_finally_even_after_translation_failure(isolated, monkeypatch, fail):
    _, factory = isolated
    seed(factory)
    class Owned(Translator):
        closed = False
        def close(self):
            self.closed = True
        def translate_many(self, texts, target_lang):
            if fail:
                raise RuntimeError('secret unavailable model')
            return super().translate_many(texts, target_lang)
    engine = Owned()
    monkeypatch.setitem(sys.modules, 'app.offline_translation', SimpleNamespace(OfflineTranslator=lambda: engine))
    result = cache.populate_translations()
    assert engine.closed is True
    assert result['updated'] == (0 if fail else 1)


def test_injected_engine_is_not_closed_by_worker(isolated):
    _, factory = isolated
    seed(factory)
    class Injected(Translator):
        def close(self):
            pytest.fail('Only internally constructed engines belong to the worker')
    assert cache.populate_translations(translator=Injected())['updated'] == 1


@pytest.mark.parametrize('args', [['--limit','0'], ['--limit','501'], ['--after-id','-1'],
    ['--budget-seconds','-1'], ['--budget-seconds','nan'], ['--budget-seconds','inf']])
def test_cli_rejects_invalid_bounds_without_db(isolated, args, capsys):
    assert translate_news.main(args) == 2
    assert capsys.readouterr().out == ''
