# NewsWire Edge Worker (Cloudflare Workers Free Tier)

低延遲、零成本的 Cloudflare Workers `*/5 * * * *` 邊緣排程層，用來消除 GitHub Actions cron 排隊延遲：

- **每 5 分鐘邊緣同步**：
  1. 以 fail-closed 模式鏡像 GitHub `data` 分支的 `news.json` 至 **KV / R2**（上游失敗時保留舊快取）。
  2. 直接在邊緣呼叫 Yahoo Finance v8 Chart API 抓取 27 檔延遲報價（真實單日 `prev_close`、5 日 sparkline 與 24h 新聞聯動）寫入 `market.json`。
  3. （選配）透過 `X-Scheduler-Token` 觸發自架 FastAPI `/api/scheduled/rss`，或透過 `GITHUB_TOKEN` 觸發 GitHub Actions `workflow_dispatch`。
- **公開端點白名單**：僅公開 `/health`、`/status`、`/data/news.json`、`/data/market.json`、`/data/archive/YYYY-MM.json`；內部狀態檔（`alert_state.json`、`seen_urls.json`）與路徑穿越一律回傳 `404`。
- **手動同步保護**：`POST /api/sync` 要求 `X-Sync-Token` 或 `Authorization: Bearer <SYNC_SECRET>`。

## 部署步驟

```bash
cd workers
cp wrangler.toml.example wrangler.toml
# 在 Cloudflare 建立 KV Namespace 與/或 R2 Bucket 後填入 ID 與 bucket_name

npm ci
npm run typecheck
npm test

npx wrangler secret put SYNC_SECRET
# 選配：
# npx wrangler secret put SCHEDULER_TOKEN
# npx wrangler secret put GITHUB_TOKEN

npm run deploy
```

## 前端切換至邊緣資料源

GitHub Pages 預設讀取 `./data`。若要讓 `web/` 改讀 Cloudflare Worker 邊緣快取，建置時設定：

```bash
VITE_DATA_BASE_URL=https://newswire-edge-worker.<your-subdomain>.workers.dev/data npm --prefix web run build
```
