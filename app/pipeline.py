"""Pipeline operations share process/connection locks and commit atomically."""
from sqlalchemy import select
from .database import SessionLocal, write_lock
from .deduplicator import WRITE_LOCK, ingest_articles
from .models import News, utcnow
from .schemas import AnalysisUpdate
from .scraper import Scraper
from .processor import analyze_locally, InsufficientTextError


class BatchError(Exception):
    def __init__(self, status_code, detail):
        self.status_code, self.detail = status_code, detail


def batch_update(session, analyses: list[AnalysisUpdate], processed_by='manus'):
    ids = [item.news_id for item in analyses]
    with WRITE_LOCK:
        try:
            if len(ids) != len(set(ids)):
                raise BatchError(422, 'Duplicate news_id in batch; no rows changed')
            with write_lock(session):
                rows = {n.id: n for n in session.scalars(
                    select(News).where(News.id.in_(ids)).execution_options(populate_existing=True)
                )}
                missing = sorted(set(ids) - set(rows))
                if missing:
                    raise BatchError(404, {'missing_news_ids': missing, 'message': 'No rows changed'})
                for analysis in analyses:
                    news = rows[analysis.news_id]
                    payload = analysis.model_dump(mode='json', exclude={'news_id'})
                    if news.status == 'processed':
                        current = {key: getattr(news, key) for key in payload}
                        if current != payload:
                            raise BatchError(409, {
                                'news_id': news.id,
                                'message': 'Already processed with different values; no rows changed',
                            })
                for analysis in analyses:
                    news = rows[analysis.news_id]
                    if news.status == 'processed':
                        continue  # Identical retry is idempotent.
                    for key, value in analysis.model_dump(mode='json', exclude={'news_id'}).items():
                        setattr(news, key, value)
                    news.status = 'processed'
                    news.processed_by = processed_by
                    news.updated_at = utcnow()
                session.commit()
        except Exception:
            session.rollback()
            raise
    return {'updated': len(ids), 'news_ids': ids}


def process_locally(limit=100, *, newest_first=False):
    # Explicit/manual callers retain oldest-ID order; hourly updates prioritize
    # freshly ingested articles over an older, possibly insufficient-text backlog.
    order = (News.fetched_at.desc(), News.id.desc()) if newest_first else (News.id.asc(),)
    with SessionLocal() as session:
        items = session.execute(
            select(News.id, News.title, News.content)
            .where(News.status == 'pending').order_by(*order).limit(limit)
        ).all()
    analyses, updated, skipped = [], [], []
    for news_id, title, content in items:
        try:
            analysis = AnalysisUpdate.model_validate(analyze_locally(news_id, title, content))
            if analysis.news_id != news_id:
                raise ValueError('Local analysis news_id does not match the pending article')
            analyses.append(analysis)
        except (InsufficientTextError, ValueError) as exc:
            skipped.append({'news_id': news_id, 'reason': str(exc)})

    if newest_first and analyses:
        # One bounded atomic batch avoids a MySQL lock/connection round trip per
        # article on the hourly callback. Invalid text was isolated before writing.
        try:
            with SessionLocal() as session:
                batch_update(session, analyses, processed_by='local_rules')
        except BatchError as exc:
            if exc.status_code not in {404, 409, 422}:
                raise
            # The batch rolled back. Isolate a concurrently edited/deleted item
            # with the original per-article path so it cannot block valid peers.
        else:
            ids = [analysis.news_id for analysis in analyses]
            return {'updated': len(ids), 'news_ids': ids, 'skipped': skipped}

    # Manual mode and conflicted automatic batches retain independent commits.
    for analysis in analyses:
        try:
            with SessionLocal() as session:
                batch_update(session, [analysis], processed_by='local_rules')
            updated.append(analysis.news_id)
        except BatchError as exc:
            # A concurrent manual update/deletion or invalid item may be skipped;
            # operational/authentication failures must not become a successful run.
            if exc.status_code not in {404, 409, 422}:
                raise
            skipped.append({'news_id': analysis.news_id, 'reason': str(exc.detail)})
    return {'updated': len(updated), 'news_ids': updated, 'skipped': skipped}


async def fetch_once(settings, max_per_feed, feed_names=None):
    import asyncio
    feeds = settings.feeds()
    if feed_names:
        feeds = [f for f in feeds if f.name in feed_names]
    result = await Scraper(settings).collect(feeds, max_per_feed)

    def persist():
        with SessionLocal() as session:
            return ingest_articles(session, result.articles, settings.dedup_threshold)

    items = await asyncio.to_thread(persist)
    response = {
        'fetched': len(result.articles),
        'created': sum(r['action'] == 'created' for r in items),
        'merged': sum(r['action'] == 'merged' for r in items),
        'existing_urls': sum(r['action'] == 'existing_url' for r in items),
        'feeds': result.feeds, 'errors': result.errors, 'items': items,
    }
    if settings.local_auto_process:
        response['local_processing'] = await asyncio.to_thread(
            process_locally, settings.local_process_limit, newest_first=True,
        )
    if settings.translation_enabled:
        from .translation_cache import populate_translations
        try:
            response['translations'] = await asyncio.to_thread(
                populate_translations, settings.translation_limit,
                budget_seconds=settings.translation_budget_seconds,
            )
        except Exception:
            # Publishing the source remains useful. Do not mislabel an incomplete
            # translation; a later hourly callback retries missing cache entries.
            response['translations'] = {'updated': 0, 'failed': [{'reason': 'Translation preparation unavailable'}], 'deferred': 0}
    return response
