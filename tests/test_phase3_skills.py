import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / ".agents" / "skills" / "newswire-intel-briefing"


def parse_frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.S)
    assert match, "SKILL.md must start with YAML frontmatter"
    data: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            data[key.strip()] = val.strip()
    return data


def test_intel_briefing_skill_structure_and_clean_links():
    skill_md = SKILL_DIR / "SKILL.md"
    template_md = SKILL_DIR / "references" / "briefing-template.md"
    script_py = SKILL_DIR / "scripts" / "build_briefing_context.py"
    assert skill_md.is_file()
    assert template_md.is_file()
    assert script_py.is_file()

    text = skill_md.read_text(encoding="utf-8")
    meta = parse_frontmatter(text)
    assert meta.get("name") == "newswire-intel-briefing"
    assert len(meta.get("description", "")) >= 40
    assert "references/briefing-template.md" in text
    assert "scripts/build_briefing_context.py" in text
    assert "manus.space" not in text.lower()
    assert "manuscdn.com" not in text.lower()


def test_build_briefing_context_offline_json_and_markdown(tmp_path):
    news = {
        "last_crawl_at": "2026-12-25T01:00:00Z",
        "items": [
            {
                "id": 101,
                "title": "Routine AI paper released",
                "primary_category": "Semiconductors & AI",
                "importance_level": "P2",
                "media_name": "Tech Wire",
                "url": "https://example.test/101",
                "published_at": "2026-12-25T00:30:00Z",
                "content_origin": "rss",
                "related_sources": [{"media_name": "Tech Wire", "url": "https://example.test/101"}],
                "summary_bullets": ["B1", "B2", "B3"],
                "regions": ["US"],
                "related_tickers": [],
                "score_breakdown": {"total": 20},
            },
            {
                "id": 102,
                "title": "HKEX tech leader surges",
                "primary_category": "HK Stocks",
                "importance_level": "P1",
                "media_name": "RTHK",
                "url": "https://example.test/102",
                "published_at": "2026-12-25T00:45:00Z",
                "content_origin": "article",
                "related_sources": [
                    {"media_name": "RTHK", "url": "https://example.test/102"},
                    {"media_name": "CNBC", "url": "https://example.test/102b"},
                ],
                "translations": {
                    "zh-Hant": {
                        "title": "港股科網龍頭急升",
                        "summary_bullets": ["重點一", "重點二", "重點三"],
                        "is_machine": True,
                    }
                },
                "regions": ["HK", "CN"],
                "related_tickers": ["0700.HK"],
                "score_breakdown": {"total": 54},
            },
            {
                "id": 103,
                "title": "Emergency central bank action",
                "primary_category": "Central Banks & Macro",
                "importance_level": "P0",
                "media_name": "Wire",
                "url": "javascript:alert(1)",
                "published_at": "2026-12-25T00:50:00Z",
                "content_origin": "article",
                "related_sources": [{"media_name": "Wire", "url": "javascript:alert(1)"}],
                "summary_bullets": ["Emergency action."],
                "regions": ["US"],
                "related_tickers": [],
                "score_breakdown": {"total": 85},
            },
        ],
    }
    market = {
        "as_of": "2026-12-24T12:00:00Z",
        "stale": True,
        "delay_note_zh": "延遲報價僅供參考",
        "indices": [
            {"symbol": "^VIX", "name_zh": "恐慌指數", "price": 28.5, "change_pct": 12.4, "is_alert": True, "market_time": "2026-12-24T21:00:00Z", "news_count_24h": 4},
            {"symbol": "^GSPC", "label_zh": "標普500", "price": 5900.0, "change_pct": -0.4, "news_count_24h": 10},
        ],
        "commodities": [],
        "focus_tickers": [
            {"symbol": "0700.HK", "name_zh": "騰訊控股", "price": 420.0, "change_pct": 4.2, "news_count_24h": 2},
        ],
    }
    news_path = tmp_path / "news.json"
    market_path = tmp_path / "market.json"
    news_path.write_text(json.dumps(news), encoding="utf-8")
    market_path.write_text(json.dumps(market), encoding="utf-8")

    script = SKILL_DIR / "scripts" / "build_briefing_context.py"
    res = subprocess.run(
        [sys.executable, str(script), "--news", str(news_path), "--market", str(market_path), "--mode", "pre-market", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert res.returncode == 0, res.stderr
    ctx = json.loads(res.stdout)
    assert ctx["market_meta"]["stale"] is True
    assert ctx["rss_short_count"] == 1
    assert [m["symbol"] for m in ctx["abnormal_moves"]] == ["^VIX", "0700.HK"]
    assert ctx["abnormal_moves"][0]["label"] == "恐慌指數"
    assert ctx["abnormal_moves"][0]["market_time"] == "2026-12-24T21:00:00Z"
    assert ctx["abnormal_moves"][1]["label"] == "騰訊控股"
    # P0 must come first, and unsafe URL must be sanitized to None
    assert ctx["top_items"][0]["id"] == 103
    assert ctx["top_items"][0]["url"] is None
    assert ctx["top_items"][1]["id"] == 102
    assert ctx["top_items"][1]["title"] == "港股科網龍頭急升"
    assert len(ctx["multi_source_clusters"]) == 1
    assert ctx["regional_risk"][0]["region"] == "US"
    assert ctx["regional_risk"][0]["score"] == 12  # P0(10) + P2(2)

    # Desk filter check + Markdown stale warning
    md_res = subprocess.run(
        [sys.executable, str(script), "--news", str(news_path), "--market", str(market_path), "--desk", "HK Stocks"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert md_res.returncode == 0, md_res.stderr
    assert "STALE" in md_res.stdout
    assert "港股科網龍頭急升" in md_res.stdout
    assert "Emergency central bank action" not in md_res.stdout
