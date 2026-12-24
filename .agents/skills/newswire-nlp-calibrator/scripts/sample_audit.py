#!/usr/bin/env python3
"""Audit processed NewsWire articles to calibrate deterministic NLP rules (stdlib-only, Python 3.10+)."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
from typing import Any

# Simplified-only characters derived from app/processor.py _MATCH_TRANSLATION (excluding identity chars 例增模研 and common 台).
SIMPLIFIED_ONLY_CHARS = set(
    "万与业个为举于亏产亿价优会伟体余债储党军决净准减划则动历压发变后国学实币布并应开当态总战报拟损无时暂术机条构档桥气汇没测济润涨湾点现电称税签紧纪经统绩续维网联胀腾苹获营规览计认议讯设证试说财货贷资车软辉达过进选采铁银长闭间险预馆验"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_RE = re.compile(r"[A-Za-z]")


def find_repo_root() -> Path | None:
    for start in (Path(__file__).resolve().parent, Path.cwd()):
        for directory in (start, *start.parents):
            if (directory / "app" / "processor.py").is_file():
                return directory
    return None


def import_processor():
    root = find_repo_root()
    if root is not None and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app.processor import InsufficientTextError, analyze_locally

    return analyze_locally, InsufficientTextError


def has_simplified_leak(text: str) -> list[str]:
    return sorted({ch for ch in text if ch in SIMPLIFIED_ONLY_CHARS})


def is_english_with_stray_cjk(text: str) -> bool:
    if not text:
        return False
    cjk_count = len(_CJK_RE.findall(text))
    latin_count = len(_LATIN_RE.findall(text))
    if cjk_count == 0 or latin_count < 12:
        return False
    return (cjk_count / (cjk_count + latin_count)) < 0.25


def audit_items(items: list[dict[str, Any]], *, rerun_local: bool = False) -> dict[str, Any]:
    total = len(items)
    categories: Counter[str] = Counter()
    importance: Counter[str] = Counter()
    finance_sentiment: Counter[str] = Counter()
    warnings: list[str] = []

    stock_total = 0
    stock_with_tickers = 0
    with_entities = 0
    simplified_tag_leaks: list[dict[str, Any]] = []
    stray_cjk_samples: list[dict[str, Any]] = []

    for item in items:
        cat = str(item.get("primary_category") or "unknown")
        imp = str(item.get("importance_level") or "unknown")
        categories[cat] += 1
        importance[imp] += 1

        if item.get("entities"):
            with_entities += 1
        if cat in {"Finance", "Stock Market"}:
            finance_sentiment[str(item.get("market_sentiment") or "none")] += 1
        if cat == "Stock Market":
            stock_total += 1
            if item.get("related_tickers"):
                stock_with_tickers += 1

        for tag in list(item.get("sub_tags") or []) + list(item.get("entities") or []):
            leaks = has_simplified_leak(str(tag))
            if leaks:
                simplified_tag_leaks.append(
                    {"id": item.get("id"), "value": str(tag), "chars": "".join(leaks)}
                )

        title = str(item.get("title") or "")
        bullets_text = " ".join(str(b) for b in (item.get("summary_bullets") or []))
        if is_english_with_stray_cjk(title) or is_english_with_stray_cjk(bullets_text):
            stray_cjk_samples.append({"id": item.get("id"), "title": title[:120]})

    # Skew checks
    if total > 0:
        p2_ratio = importance.get("P2", 0) / total
        if p2_ratio > 0.75:
            warnings.append(f"Importance skew: P2 accounts for {p2_ratio:.0%} (> 75%) of items")
        missing_levels = [lvl for lvl in ("P0", "P1", "P2", "P3") if importance.get(lvl, 0) == 0]
        if missing_levels:
            warnings.append(f"Missing importance levels in sample: {', '.join(missing_levels)}")
    if finance_sentiment:
        fin_total = sum(finance_sentiment.values())
        neutral_ratio = finance_sentiment.get("中性", 0) / fin_total
        if neutral_ratio > 0.8:
            warnings.append(f"Sentiment skew: {neutral_ratio:.0%} of Finance/Stock Market items are '中性'")
    if simplified_tag_leaks:
        warnings.append(f"Detected {len(simplified_tag_leaks)} Simplified Chinese leak(s) in sub_tags/entities")
    if stray_cjk_samples:
        warnings.append(f"Detected {len(stray_cjk_samples)} English-dominant item(s) with stray CJK characters")

    rerun_summary: dict[str, Any] | None = None
    if rerun_local:
        analyze_locally, InsufficientTextError = import_processor()
        passed = 0
        skipped = 0
        skip_reasons: Counter[str] = Counter()
        cat_diffs: list[dict[str, Any]] = []
        imp_diffs: list[dict[str, Any]] = []
        for idx, item in enumerate(items, 1):
            news_id = item.get("id", idx)
            title = str(item.get("title") or "")
            raw_content = str(item.get("content") or "").strip()
            text = raw_content or "\n".join(str(b) for b in (item.get("summary_bullets") or []))
            try:
                analysis = analyze_locally(int(news_id), title, text)
                passed += 1
                if analysis["primary_category"] != item.get("primary_category"):
                    cat_diffs.append(
                        {
                            "id": news_id,
                            "stored": item.get("primary_category"),
                            "local": analysis["primary_category"],
                        }
                    )
                if analysis["importance_level"] != item.get("importance_level"):
                    imp_diffs.append(
                        {
                            "id": news_id,
                            "stored": item.get("importance_level"),
                            "local": analysis["importance_level"],
                        }
                    )
            except (InsufficientTextError, ValueError) as exc:
                skipped += 1
                skip_reasons[str(exc)] += 1
        rerun_summary = {
            "passed": passed,
            "skipped": skipped,
            "top_skip_reasons": [{"reason": r, "count": c} for r, c in skip_reasons.most_common(10)],
            "category_diff_count": len(cat_diffs),
            "importance_diff_count": len(imp_diffs),
            "category_diffs": cat_diffs[:20],
            "importance_diffs": imp_diffs[:20],
        }

    return {
        "total_audited": total,
        "category_distribution": {k: {"count": v, "pct": round(v / total * 100, 1) if total else 0.0} for k, v in categories.most_common()},
        "importance_distribution": {k: {"count": v, "pct": round(v / total * 100, 1) if total else 0.0} for k, v in sorted(importance.items())},
        "finance_sentiment_distribution": dict(finance_sentiment),
        "entity_coverage_pct": round(with_entities / total * 100, 1) if total else 0.0,
        "stock_ticker_coverage_pct": round(stock_with_tickers / stock_total * 100, 1) if stock_total else None,
        "simplified_tag_leaks": simplified_tag_leaks[:30],
        "stray_cjk_in_english": stray_cjk_samples[:20],
        "warnings": warnings,
        "rerun_local": rerun_summary,
    }


def format_markdown(report: dict[str, Any]) -> str:
    lines = [
        "## NewsWire NLP Calibration Audit",
        "",
        f"- **Total audited**: {report['total_audited']}",
        f"- **Entity coverage**: {report['entity_coverage_pct']}%",
        f"- **Stock Market ticker coverage**: {report['stock_ticker_coverage_pct']}%",
        "",
        "### Category Distribution",
        "| Category | Count | % |",
        "| --- | ---: | ---: |",
    ]
    for cat, stats in report["category_distribution"].items():
        lines.append(f"| {cat} | {stats['count']} | {stats['pct']}% |")
    lines += [
        "",
        "### Importance Distribution",
        "| Level | Count | % |",
        "| --- | ---: | ---: |",
    ]
    for lvl, stats in report["importance_distribution"].items():
        lines.append(f"| {lvl} | {stats['count']} | {stats['pct']}% |")
    if report["finance_sentiment_distribution"]:
        lines += ["", f"- **Finance/Stock Market sentiment**: {json.dumps(report['finance_sentiment_distribution'], ensure_ascii=False)}"]
    if report["warnings"]:
        lines += ["", "### Warnings", *(f"- {w}" for w in report["warnings"])]
    if report["simplified_tag_leaks"]:
        lines += ["", "### Sample Simplified Tag Leaks", *(f"- id={x['id']}: `{x['value']}` ({x['chars']})" for x in report["simplified_tag_leaks"][:10])]
    if report["stray_cjk_in_english"]:
        lines += ["", "### Sample English-with-Stray-CJK", *(f"- id={x['id']}: {x['title']}" for x in report["stray_cjk_in_english"][:10])]
    if report["rerun_local"] is not None:
        rr = report["rerun_local"]
        lines += [
            "",
            "### Local Re-run Comparison",
            f"- Passed: {rr['passed']} | Skipped: {rr['skipped']}",
            f"- Category diffs: {rr['category_diff_count']} | Importance diffs: {rr['importance_diff_count']}",
        ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit NewsWire articles for NLP calibration.")
    parser.add_argument("--input", type=Path, default=Path("data/news.json"))
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--rerun-local", action="store_true", help="Re-run app.processor.analyze_locally on items")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    payload = json.loads(args.input.read_text(encoding="utf-8"))
    items = payload if isinstance(payload, list) else payload.get("items", [])
    items = items[: max(1, args.limit)]

    report = audit_items(items, rerun_local=args.rerun_local)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
