---
name: newswire-feed-onboarder
description: Evaluate candidate RSS/Atom feeds for NewsWire vertical desks (US Stocks, HK Stocks, Central Banks & Macro, Geopolitics, Semiconductors & AI, Commodities) — testing HTTP status, robots.txt, paywalls, tracking parameters, and local 3-bullet summary pass rate before safely updating feeds.json, feeds.opml, and SOURCES.md.
---

# NewsWire Feed Onboarder

Use this skill when adding, auditing, or replacing RSS/Atom sources in NewsWire.

## Trigger Scenarios
- "Add a Hong Kong finance RSS feed" / "新增港股或財經 RSS"
- "Onboard Federal Reserve / ECB / BoJ / SEC announcements" / "把央行或監管公告加進來"
- "Replace a feed that returns HTTP 403 or fails summary extraction" / "替換常 403 的新聞來源"

## Workflow

1. **Inspect current feed schema and inventory**
   - Read `feeds.json` (16 verified bilingual sources) and `FeedConfig` in `app/config.py` (fields: `name`, `media_name`, `url`, `category_hint`, `lang`, `region`, `tier`, `paywalled`, `enabled`).
   - Confirm the 6 canonical vertical desks: `US Stocks`, `HK Stocks`, `Central Banks & Macro`, `Geopolitics`, `Semiconductors & AI`, `Commodities`.
   - Check `SOURCES.md` for previously rejected or blocked candidates before re-probing.

2. **Run the probe script**
   ```bash
   python3 .agents/skills/newswire-feed-onboarder/scripts/probe_feed.py \
     --url "<FEED_URL>" \
     --name "<feed-slug>" \
     --media "<Media Name>" \
     --sample 5
   ```
   - Offline XML test: `--file <path/to/feed.xml>`. Machine-readable comparison: `--json`.

3. **Review evaluation metrics**
   - **Verdict**: `PASS` (≥ 60% pass rate), `PASS_RSS_ONLY` (readable RSS but full-text blocked — set `paywalled: true`), or `REJECT` (unreachable, invalid XML, empty, non-global IP, 0% pass rate).
   - **Conditional GET**: Check `ETag` and `Last-Modified` support.
   - **Tracking parameters**: Ensure `utm_*`, `fbclid`, `gclid`, `at_*`, `syn-*`, `ref`, `ocid` are stripped by `canonical_url()`.
   - **Tier**: `fast` (5m), `std` (15m), or `slow` (60m).

4. **Confirm with the user, update files & verify**
   - Update `feeds.json` and `SOURCES.md` after confirmation. Note that `scripts/generate_static_feeds.py` automatically regenerates `feeds.opml` on GitHub Pages builds.
   - Run:
     ```bash
     PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_scraper.py tests/test_github_pages_entry.py tests/test_static_feeds.py
     ```
   - If the source change ships as a new release, update `README.md` and `config/releases.json` per `newswire-release-ship`.

## Guardrails
- **Never** bypass paywalls, login walls, CAPTCHAs, or `robots.txt` restrictions.
- **Never** fetch private, loopback, or non-global IPs or non-standard ports (only HTTP/HTTPS 80/443).
- **Never** leave a vertical desk with only a `paywalled: true` or HTTP 403 source.
- **Never** fabricate summary text when RSS excerpts are too short for `analyze_locally()`.
- Do not add third-party legacy CDN or proxy URLs; use official publisher RSS/Atom endpoints.
