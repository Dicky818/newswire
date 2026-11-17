"""Read-only display cache and bounded, explicit offline translation work.

GET callers never instantiate a translator or write. Worker inference runs with
no database session/transaction open. Both language rows are committed together
only after the original source fingerprint is revalidated under ingestion locks.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select

from .database import SessionLocal, write_lock
from .models import ArticleTranslation, News, utcnow

VERSION = 'argos-1.9-ct2-v1'
LANGUAGES = ('zh-Hant', 'en')
MAX_SCAN = 500
_CHINESE = re.compile('[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af]')
_ENGLISH = re.compile('[A-Za-z]')


def _valid_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _valid_bullets(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 3 and all(_valid_text(item) for item in value)


def source_hash(title: str, summary_bullets: list[str]) -> str:
    """Hash exactly the source title and ordered three summaries, not timestamps."""
    if not _valid_text(title) or not _valid_bullets(summary_bullets):
        raise ValueError('Source must have a nonempty title and exactly three nonempty summaries')
    encoded = json.dumps([title, summary_bullets], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def _cache_columns():
    return (
        ArticleTranslation.news_id, ArticleTranslation.lang,
        ArticleTranslation.source_hash, ArticleTranslation.engine_version,
        ArticleTranslation.title, ArticleTranslation.summary_bullets,
        ArticleTranslation.is_machine,
    )


def _fresh(row: Any, fingerprint: str) -> bool:
    return (row.source_hash == fingerprint and row.engine_version == VERSION
            and _valid_text(row.title) and _valid_bullets(row.summary_bullets)
            and isinstance(row.is_machine, bool))


def _payload(row: Any) -> dict:
    return {'title': row.title, 'summary_bullets': list(row.summary_bullets),
            'translation_is_machine': row.is_machine}


def load_translations(db, articles, lang: str) -> dict[int, dict]:
    """Load fresh requested-language rows in one read-only bounded query.

    Accepts both News ORM objects and NewsOut schemas. Corrupt, incomplete,
    outdated, or unsupported-language entries are deliberately treated as misses.
    Suppress autoflush so this helper cannot write unrelated caller state.
    """
    articles = list(articles)
    if lang not in LANGUAGES or not articles:
        return {}
    fingerprints = {}
    for article in articles:
        try:
            fingerprints[article.id] = source_hash(article.title, article.summary_bullets)
        except (AttributeError, TypeError, ValueError, UnicodeError):
            continue
    if not fingerprints:
        return {}
    with db.no_autoflush:
        rows = db.execute(
            select(*_cache_columns()).where(
                ArticleTranslation.news_id.in_(list(fingerprints)),
                ArticleTranslation.lang == lang,
                ArticleTranslation.engine_version == VERSION,
            ).limit(len(articles))
        ).all()
    return {row.news_id: _payload(row) for row in rows
            if _fresh(row, fingerprints[row.news_id])}


@dataclass(frozen=True)
class _Candidate:
    news_id: int
    title: str
    bullets: list[str]
    fingerprint: str | None
    existing: dict[str, dict]


class _WorkFailure(Exception):
    """Internal fixed reason codes; never expose translator/SQL error strings."""


def _scan(after_id: int):
    candidates, cached = [], 0
    with SessionLocal() as db:
        articles = db.execute(
            select(News.id, News.title, News.summary_bullets)
            .where(News.status == 'processed', News.id > after_id)
            .order_by(News.fetched_at.desc(), News.id.desc()).limit(MAX_SCAN)
        ).all()
        if not articles:
            return candidates, cached
        pairs = db.execute(
            select(*_cache_columns())
            .where(ArticleTranslation.news_id.in_([row.id for row in articles]),
                   ArticleTranslation.lang.in_(LANGUAGES))
            .limit(len(articles) * len(LANGUAGES))
        ).all()
        indexed = {(row.news_id, row.lang): row for row in pairs}
        for article in articles:
            try:
                fingerprint = source_hash(article.title, article.summary_bullets)
            except (TypeError, ValueError, UnicodeError):
                fingerprint = None
            existing = {}
            for lang in LANGUAGES:
                row = indexed.get((article.id, lang))
                if fingerprint is not None and row is not None and _fresh(row, fingerprint):
                    existing[lang] = _payload(row)
            if len(existing) == len(LANGUAGES):
                cached += 1
            else:
                candidates.append(_Candidate(article.id, article.title,
                    list(article.summary_bullets) if isinstance(article.summary_bullets, list) else [],
                    fingerprint, existing))
    return candidates, cached


def _machine(texts: list[str], lang: str) -> bool:
    # Native Chinese script normalization is not itself a machine translation.
    pattern = _CHINESE if lang == 'en' else _ENGLISH
    return any(pattern.search(text) is not None for text in texts)


def _translate(candidate: _Candidate, translator) -> dict[str, dict]:
    if getattr(translator, 'version', None) != VERSION:
        raise _WorkFailure('engine_version_mismatch')
    texts = [candidate.title, *candidate.bullets]
    result = dict(candidate.existing)
    for lang in LANGUAGES:
        if lang in result:
            continue
        try:
            translated = translator.translate_many(list(texts), lang)
        except Exception:
            raise _WorkFailure('translation_failed') from None
        if (not isinstance(translated, list) or len(translated) != 4
                or not all(_valid_text(text) for text in translated)):
            raise _WorkFailure('invalid_translation_output')
        result[lang] = {'title': translated[0], 'summary_bullets': translated[1:],
                        'translation_is_machine': _machine(texts, lang)}
    return result


def _store(candidate: _Candidate, translations: dict[str, dict]) -> bool:
    from .deduplicator import WRITE_LOCK

    fingerprint = candidate.fingerprint
    if fingerprint is None:
        raise _WorkFailure('invalid_source')
    with WRITE_LOCK:
        with SessionLocal() as db:
            try:
                with write_lock(db):
                    source = db.execute(
                        select(News.title, News.summary_bullets, News.status)
                        .where(News.id == candidate.news_id).limit(1).with_for_update()
                    ).first()
                    try:
                        unchanged = (source is not None and source.status == 'processed'
                                     and source_hash(source.title, source.summary_bullets) == fingerprint)
                    except (TypeError, ValueError, UnicodeError):
                        unchanged = False
                    if not unchanged:
                        raise _WorkFailure('source_changed')
                    rows = {row.lang: row for row in db.scalars(
                        select(ArticleTranslation).where(
                            ArticleTranslation.news_id == candidate.news_id,
                            ArticleTranslation.lang.in_(LANGUAGES),
                        ).limit(len(LANGUAGES)).execution_options(populate_existing=True)
                    )}
                    if all(lang in rows and _fresh(rows[lang], fingerprint)
                           for lang in LANGUAGES):
                        return False  # Another writer already populated this source.
                    now = utcnow()
                    for lang in LANGUAGES:
                        payload = translations[lang]
                        row = rows.get(lang)
                        if row is None:
                            row = ArticleTranslation(news_id=candidate.news_id, lang=lang)
                            db.add(row)
                        row.source_hash = fingerprint
                        row.engine_version = VERSION
                        row.title = payload['title']
                        row.summary_bullets = list(payload['summary_bullets'])
                        row.is_machine = payload['translation_is_machine']
                        row.translated_at = now
                    db.commit()
                    return True
            except Exception:
                db.rollback()
                raise


def populate_translations(limit=40, *, translator=None, after_id=0, budget_seconds=None) -> dict:
    """Prepare up to ``limit`` articles from a maximum 500-source snapshot.

    ``after_id`` restricts the source IDs; the default order remains newest
    fetched_at/id first. ``deferred`` counts unattempted misses in this bounded
    snapshot, not a global COUNT. Budget is checked between articles; None or
    zero means no deadline. A failed item cannot poison or partially write either
    language cache and does not prevent the next article from being attempted.
    """
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_SCAN:
        raise ValueError('limit must be an integer between 1 and 500')
    if isinstance(after_id, bool) or not isinstance(after_id, int) or after_id < 0:
        raise ValueError('after_id must be a nonnegative integer')
    if budget_seconds is not None:
        if (isinstance(budget_seconds, bool) or not isinstance(budget_seconds, (int, float))
                or not math.isfinite(budget_seconds) or budget_seconds < 0):
            raise ValueError('budget_seconds must be a finite nonnegative number or None')
    deadline = time.monotonic() + budget_seconds if budget_seconds else None
    candidates, cached = _scan(after_id)
    selected = candidates[:limit]
    result = {'updated': 0, 'cached': cached, 'failed': [], 'deferred': len(candidates) - len(selected)}
    owned_translator = False
    try:
        for index, candidate in enumerate(selected):
            if deadline is not None and time.monotonic() >= deadline:
                result['deferred'] += len(selected) - index
                break
            try:
                if candidate.fingerprint is None:
                    raise _WorkFailure('invalid_source')
                if translator is None:
                    try:
                        from .offline_translation import OfflineTranslator
                        translator = OfflineTranslator()
                        owned_translator = True
                    except Exception:
                        raise _WorkFailure('translator_unavailable') from None
                translations = _translate(candidate, translator)
                if _store(candidate, translations):
                    result['updated'] += 1
                else:
                    result['cached'] += 1
            except _WorkFailure as exc:
                result['failed'].append({'news_id': candidate.news_id, 'reason': str(exc)})
            except Exception:
                result['failed'].append({'news_id': candidate.news_id, 'reason': 'cache_write_failed'})
    finally:
        if owned_translator:
            close = getattr(translator, 'close', None)
            if callable(close):
                try:
                    close()
                except Exception:
                    pass  # Do not expose engine errors or change committed counts.
    return result
