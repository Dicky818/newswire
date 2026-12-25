from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import dispatch_alerts as da  # noqa: E402

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
CFG = {
    "site_url": "https://dicky818.github.io/newswire",
    "cooldown_minutes": 60,
    "max_alerts_per_run": 10,
    "p0_immediate": True,
    "p1_enabled": True,
    "watchlist_enabled": True,
    "ops_consecutive_failures_threshold": 3,
    "channels": {"telegram": {"max_chars": 4000}, "discord": {"max_embeds_per_post": 5}},
}
WL = {"focus_tickers": [{"symbol": "NVDA"}, {"symbol": "0700.HK"}]}


def _item(item_id, *, importance="P2", tickers=None, sources=1, title="Headline", url=None):
    return {
        "id": item_id,
        "title": title,
        "url": url or f"https://example.test/{item_id}",
        "media_name": "Test Wire",
        "primary_category": "US Stocks",
        "importance_level": importance,
        "related_tickers": tickers or [],
        "market_sentiment": "利好",
        "summary_bullets": ["Point 1 <tag>.", "Point 2.", "Point 3."],
        "related_sources": [{"url": f"https://example.test/{item_id}-{i}", "media_name": f"M{i}"} for i in range(sources)],
    }


def test_unconfigured_secrets_skip_silently():
    news = {"stats": {"feeds_ok": 10, "feeds_failed": 0}, "items": [_item(1, importance="P0")]}
    state, summary = da.dispatch(news, WL, CFG, {}, env={}, now=NOW)
    assert summary["channels_configured"] == []
    assert summary["telegram_sent"] == 0
    assert summary["discord_sent"] == 0
    assert state["sent_events"] == {}


def test_p0_immediate_p1_cooldown_convergence_and_p2_suppression():
    news = {
        "stats": {"feeds_ok": 10, "feeds_failed": 0},
        "items": [
            _item(1, importance="P0", title="Emergency rate cut"),
            _item(2, importance="P1", title="Fed decision", sources=1),
            _item(3, importance="P2", tickers=["NVDA"], title="NVIDIA update", sources=1),
            _item(4, importance="P2", tickers=[], title="Routine news"),
        ],
    }
    sent_calls = []
    env = {"TG_BOT_TOKEN": "123456:TESTTOKENVALUE1234567890", "TG_CHAT_ID": "-100123", "DISCORD_WEBHOOK_URL": "https://discord.com/api/webhooks/1/SECRETTOKEN1234567890"}
    state1, sum1 = da.dispatch(news, WL, CFG, {}, env=env, now=NOW, poster=lambda u, p: sent_calls.append((u, p)))
    assert sum1["candidates"] == 3  # P0, P1, WATCH(NVDA); P2 suppressed
    assert sum1["telegram_sent"] >= 1
    assert sum1["discord_sent"] == 3

    # Re-run 10 minutes later with unchanged items -> zero alerts
    _, sum2 = da.dispatch(news, WL, CFG, state1, env=env, now=NOW + timedelta(minutes=10), poster=lambda u, p: sent_calls.append((u, p)))
    assert sum2["candidates"] == 0

    # 30 minutes later: item 2 grows to 3 sources, still inside 60m cooldown -> suppressed
    news_conv = {
        "stats": {"feeds_ok": 10, "feeds_failed": 0},
        "items": [_item(2, importance="P1", title="Fed decision", sources=3)],
    }
    _, sum3 = da.dispatch(news_conv, WL, CFG, state1, env=env, now=NOW + timedelta(minutes=30), poster=lambda u, p: sent_calls.append((u, p)))
    assert sum3["candidates"] == 0

    # 65 minutes later: item 2 has more sources -> triggers follow-up!
    _, sum4 = da.dispatch(news_conv, WL, CFG, state1, env=env, now=NOW + timedelta(minutes=65), poster=lambda u, p: sent_calls.append((u, p)))
    assert sum4["candidates"] == 1

    # Upgrade WATCH -> P0 triggers immediate re-send even inside cooldown!
    news_upgrade = {
        "stats": {"feeds_ok": 10, "feeds_failed": 0},
        "items": [_item(3, importance="P0", tickers=["NVDA"], title="NVIDIA update", sources=1)],
    }
    _, sum5 = da.dispatch(news_upgrade, WL, CFG, state1, env=env, now=NOW + timedelta(minutes=5), poster=lambda u, p: sent_calls.append((u, p)))
    assert sum5["candidates"] == 1


def test_ops_alert_triggers_after_three_zero_feed_runs():
    failing_news = {"stats": {"feeds_ok": 0, "feeds_failed": 16}, "items": []}
    s1, sum1 = da.dispatch(failing_news, WL, CFG, {}, env={}, now=NOW, dry_run=True)
    assert s1["ops_consecutive_zero_feeds"] == 1 and sum1["candidates"] == 0
    s2, sum2 = da.dispatch(failing_news, WL, CFG, s1, env={}, now=NOW, dry_run=True)
    assert s2["ops_consecutive_zero_feeds"] == 2 and sum2["candidates"] == 0
    s3, sum3 = da.dispatch(failing_news, WL, CFG, s2, env={}, now=NOW, dry_run=True)
    assert s3["ops_consecutive_zero_feeds"] == 3 and sum3["candidates"] == 1


def test_telegram_escaping_chunking_discord_batching_and_secret_redaction():
    alerts = [
        {
            "key": f"k{i}",
            "level": "P1",
            "title": f"Story {i} <script>alert(1)</script> " + ("A" * 900),
            "desk": "US Stocks",
            "source": "Wire",
            "source_count": 2,
            "tickers": ["NVDA"],
            "sentiment": "利好",
            "bullets": ["B" * 200],
            "url": "https://example.test/a",
            "permalink": "https://dicky818.github.io/newswire/#/news/1",
            "urgent": False,
        }
        for i in range(7)
    ]
    tg_chunks = da.format_telegram_messages(alerts, max_chars=2500)
    assert len(tg_chunks) >= 3
    for text, silent in tg_chunks:
        assert len(text) <= 2500
        assert silent is True
        assert "<script>" not in text and "&lt;script&gt;" in text

    dc_batches = da.format_discord_batches(alerts, max_embeds=5)
    assert [len(b) for b in dc_batches] == [5, 2]

    secret = "bot123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345"
    wh = "https://discord.com/api/webhooks/12345/SECRETWEBHOOKTOKEN12345"
    redacted = da.redact_secrets(f"POST failed for {secret} and {wh}", [secret, wh])
    assert secret not in redacted and wh not in redacted
    assert "[REDACTED]" in redacted

    def boom(_url, _payload):
        raise RuntimeError(f"http error {secret} {wh}")

    news = {"stats": {"feeds_ok": 1, "feeds_failed": 0}, "items": [_item(99, importance="P0")]}
    _, summary = da.dispatch(
        news,
        WL,
        CFG,
        {},
        env={"TG_BOT_TOKEN": "123456789:ABCDEFGHIJKLMNOPQRSTUVWXYZ12345", "TG_CHAT_ID": "1", "DISCORD_WEBHOOK_URL": wh},
        now=NOW,
        poster=boom,
    )
    assert len(summary["errors"]) == 2
    for err in summary["errors"]:
        assert "ABCDEFGHIJKLMNOPQRSTUVWXYZ12345" not in err
        assert "SECRETWEBHOOKTOKEN12345" not in err
