from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import fetch_market_snapshot as fms  # noqa: E402


def _chart_payload(symbol, *, price, bars, market_ts, chart_prev_close, explicit_prev=None):
    meta = {
        "symbol": symbol,
        "regularMarketPrice": price,
        "regularMarketTime": market_ts,
        "chartPreviousClose": chart_prev_close,
        "currency": "USD",
        "exchangeName": "NMS",
    }
    if explicit_prev is not None:
        meta["regularMarketPreviousClose"] = explicit_prev
    return {
        "chart": {
            "result": [
                {
                    "meta": meta,
                    "timestamp": [ts for ts, _ in bars],
                    "indicators": {"quote": [{"close": [c for _, c in bars]}]},
                }
            ]
        }
    }


def test_parse_chart_avoids_5d_chart_previous_close_trap():
    # Day 5 (today) is Dec 24 UTC: close bars from Dec 18..Dec 24
    base = datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc)
    bars = [
        (int((base - timedelta(days=4)).timestamp()), 100.0),
        (int((base - timedelta(days=3)).timestamp()), 104.0),
        (int((base - timedelta(days=2)).timestamp()), 106.0),
        (int((base - timedelta(days=1)).timestamp()), 110.0),
        (int(base.timestamp()), 112.2),
    ]
    raw = _chart_payload(
        "NVDA",
        price=112.2,
        bars=bars,
        market_ts=int(base.timestamp()),
        chart_prev_close=90.0,  # 5d ago trap! must NOT be used
    )
    spec = {"symbol": "NVDA", "name_zh": "輝達", "name_en": "NVIDIA", "region": "US", "desk": "US Stocks"}
    entry = fms.parse_chart_payload(spec, raw, {"default_abs_pct": 3.0}, "2026-12-24T17:00:00Z")
    assert entry["prev_close"] == 110.0
    assert entry["change"] == 2.2
    assert entry["change_pct"] == 2.0
    assert entry["is_alert"] is False
    assert entry["sparkline_5d"] == [100.0, 104.0, 106.0, 110.0, 112.2]


def test_explicit_prev_close_and_alert_thresholds():
    ts = int(datetime(2026, 12, 24, 16, 0, tzinfo=timezone.utc).timestamp())
    nvda_raw = _chart_payload(
        "NVDA",
        price=104.0,
        bars=[(ts, 104.0)],
        market_ts=ts,
        chart_prev_close=80.0,
        explicit_prev=100.0,
    )
    nvda = fms.parse_chart_payload(
        {"symbol": "NVDA", "name_zh": "輝達", "name_en": "NVIDIA"},
        nvda_raw,
        {"default_abs_pct": 3.0},
        "2026-12-24T17:00:00Z",
    )
    assert nvda["change_pct"] == 4.0
    assert nvda["is_alert"] is True

    vix_raw = _chart_payload(
        "^VIX",
        price=26.5,
        bars=[(ts, 26.5)],
        market_ts=ts,
        chart_prev_close=20.0,
        explicit_prev=26.0,
    )
    vix = fms.parse_chart_payload(
        {"symbol": "^VIX", "name_zh": "恐慌指數", "name_en": "VIX", "alert_price": 25.0},
        vix_raw,
        {"default_abs_pct": 3.0},
        "2026-12-24T17:00:00Z",
    )
    assert vix["change_pct"] == 1.92
    assert vix["is_alert"] is True  # triggered by alert_price >= 25.0


def test_build_snapshot_carry_forward_and_news_context(tmp_path):
    now = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
    existing = tmp_path / "market.json"
    existing.write_text(
        json.dumps(
            {
                "as_of": "2026-12-24T17:00:00Z",
                "indices": [],
                "commodities": [],
                "focus_tickers": [
                    {
                        "symbol": "0700.HK",
                        "name_zh": "騰訊控股",
                        "name_en": "Tencent",
                        "region": "HK",
                        "desk": "HK Stocks",
                        "price": 355.0,
                        "prev_close": 350.0,
                        "change": 5.0,
                        "change_pct": 1.43,
                        "stale": False,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    watchlist = {
        "alert_thresholds": {"default_abs_pct": 3.0},
        "indices": [
            {"symbol": "^HSI", "name_zh": "恒指", "name_en": "Hang Seng", "region": "HK", "desk": "HK Stocks", "aliases": ["hang seng", "恒指"]}
        ],
        "commodities": [],
        "focus_tickers": [
            {"symbol": "0700.HK", "name_zh": "騰訊控股", "name_en": "Tencent", "region": "HK", "desk": "HK Stocks"}
        ],
    }
    ts = int(now.timestamp())

    def fake_fetcher(sym):
        if sym == "^HSI":
            return _chart_payload("^HSI", price=20200.0, bars=[(ts - 86400, 20000.0), (ts, 20200.0)], market_ts=ts, chart_prev_close=19500.0)
        raise RuntimeError("transient timeout")

    news_items = [
        {
            "title": "Hang Seng rises as Tencent beats estimates",
            "fetched_at": (now - timedelta(hours=2)).isoformat().replace("+00:00", "Z"),
            "related_tickers": ["0700.HK"],
            "market_sentiment": "利好",
            "summary_bullets": ["a", "b", "c"],
            "sub_tags": ["港股"],
        },
        {
            "title": "Old Hang Seng story",
            "fetched_at": (now - timedelta(hours=40)).isoformat().replace("+00:00", "Z"),
            "related_tickers": ["0700.HK"],
            "market_sentiment": "利空",
            "summary_bullets": ["a", "b", "c"],
            "sub_tags": ["港股"],
        },
    ]

    snap, ok_count = fms.build_snapshot(
        watchlist,
        news_items=news_items,
        existing_path=existing,
        now=now,
        fetcher=fake_fetcher,
    )
    assert ok_count == 1
    assert snap["stale"] is False
    assert snap["stats"]["failed"] == 1
    hsi = snap["indices"][0]
    assert hsi["stale"] is False
    assert hsi["news_count_24h"] == 1
    assert hsi["dominant_sentiment"] == "利好"
    hk700 = snap["focus_tickers"][0]
    assert hk700["stale"] is True
    assert hk700["price"] == 355.0
    assert hk700["news_count_24h"] == 1


def test_build_snapshot_all_fail_preserves_as_of_and_marks_stale(tmp_path):
    existing = tmp_path / "market.json"
    existing.write_text(
        json.dumps(
            {
                "as_of": "2026-12-24T12:00:00Z",
                "indices": [{"symbol": "^HSI", "name_zh": "恒指", "name_en": "Hang Seng", "price": 20000.0}],
                "commodities": [],
                "focus_tickers": [],
            }
        ),
        encoding="utf-8",
    )
    watchlist = {
        "indices": [{"symbol": "^HSI", "name_zh": "恒指", "name_en": "Hang Seng"}],
        "commodities": [],
        "focus_tickers": [],
    }
    snap, ok_count = fms.build_snapshot(
        watchlist,
        existing_path=existing,
        fetcher=lambda _sym: (_ for _ in ()).throw(RuntimeError("down")),
    )
    assert ok_count == 0
    assert snap["stale"] is True
    assert snap["as_of"] == "2026-12-24T12:00:00Z"
    assert snap["indices"][0]["price"] == 20000.0
    assert snap["indices"][0]["stale"] is True
