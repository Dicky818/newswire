"""FastAPI API, deterministic filters, authenticated pipeline, APScheduler lifecycle."""
from collections import Counter
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import asyncio
import hmac
import logging
from typing import Annotated, Literal, TypeAlias
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, Depends, HTTPException, Query, Security, Request
from fastapi.security import APIKeyHeader
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from sqlalchemy import select, func, or_, and_, cast, Text, bindparam, text
from sqlalchemy.orm import Session
from .config import get_settings
from .database import get_db, init_db, SessionLocal
from .models import News, RelatedSource, utcnow
from .schemas import NewsOut, NewsDetail, NewsPage, PendingOut, AnalysisUpdate, FetchRequest, BatchResult, Category
from .pipeline import fetch_once, batch_update, process_locally, BatchError

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
settings = get_settings()
fetch_lock = asyncio.Lock()
api_key = APIKeyHeader(name='X-Pipeline-Token', auto_error=False)

def require_pipeline_token(token: str | None = Security(api_key)):
    if not settings.pipeline_token:
        raise HTTPException(503,'Configure PIPELINE_TOKEN before using internal endpoints')
    if not token or not hmac.compare_digest(token,settings.pipeline_token):
        raise HTTPException(401,'Invalid or missing X-Pipeline-Token')

async def run_fetch(max_per_feed, feed_names=None):
    if fetch_lock.locked():
        raise HTTPException(409,'A fetch is already running')
    async with fetch_lock:
        return await fetch_once(settings,max_per_feed,feed_names)

async def scheduled_fetch():
    try:
        result = await run_fetch(settings.fetch_max_per_feed)
        try:
            from .scheduled import ScheduledTask
            with SessionLocal() as db:
                task = db.scalar(select(ScheduledTask).where(ScheduledTask.task_uid == 'apscheduler-rss-fetch'))
                if task is None:
                    task = ScheduledTask(task_uid='apscheduler-rss-fetch', name='rss-fetch', enabled=True)
                    db.add(task)
                task.last_run_at = utcnow()
                task.last_result = {
                    'fetched': result.get('fetched', 0),
                    'created': result.get('created', 0),
                    'merged': result.get('merged', 0),
                    'existing_urls': result.get('existing_urls', 0),
                    'error_count': len(result.get('errors', [])),
                    'feed_success_count': len(result.get('feeds', [])),
                }
                db.commit()
        except Exception:
            logger.exception('Could not persist APScheduler last_run_at metadata')
    except Exception:
        logger.exception('Scheduled fetch failed; the next interval will retry')

@asynccontextmanager
async def lifespan(app):
    init_db()
    scheduler = AsyncIOScheduler(timezone='UTC')
    if settings.scheduler_enabled:
        if settings.fetch_interval_minutes < 1:
            raise RuntimeError('FETCH_INTERVAL_MINUTES must be >= 1')
        scheduler.add_job(scheduled_fetch,'interval',minutes=settings.fetch_interval_minutes,
                          id='rss-fetch',max_instances=1,coalesce=True,misfire_grace_time=60)
        scheduler.start()
        logger.info('RSS scheduler enabled every %s minutes',settings.fetch_interval_minutes)
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)

app = FastAPI(title='NewsWire Backend',version='2.1.0',lifespan=lifespan,
              description='Non-personalized multi-desk RSS aggregation. No external LLM API. All timestamps are UTC.')
if settings.cors_origins:
    app.add_middleware(CORSMiddleware,allow_origins=[s.strip() for s in settings.cors_origins.split(',') if s.strip()],
                       allow_methods=['GET'],allow_headers=['Content-Type'])
DB: TypeAlias = Annotated[Session, Depends(get_db)]
Internal = [Depends(require_pipeline_token)]


def _to_naive_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def keywords(value: str | None) -> list[str]:
    if not value:
        return []
    result = list(dict.fromkeys(s.strip() for s in value.split(',') if s.strip()))
    if len(result) > 20 or any(len(s) > 100 for s in result):
        raise HTTPException(422,'At most 20 keywords, each at most 100 characters')
    return result

def searchable():
    # JSON is cast only for broad keyword search; exact tag filtering below uses membership.
    return func.coalesce(News.title,'') + ' ' + func.coalesce(News.content,'') + ' ' + cast(News.summary_bullets,Text) + ' ' + cast(News.sub_tags,Text) + ' ' + cast(News.entities,Text)

