---
name: newswire-release-ship
description: Run NewsWire pre-release verification — scanning runtime code, README, web/, and workers/ for legacy external hosting URLs or hardcoded secrets, validating config schemas, verifying README and all-skills version sync, and checking web/ and workers/ builds before shipping to GitHub Pages.
---
# NewsWire Release Ship

Use this skill before committing, tagging, or deploying a NewsWire release to verify security hygiene, configuration validity, **README + Skill synchronization**, and pipeline/UI/edge readiness.

## Trigger Scenarios
- "Run pre-release checks before pushing" / "發版前檢查"
- "Verify there are no leaked secrets or legacy URLs" / "檢查有沒有憑證或舊網址殘留"
- "Ship a release and update README, Version History, and Skills" / "更新版本歷程、README 與 Skills 並部署"

## Workflow

1. **Run the preflight script**
   ```bash
   python3 .agents/skills/newswire-release-ship/scripts/preflight.py --repo-root .
   ```
   - Use `--json` for structured output in automation or diffs.
   - Exit code `1` indicates one or more `CRITICAL` findings that block release.

2. **Run test suites and build checks**
   - Python offline tests (add `test_ai_provider.py`, `test_static_feeds.py`, `test_phase3_skills.py` whenever modified):
     ```bash
     PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_processor.py tests/test_github_pages_entry.py tests/test_market_snapshot.py tests/test_dispatch_alerts.py tests/test_static_feeds.py tests/test_ai_provider.py tests/test_phase1_skills.py tests/test_phase2_skills.py tests/test_phase3_skills.py
     ```
   - Web war-room UI (`web/`):
     ```bash
     npm --prefix web run typecheck && npm --prefix web run build
     ```
   - Cloudflare edge worker (`workers/`):
     ```bash
     npm --prefix workers run typecheck && npm --prefix workers test
     ```

3. **Mandatory version, README & Skill sync (every release)**
   - Prepend the new release to `config/releases.json` and `app/website.py` (`CHANGELOG_RELEASES`).
   - Update `README.md` with the latest release version (`vX.Y.Z`) and any new features, env vars, endpoints, or CLI flags.
   - Update every affected `.agents/skills/*/SKILL.md` (and any changed `scripts/` or `references/`), then re-sync updated skills globally with `save_skill(..., overwrite=True)`.
   - Confirm `preflight.py` reports `docs_skill_sync: OK` and `workers_guard: OK`.
   - Ensure the `版本歷程` / `Version history` tab remains positioned immediately after the 6 vertical desk tabs.

4. **Ship only after clean green checks**
   - Stage only intended files (`git status -s` — never commit `.env`, `alert_state.json`, `web/dist/`, `workers/.test-dist/`, or scratch outputs).
   - Commit and push when explicitly instructed by the user, then watch `ci.yml` (`pytest`, `web-build`, `workers-check`) and `crawl-news.yml` via `gh run watch`.

## Guardrails
- Never bypass or suppress `CRITICAL` secret or legacy hosting URL findings.
- Never print raw tokens, webhook URLs, API keys, or GitHub Secrets during verification.
- Never force-push `main` or overwrite live orphan `data` branch state with seed data.
