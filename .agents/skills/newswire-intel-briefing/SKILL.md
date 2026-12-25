---
name: newswire-intel-briefing
description: Generate zero-extra-API-cost Traditional Chinese or English pre-market, post-market, daily, and geopolitical risk briefings directly from NewsWire data/news.json and data/market.json (or live GitHub Pages JSON) using structured templates and source attribution.
---

# NewsWire Intel Briefing

Produce grounded, source-attributed intelligence briefings for US stocks, HK stocks, central banks & macro, geopolitics, semiconductors & AI, and commodities using **only** the current AI agent plus local/live NewsWire JSON snapshots (zero external paid LLM API calls).

## Bundled Resources

- [references/briefing-template.md](references/briefing-template.md): Standard Markdown layouts for `pre-market`, `post-market`, `geo`, and `daily` briefings.
- [scripts/build_briefing_context.py](scripts/build_briefing_context.py): Stdlib-only context extractor that reads local or live `news.json` + `market.json` (aligned with `name_zh`/`name_en`, `is_alert`, `market_time`, and optional `ai_enrichment`), flags stale quotes and `rss` excerpts, detects abnormal market moves, ranks P0/P1 and multi-source clusters, and computes 24h regional risk totals.

## Workflow

1. **Collect grounded briefing context** using `scripts/build_briefing_context.py`:
   - Live GitHub Pages snapshot:
     ```bash
     python3 .agents/skills/newswire-intel-briefing/scripts/build_briefing_context.py --live --mode pre-market --lang zh-Hant --json
     ```
   - Local files (e.g., checked-out `data` branch):
     ```bash
     python3 .agents/skills/newswire-intel-briefing/scripts/build_briefing_context.py --news data/news.json --market data/market.json --mode daily --hours 24 --json
     ```
   - Optional filters: `--desk "HK Stocks"`, `--mode geo`, `--lang en`, `--limit 25`.
2. **Audit data freshness before drafting**:
   - Check `last_crawl_at`, `market_as_of`, `market_time`, `delay_note`, and `market_stale`.
   - If `market_stale` is `true`, place a prominent warning banner at the very top of the briefing. On market holidays, clearly note that quotes reflect the prior close session (`market_time`).
   - Note any item marked `content_origin: rss` / `rss_short` so readers know it came from an RSS excerpt rather than full article extraction.
3. **Follow the matching template** in `references/briefing-template.md`:
   - Separate **confirmed facts** (reported directly in bullets/sources) from **market expectations or speculation**.
   - Highlight **multi-source clusters** (`source_count >= 2`) and optional `ai_enrichment` notes when present (labeled as optional model output).
   - Link every key claim to both its original media URL and NewsWire permalink (`#/news/{id}`).
4. **Deliver** the briefing directly in chat (for concise briefings) or as a Markdown artifact (for full dossiers).

## Guardrails

- **Zero external paid LLM APIs**: Never call OpenAI/Anthropic/Gemini/third-party LLM HTTP endpoints from this skill's script.
- **No investment advice**: Never output buy/sell/hold recommendations, price targets, or position sizing. Quote delayed prices strictly for informational context.
- **No fabricated facts**: Only cite figures, dates, tickers, and quotes present in `news.json` / `market.json`. If a field is missing or stale, state so explicitly.
- **No legacy external hosting links**: Only link to verified public media URLs (`http`/`https`), GitHub, or `https://dicky818.github.io/newswire`.
