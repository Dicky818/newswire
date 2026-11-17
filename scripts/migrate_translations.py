#!/usr/bin/env python3
"""Explicit additive schema v2: one cache table, no news/demo/source writes.

Only an injected DATABASE_URL is accepted by the CLI. No DSN command-line or
stdin input, no credential logging, no translation/model work. MySQL DDL may
commit independently; a missing version marker can safely be retried.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.database import build_engine, migration_metadata, schema_versions, write_lock
from app.models import ArticleTranslation, utcnow

TRANSLATION_MIGRATION_VERSION = 2


class MigrationError(RuntimeError):
    """Fixed safe operator-facing messages without driver errors or secrets."""


def create_schema(target_engine):
    """Create only ArticleTranslation with checkfirst, then add marker 2.

    Version 1 must already exist. Do not change database.MIGRATION_VERSION or
    invoke Base.metadata.create_all: all existing tables and version rows remain
    intact. The existing advisory/process locks serialize concurrent migrations.
    """
    from app.deduplicator import WRITE_LOCK

    with WRITE_LOCK:
        with Session(target_engine, expire_on_commit=False) as session:
            try:
                with write_lock(session):
                    try:
                        versions = list(session.scalars(select(schema_versions.c.version).limit(100)))
                    except Exception:
                        raise MigrationError('Existing schema version 1 is required before translation migration') from None
                    if 1 not in versions:
                        raise MigrationError('Existing schema version 1 is required before translation migration')
                    if any(version > TRANSLATION_MIGRATION_VERSION for version in versions):
                        raise MigrationError('Database has a newer schema version; translation migration refused')
                    connection = session.connection()
                    # The version table is already required above. Explicitly limit
                    # metadata use to it, never create unrelated registered models.
                    migration_metadata.create_all(connection, tables=[schema_versions], checkfirst=True)
                    ArticleTranslation.__table__.create(connection, checkfirst=True)
                    already_migrated = TRANSLATION_MIGRATION_VERSION in versions
                    if not already_migrated:
                        session.execute(insert(schema_versions).values(
                            version=TRANSLATION_MIGRATION_VERSION, applied_at=utcnow()))
                    session.commit()
            except MigrationError:
                session.rollback()
                raise
            except Exception:
                session.rollback()
                raise MigrationError('Translation migration failed; check server-side connectivity and permissions. No credentials are logged.') from None
    return {'schema_version': TRANSLATION_MIGRATION_VERSION,
            'already_migrated': already_migrated, 'table': ArticleTranslation.__tablename__}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Add the bilingual translation cache table and schema marker 2')
    parser.parse_args(argv)
    target_engine = None
    try:
        dsn = os.environ.get('DATABASE_URL')
        if not dsn:
            raise MigrationError('Injected DATABASE_URL is required; no local fallback is permitted for migration')
        settings = Settings(_env_file=None, NEWS_DATABASE_URL=dsn, environment='production')
        target_engine = build_engine(settings)
        result = create_schema(target_engine)
        print(json.dumps(result, sort_keys=True))
        return 0
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except Exception:
        print('Translation migration failed; check server-side database configuration. No credentials are logged.', file=sys.stderr)
        return 1
    finally:
        if target_engine is not None:
            target_engine.dispose()


if __name__ == '__main__':
    raise SystemExit(main())
