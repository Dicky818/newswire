#!/usr/bin/env python3
"""Stdlib-only pre-release hygiene & contract checker for NewsWire."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

RUNTIME_FILES = (
    "index.html",
    "app.config.ts",
    "Dockerfile",
    "README.md",
    "app/i18n.py",
    "app/website.py",
    "app/config.py",
    "app/processor.py",
    "app/ai_provider.py",
    "app/offline_translation.py",
    "scripts/crawl_static_news.py",
    "scripts/fetch_market_snapshot.py",
    "scripts/dispatch_alerts.py",
    "scripts/generate_static_feeds.py",
    "scripts/prepare_translation_models.py",
    "scripts/translation_models.json",
    ".github/workflows/crawl-news.yml",
    ".github/workflows/ci.yml",
)
REQUIRED_SKILLS = (
    "newswire-feed-onboarder",
    "newswire-crawler-doctor",
    "newswire-nlp-calibrator",
    "newswire-warroom-ui",
    "newswire-release-ship",
    "newswire-intel-briefing",
)
LEGACY_URL_RE = re.compile(r"manus\.space|manuscdn\.com", re.I)
SECRET_PATTERNS = (
    ("telegram_bot_token", re.compile(r"\bbot\d{6,}:[A-Za-z0-9_-]{25,}\b")),
    ("discord_webhook", re.compile(r"https://(?:canary\.|ptb\.)?discord\.com/api/webhooks/\d+/[A-Za-z0-9_-]{20,}")),
    ("slack_webhook", re.compile(r"https://hooks\.slack\.com/services/T[A-Z0-9]+/B[A-Z0-9]+/[A-Za-z0-9]{16,}")),
    ("feishu_webhook", re.compile(r"https://open\.feishu\.cn/open-apis/bot/v2/hook/[A-Za-z0-9-]{20,}")),
    ("dingtalk_webhook", re.compile(r"https://oapi\.dingtalk\.com/robot/send\?access_token=[A-Za-z0-9]{20,}")),
    ("wecom_webhook", re.compile(r"https://qyapi\.weixin\.qq\.com/cgi-bin/webhook/send\?key=[A-Za-z0-9-]{20,}")),
    ("resend_key", re.compile(r"\bre_[A-Za-z0-9_]{24,}\b")),
    ("gemini_key", re.compile(r"\bAIza[0-9A-Za-z_-]{25,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghs)_[A-Za-z0-9]{25,}\b")),
    ("openai_key", re.compile(r"\bsk-[A-Za-z0-9]{30,}\b")),
)
VALID_DESKS = {
    "US Stocks",
    "HK Stocks",
    "Central Banks & Macro",
    "Geopolitics",
    "Semiconductors & AI",
    "Commodities",
}


def finding(check: str, severity: str, message: str) -> dict[str, str]:
    return {"check": check, "severity": severity, "message": message}


def _scan_files(repo_root: Path) -> list[Path]:
    files: list[Path] = []
    for rel in RUNTIME_FILES:
        p = repo_root / rel
        if p.is_file():
            files.append(p)
    for folder in ("config", ".agents/skills", "web/src", "workers/src"):
        base = repo_root / folder
        if base.is_dir():
            for p in base.rglob("*"):
                if p.is_file() and p.suffix in {".py", ".ts", ".js", ".json", ".yml", ".yaml", ".md", ".html", ".css"}:
                    files.append(p)
    return list(dict.fromkeys(files))


def run_preflight(repo_root: Path) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    targets = _scan_files(repo_root)

    # 1) Legacy Manus runtime URL scan
    manus_hits: list[str] = []
    for p in targets:
        try:
            text = p.read_text(encoding="utf-8")
        except Exception:
            continue
        rel = str(p.relative_to(repo_root))
        # Allow explicit negative test assertions in preflight.py itself
        if rel.endswith("preflight.py"):
            continue
        if LEGACY_URL_RE.search(text):
            manus_hits.append(rel)
    if manus_hits:
        findings.append(finding("legacy_manus_urls", "CRITICAL", f"Found legacy Manus URL(s) in: {', '.join(manus_hits)}"))
    else:
        findings.append(finding("legacy_manus_urls", "OK", f"No legacy Manus URLs across {len(targets)} runtime/config files"))

    # 2) Hardcoded secret scan
    secret_hits: list[str] = []
    for p in targets:
        rel = str(p.relative_to(repo_root))
        if rel.endswith("preflight.py"):
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except Exception:
            continue
        for label, pat in SECRET_PATTERNS:
            if pat.search(text):
                secret_hits.append(f"{rel}:{label}")
    if secret_hits:
        findings.append(finding("secret_scan", "CRITICAL", f"Potential hardcoded secret(s) detected: {', '.join(secret_hits)}"))
    else:
        findings.append(finding("secret_scan", "OK", "No hardcoded tokens or webhook URLs detected"))

    # 3) feeds.json schema
    feeds_path = repo_root / "feeds.json"
    if not feeds_path.is_file():
        findings.append(finding("feeds_json", "CRITICAL", "Missing feeds.json"))
    else:
        try:
            feeds = json.loads(feeds_path.read_text(encoding="utf-8"))
            if not isinstance(feeds, list) or not feeds:
                findings.append(finding("feeds_json", "CRITICAL", "feeds.json must be a non-empty JSON array"))
            else:
                bad_cats = [f.get("name") for f in feeds if f.get("category_hint") not in VALID_DESKS]
                if bad_cats:
                    findings.append(finding("feeds_json", "CRITICAL", f"Invalid category_hint in feeds: {bad_cats}"))
                else:
                    enabled = sum(1 for f in feeds if f.get("enabled", True))
                    findings.append(finding("feeds_json", "OK", f"{enabled}/{len(feeds)} feeds valid across 6 vertical desks"))
        except Exception as exc:
            findings.append(finding("feeds_json", "CRITICAL", f"Invalid feeds.json: {exc}"))

    # 4) config/watchlist.json schema
    wl_path = repo_root / "config" / "watchlist.json"
    if not wl_path.is_file():
        findings.append(finding("watchlist_json", "INFO", "config/watchlist.json not configured"))
    else:
        try:
            wl = json.loads(wl_path.read_text(encoding="utf-8"))
            count = sum(len(wl.get(g) or []) for g in ("indices", "commodities", "focus_tickers"))
            if count == 0:
                findings.append(finding("watchlist_json", "WARN", "config/watchlist.json has 0 symbols"))
            else:
                findings.append(finding("watchlist_json", "OK", f"watchlist.json valid ({count} symbols)"))
        except Exception as exc:
            findings.append(finding("watchlist_json", "CRITICAL", f"Invalid config/watchlist.json: {exc}"))

    # 5) config/alerts.json schema
    alerts_path = repo_root / "config" / "alerts.json"
    if not alerts_path.is_file():
        findings.append(finding("alerts_json", "INFO", "config/alerts.json not configured"))
    else:
        try:
            al = json.loads(alerts_path.read_text(encoding="utf-8"))
            if not isinstance(al.get("cooldown_minutes"), int) or al["cooldown_minutes"] < 1:
                findings.append(finding("alerts_json", "WARN", "alerts.json cooldown_minutes should be a positive int"))
            else:
                findings.append(finding("alerts_json", "OK", f"alerts.json valid (cooldown={al['cooldown_minutes']}m)"))
        except Exception as exc:
            findings.append(finding("alerts_json", "CRITICAL", f"Invalid config/alerts.json: {exc}"))

    # 6) translation_models.json canonical URLs
    models_path = repo_root / "scripts" / "translation_models.json"
    if models_path.is_file():
        try:
            specs = json.loads(models_path.read_text(encoding="utf-8"))
            non_canonical = [s.get("pair") for s in specs if not str(s.get("url", "")).startswith("https://argos-net.com/v1/")]
            if non_canonical:
                findings.append(finding("translation_models", "CRITICAL", f"Non-canonical model URLs: {non_canonical}"))
            else:
                findings.append(finding("translation_models", "OK", f"{len(specs)} translation models pinned to argos-net.com"))
        except Exception as exc:
            findings.append(finding("translation_models", "CRITICAL", f"Invalid translation_models.json: {exc}"))

    # 7) index.html version history & sort toggle guard
    index_path = repo_root / "index.html"
    if index_path.is_file():
        idx_text = index_path.read_text(encoding="utf-8")
        if "#/changelog" in idx_text and "sort-chrono-btn" in idx_text:
            findings.append(finding("frontend_guards", "OK", "index.html preserves changelog tab and chronological sort toggle"))
        else:
            findings.append(finding("frontend_guards", "WARN", "index.html missing changelog route or chronological sort toggle"))

    # 8) config/releases.json & web/ war-room checks
    releases_path = repo_root / "config" / "releases.json"
    if releases_path.is_file():
        try:
            rels = json.loads(releases_path.read_text(encoding="utf-8"))
            if isinstance(rels, list) and rels and rels[0].get("version"):
                findings.append(finding("releases_json", "OK", f"releases.json valid ({len(rels)} entries, latest={rels[0]['version']})"))
            else:
                findings.append(finding("releases_json", "WARN", "config/releases.json is empty or missing version"))
        except Exception as exc:
            findings.append(finding("releases_json", "CRITICAL", f"Invalid config/releases.json: {exc}"))

    web_pkg = repo_root / "web" / "package.json"
    if web_pkg.is_file():
        unsafe_dom: list[str] = []
        web_src = repo_root / "web" / "src"
        if web_src.is_dir():
            for ts_file in web_src.rglob("*.ts"):
                if re.search(r"\b(?:innerHTML|outerHTML|document\.write)\b", ts_file.read_text(encoding="utf-8")):
                    unsafe_dom.append(str(ts_file.relative_to(repo_root)))
        if unsafe_dom:
            findings.append(finding("web_xss_guard", "CRITICAL", f"Unsafe DOM sink in: {', '.join(unsafe_dom)}"))
        else:
            findings.append(finding("web_xss_guard", "OK", "web/src contains zero innerHTML/outerHTML/document.write calls"))

    # 9) README & all-skills version synchronization check
    readme_path = repo_root / "README.md"
    skills_dir = repo_root / ".agents" / "skills"
    if readme_path.is_file() and releases_path.is_file() and skills_dir.is_dir():
        try:
            rels = json.loads(releases_path.read_text(encoding="utf-8"))
            latest_ver = str(rels[0].get("version") or "").strip() if isinstance(rels, list) and rels else ""
            readme_text = readme_path.read_text(encoding="utf-8")
            missing_skills = [name for name in REQUIRED_SKILLS if not (skills_dir / name / "SKILL.md").is_file()]
            if not latest_ver:
                findings.append(finding("docs_skill_sync", "WARN", "config/releases.json missing latest version"))
            elif latest_ver not in readme_text:
                findings.append(finding("docs_skill_sync", "WARN", f"README.md does not reference latest release {latest_ver}"))
            elif missing_skills:
                findings.append(finding("docs_skill_sync", "WARN", f"Missing required skill(s): {', '.join(missing_skills)}"))
            else:
                findings.append(finding("docs_skill_sync", "OK", f"README.md matches {latest_ver} and all {len(REQUIRED_SKILLS)} skills present"))
        except Exception as exc:
            findings.append(finding("docs_skill_sync", "WARN", f"Could not verify docs/skills sync: {exc}"))
    else:
        findings.append(finding("docs_skill_sync", "INFO", "README/releases/skills sync skipped (minimal repo layout)"))

    # 10) Cloudflare Workers edge template guard
    workers_pkg = repo_root / "workers" / "package.json"
    if workers_pkg.is_file():
        wrangler_example = repo_root / "workers" / "wrangler.toml.example"
        if not wrangler_example.is_file():
            findings.append(finding("workers_guard", "WARN", "workers/wrangler.toml.example missing"))
        else:
            findings.append(finding("workers_guard", "OK", "workers/ scaffold and wrangler.toml.example present"))

    summary = {
        "CRITICAL": sum(1 for f in findings if f["severity"] == "CRITICAL"),
        "WARN": sum(1 for f in findings if f["severity"] == "WARN"),
        "OK": sum(1 for f in findings if f["severity"] == "OK"),
        "INFO": sum(1 for f in findings if f["severity"] == "INFO"),
    }
    return {"repo_root": str(repo_root), "summary": summary, "findings": findings}


def print_markdown(report: dict[str, Any]) -> None:
    s = report["summary"]
    print("## NewsWire Release Preflight Report\n")
    print(f"- **Repo root**: `{report['repo_root']}`")
    print(f"- **Summary**: CRITICAL={s['CRITICAL']} | WARN={s['WARN']} | OK={s['OK']} | INFO={s['INFO']}\n")
    print("| Severity | Check | Message |")
    print("| --- | --- | --- |")
    for item in report["findings"]:
        print(f"| **{item['severity']}** | `{item['check']}` | {item['message']} |")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-release hygiene & contract checker for NewsWire.")
    parser.add_argument("--repo-root", type=Path, default=Path(__file__).resolve().parents[4])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    report = run_preflight(args.repo_root.resolve())
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print_markdown(report)
    return 1 if report["summary"]["CRITICAL"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
