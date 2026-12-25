---
name: newswire-warroom-ui
description: Guide and guardrails for building NewsWire's dark high-density Vite + TypeScript war-room UI (web/) — covering design tokens, 2D geo heatmap, sparkline heat charts, cluster drawer, optional AI enrichment block, syndication links, VITE_DATA_BASE_URL edge override, bilingual original-text disclosure, URL state sync, keyboard shortcuts, and XSS-safe DOM rendering.
---
# NewsWire War-Room UI

Use this skill whenever building or modifying NewsWire's dark high-density war-room interface under `web/` (or bridging components in `index.html`).

## Reference Tokens
Read `references/design-tokens.md` before adding styles, charts, badges, or layout breakpoints.

## Trigger Scenarios
- "Update the `web/` Vite + TypeScript dark war-room UI" / "調整深色戰情室前端"
- "Add a market ticker strip, geo heatmap panel, or AI brief block" / "新增行情條、地圖或可選深度研判面板"
- "Point `web/` to a Cloudflare Worker edge endpoint" / "切換至邊緣快取資料源"

## Workflow

1. **Check data contracts before coding**
   - Align TypeScript interfaces in `web/src/data/types.ts` with `data/news.json` (`schema_version: 2`: `score_breakdown`, `heat_history`, `cluster_sources`, `regions`, `translations`, optional `ai_enrichment`) and `data/market.json` (`schema_version: 1`: `indices`, `commodities`, `focus_tickers`, `is_alert`, `stale`, `news_count_24h`, `dominant_sentiment`).
   - Support graceful states for every panel: loading, empty, stale (`stale: true`), and partial-data fallback.
   - Keep `web/src/data/client.ts` defaulting to `./data`, allowing optional build-time `VITE_DATA_BASE_URL` (validated via `safeHttpUrl()`).

2. **Preserve core product guarantees**
   - Keep all 6 vertical desks (`us-stocks`, `hk-stocks`, `central-banks-macro`, `geopolitics`, `semiconductors-ai`, `commodities`) in canonical order.
   - Keep the **版本歷程 / Version history** tab immediately after the 6 category tabs (fed from `config/releases.json`).
   - Keep the one-click **Composite Heat ↔ Chronological** sort toggle visible.
   - Keep bilingual switching (`zh-Hant` / `en`) syncing UI labels, translated headlines/3-bullet summaries, optional `ai_enrichment` (`deep_analysis_zh`/`deep_analysis_en`), machine-translation badge, and expandable `<details>` original content.
   - Keep RSS/Atom/JSON Feed autodiscovery `<link rel="alternate">` tags in `web/index.html` and OPML/Feed links in `AboutView.ts`.
   - Display a clear delayed-quote disclaimer on the market strip (never frame as investment advice).

3. **Security, accessibility & performance**
   - Never inject untrusted article titles, bullets, tags, AI outputs, or URLs via `innerHTML` — use safe DOM APIs (`textContent`, `el()`, `svgEl()`).
   - Validate all outbound links through `safeHttpUrl()` (`http:` / `https:` only, no credentials) and set `target="_blank" rel="noopener noreferrer"`.
   - Maintain ≥ 44×44 px touch targets on mobile (`< 1024px`), `tabular-nums` for prices/timestamps/scores, and `@media (prefers-reduced-motion: reduce)`.
   - Zero legacy external hosting or CDN URLs anywhere in markup, CSS, or JS.

4. **Verify before finishing**
   ```bash
   npm --prefix web run typecheck && npm --prefix web run build
   python3 .agents/skills/newswire-release-ship/scripts/preflight.py --repo-root .
   ```
   - When adding user-visible UI changes in a release, update `README.md` and `config/releases.json` per `newswire-release-ship`.

## Guardrails
- Do not add paid map tiles (Mapbox/Google Maps) — use bundled `world-atlas/countries-110m.json` + `d3-geo` SVG/Canvas.
- Do not commit API keys, bot tokens, or webhook URLs into frontend code or `VITE_*` env vars.
- Do not remove the GitHub repository entry link or break `#/news/:id` archive permalinks.
