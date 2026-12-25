#!/usr/bin/env python3
"""Dispatch NewsWire instant alerts & scheduled email digests with anti-spam cooldown.

Credentials are read strictly from environment variables (never printed or persisted):
- TG_BOT_TOKEN, TG_CHAT_ID
- DISCORD_WEBHOOK_URL
- SLACK_WEBHOOK_URL
- NTFY_TOPIC_URL
- BARK_KEY (optional BARK_SERVER_URL)
- FEISHU_WEBHOOK, DINGTALK_WEBHOOK, WECOM_WEBHOOK
- Email digest: (RESEND_API_KEY + ALERT_EMAIL_TO) or (SMTP_HOST + SMTP_PORT + SMTP_USER + SMTP_PASS + ALERT_EMAIL_TO)

When no channel credentials are configured (and not --dry-run), updates alert_state.json
cleanly and exits 0.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import html
import json
import logging
import os
from pathlib import Path
import re
import smtplib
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
SLACK_COLORS = {
    "P0": "#ff5c5c",
    "P1": "#f5b14c",
    "WATCH": "#2dd4a8",
    "OPS": "#e67e22",
}
HKT = timezone(timedelta(hours=8))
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


def redact_secrets(text: str, secrets: list[str]) -> str:
    result = text
    for secret in secrets:
        if secret:
            result = result.replace(secret, "[REDACTED]")
    result = re.sub(r"bot\d+:[A-Za-z0-9_-]{20,}", "bot[REDACTED]", result)
    result = re.sub(r"https://(?:canary\.|ptb\.)?discord\.com/api/webhooks/[^\s\"']+", "[REDACTED_WEBHOOK]", result)
    result = re.sub(r"https://hooks\.slack\.com/services/[^\s\"']+", "[REDACTED_SLACK_WEBHOOK]", result)
    result = re.sub(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[^\s\"']+", "[REDACTED_FEISHU_WEBHOOK]", result)
    result = re.sub(r"access_token=[A-Za-z0-9_-]+", "access_token=[REDACTED]", result)
    result = re.sub(r"(\bkey=)[A-Za-z0-9_-]+", r"\1[REDACTED]", result)
    result = re.sub(r"\bre_[A-Za-z0-9_]{20,}\b", "[REDACTED_RESEND_KEY]", result)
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


def _meta_line(alert: dict[str, Any]) -> str:
    bits = [alert["desk"], alert["source"]]
    if alert["source_count"] > 1:
        bits.append(f"{alert['source_count']} sources")
    if alert["tickers"]:
        bits.append(" ".join(f"${t}" for t in alert["tickers"][:5]))
    if alert.get("sentiment"):
        bits.append(str(alert["sentiment"]))
    return " · ".join(b for b in bits if b)


def _truncate_utf8(text: str, max_bytes: int, suffix: str = "...") -> str:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    budget = max(0, max_bytes - len(suffix.encode("utf-8")))
    return encoded[:budget].decode("utf-8", errors="ignore") + suffix


def chunk_by_utf8_bytes(blocks: list[str], max_bytes: int, sep: str = "\n\n") -> list[str]:
    """Pack text blocks into chunks whose UTF-8 byte length is <= max_bytes."""
    if not blocks:
        return []
    sep_bytes = len(sep.encode("utf-8"))
    chunks: list[str] = []
    current = ""
    current_bytes = 0
    for raw in blocks:
        piece = _truncate_utf8(raw, max_bytes)
        piece_bytes = len(piece.encode("utf-8"))
        if not current:
            current, current_bytes = piece, piece_bytes
        elif current_bytes + sep_bytes + piece_bytes <= max_bytes:
            current = f"{current}{sep}{piece}"
            current_bytes += sep_bytes + piece_bytes
        else:
            chunks.append(current)
            current, current_bytes = piece, piece_bytes
    if current:
        chunks.append(current)
    return chunks


def format_telegram_messages(alerts: list[dict[str, Any]], max_chars: int = 4000) -> list[tuple[str, bool]]:
    """Return list of (html_text, disable_notification) chunks each <= max_chars."""
    if not alerts:
        return []
    blocks: list[tuple[str, bool]] = []
    for alert in alerts:
        badge = {"P0": "🚨 [P0]", "P1": "🟠 [P1]", "WATCH": "🟢 [WATCH]", "OPS": "⚠️ [OPS]"}.get(alert["level"], "[INFO]")
        parts = [f"<b>{html.escape(badge)} {html.escape(alert['title'])}</b>", html.escape(_meta_line(alert))]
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
        embed: dict[str, Any] = {
            "title": f"[{alert['level']}] {alert['title']}"[:250],
            "description": "\n".join(desc_lines)[:1900],
            "color": DISCORD_COLORS.get(alert["level"], 0x2DD4A8),
            "footer": {"text": _meta_line(alert)[:200]},
        }
        target_url = safe_http_url(alert.get("permalink")) or safe_http_url(alert.get("url"))
        if target_url:
            embed["url"] = target_url
        embeds.append(embed)
    return [embeds[i : i + max_embeds] for i in range(0, len(embeds), max_embeds)]


def format_slack_batches(alerts: list[dict[str, Any]], max_attachments: int = 5) -> list[dict[str, Any]]:
    attachments: list[dict[str, Any]] = []
    for alert in alerts:
        lines = [f"• {b}" for b in (alert.get("bullets") or [])]
        links: list[str] = []
        if alert.get("url"):
            links.append(f"<{alert['url']}|Source>")
        if alert.get("permalink"):
            links.append(f"<{alert['permalink']}|NewsWire>")
        if links:
            lines.append(" | ".join(links))
        attachments.append(
            {
                "color": SLACK_COLORS.get(alert["level"], "#2dd4a8"),
                "title": f"[{alert['level']}] {alert['title']}"[:250],
                "title_link": safe_http_url(alert.get("permalink")) or safe_http_url(alert.get("url")) or "",
                "text": "\n".join(lines)[:2000],
                "footer": _meta_line(alert)[:200],
            }
        )
    return [
        {"attachments": attachments[i : i + max_attachments]}
        for i in range(0, len(attachments), max_attachments)
    ]


def format_plain_blocks(alerts: list[dict[str, Any]]) -> list[str]:
    blocks: list[str] = []
    for alert in alerts:
        lines = [f"[{alert['level']}] {alert['title']}", _meta_line(alert)]
        for b in alert.get("bullets") or []:
            lines.append(f"• {b}")
        if alert.get("url"):
            lines.append(f"Source: {alert['url']}")
        if alert.get("permalink"):
            lines.append(f"NewsWire: {alert['permalink']}")
        blocks.append("\n".join(lines))
    return blocks


def format_markdown_blocks(alerts: list[dict[str, Any]]) -> list[str]:
    blocks: list[str] = []
    for alert in alerts:
        lines = [f"### [{alert['level']}] {alert['title']}", f"> {_meta_line(alert)}"]
        for b in alert.get("bullets") or []:
            lines.append(f"- {b}")
        links: list[str] = []
        if alert.get("url"):
            links.append(f"[Source]({alert['url']})")
        if alert.get("permalink"):
            links.append(f"[NewsWire]({alert['permalink']})")
        if links:
            lines.append(" | ".join(links))
        blocks.append("\n".join(lines))
    return blocks


def active_digest_slot(now: datetime, digest_cfg: dict[str, Any]) -> str | None:
    if not digest_cfg.get("enabled", True):
        return None
    windows = digest_cfg.get("hkt_windows") or ["08:30", "20:30"]
    tol = int(digest_cfg.get("window_tolerance_minutes", 20))
    now_hkt = now.astimezone(HKT)
    for win in windows:
        try:
            hh, mm = [int(p) for p in str(win).split(":", 1)]
        except ValueError:
            continue
        target = now_hkt.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if abs((now_hkt - target).total_seconds()) <= tol * 60:
            return f"{now_hkt.strftime('%Y-%m-%d')}-{hh:02d}:{mm:02d}"
    return None


def format_email_digest_html(
    news_payload: dict[str, Any],
    market_payload: dict[str, Any] | None,
    config: dict[str, Any],
    now: datetime,
) -> tuple[str, str]:
    """Build (subject, html_body) capped strictly under email_digest.max_bytes."""
    digest_cfg = (config.get("channels") or {}).get("email_digest") or {}
    max_bytes = int(digest_cfg.get("max_bytes", 88000))
    max_items = int(digest_cfg.get("max_items", 15))
    site_url = str(config.get("site_url") or "https://dicky818.github.io/newswire").rstrip("/")
    now_hkt = now.astimezone(HKT)
    subject = f"NewsWire 戰情簡報 — {now_hkt.strftime('%Y-%m-%d %H:%M')} HKT"

    market_rows: list[str] = []
    if isinstance(market_payload, dict):
        stale_note = " (STALE)" if market_payload.get("stale") else ""
        for group in ("indices", "commodities"):
            for q in (market_payload.get(group) or [])[:8]:
                if not isinstance(q, dict):
                    continue
                sym = html.escape(str(q.get("symbol") or ""))
                price = html.escape(str(q.get("price") if q.get("price") is not None else "n/a"))
                chg = q.get("change_pct")
                chg_str = f"{chg:+.2f}%" if isinstance(chg, (int, float)) else "n/a"
                color = "#0e7a56" if isinstance(chg, (int, float)) and chg >= 0 else "#b42318"
                market_rows.append(
                    f"<tr><td style='padding:4px 8px;border-bottom:1px solid #eee;'>{sym}</td>"
                    f"<td style='padding:4px 8px;text-align:right;border-bottom:1px solid #eee;'>{price}</td>"
                    f"<td style='padding:4px 8px;text-align:right;color:{color};border-bottom:1px solid #eee;'>{html.escape(chg_str)}</td></tr>"
                )
        market_header = f"<p style='font-size:12px;color:#555;'>Market snapshot: {html.escape(str(market_payload.get('as_of') or 'n/a'))}{stale_note}</p>"
    else:
        market_header = ""

    raw_items = news_payload.get("items") if isinstance(news_payload.get("items"), list) else []
    ranked = sorted(
        [i for i in raw_items if isinstance(i, dict)],
        key=lambda i: (
            {"P0": 4, "P1": 3, "P2": 2, "P3": 1}.get(str(i.get("importance_level") or "P2"), 1),
            float((i.get("score_breakdown") or {}).get("total", 0)) if isinstance(i.get("score_breakdown"), dict) else 0.0,
        ),
        reverse=True,
    )[:max_items]

    footer = (
        f"<hr style='border:none;border-top:1px solid #ddd;margin:16px 0;'>"
        f"<p style='font-size:12px;color:#666;'>NewsWire · <a href='{html.escape(site_url, quote=True)}/'>{html.escape(site_url)}/</a>"
        f" · 延遲報價與摘要僅供資訊參考，非投資建議。</p></body></html>"
    )
    prefix_parts = [
        "<!doctype html><html><body style='font-family:sans-serif;color:#111;max-width:680px;margin:0 auto;'>",
        f"<h2 style='margin-bottom:4px;'>{html.escape(subject)}</h2>",
        market_header,
    ]
    if market_rows:
        prefix_parts.append(
            "<table style='width:100%;border-collapse:collapse;font-size:13px;margin-bottom:16px;'>"
            "<thead><tr><th style='text-align:left;padding:4px 8px;'>Symbol</th>"
            "<th style='text-align:right;padding:4px 8px;'>Price</th>"
            "<th style='text-align:right;padding:4px 8px;'>1D</th></tr></thead>"
            f"<tbody>{''.join(market_rows)}</tbody></table>"
        )
    prefix_parts.append("<h3>焦點情報</h3><ul style='padding-left:18px;'>")
    prefix = "".join(prefix_parts)
    closing = "</ul>" + footer

    item_htmls: list[str] = []
    used_bytes = len((prefix + closing).encode("utf-8"))
    for item in ranked:
        translations = item.get("translations") if isinstance(item.get("translations"), dict) else {}
        zh = translations.get("zh-Hant") if isinstance(translations.get("zh-Hant"), dict) else None
        title = (zh.get("title") if zh and zh.get("title") else item.get("title")) or ""
        imp = html.escape(str(item.get("importance_level") or "P2"))
        desk = html.escape(str(item.get("primary_category") or ""))
        media = html.escape(str(item.get("media_name") or ""))
        url = safe_http_url(item.get("url"))
        link = f"<a href='{html.escape(url, quote=True)}'>{html.escape(str(title))}</a>" if url else html.escape(str(title))
        li = f"<li style='margin-bottom:8px;'><b>[{imp}]</b> ({desk} · {media}) {link}</li>"
        li_bytes = len(li.encode("utf-8"))
        if used_bytes + li_bytes > max_bytes:
            break
        item_htmls.append(li)
        used_bytes += li_bytes

    return subject, prefix + "".join(item_htmls) + closing


def _http_post_json(
    url: str,
    payload: dict[str, Any],
    timeout: float = 10.0,
    headers: dict[str, str] | None = None,
) -> None:
    req_headers = {"User-Agent": USER_AGENT, "Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    if httpx is not None:
        with httpx.Client(timeout=timeout, headers=req_headers) as client:
            resp = client.post(url, json=payload)
            resp.raise_for_status()
            return
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def _http_post_text(
    url: str,
    body: str,
    timeout: float = 10.0,
    headers: dict[str, str] | None = None,
) -> None:
    req_headers = {"User-Agent": USER_AGENT, "Content-Type": "text/plain; charset=utf-8"}
    if headers:
        req_headers.update(headers)
    data = body.encode("utf-8")
    if httpx is not None:
        with httpx.Client(timeout=timeout, headers=req_headers) as client:
            resp = client.post(url, content=data)
            resp.raise_for_status()
            return
    req = urllib.request.Request(url, data=data, headers=req_headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        resp.read()


def _send_smtp_html(
    host: str,
    port: int,
    user: str,
    password: str,
    mail_from: str,
    mail_to: list[str],
    subject: str,
    html_body: str,
) -> None:
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = ", ".join(mail_to)
    msg.set_content("View this message in an HTML-capable email client.")
    msg.add_alternative(html_body, subtype="html")
    with smtplib.SMTP(host, port, timeout=15) as server:
        server.starttls()
        if user and password:
            server.login(user, password)
        server.send_message(msg)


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
    market_payload: dict[str, Any] | None = None,
    mode: str = "auto",
    env: dict[str, str] | None = None,
    now: datetime | None = None,
    dry_run: bool = False,
    poster=_http_post_json,
    raw_poster=_http_post_text,
    smtp_sender=_send_smtp_html,
) -> tuple[dict[str, Any], dict[str, Any]]:
    current = now or datetime.now(timezone.utc)
    environ = env if env is not None else os.environ

    tg_token = (environ.get("TG_BOT_TOKEN") or "").strip()
    tg_chat_id = (environ.get("TG_CHAT_ID") or "").strip()
    discord_url = (environ.get("DISCORD_WEBHOOK_URL") or "").strip()
    slack_url = (environ.get("SLACK_WEBHOOK_URL") or "").strip()
    ntfy_url = (environ.get("NTFY_TOPIC_URL") or "").strip()
    bark_key = (environ.get("BARK_KEY") or "").strip()
    channels_cfg = config.get("channels") or {}
    bark_server = (environ.get("BARK_SERVER_URL") or (channels_cfg.get("bark") or {}).get("server_url") or "https://api.day.app").strip().rstrip("/")
    feishu_url = (environ.get("FEISHU_WEBHOOK") or "").strip()
    dingtalk_url = (environ.get("DINGTALK_WEBHOOK") or "").strip()
    wecom_url = (environ.get("WECOM_WEBHOOK") or "").strip()
    resend_key = (environ.get("RESEND_API_KEY") or "").strip()
    smtp_host = (environ.get("SMTP_HOST") or "").strip()
    smtp_port = int((environ.get("SMTP_PORT") or "587").strip() or "587")
    smtp_user = (environ.get("SMTP_USER") or "").strip()
    smtp_pass = (environ.get("SMTP_PASS") or "").strip()
    email_to = [e.strip() for e in (environ.get("ALERT_EMAIL_TO") or "").split(",") if e.strip()]
    email_from = (environ.get("ALERT_EMAIL_FROM") or smtp_user or "NewsWire <onboarding@resend.dev>").strip()

    secret_values = [
        tg_token, tg_chat_id, discord_url, slack_url, ntfy_url,
        bark_key, feishu_url, dingtalk_url, wecom_url, resend_key, smtp_pass,
    ]

    channels_configured: list[str] = []
    if tg_token and tg_chat_id:
        channels_configured.append("telegram")
    if discord_url:
        channels_configured.append("discord")
    if slack_url:
        channels_configured.append("slack")
    if ntfy_url:
        channels_configured.append("ntfy")
    if bark_key:
        channels_configured.append("bark")
    if feishu_url:
        channels_configured.append("feishu")
    if dingtalk_url:
        channels_configured.append("dingtalk")
    if wecom_url:
        channels_configured.append("wecom")
    if email_to and (resend_key or smtp_host):
        channels_configured.append("email_digest")

    watchlist_tickers = load_watchlist_tickers(watchlist)
    run_instant = mode in {"instant", "auto"}
    run_digest = mode in {"digest", "auto"}

    if run_instant:
        alerts, new_zero = evaluate_candidates(news_payload, state, config, watchlist_tickers, current)
    else:
        alerts, new_zero = [], int(state.get("ops_consecutive_zero_feeds", 0))

    sent_events = prune_sent_events(
        state.get("sent_events") if isinstance(state.get("sent_events"), dict) else {},
        current,
    )
    sent_digests = prune_sent_events(
        state.get("sent_digests") if isinstance(state.get("sent_digests"), dict) else {},
        current,
    )

    summary: dict[str, Any] = {
        "channels_configured": channels_configured,
        "candidates": len(alerts),
        "telegram_sent": 0,
        "discord_sent": 0,
        "slack_sent": 0,
        "ntfy_sent": 0,
        "bark_sent": 0,
        "feishu_sent": 0,
        "dingtalk_sent": 0,
        "wecom_sent": 0,
        "email_digest_sent": 0,
        "errors": [],
        "dry_run": dry_run,
    }

    sent_any_channel = False
    if alerts and channels_configured and not dry_run:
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

        if "slack" in channels_configured:
            max_blocks = int((channels_cfg.get("slack") or {}).get("max_blocks", 5))
            for payload in format_slack_batches(alerts, max_attachments=max_blocks):
                try:
                    poster(slack_url, payload)
                    summary["slack_sent"] += len(payload["attachments"])
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"slack: {redact_secrets(str(exc), secret_values)}")

        if "ntfy" in channels_configured:
            ntfy_cfg = channels_cfg.get("ntfy") or {}
            for alert in alerts:
                try:
                    priority = ntfy_cfg.get("priority_p0", "urgent") if alert["urgent"] else ntfy_cfg.get("priority_default", "default")
                    headers = {
                        "Title": f"[{alert['level']}] {alert['title']}"[:120],
                        "Priority": str(priority),
                        "Tags": "rotating_light" if alert["urgent"] else "newspaper",
                    }
                    click_url = safe_http_url(alert.get("permalink")) or safe_http_url(alert.get("url"))
                    if click_url:
                        headers["Click"] = click_url
                    body = "\n".join(f"• {b}" for b in (alert.get("bullets") or [])) or alert["title"]
                    raw_poster(ntfy_url, body, headers=headers)
                    summary["ntfy_sent"] += 1
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"ntfy: {redact_secrets(str(exc), secret_values)}")

        if "bark" in channels_configured:
            bark_group = (channels_cfg.get("bark") or {}).get("group", "NewsWire")
            bark_endpoint = f"{bark_server}/{bark_key}"
            for alert in alerts:
                try:
                    bark_payload: dict[str, Any] = {
                        "title": f"[{alert['level']}] {alert['title']}"[:150],
                        "body": ("\n".join(alert.get("bullets") or []) or _meta_line(alert))[:500],
                        "group": bark_group,
                        "level": "timeSensitive" if alert["urgent"] else "active",
                    }
                    target_url = safe_http_url(alert.get("permalink")) or safe_http_url(alert.get("url"))
                    if target_url:
                        bark_payload["url"] = target_url
                    poster(bark_endpoint, bark_payload)
                    summary["bark_sent"] += 1
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"bark: {redact_secrets(str(exc), secret_values)}")

        if "feishu" in channels_configured:
            max_bytes = int((channels_cfg.get("feishu") or {}).get("max_bytes", 28000))
            for chunk in chunk_by_utf8_bytes(format_plain_blocks(alerts), max_bytes=max_bytes):
                try:
                    poster(feishu_url, {"msg_type": "text", "content": {"text": chunk}})
                    summary["feishu_sent"] += 1
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"feishu: {redact_secrets(str(exc), secret_values)}")

        if "dingtalk" in channels_configured:
            max_bytes = int((channels_cfg.get("dingtalk") or {}).get("max_bytes", 18000))
            for chunk in chunk_by_utf8_bytes(format_markdown_blocks(alerts), max_bytes=max_bytes):
                try:
                    poster(dingtalk_url, {"msgtype": "markdown", "markdown": {"title": "NewsWire Alert", "text": chunk}})
                    summary["dingtalk_sent"] += 1
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"dingtalk: {redact_secrets(str(exc), secret_values)}")

        if "wecom" in channels_configured:
            max_bytes = int((channels_cfg.get("wecom") or {}).get("max_bytes", 3800))
            for chunk in chunk_by_utf8_bytes(format_markdown_blocks(alerts), max_bytes=max_bytes):
                try:
                    poster(wecom_url, {"msgtype": "markdown", "markdown": {"content": chunk}})
                    summary["wecom_sent"] += 1
                    sent_any_channel = True
                except Exception as exc:
                    summary["errors"].append(f"wecom: {redact_secrets(str(exc), secret_values)}")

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

    # Scheduled email digest (HKT 08:30 / 20:30 windows, deduped per slot)
    if run_digest and ("email_digest" in channels_configured or dry_run):
        digest_cfg = channels_cfg.get("email_digest") or {}
        slot = active_digest_slot(current, digest_cfg) if mode == "auto" else f"manual-{current.strftime('%Y%m%d%H%M')}"
        if slot and slot not in sent_digests:
            subject, html_body = format_email_digest_html(news_payload, market_payload, config, current)
            if dry_run:
                summary["preview_email_digest_subject"] = subject
                summary["preview_email_digest_bytes"] = len(html_body.encode("utf-8"))
            elif resend_key:
                try:
                    poster(
                        "https://api.resend.com/emails",
                        {"from": email_from, "to": email_to, "subject": subject, "html": html_body},
                        headers={"Authorization": f"Bearer {resend_key}"},
                    )
                    summary["email_digest_sent"] += 1
                    sent_digests[slot] = {"sent_at": utc_now_iso(current)}
                except TypeError:
                    # Backwards-compatible fallback when a test supplies a 2-arg poster mock
                    try:
                        poster("https://api.resend.com/emails", {"from": email_from, "to": email_to, "subject": subject, "html": html_body})
                        summary["email_digest_sent"] += 1
                        sent_digests[slot] = {"sent_at": utc_now_iso(current)}
                    except Exception as exc:
                        summary["errors"].append(f"email_digest: {redact_secrets(str(exc), secret_values)}")
                except Exception as exc:
                    summary["errors"].append(f"email_digest: {redact_secrets(str(exc), secret_values)}")
            elif smtp_host:
                try:
                    smtp_sender(smtp_host, smtp_port, smtp_user, smtp_pass, email_from, email_to, subject, html_body)
                    summary["email_digest_sent"] += 1
                    sent_digests[slot] = {"sent_at": utc_now_iso(current)}
                except Exception as exc:
                    summary["errors"].append(f"email_digest: {redact_secrets(str(exc), secret_values)}")

    updated_state: dict[str, Any] = {
        "schema_version": 1,
        "last_run_at": utc_now_iso(current),
        "channels_configured": channels_configured,
        "ops_consecutive_zero_feeds": new_zero,
        "last_summary": {
            "candidates": summary["candidates"],
            "telegram_sent": summary["telegram_sent"],
            "discord_sent": summary["discord_sent"],
            "slack_sent": summary["slack_sent"],
            "ntfy_sent": summary["ntfy_sent"],
            "bark_sent": summary["bark_sent"],
            "feishu_sent": summary["feishu_sent"],
            "dingtalk_sent": summary["dingtalk_sent"],
            "wecom_sent": summary["wecom_sent"],
            "email_digest_sent": summary["email_digest_sent"],
            "error_count": len(summary["errors"]),
        },
        "sent_events": sent_events,
        "sent_digests": sent_digests,
    }
    return updated_state, summary


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dispatch NewsWire alerts & scheduled digests.")
    parser.add_argument("--config", type=Path, default=ROOT / "config" / "alerts.json")
    parser.add_argument("--watchlist", type=Path, default=ROOT / "config" / "watchlist.json")
    parser.add_argument("--news", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--market", type=Path, default=ROOT / "data" / "market.json")
    parser.add_argument("--state", type=Path, default=ROOT / "data" / "alert_state.json")
    parser.add_argument("--mode", choices=("instant", "digest", "auto"), default="auto")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_json_or_default(args.config, {})
    watchlist = load_json_or_default(args.watchlist, {})
    news_payload = load_json_or_default(args.news, {})
    market_payload = load_json_or_default(args.market, None)
    state = load_json_or_default(args.state, {})

    updated_state, summary = dispatch(
        news_payload,
        watchlist,
        config,
        state,
        market_payload=market_payload,
        mode=args.mode,
        dry_run=args.dry_run,
    )
    if not args.dry_run:
        atomic_write_json(args.state, updated_state)
    logger.info(
        "Alert dispatch finished (mode=%s, channels=%s, candidates=%d, tg=%d, dc=%d, slack=%d, ntfy=%d, bark=%d, feishu=%d, ding=%d, wecom=%d, email=%d, errors=%d, dry_run=%s)",
        args.mode,
        summary["channels_configured"],
        summary["candidates"],
        summary["telegram_sent"],
        summary["discord_sent"],
        summary["slack_sent"],
        summary["ntfy_sent"],
        summary["bark_sent"],
        summary["feishu_sent"],
        summary["dingtalk_sent"],
        summary["wecom_sent"],
        summary["email_digest_sent"],
        len(summary["errors"]),
        args.dry_run,
    )
    if args.dry_run:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
