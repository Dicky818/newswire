"""Bounded, asynchronous RSS retrieval; article extraction runs off the event loop.
No external LLM calls. Configured feeds are trusted operator input, not API input.
"""
import asyncio
from dataclasses import dataclass, asdict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import ipaddress
import logging
import re
import socket
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from urllib.robotparser import RobotFileParser

import feedparser
import httpx
import trafilatura
from .config import Settings, FeedConfig

logger = logging.getLogger(__name__)
USER_AGENT = 'NewsWireCrawler/1.0 (+https://github.com/Dicky818/newswire; RSS aggregation)'

@dataclass
class ScrapedArticle:
    title: str
    url: str
    media_name: str
    content: str
    content_origin: str
    published_at: datetime | None
    feed_name: str

@dataclass
class ScrapeResult:
    articles: list[ScrapedArticle]
    errors: list[dict]
    feeds: list[dict]

def clean_rss_text(raw: str) -> str:
    if not raw:
        return ''
    if not re.search(r'</?[A-Za-z][^>]*>', raw):
        return unescape(raw).strip()
    # html2txt expects a document, not an isolated inline fragment.
    return trafilatura.html2txt('<html><body>' + raw + '</body></html>').strip()

TRACKING_EXACT = {'fbclid', 'gclid', 'ref', 'ocid'}

def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    params = [(k,v) for k,v in parse_qsl(parts.query, keep_blank_values=True)
              if not k.lower().startswith(('utm_', 'syn-', 'at_')) and k.lower() not in TRACKING_EXACT]
    return urlunsplit((parts.scheme.lower(),parts.netloc.lower(),parts.path or '/',urlencode(params),''))

async def check_public_url(url: str):
    parts = urlsplit(url)
    if parts.scheme not in {'http','https'} or not parts.hostname or parts.username or parts.password:
        raise ValueError('Only public http(s) URLs without credentials are allowed')
    if parts.port not in {None,80,443}:
        raise ValueError('Non-standard destination port is not allowed')
    addresses = await asyncio.to_thread(socket.getaddrinfo, parts.hostname, parts.port or (443 if parts.scheme == 'https' else 80), type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError('Private, loopback or non-global destination blocked')

class Scraper:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.semaphore = asyncio.Semaphore(settings.http_concurrency)
        self.robots: dict[str, RobotFileParser] = {}
        self.robots_lock = asyncio.Lock()

    async def download(self, client: httpx.AsyncClient, url: str) -> bytes:
        for _ in range(6):
            await check_public_url(url)
            async with self.semaphore:
                async with client.stream('GET',url) as response:
                    if response.is_redirect:
                        url = urljoin(url,response.headers['location'])
                        continue
                    response.raise_for_status()
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > self.settings.max_response_bytes:
                            raise ValueError('Response exceeds configured byte limit')
                    return bytes(chunks)
        raise ValueError('Too many redirects')

    async def permitted(self, client, url):
        parts = urlsplit(url)
        origin = f'{parts.scheme}://{parts.netloc}'
        async with self.robots_lock:
            if origin not in self.robots:
                parser = RobotFileParser(origin + '/robots.txt')
                try:
                    data = await self.download(client, origin + '/robots.txt')
                    parser.parse(data.decode('utf-8', errors='replace').splitlines())
                except httpx.HTTPStatusError as exc:
                    # Missing robots means no declared rules; 401/403 deny; server failures deny.
                    parser.parse(['User-agent: *', 'Disallow: /'] if exc.response.status_code != 404 else [])
                except Exception:
                    parser.parse(['User-agent: *', 'Disallow: /'])
                self.robots[origin] = parser
        return self.robots[origin].can_fetch(USER_AGENT,url)

    async def collect(self, feeds: list[FeedConfig], max_per_feed: int) -> ScrapeResult:
        errors, feed_stats = [], []
        async with httpx.AsyncClient(timeout=self.settings.http_timeout_seconds,
                                    headers={'User-Agent':USER_AGENT}, follow_redirects=False,
                                    limits=httpx.Limits(max_connections=self.settings.http_concurrency)) as client:
            async def read_feed(feed):
                try:
                    raw = await self.download(client,str(feed.url))
                    parsed = await asyncio.to_thread(feedparser.parse, raw)
                    if not parsed.entries:
                        raise ValueError('No RSS/Atom entries found')
                    entries = parsed.entries[:max_per_feed]
                    feed_stats.append({'name':feed.name,'feed_title':parsed.feed.get('title',''), 'entries_available':len(parsed.entries),'selected':len(entries)})
                except Exception as exc:
                    errors.append({'feed':feed.name,'stage':'feed','error':str(exc)})
                    return []
                async def article(entry):
                    url = entry.get('link','')
                    title = str(entry.get('title','')).strip()
                    if not title or not url:
                        errors.append({'feed':feed.name,'stage':'entry','error':'Missing title or URL'})
                        return None
                    try:
                        url = canonical_url(url)
                        # MySQL's utf8mb4 unique URL index has a 3072-byte limit.
                        # Never truncate identity fields into a different article URL.
                        if len(url) > 768 or len(title) > 1000 or len(feed.media_name) > 255:
                            raise ValueError('Article URL, title or media name exceeds the persistent field limit')
                        await check_public_url(url)
                    except Exception as exc:
                        errors.append({'feed':feed.name,'stage':'url','url':url,'error':str(exc)})
                        return None
                    fallback = entry.get('summary','')
                    if entry.get('content'):
                        fallback = entry['content'][0].get('value',fallback)
                    rss_text = await asyncio.to_thread(clean_rss_text, fallback)
                    text, origin = rss_text or '', 'rss'
                    try:
                        if not await self.permitted(client,url):
                            raise ValueError('robots.txt disallows article extraction; RSS fallback used')
                        html = await self.download(client,url)
                        extracted = await asyncio.to_thread(trafilatura.extract, html, include_comments=False,
                                                            include_tables=False, favor_precision=True)
                        if extracted and len(extracted.strip()) >= 100:
                            text, origin = extracted.strip(), 'article'
                        else:
                            raise ValueError('Insufficient extractable article text; RSS fallback used')
                    except Exception as exc:
                        errors.append({'feed':feed.name,'stage':'article','url':url,'error':str(exc),'fallback':'rss'})
                    if not text.strip():
                        errors.append({'feed':feed.name,'stage':'content','url':url,'error':'No article or RSS content; skipped'})
                        return None
                    published = None
                    dt = entry.get('published_parsed') or entry.get('updated_parsed')
                    if dt:
                        import calendar
                        published = datetime.fromtimestamp(calendar.timegm(dt),timezone.utc).replace(tzinfo=None)
                    else:
                        try:
                            published = parsedate_to_datetime(entry.get('published','')).astimezone(timezone.utc).replace(tzinfo=None)
                        except (ValueError, TypeError, AttributeError):
                            pass
                    if len(text) > self.settings.max_content_chars:
                        errors.append({'feed':feed.name,'stage':'content_limit','url':url,
                                       'error':'Content truncated to configured MAX_CONTENT_CHARS',
                                       'original_chars':len(text),'stored_chars':self.settings.max_content_chars})
                    return ScrapedArticle(title=title[:1000],url=url,media_name=feed.media_name,
                                          content=text[:self.settings.max_content_chars],content_origin=origin,
                                          published_at=published,feed_name=feed.name)
                return [a for a in await asyncio.gather(*(article(e) for e in entries)) if a]
            groups = await asyncio.gather(*(read_feed(feed) for feed in feeds))
        # Feed configuration order, rather than network completion timing, determines ingest order.
        return ScrapeResult([a for group in groups for a in group],errors,feed_stats)
