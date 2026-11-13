import pytest
from app.config import Settings, FeedConfig
from app.scraper import Scraper

@pytest.mark.asyncio
async def test_oversized_rss_url_is_isolated_without_truncation(monkeypatch):
    url='https://example.com/'+('a'*800)
    rss=f'<rss version="2.0"><channel><title>Source</title><item><title>Valid title</title><link>{url}</link><description>RSS context</description></item></channel></rss>'.encode()
    scraper=Scraper(Settings.model_validate({'database_url':'sqlite://'}))
    async def download(client,url):
        return rss
    monkeypatch.setattr(scraper,'download',download)
    feed=FeedConfig.model_validate({'name':'test','media_name':'Source','url':'https://example.com/rss','category_hint':'Current Affairs'})
    result=await scraper.collect([feed],1)
    assert result.articles==[]
    assert result.errors[0]['url']==url
    assert 'persistent field limit' in result.errors[0]['error']
