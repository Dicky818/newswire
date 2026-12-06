#!/usr/bin/env python3
"""Crawl configured RSS feeds and build static data/news.json for GitHub Pages.

Reuses the repository's deterministic local analyzer (app.processor) without
calling any external LLM API. Preserves existing processed articles, applies
canonical URL and 24-hour TF-IDF deduplication (> 0.80), and omits raw full text
to respect PUBLIC_FULL_TEXT=false.
"""
from __future__ import annotations

import argparse
import asyncio
import calendar
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import ipaddress
import json
import logging
from pathlib import Path
import re
import socket
import sys
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.processor import InsufficientTextError, analyze_locally  # noqa: E402

logger = logging.getLogger("crawl_static_news")
USER_AGENT = "NewsWireCrawler/1.0 (+https://github.com/Dicky818/newswire; RSS aggregation)"
REPO_URL = "https://github.com/Dicky818/newswire"
VALID_CATEGORIES = {"Politics", "Finance", "Stock Market", "Engineering", "Current Affairs"}
VALID_IMPORTANCE = {"P0", "P1", "P2", "P3"}
VALID_SENTIMENT = {"利好", "利空", "中性"}


@dataclass
class FeedSpec:
    name: str
    media_name: str
    url: str
    category_hint: str


@dataclass
class RawArticle:
    title: str
    url: str
    media_name: str
    content: str
    content_origin: str
    published_at: str | None
    feed_name: str


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso_utc(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", urlencode(params), ""))


def safe_public_http_url(url: str | None) -> bool:
    if not url or any(ch.isspace() or ord(ch) < 32 for ch in url):
        return False
    try:
        parts = urlsplit(url)
        return (
            parts.scheme in {"http", "https"}
            and bool(parts.hostname)
            and not parts.username
            and not parts.password
            and parts.port in {None, 80, 443}
        )
    except ValueError:
        return False


async def check_public_url(url: str) -> None:
    if not safe_public_http_url(url):
        raise ValueError("Only public http(s) URLs without credentials are allowed")
    parts = urlsplit(url)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    addresses = await asyncio.to_thread(
        socket.getaddrinfo, parts.hostname, port, type=socket.SOCK_STREAM
    )
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Private, loopback or non-global destination blocked")


def clean_html_text(raw: str) -> str:
    if not raw:
        return ""
    if not re.search(r"</?[A-Za-z][^>]*>", raw):
        return unescape(raw).strip()
    try:
        import trafilatura

        extracted = trafilatura.html2txt("<html><body>" + raw + "</body></html>")
        if extracted:
            return extracted.strip()
    except Exception:
        pass
    stripped = re.sub(r"<[^>]+>", " ", raw)
    return re.sub(r"\s+", " ", unescape(stripped)).strip()


def parse_feed_bytes(raw: bytes) -> tuple[str, list[dict[str, Any]]]:
    try:
        import feedparser

        parsed = feedparser.parse(raw)
        entries = []
        for entry in parsed.entries:
            fallback = entry.get("summary", "")
            if entry.get("content"):
                fallback = entry["content"][0].get("value", fallback)
            published = None
            dt_struct = entry.get("published_parsed") or entry.get("updated_parsed")
            if dt_struct:
                published = iso_utc(datetime.fromtimestamp(calendar.timegm(dt_struct), tz=timezone.utc))
            elif entry.get("published") or entry.get("updated"):
                try:
                    dt = parsedate_to_datetime(entry.get("published") or entry.get("updated"))
                    published = iso_utc(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
                except Exception:
                    published = None
            entries.append(
                {
                    "title": str(entry.get("title", "")).strip(),
                    "link": str(entry.get("link", "")).strip(),
                    "summary": fallback or "",
                    "published_at": published,
                }
            )
        return str(parsed.feed.get("title", "")), entries
    except ImportError:
        root = ET.fromstring(raw)
        entries = []
        for item in root.findall(".//item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            summary = (item.findtext("description") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            published = None
            if pub_raw:
                try:
                    dt = parsedate_to_datetime(pub_raw)
                    published = iso_utc(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
                except Exception:
                    published = None
            entries.append(
                {"title": title, "link": link, "summary": summary, "published_at": published}
            )
        channel_title = (root.findtext(".//channel/title") or "").strip()
        return channel_title, entries


async def crawl_feeds(
    feeds: list[FeedSpec],
    *,
    max_per_feed: int = 10,
    timeout: float = 15.0,
    concurrency: int = 4,
    max_response_bytes: int = 3_000_000,
    max_content_chars: int = 50_000,
) -> tuple[list[RawArticle], list[dict[str, Any]], list[dict[str, Any]]]:
    import httpx

    try:
        import trafilatura
    except ImportError:
        trafilatura = None

    semaphore = asyncio.Semaphore(concurrency)
    robots_cache: dict[str, RobotFileParser] = {}
    robots_lock = asyncio.Lock()
    feed_statuses: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    async def download(client: httpx.AsyncClient, url: str) -> bytes:
        current = url
        for _ in range(6):
            await check_public_url(current)
            async with semaphore:
                async with client.stream("GET", current) as response:
                    if response.is_redirect and "location" in response.headers:
                        current = urljoin(current, response.headers["location"])
                        continue
                    response.raise_for_status()
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > max_response_bytes:
                            raise ValueError("Response exceeds byte limit")
                    return bytes(chunks)
        raise ValueError("Too many redirects")

    async def permitted(client: httpx.AsyncClient, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        async with robots_lock:
            if origin not in robots_cache:
                parser = RobotFileParser(origin + "/robots.txt")
                try:
                    data = await download(client, origin + "/robots.txt")
                    parser.parse(data.decode("utf-8", errors="replace").splitlines())
                except httpx.HTTPStatusError as exc:
                    parser.parse(["User-agent: *", "Disallow: /"] if exc.response.status_code != 404 else [])
                except Exception:
                    parser.parse(["User-agent: *", "Disallow: /"])
                robots_cache[origin] = parser
        return robots_cache[origin].can_fetch(USER_AGENT, url)

    async with httpx.AsyncClient(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=False,
        limits=httpx.Limits(max_connections=concurrency),
    ) as client:
        async def read_feed(feed: FeedSpec) -> list[RawArticle]:
            try:
                raw = await download(client, feed.url)
                feed_title, entries = await asyncio.to_thread(parse_feed_bytes, raw)
                if not entries:
                    raise ValueError("No RSS/Atom entries found")
                selected = entries[:max_per_feed]
            except Exception as exc:
                errors.append({"feed": feed.name, "stage": "feed", "error": str(exc)})
                feed_statuses.append(
                    {
                        "name": feed.name,
                        "media_name": feed.media_name,
                        "category_hint": feed.category_hint,
                        "status": "error",
                        "fetched": 0,
                    }
                )
                return []

            async def fetch_entry(entry: dict[str, Any]) -> RawArticle | None:
                title = entry["title"]
                link = entry["link"]
                if not title or not link:
                    return None
                try:
                    url = canonical_url(link)
                    if len(url) > 768 or len(title) > 1000 or len(feed.media_name) > 255:
                        raise ValueError("Field exceeds length limit")
                    await check_public_url(url)
                except Exception as exc:
                    errors.append({"feed": feed.name, "stage": "url", "error": str(exc)})
                    return None

                rss_text = await asyncio.to_thread(clean_html_text, entry["summary"])
                text, origin = rss_text, "rss"
                if trafilatura is not None:
                    try:
                        if await permitted(client, url):
                            html = await download(client, url)
                            extracted = await asyncio.to_thread(
                                trafilatura.extract,
                                html,
                                include_comments=False,
                                include_tables=False,
                                favor_precision=True,
                            )
                            if extracted and len(extracted.strip()) >= 100:
                                text, origin = extracted.strip(), "article"
                    except Exception:
                        # Fall back to RSS summary cleanly.
                        pass

                if not text.strip():
                    return None
                if len(text) > max_content_chars:
                    text = text[:max_content_chars]

                return RawArticle(
                    title=title,
                    url=url,
                    media_name=feed.media_name,
                    content=text,
                    content_origin=origin,
                    published_at=entry["published_at"],
                    feed_name=feed.name,
                )

            results = await asyncio.gather(*(fetch_entry(entry) for entry in selected))
            articles = [item for item in results if item is not None]
            feed_statuses.append(
                {
                    "name": feed.name,
                    "media_name": feed.media_name,
                    "feed_title": feed_title,
                    "category_hint": feed.category_hint,
                    "status": "ok",
                    "fetched": len(articles),
                }
            )
            return articles

        batches = await asyncio.gather(*(read_feed(feed) for feed in feeds))
        collected = [article for batch in batches for article in batch]
    return collected, feed_statuses, errors


def _validate_analysis(analysis: dict[str, Any]) -> dict[str, Any]:
    category = analysis.get("primary_category")
    if category not in VALID_CATEGORIES:
        raise ValueError(f"Invalid category: {category}")
    importance = analysis.get("importance_level")
    if importance not in VALID_IMPORTANCE:
        raise ValueError(f"Invalid importance: {importance}")
    bullets = [str(b).strip() for b in analysis.get("summary_bullets", []) if str(b).strip()]
    if len(bullets) != 3 or len(set(bullets)) != 3:
        raise ValueError("summary_bullets must have 3 distinct non-empty points")
    sub_tags = list(dict.fromkeys(str(t).strip() for t in analysis.get("sub_tags", []) if str(t).strip()))
    if not 2 <= len(sub_tags) <= 3:
        raise ValueError("sub_tags must have 2-3 distinct tags")
    entities = list(dict.fromkeys(str(e).strip() for e in analysis.get("entities", []) if str(e).strip()))[:30]
    sentiment = analysis.get("market_sentiment")
    if category in {"Finance", "Stock Market"}:
        if sentiment not in VALID_SENTIMENT:
            sentiment = "中性"
    else:
        sentiment = None
    tickers = analysis.get("related_tickers")
    if category == "Stock Market":
        tickers = list(dict.fromkeys(str(t).strip().upper() for t in (tickers or []) if str(t).strip()))
    else:
        tickers = None
    return {
        "primary_category": category,
        "sub_tags": sub_tags,
        "entities": entities,
        "importance_level": importance,
        "summary_bullets": bullets,
        "market_sentiment": sentiment,
        "related_tickers": tickers,
    }


def _dedup_signature(title: str, text: str) -> str:
    lead = " ".join(text.split())[:600]
    return f"{title} {lead}".strip()


def _find_similar_index(
    candidate_sig: str, recent_sigs: list[tuple[int, str]], threshold: float = 0.80
) -> int | None:
    if not recent_sigs or not candidate_sig:
        return None
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        corpus = [sig for _, sig in recent_sigs] + [candidate_sig]
        matrix = TfidfVectorizer(analyzer="char", ngram_range=(2, 5)).fit_transform(corpus)
        scores = cosine_similarity(matrix[-1], matrix[:-1])[0]
        best_pos = int(scores.argmax())
        if float(scores[best_pos]) > threshold:
            return recent_sigs[best_pos][0]
    except Exception:
        pass
    return None


def sanitize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Ensure every stored article conforms to the public read-only NewsOut contract."""
    sources = []
    seen_urls = set()
    for src in item.get("related_sources") or []:
        url = src.get("url")
        if url and url not in seen_urls:
            seen_urls.add(url)
            sources.append(
                {
                    "url": url,
                    "media_name": src.get("media_name") or item.get("media_name") or "",
                    "discovered_at": src.get("discovered_at") or item.get("fetched_at"),
                }
            )
    if item.get("url") and item["url"] not in seen_urls:
        sources.insert(
            0,
            {
                "url": item["url"],
                "media_name": item.get("media_name") or "",
                "discovered_at": item.get("fetched_at"),
            },
        )
    return {
        "id": int(item["id"]),
        "title": str(item["title"]),
        "url": str(item["url"]),
        "media_name": str(item["media_name"]),
        "content_origin": str(item.get("content_origin") or "rss"),
        "published_at": item.get("published_at"),
        "fetched_at": str(item["fetched_at"]),
        "updated_at": str(item.get("updated_at") or item["fetched_at"]),
        "status": "processed",
        "primary_category": str(item["primary_category"]),
        "sub_tags": list(item.get("sub_tags") or []),
        "entities": list(item.get("entities") or []),
        "summary_bullets": list(item.get("summary_bullets") or []),
        "importance_level": str(item.get("importance_level") or "P2"),
        "market_sentiment": item.get("market_sentiment"),
        "related_tickers": item.get("related_tickers"),
        "processed_by": str(item.get("processed_by") or "local_rules"),
        "related_sources": sources,
    }


def compute_trending(items: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    cutoff = now - timedelta(hours=24)
    counts: Counter[str] = Counter()
    for item in items:
        fetched = parse_iso_utc(item.get("fetched_at"))
        if fetched is None or fetched < cutoff:
            continue
        unique_terms = set(item.get("sub_tags") or []) | set(item.get("entities") or [])
        counts.update(t for t in unique_terms if t)
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:20]
    return {
        "window_hours": 24,
        "time_basis": "fetched_at",
        "items": [{"tag": tag, "count": count} for tag, count in ranked],
    }


def merge_and_process(
    existing_items: list[dict[str, Any]],
    raw_articles: list[RawArticle],
    *,
    now: datetime,
    dedup_threshold: float = 0.80,
    max_items: int = 200,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    items = [sanitize_item(item) for item in existing_items if item.get("status", "processed") == "processed"]
    next_id = max((item["id"] for item in items), default=0) + 1

    known_urls: set[str] = set()
    for item in items:
        known_urls.add(canonical_url(item["url"]))
        for src in item["related_sources"]:
            known_urls.add(canonical_url(src["url"]))

    cutoff_24h = now - timedelta(hours=24)
    recent_sigs: list[tuple[int, str]] = []
    for idx, item in enumerate(items):
        fetched = parse_iso_utc(item["fetched_at"])
        if fetched and fetched >= cutoff_24h:
            recent_sigs.append((idx, _dedup_signature(item["title"], " ".join(item["summary_bullets"]))))

    stats = {
        "fetched": len(raw_articles),
        "created": 0,
        "merged": 0,
        "existing_urls": 0,
        "processed_updated": 0,
        "skipped": 0,
    }

    for article in raw_articles:
        norm_url = canonical_url(article.url)
        if norm_url in known_urls:
            stats["existing_urls"] += 1
            continue

        sig = _dedup_signature(article.title, article.content)
        similar_idx = _find_similar_index(sig, recent_sigs, threshold=dedup_threshold)
        if similar_idx is not None:
            target = items[similar_idx]
            target["related_sources"].append(
                {
                    "url": article.url,
                    "media_name": article.media_name,
                    "discovered_at": iso_utc(now),
                }
            )
            known_urls.add(norm_url)
            stats["merged"] += 1
            continue

        try:
            raw_analysis = analyze_locally(next_id, article.title, article.content)
            analysis = _validate_analysis(raw_analysis)
        except (InsufficientTextError, ValueError):
            stats["skipped"] += 1
            continue

        now_iso = iso_utc(now)
        new_item = sanitize_item(
            {
                "id": next_id,
                "title": article.title,
                "url": article.url,
                "media_name": article.media_name,
                "content_origin": article.content_origin,
                "published_at": article.published_at,
                "fetched_at": now_iso,
                "updated_at": now_iso,
                "status": "processed",
                "processed_by": "local_rules",
                "related_sources": [
                    {
                        "url": article.url,
                        "media_name": article.media_name,
                        "discovered_at": now_iso,
                    }
                ],
                **analysis,
            }
        )
        items.append(new_item)
        recent_sigs.append((len(items) - 1, sig))
        known_urls.add(norm_url)
        next_id += 1
        stats["created"] += 1
        stats["processed_updated"] += 1

    items.sort(key=lambda item: (item["fetched_at"], item["id"]), reverse=True)
    items = items[:max_items]
    return items, stats


def load_existing_items(existing_path: Path | None, existing_url: str | None, seed_path: Path) -> list[dict[str, Any]]:
    if existing_url:
        try:
            import httpx

            with httpx.Client(timeout=10.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
                resp = client.get(existing_url)
                if resp.status_code == 200:
                    payload = resp.json()
                    if isinstance(payload, dict) and isinstance(payload.get("items"), list) and payload["items"]:
                        logger.info("Loaded %d existing items from %s", len(payload["items"]), existing_url)
                        return payload["items"]
        except Exception as exc:
            logger.warning("Could not load existing feed from %s: %s", existing_url, exc)

    for candidate in (existing_path, seed_path):
        if candidate and candidate.is_file():
            try:
                payload = json.loads(candidate.read_text(encoding="utf-8"))
                if isinstance(payload, dict) and isinstance(payload.get("items"), list) and payload["items"]:
                    logger.info("Loaded %d existing items from %s", len(payload["items"]), candidate)
                    return payload["items"]
            except Exception as exc:
                logger.warning("Could not read %s: %s", candidate, exc)
    return []


def load_feeds(feeds_path: Path) -> list[FeedSpec]:
    raw = json.loads(feeds_path.read_text(encoding="utf-8"))
    return [
        FeedSpec(
            name=entry["name"],
            media_name=entry["media_name"],
            url=entry["url"],
            category_hint=entry["category_hint"],
        )
        for entry in raw
    ]


def build_payload(
    *,
    items: list[dict[str, Any]],
    feed_statuses: list[dict[str, Any]],
    stats: dict[str, int],
    now: datetime,
    crawl_interval_minutes: int = 5,
    mode: str = "live",
) -> dict[str, Any]:
    now_iso = iso_utc(now)
    feeds_ok = sum(1 for f in feed_statuses if f.get("status") == "ok")
    feeds_failed = sum(1 for f in feed_statuses if f.get("status") == "error")
    return {
        "generated_at": now_iso,
        "last_crawl_at": now_iso if mode == "live" and feeds_ok > 0 else (items[0]["fetched_at"] if items else None),
        "crawl_interval_minutes": crawl_interval_minutes,
        "source_repo": REPO_URL,
        "feeds": feed_statuses,
        "stats": {
            **stats,
            "feeds_ok": feeds_ok,
            "feeds_failed": feeds_failed,
        },
        "trending": compute_trending(items, now),
        "total": len(items),
        "items": items,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Crawl configured RSS feeds and write static news JSON.")
    parser.add_argument("--feeds", type=Path, default=ROOT / "feeds.json")
    parser.add_argument("--existing", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--existing-url", type=str, default=None)
    parser.add_argument("--seed", type=Path, default=ROOT / "demo" / "processed_news.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--max-per-feed", type=int, default=10)
    parser.add_argument("--max-items", type=int, default=200)
    parser.add_argument("--interval-minutes", type=int, default=5)
    parser.add_argument("--seed-only", action="store_true", help="Skip network crawling and package existing/seed items.")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = utc_now()
    feeds = load_feeds(args.feeds)
    existing = load_existing_items(args.existing, args.existing_url, args.seed)

    if args.seed_only:
        raw_articles: list[RawArticle] = []
        feed_statuses = [
            {
                "name": feed.name,
                "media_name": feed.media_name,
                "category_hint": feed.category_hint,
                "status": "scheduled",
                "fetched": 0,
            }
            for feed in feeds
        ]
        errors: list[dict[str, Any]] = []
        mode = "seed"
    else:
        raw_articles, feed_statuses, errors = asyncio.run(
            crawl_feeds(feeds, max_per_feed=args.max_per_feed)
        )
        mode = "live"

    items, stats = merge_and_process(
        existing,
        raw_articles,
        now=now,
        max_items=args.max_items,
    )
    payload = build_payload(
        items=items,
        feed_statuses=feed_statuses,
        stats=stats,
        now=now,
        crawl_interval_minutes=args.interval_minutes,
        mode=mode,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = args.output.with_suffix(args.output.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(args.output)

    logger.info(
        "Wrote %d articles to %s (created=%d, merged=%d, existing=%d, skipped=%d, feeds_ok=%d, feeds_failed=%d, errors=%d)",
        len(items),
        args.output,
        stats["created"],
        stats["merged"],
        stats["existing_urls"],
        stats["skipped"],
        payload["stats"]["feeds_ok"],
        payload["stats"]["feeds_failed"],
        len(errors),
    )
    if mode == "live" and payload["stats"]["feeds_ok"] == 0 and not items:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
