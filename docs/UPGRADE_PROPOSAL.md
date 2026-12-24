# NewsWire 升級與融合建議書

> **文件版本**：v1.0（設計定案版）
> **撰寫日期**：2026-12-24
> **目標專案**：`Dicky818/newswire`（GitHub Pages + FastAPI 雙軌架構）
> **定位**：從淺色報紙列表全面轉型為**深色高密度「美股＋港股＋全球地緣宏觀」即時監控戰情室（Situation Room）**，同時建立可版本控管的 **6 套 Antigravity Agent Skills**。

---

## 1. 執行摘要與轉型定位

本建議書奠基於四輪 `/grill-me` 設計訪談共識、GitHub 頂尖新聞開源專案對標分析，以及對現有 `newswire` 程式碼的逐行體檢。升級目標是在維持**零主機費（GitHub Pages + GitHub Actions）**與**核心零外部付費 LLM API** 的前提下，將 NewsWire 演進為具備情報監控密度、雙語離線翻譯、延遲行情連動、地緣熱點可視化與防洗版多通道告警能力的開源戰情室。

### 已鎖定之核心決策矩陣

| 決策維度 | 定案選擇 | 設計意涵 |
| --- | --- | --- |
| **產品定位** | 深色高密度即時監控戰情室 | 全面對標 `worldmonitor` + `TrendRadar` + `Horizon` + `newsnow`，以多面板格線、地圖、行情與異動信號為主 |
| **垂直領域** | 美股＋港股＋全球地緣宏觀 | 徹底放棄舊有 5 分類，重構為 6 大戰情頻道（接受後端與測試調整） |
| **主資訊流排序** | 可解釋綜合熱度排序 | 以「P0–P3 嚴重度＋跨源聚類數＋24h 增幅＋時間衰減」排序，卡片透明拆解公式，並保留一鍵切換「純時間序」 |
| **前端工程棧** | **Vite + TypeScript** | 取代 2,461 行單檔 `index.html`，搭配輕量 2D 地圖與折線圖元件，GitHub Actions 執行 `npm run build` 後部署 Pages |
| **主戰場基礎設施** | 強化純 GitHub 管線（\$0） | 獨立 `data` 分支持久化防回滾、`ETag` 預過濾、分層抓取頻率、滾動封存；保留 FastAPI 自架與 Cloudflare Workers 免費層選配 |
| **AI／LLM 邊界** | 離線規則優先＋可選 BYOK | 核心維持 \$0 與離線可跑（強化規則 NLP + 快取離線 Argos 翻譯）；設計可選 BYOK（GitHub Secrets API Key / 本地 Ollama）擴充層 |
| **市場行情邊界** | 延遲公開快照 `data/market.json` | 每 5 分鐘抓取免費公開市場快照（HSI、HSTECH、S&P 500、NASDAQ 100、VIX、10Y 美債、黃金、原油、DXY 與焦點股），明示延遲時間 |
| **告警推播與治理** | 5 大零成本通道＋嚴格防洗版 | Telegram、Discord/Slack、ntfy/Bark、Email 早晚報、飛書/釘釘/企微；P0 立即推播，P1/追蹤標的 60 分鐘冷卻，其餘入定時彙整 |
| **Agent Skills** | 6 套倉庫內版本控管 Skill | 參考 `Horizon` 置於 `.agents/skills/<name>/SKILL.md`（可同步至 Antigravity 全域 Skill），覆蓋爬蟲、校準、UI、發佈與簡報 |

---

## 2. GitHub 頂尖新聞開源專案對標矩陣

以下篩選 GitHub 上最具代表性的 8 個新聞／RSS／情報監控開源專案，提煉可融合至 NewsWire 的設計模式與工程取捨：

