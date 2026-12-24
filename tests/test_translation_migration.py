"""Additive v2 migration contracts, using only disposable SQLite/mock MySQL."""
from datetime import datetime
import json
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event, insert, inspect, select, text
from sqlalchemy.dialects import mysql
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

from app import database
from app.models import ArticleTranslation, Base, News, RelatedSource
from scripts import migrate_translations as migration


@pytest.fixture
def version_one(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'version_one.sqlite'))
    @event.listens_for(engine, 'connect')
    def foreign_keys(connection, record):
        connection.execute('PRAGMA foreign_keys=ON')
    Base.metadata.create_all(engine, tables=[News.__table__, RelatedSource.__table__])
    database.migration_metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(insert(database.schema_versions).values(version=1, applied_at=datetime(2026,1,1)))
    with Session(engine) as session:
        session.add(News(id=7, title='原文', url='https://example.test/original', media_name='Original',
                         content='原始全文', status='processed', primary_category='Semiconductors & AI',
                         importance_level='P2', summary_bullets=['一','二','三'],
                         fetched_at=datetime(2026,1,2), updated_at=datetime(2026,1,3)))
        session.commit()
    yield engine
    engine.dispose()


def rows(engine, table):
    with engine.connect() as connection:
        return [tuple(row) for row in connection.execute(select(*table.columns))]


def test_additive_v2_preserves_every_original_column_and_marker(version_one):
    engine = version_one
    before_news = rows(engine, News.__table__)
    before_sources = rows(engine, RelatedSource.__table__)
    before_marker = rows(engine, database.schema_versions)
    before_tables = set(inspect(engine).get_table_names())
    assert migration.create_schema(engine) == {'schema_version': 2, 'already_migrated': False, 'table': 'article_translations'}
    assert set(inspect(engine).get_table_names()) - before_tables == {'article_translations'}
    assert rows(engine, News.__table__) == before_news
    assert rows(engine, RelatedSource.__table__) == before_sources
    assert rows(engine, database.schema_versions)[0] == before_marker[0]
    assert [row[0] for row in rows(engine, database.schema_versions)] == [1, 2]
    assert rows(engine, ArticleTranslation.__table__) == []
    assert database.MIGRATION_VERSION == 1


def test_idempotent_retry_does_not_reset_cache_or_version_timestamps(version_one):
    engine = version_one
    migration.create_schema(engine)
    with Session(engine) as session:
        session.add(ArticleTranslation(news_id=7, lang='en', source_hash='a'*64,
            engine_version='argos-1.9-ct2-v1', title='English title', summary_bullets=['1','2','3'],
            translated_at=datetime(2026,1,4), is_machine=True))
        session.commit()
    versions = rows(engine, database.schema_versions)
    cache = rows(engine, ArticleTranslation.__table__)
    assert migration.create_schema(engine)['already_migrated'] is True
    assert rows(engine, database.schema_versions) == versions
    assert rows(engine, ArticleTranslation.__table__) == cache


def test_table_create_is_explicit_checkfirst_not_base_create_all(version_one, monkeypatch):
    table_create = MagicMock(wraps=ArticleTranslation.__table__.create)
    monkeypatch.setattr(ArticleTranslation.__table__, 'create', table_create)
    monkeypatch.setattr(Base.metadata, 'create_all', lambda *a, **k: pytest.fail('v2 must not create all models'))
    migration.create_schema(version_one)
    assert table_create.call_count == 1
    assert table_create.call_args.kwargs == {'checkfirst': True}


def test_future_version_refused_without_creating_cache(version_one):
    engine = version_one
    with engine.begin() as connection:
        connection.execute(insert(database.schema_versions).values(version=3, applied_at=datetime(2026,1,1)))
    with pytest.raises(migration.MigrationError, match='newer schema'):
        migration.create_schema(engine)
    assert not inspect(engine).has_table('article_translations')
    assert [row[0] for row in rows(engine, database.schema_versions)] == [1, 3]


def test_unmigrated_database_refused_without_creating_news_or_marker(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'empty.sqlite'))
    try:
        with pytest.raises(migration.MigrationError, match='version 1'):
            migration.create_schema(engine)
        assert inspect(engine).get_table_names() == []
    finally:
        engine.dispose()


def test_missing_v1_marker_refused(version_one):
    engine = version_one
    with engine.begin() as connection:
        connection.execute(text('DELETE FROM newswire_schema_versions'))
    with pytest.raises(migration.MigrationError, match='version 1'):
        migration.create_schema(engine)
    assert not inspect(engine).has_table('article_translations')


