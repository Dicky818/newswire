# NewsWire delivery outcomes

- [ ] Public reader: permanent published URL, responsive news list, five categories, combined category/importance/tag/entity/include/exclude filters and pagination. No personal profiles, recommendation scores or behavioral ranking; retain fetched_at/id descending order.
- [x] Article pages: exactly three objective summary bullets; one primary category; 2–3 sub-tags; entities; P0–P3 priority; all sources; sentiment only Finance/Stock Market; tickers only Stock Market ([] when unknown). Preserve source attribution and distinguish RSS excerpts from full text.
- [x] Backend compatibility: retain Python 3.10+/FastAPI/SQLAlchemy, feedparser/trafilatura and the five configured feeds; TF-IDF title+lead comparison over 24 hours; strictly >0.80 merges sources; existing CLI and all public/internal endpoints, pending/processed state, Pydantic validation and atomic batches. No external paid LLM calls or automatic Manus analysis.
- [x] Direct durable storage: do not use Supabase PostgreSQL. Connect the Python deployment directly to project-scoped managed MySQL with SQLAlchemy and a server-only environment DSN. Migrate the nine existing demonstration articles without resetting their timestamps, retain SQLite compatibility locally, and use database-level locks for concurrent fetch/write correctness. No database proxy.
- [x] Secure operations: keep database passwords and pipeline token entirely server-side; authenticate fetch, pending export, batch_update and local processing; respect robots/paywalls; retain Manus update-news SOP and 141-test baseline.
- [x] Publication and scheduled operations: Dockerfile for the actual Python server; meaningful server-rendered HTML, route metadata and real 404s; durable published callback for RSS ingestion with retries. Default analysis remains pending until Manus or explicit local processing. Do not enable paid always-on hosting or buy a domain without approval. The project supplies its own managed MySQL connection; no Supabase password is required.
- [x] Read-only integration review: inspect connected frontend/backend/persistence/production contracts and resolve material defects before final delivery.

## Current evidence

The original 141-test baseline is preserved within 232 passing offline tests. The nine demo articles and nine source records were migrated into MySQL with unchanged IDs and timestamps; a retry was a no-op. The real MySQL-backed feed/detail/category/API/route-manifest endpoints returned 200 and missing public pages returned HTML 404. The private pipeline token is configured for development and production. Complete upstream RSS outages now return 503 for scheduler retry, while successful zero-new-article runs and RSS excerpt fallbacks remain successful.

Publication of version 56e4df396f8df2e2681366663816a6000240bcfd succeeded at https://newswire-qbwe2ady.manus.space. The 30-minute RSS schedule is registered in the platform and MySQL; its first execution is due at 2026-11-13T03:00:00Z and has not yet been observed. The platform's first publication is owner-only: the remaining public-reader access outcome requires the owner to select Public in the publication card. The website itself is deployed, not an ephemeral Preview. A final metadata-only release sets canonical and social URLs to the confirmed hosted address.

## 2026-11-16 更新需求

- [x] 提供繁體中文與英文介面切換，涵蓋導覽、五種分類、篩選、分頁、文章資訊、按鈕、錯誤提示、關於頁面及更新狀態；切換後維持目前文章、分類與篩選條件，保留使用者選擇，繁中使用 zh-Hant。新聞標題與摘要是否同步翻譯，等待本次使用者選擇。
- [x] 沿用現有 rss-fetch 排程及已登記 task_uid，將頻率從每 30 分鐘改為每小時一次，cron 為 0 0 * * * *（UTC，每小時整點；台灣時間同樣每小時整點）。保留身分驗證，不建立重複排程。
- [x] 定時更新不再只堆積 pending：每次抓取後使用既有離線規則／抽取式摘要處理有效待處理文章，使其成為網站可見的 processed。維持三點摘要、單一分類與條件欄位驗證；不覆寫已由 Manus 處理的文章，不呼叫外部付費 LLM，也不使用 Supabase。新文章優先處理，資料不足者保持 pending 並記錄原因，不捏造內容。
- [x] 網站顯示真實上次更新時間與每小時更新說明；全來源失敗不能顯示成功，單一來源失敗需隔離。沿用 MySQL 持久化、鎖定、去重與既有所有 API。

### 本次驗證結果

完整隔離測試 334 項通過（原有核心測試保留）；JavaScript 語法與 Git 差異格式檢查通過。真實 MySQL-backed Preview 的繁中與英文首頁／文章頁皆回傳 200，Content-Language、HTML lang、隱藏篩選 lang 與切換連結正確，manifest 仍包含 8 種頁面；未知頁面為繁中 HTML 404。

既有排程已由平台確認為每小時一次，只有一個 rss-fetch 任務。一次實際補處理完成 68 篇，使 processed 總數從 9 增為 77；原 9 篇 Manus 記錄逐欄比對未改動。40 篇內容不足或無效者保持 pending，原因保留。新版 hourly fetch＋processing 回呼需隨本次網站自動發布版本上線；本地與資料庫驗證不等於新版本已發布。

### 使用者選擇已於 2026-11-17 確認

使用者已選擇網站介面、新聞標題與摘要皆需切換。下方需求與結果取代 2026-11-16 僅介面切換的暫定範圍。

## 2026-11-17 完整雙語新聞

使用者已確認：「網站介面、新聞標題與摘要都要切換」。不再只切換介面。

