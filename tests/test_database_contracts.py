"""Offline database contracts: no injected database or network is contacted."""
from datetime import datetime
import ssl
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.dialects import mysql
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app import database, deduplicator
from app.config import ROOT, Settings, normalize_database_url
from app.models import Base, News, RelatedSource
from scripts import migrate_demo


def settings(**changes):
    return Settings(_env_file=None, NEWS_DATABASE_URL=changes.pop('database_url', 'sqlite://'), **changes)


@pytest.mark.parametrize('prefix', ['mysql://', 'mysql+pymysql://', 'mysql+mysqldb://'])
def test_mysql_normalization_keeps_credentials_encoded(prefix):
    parsed = make_url(normalize_database_url(prefix + 'test:pass%40word@db.example/test?charset=utf8mb4'))
    assert parsed.drivername == 'mysql+pymysql'
    assert parsed.password == 'pass@word'
    assert parsed.query['charset'] == 'utf8mb4'


def test_environment_alias_and_local_fallback(monkeypatch):
    monkeypatch.delenv('NEWS_DATABASE_URL', raising=False)
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.delenv('ENVIRONMENT', raising=False)
    assert Settings(_env_file=None).database_url == 'sqlite:///./data/news.db'
    monkeypatch.setenv('DATABASE_URL', 'mysql://local:password@db.example/managed')
    assert Settings(_env_file=None).database_url.startswith('mysql+pymysql://')
    monkeypatch.setenv('NEWS_DATABASE_URL', 'sqlite:///:memory:')
    assert Settings(_env_file=None).database_url == 'sqlite:///:memory:'


def test_production_rejects_sqlite_without_dsn_in_error():
    with pytest.raises(RuntimeError, match='Production requires'):
        settings(environment='production')
    assert settings(database_url='mysql://a:secret@db.example/test', environment=' Production ').production


def test_configuration_repr_and_validation_do_not_expose_secrets():
    value = settings(database_url='mysql://a:very-secret@db.example/test', pipeline_token='token-secret')
    assert 'very-secret' not in repr(value)
    assert 'token-secret' not in repr(value)
    with pytest.raises(ValueError) as raised:
        settings(database_url='invalid-DSN-with-very-secret')
    assert 'very-secret' not in str(raised.value)


@pytest.mark.parametrize('query', ['', '?ssl=%7B%22rejectUnauthorized%22%3Atrue%7D', '?ssl=true', '?ssl_mode=VERIFY_IDENTITY'])
def test_provider_tls_options_are_translated_safely(query):
    clean, args = database.mysql_connection_options(make_url('mysql+pymysql://a:b@db.example/test' + query), production=True)
    assert 'ssl' not in clean.query
    context = args['ssl']
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname is True
    assert args['charset'] == 'utf8mb4'


@pytest.mark.parametrize('query', [
    '?ssl=false', '?ssl=%7B%22rejectUnauthorized%22%3Afalse%7D',
    '?ssl_mode=DISABLED', '?ssl_mode=REQUIRED', '?ssl_mode=VERIFY_CA',
    '?ssl_verify_cert=false', '?ssl_check_hostname=false', '?ssl_verify_identity=false',
    '?ssl=%7B%22rejectUnauthorized%22%3A%22secret%22%7D', '?ssl=invalid-secret',
])
def test_production_refuses_unsafe_or_invalid_tls(query):
    with pytest.raises(RuntimeError) as raised:
        database.mysql_connection_options(make_url('mysql+pymysql://a:secret@db.example/test' + query), production=True)
    assert 'secret' not in str(raised.value)


def test_build_engine_is_offline_and_applies_pool_and_tls(monkeypatch):
    create = MagicMock(return_value=SimpleNamespace())
    monkeypatch.setattr(database, 'create_engine', create)
    database.build_engine(settings(database_url='mysql://a:secret@db.example/test?ssl=true', environment='production'))
    args, kwargs = create.call_args
    assert args[0].drivername == 'mysql+pymysql'
    assert kwargs['pool_size'] == kwargs['max_overflow'] == 2
    assert kwargs['pool_recycle'] == 300
    assert kwargs['pool_pre_ping'] is True
    assert kwargs['hide_parameters'] is True
    assert kwargs['isolation_level'] == 'READ COMMITTED'
    assert kwargs['connect_args']['ssl'].check_hostname is True