def keyword_condition(db:Session,term:str):
    conditions = [searchable().icontains(term,autoescape=True)]
    if db.bind.dialect.name == 'sqlite':
        # ORM JSON may contain escaped Unicode: search decoded elements, not only JSON text.
        for index,column in enumerate((News.summary_bullets,News.sub_tags,News.entities)):
            values = func.json_each(column).table_valued('key','value').alias(f'keyword_{index}')
            conditions.append(select(1).select_from(values).where(values.c.value.icontains(term,autoescape=True)).exists())
    return or_(*conditions)

def tag_condition(db:Session,tag:str):
    dialect = db.bind.dialect.name
    if dialect == 'sqlite':
        tags = func.json_each(News.sub_tags).table_valued('key','value').alias('subtag')
        entities = func.json_each(News.entities).table_valued('key','value').alias('entity')
        return or_(select(1).select_from(tags).where(func.lower(tags.c.value)==tag.lower()).exists(),
                   select(1).select_from(entities).where(func.lower(entities.c.value)==tag.lower()).exists())
    if dialect == 'mysql':
        return text(
            "(EXISTS ("
            "SELECT 1 FROM JSON_TABLE(news.sub_tags, '$[*]' COLUMNS (val VARCHAR(255) PATH '$')) AS jt_tag "
            "WHERE LOWER(jt_tag.val) = LOWER(:tag_filter)"
            ") OR EXISTS ("
            "SELECT 1 FROM JSON_TABLE(news.entities, '$[*]' COLUMNS (val VARCHAR(255) PATH '$')) AS jt_ent "
            "WHERE LOWER(jt_ent.val) = LOWER(:tag_filter)"
            "))"
        ).bindparams(bindparam('tag_filter', value=tag, unique=True))
    # Lean column-only fallback for other SQL dialects (never loads News.content).
    needle = tag.casefold()
    rows = db.execute(select(News.id, News.sub_tags, News.entities).where(News.status=='processed'))
    ids = [row_id for row_id, sub_tags, entities in rows
           if needle in {s.casefold() for s in (sub_tags or []) + (entities or [])}]
    return News.id.in_(ids)

@app.get('/health',tags=['Operations'])
def health(db:DB):
    db.execute(select(1))
    return {'status':'ok','scheduler_enabled':settings.scheduler_enabled,'external_llm':False}

@app.get('/api/news',response_model=NewsPage,tags=['News'])
def list_news(db:DB, category:Category | None=None, importance:str | None=None,
              tag:Annotated[str | None, Query(max_length=100)]=None,
              include_keywords:str | None=None,exclude_keywords:str | None=None,
              lang:Literal['zh-Hant','en'] | None=None,
              since:datetime | None=None,until:datetime | None=None,
              media_name:Annotated[str | None, Query(max_length=255)]=None,
              min_sources:Annotated[int | None, Query(ge=1,le=50)]=None,
              page:int=Query(1,ge=1),limit:int=Query(20,ge=1,le=100)):
    conditions = [News.status=='processed']
    if category:
        conditions.append(News.primary_category == category.value)
    if importance:
        levels = keywords(importance)
        if not levels or set(levels)-{'P0','P1','P2','P3'}:
            raise HTTPException(422,'importance must be comma-separated P0,P1,P2,P3')
        conditions.append(News.importance_level.in_(levels))
    if tag:
        conditions.append(tag_condition(db,tag.strip()))
    since_utc = _to_naive_utc(since) if since is not None else None
    until_utc = _to_naive_utc(until) if until is not None else None
    if since_utc is not None and until_utc is not None and since_utc > until_utc:
        raise HTTPException(422,'since must be earlier than or equal to until')
    if since_utc is not None:
        conditions.append(News.fetched_at >= since_utc)
    if until_utc is not None:
        conditions.append(News.fetched_at <= until_utc)
    if media_name and media_name.strip():
        needle = media_name.strip()
        src_match = select(1).where(
            RelatedSource.news_id == News.id,
            RelatedSource.media_name.icontains(needle, autoescape=True),
        ).exists()
        conditions.append(or_(News.media_name.icontains(needle, autoescape=True), src_match))
    if min_sources is not None:
        source_counts = (
            select(RelatedSource.news_id)
            .group_by(RelatedSource.news_id)
            .having(func.count(RelatedSource.id) >= min_sources)
        )
        conditions.append(News.id.in_(source_counts))
    include, exclude = keywords(include_keywords), keywords(exclude_keywords)
    # White-list terms OR; black-list terms exclude any match; both groups combine AND.
    if include:
        conditions.append(or_(*(keyword_condition(db,term) for term in include)))
    if exclude:
        conditions.append(and_(*(~keyword_condition(db,term) for term in exclude)))
    total = db.scalar(select(func.count()).select_from(News).where(*conditions))
    stmt = select(News).where(*conditions).order_by(News.fetched_at.desc(),News.id.desc()).offset((page-1)*limit).limit(limit)
    rows = list(db.scalars(stmt))
    if lang is not None and rows:
        from .translation_cache import load_translations
        cache = load_translations(db, rows, lang)
        localized_items = []
        for row in rows:
            item_data = NewsOut.model_validate(row).model_dump()
            tr = cache.get(row.id)
            if isinstance(tr, dict):
                t_title = tr.get('title')
                t_bullets = tr.get('summary_bullets')
                if (isinstance(t_title, str) and t_title.strip()
                        and isinstance(t_bullets, list) and len(t_bullets) == 3
                        and all(isinstance(b, str) and b.strip() for b in t_bullets)):
                    item_data['title'] = t_title
                    item_data['summary_bullets'] = list(t_bullets)
            localized_items.append(NewsOut.model_validate(item_data))
        return {'items': localized_items, 'total': total, 'page': page, 'limit': limit}
    return {'items': rows, 'total': total, 'page': page, 'limit': limit}

