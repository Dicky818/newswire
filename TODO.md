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

### 待使用者選擇

新聞標題與摘要是否也要翻譯，已以非阻塞問題詢問，尚未收到答案。本次不擅自啟用外部 API、模型或改寫新聞，介面明確提示標題與摘要保留來源文字。
