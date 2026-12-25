import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import ai_provider as ap  # noqa: E402
from scripts import crawl_static_news as csn  # noqa: E402


def _sample_item(importance="P1", category="US Stocks", item_id=1):
    return {
        "id": item_id,
        "title": "NVIDIA raises quarterly guidance",
        "url": f"https://example.test/item-{item_id}",
        "media_name": "CNBC",
        "content_origin": "article",
        "published_at": "2026-12-25T00:00:00Z",
        "fetched_at": "2026-12-25T00:05:00Z",
        "primary_category": category,
        "importance_level": importance,
        "market_sentiment": "利好" if category in ap.FINANCIAL_CATEGORIES else None,
        "related_tickers": ["NVDA"] if category in {"US Stocks", "HK Stocks"} else None,
        "summary_bullets": ["Bullet one.", "Bullet two.", "Bullet three."],
        "entities": ["NVIDIA"],
        "regions": ["US"],
        "sub_tags": ["Earnings", "Semiconductors"],
    }


def test_noop_default_and_missing_key_downgrade():
    assert isinstance(ap.create_ai_provider(env={}), ap.NoOpAIProvider)
    assert isinstance(ap.create_ai_provider(env={"AI_PROVIDER": "none"}), ap.NoOpAIProvider)
    assert isinstance(ap.create_ai_provider(env={"AI_PROVIDER": "openai_compatible"}), ap.NoOpAIProvider)
    assert isinstance(ap.create_ai_provider(env={"AI_PROVIDER": "gemini"}), ap.NoOpAIProvider)
    assert isinstance(ap.create_ai_provider(env={"AI_PROVIDER": "unknown_xyz"}), ap.NoOpAIProvider)

    items = [_sample_item()]
    stats = ap.enrich_items_incrementally(items, env={})
    assert stats["enabled"] is False
    assert stats["updated"] == 0
    assert "ai_enrichment" not in items[0]


def test_openai_gemini_and_ollama_providers_parse_and_validate():
    valid_json = json.dumps({
        "deep_analysis_zh": "輝達上調季度指引，顯示雲端需求維持強勁。",
        "deep_analysis_en": "NVIDIA raised quarterly guidance, indicating sustained cloud demand.",
        "key_implications": ["AI data-center demand remains resilient."],
        "sentiment_refined": "利好",
        "confidence": 1.5,  # clamped to 1.0
    })
    fenced_json = f"```json\n{valid_json}\n```"
    seen_calls = []

    def fake_openai(url, payload, headers, timeout):
        seen_calls.append(("openai", url, headers))
        return {"choices": [{"message": {"content": fenced_json}}]}

    oa = ap.create_ai_provider(
        env={"AI_PROVIDER": "openai_compatible", "AI_API_KEY": "sk-test-secret-123456789012345"},
        http_post=fake_openai,
    )
    res_oa = oa.enrich_item(_sample_item())
    assert res_oa is not None
    assert res_oa.confidence == 1.0
    assert res_oa.sentiment_refined == "利好"
    assert seen_calls[0][2]["Authorization"].startswith("Bearer ")

    def fake_gemini(url, payload, headers, timeout):
        seen_calls.append(("gemini", url, headers))
        return {"candidates": [{"content": {"parts": [{"text": valid_json}]}}]}

    gm = ap.create_ai_provider(
        env={"AI_PROVIDER": "gemini", "AI_API_KEY": "AIzaSyFakeTestKey123456789012345"},
        http_post=fake_gemini,
    )
    res_gm = gm.enrich_item(_sample_item(category="Geopolitics"))
    assert res_gm is not None
    assert res_gm.sentiment_refined is None  # stripped on non-financial desk
    assert "key=" not in seen_calls[1][1]
    assert seen_calls[1][2]["x-goog-api-key"] == "AIzaSyFakeTestKey123456789012345"

    def fake_ollama(url, payload, headers, timeout):
        seen_calls.append(("ollama", url, payload["format"]))
        return {"message": {"content": valid_json}}

    ol = ap.create_ai_provider(env={"AI_PROVIDER": "ollama", "AI_MODEL": "qwen2.5:7b"}, http_post=fake_ollama)
    res_ol = ol.enrich_item(_sample_item())
    assert res_ol is not None
    assert res_ol.provider == "ollama"
    assert seen_calls[2][1].endswith("/api/chat")
    assert seen_calls[2][2] == "json"


