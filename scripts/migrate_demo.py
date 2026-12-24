#!/usr/bin/env python3
"""Explicit, finite migration into the project-managed MySQL database.

Reads only DATABASE_URL from the runtime environment; never accepts a command-line
DSN, never prints credentials, and never overwrites existing news/source records.
MySQL DDL auto-commits, so table creation is separate from the atomic data import.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import insert, select
from sqlalchemy.orm import Session
from app.config import Settings
from app.database import MIGRATION_VERSION, build_engine, migration_metadata, schema_versions, write_lock
from app.models import Base, News, RelatedSource, utcnow
# Register the parent-owned schedule model before create_all; no network work.
from app import scheduled as _scheduled  # noqa: F401


class MigrationError(RuntimeError):
    """A safe operator-facing error that contains no DSN or article payload."""


_LEGACY_CATEGORY_MAP = {
    'Politics': 'Geopolitics',
    'Current Affairs': 'Geopolitics',
    'Finance': 'Central Banks & Macro',
    'Engineering': 'Semiconductors & AI',
}


def _migrate_legacy_category(row: dict) -> None:
    cat = row.get('primary_category')
    if not cat:
        return
    if cat in _LEGACY_CATEGORY_MAP:
        row['primary_category'] = _LEGACY_CATEGORY_MAP[cat]
    elif cat == 'Stock Market':
        tickers = row.get('related_tickers') or []
        if any(str(t).upper().endswith('.HK') for t in tickers):
            row['primary_category'] = 'HK Stocks'
        else:
            row['primary_category'] = 'US Stocks'


def _decode_rows(connection, table):
    column_names = [column.name for column in table.columns]
    available = {row[1] for row in connection.execute(f'PRAGMA table_info({table.name})')}
    if not set(column_names) <= available:
        raise MigrationError('Source SQLite schema is missing required columns')
    # Identifiers originate exclusively from trusted ORM metadata, not user input.
    rows = [dict(row) for row in connection.execute(
        'SELECT ' + ', '.join(column_names) + f' FROM {table.name} ORDER BY id'
    )]
    for row in rows:
        for column in table.columns:
            value = row[column.name]
            if column.name in {'sub_tags', 'entities', 'summary_bullets', 'related_tickers'}:
                value = json.loads(value) if isinstance(value, str) else value
                if value is not None and (not isinstance(value, list) or any(not isinstance(item, str) for item in value)):
                    raise MigrationError('Source JSON must contain arrays of strings or null')
                row[column.name] = value
            elif column.name in {'published_at', 'fetched_at', 'updated_at', 'discovered_at'} and value is not None:
                value = datetime.fromisoformat(value)
                if value.tzinfo is not None:
                    value = value.astimezone(timezone.utc).replace(tzinfo=None)
                row[column.name] = value
            if row[column.name] is None and not column.nullable:
                raise MigrationError('Source contains null in a required column')
            length = getattr(column.type, 'length', None)
            if length and isinstance(row[column.name], str) and len(row[column.name]) > length:
                raise MigrationError('Source string exceeds a target column limit')
        if table is News.__table__:
            _migrate_legacy_category(row)
        if not isinstance(row['id'], int) or row['id'] < 1:
            raise MigrationError('Source IDs must be positive integers')
    return rows


def read_source(path: Path):
    """Read a consistent, read-only snapshot and retain all IDs/timestamps."""
    path = path.resolve()
    if not path.is_file():
        raise MigrationError('Source SQLite file does not exist')
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('BEGIN')
        news_rows = _decode_rows(connection, News.__table__)
        source_rows = _decode_rows(connection, RelatedSource.__table__)
    if not news_rows:
        raise MigrationError('Source contains no news; no data imported')
    article_ids = {row['id'] for row in news_rows}
    sources = {row['url']: row for row in source_rows}
    if len(sources) != len(source_rows) or len({row['url'] for row in news_rows}) != len(news_rows):
        raise MigrationError('Source contains duplicate URLs')
    if any(row['news_id'] not in article_ids for row in source_rows):
        raise MigrationError('Source contains an orphan related source')
    next_id = max((row['id'] for row in source_rows), default=0) + 1
    for article in news_rows:
        original = sources.get(article['url'])
        if original and original['news_id'] != article['id']:
            raise MigrationError('Source original URL belongs to a different article')
        if original is None:
            original = {
                'id': next_id, 'news_id': article['id'], 'url': article['url'],
                'media_name': article['media_name'], 'discovered_at': article['fetched_at'],
            }
            source_rows.append(original)
            sources[original['url']] = original
            next_id += 1
    return news_rows, sorted(source_rows, key=lambda row: row['id'])


def create_schema(target_engine):
    """Version 1: create missing dedicated-project tables; never drop/alter data."""
    Base.metadata.create_all(target_engine)
    migration_metadata.create_all(target_engine)
    with target_engine.begin() as connection:
        versions = list(connection.scalars(select(schema_versions.c.version).limit(100)))
        if any(version > MIGRATION_VERSION for version in versions):
            raise MigrationError('Database has a newer schema version; migration refused')
        if MIGRATION_VERSION not in versions:
            connection.execute(insert(schema_versions).values(version=MIGRATION_VERSION, applied_at=utcnow()))


def _matches_existing(session, table, expected):
    """Require every source ID, URL, timestamp and payload to match exactly."""
    for offset in range(0, len(expected), 200):
        chunk = expected[offset:offset + 200]
        rows = {
            row['id']: dict(row) for row in session.execute(
                select(*table.columns).where(table.c.id.in_([row['id'] for row in chunk])).limit(len(chunk))
            ).mappings()
        }
        if any(rows.get(row['id']) != row for row in chunk):
            return False
    return True


def import_demo(target_engine, news_rows, source_rows):
    """Only import into empty article tables; identical retries are no-ops.

    Unrelated/new production rows are never overwritten. A repeat run is allowed
    after production grows only when every original source row still matches.
    Explicit MySQL AUTO_INCREMENT IDs automatically advance both sequences.
    """
    with Session(target_engine, expire_on_commit=False) as session:
        try:
            with write_lock(session):
                has_news = session.scalar(select(News.id).limit(1)) is not None
                has_sources = session.scalar(select(RelatedSource.id).limit(1)) is not None
                if has_news or has_sources:
                    if (_matches_existing(session, News.__table__, news_rows)
                            and _matches_existing(session, RelatedSource.__table__, source_rows)):
                        session.commit()
                        return {'imported_news': 0, 'imported_sources': 0, 'already_imported': True}
                    raise MigrationError('Target is not empty and does not exactly match the demo; no records changed')
                # Core inserts bypass the ORM original-source hook; every source is
                # explicitly supplied above, retaining existing source IDs.
                session.execute(insert(News.__table__), news_rows)
                session.execute(insert(RelatedSource.__table__), source_rows)
                session.commit()
        except Exception:
            session.rollback()
            raise
    return {'imported_news': len(news_rows), 'imported_sources': len(source_rows), 'already_imported': False}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Finite MySQL migration and read-only demo import')
    parser.add_argument('--source', type=Path, default=ROOT / 'demo/news_demo.sqlite')
    parser.add_argument('--create-schema', action='store_true', help='Explicitly create missing tables and record schema version 1')
    args = parser.parse_args(argv)
    target_engine = None
    try:
        dsn = os.environ.get('DATABASE_URL')
        if not dsn:
            raise MigrationError('Injected DATABASE_URL is required; no local fallback is permitted for migration')
        settings = Settings(_env_file=None, NEWS_DATABASE_URL=dsn, environment='production')
        news_rows, source_rows = read_source(args.source)
        target_engine = build_engine(settings)
        if args.create_schema:
            create_schema(target_engine)
        else:
            with target_engine.connect() as connection:
                if connection.scalar(select(schema_versions.c.version).where(schema_versions.c.version == MIGRATION_VERSION).limit(1)) != MIGRATION_VERSION:
                    raise MigrationError('Run once with --create-schema before importing data')
        result = import_demo(target_engine, news_rows, source_rows)
        print(json.dumps({'schema_version': MIGRATION_VERSION, **result}, sort_keys=True))
        return 0
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print('Migration failed; check source integrity and server-side database connectivity/configuration. No credentials are logged.', file=sys.stderr)
        return 1
    finally:
        if target_engine is not None:
            target_engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
