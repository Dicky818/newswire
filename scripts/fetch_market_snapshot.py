#!/usr/bin/env python3
"""Fetch delayed public market quotes (Yahoo Finance v8 chart API) and write data/market.json.

No API keys required; fails gracefully per symbol (carrying forward prior values
marked stale=True) and respects --allow-stale when all endpoints fail.
"""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import sys
from typing import Any
from urllib.parse import quote
import urllib.request

try:
    import httpx  # type: ignore
except ImportError:  # pragma: no cover - stdlib fallback
    httpx = None

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = "NewsWireMarketBot/1.0 (+https://github.com/Dicky818/newswire)"
CHART_HOSTS = (
    "https://query1.finance.yahoo.com",
    "https://query2.finance.yahoo.com",
)
REQUEST_TIMEOUT_SECONDS = 8.0
MAX_WORKERS = 4
GROUPS = ("indices", "commodities", "focus_tickers")

logger = logging.getLogger("fetch_market_snapshot")


def utc_now_iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_iso_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _positive_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num or num <= 0:  # reject NaN / non-positive
        return None
    return num


def compute_prev_close(result: dict[str, Any]) -> tuple[float | None, list[float]]:
    """Return (true_1d_prev_close, sparkline_5d).

    IMPORTANT: in Yahoo v8 chart `range=5d`, `meta.chartPreviousClose` is 5 trading
    days ago, NOT yesterday's close. We prefer `regularMarketPreviousClose` /
    `previousClose`, then the daily close bar prior to the current session date.
    """
    meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}
    timestamps = result.get("timestamp") if isinstance(result.get("timestamp"), list) else []
    indicators = result.get("indicators") if isinstance(result.get("indicators"), dict) else {}
    quote_list = indicators.get("quote") if isinstance(indicators.get("quote"), list) else []
    raw_closes = quote_list[0].get("close") if quote_list and isinstance(quote_list[0], dict) else []
    if not isinstance(raw_closes, list):
        raw_closes = []

    bars: list[tuple[int | None, float]] = []
    for idx, val in enumerate(raw_closes):
        close = _positive_float(val)
        if close is None:
            continue
        ts = timestamps[idx] if idx < len(timestamps) and isinstance(timestamps[idx], (int, float)) else None
        bars.append((int(ts) if ts is not None else None, close))

    sparkline = [round(c, 4) for _, c in bars[-5:]]

    # 1) Explicit previous close metadata if Yahoo includes it
    for key in ("regularMarketPreviousClose", "previousClose"):
        explicit = _positive_float(meta.get(key))
        if explicit is not None:
            return explicit, sparkline

    # 2) Derive prior-session close from daily bars
    if bars:
        market_ts = meta.get("regularMarketTime")
        last_ts, _ = bars[-1]
        if isinstance(market_ts, (int, float)) and last_ts is not None:
            market_date = datetime.fromtimestamp(int(market_ts), tz=timezone.utc).date()
            last_date = datetime.fromtimestamp(last_ts, tz=timezone.utc).date()
            if market_date == last_date and len(bars) >= 2:
                return bars[-2][1], sparkline
            if market_date > last_date:
                return bars[-1][1], sparkline
        if len(bars) >= 2:
            return bars[-2][1], sparkline
        return bars[-1][1], sparkline

    # 3) Last-resort fallback
    fallback = _positive_float(meta.get("chartPreviousClose"))
    return fallback, sparkline


