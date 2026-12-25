#!/usr/bin/env python3
"""Dispatch NewsWire instant alerts to Telegram and Discord with anti-spam cooldown.

Credentials are read strictly from environment variables (never printed or persisted):
- TG_BOT_TOKEN, TG_CHAT_ID
- DISCORD_WEBHOOK_URL

When no channel credentials are configured (and not --dry-run), updates alert_state.json
cleanly and exits 0.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import html
import json
import logging
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit
import urllib.request

try:
    import httpx  # type: ignore
except ImportError:  # pragma: no cover - stdlib fallback
    httpx = None

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = "NewsWireAlertBot/1.0 (+https://github.com/Dicky818/newswire)"
SEVERITY_RANK = {"OPS": 1, "WATCH": 1, "P1": 2, "P0": 3}
DISCORD_COLORS = {
    "P0": 0xFF5C5C,
    "P1": 0xF5B14C,
    "WATCH": 0x2DD4A8,
    "OPS": 0xE67E22,
}
PRUNE_DAYS = 14

logger = logging.getLogger("dispatch_alerts")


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


def safe_http_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parts = urlsplit(value.strip())
    except ValueError:
        return None
    if parts.scheme in {"http", "https"} and parts.hostname and not parts.username and not parts.password:
        return value.strip()
    return None


def redact_secrets(text: str, secrets: list[str]) -> str:
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    result = re.sub(r"bot\d+:[A-Za-z0-9_-]{20,}", "bot[REDACTED]", result)
    result = re.sub(r"https://(?:canary\.|ptb\.)?discord\.com/api/webhooks/[^\s\"']+", "[REDACTED_WEBHOOK]", result)
    return result[:300]


def event_key(item: dict[str, Any]) -> str:
    base = str(item.get("url") or f"id:{item.get('id', '')}").strip()
    return hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]


def load_json_or_default(path: Path | None, default: Any) -> Any:
    if not path or not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def load_watchlist_tickers(watchlist: dict[str, Any]) -> set[str]:
    tickers: set[str] = set()
    for entry in watchlist.get("focus_tickers") or []:
        if isinstance(entry, dict) and entry.get("symbol"):
            tickers.add(str(entry["symbol"]).upper())
    return tickers


def evaluate_candidates(
    news_payload: dict[str, Any],
    state: dict[str, Any],
    config: dict[str, Any],
    watchlist_tickers: set[str],
    now: datetime,
) -> tuple[list[dict[str, Any]], int]:
    """Return (alerts_to_send, new_ops_consecutive_zero_feeds)."""
    cooldown = timedelta(minutes=int(config.get("cooldown_minutes", 60)))
    max_alerts = int(config.get("max_alerts_per_run", 10))
    p0_immediate = bool(config.get("p0_immediate", True))
    p1_enabled = bool(config.get("p1_enabled", True))
    watchlist_enabled = bool(config.get("watchlist_enabled", True))
    ops_threshold = int(config.get("ops_consecutive_failures_threshold", 3))
    site_url = str(config.get("site_url") or "https://dicky818.github.io/newswire").rstrip("/")

    sent_events: dict[str, dict[str, Any]] = state.get("sent_events") if isinstance(state.get("sent_events"), dict) else {}
    alerts: list[dict[str, Any]] = []

    # 1) Check ops consecutive failure rule
    stats = news_payload.get("stats") if isinstance(news_payload.get("stats"), dict) else {}
    feeds_ok = stats.get("feeds_ok")
    feeds_failed = stats.get("feeds_failed", 0)
    prev_zero = int(state.get("ops_consecutive_zero_feeds", 0))
    if isinstance(feeds_ok, int) and feeds_ok == 0 and int(feeds_failed or 0) > 0:
        new_zero = prev_zero + 1
    else:
        new_zero = 0

    if new_zero >= ops_threshold:
        ops_key = "ops-zero-feeds"
        prev_ops = sent_events.get(ops_key)
        last_ops_at = parse_iso_utc(prev_ops.get("sent_at")) if isinstance(prev_ops, dict) else None
        if last_ops_at is None or (now - last_ops_at) >= cooldown:
            alerts.append(
                {
                    "key": ops_key,
                    "level": "OPS",
                    "title": f"NewsWire Crawler Alert: {new_zero} consecutive runs with 0 healthy feeds",
                    "desk": "Operations",
                    "source": "GitHub Actions",
                    "source_count": 0,
                    "tickers": [],
                    "sentiment": None,
                    "bullets": [
                        f"feeds_ok=0, feeds_failed={feeds_failed} for {new_zero} consecutive scheduled runs.",
                        "Existing news.json was preserved by fail-closed protection.",
                        "Run newswire-crawler-doctor or inspect recent GitHub Actions logs.",
                    ],
                    "url": "https://github.com/Dicky818/newswire/actions",
                    "permalink": f"{site_url}/",
                    "urgent": True,
                }
            )

    # 2) Evaluate news items
    items = news_payload.get("items") if isinstance(news_payload.get("items"), list) else []
    for item in items:
        if not isinstance(item, dict):
            continue
        importance = str(item.get("importance_level") or "P2")
        item_tickers = [str(t).upper() for t in (item.get("related_tickers") or [])]
        matched_watch = [t for t in item_tickers if t in watchlist_tickers]

        level: str | None = None
        if importance == "P0" and p0_immediate:
            level = "P0"
        elif importance == "P1" and p1_enabled:
            level = "P1"
        elif matched_watch and watchlist_enabled:
            level = "WATCH"
        if level is None:
            continue

        key = event_key(item)
        sources = item.get("related_sources") or []
        source_count = max(1, len(sources)) if isinstance(sources, list) else 1
        prev = sent_events.get(key)
        should_send = False
        if not isinstance(prev, dict):
            should_send = True
        else:
            prev_level = str(prev.get("level") or "")
            prev_count = int(prev.get("source_count", 1))
            prev_time = parse_iso_utc(prev.get("sent_at"))
            if level == "P0" and SEVERITY_RANK.get(prev_level, 0) < SEVERITY_RANK["P0"]:
                should_send = True
            elif (
                level in {"P1", "WATCH"}
                and source_count > prev_count
                and (prev_time is None or (now - prev_time) >= cooldown)
            ):
                should_send = True

        if not should_send:
            continue

        translations = item.get("translations") if isinstance(item.get("translations"), dict) else {}
        zh = translations.get("zh-Hant") if isinstance(translations.get("zh-Hant"), dict) else None
        title = (zh.get("title") if zh and zh.get("title") else item.get("title")) or ""
        bullets = (
            zh.get("summary_bullets")
            if zh and isinstance(zh.get("summary_bullets"), list) and zh["summary_bullets"]
            else (item.get("summary_bullets") or [])
        )

        alerts.append(
            {
                "key": key,
                "level": level,
                "title": str(title),
                "desk": str(item.get("primary_category") or ""),
                "source": str(item.get("media_name") or ""),
                "source_count": source_count,
                "tickers": matched_watch or item_tickers[:5],
                "sentiment": item.get("market_sentiment"),
                "bullets": [str(b) for b in bullets[:3]],
                "url": safe_http_url(item.get("url")),
                "permalink": f"{site_url}/#/news/{item.get('id')}" if item.get("id") is not None else f"{site_url}/",
                "urgent": level == "P0",
            }
        )

    alerts.sort(key=lambda a: (SEVERITY_RANK.get(a["level"], 0), a["source_count"]), reverse=True)
    return alerts[:max_alerts], new_zero


def format_telegram_messages(alerts: list[dict[str, Any]], max_chars: int = 4000) -> list[tuple[str, bool]]:
    """Return list of (html_text, disable_notification) chunks each <= max_chars."""
    if not alerts:
        return []
    blocks: list[tuple[str, bool]] = []
    for alert in alerts:
        badge = {"P0": "🚨 [P0]", "P1": "🟠 [P1]", "WATCH": "🟢 [WATCH]", "OPS": "⚠️ [OPS]"}.get(alert["level"], "[INFO]")
        parts = [f"<b>{html.escape(badge)} {html.escape(alert['title'])}</b>"]
        meta_bits = [alert["desk"], alert["source"]]
        if alert["source_count"] > 1:
            meta_bits.append(f"{alert['source_count']} sources")
        if alert["tickers"]:
            meta_bits.append(" ".join(f"${t}" for t in alert["tickers"][:5]))
        if alert.get("sentiment"):
            meta_bits.append(str(alert["sentiment"]))
        parts.append(html.escape(" · ".join(b for b in meta_bits if b)))
        for b in alert.get("bullets") or []:
            parts.append(f"• {html.escape(b)}")
        links: list[str] = []
        if alert.get("url"):
            links.append(f'<a href="{html.escape(alert["url"], quote=True)}">Source</a>')
        if alert.get("permalink"):
            links.append(f'<a href="{html.escape(alert["permalink"], quote=True)}">NewsWire</a>')
        if links:
            parts.append(" | ".join(links))
        block = "\n".join(parts)
        if len(block) > max_chars:
            block = block[: max_chars - 3] + "..."
        blocks.append((block, not alert.get("urgent", False)))

    # Group adjacent blocks with same notification urgency within max_chars
    chunks: list[tuple[str, bool]] = []
    for text, silent in blocks:
        if chunks and chunks[-1][1] == silent and len(chunks[-1][0]) + 2 + len(text) <= max_chars:
            chunks[-1] = (chunks[-1][0] + "\n\n" + text, silent)
        else:
            chunks.append((text, silent))
    return chunks


def format_discord_batches(alerts: list[dict[str, Any]], max_embeds: int = 5) -> list[list[dict[str, Any]]]:
    embeds: list[dict[str, Any]] = []
    for alert in alerts:
        desc_lines = [f"• {b}" for b in (alert.get("bullets") or [])]
        meta_bits = [alert["desk"], alert["source"]]
        if alert["source_count"] > 1:
            meta_bits.append(f"{alert['source_count']} sources")
        if alert["tickers"]:
            meta_bits.append(", ".join(alert["tickers"][:5]))
        if alert.get("sentiment"):
            meta_bits.append(str(alert["sentiment"]))
        footer_text = " · ".join(b for b in meta_bits if b)
        embed: dict[str, Any] = {
            "title": f"[{alert['level']}] {alert['title']}"[:250],
            "description": "\n".join(desc_lines)[:1900],
            "color": DISCORD_COLORS.get(alert["level"], 0x2DD4A8),
            "footer": {"text": footer_text[:200]},
        }
        target_url = safe_http_url(alert.get("permalink")) or safe_http_url(alert.get("url"))
        if target_url:
            embed["url"] = target_url
        embeds.append(embed)
    return [embeds[i : i + max_embeds] for i in range(0, len(embeds), max_embeds)]


def _http_post_json(url: str, payload: dict[str, Any], timeout: float = 10.0) -> None:
    headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    if httpx is not None:
        with httpx.Client(timeout=timeout, headers=headers) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            return
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def prune_sent_events(sent_events: dict[str, dict[str, Any]], now: datetime) -> dict[str, dict[str, Any]]:
    cutoff = now - timedelta(days=PRUNE_DAYS)
    kept: dict[str, dict[str, Any]] = {}
    for key, rec in sent_events.items():
        if not isinstance(rec, dict):
            continue
        ts = parse_iso_utc(rec.get("sent_at"))
        if ts is None or ts >= cutoff:
            kept[key] = rec
    return kept


def dispatch(
    news_payload: dict[str, Any],
    watchlist: dict[str, Any],
    config: dict[str, Any],
    state: dict[str, Any],
    *,
    env: dict[str, str] | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    poster=_http_post_json,
) -> tuple[dict[str, Any], dict[str, Any]]:
    current = now or datetime.now(timezone.utc)
    environ = env if env is not None else os.environ
    tg_token = (environ.get("TG_BOT_TOKEN") or "").strip()
    tg_chat_id = (environ.get("TG_CHAT_ID") or "").strip()
    discord_url = (environ.get("DISCORD_WEBHOOK_URL") or "").strip()
    secret_values = [tg_token, tg_chat_id, discord_url]

    channels_configured: list[str] = []
    if tg_token and tg_chat_id:
        channels_configured.append("telegram")
    if discord_url:
        channels_configured.append("discord")

    watchlist_tickers = load_watchlist_tickers(watchlist)
    alerts, new_zero = evaluate_candidates(news_payload, state, config, watchlist_tickers, current)

    sent_events = prune_sent_events(
        state.get("sent_events") if isinstance(state.get("sent_events"), dict) else {},
        current,
    )
    summary: dict[str, Any] = {
        "channels_configured": channels_configured,
        "candidates": len(alerts),
        "telegram_sent": 0,
        "discord_sent": 0,
        "errors": [],
        "dry_run": dry_run,
    }

    sent_any_channel = False
    if alerts and channels_configured and not dry_run:
        channels_cfg = config.get("channels") or {}
        if "telegram" in channels_configured:
            max_chars = int((channels_cfg.get("telegram") or {}).get("max_chars", 4000))
            tg_endpoint = f"https://api.telegram.org/bot{tg_token}/sendMessage"
            for text, silent in format_telegram_messages(alerts, max_chars=max_chars):
                try:
                    poster(
                        tg_endpoint,
                        {
                            "chat_id": tg_chat_id,
                            "text": text,
                            "parse_mode": "HTML",
                            "disable_web_page_preview": True,
                            "disable_notification": silent,
                        },
                    )
                    summary["telegram_sent"] += 1
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"telegram: {redact_secrets(str(exc), secret_values)}")

        if "discord" in channels_configured:
            max_embeds = int((channels_cfg.get("discord") or {}).get("max_embeds_per_post", 5))
            username = (channels_cfg.get("discord") or {}).get("username", "NewsWire Bot")
            for batch in format_discord_batches(alerts, max_embeds=max_embeds):
                try:
                    poster(discord_url, {"username": username, "embeds": batch})
                    summary["discord_sent"] += len(batch)
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"discord: {redact_secrets(str(exc), secret_values)}")

        if sent_any_channel:
            now_iso = utc_now_iso(current)
            for alert in alerts:
                sent_events[alert["key"]] = {
                    "level": alert["level"],
                    "source_count": alert["source_count"],
                    "sent_at": now_iso,
                }
    elif dry_run and alerts:
        summary["preview_telegram"] = [text for text, _ in format_telegram_messages(alerts)]
        summary["preview_discord"] = format_discord_batches(alerts)

    updated_state: dict[str, Any] = {
        "schema_version": 1,
        "last_run_at": utc_now_iso(current),
        "channels_configured": channels_configured,
        "ops_consecutive_zero_feeds": new_zero,
        "last_summary": {
            "candidates": summary["candidates"],
            "telegram_sent": summary["telegram_sent"],
            "discord_sent": summary["discord_sent"],
            "error_count": len(summary["errors"]),
        },
        "sent_events": sent_events,
    }
    return updated_state, summary


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dispatch NewsWire alerts to Telegram / Discord.")
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "alerts.json")
    parser.add_argument("--watchlist", type=Path, default=ROOT / "config" / "watchlist.json")
    parser.add_argument("--news", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--market", type=Path, default=ROOT / "data" / "market.json")
    parser.add_argument("--state", type=Path, default=ROOT / "data" / "alert_state.json")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_json_or_default(args.config, {})
    watchlist = load_json_or_default(args.watchlist, {})
    news_payload = load_json_or_default(args.news, {})
    state = load_json_or_default(args.state, {})

    updated_state, summary = dispatch(
        news_payload,
        watchlist,
        config,
        state,
        dry_run=args.dry_run,
    )
    if not args.dry_run:
        atomic_write_json(args.state, updated_state)
    logger.info(
        "Alert dispatch finished (channels=%s, candidates=%d, tg=%d, discord=%d, errors=%d, dry_run=%s)",
        summary["channels_configured"],
        summary["candidates"],
        summary["telegram_sent"],
        summary["discord_sent"],
        len(summary["errors"]),
        args.dry_run,
    )
    if args.dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
