from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / ".agents" / "skills"
EXPECTED_SKILLS = {
    "newswire-feed-onboarder": "scripts/probe_feed.py",
    "newswire-crawler-doctor": "scripts/diagnose_pipeline.py",
    "newswire-nlp-calibrator": "scripts/sample_audit.py",
}


def parse_frontmatter(text: str) -> dict[str, str]:
    match = re.match(r"^---\n(.*?)\n---\n", text, flags=re.S)
    assert match, "SKILL.md must start with YAML frontmatter"
    data: dict[str, str] = {}
    for line in match.group(1).splitlines():
        if ":" in line:
            key, val = line.split(":", 1)
            data[key.strip()] = val.strip()
    return data


@pytest.mark.parametrize("skill_name,script_rel", list(EXPECTED_SKILLS.items()))
def test_skill_structure_frontmatter_and_clean_links(skill_name, script_rel):
    skill_dir = SKILLS_DIR / skill_name
    skill_md = skill_dir / "SKILL.md"
    script_path = skill_dir / script_rel
    assert skill_md.is_file()
    assert script_path.is_file()

    content = skill_md.read_text(encoding="utf-8")
    meta = parse_frontmatter(content)
    assert meta.get("name") == skill_name
    assert len(meta.get("description", "")) >= 40
    assert script_rel in content
    assert "manus.space" not in content.lower()
    assert "manuscdn.com" not in content.lower()


def test_probe_feed_offline_rss_parsing_tracking_and_analysis(tmp_path):
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
  <channel>
    <title>Test Markets Feed</title>
    <item>
      <title>NVIDIA shares rose after quarterly earnings</title>
      <link>https://example.test/nvda?utm_source=rss&amp;at_medium=RSS</link>
      <description>NVIDIA shares rose after the quarterly earnings report beat expectations. Data center revenue increased sharply compared with last year. Executives said demand remained strong across cloud customers.</description>
      <pubDate>Thu, 24 Dec 2026 08:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Central bank held rates steady at December meeting</title>
      <link>https://example.test/fed?syn-1234=1</link>
      <description>The central bank held interest rates steady at its December policy meeting. Officials said inflation declined modestly over the past quarter. Policymakers noted economic growth remained resilient.</description>
      <pubDate>Thu, 24 Dec 2026 07:00:00 GMT</pubDate>
    </item>
    <item>
      <title>Short stub</title>
      <link>https://example.test/short</link>
      <description>Only one short line.</description>
      <pubDate>Thu, 24 Dec 2026 06:00:00 GMT</pubDate>
    </item>
  </channel>
