import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool
from app.main import app, get_db
from app.models import Base, News

@pytest.mark.parametrize('field', ['sub_tags','entities','summary_bullets'])
def test_chinese_json_keyword_include_and_exclude(field):
    # Default ASCII-escaped serializer deliberately exercises old database rows.
    engine=create_engine('sqlite://',connect_args={'check_same_thread':False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    values={'sub_tags':['technology','industry'],'entities':['Example'],'summary_bullets':['First sentence.','Second sentence.','Third sentence.']}
    values[field]=['半導體'] if field=='entities' else (['半導體','industry'] if field=='sub_tags' else ['半導體研究取得進展。','Second sentence.','Third sentence.'])
    with Session(engine) as db:
        db.add(News(title='English headline',content='English body only.',url='https://example.com/u',media_name='Test',status='processed',primary_category='Semiconductors & AI',importance_level='P2',market_sentiment=None,related_tickers=None,**values))
        db.commit()
    def override():
        with Session(engine) as db:
            yield db
    previous=app.dependency_overrides.copy()
    app.dependency_overrides[get_db]=override
    client=TestClient(app)  # No context manager: do not run production lifespan/init_db.
    try:
        included=client.get('/api/news',params={'include_keywords':'半導體'})
        assert included.status_code==200
        assert included.json()['total']==1
        excluded=client.get('/api/news',params={'exclude_keywords':'半導體'})
        assert excluded.status_code==200
        assert excluded.json()['total']==0
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous)
        engine.dispose()
