# NewsWire 戰情室即時新聞監控系統（v2.2.0）

**NewsWire** 是一套零主機費（GitHub Pages + GitHub Actions）、零核心付費 LLM API 依賴的深色高密度「美股＋港股＋全球地緣宏觀」即時監控戰情室，並保留可自架的 FastAPI + MySQL／SQLite 後端、選配 **BYOK／本地 Ollama 深度研判層**，以及選配 **Cloudflare Workers Cron + KV/R2 低延遲邊緣層**。

- **線上戰情室**：[https://dicky818.github.io/newswire/](https://dicky818.github.io/newswire/)
- **靜態訂閱與匯出**：[RSS 2.0 (`feed.xml`)](https://dicky818.github.io/newswire/feed.xml) ｜ [Atom 1.0 (`atom.xml`)](https://dicky818.github.io/newswire/atom.xml) ｜ [JSON Feed 1.1 (`feed.json`)](https://dicky818.github.io/newswire/feed.json) ｜ [OPML 2.0 (`feeds.opml`)](https://dicky818.github.io/newswire/feeds.opml) ｜ [Sitemap (`sitemap.xml`)](https://dicky818.github.io/newswire/sitemap.xml)
- **GitHub 版本庫**：[https://github.com/Dicky818/newswire](https://github.com/Dicky818/newswire)

> **版本狀態**：目前最新發布為 **`v2.2.0`**（詳見 [config/releases.json](config/releases.json) 與網站「版本歷程」頁籤）。

---

## 核心特色

1. **Vite + TypeScript 深色三欄戰情室（`web/`）**
   - Obsidian / Jade 高密度深色設計、`tabular-nums`、`prefers-reduced-motion` 與行動端分頁切換（`快訊 / 地圖 / 雷達 / 來源`，觸控目標 `≥ 44px`）。
   - 頂部延遲行情條（`data/market.json`，27 檔指數、債匯、大宗商品與美港焦點權值股，明示延遲免責聲明）。
   - `d3-geo` + `world-atlas/countries-110m.json` 2D 地緣熱點地圖與 24h 區域風險 Δ、24h 熱度 sparkline、多來源聚類對照抽屜、分數拆解面板、雙語「查看原文」`<details>` 抽屜。
   - 完整保留 **6 大垂直頻道 + `版本歷程` 頁籤**、一鍵切換「可解釋綜合熱度 ↔ 純時間序」、URL 雙向狀態同步、本地書籤／已讀標記與鍵盤快捷鍵（`j/k/o/Enter/s/b///Esc/?`）。
   - 全部元件採用安全 DOM API（零 `innerHTML`／`outerHTML`／`document.write`），所有外連經 `safeHttpUrl()` 驗證並加上 `rel="noopener noreferrer"`。
2. **6 大垂直頻道與 16 個驗證來源（`feeds.json` / `SOURCES.md`）**
   - `US Stocks`（美股）、`HK Stocks`（港股）、`Central Banks & Macro`（央行宏觀）、`Geopolitics`（地緣政治）、`Semiconductors & AI`（半導體AI）、`Commodities`（大宗商品）。
   - 依 `fast`（5m）／`std`（15m）／`slow`（60m）分層抓取，搭配 `ETag`／`If-Modified-Since` 條件式請求、擴充版 `canonical_url()` 追蹤參數清理與 `robots.txt` 合規防護。
3. **獨立孤兒 `data` 分支持久化（防回滾／防競態）**
   - `data` 分支保存 `news.json`、`market.json`、`seen_urls.json`、`alert_state.json` 與滾動月封存 `archive/YYYY-MM.json`；全來源失敗時執行 fail-closed 保護不覆蓋舊資料。
   - GitHub Pages 僅公開部署 `news.json`、`market.json`、`archive/` 與靜態訂閱檔；內部狀態檔 `seen_urls.json` 與 `alert_state.json` 不曝露於公開站（回傳 `HTTP 404`）。
4. **零外部付費 API 的離線雙語翻譯與規則 NLP**
   - `app/processor.py` 純標準庫規則分類、美港股企業與代碼抽取、區域識別、P0–P3 嚴重度與否定／推測防護。
   - 官方 `argos-net.com` 模型（SHA-256 驗證，`scripts/translation_models.json`）增量離線雙語翻譯（繁中 `zh-Hant` / `en`），以 `source_hash` 快取並控管時間與數量預算。
5. **多通道零成本即時告警與排程早晚報（`scripts/dispatch_alerts.py` + `config/alerts.json`）**
   - 支援 Telegram、Discord、Slack、ntfy、Bark、飛書（28KB）／釘釘（18KB）／企業微信（3.8KB）UTF-8 位元組自動分批，以及 08:30／20:30 HKT Email 早晚報（Resend 或 SMTP，`< 88KB` 防截斷＋時段去重）。
   - 嚴格防洗版：P0 立即推播（升級可重推）、P1 與追蹤標的 60 分鐘冷卻窗、P2/P3 不推即時、連續 3 輪 `feeds_ok=0` 維運告警；未設定 Secret 時靜默略過。
6. **選配：BYOK／本地 Ollama 深度研判層（`app/ai_provider.py`）**
   - 預設 `AI_PROVIDER=none`（100% 離線規則運行，零外部 API 費用與延遲）。
   - 可選切換 `openai_compatible`、`gemini`（透過 `x-goog-api-key` header）或本地 `ollama`（免金鑰），內建防提示注入提示詞、嚴格 JSON Schema 驗證、`source_hash` 快取、單輪時間／筆數預算與**連續 3 次失敗自動熔斷降級回離線規則**。
   - GitHub Actions 可透過 Repository Variables（`AI_PROVIDER`、`AI_MODEL`、`AI_BASE_URL`、`OLLAMA_BASE_URL`）與 Secret（`AI_API_KEY`）選配啟用；結果安全渲染於戰情室詳情抽屜。
7. **選配：Cloudflare Workers Cron + R2／KV 低延遲邊緣層（`workers/`）**
   - 提供 `*/5 * * * *` Cloudflare Worker 範本，於邊緣鏡像 `news.json`（fail-closed）、直抓 27 檔 Yahoo v8 延遲行情寫入 `market.json`（支援 `KV` 與 `R2`），並可選觸發自架後端或 GitHub Actions。
   - 僅公開白名單路徑（`/health`、`/status`、`/data/news.json`、`/data/market.json`、`/data/archive/YYYY-MM.json`），內部狀態與路徑穿越一律回傳 `404`；`POST /api/sync` 由 `SYNC_SECRET` 保護。
   - 前端建置時設定 `VITE_DATA_BASE_URL` 即可一鍵切換至 Worker 邊緣資料源。

---

## 專案結構

```text
newswire/
├── web/                       # Vite + TypeScript 深色高密度戰情室前端（GitHub Pages 部署目標）
├── workers/                   # 選配：Cloudflare Workers Cron + KV/R2 低延遲邊緣層
├── app/
│   ├── main.py                # FastAPI API（lang/since/until/media_name/min_sources、MySQL JSON_TABLE）
│   ├── scheduled.py           # 泛型 X-Scheduler-Token / Bearer 與排程回呼驗證
│   ├── website.py             # SSR 頁面、/routes.json（保留 /manus-routes.json 相容別名）與版本歷程
│   ├── processor.py           # 純 stdlib 垂直規則 NLP、美港股代碼與區域抽取
│   ├── offline_translation.py # 離線 Argos / OPUS-MT 與 OpenCC 繁中轉換
│   └── ai_provider.py         # 選配：BYOK / 本地 Ollama 深度研判與自動熔斷降級
├── config/
│   ├── watchlist.json         # 27 檔市場監控標的（指數 / 債匯 / 商品 / 美港焦點股）
│   ├── alerts.json            # 多通道告警、冷卻窗與 Email 早晚報設定
│   └── releases.json          # 單一來源版本歷程資料（驅動 web/「版本歷程」頁籤）
├── scripts/
│   ├── crawl_static_news.py   # 5 分鐘分層 RSS 爬蟲、聚類、評分、翻譯與可選 AI 研判
│   ├── fetch_market_snapshot.py # 延遲市場快照抓取（避開 5d chartPreviousClose 陷阱）
│   ├── dispatch_alerts.py     # 多通道即時推播與 HKT 早晚報分發器
│   ├── generate_static_feeds.py # RSS 2.0 / Atom 1.0 / JSON Feed 1.1 / OPML / sitemap / robots
│   └── translation_models.json # 官方 argos-net.com SHA-256 釘選模型清單
├── .agents/skills/            # 6 套倉庫內版本控管 Agent Skills
├── feeds.json                 # 16 個驗證公開雙語 RSS 來源
├── SOURCES.md                 # 來源說明、授權與已淘汰候選紀錄
└── tests/                     # Python 離線回歸與契約測試
```

---

## 6 套專案專屬 Agent Skills（`.agents/skills/`）

| Skill | 用途 | 隨附資源 |
| --- | --- | --- |
| `newswire-feed-onboarder` | 評測並安全接入候選 RSS/Atom 來源（robots、付費牆、摘要通過率） | `scripts/probe_feed.py` |
| `newswire-crawler-doctor` | 診斷 5 分鐘爬蟲、Actions、孤兒 `data` 分支、行情與邊緣 Worker 健康 | `scripts/diagnose_pipeline.py` |
| `newswire-nlp-calibrator` | 稽核分類分佈、P0–P3 平衡、簡繁標籤殘留與美港股代碼覆蓋率 | `scripts/sample_audit.py` |
| `newswire-warroom-ui` | 開發 `web/` 深色戰情室元件（色票、安全 DOM、雙語、快捷鍵、44px 觸控） | `references/design-tokens.md` |
| `newswire-release-ship` | 發版前安全掃描、Schema 檢查、**README／Skill 同步檢查**與建置驗證 | `scripts/preflight.py` |
| `newswire-intel-briefing` | 零額外 API 費產出港美股盤前／盤後／每日／地緣風險簡報 | `references/briefing-template.md`、`scripts/build_briefing_context.py` |

> **發版文件與 Skill 同步規範**：每次版本更新時，**必須同步更新適用項目**：`config/releases.json`、`app/website.py`、`README.md` 與受影響的 `.agents/skills/*/SKILL.md`（並透過 `save_skill` 同步全域 Skill）。`preflight.py` 會自動檢查 `docs_skill_sync`（確認 `README.md` 涵蓋最新版本號與全部 6 套 Skills）。

---

## 本地開發、驗證與自架

### 1. 前端戰情室（`web/`）

```bash
npm --prefix web ci
npm --prefix web run typecheck
npm --prefix web run build
```

### 2. 選配 Cloudflare Edge Worker（`workers/`）

詳見 [workers/README.md](workers/README.md)：

```bash
npm --prefix workers ci
npm --prefix workers run typecheck
npm --prefix workers test
```

### 3. FastAPI 自架後端與離線測試

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/python scripts/init_env.py
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

主要公開 API 查詢參數（`GET /api/news`）：`category`、`importance`、`tag`（MySQL 採 `JSON_TABLE` 查詢免全表載入記憶體）、`include_keywords`、`exclude_keywords`、`lang`（`zh-Hant`／`en` 唯讀快取翻譯）、`since`／`until`、`media_name`、`min_sources`、`page`、`limit`。
排程回呼 `POST /api/scheduled/rss` 支援泛型 `X-Scheduler-Token`／`Authorization: Bearer <SCHEDULER_TOKEN>` 驗證；路由清單位於 `/routes.json`（保留 `/manus-routes.json` 向後相容別名）。

### 4. 發版前檢查與測試

```bash
python3 .agents/skills/newswire-release-ship/scripts/preflight.py --repo-root .
NEWS_DATABASE_URL=sqlite:// DATABASE_URL=sqlite:// PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider
```

---

## 選配 GitHub Secrets / Variables（不填寫亦可完整運作）

- **即時推播與早晚報（Secrets）**：`TG_BOT_TOKEN`、`TG_CHAT_ID`、`DISCORD_WEBHOOK_URL`、`SLACK_WEBHOOK_URL`、`NTFY_TOPIC_URL`、`BARK_KEY`、`BARK_SERVER_URL`、`FEISHU_WEBHOOK`、`DINGTALK_WEBHOOK`、`WECOM_WEBHOOK`、`RESEND_API_KEY`、`ALERT_EMAIL_TO`、`ALERT_EMAIL_FROM`、`SMTP_HOST`、`SMTP_PORT`、`SMTP_USER`、`SMTP_PASS`
- **BYOK／Ollama 深度研判（預設關閉）**：Variables `AI_PROVIDER`（`none` / `openai_compatible` / `gemini` / `ollama`）、`AI_MODEL`、`AI_BASE_URL`、`OLLAMA_BASE_URL`；Secret `AI_API_KEY`

---

## 免責聲明與授權邊界

- 本系統為非個人化之公開 RSS 資訊聚合工具，不提供投資買賣建議；延遲行情快照與情緒標籤僅供資訊參考，請務必查閱原始媒體連結。
- 正式部署與資料庫遷移細節請參閱 [DEPLOYMENT.md](DEPLOYMENT.md) 與 [TRANSLATION_MODELS.md](TRANSLATION_MODELS.md)。