def test_all_registered_models_compile_for_mysql_without_unbounded_varchar():
    assert 'scheduled_tasks' in Base.metadata.tables
    for table in Base.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=mysql.dialect()))
        assert 'VARCHAR ' not in ddl
        assert 'VARCHAR,' not in ddl
    news_ddl = str(CreateTable(News.__table__).compile(dialect=mysql.dialect()))
    source_ddl = str(CreateTable(RelatedSource.__table__).compile(dialect=mysql.dialect()))
    assert 'VARCHAR(768)' in news_ddl and 'VARCHAR(768)' in source_ddl
    assert 'DATETIME(6)' in news_ddl and 'DATETIME(6)' in source_ddl
    assert 'LONGTEXT' in news_ddl
    assert 'utf8mb4_bin' in news_ddl
    assert {index.name for index in News.__table__.indexes} >= {'ix_news_status_fetched_id', 'ix_news_status_id'}


def fake_mysql_session(acquired=1, released=1):
    bind = MagicMock()
    bind.dialect.name = 'mysql'
    connection = MagicMock()
    bind.connect.return_value.__enter__.return_value = connection
    connection.scalar.side_effect = [acquired, released]
    session = MagicMock()
    session.get_bind.return_value = bind
    session.bind = bind
    session.new, session.dirty, session.deleted = set(), set(), set()
    return session, bind, connection


def test_mysql_lock_pins_connection_through_commit_and_releases():
    session, bind, connection = fake_mysql_session()
    with database.write_lock(session):
        assert session.bind is connection
        session.commit()
        assert connection.scalar.call_count == 1  # No early release at session commit.
    assert session.bind is bind
    statements = [str(call.args[0]) for call in connection.scalar.call_args_list]
    assert statements == ['SELECT GET_LOCK(:name, :timeout)', 'SELECT RELEASE_LOCK(:name)']
    assert connection.scalar.call_args_list[0].args[1] == {'name': 'newswire-write', 'timeout': 30}
    assert connection.commit.call_count == 2
    connection.invalidate.assert_not_called()


def test_mysql_lock_releases_after_operation_error():
    session, bind, connection = fake_mysql_session()
    with pytest.raises(ValueError, match='operation failed'):
        with database.write_lock(session):
            raise ValueError('operation failed')
    assert connection.scalar.call_count == 2
    assert session.bind is bind
    assert session.rollback.call_count >= 2


@pytest.mark.parametrize('outcome', [0, None])
def test_mysql_lock_timeout_does_not_run_operation_or_release_unowned_lock(outcome):
    session, bind, connection = fake_mysql_session(acquired=outcome)
    with pytest.raises(RuntimeError, match='timed out'):
        with database.write_lock(session):
            pytest.fail('Operation ran without the lock')
    assert connection.scalar.call_count == 1
    assert session.bind is bind


@pytest.mark.parametrize('outcome', [0, None, RuntimeError('mock release failure')])
def test_mysql_lock_cleanup_discards_connection_on_failure(outcome):
    session, bind, connection = fake_mysql_session()
    connection.scalar.side_effect = [1, outcome]
    with pytest.raises(RuntimeError):
        with database.write_lock(session):
            session.commit()
    connection.invalidate.assert_called()
    assert session.bind is bind


def test_mysql_lock_refuses_unrelated_uncommitted_changes():
    session, bind, connection = fake_mysql_session()
    session.dirty = {object()}
    with pytest.raises(RuntimeError, match='clean session'):
        with database.write_lock(session):
            pytest.fail('Dirty session was accepted')
    connection.scalar.assert_not_called()


def test_sqlite_lock_helper_is_noop():
    bind = MagicMock()
    bind.dialect.name = 'sqlite'
    session = MagicMock()
    session.get_bind.return_value = bind
    with database.write_lock(session):
        pass
    database.acquire_write_lock(session)
    session.rollback.assert_not_called()
    session.execute.assert_not_called()


def test_mysql_startup_verifies_marker_without_create_all(monkeypatch):
    engine = MagicMock()
    engine.dialect.name = 'mysql'
    connection = engine.connect.return_value.__enter__.return_value
    connection.scalar.return_value = database.MIGRATION_VERSION
    create_all = MagicMock()
    monkeypatch.setattr(database, 'engine', engine)
    monkeypatch.setattr(Base.metadata, 'create_all', create_all)
    database.init_db()
    create_all.assert_not_called()
    assert connection.execute.call_count == len(Base.metadata.tables)


