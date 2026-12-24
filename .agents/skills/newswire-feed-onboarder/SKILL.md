---
name: newswire-feed-onboarder
description: Evaluate candidate RSS/Atom feeds for NewsWire vertical desks (US Stocks, HK Stocks, Central Banks & Macro, Geopolitics, Semiconductors & AI, Commodities) — testing HTTP status, robots.txt, paywalls, tracking parameters, and local 3-bullet summary pass rate before safely updating feeds.json and SOURCES.md.
---

# NewsWire Feed Onboarder

Use this skill when adding, auditing, or replacing RSS/Atom sources in NewsWire.

## Trigger Scenarios
- "Add a Hong Kong finance RSS feed" / "新增港股或財經 RSS"
- "Onboard Federal Reserve / ECB / BoJ / SEC announcements" / "把央行或監管公告加進來"
- "Replace a feed that returns HTTP 403 or fails summary extraction" / "替換常 403 的新聞來源"

## Workflow

1. **Inspect current feed schema and inventory**
   - Read `feeds.json` and `FeedConfig` in `app/config.py`.
   - Note that the Phase 1 target vertical desks are:
     - `us-stocks` (美股), `hk-stocks` (港股), `macro-cb` (央行宏觀),
       `geopolitics` (地緣政治), `semis-ai` (半導體AI), `commodities` (大宗商品).
   - Check `SOURCES.md` for known blocked or rejected candidates before re-probing.

2. **Run the probe script**
   - From the repository root (or pass the path explicitly):
     ```bash
     python3 .agents/skills/newswire-feed-onboarder/scripts/probe_feed.py \
       --url "<FEED_URL>" \
       --name "<feed-slug>" \
       --media "<Media Name>" \
       --sample 5
     ```
   - For offline testing against a saved XML file, use `--file <path/to/feed.xml>`.
   - Pass `--json` when comparing multiple candidates programmatically.

3. **Review evaluation metrics**
   - **Verdict**:
     - `PASS`: Feed parses, `robots.txt` allows extraction or RSS summaries are rich enough, and `analyze_locally()` passes ≥ 60% of sampled items.
     - `PASS_RSS_ONLY`: Feed parses and RSS items are readable, but article extraction is blocked (403 / paywall / `robots.txt`). Mark `paywalled: true` if adding to schema and **never** rely on it as the sole source for a desk.
     - `REJECT`: Unreachable, invalid XML, empty entries, private/non-global IP, or 0% pass rate with insufficient RSS text.
   - **Conditional GET support**: Check `ETag` and `Last-Modified` headers.
   - **Tracking parameters**: Note any `utm_*`, `fbclid`, `gclid`, `at_medium`, `at_campaign`, `syn-*`, `ref`, or `ocid` query params that should be stripped by `canonical_url()`.
   - **Recommended tier**:
     - `fast` (5 min): High-frequency market wires and breaking news feeds.
     - `std` (15 min): Central banks, regulatory notices, commodities, tech outlets.
     - `slow` (60 min): Low-cadence research presses and official blogs.
   - **Detected language**: Confirm `en`, `zh-Hant`, or `zh-Hans`.

4. **Confirm with the user before editing**
   - Present the probe summary table (verdict, pass rate, paywall status, language, category distribution, recommended tier, tracking params, errors) and get explicit confirmation before writing changes.

5. **Update repository files and verify**
   - Add the approved entry to `feeds.json` matching the current `FeedConfig` schema (never inject unsupported fields until `app/config.py` is updated in the vertical refactor).
   - Document attribution requirements, usage restrictions, and probe findings in `SOURCES.md`.
   - Validate config loading and tests:
     ```bash
     PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_scraper.py tests/test_github_pages_entry.py
     ```

## Guardrails
- **Never** bypass paywalls, login walls, CAPTCHAs, or `robots.txt` restrictions.
- **Never** fetch private, loopback, or non-global IPs or non-standard ports (only HTTP/HTTPS 80/443).
- **Never** leave a vertical desk with only a `paywalled: true` or HTTP 403 source.
- **Never** fabricate summary text when RSS excerpts are too short for `analyze_locally()`.
- Do not add third-party legacy CDN or proxy URLs; use official publisher RSS/Atom endpoints.
