#!/usr/bin/env python3
"""Stdlib-only context builder for NewsWire zero-cost intelligence briefings."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit
import urllib.request

ROOT = Path(__file__).resolve().parents[4]
LIVE_NEWS_URL = "https://dicky818.github.io/newswire/data/news.json"
LIVE_MARKET_URL = "https://dicky818.github.io/newswire/data/market.json"
SITE_URL = "https://dicky818.github.io/newswire"
USER_AGENT = "NewsWireBriefing/1.0 (+https://github.com/Dicky818/newswire)"

SEVERITY_WEIGHT = {"P0": 10, "P1": 5, "P2": 2, "P3": 1}
SEVERITY_RANK = {"P0": 4, "P1": 3, "P2": 2, "P3": 1}
MODE_DESK_PRIORITY = {
    "pre-market": {"US Stocks", "HK Stocks", "Central Banks & Macro", "Semiconductors & AI"},
    "post-market": {"US Stocks", "HK Stocks", "Central Banks & Macro", "Commodities"},
    "geo": {"Geopolitics", "Commodities", "Central Banks & Macro"},
    "daily": set(),
}


def parse_iso_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def safe_http_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme in {"http", "https"} and parts.hostname and not parts.username and not parts.password:
        return raw
    return None


def _fetch_json(url: str, timeout: float = 15.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data if isinstance(data, dict) else {}


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _localize_item(item: dict[str, Any], lang: str) -> tuple[str, list[str], bool]:
    translations = item.get("translations") if isinstance(item.get("translations"), dict) else {}
    tr = translations.get(lang) if isinstance(translations.get(lang), dict) else None
    if tr and tr.get("title"):
        bullets = tr.get("summary_bullets") if isinstance(tr.get("summary_bullets"), list) else []
        return str(tr["title"]), [str(b) for b in bullets[:3]], bool(tr.get("is_machine", True))
    bullets = item.get("summary_bullets") if isinstance(item.get("summary_bullets"), list) else []
    return str(item.get("title") or ""), [str(b) for b in bullets[:3]], False


def _extract_market(market: dict[str, Any], lang: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    delay_key = "delay_note_en" if lang == "en" else "delay_note_zh"
    meta = {
        "as_of": market.get("as_of"),
        "generated_at": market.get("generated_at"),
        "stale": bool(market.get("stale", False)) if market else True,
        "delay_note": market.get(delay_key) or market.get("delay_note_zh") or "Delayed public market snapshot",
        "source": market.get("source") or "",
        "error_count": len(market.get("errors") or []) if isinstance(market.get("errors"), list) else 0,
    }
    quotes: list[dict[str, Any]] = []
    abnormal: list[dict[str, Any]] = []
    for group in ("indices", "commodities", "focus_tickers"):
        entries = market.get(group)
        if not isinstance(entries, list):
            continue
        for q in entries:
            if not isinstance(q, dict):
                continue
            sym = str(q.get("symbol") or "")
            price = q.get("price")
            change_pct = q.get("change_pct")
            is_abnormal = bool(q.get("is_alert", q.get("alert", False)))
            if isinstance(change_pct, (int, float)) and abs(change_pct) >= 3.0:
                is_abnormal = True
            if sym.upper() == "^VIX" and isinstance(price, (int, float)) and price >= 25.0:
                is_abnormal = True
            label = (
                (q.get("name_en") or q.get("label_en") or sym)
                if lang == "en"
                else (q.get("name_zh") or q.get("label_zh") or q.get("name_en") or q.get("label_en") or sym)
            )
            row = {
                "group": group,
                "symbol": sym,
                "label": label,
                "price": price,
                "change_pct": change_pct,
                "currency": q.get("currency"),
                "market_time": q.get("market_time"),
                "stale": bool(q.get("stale", False)),
                "alert": is_abnormal,
                "news_count_24h": int(q.get("news_count_24h") or 0),
                "dominant_sentiment": q.get("dominant_sentiment"),
            }
            quotes.append(row)
            if is_abnormal:
                abnormal.append(row)
    abnormal.sort(key=lambda r: abs(float(r["change_pct"])) if isinstance(r.get("change_pct"), (int, float)) else 0.0, reverse=True)
    return quotes, abnormal, meta


def build_context(
    news: dict[str, Any],
    market: dict[str, Any],
    *,
    mode: str = "daily",
    hours: int = 24,
    desk: str | None = None,
    lang: str = "zh-Hant",
    limit: int = 25,
    site_url: str = SITE_URL,
    now: datetime | None = None,
) -> dict[str, Any]:
    ref_time = now or parse_iso_utc(news.get("last_crawl_at")) or parse_iso_utc(news.get("generated_at")) or datetime.now(timezone.utc)
    cutoff = ref_time - timedelta(hours=max(1, hours))
    site_base = site_url.rstrip("/")

    quotes, abnormal_moves, market_meta = _extract_market(market, lang)
    raw_items = news.get("items") if isinstance(news.get("items"), list) else []

    filtered: list[dict[str, Any]] = []
    region_scores: dict[str, dict[str, Any]] = defaultdict(lambda: {"region": "", "score": 0, "count": 0, "max_severity": "P3"})
    desk_counts: dict[str, int] = defaultdict(int)
    rss_short_count = 0

    for item in raw_items:
        if not isinstance(item, dict):
            continue
        item_desk = str(item.get("primary_category") or "")
        if desk and item_desk.casefold() != desk.strip().casefold():
            continue
        ts = parse_iso_utc(item.get("published_at")) or parse_iso_utc(item.get("fetched_at"))
        if ts is not None and ts < cutoff:
            continue

        importance = str(item.get("importance_level") or "P2")
        sources = item.get("related_sources") if isinstance(item.get("related_sources"), list) else []
        source_count = max(1, len(sources))
        origin = str(item.get("content_origin") or "article")
        if origin in {"rss", "rss_short"}:
            rss_short_count += 1
        title, bullets, is_machine = _localize_item(item, lang)
        score_raw = item.get("score_breakdown")
        total_score = float(score_raw.get("total", 0)) if isinstance(score_raw, dict) else float(SEVERITY_WEIGHT.get(importance, 1) * 8)

        desk_counts[item_desk] += 1
        for reg in item.get("regions") or []:
            if not isinstance(reg, str) or not reg.strip():
                continue
            code = reg.strip().upper()
            bucket = region_scores[code]
            bucket["region"] = code
            bucket["score"] += SEVERITY_WEIGHT.get(importance, 1)
            bucket["count"] += 1
            if SEVERITY_RANK.get(importance, 0) > SEVERITY_RANK.get(bucket["max_severity"], 0):
                bucket["max_severity"] = importance

        clean_sources = []
        for s in sources:
            if not isinstance(s, dict):
                continue
            clean_url = safe_http_url(s.get("url"))
            clean_sources.append({
                "media_name": str(s.get("media_name") or ""),
                "url": clean_url,
            })

        item_id = item.get("id")
        filtered.append({
            "id": item_id,
            "title": title,
            "original_title": str(item.get("title") or ""),
            "bullets": bullets,
            "is_machine_translated": is_machine,
            "desk": item_desk,
            "importance": importance,
            "score": round(total_score, 1),
            "media_name": str(item.get("media_name") or ""),
            "source_count": source_count,
            "sources": clean_sources,
            "url": safe_http_url(item.get("url")),
            "permalink": f"{site_base}/#/news/{item_id}" if item_id is not None else f"{site_base}/",
            "published_at": item.get("published_at") or item.get("fetched_at"),
            "content_origin": origin,
            "tickers": [str(t) for t in (item.get("related_tickers") or [])],
            "regions": [str(r) for r in (item.get("regions") or [])],
            "sentiment": item.get("market_sentiment"),
            **(
                {"ai_enrichment": item["ai_enrichment"]}
                if isinstance(item.get("ai_enrichment"), dict)
                else {}
            ),
        })

    preferred_desks = MODE_DESK_PRIORITY.get(mode, set())
    filtered.sort(
        key=lambda r: (
            SEVERITY_RANK.get(r["importance"], 0),
            1 if (not preferred_desks or r["desk"] in preferred_desks) else 0,
            r["score"],
            r["source_count"],
        ),
        reverse=True,
    )

    top_items = filtered[: max(1, limit)]
    clusters = sorted(
        [r for r in filtered if r["source_count"] >= 2],
        key=lambda r: (r["source_count"], SEVERITY_RANK.get(r["importance"], 0), r["score"]),
        reverse=True,
    )[:10]
    regional_risk = sorted(region_scores.values(), key=lambda r: (r["score"], r["count"]), reverse=True)[:10]

    return {
        "mode": mode,
        "lang": lang,
        "window_hours": hours,
        "desk_filter": desk,
        "reference_time": ref_time.isoformat().replace("+00:00", "Z"),
        "last_crawl_at": news.get("last_crawl_at") or news.get("generated_at"),
        "market_meta": market_meta,
        "total_in_window": len(filtered),
        "rss_short_count": rss_short_count,
        "desk_counts": dict(sorted(desk_counts.items())),
        "market_quotes": quotes,
        "abnormal_moves": abnormal_moves,
        "top_items": top_items,
        "multi_source_clusters": clusters,
        "regional_risk": regional_risk,
    }


def render_markdown(ctx: dict[str, Any]) -> str:
    mm = ctx["market_meta"]
    lines = [
        f"# NewsWire Briefing Context ({ctx['mode']}, {ctx['lang']})",
        "",
        f"- **Last crawl**: `{ctx['last_crawl_at']}`",
        f"- **Market as of**: `{mm['as_of']}` ({mm['delay_note']})",
        f"- **Market stale**: `{mm['stale']}`",
        f"- **Window**: last `{ctx['window_hours']}h` · items=`{ctx['total_in_window']}` · rss_short=`{ctx['rss_short_count']}`",
    ]
    if mm["stale"]:
        lines.extend(["", "> ⚠️ **WARNING: Market snapshot is STALE.** Flag this prominently in the briefing."])
    if ctx["abnormal_moves"]:
        lines.extend(["", "## Abnormal Market Moves (|Δ| ≥ 3% or VIX ≥ 25)"])
        for q in ctx["abnormal_moves"]:
            pct = f"{q['change_pct']:+.2f}%" if isinstance(q.get("change_pct"), (int, float)) else "n/a"
            lines.append(f"- `{q['symbol']}` ({q['label']}): `{q['price']}` ({pct}) · 24h news={q['news_count_24h']}")
    if ctx["regional_risk"]:
        lines.extend(["", "## 24h Regional Risk Totals"])
        for reg in ctx["regional_risk"][:8]:
            lines.append(f"- `{reg['region']}`: score=`{reg['score']}`, count=`{reg['count']}`, max=`{reg['max_severity']}`")
    lines.extend(["", "## Top Items"])
    for item in ctx["top_items"][:15]:
        src_note = f" [{item['content_origin']}]" if item["content_origin"] in {"rss", "rss_short"} else ""
        tickers = f" tickers={','.join(item['tickers'])}" if item["tickers"] else ""
        lines.append(
            f"- **[{item['importance']}]** ({item['desk']} · score {item['score']} · {item['source_count']} src{src_note}) "
            f"{item['title']}{tickers} — [source]({item['url'] or '#'}) | [NewsWire]({item['permalink']})"
        )
    if ctx["multi_source_clusters"]:
        lines.extend(["", "## Multi-Source Clusters (≥ 2 sources)"])
        for cl in ctx["multi_source_clusters"][:8]:
            media = ", ".join(dict.fromkeys(s["media_name"] for s in cl["sources"] if s.get("media_name")))
            lines.append(f"- **{cl['source_count']} src** [{cl['importance']}] {cl['title']} ({media})")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build grounded context for newswire-intel-briefing.")
    parser.add_argument("--news", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--market", type=Path, default=ROOT / "data" / "market.json")
    parser.add_argument("--live", action="store_true", help="Fetch live news.json and market.json from GitHub Pages")
    parser.add_argument("--mode", choices=("pre-market", "post-market", "geo", "daily"), default="daily")
    parser.add_argument("--hours", type=int, default=24)
    parser.add_argument("--desk", default=None)
    parser.add_argument("--lang", choices=("zh-Hant", "en"), default="zh-Hant")
    parser.add_argument("--limit", type=int, default=25)
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args(argv)

    if args.live:
        news = _fetch_json(LIVE_NEWS_URL)
        market = _fetch_json(LIVE_MARKET_URL)
    else:
        news = _load_json(args.news)
        market = _load_json(args.market)

    ctx = build_context(
        news,
        market,
        mode=args.mode,
        hours=args.hours,
        desk=args.desk,
        lang=args.lang,
        limit=args.limit,
    )
    if args.as_json:
        print(json.dumps(ctx, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(ctx))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