</rss>
"""
    feed_file = tmp_path / "sample.xml"
    feed_file.write_text(rss_xml, encoding="utf-8")
    script = SKILLS_DIR / "newswire-feed-onboarder" / "scripts" / "probe_feed.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--file", str(feed_file), "--name", "test-markets", "--sample", "3", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    result = json.loads(proc.stdout)
    assert result["entries_total"] == 3
    assert result["sampled"] == 3
    assert result["pass_count"] == 2
    assert result["insufficient_count"] == 1
    assert result["verdict"] == "PASS"
    assert result["detected_lang"] == "en"
    assert "utm_source" in result["tracking_params_found"]
    assert "at_medium" in result["tracking_params_found"]
    assert "syn-1234" in result["tracking_params_found"]
    assert result["category_distribution"].get("US Stocks", 0) == 1


def test_diagnose_pipeline_real_repo_and_synthetic_critical_findings(tmp_path):
    script = SKILLS_DIR / "newswire-crawler-doctor" / "scripts" / "diagnose_pipeline.py"

    # Real repository check (non-strict must exit 0 and return structured JSON)
    real_proc = subprocess.run(
        [sys.executable, str(script), "--repo-root", str(ROOT), "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert real_proc.returncode == 0, real_proc.stderr
    real_report = json.loads(real_proc.stdout)
    assert "summary" in real_report and "findings" in real_report
    checks = {item["check"]: item for item in real_report["findings"]}
    assert checks["full_text_leak"]["severity"] == "OK"
    assert checks["seen_urls"]["severity"] == "OK"
    assert checks["translation_model_urls"]["severity"] == "OK"
    assert checks["state_persistence"]["severity"] == "OK"
    assert checks["tracking_params"]["severity"] == "OK"
    assert checks["market_snapshot"]["severity"] == "INFO"
    assert checks["alert_state"]["severity"] == "INFO"

    # Synthetic broken fixture: content leak + seed rollback + stale timestamp
    seed_url = json.loads((ROOT / "demo" / "processed_news.json").read_text(encoding="utf-8"))["items"][0]["url"]
    stale_ts = (datetime.now(timezone.utc) - timedelta(hours=3)).isoformat().replace("+00:00", "Z")
    broken_news = tmp_path / "news.json"
    broken_news.write_text(
        json.dumps(
            {
                "last_crawl_at": stale_ts,
                "total": 1,
                "feeds": [{"name": "ft-markets", "status": "error"}],
                "items": [
                    {
                        "id": 1,
                        "title": "Rollback item",
                        "url": seed_url,
                        "content": "LEAKED FULL TEXT",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    bad_proc = subprocess.run(
        [
            sys.executable,
            str(script),
            "--repo-root",
            str(ROOT),
            "--news-file",
            str(broken_news),
            "--strict",
            "--json",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert bad_proc.returncode == 1
    bad_report = json.loads(bad_proc.stdout)
    bad_checks = {item["check"]: item["severity"] for item in bad_report["findings"]}
    assert bad_checks["seed_rollback"] == "CRITICAL"
    assert bad_checks["full_text_leak"] == "CRITICAL"
    assert bad_checks["feed_health"] == "CRITICAL"
    assert bad_checks["news_freshness"] == "WARN"


def test_sample_audit_detects_simplified_leaks_p2_skew_and_stray_cjk(tmp_path):
    news_file = tmp_path / "audit_news.json"
    news_file.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": 1,
                        "title": "Fed signals cautious stance on 中 rates",
                        "primary_category": "Central Banks & Macro",
                        "importance_level": "P2",
                        "market_sentiment": "中性",
                        "sub_tags": ["宏观经济", "利率"],
                        "entities": ["Federal Reserve"],
                        "summary_bullets": [
                            "The central bank held interest rates steady at the latest policy meeting.",
                            "Officials reported inflation declined slightly compared with the prior quarter.",
                            "Policymakers said economic growth remained steady through the period.",
                        ],
                    },
                    {
                        "id": 2,
                        "title": "NVIDIA shares rose after earnings announcement",
                        "primary_category": "US Stocks",
                        "importance_level": "P2",
                        "market_sentiment": "中性",
                        "sub_tags": ["半導體", "財報"],
                        "entities": ["NVIDIA"],
                        "related_tickers": [],
                        "summary_bullets": [
                            "NVIDIA shares rose after quarterly earnings exceeded analyst estimates.",
                            "Data center revenue increased significantly from the same quarter last year.",
                            "Executives said cloud demand remained unchanged for the coming quarter.",
                        ],
                    },
                    {
                        "id": 3,
                        "title": "New rail bridge completes testing phase",
                        "primary_category": "Semiconductors & AI",
                        "importance_level": "P2",
                        "sub_tags": ["基礎設施", "橋樑"],
                        "entities": [],
                        "summary_bullets": [
                            "Engineers completed load testing on the steel rail bridge this week.",
                            "The project spans two kilometers across the northern estuary.",
                            "Officials confirmed construction remains on schedule for opening.",
                        ],
                    },
                    {
                        "id": 4,
                        "title": "Regional trade talks resume in Geneva",
                        "primary_category": "Geopolitics",
                        "importance_level": "P2",
                        "sub_tags": ["貿易", "外交"],
                        "entities": ["WTO"],
                        "summary_bullets": [
                            "Ministers began a new round of trade negotiations in Geneva on Tuesday.",
                            "Officials announced delegates would review tariff proposals this month.",
                            "Observers said talks remained preliminary without a signed agreement.",
                        ],
                    },
                ]
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    script = SKILLS_DIR / "newswire-nlp-calibrator" / "scripts" / "sample_audit.py"
    proc = subprocess.run(
        [sys.executable, str(script), "--input", str(news_file), "--rerun-local", "--json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, proc.stderr
    report = json.loads(proc.stdout)
    assert report["total_audited"] == 4
    assert len(report["simplified_tag_leaks"]) == 1
    assert report["simplified_tag_leaks"][0]["value"] == "宏观经济"
    assert len(report["stray_cjk_in_english"]) == 1
    assert report["stray_cjk_in_english"][0]["id"] == 1
    assert any("P2" in w for w in report["warnings"])
    assert report["rerun_local"] is not None
    assert report["rerun_local"]["passed"] + report["rerun_local"]["skipped"] == 4