@app.get('/api/news/{news_id}',response_model=NewsDetail,tags=['News'])
def news_detail(news_id:int,db:DB):
    item = db.scalar(select(News).where(News.id==news_id,News.status=='processed'))
    if not item:
        raise HTTPException(404,'Processed news not found')
    result = NewsDetail.model_validate(item)
    if not settings.public_full_text:
        result.content = ''
    return result

@app.get('/api/tags/trending',tags=['Tags'])
def trending(db:DB):
    cutoff = utcnow()-timedelta(hours=24)
    rows = db.execute(select(News.sub_tags,News.entities).where(News.status=='processed',News.fetched_at>=cutoff))
    counts = Counter()
    for sub_tags,entities in rows:
        counts.update(set(sub_tags + entities))
    items = sorted(counts.items(),key=lambda pair:(-pair[1],pair[0]))[:20]
    return {'window_hours':24,'time_basis':'fetched_at','items':[{'tag':tag,'count':count} for tag,count in items]}

@app.post('/api/pipeline/fetch',dependencies=Internal,tags=['Pipeline'])
async def fetch_news(request:FetchRequest=FetchRequest()):
    if request.feed_names is not None:
        available = {f.name for f in settings.feeds()}
        if not request.feed_names or set(request.feed_names)-available:
            raise HTTPException(422,{'message':'Use configured feed names only','allowed':sorted(available)})
    return await run_fetch(request.max_per_feed,request.feed_names)

@app.get('/api/pipeline/pending',response_model=list[PendingOut],dependencies=Internal,tags=['Pipeline'])
def pending_news(db:DB,after_id:int=Query(0,ge=0),limit:int=Query(100,ge=1,le=500)):
    return list(db.scalars(select(News).where(News.status=='pending',News.id>after_id).order_by(News.id).limit(limit)))

@app.post('/api/pipeline/batch_update',response_model=BatchResult,dependencies=Internal,tags=['Pipeline'])
def update_batch(analyses:list[AnalysisUpdate],db:DB):
    if not analyses or len(analyses)>500:
        raise HTTPException(422,'Batch must contain 1..500 items')
    try:
        return batch_update(db,analyses)
    except BatchError as exc:
        raise HTTPException(exc.status_code,exc.detail) from exc

@app.post('/api/pipeline/process_local',dependencies=Internal,tags=['Pipeline'])
def local_processing(limit:int=Query(100,ge=1,le=500)):
    return process_locally(limit)

@app.get('/_app/health',include_in_schema=False)
def deployment_health(db:DB):
    db.execute(select(1))
    return {'status':'ok','external_llm':False,'database':db.bind.dialect.name}

# Route imports follow API definitions to avoid a circular import in SSR query helpers.
from .scheduled import router as scheduled_router
from .website import router as website_router, error_page
app.include_router(scheduled_router)
app.include_router(website_router)
app.mount('/assets',StaticFiles(directory=Path(__file__).parent/'static'),name='assets')

@app.exception_handler(StarletteHTTPException)
async def http_error(request:Request,exc:StarletteHTTPException):
    if request.url.path.startswith(('/api/','/assets/')) or request.url.path in {'/health','/_app/health','/openapi.json'}:
        return JSONResponse({'detail':exc.detail},status_code=exc.status_code,headers=exc.headers)
    return error_page(request,exc.status_code,str(exc.detail))
