---
name: newswire-release-ship
description: Run NewsWire pre-release verification — scanning runtime code for legacy Manus URLs or hardcoded secrets, validating feeds.json/watchlist.json/alerts.json/translation_models.json schemas, checking workflow integrity and optional web/ builds before shipping to GitHub Pages.
---
# NewsWire Release Ship

Use this skill before committing, tagging, or deploying a NewsWire release to verify security hygiene, configuration validity, and pipeline/UI readiness.

## Trigger Scenarios
- "Run pre-release checks before pushing" / "發版前檢查"
- "Verify there are no leaked secrets or legacy Manus URLs" / "檢查有沒有憑證或舊網址殘留"
- "Ship Phase 2 and update Version History" / "確認可以上線並更新版本歷程"

## Workflow

1. **Run the preflight script**
   ```bash
   python3 .agents/skills/newswire-release-ship/scripts/preflight.py --repo-root .
   ```
   - Use `--json` for structured output in automation or diffs.
   - Exit code `1` indicates one or more `CRITICAL` findings that block release.

2. **Run test suites and build checks**
   - Python offline tests:
     ```bash
     PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_processor.py tests/test_github_pages_entry.py tests/test_market_snapshot.py tests/test_dispatch_alerts.py tests/test_phase1_skills.py tests/test_phase2_skills.py
     ```
   - If `web/package.json` exists:
     ```bash
     cd web && npx tsc --noEmit && npm run build
     ```

3. **Review version history & changelog alignment**
   - Confirm release entries match across `index.html` (or `web/` `releases.json`), `app/website.py`, and `SOURCES.md`.
   - Ensure the `版本歷程` / `Version history` tab remains positioned immediately after the 6 vertical desk tabs.

4. **Ship only after clean green checks**
   - Stage only intended files (`git status -s` — never commit `.env`, `alert_state.json`, or scratch outputs).
   - Commit and push when explicitly instructed by the user, then watch `ci.yml` and `crawl-news.yml` via `gh run watch`.

## Guardrails
- Never bypass or suppress `CRITICAL` secret or Manus-URL findings.
- Never print raw tokens, webhook URLs, or GitHub Secrets during verification.
- Never force-push `main` or overwrite live orphan `data` branch state with seed data.