def test_failed_marker_write_is_safe_and_retryable(version_one):
    engine = version_one
    def fail_marker(conn, cursor, statement, params, context, many):
        if statement.startswith('INSERT INTO newswire_schema_versions'):
            raise RuntimeError('mysql://private:password-secret@host')
    event.listen(engine, 'before_cursor_execute', fail_marker)
    try:
        with pytest.raises(migration.MigrationError) as raised:
            migration.create_schema(engine)
        assert 'secret' not in str(raised.value)
    finally:
        event.remove(engine, 'before_cursor_execute', fail_marker)
    assert [row[0] for row in rows(engine, database.schema_versions)] == [1]
    assert migration.create_schema(engine)['already_migrated'] is False
    assert [row[0] for row in rows(engine, database.schema_versions)] == [1,2]


def test_model_mysql_ddl_and_composite_cascading_key():
    table = ArticleTranslation.__table__
    ddl = str(CreateTable(table).compile(dialect=mysql.dialect()))
    assert 'PRIMARY KEY (news_id, lang)' in ddl
    assert 'FOREIGN KEY(news_id) REFERENCES news (id) ON DELETE CASCADE' in ddl
    assert 'VARCHAR(16)' in ddl and ddl.count('VARCHAR(64)') == 2
    assert 'LONGTEXT' in ddl and 'JSON NOT NULL' in ddl and 'DATETIME(6)' in ddl
    assert "lang IN ('en', 'zh-Hant')" in ddl
    assert 'InnoDB' in ddl and 'utf8mb4_bin' in ddl and 'utf8mb4' in ddl
    assert table.c.is_machine.default.arg is True
    assert table.c.is_machine.nullable is False
    assert Base.metadata.tables['article_translations'] is table


@pytest.mark.parametrize('bullets', [[], ['1','2'], ['1','2','3','4'], ['1',None,'3'], ['1',' ','3'], {'a':'b'}])
def test_model_validates_exact_three_nonempty_strings(bullets):
    with pytest.raises(ValueError, match='three nonempty'):
        ArticleTranslation(news_id=1, lang='en', summary_bullets=bullets)


def test_language_db_constraint_and_news_cascade(version_one):
    engine = version_one
    migration.create_schema(engine)
    values = dict(news_id=7, lang='fr', source_hash='a'*64, engine_version='v',
                  title='T', summary_bullets=['1','2','3'], translated_at=datetime(2026,1,1))
    with pytest.raises(Exception):
        with engine.begin() as connection:
            connection.execute(insert(ArticleTranslation).values(**values))
    with engine.begin() as connection:
        connection.execute(insert(ArticleTranslation).values(**{**values, 'lang':'en'}))
        connection.execute(text('DELETE FROM news WHERE id=7'))
    assert rows(engine, ArticleTranslation.__table__) == []
    assert rows(engine, RelatedSource.__table__) == []


def test_startup_metadata_makes_new_cache_table_mandatory_without_changing_v1(monkeypatch):
    fake = MagicMock()
    fake.dialect.name = 'mysql'
    connection = fake.connect.return_value.__enter__.return_value
    connection.scalar.return_value = 1
    monkeypatch.setattr(database, 'engine', fake)
    database.init_db()
    statements = [str(call.args[0]) for call in connection.execute.call_args_list]
    assert any('FROM article_translations' in statement for statement in statements)
    assert database.MIGRATION_VERSION == 1


def test_cli_requires_injected_database_url_no_fallback(monkeypatch, capsys):
    monkeypatch.delenv('DATABASE_URL', raising=False)
    monkeypatch.setattr(migration, 'build_engine', lambda *a: pytest.fail('Missing injected DSN should not build engine'))
    assert migration.main([]) == 1
    captured = capsys.readouterr()
    assert captured.out == '' and 'Injected DATABASE_URL is required' in captured.err


def test_cli_enforces_production_settings_and_only_summary(monkeypatch, capsys):
    monkeypatch.setenv('DATABASE_URL', 'mysql://test:password-secret@database.example/managed')
    seen = []
    engine = MagicMock()
    def build(settings):
        seen.append(settings)
        return engine
    monkeypatch.setattr(migration, 'build_engine', build)
    worker = MagicMock(return_value={'schema_version':2, 'already_migrated':False, 'table':'article_translations'})
    monkeypatch.setattr(migration, 'create_schema', worker)
    assert migration.main([]) == 0
    assert seen[0].production is True
    worker.assert_called_once_with(engine)
    engine.dispose.assert_called_once()
    captured = capsys.readouterr()
    assert json.loads(captured.out)['schema_version'] == 2
    assert 'secret' not in captured.out + captured.err


def test_cli_sanitizes_driver_errors_and_does_not_accept_dsn_arguments(monkeypatch, capsys):
    monkeypatch.setenv('DATABASE_URL', 'mysql://test:password-secret@database.example/managed')
    def fail(settings):
        raise RuntimeError('mysql://test:password-secret@database.example/managed')
    monkeypatch.setattr(migration, 'build_engine', fail)
    assert migration.main([]) == 1
    captured = capsys.readouterr()
    assert 'secret' not in captured.err and captured.out == ''
    with pytest.raises(SystemExit) as raised:
        migration.main(['--database-url', 'not-a-supported-input'])
    assert raised.value.code == 2
