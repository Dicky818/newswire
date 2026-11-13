# RSS 來源與使用限制

BBC 官方 RSS 說明提供 Politics、Business 與 World 等頻道，要求清楚標示 BBC News 並遵守其使用條款。[1] ScienceDaily 官方目錄明列 Construction 與 Engineering RSS；它允許有署名與連結的 RSS 整合，但不允許因此公開轉載全文。[2] Financial Times 官方說明提供 RSS 訂閱，其 Markets 公開 RSS 在本次現場可正常解析；RSS 可讀不等於取得文章或商業轉載授權。[3] [4]

本次候選 CNBC feed 回傳 403。Investing.com feed 雖可解析，但前兩篇沒有 RSS 摘要，且 robots 不允許正文擷取，因此系統正確跳過空內容，最後改用有摘要的 FT Markets。MarketWatch MarketPulse 候選最新條目已過時，未採用。`demo/feed_verification.json` 保存最終五個預設來源的現場可讀性檢查，`fetch_result.json` 保留第一次嘗試的真實失敗，`fetch_final_result.json` 保存最終設定的抓取結果。

`feeds.json` 的 `category_hint` 只用於管理來源，不會決定文章分類。Business 與 Markets 頻道仍可能包含政治或其他內容，實際分類必須依新聞重心決定。來源廣泛、內容混雜的情況不能靠頻道名稱解決。

正文抓取供本地分析使用，系統尊重 robots.txt 並在不允許或無法取得時退回 RSS，不登入或繞過付費牆。公開列表不輸出正文；詳細接口在 `PUBLIC_FULL_TEXT=false`（預設）時將正文置空，只提供摘要與原文連結。商用前應逐一確認各媒體授權、擷取頻率與資料保存政策；必要時更換為已取得授權的來源。本演示不是商用內容授權，也不应將演示資料視為已獲獨立查核的新聞事實。

**References**

[1]: https://www.bbc.co.uk/news/10628494 "BBC News feeds and attribution requirements"
[2]: https://www.sciencedaily.com/newsfeeds.htm "ScienceDaily RSS feeds and syndication restrictions"
[3]: https://help.ft.com/faq/email-alerts-and-contact-preferences/what-is-myft-rss-feed/ "Financial Times official RSS help"
[4]: https://www.ft.com/markets?format=rss "Financial Times Markets public RSS"
