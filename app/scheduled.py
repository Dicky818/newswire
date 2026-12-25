"""Platform scheduling is independent of server lifetime; no database proxy or LLM.
The scheduler ticket authenticates only this HTTP callback, not public queries.
"""
import hmac
import os
import logging
from datetime import datetime
from typing import Annotated
import httpx
import jwt
from fastapi import APIRouter, Request, HTTPException, Depends
from sqlalchemy import String, JSON, DateTime, select
from sqlalchemy.orm import Mapped, mapped_column, Session
from .models import Base, utcnow
from .database import get_db

logger = logging.getLogger(__name__)
router = APIRouter()

class ScheduledTask(Base):
    __tablename__ = 'scheduled_tasks'
    task_uid: Mapped[str] = mapped_column(String(128),primary_key=True)
    name: Mapped[str] = mapped_column(String(100),nullable=False)
    enabled: Mapped[bool] = mapped_column(default=True,nullable=False)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_result: Mapped[dict | None] = mapped_column(JSON)


def verify_generic_scheduler_token(request: Request) -> str | None:
    """Authenticate standard cron callers (GitHub Actions / Cloud Scheduler).

    Returns task_uid ('generic-rss-fetch') when a valid generic token header is
    presented, None when no generic token header was supplied, or raises 401/503.
    """
    header_token = (request.headers.get('x-scheduler-token') or '').strip()
    auth_header = (request.headers.get('authorization') or '').strip()
    bearer_token = ''
    if auth_header.lower().startswith('bearer '):
        bearer_token = auth_header[7:].strip()
    presented = header_token or bearer_token
    if not presented:
        return None
    expected = (os.getenv('SCHEDULER_TOKEN') or '').strip()
    if not expected:
        raise HTTPException(503, 'SCHEDULER_TOKEN is not configured')
    if not hmac.compare_digest(presented, expected):
        raise HTTPException(401, 'Invalid scheduler token')
    return 'generic-rss-fetch'


async def scheduled_identity(request:Request) -> str:
    token = request.cookies.get('app_session_id')
    secret, project = os.getenv('MANUS_JWT_SECRET'), os.getenv('MANUS_PROJECT_ID')
    if not secret or not project:
        raise HTTPException(503,'Scheduled authentication is not configured')
    if not token:
        raise HTTPException(401,'Missing scheduler ticket')
    try:
        claims = jwt.decode(token,secret,algorithms=['HS256'],options={'require':['exp','appId','openId']})
        if claims['appId'] != project or not str(claims['openId']).startswith('cron_'):
            raise ValueError('Invalid scheduler identity')
    except (jwt.PyJWTError,ValueError):
        raise HTTPException(401,'Invalid scheduler ticket') from None
    auth_url = os.getenv('MANUS_OAUTH_API_URL','')
    if not auth_url:
        raise HTTPException(503,'Scheduler identity service unavailable')
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            result = await client.post(auth_url.rstrip('/') + '/webdev.v1.WebDevAuthPublicService/GetUserInfoWithJwt',
                                       json={'jwt_token':token,'project_id':project})
            result.raise_for_status()
            data = result.json()
        if data.get('projectId') != project or not str(data.get('openId','')).startswith('cron_') or not data.get('taskUid'):
            raise ValueError('Invalid scheduler identity response')
        return str(data['taskUid'])
    except (httpx.HTTPError,ValueError,KeyError):
        raise HTTPException(401,'Could not verify scheduler identity') from None

@router.post('/api/scheduled/rss',include_in_schema=False)
async def scheduled_rss(request:Request,db:Annotated[Session,Depends(get_db)]):
    generic_uid = verify_generic_scheduler_token(request)
    if generic_uid is not None:
        task_uid = generic_uid
        task = db.scalar(select(ScheduledTask).where(ScheduledTask.task_uid==task_uid))
        if task is None:
            task = ScheduledTask(task_uid=task_uid, name='rss-fetch', enabled=True)
            db.add(task)
            db.flush()
        elif not task.enabled or task.name != 'rss-fetch':
            raise HTTPException(403,'Unregistered schedule')
    else:
        task_uid = await scheduled_identity(request)
        task = db.scalar(select(ScheduledTask).where(ScheduledTask.task_uid==task_uid,ScheduledTask.enabled==True))
        if not task or task.name != 'rss-fetch':
            raise HTTPException(403,'Unregistered schedule')
    # End the read transaction before bounded network work. The ingest acquires a DB write lock.
    db.commit()
    from .main import run_fetch, settings
    try:
        # run_fetch owns ingestion AND optional local processing. Do not process
        # again here or publish a refresh timestamp before both phases finish.
        result = await run_fetch(settings.fetch_max_per_feed)
    except HTTPException:
        raise
    except Exception:
        logger.error('Scheduled RSS update did not complete')
        raise HTTPException(503, 'News update could not complete; retry later') from None
    if not result.get('feeds') and any(error.get('stage') == 'feed' for error in result.get('errors',[])):
        raise HTTPException(503,'All RSS feeds failed; retry later')
    safe_result = {key:result[key] for key in ('fetched','created','merged','existing_urls')}
    safe_result['error_count'] = len(result.get('errors',[]))
    safe_result['feed_success_count'] = len(result.get('feeds',[]))
    safe_result['feed_failure_count'] = sum(error.get('stage') == 'feed' for error in result.get('errors',[]))
    processing = result.get('local_processing') or {}
    safe_result['processed_updated'] = processing.get('updated',0)
    safe_result['processing_skipped_count'] = len(processing.get('skipped',[]))
    safe_result['fetch_interval_minutes'] = settings.fetch_interval_minutes
    if 'translations' in result:
        translations = result.get('translations') or {}
        safe_result['translations_updated'] = translations.get('updated',0)
        safe_result['translations_failed_count'] = len(translations.get('failed',[]))
        safe_result['translations_deferred_count'] = translations.get('deferred',0)
    task.last_run_at = utcnow()
    task.last_result = safe_result
    db.commit()
    logger.info('Scheduled RSS ingest completed: %s',safe_result)
    return safe_result