| 專案 | 約略 Stars | 核心語言 | 核心強項 | 可直接借鑑至 NewsWire 的模式 | 不直接照搬之處 |
| --- | ---: | --- | --- | --- | --- |
| [`koala73/worldmonitor`](https://github.com/koala73/worldmonitor) | ~96.1k | TypeScript | 深色戰情室、2D/3D 地圖、國家不穩定指數（CII）、Finance Radar、Ollama 本地 AI | 多面板高密度深色網格、區域風險分數與 24h 異動、財經異動雷達、純前端輕量 2D 地圖與本機 AI 設計 | 不引入重型 3D `globe.gl`、AIS 船訊中繼與 Redis 叢集，避免超出 GitHub Pages \$0 邊界 |
| [`sansan0/TrendRadar`](https://github.com/sansan0/TrendRadar) | ~64.7k | TypeScript / Python | 多平台熱點聚合、熱度軌跡折線圖、9+ 推播通道、位元組上限自動分批、AI→關鍵字自動降級 | 24h 熱度軌跡 sparkline、分通道路由與訊息分批（如飛書 30KB / 釘釘 20KB）、AI 失敗時優雅退回關鍵字規則 | 不依賴第三方共享熱榜 API 高頻打擾他人服務，維持直抓官方與合規公開 RSS |
| [`DIYgod/RSSHub`](https://github.com/DIYgod/RSSHub) | ~47.8k | TypeScript | 萬物皆可 RSS，補足無原生 RSS 的監管／財經／社群站點 | 作為「選配自架來源層」接入沒有 RSS 的港美監管公告或研究機構 | 不把公開公共 RSSHub 實例當作關鍵 SLA 依賴 |
| [`RSSNext/Folo`](https://github.com/RSSNext/Folo) | ~39.5k | TypeScript | 現代 AI RSS 閱讀器、OPML 匯出入、命令選單、鍵盤快捷鍵、雙語對照閱讀 | 雙語並排／原文抽屜體驗、高效率鍵盤導覽（`j`/`k`/`/`/`Esc`/`?`）、OPML 匯出與行動端 44px 觸控規範 | 不引入多用戶帳號、雲端同步資料庫與付費訂閱體系 |
| [`newsnext/newsnow`](https://github.com/newsnext/newsnow) | ~22.8k | TypeScript | 極簡高掃描效率卡片、依來源更新頻率自適應抓取間隔（防 IP 封鎖）、MCP 整合 | `adaptive` 分層抓取頻率（高頻財經快訊 vs 低頻研究站）、乾淨的卡片資訊層級與緊湊版面 | 不強制導入 GitHub OAuth 登入，保持公開零登入即讀 |
| [`FreshRSS/FreshRSS`](https://github.com/FreshRSS/FreshRSS) | ~16.8k | PHP | 成熟自架 RSS 聚合、條件式抓取、多格式輸出 | 借鑑 `ETag` / `If-Modified-Since` 條件式請求、WebSub／RSS／Atom 輸出規範 | 不更換 Python + Vite/TS 技術棧 |
| [`Thysrael/Horizon`](https://github.com/Thysrael/Horizon) | ~16.5k | Python | Profile 驅動管線、OpenBB/GDELT/Google News RSS、GitHub Pages 靜態簡報、倉庫級 Agent Skill（`npx skills add`） | GDELT + Google News RSS 補齊空白來源、Profile 化編輯規則、將 Agent Skills 納入 Git 倉庫版本控管 | 核心不綁死付費 LLM，改將 LLM 抽象成可選 BYOK 擴充層 |
| [`miniflux/v2`](https://github.com/miniflux/v2) | ~10.1k | Go | 極簡穩定、嚴格快取頭與 Feed 健檢、單一來源失敗隔離 | 來源連續失敗退避（backoff）、RSS/Atom/JSON Feed 標準輸出與最小攻擊面設計 | 不引入 PostgreSQL 強制依賴 |

> **額外參考（商業／產品層概念）**：借鑑 Ground News 的「多媒體覆蓋與來源視角對照」理念，以「同事件跨媒體聚類抽屜」呈現，但不對媒體做主觀政治立場貼標。

---

## 3. 現有 NewsWire 程式碼深度體檢（附精確檔案與行號）

以下問題皆來自對目前倉庫程式碼的直接稽核，是 Phase 1–3 設計的直接依據：

### 3.1 靜態爬蟲與 GitHub Actions 管線（高風險）

| 檔案與行號 | 問題描述 | 影響 |
| --- | --- | --- |
| [`scripts/crawl_static_news.py:559-583`](../scripts/crawl_static_news.py) | 線上 `data/news.json` 是唯一持久狀態，但從未回存 Git。若 `httpx.Client(timeout=10.0).get(existing_url)` 發生一次瞬斷／5xx，會**靜默回退至僅有 9 筆種子的舊 `data/news.json`**，並直接覆蓋線上 Pages | **災難性歷史資料遺失** |
| [`scripts/crawl_static_news.py:565`](../scripts/crawl_static_news.py) | 讀取 `existing_url` 未加 cache-buster 或 `Cache-Control: no-cache`；GitHub Pages / Fastly CDN 預設快取達 10 分鐘（`max-age=600`） | 5 分鐘排程會讀到舊檔，覆蓋上一輪剛抓到的新新聞 |
| [`scripts/crawl_static_news.py:252-335, 661-671`](../scripts/crawl_static_news.py) | `crawl_feeds()` 在載入 `known_urls` 前就執行，每 5 分鐘無條件重抓 5 個 RSS + 最多 50 篇全文 HTML，無 `ETag` / `If-Modified-Since` | 每日約 15,840 次冗餘請求，易觸發 429／封鎖並拖慢 Actions |
| [`scripts/crawl_static_news.py:301-303, 517-522`](../scripts/crawl_static_news.py) | `except Exception: pass` 靜默吞掉 FT 403 與 `robots.txt` 拒絕，回退成 1–2 句 RSS 摘錄後又被 `analyze_locally()` 要求 ≥ 3 句給丟棄 | 唯一的股市來源大量靜默漏失且無錯誤遙測 |
| [`scripts/crawl_static_news.py:555`](../scripts/crawl_static_news.py) | `items = items[:200]` 直接截斷舊文章與其 URL | 既有 `#/news/{id}` 永久連結失效，低頻 RSS 舊文會「復活」重複入庫 |
| [`scripts/crawl_static_news.py:89`](../scripts/crawl_static_news.py)、[`app/scraper.py:51`](../app/scraper.py) | `canonical_url()` 只清 `utm_*`、`fbclid`、`gclid`，未清 BBC `?at_medium=RSS&at_campaign=rss` 與 FT `?syn-*` | 追蹤參數殘留，影響去重與來源連結整潔度 |
| [`scripts/crawl_static_news.py:233-243`](../scripts/crawl_static_news.py) | `robots_lock` 橫跨網路下載，且 429／逾時皆被寫成 `Disallow: /` 鎖死整個網域 | 單次瞬斷會讓該媒體整輪抓取全滅 |
| [`scripts/crawl_static_news.py:390, 485, 502, 505-515`](../scripts/crawl_static_news.py) | 去重簽章與 `app/deduplicator.py` 不一致（未小寫、無 `sublinear_tf=True`、舊文用摘要而新文用內文前 600 字）、合併未更新 `updated_at` | 跨管線行為漂移，降低去重準確度 |
| [`scripts/crawl_static_news.py:698`](../scripts/crawl_static_news.py) | 只要 `items` 非空，即使 `feeds_ok == 0` 仍回傳 exit code `0`，且 `errors` 未寫入 `news.json` | 全面抓不到新聞時 GitHub Actions 仍顯示綠燈 |
| [`.github/workflows/crawl-news.yml:6, 25-27`](../.github/workflows/crawl-news.yml) | Workflow 不推送 commit，GitHub 會在倉庫 **60 天無活動後自動停用 cron**；`cancel-in-progress: false` 在尖峰延遲時易排隊堆積 | 長期無人提交會無聲斷更 |

### 3.2 前端（`index.html` 與 SSR 落差）

- **單檔巨石與重複維護**：[`index.html`](../index.html) 達 **2,461 行（~102 KB）**，重複維護了 [`app/i18n.py`](../app/i18n.py) 的 `COPY`、[`app/website.py`](../app/website.py) 的 `RELEASES` 以及 [`app/static/style.css`](../app/static/style.css)（且缺 `prefers-reduced-motion` 與 44px 觸控高度）。
- **靜態站缺乏新聞內容雙語翻譯**：`index.html` 僅切換 UI 文字，未渲染翻譯後的標題與三點摘要，也缺乏 SSR 的「查看原文」展開抽屜。
- **路由與狀態缺陷**：篩選條件與頁碼僅存於記憶體（重整／分享連結會遺失）；[`parseHashAndQuery()`（`index.html:1598-1604`）](../index.html) 返回 `#/` 時**未重設 `state.category = ''`**，導致返回首頁仍卡在前一分類。
- **戰情室能力空白**：無深色主題、無行情面板、無地緣地圖、無熱度軌跡圖、無多來源聚類展開、無鍵盤導覽（僅 `/` 聚焦搜尋），手機端標籤按鈕僅約 26px 高（低於 WCAG 44px 觸控標準）。

### 3.3 本地 NLP、離線翻譯與資訊源覆蓋

- **英文動詞表召回不足**：[`app/processor.py:109-135`](../app/processor.py) 封閉動詞表僅約 130 詞（`"fell"` 重複 3 次、`"宣布"` 重複 2 次），缺少 `urged`、`blocked`、`acquired`、`fined`、`ruled`、`agreed`、`hit`、`led` 等常見新聞動詞，易誤判 `InsufficientTextError`。
- **標籤語言硬編碼簡中**：[`app/processor.py:455-492`](../app/processor.py) 的 `_TAG_DEFAULTS` 與 `_TAG_RULES` 全為簡體中文（如 `"宏观经济"`、`"银行业"`），未在地化為繁體中文或英文。
- **實體、代碼與情緒詞庫過小**：[`app/processor.py:299-333`](../app/processor.py) 僅 14 家公司、38 個地名／機構，缺 TSMC、HSBC、BYD、烏克蘭、以色列、伊朗、NATO、OPEC、SEC、HKMA 與港股／台股／歐日股市代碼；金融情緒（`598-605`）僅 3–4 個僵硬片語，導致大多數財經新聞為「中性」。
- **嚴重度 P0–P3 嚴重傾斜**：[`app/processor.py:536-577`](../app/processor.py) `P0` 幾乎僅命中宣戰／核爆，遺漏金融崩盤、主權違約與系統性央行緊急降息；`P1` 英文正則遺漏 BoE、BoJ、PBOC；非時事類一律預設 `P2`（導致約 85%+ 擠在 P2）。
- **離線翻譯缺陷與舊載點**：[`app/offline_translation.py:91`](../app/offline_translation.py) 英文分支只檢查 `_CJK.search(text)`，英文內夾一個中文字即誤觸 `zh_en` 翻譯；[`scripts/translation_models.json:4, 12`](../scripts/translation_models.json) 主要下載 URL 仍指向舊 `files.manuscdn.com`（應改回官方 `argos-net.com`）。
- **資訊源極度集中**：[`feeds.json`](../feeds.json) 僅 5 個來源，**100% 英文、60% BBC、80% 英國媒體、0% 港台／亞太、0% 美股科技／半導體／央行**，且唯一股市來源 FT 受 403 付費牆阻擋。

### 3.4 FastAPI 後端與對外擴充性

- **MySQL 全表掃描效能地雷**：[`app/main.py:100-103`](../app/main.py) 的 `tag_condition()` 在非 SQLite（即正式 MySQL）上會把**所有**已處理 `News` 物件載入 Python 記憶體做比對；關鍵字搜尋（`81-92`）為無索引 `LIKE '%term%'`（且 `125` 行存在死碼 `corpus = searchable()`）。
- **遺留 Manus 耦合**：[`app/scheduled.py:27-60`](../app/scheduled.py) 寫死 Manus JWT/OAuth 驗證，無法被標準 GitHub Actions / Cloud Scheduler 呼叫；[`app/main.py:65`](../app/main.py)、[`app/scraper.py:22`](../app/scraper.py)、[`pyproject.toml:6`](../pyproject.toml) 與 [`app/website.py:392`](../app/website.py)（`/manus-routes.json`，且 `route_manifest()` 漏了 `/changelog`）仍殘留舊命名；`last_update`（`130-146`）未反映手動 fetch 或 APScheduler 執行時間。
- **缺少標準輸出與 API 維度**：無 `/feed.xml`、`/atom.xml`、`/feed.json`、`/feeds.opml`、`sitemap.xml`；`/api/news` 不支援 `lang`、`since`、`until`、`media_name`、`min_sources`。

---

## 4. 目標系統架構與資料流設計

### 4.1 整體系統拓撲

```mermaid
flowchart TD
  subgraph Sources["外部公開情報源 (零 API 費)"]
    RSS["6 大垂直領域 RSS / Atom (美股/港股/央行/地緣/半導體AI/大宗商品)"]
    GDELT["GDELT / Google News RSS / 選配自架 RSSHub"]
    MKT["公開延遲行情快照 (HSI/HSTECH/SPX/NDX/VIX/US10Y/黃金/原油)"]
  end

  subgraph Pipeline["GitHub Actions 5 分鐘排程管線"]
    FETCH["條件式抓取器 (ETag + known_urls 預過濾 + 分層頻率)"]
    NLP["垂直 NLP 引擎 (6 類分類 / P0-P3 / 美港股代碼 / 地緣實體)"]
    CLUSTER["24h 事件聚類與熱度軌跡計算 (TF-IDF + 實體重疊)"]
    TRANS["增量離線雙語翻譯 (actions/cache 145MB Argos/OPUS-MT)"]
    BYOK["選配 BYOK / Ollama 深度研判層 (預設關閉，失敗自動退回)"]
    ALERT["五通道防洗版告警分發器 (60m 冷卻 + 位元組分批)"]
    BUILD["Vite + TypeScript 建置 (npm run build)"]
  end

  subgraph State["獨立 data 分支持久化 (防回滾 / 防 CDN 競態)"]
    NEWS["data/news.json (最新窗口 + 翻譯 + 聚類 + 評分拆解)"]
    MKTDATA["data/market.json (延遲行情 + 24h 變化)"]
    SEEN["data/seen_urls.json (ETag + 已抓 URL 雜湊防復活)"]
    ASTATE["data/alert_state.json (冷卻紀錄 + 推播稽核)"]
    ARCH["data/archive/YYYY-MM.json (滾動封存保永久連結)"]
  end

  subgraph Delivery["輸出與擴充端"]
    PAGES["GitHub Pages 深色戰情室 (Web / Mobile)"]
    FEEDS["靜態 RSS / Atom / JSON Feed / OPML / sitemap"]
    CH["Telegram / Discord / Slack / ntfy / Bark / Email / 飛書 / 釘釘 / 企微"]
    FASTAPI["選配：FastAPI + MySQL 自架後端 (對齊 6 類與新 API)"]
    CF["選配：Cloudflare Workers 免費層 (真 5 分鐘低延遲 Cron + R2/KV)"]
  end

  RSS --> FETCH
  GDELT --> FETCH
  MKT --> FETCH
  SEEN --> FETCH
  FETCH --> NLP
  NLP --> CLUSTER
  CLUSTER --> TRANS
  TRANS --> BYOK
  BYOK --> NEWS
  BYOK --> ARCH
  FETCH --> MKTDATA
  FETCH --> SEEN
  NEWS --> ALERT
  ASTATE --> ALERT
  ALERT --> ASTATE
  ALERT --> CH
  NEWS --> BUILD
  MKTDATA --> BUILD
  BUILD --> PAGES
  BUILD --> FEEDS
  NEWS -.-> FASTAPI
  CF -.->|"可選替代高頻排程"| FETCH
```

### 4.2 單輪 5 分鐘執行時序與防資料遺失設計

```mermaid
sequenceDiagram
  participant Cron as GitHub Actions Cron (*/5)
  participant Data as "data" 分支 (Git State)
  participant Net as RSS / 市場快照源
  participant Cache as actions/cache (Argos 145MB)
  participant Notify as 5 大告警通道
  participant Pages as GitHub Pages

  Cron->>Data: checkout 獨立 data 分支 (取得 news/seen/alert_state)
  Cron->>Net: 攜帶 ETag / If-Modified-Since 抓取本輪到期來源
  Net-->>Cron: 304 Not Modified 或最新 RSS 條目
  Cron->>Cron: 以 seen_urls.json 預過濾已知 URL (僅抓新文正文)
  Cron->>Cron: 執行 6 類分類、美港股代碼、地緣實體、事件聚類與綜合評分
  Cron->>Cache: 載入快取的 Argos en_zh / zh_en 模型
  Cron->>Cron: 僅對新文章或 source_hash 變更項目做增量離線翻譯
  Cron->>Net: 抓取延遲公開市場快照寫入 market.json
  Cron->>Notify: P0 立即推播；P1/追蹤標的經 60m 冷卻檢查後路由推送
  Cron->>Data: 寫回更新後狀態 (原子提交；若全來源失敗則中止覆蓋並標紅燈)
  Cron->>Pages: 執行 npm run build 並 deploy-pages
```

### 4.3 獨立 `data` 分支狀態檔契約

1. **`data/news.json`**：前端主資料檔（保留最近 200–300 個事件叢集，控制體積於 ~500 KB gzip 內，載入極速）。每筆新增：
   - `desk`：6 大垂直頻道之一（`us-stocks`、`hk-stocks`、`macro-cb`、`geopolitics`、`semis-ai`、`commodities`）。
   - `score_breakdown`：`{ total, severity, convergence, velocity, recency }` 供前端透明顯示。
   - `heat_history`：`[{ t, outlets, mentions }]`（過去 24 小時每小時／每 15 分鐘聚合，供 sparkline 繪圖）。
   - `cluster_sources`：同事件所有媒體報導清單（含標題、URL、媒體名、抓取時間、語系）。
   - `regions`：標準化 ISO 國家／區域代碼（如 `US`, `HK`, `CN`, `TW`, `JP`, `EU`, `ME`, `UA`），驅動 2D 地圖。
   - `translations`：`{ "zh-Hant": { title, summary_bullets, source_hash, is_machine }, "en": { ... } }`。
2. **`data/market.json`**：延遲公開市場快照，含 `as_of`、`delay_note`、`indices`（HSI, HSTECH, SPX, NDX, VIX, DXY, US10Y）、`commodities`（XAU/黃金、WTI/Brent 原油、銅）與 `focus_tickers`（美股與港股焦點權值股漲跌幅），以及與新聞聯動的 `news_count_24h` 與 `dominant_sentiment`。
3. **`data/seen_urls.json`**：記錄正規化 URL 雜湊、首次／最後出現時間、`etag`、`last_modified` 與來源連續失敗計數，徹底杜絕「截斷後舊文復活」與冗餘抓取。
4. **`data/alert_state.json`**：記錄每個事件叢集／規則上次推播時間戳、目標通道與 SHA-256 去重鍵，落實 60 分鐘冷卻。
5. **`data/archive/YYYY-MM.json`**：每月滾動封存超窗口舊新聞，前端存取舊 `#/news/{id}` 永久連結時可按需 lazy-load，不破壞分享連結。

### 4.4 解決 GitHub Actions 5 分鐘排程的工程對策

- **解決 60 天無活動自動停排程**：將最新狀態推送至獨立 `data` 分支（與 `main` 程式碼歷史分離，不污染開發紀錄），同時維持倉庫活躍；若部分 run 無新文章變更，則略過無意義部署（省 runner 時數）。
- **避免 `concurrency` 堆積**：改為分離群組，或將 `crawl` 設 `cancel-in-progress: false` 確保狀態寫入完整、把 `deploy` 設為最新狀態部署。
- **全面失敗保護（Fail-Closed）**：若 `feeds_ok == 0` 且無有效新報價，**禁止覆蓋既有 `news.json` / `market.json`**，並回傳非零 exit code 讓 Actions 標示紅燈，同時透過告警通道通知維運者。
- **選配升級路徑 — Cloudflare Workers 免費層**：GitHub Actions `*/5 * * * *` 受平台排隊影響常有數分鐘抖動。未來若需嚴格低延遲（準點 5 分鐘內），可將抓取器與推播器遷至 **Cloudflare Workers Cron Triggers + R2/KV（免費層）**，GitHub Pages 繼續託管純前端 `dist/`，並將 FastAPI 後端保留給需 MySQL 全文檢索或私有內網部署的進階使用者。

---

## 5. 垂直領域重構：六大戰情頻道、雙語情報源矩陣與可解釋排序

### 5.1 六大垂直戰情頻道（取代舊有 5 分類）

| 新頻道 Slug | 繁中名稱 | 英文名稱 | 涵蓋核心範圍 | 舊分類遷移映射 |
| --- | --- | --- | --- | --- |
| `us-stocks` | **美股** | US Stocks | 標普／納指／道瓊、美股財報、SEC 公告、併購、美股焦點權值股 | `Stock Market`（美股標的） |
| `hk-stocks` | **港股** | HK Stocks | 恆生／科指、中概股、港交所／證監會（SFC）公告、南向資金、中港企業財報 | `Stock Market`（港股／中概標的） |
| `macro-cb` | **央行宏觀** | Central Banks & Macro | Fed、ECB、BoE、BoJ、PBOC、HKMA 利率決議、CPI/非農/PMI、美債殖利率與匯率 | `Finance` |
| `geopolitics` | **地緣政治** | Geopolitics | 國際衝突、制裁與關稅、外交談判、航運咽喉、關鍵國家選舉與政經風險 | `Politics` + `Current Affairs` |
| `semis-ai` | **半導體AI** | Semiconductors & AI | 晶圓代工、GPU／AI 晶片、出口管制、雲端資本支出、大模型與前沿工程 | `Engineering`（科技／晶片／AI） |
| `commodities` | **大宗商品** | Commodities | 原油／天然氣、OPEC+、黃金／白銀、工業金屬（銅／鋰）、農產品與運價 | 原 `Finance` / `Current Affairs` 細分 |

**後端與測試遷移清單**：同步更新 `app/schemas.py`（`Category` enum）、`app/processor.py`（權重表與關鍵字詞庫）、`app/website.py`（路由與 `/changelog` manifest）、`app/i18n.py`、`scripts/migrate_*.py`（為既有 MySQL 紀錄提供非破壞性舊→新分類映射腳本），並更新 `tests/` 內的分類斷言。

### 5.2 強化版 `feeds.json` Schema 與候選雙語情報源矩陣

擴充 `FeedConfig` 欄位：`name`, `media_name`, `url`, `desk_hint`, `lang` (`en`/`zh-Hant`/`zh-Hans`), `region` (`US`/`HK`/`APAC`/`EU`/`GLOBAL`), `tier` (`fast`=5m, `std`=15m, `slow`=60m), `paywalled` (`bool`), `enabled` (`bool`)。

| 頻道 | 建議接入之免費、合規、低防爬公開 RSS 候選（正式寫入前須經 `newswire-feed-onboarder` 實測） | 頻率分層 |
| --- | --- | --- |
| **美股 (`us-stocks`)** | CNBC Top News / Markets RSS、MarketWatch Top Stories / Pulse、Yahoo Finance RSS、SEC EDGAR Current Filings Atom、Google News RSS（焦點美股主題） | `fast` (5m) |
| **港股 (`hk-stocks`)** | 香港政府新聞網財經、RTHK 財經中文、經濟通／AAStocks 公開 RSS（或選配自架 RSSHub 適配器）、HKEX／SFC 公告 RSS、Google News 港股／恆指繁中查詢 | `fast` (5m) |
| **央行宏觀 (`macro-cb`)** | Federal Reserve Press Releases、ECB Press Releases、Bank of England News、Bank of Japan What's New、HKMA Press Releases、BBC Business、BLS/FRED 日曆 RSS | `fast`–`std` (5–15m) |
| **地緣政治 (`geopolitics`)** | BBC World / Politics、Al Jazeera English、NHK World、DW World、GDELT Doc API / 事件查詢、CNA 中央社國際繁中 | `fast` (5m) |
| **半導體AI (`semis-ai`)** | TechCrunch AI、Ars Technica、The Verge Tech、IEEE Spectrum、SemiEngineering、ScienceDaily Computers/Energy、OpenAI/NVIDIA 官方 Blog RSS | `std`–`slow` (15–60m) |
| **大宗商品 (`commodities`)** | OilPrice.com RSS、EIA Today in Energy、Mining.com、Reuters/CNBC Commodities via Google News RSS、Investing Commodities（須實測 robots） | `std` (15m) |

> **合規與防漏失原則**：對 `paywalled: true` 或回傳 403 的來源（如原有 FT Markets），不再將其作為該頻道唯一來源，並允許在標明「`content_origin: rss_short`」前提下以標題＋摘錄參與聚類佐證，避免靜默丟失重要快訊。`canonical_url()` 擴充移除 `at_medium`、`at_campaign`、`syn-*`、`ref`、`ocid` 等常見追蹤參數。

### 5.3 可解釋「綜合優先級 × 跨源熱度」排序公式

主資訊流預設依 **Composite War-Room Score（0–100）** 降序排列，同時保留頂部一鍵切換「**純時間序 (`fetched_at DESC`)**」：

$$\text{Score} = \left( S_{\text{sev}} + C_{\text{outlet}} + V_{\text{24h}} \right) \times D_{\text{time}}$$

- **嚴重度基底 $S_{\text{sev}}$**：`P0 = 55`、`P1 = 38`、`P2 = 20`、`P3 = 8`（修正舊版 P0 過窄、P1 漏央行、P2 過度擁擠的問題，加入系統性崩盤、主權違約、緊急升／降息與港美重磅財報規則）。
- **跨來源聚類加分 $C_{\text{outlet}}$**：同事件獨立媒體數 `min((unique_outlets - 1) × 8, 25)`，避免單一媒體洗版。
- **24 小時熱度增幅 $V_{\text{24h}}$**：關聯實體／代碼於近 3 小時相對前 21 小時的提及加速度，上限 `20` 分。
- **時間衰減因子 $D_{\text{time}}$**：半衰期 12 小時之溫和指數衰減 $\exp(-\lambda \cdot \text{hours})$（P0 在前 4 小時鎖定 `1.0` 不衰減），確保突發不被陳舊高分新聞蓋住。
- **UI 透明度**：每張卡片提供精簡分數膠囊（例：`82`），點擊或懸停展開拆解（`P1 38 + 3源 16 + 熱度 14 × 時效 1.0`）。

---

## 6. 五大核心融合模組詳細設計

### 模組 A：美股／港股與宏觀異動雷達（Finance Radar）
- **資料來源**：新增 `scripts/fetch_market_snapshot.py`，每 5 分鐘抓取免費公開延遲報價來源（如 `yfinance` / Stooq / FRED 公開 CSV，含優雅失敗回退與 `stale` 標記），輸出 `data/market.json`。
- **監控標的清單**：
  - 指標與債匯：`^HSI`（恆指）、`^HSTECH`（恆科）、`^GSPC`（標普）、`^NDX`（納指 100）、`^VIX`（恐慌指數）、`DX-Y.NYB`（美元指數）、`^TNX`（10Y 美債殖利率）。
  - 商品：`GC=F`（黃金）、`CL=F`（WTI 原油）、`BZ=F`（Brent）、`HG=F`（銅）。
  - 焦點個股（可於 `config/watchlist.json` 自訂）：美股 `NVDA`、`MSFT`、`AAPL`、`TSM`、`AVGO`、`AMZN`、`META`、`GOOGL`、`AMD`；港股 `0700.HK`、`9988.HK`、`3690.HK`、`1810.HK`、`0941.HK`、`1299.HK`、`0005.HK`。
- **與新聞雙向聯動**：擴充 `app/processor.py` 代碼正則支援港股（`0700.HK` / `HK:0700`）、美股與 ≥ 60 家重點企業；點擊頂部行情條任一標的即過濾出關聯新聞，並在異常漲跌（如單日 `≥ 3%` 或 VIX `≥ 25`）時亮起異常邊框。明示「延遲報價僅供參考，非投資建議」。

### 模組 B：輕量 2D 地緣政治熱點地圖與區域風險指標
- **零 API 費用實作**：內嵌精簡版 `world-atlas/countries-110m.json`（TopoJSON 壓縮後僅 ~30–50 KB）搭配 `d3-geo` 或純 Canvas/SVG 渲染深色底圖，完全不呼叫 Google Maps / Mapbox API。
- **區域風險指標（簡化版 CII）**：參考 WorldMonitor，按 ISO 國家／區域統計過去 24 小時關聯新聞的嚴重度加權分數（`P0=10, P1=5, P2=2, P3=1`）與前 24 小時差值（Δ）。
- **互動體驗**：熱點區域呈現翡翠綠（平穩）→ 琥珀（升溫）→ 警示紅（衝突／重大風險）著色與脈衝點；點擊國家或熱點直接連動過濾中央新聞流與右側指標，提供「重設全球視角」按鈕。

### 模組 C：跨來源熱度軌跡與多媒體事件聚類
- **強化聚類演算法**：修正 `scripts/crawl_static_news.py` 與 `app/deduplicator.py` 簽章飄移，改用「**統一標題＋首段正規化小寫 + `sublinear_tf=True` TF-IDF**」搭配「**關鍵實體／代碼重疊輔助判定**」，並將跨語系（英文與繁中）同一重大標的事件納入較寬鬆的候選配對。
- **24h 熱度軌跡折線圖（Sparkline）**：參考 TrendRadar，記錄前 20 大主題與事件叢集的每小時／每 15 分鐘提及數於 `heat_history`，前端以輕量 SVG 折線圖繪製上升／下降箭頭與峰值提示。
- **多媒體聚類抽屜**：參考 Ground News，在新聞卡片顯示報導媒體數膠囊（如 `4 來源`），點擊展開水平／條列對照各媒體標題、語系、抓取時間與原始連結，讓讀者一眼看清多方說法。

### 模組 D：靜態站完整離線雙語翻譯
- **修復模型載點與 Bug**：
  1. 將 [`scripts/translation_models.json`](../scripts/translation_models.json) 主要下載 `url` 改回官方 `https://argos-net.com/v1/...`（保留上游 SHA-256 校驗）。
  2. 修正 [`app/offline_translation.py:91`](../app/offline_translation.py) 英文分支 `_CJK.search(text)` 誤觸問題，改採對稱的 `_cjk_dominant()` 比例判斷，並強化超過 512 token 時的分段翻譯不整篇失敗。
- **GitHub Actions 增量翻譯**：
  - `scripts/requirements-crawler.txt` 新增 `ctranslate2`、`sentencepiece`、`opencc-python-reimplemented`。
  - 使用 `actions/cache@v4` 快取 145 MB Argos 模型目錄（key 綁定 `scripts/translation_models.json` 雜湊）。
  - 每輪僅翻譯**新入庫或 `source_hash` 變更**的文章（通常 0–5 篇，耗時約 2–8 秒）；未及翻譯者先標 `pending` 並留待下輪補齊，不阻塞部署。
- **前端雙語體驗**：切換「繁中 / EN」同步切換介面、標題與三點摘要，明確標示「離線機器翻譯」，詳情與聚類抽屜支援 `<details>` 一鍵「查看原文」。

### 模組 E：五通道零成本即時告警分發器與防洗版治理
新增 `scripts/dispatch_alerts.py` 與 `config/alerts.yaml`（憑證全數存於 GitHub Secrets，絕不進版控）：

| 通道 | 成本 | 設定 Secret | 分批與格式對策 |
| --- | --- | --- | --- |
| **Telegram Bot** | 免費 | `TG_BOT_TOKEN`, `TG_CHAT_ID` | HTML/MarkdownV2 跳脫，單則上限 4,096 字元；P0 響鈴、P1 可靜音 |
| **Discord / Slack Webhook** | 免費 | `DISCORD_WEBHOOK_URL`, `SLACK_WEBHOOK_URL` | Embed 卡片依嚴重度上色，支援按頻道分路由（如 `#p0-breaking`, `#hk-us-stocks`） |
| **ntfy / Bark** | 免費 | `NTFY_TOPIC_URL`, `BARK_KEY` | 原生手機推播，P0 設 `priority: urgent` |
| **Email 早晚報** | 免費額度 | `SMTP_*` 或 `RESEND_API_KEY`, `ALERT_EMAIL_TO` | 僅定時發送 HTML 摘要（早 08:30 HKT / 晚 20:30 HKT），控制體積 < 90KB 防 Gmail 截斷 |
| **飛書 / 釘釘 / 企業微信** | 免費 | `FEISHU_WEBHOOK`, `DINGTALK_WEBHOOK`, `WECOM_WEBHOOK` | 借鑑 TrendRadar 自動按位元組限制分批（飛書 30KB / 釘釘 20KB） |

**防洗版治理規則（預設）**：
1. **P0 重大突發**：命中後立即推播至全部已啟用即時通道（同事件僅一次，重大升級才重推）。
2. **P1 與追蹤標的／關鍵字**：套用 **60 分鐘同事件冷卻窗**（`data/alert_state.json`），並按 `desk` 路由至對應子頻道。
3. **P2 / P3 一般更新**：不發即時通知，統一匯整進每日港美股盤前／盤後 Email 或 Telegram 定時簡報。
4. **維運告警**：連續 3 輪 `feeds_ok == 0` 或單一核心來源連續失敗 ≥ 6 輪時，推播維運告警至管理員通道。

### 選配擴充層：BYOK / 本地 Ollama（`AIProvider` 抽象）
- 預設 `AI_PROVIDER=none`（100% 離線規則運行）。
- 定義統一介面 `enrich_cluster(cluster) -> BriefingEnrichment`，允許進階使用者在 GitHub Secrets 設定 `AI_PROVIDER`（如 `openai_compatible` / `gemini` / `ollama`）與 `AI_API_KEY`，解鎖跨文章深度研判、盤前／盤後總結與更精準情緒判讀；**任何逾時、限額或 JSON 驗證失敗一律自動降級回離線規則結果**。

---

## 7. Vite + TypeScript 深色戰情室前端架構

### 7.1 建議目錄結構（`web/`）

```text
web/
├── package.json              # vite, typescript, d3-geo, topojson-client, world-atlas
├── tsconfig.json             # strict mode
├── vite.config.ts            # base: '/newswire/'，輸出至 dist/
├── index.html                # 極簡入口殼層
└── src/
    ├── main.ts               # 啟動、Hash/Query 狀態同步（修復返回鍵分類卡住 bug）
    ├── styles/
    │   ├── tokens.css        # 深色戰情室色票（延續翡翠綠品牌識別）
    │   └── layout.css        # 多面板響應式 Grid 與 44px 觸控規範
    ├── data/
    │   ├── types.ts          # 與 news.json / market.json 對齊的 TypeScript 契約
    │   ├── client.ts         # 定時重載、archive 按需載入、stale 偵測
    │   ├── i18n.ts           # 單一來源繁英字典（不再與 SSR 各自漂移）
    │   └── releases.ts       # 由 docs/CHANGELOG 或單一 JSON 匯入版本歷程
    ├── state/
    │   └── store.ts          # URL 雙向綁定（desk/importance/tag/region/q/sort/lang/page）
    ├── utils/
    │   ├── security.ts       # safeHttpUrl() + 嚴格 DOM escaping（零 innerHTML 注入）
    │   ├── scoring.ts        # 綜合熱度顯示拆解格式化
    │   └── storage.ts        # localStorage（語言、書籤、已讀、追蹤標的、檢視偏好）
    └── components/
        ├── MarketStrip.ts    # 頂部滾動指數／殖利率／商品／焦點股條
        ├── HeaderNav.ts      # 品牌、6 大戰情頻道 + 版本歷程 + 搜尋 + 語言／設定
        ├── GeoMapPanel.ts    # 2D SVG/Canvas 地緣熱點地圖與區域風險列表
        ├── HeatChart.ts      # 24h 熱度軌跡 sparkline 與趨勢榜
        ├── FeedStream.ts     # 綜合熱度 / 純時間序切換流、分數拆解、聚類展開抽屜
        ├── DetailDrawer.ts   # 文章詳情、雙語「查看原文」抽屜、來源對照、複製連結
        ├── RadarSidebar.ts   # 股市／宏觀異動雷達 + 爬蟲來源健康燈號 + 5m 倒數
        ├── ChangelogView.ts  # 保留並強化既有「版本歷程」時間軸
        └── ShortcutsModal.ts # j/k/o/s///Esc/? 快捷鍵說明
```

### 7.2 深色戰情室視覺與版面規範
- **色票延續 NewsWire 識別**：背景採深炭黑／黑曜石分層（`--bg: #0b1011`、`--panel: #12191b`、`--panel-elev: #172124`、`--border: #253336`）；保留並提亮翡翠綠品牌主色（`--jade: #2dd4a8` / `#216c53`）；語意狀態色採高對比無刺眼色（利多 `#2dd4a8`、利空 `#f06a6a`、警示 P0 `#ff5c5c`、重要 P1 `#f5b14c`、一般 `#7ea1a8`）。字體沿用 `Newsreader`（標題/強調）、無襯線中文（內文）與等寬 `tabular-nums`（報價、時間、分數）。
- **桌面三欄高密度佈局（≥ 1280px）**：
  - **Top Sticky Strip**：即時延遲市場指標條（HSI、HSTECH、SPX、NDX、VIX、US10Y、Gold、WTI）＋最後爬蟲時間與紅／綠健康燈。
  - **Nav Bar**：品牌＋6 大垂直戰情頻道＋`版本歷程`＋排序切換（`熱度優先` / `時間序`）＋繁中/EN＋快捷鍵 `?`。
  - **Left Rail（24%）**：2D 地緣熱點地圖、區域風險排名（24h Δ）、24h 熱度軌跡榜。
  - **Center Stream（48%）**：高密度情報快訊流（含 P0/P1 左色條、分數拆解膠囊、多來源聚類展開、雙語標題與三點摘要）。
  - **Right Rail（28%）**：美港股焦點異動雷達、央行事件倒數／情緒統計、爬蟲來源狀態與 5 分鐘倒數。
- **平板與手機適配**：`< 1024px` 切換為分頁式面板（`快訊` / `地圖` / `雷達` / `來源`），所有按鈕與標籤符合 ≥ 44px 觸控高度，支援 `prefers-reduced-motion`。
- **安全與相容紅線**：持續禁絕 Manus 相關網域與連結、保留 GitHub 專案入口、所有外部來源 URL 皆經 `safeHttpUrl()` 驗證並加上 `rel="noopener noreferrer"`。

---

## 8. 六大專案專屬 Agent Skills 設計規格

參考 `Thysrael/Horizon` 的最佳實踐，將 Skill 納入專案版本控管於 **`.agents/skills/<name>/SKILL.md`**，讓任何開啟本倉庫的 AI Agent（包含 Antigravity）都能按一致流程協作；個人常用者亦可透過 `save_skill` 同步至全域 Skill。

```text
.agents/skills/
├── newswire-feed-onboarder/SKILL.md     # + scripts/probe_feed.py
├── newswire-crawler-doctor/SKILL.md     # + scripts/diagnose_pipeline.py
├── newswire-nlp-calibrator/SKILL.md     # + scripts/sample_audit.py
├── newswire-warroom-ui/SKILL.md         # + references/design-tokens.md
├── newswire-release-ship/SKILL.md       # + scripts/preflight.py
└── newswire-intel-briefing/SKILL.md     # + references/briefing-template.md
```

### Skill 1：`newswire-feed-onboarder`（垂直情報源評測與接入）
- **Frontmatter description**：評測候選美股、港股、央行宏觀、地緣政治、半導體 AI 與大宗商品 RSS/Atom 來源的合規性、穩定度與三點摘要通過率，安全更新 `feeds.json` 與 `SOURCES.md`。
- **觸發情境**：「幫我新增香港財經 RSS」「把 Fed / SEC 公告加進來」「替換常 403 的新聞來源」。
- **附帶資源**：`scripts/probe_feed.py`（測試 HTTP 狀態、回應體積、`robots.txt`、是否 403 付費牆、條目數、追蹤參數、`analyze_locally()` 三點摘要通過率與 6 類命中分佈）。
- **核心流程**：執行探測腳本 → 檢視 robots／授權／低頻分層（`fast`/`std`/`slow`）→ 產出評估表請使用者確認 → 寫入 `feeds.json`（含 `lang`/`region`/`tier`/`paywalled`）→ 更新 `SOURCES.md` → 跑 `pytest` 驗證設定 schema。
- **驗證與護欄**：絕不繞過付費牆、CAPTCHA 或 `robots.txt`；對 `paywalled: true` 來源必標記並確認不會覆蓋該頻道唯一健康來源。

### Skill 2：`newswire-crawler-doctor`（管線、狀態分支與告警健檢）
- **Frontmatter description**：診斷 GitHub Actions 5 分鐘爬蟲失敗、`data` 分支狀態完整性、`market.json` 報價源健康度與 5 大告警通道連通性。
- **觸發情境**：「新聞沒更新」「檢查 Actions 為何失敗」「測試 Telegram / Discord 告警」「確認有沒有舊新聞復活」。
- **附帶資源**：`scripts/diagnose_pipeline.py`（檢查 `data` 分支最新 commit、`news.json` schema 與文章數曲線、`seen_urls.json` 重複／回滾風險、`market.json` 延遲時間、連續失敗來源）。
- **核心流程**：透過 `gh run list` / `gh run view --log-failed` 收集近期失敗紀錄 → 執行狀態診斷腳本 → 區分瞬時網路錯誤、網站改版 403、CDN 快取衝突或規則過濾異常 → 提出最小修復 PR（含測試）→ 可選對單一測試通道發送 dry-run 驗證。
- **驗證與護欄**：嚴禁印出或記錄任何 GitHub Secrets / Bot Token / Webhook URL；絕不強行以 9 筆種子檔覆蓋線上 `data` 分支。

### Skill 3：`newswire-nlp-calibrator`（規則 NLP、代碼與評分校準）
- **Frontmatter description**：抽樣稽核最新抓到的新聞，校準 6 類分類詞庫、美港股代碼與企業實體表、P0–P3 嚴重度門檻、綜合熱度權重與離線翻譯語系判斷，並補齊回歸測試。
- **觸發情境**：「很多港股沒標出代碼」「P2 新聞太多」「這篇重要央行決議應該要 P1」「補英文新聞動詞」。
- **附帶資源**：`scripts/sample_audit.py`（統計最新 `news.json` 的 6 類分佈、P0–P3 比例、被跳過的原因 Top 20、`sub_tags` 簡繁殘留與未辨識標的）。
- **核心流程**：執行抽樣審計 → 定位誤判案例並補充詞庫／正則（保持否定與推測防護）→ 在 `tests/test_processor.py` 與 `tests/test_offline_translation.py` 新增回歸案例 → 重跑離線測試對比前後分佈。
- **驗證與護欄**：不得為硬塞三點摘要而捏造句子；任何嚴重度規則改動須同時驗證否定句（如「否認入侵」、「rumor of rate cut」）不會誤升 P0/P1。

### Skill 4：`newswire-warroom-ui`（Vite + TypeScript 深色戰情室開發）
- **Frontmatter description**：規範並加速 `web/` 下 Vite + TypeScript 深色高密度戰情室開發，涵蓋設計色票、2D 地圖、熱度折線圖、聚類抽屜、雙語與原文切換、安全性與效能檢查。
- **觸發情境**：「調整戰情室地圖面板」「新增美股異常雷達卡片」「修復手機版排版」「加入快捷鍵」。
- **附帶資源**：`references/design-tokens.md`（深色色票、字體與間距標準、44px 觸控規範、面板狀態空白／錯誤／stale 處理準則）。
- **核心流程**：檢查目標元件與 `types.ts` 契約 → 使用安全 DOM API 與 `safeHttpUrl()` 實作 → 同時支援 `zh-Hant` / `en` 字典與 URL 狀態同步 → 執行 `tsc --noEmit && npm run build` → 檢查無 Manus 連結、桌機／手機響應式與 `prefers-reduced-motion`。
- **驗證與護欄**：禁止未經清洗的 `innerHTML` 插入外部新聞標題或網址；外部連結一律強制 `target="_blank" rel="noopener noreferrer"`；不得移除「版本歷程」頁籤或「純時間序」切換按鈕。

### Skill 5：`newswire-release-ship`（全套驗證、版本歷程與上線發佈）
- **Frontmatter description**：執行 NewsWire 上線前完整驗證（pytest、TypeScript、Vite build、無 Manus 契約與 Secret 掃描），同步更新版本歷程資料與 `TODO.md`，並追蹤 GitHub Pages 部署結果。
- **觸發情境**：「幫我發版」「檢查是否可以上線」「更新版本歷程並部署」。
- **附帶資源**：`scripts/preflight.py`（整合無 Manus 網址掃描、`feeds.json` schema 檢查、靜態資料契約檢查與版號一致性比對）。
- **核心流程**：執行 `preflight.py` + `pytest` + `web/` 的 `tsc && npm run build` → 依本次 commits 同步更新單一來源 `releases.json`（驅動「版本歷程」頁籤）與 `TODO.md` → 確認 diff 乾淨且無憑證洩漏 → 依使用者指示提交 PR 或發布並透過 `gh run watch` 確認 Actions 部署成功。
- **驗證與護欄**：未獲得明確指示前不強推 `main`、不自動建立公開 Release 通知；任一測試或安全性檢查失敗即中止發版流程。

### Skill 6：`newswire-intel-briefing`（零額外 API 費戰情簡報生成）
- **Frontmatter description**：直接讀取最新 `data/news.json` 與 `data/market.json`，運用當前 AI Agent 本身的能力（零額外付費 API）產出繁中／英文港美股盤前盤後簡報或地緣風險專題報告。
- **觸發情境**：「整理今天的港美股盤前簡報」「分析目前最值得關注的 3 個地緣風險」「比對這兩則半導體新聞的多方說法」。
- **附帶資源**：`references/briefing-template.md`（盤前／盤後／突發專題標準格式：市場快照表 → P0/P1 核心事件 → 多源角度差異 → 關聯標的與監控重點 → 原始來源清單）。
- **核心流程**：讀取最新 `data/news.json`、`data/market.json`（必要時載入 `archive/`）→ 核對資料時間戳與 `delay_note` → 只依據來源報導與快照數字撰寫，區分「已確認事實」與「市場預期／推測」→ 附上每條結論對應的原始媒體連結與 `#/news/{id}` → 輸出 Markdown 或 Artifact。
- **驗證與護欄**：不呼叫任何外部付費 LLM API；不輸出投資買賣建議；若市場資料為 `stale` 或新聞來自 `rss_short`，必於開頭顯著標示。

---

## 9. 分階段實施路線圖與驗收門檻

### 階段總覽

| 階段 | 預估週期 | 核心交付物 | 同步建立之 Skill |
| --- | --- | --- | --- |
| **Phase 1：管線加固 × 垂直重構** | 第 1–2 週 | 獨立 `data` 分支防丟失、ETag + `known_urls` 預過濾、移除 `manuscdn` 改用 `argos-net.com` + `actions/cache` 增量雙語翻譯、6 大垂直頻道 schema + 擴充雙語 `feeds.json`、校準 NLP（動詞表／繁中標籤／美港股代碼／P0–P3／綜合熱度公式） | `newswire-feed-onboarder`、`newswire-crawler-doctor`、`newswire-nlp-calibrator` |
| **Phase 2：Vite + TS 深色戰情室** | 第 3–4 週 | 建立 `web/` 專案（深色多面板網格、頂部市場條 `data/market.json`、2D 地緣熱點地圖與區域風險 Δ、24h 熱度 sparkline 與聚類抽屜、雙語＋原文抽屜、URL 狀態同步、鍵盤快捷鍵、書籤／已讀、手機適配、保留「版本歷程」） | `newswire-warroom-ui`、`newswire-release-ship` |
| **Phase 3：五通道告警與後端對齊** | 第 5 週 | `scripts/dispatch_alerts.py` + `config/alerts.yaml`（Telegram / Discord / Slack / ntfy / Bark / Email 早晚報 / 飛書 / 釘釘 / 企微 + 60m 冷卻）；輸出靜態 RSS / Atom / JSON Feed / OPML / `sitemap.xml`；修復 FastAPI MySQL `tag_condition` 全表掃描、新增 `/api/news?lang=` 與泛型排程驗證、清除遺留 Manus 命名 | `newswire-intel-briefing` |
| **Phase 4（選配）：BYOK 與低延遲** | 視需求 | `AIProvider`（GitHub Secrets API Key / 本地 Ollama）深度研判擴充層；Cloudflare Workers Free Tier Cron + R2/KV 替代 5 分鐘排程消除 GitHub 排隊延遲 | 擴充既有 Skills |

### 關鍵驗收門檻

1. **管線零資料遺失**：模擬線上讀取失敗時，爬蟲必回傳非零狀態並保留舊資料，絕不回退 9 筆種子檔；重複執行兩輪無新新聞時，HTTP 篇文章下載數趨近 `0`（驗證 `ETag` 與 `seen_urls.json`）。
2. **離線雙語覆蓋率**：GitHub Pages 切換 `繁中` / `EN` 時，新入庫英文文章與中文文章皆顯示對應語言標題與 3 點摘要，且可展開「查看原文」；`scripts/translation_models.json` 不含任何舊 `manuscdn.com` URL。
3. **垂直品質指標**：6 大頻道均有 ≥ 2 個健康低防爬來源（`feeds_ok` 穩定率 ≥ 95%）；P0/P1/P2/P3 分佈不再 85% 擠於 P2；港股與美股重點標的代碼能正確標出並與 `market.json` 連動。
4. **前端品質與安全**：`tsc --noEmit && npm run build` 零錯誤、Lighthouse 行動版可讀性與觸控高度 ≥ 44px、返回首頁正確重設分類篩選、XSS 惡意標題與 `javascript:` 連結完全無法執行或點擊、零 Manus 連結。
5. **告警防洗版驗證**：同一個 P1 事件於 60 分鐘內連續重跑爬蟲僅推播 1 次；長訊息自動依通道位元組上限分批不報錯；無 Secret 時優雅跳過不影響網站部署。

### 主要風險與緩解措施

| 風險 | 等級 | 緩解措施 |
| --- | --- | --- |
| 免費公開行情源限流或格式變更 | 中 | 實作多備援 Provider 並保存最後成功 `market.json`，前端明示 `stale` 與延遲時間，絕不阻塞新聞流更新 |
| GitHub Actions `*/5` 排程排隊延遲 | 中 | 透過 ETag 預過濾把單輪耗時壓至 < 30 秒；若未來需要嚴格 5 分鐘準點，直接切換至 Phase 4 Cloudflare Workers 免費層 |
| `data` 分支體積長期膨脹 | 低 | 每月滾動切割 `data/archive/YYYY-MM.json`，僅保留精簡結構化欄位與摘要（不存全文 `content`） |
| 規則評分對地緣／股市突發誤報 P0 | 中 | P0 規則維持嚴格否定／推測過濾，搭配 `newswire-nlp-calibrator` 定期抽樣回歸測試，以及告警 60 分鐘冷卻窗 |
| 5 大推播通道憑證管理風險 | 高 | 全部金鑰嚴格存放於 GitHub Secrets／本地 `.env`，設定檔僅留占位變數，PR 檢查攔截任何誤提交憑證 |
