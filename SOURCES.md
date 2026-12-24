# RSS 來源矩陣與使用限制

NewsWire 自 Phase 1（`v2.0.0-alpha`）起，將資訊源重構為 **6 大垂直戰情頻道**（`US Stocks` 美股、`HK Stocks` 港股、`Central Banks & Macro` 央行宏觀、`Geopolitics` 地緣政治、`Semiconductors & AI` 半導體AI、`Commodities` 大宗商品），並擴充為 **16 個雙語公開 RSS／Atom 來源**，每個頻道皆配置至少 2 個非付費牆來源。

## 來源清單（對應 `feeds.json`）

| 戰情頻道 | 名稱 | 媒體 | 語系 | 區域 | 頻率分層 | 付費牆 |
| --- | --- | --- | --- | --- | --- | --- |
| 美股 (`US Stocks`) | `ft-markets` | Financial Times | `en` | `GLOBAL` | `fast` (5m) | 是（僅作輔助摘錄） |
| 美股 (`US Stocks`) | `cnbc-earnings` | CNBC | `en` | `US` | `fast` (5m) | 否 |
| 美股 (`US Stocks`) | `cnbc-markets` | CNBC | `en` | `US` | `fast` (5m) | 否 |
| 港股 (`HK Stocks`) | `rthk-finance-zh` | RTHK 香港電台 | `zh-Hant` | `HK` | `fast` (5m) | 否 |
| 港股 (`HK Stocks`) | `rthk-finance-en` | RTHK News | `en` | `HK` | `fast` (5m) | 否 |
| 央行宏觀 (`Central Banks & Macro`) | `bbc-business` | BBC News | `en` | `UK` | `fast` (5m) | 否 |
| 央行宏觀 (`Central Banks & Macro`) | `fed-press-releases` | Federal Reserve | `en` | `US` | `std` (15m) | 否 |
| 央行宏觀 (`Central Banks & Macro`) | `ecb-press` | European Central Bank | `en` | `EU` | `std` (15m) | 否 |
| 地緣政治 (`Geopolitics`) | `bbc-world` | BBC News | `en` | `GLOBAL` | `fast` (5m) | 否 |
| 地緣政治 (`Geopolitics`) | `bbc-politics` | BBC News | `en` | `UK` | `fast` (5m) | 否 |
| 地緣政治 (`Geopolitics`) | `aljazeera-all` | Al Jazeera | `en` | `ME` | `fast` (5m) | 否 |
| 地緣政治 (`Geopolitics`) | `cna-international-zh` | 中央社 CNA | `zh-Hant` | `TW` | `std` (15m) | 否 |
| 半導體AI (`Semiconductors & AI`) | `ars-technica` | Ars Technica | `en` | `US` | `std` (15m) | 否 |
| 半導體AI (`Semiconductors & AI`) | `sciencedaily-computers` | ScienceDaily | `en` | `GLOBAL` | `slow` (60m) | 否 |
| 大宗商品 (`Commodities`) | `oilprice-news` | OilPrice.com | `en` | `GLOBAL` | `std` (15m) | 否 |
| 大宗商品 (`Commodities`) | `rigzone-news` | Rigzone | `en` | `GLOBAL` | `std` (15m) | 否 |

## 已替換／拒絕候選來源紀錄

| 來源 | 結果 | 原因 |
| --- | --- | --- |
| `yahoo-finance-top` (`finance.yahoo.com/news/rssindex`) | 已替換 | 實抓回傳 `HTTP 404 Not Found`（改用 `cnbc-earnings`） |
| `mining-com` (`mining.com/feed/`) | 已替換 | 實抓回傳 `HTTP 403 Forbidden`（改用 `rigzone-news`） |
| `gnews-us-stocks` / `gnews-hk-stocks-zh` (`news.google.com/rss/*`) | 已替換 | 連結為不透明 JS 轉址且無足夠摘要文字，實際產出 0 則（改用 `cnbc-markets` 與 `rthk-finance-en`） |
| `eia-today` (`eia.gov/rss/todayinenergy.xml`) | 暫不納入 | 受 Akamai 防護，實測出現 `503`／逾時不穩定 |
| `scmp-markets` (`scmp.com/rss/95/feed`) | 拒絕 | 實際內容多為體育新聞且內文抓取回傳 `403` |
| `mw-topstories` (MarketWatch) | 拒絕 | `robots.txt` 不允許抓取內文 |
| `kitco-news` / `mingpao-fin` / `agweb` | 拒絕 | 探測回傳 `HTTP 403` / `404` |

## 合規與使用原則

1. `feeds.json` 的 `category_hint` 僅作為來源管理與頻率參考；實際文章分類一律由 `app/processor.py` 依新聞內文決定。
2. 系統嚴格遵守 `robots.txt`、`ETag`／`If-Modified-Since` 條件式請求與公網 SSRF 檢查；**不登入、不繞過付費牆或防爬驗證**。
3. 公開列表與靜態 `data/news.json` 不輸出全文 `content`（`PUBLIC_FULL_TEXT=false`）；僅提供三點客觀摘要、去重來源清單與原始報導連結。
4. 追蹤參數（`utm_*`、`syn-*`、`at_*`、`fbclid`、`gclid`、`ref`、`ocid`）將於正規化階段自動移除，維持連結整潔與去重準確。
5. 商用前應逐一確認各媒體授權、擷取頻率與資料保存政策；本專案展示資料不構成商用授權或投資建議。
6. 後續新增或替換來源請使用 `.agents/skills/newswire-feed-onboarder/SKILL.md` 執行探測與評估。

**References**

- BBC News RSS: https://www.bbc.co.uk/news/10628494
- ScienceDaily RSS: https://www.sciencedaily.com/newsfeeds.htm
- Financial Times RSS: https://help.ft.com/faq/email-alerts-and-contact-preferences/what-is-myft-rss-feed/
- CNBC RSS: https://www.cnbc.com/rss-feeds/
- Federal Reserve Feeds: https://www.federalreserve.gov/feeds/feeds.htm
- European Central Bank RSS: https://www.ecb.europa.eu/home/html/rss.en.html
- RTHK RSS: https://rthk.hk/about/rss.htm
- Rigzone RSS: https://www.rigzone.com/news/rss/
