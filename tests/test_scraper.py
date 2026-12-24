import pytest
from app.scraper import clean_rss_text, canonical_url, check_public_url, Scraper
from app.config import Settings, FeedConfig

@pytest.mark.parametrize('raw,expected',[
    ('Shares recovered during trading.','Shares recovered during trading.'),
    ('政府宣布新政策。','政府宣布新政策。'),
    ('Growth &amp; inflation','Growth & inflation'),
    ('<p>政府宣布新政策。</p>','政府宣布新政策。'),
    ('',''),
])
def test_rss_cleanup(raw,expected):
    assert clean_rss_text(raw)==expected

@pytest.mark.parametrize('url',[
    'http://127.0.0.1/a','http://169.254.169.254/latest/meta-data',
    'http://[::1]/a','file:///etc/passwd','https://example.com:9000',
    'https://username:password@example.com/'
])
@pytest.mark.asyncio
async def test_private_or_unsupported_destination(url):
    with pytest.raises(ValueError):
        await check_public_url(url)

def test_canonical_tracking():
    assert canonical_url('https://EXAMPLE.com/a?utm_source=x&gclid=y&id=1#part')=='https://example.com/a?id=1'

@pytest.mark.asyncio
async def test_one_broken_feed_does_not_lose_good_feed(monkeypatch):
    settings=Settings(_env_file=None)
    feeds=[FeedConfig(name=n,media_name=n,url=f'https://example.com/{n}',category_hint='Geopolitics') for n in ['bad','good']]
    rss=b'<rss version="2.0"><channel><title>Test</title><item><title>A policy was announced</title><link>https://example.com/article</link><description>Government announced a policy. It applies next year. Parliament will review the changes.</description></item></channel></rss>'
    async def download(self,client,url):
        if url.endswith('/bad'):raise ValueError('source unavailable')
        if url.endswith('/article'):raise ValueError('article unavailable')
        return rss
    async def permitted(self,client,url):return True
    async def public(url):return None
    monkeypatch.setattr(Scraper,'download',download)
    monkeypatch.setattr(Scraper,'permitted',permitted)
    monkeypatch.setattr('app.scraper.check_public_url',public)
    result=await Scraper(settings).collect(feeds,2)
    assert len(result.articles)==1
    assert result.articles[0].content_origin=='rss'
    assert result.articles[0].content.startswith('Government announced')
    assert any(e['feed']=='bad' and e['stage']=='feed' for e in result.errors)