def test_malformed_response_circuit_breaker_cache_and_redaction():
    # Malformed JSON and invalid sentiment return None safely
    item = _sample_item()
    assert ap.parse_and_validate_enrichment("not json", item=item, provider="t", model="m") is None
    bad_sent = json.dumps({
        "deep_analysis_zh": "中文",
        "deep_analysis_en": "English",
        "key_implications": ["One"],
        "sentiment_refined": "BUY NOW",
        "confidence": 0.5,
    })
    assert ap.parse_and_validate_enrichment(bad_sent, item=item, provider="t", model="m") is None

    # Circuit breaker trips after 3 consecutive failures
    calls = {"n": 0}

    def always_fail(url, payload, headers, timeout):
        calls["n"] += 1
        raise RuntimeError("HTTP 500 sk-secret12345678901234567890 AIzaSyFakeKey123456789012345")

    items = [_sample_item(item_id=i) for i in range(5)]
    stats = ap.enrich_items_incrementally(
        items,
        env={"AI_PROVIDER": "openai_compatible", "AI_API_KEY": "sk-secret12345678901234567890"},
        max_consecutive_failures=3,
        http_post=always_fail,
    )
    assert calls["n"] == 3
    assert stats["failed"] == 3
    assert stats["deferred"] == 2
    assert stats["downgraded"] is True

    # Source hash cache hit skips network calls
    cached_item = _sample_item(item_id=9)
    cached_hash = csn.compute_source_hash(cached_item["title"], cached_item["summary_bullets"])
    cached_item["source_hash"] = cached_hash
    cached_item["ai_enrichment"] = {
        "deep_analysis_zh": "快取分析",
        "deep_analysis_en": "Cached analysis",
        "key_implications": ["Point"],
        "sentiment_refined": "利好",
        "confidence": 0.8,
        "provider": "ollama",
        "model": "qwen2.5:7b",
        "source_hash": cached_hash,
        "generated_at": "2026-12-25T00:00:00Z",
    }
    cache_stats = ap.enrich_items_incrementally(
        [cached_item],
        env={"AI_PROVIDER": "ollama"},
        http_post=always_fail,
    )
    assert cache_stats["cached"] == 1
    assert cache_stats["updated"] == 0

    red = ap.redact_ai_secrets("error sk-abcdef123456789012345678 AIzaSyTestKey123456789012345 Bearer mytoken123")
    assert "sk-abcdef" not in red and "AIzaSyTestKey" not in red and "mytoken123" not in red


def test_crawl_static_news_sanitize_preserves_fresh_ai_enrichment():
    fresh_item = _sample_item()
    fresh_hash = csn.compute_source_hash(fresh_item["title"], fresh_item["summary_bullets"])
    fresh_item["ai_enrichment"] = {
        "deep_analysis_zh": "深度中文解讀",
        "deep_analysis_en": "Deep English analysis",
        "key_implications": ["Implication 1"],
        "sentiment_refined": "利好",
        "confidence": 0.9,
        "provider": "gemini",
        "model": "gemini-2.5-flash",
        "source_hash": fresh_hash,
        "generated_at": "2026-12-25T00:05:00Z",
    }
    cleaned = csn.sanitize_item(fresh_item)
    assert cleaned["ai_enrichment"]["deep_analysis_zh"] == "深度中文解讀"

    stale_item = _sample_item()
    stale_item["ai_enrichment"] = dict(fresh_item["ai_enrichment"], source_hash="outdated-hash")
    cleaned_stale = csn.sanitize_item(stale_item)
    assert "ai_enrichment" not in cleaned_stale