def parse_chart_payload(
    spec: dict[str, Any],
    payload: dict[str, Any],
    thresholds: dict[str, Any],
    fetched_at: str,
) -> dict[str, Any]:
    chart = payload.get("chart") if isinstance(payload, dict) else None
    results = chart.get("result") if isinstance(chart, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise ValueError(f"Empty chart result for {spec['symbol']}")
    result = results[0]
    meta = result.get("meta") if isinstance(result.get("meta"), dict) else {}

    price = _positive_float(meta.get("regularMarketPrice"))
    prev_close, sparkline = compute_prev_close(result)
    if price is None and sparkline:
        price = sparkline[-1]
    if price is None:
        raise ValueError(f"Missing regularMarketPrice for {spec['symbol']}")

    change: float | None = None
    change_pct: float | None = None
    if prev_close is not None and prev_close > 0:
        change = round(price - prev_close, 4)
        change_pct = round(((price - prev_close) / prev_close) * 100.0, 2)

    default_abs_pct = float(thresholds.get("default_abs_pct", 3.0))
    alert_price = spec.get("alert_price")
    is_alert = False
    if change_pct is not None and abs(change_pct) >= default_abs_pct:
        is_alert = True
    if alert_price is not None and price >= float(alert_price):
        is_alert = True

    market_ts = meta.get("regularMarketTime")
    market_time_iso = (
        utc_now_iso(datetime.fromtimestamp(int(market_ts), tz=timezone.utc))
        if isinstance(market_ts, (int, float))
        else fetched_at
    )

    entry: dict[str, Any] = {
        "symbol": spec["symbol"],
        "name_zh": spec["name_zh"],
        "name_en": spec["name_en"],
        "region": spec.get("region", "GLOBAL"),
        "desk": spec.get("desk", ""),
        "price": round(price, 4),
        "prev_close": round(prev_close, 4) if prev_close is not None else None,
        "change": change,
        "change_pct": change_pct,
        "currency": meta.get("currency") or "",
        "exchange": meta.get("exchangeName") or "",
        "market_time": market_time_iso,
        "fetched_at": fetched_at,
        "sparkline_5d": sparkline,
        "is_alert": is_alert,
        "stale": False,
        "news_count_24h": 0,
        "dominant_sentiment": None,
    }
    if spec.get("unit"):
        entry["unit"] = spec["unit"]
    return entry


def _http_get_json(url: str, timeout: float = REQUEST_TIMEOUT_SECONDS) -> dict[str, Any]:
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if httpx is not None:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return resp.json()
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_symbol_payload(symbol: str, timeout: float = REQUEST_TIMEOUT_SECONDS) -> dict[str, Any]:
    encoded = quote(symbol, safe="")
    last_exc: Exception | None = None
    for host in CHART_HOSTS:
        url = f"{host}/v8/finance/chart/{encoded}?interval=1d&range=5d"
        try:
            return _http_get_json(url, timeout=timeout)
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(f"Failed all chart hosts for {symbol}: {last_exc}")


def attach_news_context(
    quotes: list[dict[str, Any]],
    news_items: list[dict[str, Any]],
    watchlist_specs: dict[str, dict[str, Any]],
    now: datetime,
) -> None:
    """Annotate each quote with 24h matching news count and dominant sentiment."""
    cutoff = now - timedelta(hours=24)
    recent: list[tuple[dict[str, Any], set[str], str]] = []
    for item in news_items:
        fetched = parse_iso_utc(item.get("fetched_at"))
        if fetched is None or fetched < cutoff:
            continue
        tickers = {str(t).upper() for t in (item.get("related_tickers") or [])}
        blob = " ".join(
            [
                str(item.get("title") or ""),
                " ".join(str(b) for b in (item.get("summary_bullets") or [])),
                " ".join(str(t) for t in (item.get("sub_tags") or [])),
            ]
        ).lower()
        recent.append((item, tickers, blob))

    for quote_entry in quotes:
        sym = quote_entry["symbol"]
        sym_upper = sym.upper()
        spec = watchlist_specs.get(sym, {})
        aliases = [str(a).lower() for a in (spec.get("aliases") or []) if a]
        sentiments: Counter[str] = Counter()
        count = 0
        for item, tickers, blob in recent:
            matched = sym_upper in tickers
            if not matched and aliases:
                matched = any(alias in blob for alias in aliases)
            if not matched:
                continue
            count += 1
            sent = item.get("market_sentiment")
            if sent in {"利好", "利空", "中性"}:
                sentiments[sent] += 1
        quote_entry["news_count_24h"] = count
        if sentiments:
            quote_entry["dominant_sentiment"] = sentiments.most_common(1)[0][0]
        else:
            quote_entry["dominant_sentiment"] = None


def _load_existing_quotes(existing_path: Path | None) -> tuple[dict[str, dict[str, Any]], dict[str, Any] | None]:
    if not existing_path or not existing_path.is_file():
        return {}, None
    try:
        payload = json.loads(existing_path.read_text(encoding="utf-8"))
    except Exception:
        return {}, None
    if not isinstance(payload, dict):
        return {}, None
    by_symbol: dict[str, dict[str, Any]] = {}
    for group in GROUPS:
        entries = payload.get(group)
        if isinstance(entries, list):
            for entry in entries:
                if isinstance(entry, dict) and entry.get("symbol"):
                    by_symbol[str(entry["symbol"])] = entry
    return by_symbol, payload


def _load_news_items(news_path: Path | None) -> list[dict[str, Any]]:
    if not news_path or not news_path.is_file():
        return []
    try:
        payload = json.loads(news_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if isinstance(payload, dict) and isinstance(payload.get("items"), list):
        return payload["items"]
    return []


def build_snapshot(
    watchlist: dict[str, Any],
    *,
    news_items: list[dict[str, Any]] | None = None,
    existing_path: Path | None = None,
    now: datetime | None = None,
    fetcher=fetch_symbol_payload,
    seed_only: bool = False,
) -> tuple[dict[str, Any], int]:
    """Fetch watchlist symbols and return (snapshot_payload, fetched_ok_count)."""
    current = now or datetime.now(timezone.utc)
    fetched_at = utc_now_iso(current)
    thresholds = watchlist.get("alert_thresholds") or {}
    existing_by_symbol, prev_payload = _load_existing_quotes(existing_path)

    all_specs: list[tuple[str, dict[str, Any]]] = []
    spec_map: dict[str, dict[str, Any]] = {}
    for group in GROUPS:
        for spec in watchlist.get(group) or []:
            all_specs.append((group, spec))
            spec_map[spec["symbol"]] = spec

    grouped: dict[str, list[dict[str, Any]]] = {g: [] for g in GROUPS}
    errors: list[dict[str, str]] = []
    fetched_ok = 0

    results_by_symbol: dict[str, dict[str, Any]] = {}
    if not seed_only and all_specs:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            future_map = {
                pool.submit(fetcher, spec["symbol"]): spec for _, spec in all_specs
            }
            for fut in as_completed(future_map):
                spec = future_map[fut]
                sym = spec["symbol"]
                try:
                    raw = fut.result()
                    results_by_symbol[sym] = parse_chart_payload(spec, raw, thresholds, fetched_at)
                    fetched_ok += 1
                except Exception as exc:
                    errors.append({"symbol": sym, "error": str(exc)[:200]})

    for group, spec in all_specs:
        sym = spec["symbol"]
        if sym in results_by_symbol:
            grouped[group].append(results_by_symbol[sym])
        elif sym in existing_by_symbol:
            carried = dict(existing_by_symbol[sym])
            carried["stale"] = True
            grouped[group].append(carried)
        elif seed_only:
            grouped[group].append(
                {
                    "symbol": sym,
                    "name_zh": spec["name_zh"],
                    "name_en": spec["name_en"],
                    "region": spec.get("region", "GLOBAL"),
                    "desk": spec.get("desk", ""),
                    "price": None,
                    "prev_close": None,
                    "change": None,
                    "change_pct": None,
                    "currency": "",
                    "exchange": "",
                    "market_time": None,
                    "fetched_at": None,
                    "sparkline_5d": [],
                    "is_alert": False,
                    "stale": True,
                    "news_count_24h": 0,
                    "dominant_sentiment": None,
                }
            )

    all_quotes = [q for g in GROUPS for q in grouped[g]]
    attach_news_context(all_quotes, news_items or [], spec_map, current)

    all_stale = bool(all_specs) and fetched_ok == 0
    as_of = fetched_at
    if all_stale and isinstance(prev_payload, dict) and prev_payload.get("as_of"):
        as_of = str(prev_payload["as_of"])

    snapshot: dict[str, Any] = {
        "schema_version": 1,
        "as_of": as_of,
        "generated_at": fetched_at,
        "source": "yahoo_chart_v8",
        "delay_note_zh": watchlist.get("delay_note_zh", "延遲公開市場報價僅供參考，非投資建議。"),
        "delay_note_en": watchlist.get("delay_note_en", "Delayed public market quotes for reference only; not investment advice."),
        "stale": all_stale,
        "stats": {
            "total_symbols": len(all_specs),
            "fetched_ok": fetched_ok,
            "failed": len(errors),
            "alerts": sum(1 for q in all_quotes if q.get("is_alert")),
        },
        "errors": errors[:20],
        "indices": grouped["indices"],
        "commodities": grouped["commodities"],
        "focus_tickers": grouped["focus_tickers"],
    }
    return snapshot, fetched_ok


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch delayed market snapshot into data/market.json.")
    parser.add_argument("--watchlist", type=Path, default=ROOT / "config" / "watchlist.json")
    parser.add_argument("--news", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--existing", type=Path, default=None)
    parser.add_argument("--output", type=Path, default=ROOT / "data" / "market.json")
    parser.add_argument("--allow-stale", action="store_true", help="Exit 0 even if all symbols fail")
    parser.add_argument("--seed-only", action="store_true", help="Write empty scaffold without network calls")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    watchlist = json.loads(args.watchlist.read_text(encoding="utf-8"))
    news_items = _load_news_items(args.news)
    existing_path = args.existing or args.output

    snapshot, fetched_ok = build_snapshot(
        watchlist,
        news_items=news_items,
        existing_path=existing_path,
        seed_only=args.seed_only,
    )
    atomic_write_json(args.output, snapshot)
    logger.info(
        "Wrote %s (ok=%d/%d, failed=%d, alerts=%d, stale=%s)",
        args.output,
        fetched_ok,
        snapshot["stats"]["total_symbols"],
        snapshot["stats"]["failed"],
        snapshot["stats"]["alerts"],
        snapshot["stale"],
    )
    if not args.seed_only and fetched_ok == 0 and not args.allow_stale:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