- [x] 首頁／分類列表／文章詳頁的新聞標題與恰好三點摘要隨 zh-Hant／en 切換；詳頁 title、description、OG／Twitter metadata 同步使用選定語言內容。切換仍保留頁面與篩選。
- [x] 使用離線中英翻譯模型，繁中結果經 OpenCC 轉為繁體，不呼叫外部付費 LLM。原始 News 標題、摘要、分析、來源、時間與順序不覆寫。UI 標示機器翻譯，可展開查看原始標題與三點摘要。英文原文不重複翻譯；中文摘要也提供英文版本。
- [x] 翻譯結果獨立保存於直接 MySQL 資料庫，以來源內容雜湊識別新舊版本，重試不重複；schema 採新增表的明確遷移，不重設新聞或重新匯入 demo。一般 GET 只讀快取，不呼叫模型、下載或寫入。
- [x] 既有每小時新聞流程完成抓取／本地摘要後準備新新聞的雙語內容，保留既有單一排程及驗證。翻譯失敗或未就緒時明確標示並顯示原文，不把原文冒充已翻譯；後續更新可以重試。模型有界執行，避免整個新聞站被慢翻譯阻塞。
- [x] 為現有已處理新聞補上繁中與英文標題／摘要，測試隔離 SQLite，不在正式 MySQL 建立測試新聞。沿用既有介面樣式、API 相容性、每小時整點、No Supabase 與原有資料保護。

### 本次實際證據

469 項隔離測試通過。新增 schema marker 2 的遷移成功，重跑為安全 no-op。現有 100 篇 processed 新聞完成兩個語言版本，共 200 筆翻譯；逐篇核對 hash 有效且皆恰好三點，原始 100 筆新聞所有欄位未變更。再次補翻譯回傳 updated=0／cached=100／failed=[]。

MySQL-backed Preview 的繁中與英文詳頁、100 篇列表均為 HTTP 200，沒有翻譯準備中提示；選定語言的 title／OG／Twitter 一致，原文展開保留三點，route manifest 仍為 8 種頁面，原始 API 回傳 100 篇。每小時回呼已接上有界離線準備，啟用／關閉／模型失敗／worker thread 均有整合測試。唯讀 review 發現英文夾中文地名判定問題，已修正並加入回歸測試。

兩個固定模型在乾淨目錄從 CDN 鏡像安裝並驗證相同上游 SHA-256 成功；部署模型權重不提交 Git，建置期安裝。以上屬實作、資料庫與 Preview 證據；新版正式站的發布完成狀態由已啟用的自動發布面板回報，不把 Git 保存等同發布成功。

## 2026-12-06 GitHub Pages 顯示新聞與每 5 分鐘自動爬蟲

- [x] `index.html` 升級為完整的 GitHub Pages NewsWire 新聞網站，直接讀取 `./data/news.json` 顯示已處理新聞、五大分類、搜尋與多條件篩選、24 小時熱門標籤、文章詳情與原始來源連結、繁中／英文切換，並每 5 分鐘自動重載最新資料，完全不含 Manus 轉址或連結。
- [x] 新增 `scripts/crawl_static_news.py` 與 `.github/workflows/crawl-news.yml`，透過 GitHub Actions 每 5 分鐘（`*/5 * * * *`）抓取 `feeds.json` 五個公開 RSS 來源、以 24 小時 TF-IDF 去重與本地規則萃取三點摘要後部署至 GitHub Pages；同步將後端預設 `FETCH_INTERVAL_MINUTES` 調整為 `5`。
- [x] 清理網站設定、前端文案與文件中的 Manus 入口與外部連結（`app.config.ts`、`Dockerfile`、`app/i18n.py`、`README.md`、`DEPLOYMENT.md`），並保留既有後端相容性。

## 2026-12-25 Phase 1–4 升級里程碑（v2.2.0）

- [x] **Phase 1（`v2.0.0-alpha`）**：獨立孤兒 `data` 分支防回滾、ETag + `seen_urls.json` 預過濾、6 大垂直頻道與 16 個驗證雙語 RSS 來源、`argos-net.com` 增量離線雙語翻譯、可解釋綜合熱度評分與 `newswire-feed-onboarder`／`newswire-crawler-doctor`／`newswire-nlp-calibrator`。
- [x] **Phase 2（`v2.0.0`）**：`web/` Vite + TypeScript 深色高密度戰情室（頂部 27 檔延遲市場報價條 `data/market.json`、`d3-geo` 2D 地緣熱點地圖、24h 熱度 sparkline、多來源聚類與雙語原文抽屜、URL 狀態同步與鍵盤快捷鍵）、Telegram／Discord 即時推播，以及 `newswire-warroom-ui`／`newswire-release-ship`。
- [x] **Phase 3（`v2.1.0`）**：第 6 套 Skill `newswire-intel-briefing`、靜態訂閱源與 SEO（`feed.xml`／`atom.xml`／`feed.json`／`feeds.opml`／`sitemap.xml`／`robots.txt`）、多通道推播擴充（Slack、ntfy、Bark、飛書／釘釘／企微 UTF-8 分批與 HKT 早晚報）、FastAPI `JSON_TABLE` 優化、`/api/news` 新參數、`X-Scheduler-Token` 與 `/routes.json`。
- [x] **Phase 4（`v2.2.0`）**：純 stdlib 選配 `app/ai_provider.py`（BYOK OpenAI-Compatible／Gemini／本地 Ollama + 自動熔斷降級）、`workers/` Cloudflare Workers Cron + KV/R2 低延遲邊緣層、全面同步 `README.md` 與全部 6 套 `.agents/skills/*/SKILL.md`（納入 `preflight.py` `docs_skill_sync` 檢查）。