def test_mysql_startup_sanitizes_driver_errors(monkeypatch):
    engine = MagicMock()
    engine.dialect.name = 'mysql'
    engine.connect.side_effect = RuntimeError('mysql://secret:raw-password@db.example/test')
    monkeypatch.setattr(database, 'engine', engine)
    with pytest.raises(RuntimeError) as raised:
        database.init_db()
    assert 'raw-password' not in str(raised.value)


@pytest.fixture
def migration_engine():
    engine = create_engine('sqlite://')
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def test_demo_readonly_snapshot_and_idempotent_import(migration_engine):
    path = ROOT / 'demo/news_demo.sqlite'
    before = path.read_bytes()
    news, sources = migrate_demo.read_source(path)
    assert len(news) == len(sources) == 9
    assert all(isinstance(row['fetched_at'], datetime) and row['fetched_at'].tzinfo is None for row in news)
    first = migrate_demo.import_demo(migration_engine, news, sources)
    assert first == {'imported_news': 9, 'imported_sources': 9, 'already_imported': False}
    assert migrate_demo.import_demo(migration_engine, news, sources)['already_imported'] is True
    assert path.read_bytes() == before
    with Session(migration_engine) as session:
        actual = [dict(row) for row in session.execute(select(*News.__table__.columns).order_by(News.id)).mappings()]
        assert actual == news
        assert len(list(session.scalars(select(RelatedSource)))) == 9


def test_demo_retry_preserves_new_production_records(migration_engine):
    news, sources = migrate_demo.read_source(ROOT / 'demo/news_demo.sqlite')
    migrate_demo.import_demo(migration_engine, news, sources)
    with Session(migration_engine) as session:
        session.add(News(id=100, title='Production article', url='https://production.test/article', media_name='Production', content='Fresh production content'))
        session.commit()
    assert migrate_demo.import_demo(migration_engine, news, sources)['already_imported'] is True
    with Session(migration_engine) as session:
        assert session.get(News, 100).title == 'Production article'


def test_demo_conflict_never_overwrites_or_partially_inserts(migration_engine):
    news, sources = migrate_demo.read_source(ROOT / 'demo/news_demo.sqlite')
    with Session(migration_engine) as session:
        session.add(News(id=news[0]['id'], title='Unrelated record', url='https://production.test/existing', media_name='Production', content='Do not replace'))
        session.commit()
    with pytest.raises(migrate_demo.MigrationError, match='not empty'):
        migrate_demo.import_demo(migration_engine, news, sources)
    with Session(migration_engine) as session:
        rows = list(session.scalars(select(News)))
        assert len(rows) == 1 and rows[0].title == 'Unrelated record'


def test_demo_failed_source_insert_rolls_back_article_insert(migration_engine):
    news, sources = migrate_demo.read_source(ROOT / 'demo/news_demo.sqlite')
    sources[1] = {**sources[1], 'url': sources[0]['url']}
    with pytest.raises(Exception):
        migrate_demo.import_demo(migration_engine, news, sources)
    with Session(migration_engine) as session:
        assert session.scalar(select(News.id).limit(1)) is None
        assert session.scalar(select(RelatedSource.id).limit(1)) is None


def test_ingest_failure_rolls_back_whole_batch(migration_engine, monkeypatch):
    from app.scraper import ScrapedArticle
    original = deduplicator.Deduplicator.ingest
    count = 0
    def fail_second(self, article):
        nonlocal count
        count += 1
        if count == 2:
            raise RuntimeError('second item failed')
        return original(self, article)
    monkeypatch.setattr(deduplicator.Deduplicator, 'ingest', fail_second)
    article = ScrapedArticle(title='Test article', url='https://ingest.test/first', media_name='Test', content='Test content', content_origin='article', published_at=None, feed_name='test')
    with Session(migration_engine) as session:
        with pytest.raises(RuntimeError):
            deduplicator.ingest_articles(session, [article, article])
        assert session.scalar(select(News.id).limit(1)) is None
        assert session.scalar(select(RelatedSource.id).limit(1)) is None
