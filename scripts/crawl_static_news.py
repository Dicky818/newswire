#!/usr/bin/env python3
"""Hardened RSS crawler & static news dataset builder for NewsWire Phase 1.

Features:
- 6 vertical war-room desks with legacy 5-category migration.
- Extended canonical_url() stripping utm_*, syn-*, at_*, fbclid, gclid, ref, ocid.
- seen_urls.json persistence with per-feed ETag / Last-Modified, tiered cadence
  (fast=5m, std=15m, slow=60m), failure counters, and URL pre-filtering BEFORE
  downloading article HTML.
- Per-origin robots.txt locking (only 401/403 deny; transient failures do not
  poison an origin).
- Aligned TF-IDF dedup (.lower(), sublinear_tf=True) + entity/ticker clustering
  (>=2 shared entities/tickers and cosine >0.62 within 24h), updated_at bumps,
  cluster_sources, 24h hourly heat_history, regions, and explainable
  score_breakdown ({total, severity, convergence, velocity, recency}).
- Rolling monthly archive (data/archive/YYYY-MM.json) for evicted items.
- Incremental offline bilingual translation keyed by SHA-256 source_hash.
- Fail-closed durability: never overwrites existing news.json if all due feeds fail.
"""
from __future__ import annotations

import argparse
import asyncio
import calendar
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import hashlib
from html import unescape
import ipaddress
import json
import logging
import math
import os
from pathlib import Path
import re
import socket
import sys
import time
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.processor import InsufficientTextError, analyze_locally, extract_regions  # noqa: E402

logger = logging.getLogger("crawl_static_news")
USER_AGENT = "NewsWireCrawler/1.0 (+https://github.com/Dicky818/newswire; RSS aggregation)"
REPO_URL = "https://github.com/Dicky818/newswire"

