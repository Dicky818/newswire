#!/usr/bin/env python3
"""Diagnose NewsWire static crawler pipeline and state integrity (stdlib-only, Python 3.10+).

Never reads, prints, or logs secrets, tokens, or webhook URLs.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_EXACT = {"fbclid", "gclid", "at_medium", "at_campaign", "ref", "ocid"}
LEGACY_CDN_HOST = "files." + "manus" + "cdn.com"


def resolve_repo_root(explicit: Path | None) -> Path:
    if explicit is not None:
        return explicit.resolve()
    cwd = Path.cwd().resolve()
    for directory in (cwd, *cwd.parents):
        if (directory / "feeds.json").is_file():
            return directory
    return cwd


def parse_iso_utc(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    except ValueError:
        return None


def canonical_url(url: str) -> str:
    parts = urlsplit(url.strip())
    params = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in {"fbclid", "gclid"}
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", urlencode(params), ""))


def finding(check: str, severity: str, message: str, detail: Any = None) -> dict[str, Any]:
    item: dict[str, Any] = {"check": check, "severity": severity, "message": message}
    if detail is not None:
        item["detail"] = detail
    return item


def check_news_file(repo_root: Path, news_path: Path, max_age_minutes: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if not news_path.is_file():
        return [finding("news_file", "CRITICAL", f"Missing news file: {news_path}")]

    try:
        payload = json.loads(news_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return [finding("news_json", "CRITICAL", f"Invalid JSON in {news_path}: {exc}")]

    items = payload.get("items")
    if not isinstance(items, list):
        return [finding("news_schema", "CRITICAL", "news.json missing 'items' list")]

    total = payload.get("total")
    if total != len(items):
        results.append(finding("news_total", "WARN", f"total ({total}) != len(items) ({len(items)})"))
    else:
        results.append(finding("news_total", "OK", f"{len(items)} processed items in news.json"))

    # Freshness check
    last_crawl = parse_iso_utc(payload.get("last_crawl_at"))
    if last_crawl is None:
        results.append(finding("news_freshness", "WARN", "last_crawl_at missing or invalid"))
    else:
        age_minutes = round((datetime.now(timezone.utc) - last_crawl).total_seconds() / 60.0, 1)
        if age_minutes > max_age_minutes:
            results.append(
                finding(
                    "news_freshness",
                    "WARN",
                    f"last_crawl_at is {age_minutes}m old (threshold {max_age_minutes}m)",
                    {"last_crawl_at": payload.get("last_crawl_at"), "age_minutes": age_minutes},
                )
            )
        else:
            results.append(
                finding("news_freshness", "OK", f"Fresh ({age_minutes}m since last_crawl_at)")
            )

    # Seed rollback detection
    seed_path = repo_root / "demo" / "processed_news.json"
    if seed_path.is_file() and len(items) <= 9:
        try:
            seed_items = json.loads(seed_path.read_text(encoding="utf-8")).get("items", [])
            seed_urls = {canonical_url(i["url"]) for i in seed_items if i.get("url")}
            live_urls = {canonical_url(i["url"]) for i in items if i.get("url")}
            if live_urls and live_urls.issubset(seed_urls):
                results.append(
                    finding(
                        "seed_rollback",
                        "CRITICAL",
                        f"news.json contains only {len(items)} items matching demo seed URLs (possible rollback or unpopulated seed)",
                    )
                )
        except Exception:
            pass

    # PUBLIC_FULL_TEXT leak check
    leaked_ids = [item.get("id") for item in items if str(item.get("content", "")).strip()]
    if leaked_ids:
        results.append(
            finding(
                "full_text_leak",
                "CRITICAL",
                f"{len(leaked_ids)} item(s) expose non-empty raw 'content' field",
                {"sample_ids": leaked_ids[:10]},
            )
        )
    else:
        results.append(finding("full_text_leak", "OK", "No raw article 'content' field exposed"))

    # Duplicate canonical URLs
    url_counts = Counter(canonical_url(item["url"]) for item in items if item.get("url"))
    dups = {u: c for u, c in url_counts.items() if c > 1}
    if dups:
        results.append(
            finding("duplicate_urls", "WARN", f"{len(dups)} duplicate canonical URL(s) detected", {"count": len(dups)})
        )
    else:
        results.append(finding("duplicate_urls", "OK", "No duplicate canonical URLs"))

    # Tracking parameter residue
    tracking_hits = 0
    for item in items:
        raw_url = item.get("url") or ""
        params = [k.lower() for k, _ in parse_qsl(urlsplit(raw_url).query, keep_blank_values=True)]
        if any(k.startswith("utm_") or k.startswith("syn-") or k in TRACKING_EXACT for k in params):
            tracking_hits += 1
    if tracking_hits:
        results.append(
            finding(
                "tracking_params",
                "WARN",
                f"{tracking_hits}/{len(items)} item URLs still contain tracking parameters (e.g., at_medium, syn-*)",
            )
        )
    else:
        results.append(finding("tracking_params", "OK", "No tracking parameter residue found"))

    # Feed status breakdown
    feeds = payload.get("feeds") or []
    status_counts = Counter(f.get("status", "unknown") for f in feeds)
    error_feeds = [f.get("name") for f in feeds if f.get("status") == "error"]
    if feeds and status_counts.get("ok", 0) == 0 and status_counts.get("error", 0) > 0:
        results.append(finding("feed_health", "CRITICAL", "All feeds failed in last crawl", dict(status_counts)))
    elif error_feeds:
        results.append(
            finding("feed_health", "WARN", f"Failing feeds: {', '.join(error_feeds)}", dict(status_counts))
        )
    else:
        results.append(finding("feed_health", "OK", f"Feed statuses: {dict(status_counts)}"))

    return results


def check_workflow_and_config(repo_root: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    workflow = repo_root / ".github" / "workflows" / "crawl-news.yml"
    if not workflow.is_file():
        results.append(finding("workflow", "WARN", "Missing .github/workflows/crawl-news.yml"))
    else:
        text = workflow.read_text(encoding="utf-8")
        if "--existing-url" in text and "refs/heads/data" not in text and "branch: data" not in text:
            results.append(
                finding(
                    "state_persistence",
                    "WARN",
                    "Workflow uses --existing-url without a dedicated 'data' branch (CDN cache / fallback rollback risk)",
                )
            )
        else:
            results.append(finding("state_persistence", "OK", "Workflow uses durable state configuration"))
        if "cron: '*/5 * * * *'" in text or 'cron: "*/5 * * * *"' in text:
            results.append(
                finding(
                    "cron_schedule",
                    "INFO",
                    "5-minute cron configured (note: GitHub disables cron after 60 days without repo commits)",
                )
            )

    models_json = repo_root / "scripts" / "translation_models.json"
    if models_json.is_file():
        text = models_json.read_text(encoding="utf-8")
        if LEGACY_CDN_HOST in text:
            results.append(
                finding(
                    "translation_model_urls",
                    "WARN",
                    "scripts/translation_models.json still references legacy CDN primary URLs; migrate to canonical argos-net.com",
                )
            )
        else:
            results.append(finding("translation_model_urls", "OK", "Translation model URLs use canonical hosts"))
    return results


def check_optional_state_file(name: str, path: Path, max_age_minutes: int | None = None) -> dict[str, Any]:
    if not path.is_file():
        return finding(name, "INFO", f"{path.name} not_yet_enabled")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return finding(name, "CRITICAL", f"Invalid JSON in {path.name}: {exc}")
    if max_age_minutes is not None and isinstance(data, dict):
        as_of = parse_iso_utc(data.get("as_of") or data.get("generated_at"))
        if as_of is not None:
            age = round((datetime.now(timezone.utc) - as_of).total_seconds() / 60.0, 1)
            if age > max_age_minutes:
                return finding(name, "WARN", f"{path.name} is {age}m old (threshold {max_age_minutes}m)")
    return finding(name, "OK", f"{path.name} valid JSON ({len(data)} top-level entries)")


def check_gh_runs(repo_root: Path) -> dict[str, Any]:
    cmd = [
        "gh", "run", "list",
        "--workflow", "crawl-news.yml",
        "-L", "10",
        "--json", "databaseId,status,conclusion,createdAt,event",
    ]
    try:
        proc = subprocess.run(cmd, cwd=repo_root, capture_output=True, text=True, timeout=15)
    except FileNotFoundError:
        return finding("gh_actions", "INFO", "gh CLI not installed; skipped live Actions check")
    except subprocess.TimeoutExpired:
        return finding("gh_actions", "WARN", "gh run list timed out")
    if proc.returncode != 0:
        return finding("gh_actions", "INFO", "gh run list unavailable (not authenticated or offline)")
    try:
        runs = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return finding("gh_actions", "WARN", "Failed to parse gh run list JSON output")
    if not runs:
        return finding("gh_actions", "INFO", "No recent crawl-news.yml runs found")
    completed = [r for r in runs if r.get("status") == "completed"]
    ok = sum(1 for r in completed if r.get("conclusion") == "success")
    consecutive_fail = 0
    for r in completed:
        if r.get("conclusion") == "success":
            break
        consecutive_fail += 1
    severity = "CRITICAL" if consecutive_fail >= 3 else "WARN" if consecutive_fail >= 1 else "OK"
    return finding(
        "gh_actions",
        severity,
        f"Recent Actions: {ok}/{len(completed)} succeeded (consecutive failures: {consecutive_fail})",
        {"latest_run_id": runs[0].get("databaseId"), "latest_conclusion": runs[0].get("conclusion")},
    )


def format_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "## NewsWire Pipeline Diagnostic Report",
        "",
        f"- **Repo root**: `{report['repo_root']}`",
        f"- **Summary**: CRITICAL={summary['CRITICAL']} | WARN={summary['WARN']} | OK={summary['OK']} | INFO={summary['INFO']}",
        "",
        "| Severity | Check | Message |",
        "| --- | --- | --- |",
    ]
    for item in report["findings"]:
        lines.append(f"| **{item['severity']}** | `{item['check']}` | {item['message']} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Diagnose NewsWire static crawler pipeline health.")
    parser.add_argument("--repo-root", type=Path, default=None)
    parser.add_argument("--news-file", type=Path, default=None)
    parser.add_argument("--market-file", type=Path, default=None)
    parser.add_argument("--seen-file", type=Path, default=None)
    parser.add_argument("--alert-state-file", type=Path, default=None)
    parser.add_argument("--max-age-minutes", type=int, default=20)
    parser.add_argument("--check-gh", action="store_true", help="Inspect recent GitHub Actions runs via gh CLI")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if any CRITICAL finding exists")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    args = parser.parse_args(argv)

    repo_root = resolve_repo_root(args.repo_root)
    news_path = args.news_file or (repo_root / "data" / "news.json")
    market_path = args.market_file or (repo_root / "data" / "market.json")
    seen_path = args.seen_file or (repo_root / "data" / "seen_urls.json")
    alert_path = args.alert_state_file or (repo_root / "data" / "alert_state.json")

    findings = check_news_file(repo_root, news_path, args.max_age_minutes)
    findings.extend(check_workflow_and_config(repo_root))
    findings.append(check_optional_state_file("seen_urls", seen_path))
    findings.append(check_optional_state_file("market_snapshot", market_path, max_age_minutes=args.max_age_minutes))
    findings.append(check_optional_state_file("alert_state", alert_path))
    if args.check_gh:
        findings.append(check_gh_runs(repo_root))

    counts = {"CRITICAL": 0, "WARN": 0, "OK": 0, "INFO": 0}
    for item in findings:
        counts[item["severity"]] = counts.get(item["severity"], 0) + 1

    report = {
        "repo_root": str(repo_root),
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "summary": counts,
        "findings": findings,
    }
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(report))
    if args.strict and counts["CRITICAL"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
