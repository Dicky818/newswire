import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from app.models import Base, News
from app import pipeline, main


def test_local_processing_commits_valid_and_keeps_short_pending(monkeypatch):
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions=sessionmaker(bind=engine,expire_on_commit=False)
    monkeypatch.setattr(pipeline,'SessionLocal',sessions)
    with sessions() as db:
        db.add(News(title='NVIDIA shares rose after quarterly earnings',url='https://example.com/valid',media_name='Test',content='NVIDIA shares rose after the quarterly earnings announcement. Revenue increased compared with last year. The company said its guidance was unchanged.'))
        db.add(News(title='Short update',url='https://example.com/short',media_name='Test',content='Only a headline.'))
        db.commit()
    result=pipeline.process_locally(100)
    assert result['updated']==1
    assert len(result['skipped'])==1
    with sessions() as db:
        valid=db.scalar(select(News).where(News.url=='https://example.com/valid'))
        short=db.scalar(select(News).where(News.url=='https://example.com/short'))
        assert valid.status=='processed'
        assert valid.processed_by=='local_rules'
        assert valid.primary_category=='Stock Market'
        assert valid.related_tickers==['NVDA']
        assert len(valid.summary_bullets)==3
        assert short.status=='pending'
    engine.dispose()

@pytest.mark.parametrize('enabled',[True,False])
@pytest.mark.asyncio
async def test_scheduler_lifecycle_and_single_instance_settings(monkeypatch,enabled):
    events=[]
    class Scheduler:
        running=False
        def __init__(self,**kwargs):
            assert kwargs['timezone']=='UTC'
        def add_job(self,fn,trigger,**kwargs):
            events.append(('job',trigger,kwargs))
        def start(self):
            self.running=True
            events.append(('start',))
        def shutdown(self,**kwargs):
            events.append(('shutdown',kwargs))
            self.running=False
    monkeypatch.setattr(main,'AsyncIOScheduler',Scheduler)
    monkeypatch.setattr(main,'init_db',lambda:events.append(('db',)))
    monkeypatch.setattr(main.settings,'scheduler_enabled',enabled)
    async with main.lifespan(main.app):
        assert events[0]==('db',)
        if enabled:
            job=next(e for e in events if e[0]=='job')
            assert job[1]=='interval'
            assert job[2]['max_instances']==1
            assert job[2]['coalesce'] is True
            assert job[2]['minutes']==main.settings.fetch_interval_minutes
    assert any(e[0]=='shutdown' for e in events)==enabled