VALID_CATEGORIES = {
    "US Stocks",
    "HK Stocks",
    "Central Banks & Macro",
    "Geopolitics",
    "Semiconductors & AI",
    "Commodities",
}
FINANCIAL_CATEGORIES = {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"}
EQUITY_CATEGORIES = {"US Stocks", "HK Stocks"}
VALID_IMPORTANCE = {"P0", "P1", "P2", "P3"}
VALID_SENTIMENT = {"利好", "利空", "中性"}
TRACKING_EXACT = {"fbclid", "gclid", "ref", "ocid"}
TIER_MINUTES = {"fast": 5, "std": 15, "slow": 60}
SEVERITY_BASE = {"P0": 55.0, "P1": 38.0, "P2": 20.0, "P3": 8.0}
HALF_LIFE_HOURS = 12.0


@dataclass
class FeedSpec:
    name: str
    media_name: str
    url: str
    category_hint: str
    lang: str = "en"
    region: str = "GLOBAL"
    tier: str = "std"
    paywalled: bool = False
    enabled: bool = True


@dataclass
class RawArticle:
    title: str
    url: str
    media_name: str
    content: str
    content_origin: str
    published_at: str | None
    feed_name: str
    lang: str = "en"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_utc(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso_utc(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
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
        if not k.lower().startswith(("utm_", "syn-", "at_")) and k.lower() not in TRACKING_EXACT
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


def migrate_legacy_category(item: dict[str, Any]) -> str:
    cat = str(item.get("primary_category") or "").strip()
    if cat in VALID_CATEGORIES:
        return cat
    if cat in {"Politics", "Current Affairs"}:
        return "Geopolitics"
    if cat == "Finance":
        return "Central Banks & Macro"
    if cat == "Engineering":
        return "Semiconductors & AI"
    if cat == "Stock Market":
        tickers = item.get("related_tickers") or []
        if any(str(t).upper().endswith(".HK") for t in tickers):
            return "HK Stocks"
        blob = f"{item.get('title', '')} {' '.join(item.get('summary_bullets') or [])}".lower()
        if any(tok in blob for tok in ("hang seng", "hkex", "hong kong", "港股", "恒指")):
            return "HK Stocks"
        return "US Stocks"
    return "Geopolitics"


def compute_source_hash(title: str, bullets: list[str]) -> str:
    payload = json.dumps({"title": title, "summary_bullets": bullets}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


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
        if root.tag.lower().endswith("feed"):
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            channel_title = (root.findtext("atom:title", default="", namespaces=ns) or "").strip()
            for node in root.findall("atom:entry", ns) or root.findall("entry"):
                title = (node.findtext("atom:title", default="", namespaces=ns) or "").strip()
                link = ""
                for ln in node.findall("atom:link", ns) or node.findall("link"):
                    href = ln.attrib.get("href", "")
                    if href:
                        link = href
                        if ln.attrib.get("rel", "alternate") == "alternate":
                            break
                summary = (
                    node.findtext("atom:content", default="", namespaces=ns)
                    or node.findtext("atom:summary", default="", namespaces=ns)
                    or ""
                ).strip()
                pub_raw = (
                    node.findtext("atom:published", default="", namespaces=ns)
                    or node.findtext("atom:updated", default="", namespaces=ns)
                    or ""
                ).strip()
                published = None
                if pub_raw:
                    try:
                        dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                        published = iso_utc(dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc))
                    except Exception:
                        published = None
                entries.append({"title": title, "link": link, "summary": summary, "published_at": published})
            return channel_title, entries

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


def load_seen_state(path: Path) -> dict[str, Any]:
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("urls", {})
                data.setdefault("feeds", {})
                return data
        except Exception as exc:
            logger.warning("Could not parse seen state %s: %s", path, exc)
    return {"version": 1, "urls": {}, "feeds": {}}


def save_seen_state(path: Path, state: dict[str, Any], *, max_urls: int = 10_000) -> None:
    urls = state.get("urls", {})
    if len(urls) > max_urls:
        # Trim oldest seen URLs deterministically.
        ordered = sorted(urls.items(), key=lambda pair: pair[1], reverse=True)[:max_urls]
        state["urls"] = dict(ordered)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def is_feed_due(feed: FeedSpec, feed_state: dict[str, Any], now: datetime, force_all: bool) -> bool:
    if not feed.enabled:
        return False
    if force_all:
        return True
    last_fetched = parse_iso_utc(feed_state.get("last_fetched_at"))
    if last_fetched is None:
        return True
    interval = TIER_MINUTES.get(feed.tier, 15)
    # Allow slight jitter margin (45s) so a 5-min cron triggers fast feeds reliably.
    elapsed_sec = (now - last_fetched).total_seconds()
    return elapsed_sec >= max(0, interval * 60 - 45)


async def crawl_feeds(
    feeds: list[FeedSpec],
    *,
    seen_state: dict[str, Any],
    known_urls: set[str],
    now: datetime,
    max_per_feed: int = 10,
    timeout: float = 15.0,
    concurrency: int = 4,
    max_response_bytes: int = 3_000_000,
    max_content_chars: int = 50_000,
    force_all_feeds: bool = False,
) -> tuple[list[RawArticle], list[dict[str, Any]], list[dict[str, Any]]]:
    import httpx

    try:
        import trafilatura
    except ImportError:
        trafilatura = None

    semaphore = asyncio.Semaphore(concurrency)
    robots_cache: dict[str, RobotFileParser] = {}
    origin_locks: dict[str, asyncio.Lock] = {}
    origin_locks_guard = asyncio.Lock()
    feed_statuses: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    feed_states = seen_state.setdefault("feeds", {})

    async def get_origin_lock(origin: str) -> asyncio.Lock:
        async with origin_locks_guard:
            lock = origin_locks.get(origin)
            if lock is None:
                lock = asyncio.Lock()
                origin_locks[origin] = lock
            return lock

    async def download(
        client: httpx.AsyncClient, url: str, extra_headers: dict[str, str] | None = None
    ) -> tuple[bytes | None, dict[str, str], int]:
        current = url
        for _ in range(6):
            await check_public_url(current)
            async with semaphore:
                async with client.stream("GET", current, headers=extra_headers or {}) as response:
                    if response.status_code == 304:
                        return None, {k.lower(): v for k, v in response.headers.items()}, 304
                    if response.is_redirect and "location" in response.headers:
                        current = urljoin(current, response.headers["location"])
                        continue
                    response.raise_for_status()
                    chunks = bytearray()
                    async for chunk in response.aiter_bytes():
                        chunks.extend(chunk)
                        if len(chunks) > max_response_bytes:
                            raise ValueError("Response exceeds byte limit")
                    return bytes(chunks), {k.lower(): v for k, v in response.headers.items()}, response.status_code
        raise ValueError("Too many redirects")

    async def permitted(client: httpx.AsyncClient, url: str) -> bool:
        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        lock = await get_origin_lock(origin)
        async with lock:
            if origin not in robots_cache:
                parser = RobotFileParser(origin + "/robots.txt")
                try:
                    data, _, _ = await download(client, origin + "/robots.txt")
                    if data is not None:
                        parser.parse(data.decode("utf-8", errors="replace").splitlines())
                    else:
                        parser.parse([])
                    robots_cache[origin] = parser
                except httpx.HTTPStatusError as exc:
                    if exc.response.status_code == 404:
                        parser.parse([])
                        robots_cache[origin] = parser
                    elif exc.response.status_code in {401, 403}:
                        parser.parse(["User-agent: *", "Disallow: /"])
                        robots_cache[origin] = parser
                    else:
                        # Transient 429/5xx must not poison origin for the whole run.
                        return False
                except Exception:
                    return False
        return robots_cache[origin].can_fetch(USER_AGENT, url)

    async with httpx.AsyncClient(
        timeout=timeout,
        headers={"User-Agent": USER_AGENT},
        follow_redirects=False,
        limits=httpx.Limits(max_connections=concurrency),
    ) as client:
        async def read_feed(feed: FeedSpec) -> list[RawArticle]:
            fstate = feed_states.setdefault(feed.name, {})
            if not is_feed_due(feed, fstate, now, force_all_feeds):
                feed_statuses.append(
                    {
                        "name": feed.name,
                        "media_name": feed.media_name,
                        "category_hint": feed.category_hint,
                        "lang": feed.lang,
                        "region": feed.region,
                        "tier": feed.tier,
                        "status": "skipped_tier",
                        "fetched": 0,
                    }
                )
                return []

            cond_headers: dict[str, str] = {}
            if fstate.get("etag"):
                cond_headers["If-None-Match"] = str(fstate["etag"])
            if fstate.get("last_modified"):
                cond_headers["If-Modified-Since"] = str(fstate["last_modified"])

            try:
                raw, resp_headers, status_code = await download(client, feed.url, cond_headers)
                fstate["last_fetched_at"] = iso_utc(now)
                fstate["consecutive_failures"] = 0
                if resp_headers.get("etag"):
                    fstate["etag"] = resp_headers["etag"]
                if resp_headers.get("last-modified"):
                    fstate["last_modified"] = resp_headers["last-modified"]
                if status_code == 304 or raw is None:
                    feed_statuses.append(
                        {
                            "name": feed.name,
                            "media_name": feed.media_name,
                            "category_hint": feed.category_hint,
                            "lang": feed.lang,
                            "region": feed.region,
                            "tier": feed.tier,
                            "status": "ok",
                            "not_modified": True,
                            "fetched": 0,
                        }
                    )
                    return []
                feed_title, entries = await asyncio.to_thread(parse_feed_bytes, raw)
                if not entries:
                    raise ValueError("No RSS/Atom entries found")
                selected = entries[:max_per_feed]
            except Exception as exc:
                fstate["consecutive_failures"] = int(fstate.get("consecutive_failures", 0)) + 1
                errors.append({"feed": feed.name, "stage": "feed", "error": str(exc)[:240]})
                feed_statuses.append(
                    {
                        "name": feed.name,
                        "media_name": feed.media_name,
                        "category_hint": feed.category_hint,
                        "lang": feed.lang,
                        "region": feed.region,
                        "tier": feed.tier,
                        "status": "error",
                        "consecutive_failures": fstate["consecutive_failures"],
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
                    # Pre-filter known URLs BEFORE downloading article HTML.
                    if url in known_urls:
                        return None
                    await check_public_url(url)
                except Exception as exc:
                    errors.append({"feed": feed.name, "stage": "url", "error": str(exc)[:200]})
                    return None

                rss_text = await asyncio.to_thread(clean_html_text, entry["summary"])
                text, origin = rss_text, "rss"
                if trafilatura is not None and not feed.paywalled:
                    try:
                        if await permitted(client, url):
                            html_bytes, _, _ = await download(client, url)
                            if html_bytes is not None:
                                extracted = await asyncio.to_thread(
                                    trafilatura.extract,
                                    html_bytes,
                                    include_comments=False,
                                    include_tables=False,
                                    favor_precision=True,
                                )
                                if extracted and len(extracted.strip()) >= 100:
                                    text, origin = extracted.strip(), "article"
                    except Exception as exc:
                        errors.append({"feed": feed.name, "stage": "article", "error": str(exc)[:160]})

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
                    lang=feed.lang,
                )

            results = await asyncio.gather(*(fetch_entry(entry) for entry in selected))
            articles = [item for item in results if item is not None]
            feed_statuses.append(
                {
                    "name": feed.name,
                    "media_name": feed.media_name,
                    "feed_title": feed_title,
                    "category_hint": feed.category_hint,
                    "lang": feed.lang,
                    "region": feed.region,
                    "tier": feed.tier,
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
    if category in FINANCIAL_CATEGORIES:
        if sentiment not in VALID_SENTIMENT:
            sentiment = "中性"
    else:
        sentiment = None
    tickers = analysis.get("related_tickers")
    if category in EQUITY_CATEGORIES:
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
    lead = " ".join(text.split())[:1500]
    return f"{title} {lead}".strip().lower()


def _find_similar_index(
    candidate_sig: str,
    candidate_tokens: set[str],
    recent_entries: list[tuple[int, str, set[str]]],
    threshold: float = 0.80,
) -> int | None:
    if not recent_entries or not candidate_sig:
        return None
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity

        corpus = [sig for _, sig, _ in recent_entries] + [candidate_sig]
        matrix = TfidfVectorizer(analyzer="char", ngram_range=(2, 5), sublinear_tf=True).fit_transform(corpus)
        scores = cosine_similarity(matrix[-1], matrix[:-1])[0]
        best_pos = int(scores.argmax())
        best_score = float(scores[best_pos])
        if best_score > threshold:
            return recent_entries[best_pos][0]
        # Entity/ticker-assisted clustering when >=2 shared symbols/entities overlap.
        if candidate_tokens and best_score > 0.62:
            overlap = candidate_tokens & recent_entries[best_pos][2]
            if len(overlap) >= 2:
                return recent_entries[best_pos][0]
    except Exception:
        pass
    return None


def _entity_set(item: dict[str, Any]) -> set[str]:
    values = [str(v).casefold() for v in (item.get("entities") or []) if str(v).strip()]
    values.extend(str(v).casefold() for v in (item.get("related_tickers") or []) if str(v).strip())
    return set(values)


def compute_score_breakdown(
    item: dict[str, Any],
    *,
    now: datetime,
    recent_entity_counts: Counter[str],
    baseline_entity_counts: Counter[str],
) -> dict[str, float]:
    importance = str(item.get("importance_level") or "P2")
    severity = SEVERITY_BASE.get(importance, 20.0)
    unique_outlets = len({str(s.get("media_name") or item.get("media_name") or "") for s in item.get("related_sources") or []})
    unique_outlets = max(1, unique_outlets)
    convergence = min((unique_outlets - 1) * 8.0, 25.0)

    # 24h velocity bonus comparing last 3h mentions to prior 21h rate.
    terms = _entity_set(item)
    velocity = 0.0
    if terms:
        recent_hits = sum(recent_entity_counts.get(t, 0) for t in terms)
        base_hits = sum(baseline_entity_counts.get(t, 0) for t in terms) / 7.0
        velocity = min(max(0.0, recent_hits - base_hits) * 4.0, 20.0)

    fetched = parse_iso_utc(item.get("fetched_at")) or now
    age_hours = max(0.0, (now - fetched).total_seconds() / 3600.0)
    if importance == "P0" and age_hours <= 4.0:
        recency = 1.0
    else:
        lam = math.log(2.0) / HALF_LIFE_HOURS
        recency = round(math.exp(-lam * age_hours), 3)

    total = round(min(100.0, (severity + convergence + velocity) * recency), 1)
    return {
        "total": total,
        "severity": round(severity, 1),
        "convergence": round(convergence, 1),
        "velocity": round(velocity, 1),
        "recency": recency,
    }


def _update_heat_history(existing: list[dict[str, Any]] | None, *, now: datetime, outlets: int, mentions: int) -> list[dict[str, Any]]:
    bucket = now.replace(minute=0, second=0, microsecond=0)
    bucket_iso = iso_utc(bucket)
    history = [h for h in (existing or []) if isinstance(h, dict) and h.get("t")]
    cutoff = iso_utc(bucket - timedelta(hours=24))
    history = [h for h in history if str(h["t"]) >= cutoff]
    if history and history[-1]["t"] == bucket_iso:
        history[-1]["outlets"] = max(int(history[-1].get("outlets", 1)), outlets)
        history[-1]["mentions"] = max(int(history[-1].get("mentions", 1)), mentions)
    else:
        history.append({"t": bucket_iso, "outlets": outlets, "mentions": mentions})
    return history[-24:]


def sanitize_item(item: dict[str, Any]) -> dict[str, Any]:
    """Ensure every stored article conforms to the public Phase 1 contract (no raw content)."""
    category = migrate_legacy_category(item)
    canonical_main = canonical_url(str(item["url"]))
    sources = []
    seen_urls: set[str] = set()
    for src in item.get("related_sources") or []:
        raw_url = src.get("url")
        if not raw_url:
            continue
        norm = canonical_url(str(raw_url))
        if norm not in seen_urls:
            seen_urls.add(norm)
            sources.append(
                {
                    "url": norm,
                    "media_name": str(src.get("media_name") or item.get("media_name") or ""),
                    "discovered_at": str(src.get("discovered_at") or item.get("fetched_at")),
                }
            )
    if canonical_main and canonical_main not in seen_urls:
        sources.insert(
            0,
            {
                "url": canonical_main,
                "media_name": str(item.get("media_name") or ""),
                "discovered_at": str(item.get("fetched_at")),
            },
        )

    sentiment = item.get("market_sentiment")
    if category in FINANCIAL_CATEGORIES:
        if sentiment not in VALID_SENTIMENT:
            sentiment = "中性"
    else:
        sentiment = None

    tickers = item.get("related_tickers")
    if category in EQUITY_CATEGORIES:
        tickers = list(dict.fromkeys(str(t).strip().upper() for t in (tickers or []) if str(t).strip()))
    else:
        tickers = None

    title = str(item["title"])
    bullets = [str(b) for b in (item.get("summary_bullets") or [])]
    region_source = f"{title} {' '.join(bullets)} {' '.join(item.get('entities') or [])}"
    regions = list(item.get("regions") or []) or extract_regions(region_source)
    source_hash = compute_source_hash(title, bullets)

    cleaned: dict[str, Any] = {
        "id": int(item["id"]),
        "title": title,
        "url": canonical_main,
        "media_name": str(item["media_name"]),
        "content_origin": str(item.get("content_origin") or "rss"),
        "published_at": item.get("published_at"),
        "fetched_at": str(item["fetched_at"]),
        "updated_at": str(item.get("updated_at") or item["fetched_at"]),
        "status": "processed",
        "primary_category": category,
        "sub_tags": list(item.get("sub_tags") or []),
        "entities": list(item.get("entities") or []),
        "summary_bullets": bullets,
        "importance_level": str(item.get("importance_level") or "P2"),
        "market_sentiment": sentiment,
        "related_tickers": tickers,
        "processed_by": str(item.get("processed_by") or "local_rules"),
        "related_sources": sources,
        "cluster_sources": list(item.get("cluster_sources") or [
            {"title": title, "url": s["url"], "media_name": s["media_name"], "discovered_at": s["discovered_at"]}
            for s in sources
        ]),
        "regions": regions,
        "heat_history": list(item.get("heat_history") or []),
        "source_hash": source_hash,
    }
    existing_trans = item.get("translations")
    if isinstance(existing_trans, dict):
        # Retain only translations whose source_hash still matches current original text.
        fresh = {
            lang: payload
            for lang, payload in existing_trans.items()
            if lang in {"zh-Hant", "en"}
            and isinstance(payload, dict)
            and payload.get("source_hash") == source_hash
            and payload.get("title")
            and isinstance(payload.get("summary_bullets"), list)
            and len(payload["summary_bullets"]) == 3
        }
        if fresh:
            cleaned["translations"] = fresh
    existing_ai = item.get("ai_enrichment")
    if (
        isinstance(existing_ai, dict)
        and existing_ai.get("source_hash") == source_hash
        and existing_ai.get("deep_analysis_zh")
        and existing_ai.get("deep_analysis_en")
    ):
        cleaned["ai_enrichment"] = existing_ai
    return cleaned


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


def write_archive(evicted: list[dict[str, Any]], archive_dir: Path | None) -> None:
    if not evicted or archive_dir is None:
        return
    archive_dir.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in evicted:
        dt = parse_iso_utc(item.get("fetched_at")) or utc_now()
        by_month[dt.strftime("%Y-%m")].append(item)
    for month, records in by_month.items():
        path = archive_dir / f"{month}.json"
        existing: list[dict[str, Any]] = []
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict) and isinstance(loaded.get("items"), list):
                    existing = loaded["items"]
            except Exception:
                existing = []
        merged_by_url = {canonical_url(i["url"]): i for i in existing if i.get("url")}
        for rec in records:
            merged_by_url[canonical_url(rec["url"])] = rec
        out_items = sorted(merged_by_url.values(), key=lambda x: (x.get("fetched_at", ""), x.get("id", 0)), reverse=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({"month": month, "total": len(out_items), "items": out_items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(path)


def merge_and_process(
    existing_items: list[dict[str, Any]],
    raw_articles: list[RawArticle],
    *,
    now: datetime,
    dedup_threshold: float = 0.80,
    max_items: int = 250,
    seen_state: dict[str, Any] | None = None,
    archive_dir: Path | None = None,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    items = [sanitize_item(item) for item in existing_items if item.get("status", "processed") == "processed"]
    next_id = max((item["id"] for item in items), default=0) + 1

    known_urls: set[str] = set()
    if seen_state and isinstance(seen_state.get("urls"), dict):
        known_urls.update(seen_state["urls"].keys())
    for item in items:
        known_urls.add(canonical_url(item["url"]))
        for src in item["related_sources"]:
            known_urls.add(canonical_url(src["url"]))

    cutoff_24h = now - timedelta(hours=24)
    recent_entries: list[tuple[int, str, set[str]]] = []
    for idx, item in enumerate(items):
        fetched = parse_iso_utc(item["fetched_at"])
        if fetched and fetched >= cutoff_24h:
            recent_entries.append((idx, _dedup_signature(item["title"], " ".join(item["summary_bullets"])), _entity_set(item)))

    stats = {
        "fetched": len(raw_articles),
        "created": 0,
        "merged": 0,
        "existing_urls": 0,
        "processed_updated": 0,
        "skipped": 0,
        "archived": 0,
    }
    now_iso = iso_utc(now)

    for article in raw_articles:
        norm_url = canonical_url(article.url)
        if norm_url in known_urls:
            stats["existing_urls"] += 1
            continue

        sig = _dedup_signature(article.title, article.content)
        candidate_tokens: set[str] = set()
        try:
            raw_analysis = analyze_locally(next_id, article.title, article.content)
            analysis = _validate_analysis(raw_analysis)
            candidate_tokens = _entity_set(analysis)
        except (InsufficientTextError, ValueError):
            analysis = None

        similar_idx = _find_similar_index(sig, candidate_tokens, recent_entries, threshold=dedup_threshold)
        if similar_idx is not None:
            target = items[similar_idx]
            target["related_sources"].append(
                {"url": norm_url, "media_name": article.media_name, "discovered_at": now_iso}
            )
            target["cluster_sources"].append(
                {
                    "title": article.title,
                    "url": norm_url,
                    "media_name": article.media_name,
                    "discovered_at": now_iso,
                    "lang": article.lang,
                }
            )
            target["updated_at"] = now_iso
            known_urls.add(norm_url)
            if seen_state is not None:
                seen_state.setdefault("urls", {})[norm_url] = now_iso
            stats["merged"] += 1
            continue

        if analysis is None:
            stats["skipped"] += 1
            continue

        new_item = sanitize_item(
            {
                "id": next_id,
                "title": article.title,
                "url": norm_url,
                "media_name": article.media_name,
                "content_origin": article.content_origin,
                "published_at": article.published_at,
                "fetched_at": now_iso,
                "updated_at": now_iso,
                "status": "processed",
                "processed_by": "local_rules",
                "related_sources": [
                    {"url": norm_url, "media_name": article.media_name, "discovered_at": now_iso}
                ],
                "cluster_sources": [
                    {
                        "title": article.title,
                        "url": norm_url,
                        "media_name": article.media_name,
                        "discovered_at": now_iso,
                        "lang": article.lang,
                    }
                ],
                **analysis,
            }
        )
        items.append(new_item)
        recent_entries.append((len(items) - 1, sig, _entity_set(new_item)))
        known_urls.add(norm_url)
        if seen_state is not None:
            seen_state.setdefault("urls", {})[norm_url] = now_iso
        next_id += 1
        stats["created"] += 1
        stats["processed_updated"] += 1

    # Compute 24h velocity & explainable composite score breakdown
    cutoff_3h = now - timedelta(hours=3)
    recent_entity_counts: Counter[str] = Counter()
    baseline_entity_counts: Counter[str] = Counter()
    for item in items:
        fetched = parse_iso_utc(item.get("fetched_at"))
        if fetched is None or fetched < cutoff_24h:
            continue
        terms = _entity_set(item)
        if fetched >= cutoff_3h:
            recent_entity_counts.update(terms)
        else:
            baseline_entity_counts.update(terms)

    for item in items:
        outlets = len({s["media_name"] for s in item.get("related_sources") or []})
        item["heat_history"] = _update_heat_history(
            item.get("heat_history"), now=now, outlets=max(1, outlets), mentions=len(item.get("related_sources") or [1])
        )
        item["score_breakdown"] = compute_score_breakdown(
            item,
            now=now,
            recent_entity_counts=recent_entity_counts,
            baseline_entity_counts=baseline_entity_counts,
        )

    items.sort(
        key=lambda item: (
            item["score_breakdown"]["total"],
            item["fetched_at"],
            item["id"],
        ),
        reverse=True,
    )
    if len(items) > max_items:
        evicted = items[max_items:]
        items = items[:max_items]
        write_archive(evicted, archive_dir)
        stats["archived"] = len(evicted)

    return items, stats


def translate_items_incrementally(
    items: list[dict[str, Any]],
    *,
    models_dir: Path | None,
    limit: int = 20,
    budget_seconds: float = 30.0,
) -> dict[str, Any]:
    """Translate only new or hash-changed items into zh-Hant and en offline."""
    try:
        from app.offline_translation import OfflineTranslator, TranslationError
    except Exception:
        return {"updated": 0, "skipped": len(items), "reason": "translator_unavailable"}

    if models_dir is None or not models_dir.is_dir():
        return {"updated": 0, "skipped": len(items), "reason": "models_dir_missing"}

    try:
        translator = OfflineTranslator(model_dir=models_dir)
    except Exception:
        return {"updated": 0, "skipped": len(items), "reason": "translator_init_failed"}

    deadline = time.monotonic() + max(1.0, budget_seconds)
    updated = 0
    failed = 0
    deferred = 0
    try:
        for item in items:
            source_hash = item.get("source_hash") or compute_source_hash(item["title"], item["summary_bullets"])
            trans = item.setdefault("translations", {})
            missing = [
                lang
                for lang in ("zh-Hant", "en")
                if not (isinstance(trans.get(lang), dict) and trans[lang].get("source_hash") == source_hash)
            ]
            if not missing:
                continue
            if updated >= limit or time.monotonic() >= deadline:
                deferred += 1
                continue
            texts = [item["title"], *item["summary_bullets"]]
            item_changed = False
            for lang in missing:
                try:
                    out = translator.translate_many(texts, lang)
                    is_machine = out != texts
                    trans[lang] = {
                        "title": out[0],
                        "summary_bullets": out[1:],
                        "source_hash": source_hash,
                        "is_machine": is_machine,
                    }
                    item_changed = True
                except TranslationError:
                    failed += 1
            if item_changed:
                updated += 1
    finally:
        translator.close()
    return {"updated": updated, "failed": failed, "deferred": deferred}


def load_existing_items(existing_path: Path | None, seed_path: Path) -> tuple[list[dict[str, Any]], bool]:
    if existing_path and existing_path.is_file():
        try:
            payload = json.loads(existing_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("items"), list) and payload["items"]:
                logger.info("Loaded %d existing items from %s", len(payload["items"]), existing_path)
                return payload["items"], False
        except Exception as exc:
            logger.warning("Could not read existing file %s: %s", existing_path, exc)

    if seed_path and seed_path.is_file():
        try:
            payload = json.loads(seed_path.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and isinstance(payload.get("items"), list) and payload["items"]:
                logger.info("Loaded %d seed items from %s", len(payload["items"]), seed_path)
                return payload["items"], True
        except Exception as exc:
            logger.warning("Could not read seed file %s: %s", seed_path, exc)
    return [], True


def load_feeds(feeds_path: Path) -> list[FeedSpec]:
    raw = json.loads(feeds_path.read_text(encoding="utf-8"))
    return [
        FeedSpec(
            name=entry["name"],
            media_name=entry["media_name"],
            url=entry["url"],
            category_hint=entry["category_hint"],
            lang=entry.get("lang", "en"),
            region=entry.get("region", "GLOBAL"),
            tier=entry.get("tier", "std"),
            paywalled=bool(entry.get("paywalled", False)),
            enabled=bool(entry.get("enabled", True)),
        )
        for entry in raw
    ]


def build_payload(
    *,
    items: list[dict[str, Any]],
    feed_statuses: list[dict[str, Any]],
    stats: dict[str, int],
    errors: list[dict[str, Any]],
    translation_stats: dict[str, Any] | None,
    ai_enrichment_stats: dict[str, Any] | None = None,
    now: datetime,
    crawl_interval_minutes: int = 5,
    mode: str = "live",
) -> dict[str, Any]:
    now_iso = iso_utc(now)
    feeds_ok = sum(1 for f in feed_statuses if f.get("status") == "ok")
    feeds_failed = sum(1 for f in feed_statuses if f.get("status") == "error")
    feeds_skipped_tier = sum(1 for f in feed_statuses if f.get("status") == "skipped_tier")
    payload: dict[str, Any] = {
        "schema_version": 2,
        "generated_at": now_iso,
        "last_crawl_at": (
            now_iso
            if mode == "live" and (feeds_ok > 0 or feeds_skipped_tier > 0)
            else (items[0]["fetched_at"] if items else None)
        ),
        "crawl_interval_minutes": crawl_interval_minutes,
        "source_repo": REPO_URL,
        "sort_default": "composite_heat",
        "feeds": feed_statuses,
        "stats": {
            **stats,
            "feeds_ok": feeds_ok,
            "feeds_failed": feeds_failed,
            "feeds_skipped_tier": feeds_skipped_tier,
            "error_count": len(errors),
        },
        "errors": errors[:30],
        "trending": compute_trending(items, now),
        "total": len(items),
        "items": items,
    }
    if translation_stats is not None:
        payload["translations"] = translation_stats
    if ai_enrichment_stats is not None:
        payload["ai_enrichment_stats"] = ai_enrichment_stats
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hardened NewsWire RSS crawler & static JSON builder.")
    parser.add_argument("--feeds", type=Path, default=ROOT / "feeds.json")
    parser.add_argument("--existing", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--seen-file", type=Path, default=ROOT / "data" / "seen_urls.json")
    parser.add_argument("--archive-dir", type=Path, default=ROOT / "data" / "archive")
    parser.add_argument("--seed", type=Path, default=ROOT / "demo" / "processed_news.json")
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--max-per-feed", type=int, default=10)
    parser.add_argument("--max-items", type=int, default=250)
    parser.add_argument("--interval-minutes", type=int, default=5)
    parser.add_argument("--force-all-feeds", action="store_true")
    parser.add_argument("--translate", action="store_true")
    parser.add_argument("--models-dir", type=Path, default=None)
    parser.add_argument("--translation-limit", type=int, default=20)
    parser.add_argument("--translation-budget-seconds", type=float, default=30.0)
    parser.add_argument("--ai-enrich", action="store_true")
    parser.add_argument("--ai-limit", type=int, default=10)
    parser.add_argument("--ai-budget-seconds", type=float, default=25.0)
    parser.add_argument("--ai-min-importance", default="P0,P1")
    parser.add_argument("--seed-only", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    now = utc_now()
    feeds = load_feeds(args.feeds)
    existing, used_seed = load_existing_items(args.existing, args.seed)
    seen_state = load_seen_state(args.seen_file)
    known_urls: set[str] = set(seen_state.get("urls", {}).keys())
    for it in existing:
        if it.get("url"):
            known_urls.add(canonical_url(str(it["url"])))
        for src in it.get("related_sources") or []:
            if src.get("url"):
                known_urls.add(canonical_url(str(src["url"])))

    if args.seed_only:
        raw_articles: list[RawArticle] = []
        feed_statuses = [
            {
                "name": feed.name,
                "media_name": feed.media_name,
                "category_hint": feed.category_hint,
                "lang": feed.lang,
                "region": feed.region,
                "tier": feed.tier,
                "status": "scheduled",
                "fetched": 0,
            }
            for feed in feeds
        ]
        errors: list[dict[str, Any]] = []
        mode = "seed"
    else:
        raw_articles, feed_statuses, errors = asyncio.run(
            crawl_feeds(
                feeds,
                seen_state=seen_state,
                known_urls=known_urls,
                now=now,
                max_per_feed=args.max_per_feed,
                force_all_feeds=args.force_all_feeds,
            )
        )
        mode = "live"
        feeds_ok = sum(1 for f in feed_statuses if f.get("status") == "ok")
        feeds_skipped = sum(1 for f in feed_statuses if f.get("status") == "skipped_tier")
        # Fail-closed: preserve existing dataset if every due feed failed.
        if feeds_ok == 0 and feeds_skipped == 0:
            logger.error("All due feeds failed; preserving existing %s (errors=%d)", args.output, len(errors))
            save_seen_state(args.seen_file, seen_state)
            return 1

    items, stats = merge_and_process(
        existing,
        raw_articles,
        now=now,
        max_items=args.max_items,
        seen_state=seen_state,
        archive_dir=args.archive_dir,
    )
    if args.seed_only:
        # Ensure seed URLs are recorded in seen_state without hiding fresh live runs.
        for it in items:
            seen_state.setdefault("urls", {}).setdefault(it["url"], it["fetched_at"])

    translation_stats: dict[str, Any] | None = None
    if args.translate:
        translation_stats = translate_items_incrementally(
            items,
            models_dir=args.models_dir,
            limit=args.translation_limit,
            budget_seconds=args.translation_budget_seconds,
        )

    ai_enrichment_stats: dict[str, Any] | None = None
    if args.ai_enrich or os.getenv("AI_PROVIDER", "none").strip().lower() not in {"", "none", "off", "false", "0"}:
        try:
            from app.ai_provider import enrich_items_incrementally

            min_imp = tuple(s.strip().upper() for s in str(args.ai_min_importance).split(",") if s.strip())
            ai_enrichment_stats = enrich_items_incrementally(
                items,
                limit=args.ai_limit,
                budget_seconds=args.ai_budget_seconds,
                min_importance=min_imp or ("P0", "P1"),
            )
        except Exception as exc:
            logger.warning("AI enrichment layer skipped safely: %s", exc.__class__.__name__)
            ai_enrichment_stats = {"provider": "none", "enabled": False, "updated": 0, "downgraded": True}

    payload = build_payload(
        items=items,
        feed_statuses=feed_statuses,
        stats=stats,
        errors=errors,
        translation_stats=translation_stats,
        ai_enrichment_stats=ai_enrichment_stats,
        now=now,
        crawl_interval_minutes=args.interval_minutes,
        mode=mode,
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = args.output.with_suffix(args.output.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(args.output)
    save_seen_state(args.seen_file, seen_state)

    logger.info(
        "Wrote %d articles to %s (used_seed=%s, created=%d, merged=%d, existing=%d, skipped=%d, archived=%d, feeds_ok=%d, feeds_failed=%d, skipped_tier=%d, errors=%d)",
        len(items),
        args.output,
        used_seed,
        stats["created"],
        stats["merged"],
        stats["existing_urls"],
        stats["skipped"],
        stats["archived"],
        payload["stats"]["feeds_ok"],
        payload["stats"]["feeds_failed"],
        payload["stats"]["feeds_skipped_tier"],
        len(errors),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
