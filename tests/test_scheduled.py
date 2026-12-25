import os
import time
import jwt
import pytest
from starlette.requests import Request
from fastapi import HTTPException
from app.scheduled import scheduled_identity


def request_with_token(token=None):
    headers=[] if token is None else [(b'cookie',f'app_session_id={token}'.encode())]
    return Request({'type':'http','method':'POST','path':'/api/scheduled/rss','headers':headers})

@pytest.mark.asyncio
async def test_missing_scheduler_ticket(monkeypatch):
    monkeypatch.setenv('MANUS_JWT_SECRET','test-secret-which-is-at-least-32-bytes')
    monkeypatch.setenv('MANUS_PROJECT_ID','project_test')
    with pytest.raises(HTTPException) as exc:
        await scheduled_identity(request_with_token())
    assert exc.value.status_code==401

@pytest.mark.parametrize('override',[{'appId':'different'},{'openId':'ordinary_user'},{'exp':1}])
@pytest.mark.asyncio
async def test_reject_wrong_project_user_or_expiry(monkeypatch,override):
    secret='test-secret-which-is-at-least-32-bytes'
    monkeypatch.setenv('MANUS_JWT_SECRET',secret)
    monkeypatch.setenv('MANUS_PROJECT_ID','project_test')
    claims={'appId':'project_test','openId':'cron_test','exp':int(time.time())+60}
    claims.update(override)
    token=jwt.encode(claims,secret,algorithm='HS256')
    with pytest.raises(HTTPException) as exc:
        await scheduled_identity(request_with_token(token))
    assert exc.value.status_code==401


@pytest.mark.asyncio
async def test_total_feed_outage_is_retryable(monkeypatch):
    from unittest.mock import Mock
    from types import SimpleNamespace
    from app import scheduled, main
    task=SimpleNamespace(name='rss-fetch',last_run_at=None,last_result=None)
    db=SimpleNamespace(scalar=Mock(return_value=task),commit=Mock())
    async def identity(request): return 'registered-task'
    async def fetch(limit):
        return {'fetched':0,'created':0,'merged':0,'existing_urls':0,'feeds':[],
                'errors':[{'stage':'feed','error':'Temporary outage'}]}
    monkeypatch.setattr(scheduled,'scheduled_identity',identity)
    monkeypatch.setattr(main,'run_fetch',fetch)
    with pytest.raises(HTTPException) as exc:
        await scheduled.scheduled_rss(request_with_token(),db)
    assert exc.value.status_code==503
    assert task.last_run_at is None


@pytest.mark.asyncio
async def test_successful_empty_feed_and_article_fallback_are_not_failures(monkeypatch):
    from unittest.mock import Mock
    from types import SimpleNamespace
    from app import scheduled, main
    task=SimpleNamespace(name='rss-fetch',last_run_at=None,last_result=None)
    db=SimpleNamespace(scalar=Mock(return_value=task),commit=Mock())
    async def identity(request): return 'registered-task'
    async def fetch(limit):
        return {'fetched':0,'created':0,'merged':0,'existing_urls':0,'feeds':[{'name':'BBC'}],
                'errors':[{'stage':'article','error':'RSS fallback'}]}
    monkeypatch.setattr(scheduled,'scheduled_identity',identity)
    monkeypatch.setattr(main,'run_fetch',fetch)
    result=await scheduled.scheduled_rss(request_with_token(),db)
    assert result['fetched']==0
    assert result['error_count']==1
    assert task.last_run_at is not None
    assert db.commit.call_count==2


def request_with_headers(headers):
    encoded = [(k.lower().encode(), v.encode()) for k, v in headers.items()]
    return Request({'type': 'http', 'method': 'POST', 'path': '/api/scheduled/rss', 'headers': encoded})


@pytest.mark.asyncio
async def test_generic_scheduler_token_auth_states(monkeypatch):
    from unittest.mock import Mock
    from types import SimpleNamespace
    from app import scheduled, main

    monkeypatch.delenv('SCHEDULER_TOKEN', raising=False)
    with pytest.raises(HTTPException) as exc:
        scheduled.verify_generic_scheduler_token(request_with_headers({'X-Scheduler-Token': 'abc'}))
    assert exc.value.status_code == 503

    monkeypatch.setenv('SCHEDULER_TOKEN', 'super-secret-cron-token')
    with pytest.raises(HTTPException) as exc:
        scheduled.verify_generic_scheduler_token(request_with_headers({'X-Scheduler-Token': 'wrong'}))
    assert exc.value.status_code == 401

    assert scheduled.verify_generic_scheduler_token(
        request_with_headers({'Authorization': 'Bearer super-secret-cron-token'})
    ) == 'generic-rss-fetch'

    task = SimpleNamespace(task_uid='generic-rss-fetch', name='rss-fetch', enabled=True, last_run_at=None, last_result=None)
    db = SimpleNamespace(scalar=Mock(return_value=task), commit=Mock(), add=Mock(), flush=Mock())

    async def fetch(limit):
        return {'fetched': 2, 'created': 1, 'merged': 1, 'existing_urls': 0, 'feeds': [{'name': 'BBC'}], 'errors': []}

    monkeypatch.setattr(main, 'run_fetch', fetch)
    result = await scheduled.scheduled_rss(request_with_headers({'X-Scheduler-Token': 'super-secret-cron-token'}), db)
    assert result['fetched'] == 2
    assert result['created'] == 1
    assert task.last_run_at is not None
    assert db.commit.call_count == 2

