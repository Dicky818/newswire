"""Local UI copy and read-only application of fresh article translations.

No network, model calls, eval, or database writes. Cached values are plain
strings: Jinja's normal autoescaping must remain enabled at the render boundary.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

DEFAULT_LANG = "zh-Hant"
LANGUAGES = (DEFAULT_LANG, "en")
COOKIE_NAME = "newswire_lang"
OG_LOCALES = {"zh-Hant": "zh_TW", "en": "en_US"}

# Every key has both translations; backend enum and search values are untouched.
MESSAGES = {
    "description": ("以來源為本的即時新聞戰情室，涵蓋美股、港股、央行宏觀、地緣政治、半導體AI與大宗商品。核心不呼叫外部付費大型語言模型 API。", "A source-based real-time news briefing covering US Stocks, HK Stocks, Central Banks & Macro, Geopolitics, Semiconductors & AI, and Commodities. No external paid LLM API."),
    "category_description": ("{category}新聞、附來源連結的摘要與可解釋排序簡報。", "{category} news, source-linked summaries and an explainable briefing."),
    "about_description": ("認識 NewsWire：涵蓋美股、港股、央行宏觀、地緣政治、半導體AI與大宗商品，附來源連結與離線雙語處理。", "How NewsWire works: source-linked analysis across US Stocks, HK Stocks, Central Banks & Macro, Geopolitics, Semiconductors & AI, and Commodities."),
    "latest": ("最新簡報", "Latest briefing"),
    "approach": ("編輯理念", "Our approach"),
    "skip": ("跳至主要內容", "Skip to content"),
    "public_wire": ("開放新聞專線", "The public wire"),
    "edition_note": ("依時間排序，向所有人開放。", "Ordered by time. Open to everyone."),
    "home_label": ("NewsWire 首頁", "NewsWire home"),
    "tagline": ("看新聞，不看演算法。", "The news. Not the algorithm."),
    "news_line": ("看新聞。", "The news."),
    "algorithm_line": ("不看演算法。", "Not the algorithm."),
    "language_label": ("閱讀語言", "Reading language"),
    "categories_label": ("新聞分類", "News categories"),
    "all_news": ("全部新聞", "All news"),
    "category.US Stocks": ("美股", "US Stocks"),
    "category.HK Stocks": ("港股", "HK Stocks"),
    "category.Central Banks & Macro": ("央行宏觀", "Central Banks & Macro"),
    "category.Geopolitics": ("地緣政治", "Geopolitics"),
    "category.Semiconductors & AI": ("半導體AI", "Semiconductors & AI"),
    "category.Commodities": ("大宗商品", "Commodities"),
    "changelog": ("版本歷程", "Version history"),
    "changelog_description": ("NewsWire 版本演進、功能更新紀錄與專案里程碑。", "NewsWire release history, feature milestones and project updates."),
    "changelog_lede": ("記錄 NewsWire 從初始 RSS 聚合架構、離線雙語處理到 GitHub Pages 每 5 分鐘自動爬蟲的完整演進。", "Chronological milestones from initial RSS aggregation and offline bilingual processing to GitHub Pages with 5-minute automated crawling."),
    "footer_note": ("附來源連結・非個人化・時間均為 UTC。", "Source-linked. Non-personalized. Always in UTC."),
    "read_approach": ("閱讀編輯理念", "Read our approach"),
    "desk": ("{category}新聞台", "The {category} desk"),
    "world_view": ("掌握世界動態", "Your view of the world"),
    "briefing_caption": ("清楚看新聞，共享同一份簡報。", "A clear view. A common feed."),
    "chronology": ("最新抓取優先・時間均為 UTC", "Newest fetched first · all times UTC"),
    "filter_news": ("篩選新聞", "Filter news"),
    "find": ("搜尋新聞專線", "Find in the wire"),
    "search_placeholder": ("主題、人物或關鍵字…", "Topics, people, or keywords…"),
    "apply": ("套用篩選", "Apply filters"),
    "reset": ("重設", "Reset"),
    "refine": ("細選簡報", "Refine the briefing"),
    "filters_active": ("已套用篩選", "Filters active"),
    "category": ("分類", "Category"),
    "all_categories": ("全部分類", "All categories"),
    "importance": ("重要程度", "Importance"),
    "importance_placeholder": ("例如 P0,P1", "e.g. P0,P1"),
    "importance_help": ("P0 極重要 → P3 低。以逗號分隔。", "P0 critical → P3 low. Comma-separated."),
    "priority.P0": ("極重要", "Critical"),
    "priority.P1": ("高", "High"),
    "priority.P2": ("一般", "Standard"),
    "priority.P3": ("低", "Low"),
    "priority_title": ("重要程度：{priority}", "{priority} importance"),
    "tag_label": ("精確標籤或實體", "Exact tag or entity"),
    "tag_placeholder": ("例如 NVIDIA", "e.g. NVIDIA"),
    "tag_help": ("比對完整標籤，而非部分字詞。", "Matches a whole tag, not part of a word."),
    "exclude": ("排除關鍵字", "Exclude keywords"),
    "exclude_placeholder": ("例如 傳聞,取消", "e.g. rumor,cancelled"),
    "exclude_help": ("排除符合任一關鍵字的新聞。", "Exclude any matching keyword."),
    "page_size": ("每頁新聞數", "Stories per page"),
    "page_size_help": ("可選 1–100 則。", "Choose 1–100."),
    "keyword_help": ("以逗號分隔關鍵字。包含欄位符合任一字詞即納入；排除欄位符合任一字詞即移除。所有篩選條件會合併套用。搜尋涵蓋標題、摘要、標籤、實體與來源文字。", "Separate keywords with commas. Include matches any term; exclude removes any term. All filters combine. Search covers headlines, summaries, tags, entities and source text."),
    "latest_news": ("最新新聞", "Latest news"),
    "filtered_wire": ("篩選後的新聞專線", "Filtered wire"),
    "dispatches": ("最新新聞快訊", "The latest dispatches"),
    "story": ("則新聞", "story"),
    "stories": ("則新聞", "stories"),
    "source": ("個來源", "source"),
    "sources": ("個來源", "sources"),
    "more_sources": ("另有 {count} 個來源", "+ {count} more {noun}"),
    "story_tags": ("新聞標籤", "Story tags"),
    "read_summary": ("閱讀三點摘要", "Read the three-point summary"),
    "empty_eyebrow": ("目前沒有新聞", "Nothing on this wire"),
    "empty_page_eyebrow": ("此頁目前沒有新聞", "Nothing on this wire page"),
    "empty_page_title": ("此頁已超出簡報範圍。", "You’ve reached beyond the briefing."),
    "empty_filtered_title": ("沒有新聞符合這些篩選條件。", "No stories match these filters."),
    "empty_title": ("下一份簡報仍在準備中。", "The next briefing is still taking shape."),
    "empty_page_help": ("請返回第一頁查看現有新聞。", "Return to the first page to see the available stories."),
    "empty_filtered_help": ("試試較廣泛的關鍵字，或移除部分篩選條件。這裡只顯示已處理的新聞。", "Try a broader keyword or remove a filter. Only processed stories appear here."),
    "empty_help": ("這裡只顯示已處理且附來源連結的新聞。請在下次新聞更新後再來查看。", "Only processed, source-linked stories appear here. Check back after the next feed update."),
    "first_page": ("返回第 1 頁", "Back to page 1"),
    "clear_filters": ("清除篩選", "Clear filters"),
    "pagination": ("新聞分頁", "News pagination"),
    "previous": ("上一頁", "Previous"),
    "next": ("下一頁", "Next"),
    "page_label": ("第", "Page"),
    "page_of": ("頁，共 {pages} 頁", "of {pages}"),
    "out_of_range": ("（超出範圍）", "(out of range)"),
    "on_wire": ("新聞焦點", "On the wire"),
    "sidebar_deck": ("近期受到關注的人物與主題。", "The names and topics surfacing now."),
    "window": ("過去 {hours} 小時", "Last {hours} hours"),
    "story_column": ("新聞數", "Stories"),
    "trending_empty": ("此期間尚無熱門標籤。", "No trending tags in this window yet."),
    "trending_count": ("每則已處理新聞只計算一次。", "Counted once per processed story."),
    "trending_time": ("統計期間依抓取時間，而非發布時間。", "Window based on fetch time, not publication."),
    "wire_note": ("來自新聞專線的提醒", "A note from the wire"),
    "less_noise": ("減少雜訊。", "Less noise."),
    "more_context": ("看見脈絡。", "More context."),
    "reader_choice": ("每位讀者看見相同新聞。由您選擇篩選條件，我們不替您決定。", "The same news for every reader. You choose the filters; we don’t choose for you."),
    "feed_works": ("這份簡報如何運作", "How this feed works"),
    "feed_order": ("依最新抓取時間排序，同時間則依新聞編號排序。重要程度標籤只描述優先程度，不會改變新聞順序。", "Stories appear newest fetched first, with ID as the tie-breaker. Importance labels describe priority; they do not reorder the feed."),
    "feed_analysis": ("分析以附連結的來源為本，並非個人化推薦。不呼叫外部大型語言模型 API。", "Analysis is grounded in linked sources, not a personalized recommendation. No external LLM API is called."),
    "feed_limits": ("請閱讀來源以理解脈絡。摘要可能不完整；僅以 RSS 為本的報導會明確標示。", "Read the sources for context. Summaries can be incomplete, and RSS-based reports are labeled."),
    "editorial_approach": ("我們的編輯理念", "Our editorial approach"),
    "no_scroll": ("沒有無限捲動。", "No infinite scroll."),
    "no_tricks": ("沒有吸引注意力的把戲。", "No attention tricks."),
    "just_wire": ("只有新聞專線。", "Just the wire."),
    "back_category": ("返回{category}", "Back to {category}"),
    "dispatch": ("簡報編號 {id}", "Dispatch {id}"),
    "fetched": ("抓取於", "Fetched"),
    "summary_title": ("客觀摘要", "The objective summary"),
    "summary_count": ("{count} 點・以來源為本", "{count} points · source-based"),
    "topics": ("主題", "Topics"),
    "follow_sources": ("閱讀新聞來源", "Follow the sources"),
    "sources_deck": ("本簡報所依據的原始報導。連結將於新分頁開啟。", "The original reporting behind this briefing. Links open in a new tab."),
    "new_tab": ("（於新分頁開啟）", " (opens in a new tab)"),
    "source_unavailable": ("來源連結無法使用", "Source link unavailable"),
    "disclaimer": ("簡報不能取代原始報導。分析反映現有來源資料，未必涵蓋後續發展。", "A briefing, not a replacement for the original reporting. Analysis reflects the available source material and may not include later developments."),
    "permalink": ("永久連結", "Permalink"),
    "copy": ("複製連結", "Copy link"),
    "copy_manual": ("手動複製此連結", "Copy this link manually"),
    "copy_success": ("已複製連結。", "Link copied."),
    "copy_failure": ("請選取並複製下方連結。", "Select and copy the link below."),
    "context": ("簡報背景資訊", "Briefing context"),
    "record": ("簡報紀錄", "Briefing record"),
    "published": ("來源發布時間", "Published by source"),
    "not_supplied_source": ("來源未提供", "Not supplied by source"),
    "not_supplied": ("未提供", "Not supplied"),
    "fetched_by": ("NewsWire 抓取時間", "Fetched by NewsWire"),
    "article_updated": ("此筆新聞更新時間", "Last updated"),
    "material": ("來源資料類型", "Source material"),
    "rss": ("RSS 摘錄", "RSS excerpt"),
    "rss_note": ("分析依據現有 RSS 資料，而非完整文章。", "Analysis is based on available RSS material, not the full article."),
    "article_text": ("文章文字", "Article text"),
    "article_note": ("此處不重刊完整來源文字。", "Full source text is not reproduced here."),
    "entities": ("人物與組織", "People & organizations"),
    "no_entities": ("未辨識出實體。", "No entities identified."),
    "market_context": ("市場背景", "Market context"),
    "sentiment": ("來源情緒傾向", "Source-based sentiment"),
    "sentiment.利好": ("利多", "Positive"),
    "sentiment.利空": ("利空", "Negative"),
    "sentiment.中性": ("中性", "Neutral"),
    "tickers": ("相關股票代號", "Related tickers"),
    "no_tickers": ("未辨識出股票代號", "No tickers identified"),
    "market_note": ("此為描述性標籤，不是投資建議或價格預測。", "A descriptive label, not investment advice or a price forecast."),
    "how_works": ("NewsWire 如何運作", "How NewsWire works"),
    "about_lede": ("NewsWire 是公開且附來源連結的新聞簡報。讓您掌握正在發生的事，而非讓動態追蹤您。", "NewsWire is a public, source-linked briefing. A way to follow what is happening without a feed that follows you."),
    "about_1_label": ("01 / 共享新聞動態", "01 / A common feed"),
    "about_1_title": ("每個人都從相同起點出發。", "The same starting point for everyone."),
    "about_1_a": ("這份簡報不採用個人化推薦。新聞依抓取時間由新至舊排序，同時間則依新聞編號排序。不建立行為分析資料、不使用推薦分數，也沒有依互動表現排序的隱藏規則。", "This feed is non-personalized. Stories are ordered by when they were fetched, newest first, with the story ID breaking ties. There are no behavioral profiles, recommendation scores or hidden engagement-based ranking rules."),
    "about_1_b": ("您可以依分類、重要程度、精確標籤或實體，以及包含或排除的關鍵字縮小範圍。這些明確篩選是唯一會改變您所見內容的選擇。重要程度從 P0（極重要）到 P3（低），不會改變時間順序。", "You can narrow the wire by category, importance, exact tag or entity, and include or exclude keywords. Those explicit filters are the only choices shaping your view. Importance labels run from P0 (critical) to P3 (low); they do not change chronological ordering."),
    "about_2_label": ("02 / 來源優先", "02 / Sources first"),
    "about_2_title": ("讓報導始終連結其來源。", "Reporting stays attached to its source."),
    "about_2_a": ("NewsWire 彙整已設定的 RSS 新聞來源，合併重複報導並保留來源連結。公開網站只顯示已處理的新聞。每份簡報包含三點客觀摘要、主題與辨識出的實體。", "NewsWire aggregates configured RSS feeds and groups duplicate coverage while preserving source links. Only processed stories appear on the public website. Each briefing includes three objective summary points, topics and identified entities."),
    "about_2_b": ("摘要分析以現有文章文字或 RSS 資料為本。僅使用 RSS 的簡報會明確標示。來源可能不完整、無法存取，或日後修正；摘要並非獨立查證，也不能取代閱讀原始報導。", "Summary analysis is grounded in available article text or RSS material. RSS-only briefings are clearly labeled. A source can be incomplete, unavailable or later corrected; a summary is not independent verification, and it is not a substitute for reading the original reporting."),
    "about_3_label": ("03 / 透明分析", "03 / Transparent analysis"),
    "about_3_title": ("不呼叫外部大型語言模型 API，不提供個人化推薦。", "No external LLM API. No personalized recommendations."),
    "about_3_a": ("後端不呼叫外部大型語言模型 API。處理可使用本機、規則式自然語言處理，或透過已驗證的審閱流程寫入結構化分析。網站只讀取已處理紀錄，不會生成分析或啟動處理流程。", "The backend does not call an external LLM API. Processing can use local, deterministic NLP or structured analyses supplied through the authenticated review workflow. The website only reads processed records; it does not generate analysis or trigger the pipeline."),
    "about_3_b": ("財經與股市新聞可能包含以來源為本的情緒標籤。股市新聞也可能辨識相關股票代號。這些資訊用於描述背景，並非投資建議或預測。", "Finance and stock-market stories may include a source-based sentiment label. Stock-market stories may also identify related tickers. These are descriptive context, not investment advice or predictions."),
    "about_4_label": ("04 / 時間，而非注意力", "04 / Time, not attention"),
    "about_4_title": ("一份看得懂的新聞專線。", "A wire you can understand."),
    "about_4_a": ("所有時間均使用 UTC。新聞順序由抓取時間決定；來源提供的原始發布時間會另行顯示。熱門標籤與實體依過去 24 小時的抓取時間統計，每則已處理新聞只計算一次，不受您的篩選條件影響。", "All timestamps are UTC. Fetch time determines the feed order; the original publication time is shown separately when supplied. Trending tags and entities count each processed story once within the last 24 hours of fetch time, regardless of your filters."),
    "about_4_b": ("包含關鍵字會比對以逗號分隔的任一字詞。排除關鍵字會移除符合任一排除字詞的新聞。分類、重要程度、標籤與關鍵字篩選會合併套用。精確標籤會完整比對標籤或實體，不區分大小寫。", "Keyword inclusion matches any comma-separated term. Exclusion removes stories matching any excluded term. Category, importance, tag and keyword filters combine. Exact tags match a whole tag or entity, case-insensitively."),
    "about_translation_label": ("05 / 雙語閱讀", "05 / Bilingual reading"),
    "about_translation_title": ("閱讀語言可切換，原始內容仍保留。", "Choose a reading language. Keep the original."),
    "about_translation_a": ("介面、新聞標題與三點摘要可切換繁體中文／英文。翻譯由離線中英模型預先準備，中文結果轉為繁體，不呼叫外部付費大型語言模型 API。網站請求只讀取翻譯快取，不會啟動模型、下載或寫入資料；尚未就緒或來源已變更時會標示並暫顯示原文。", "The interface, headlines and three-point summaries can switch between Traditional Chinese and English. An offline Chinese–English model prepares translations in advance, with Chinese results converted to Traditional Chinese. No external paid LLM API is called. Page requests only read cached translations; they do not run models, download assets or write data. Unavailable or outdated translations are labeled, with original text shown temporarily."),
    "about_translation_b": ("機器翻譯可能有誤，請以原始報導為準。詳頁可展開查看原始標題與三點摘要；原始新聞紀錄與來源連結不覆寫，也不重刊完整來源文章。", "Machine translation can be inaccurate; consult the original reporting. Article pages let you expand the original headline and three summary points. Original records and source links are preserved, and full source articles are not republished."),
    "about_translation_attribution": ("翻譯採離線 OPUS-MT／Argos；OPUS-MT 模型作者為 Jörg Tiedemann 與 Santhosh Thottingal，模型依 CC BY 4.0 授權。", "Translation uses offline OPUS-MT/Argos. The OPUS-MT models by Jörg Tiedemann and Santhosh Thottingal are licensed under CC BY 4.0."),
    "return_latest": ("返回最新簡報", "Return to the latest briefing"),
    "error_404_label": ("不在新聞專線上", "Not on the wire"),
    "error_filter_label": ("檢查篩選條件", "Check your filters"),
    "error_404_title": ("這個頁面不在簡報中。", "This page isn’t in the briefing."),
    "error_filter_title": ("需要稍微調整篩選條件。", "A small adjustment is needed."),
    "reset_filters": ("重設篩選", "Reset filters"),
    "error_category": ("請選擇列出的六種分類之一。", "Choose one of the six listed categories."),
    "error_page_number": ("頁碼必須是整數。", "Page must be a whole number."),
    "error_limit_number": ("每頁新聞數必須是整數。", "Limit must be a whole number."),
    "error_page_range": ("頁碼至少為 1，每頁新聞數須介於 1 與 100 之間。", "Page must be at least 1 and page size must be between 1 and 100."),
    "error_tag": ("精確標籤最多可包含 100 個字元。", "An exact tag must be at most 100 characters."),
    "error_importance": ("重要程度必須使用 P0、P1、P2 或 P3，並以逗號分隔。", "Importance must be comma-separated P0, P1, P2 or P3."),
    "error_keywords": ("最多可輸入 20 個關鍵字，每個最多 100 個字元。", "At most 20 keywords, each at most 100 characters"),
    "error_desk": ("此新聞台不存在。請從導覽列選擇分類。", "This desk does not exist. Choose a category from the navigation."),
    "error_article": ("此簡報無法使用，可能尚未完成處理。", "This briefing is not available. It may not have been processed yet."),
    "error_not_found": ("找不到此頁面。", "Not Found"),
    "error_method": ("不支援此請求方法。", "Method Not Allowed"),
    "error_generic": ("目前無法完成此請求，請稍後再試。", "This request could not be completed. Please try again later."),
    "updated_hourly": ("每 5 分鐘更新", "Updated every 5 minutes"),
    "last_success": ("上次成功更新", "Last successful refresh"),
    "no_refresh": ("尚無成功更新紀錄", "No successful refresh recorded yet"),
    "content_switching": ("介面、標題與三點摘要可切換繁中／英文；原文及來源連結保留。", "Switch the interface, headlines and three-point summaries between Traditional Chinese and English; original text and source links are preserved."),
    "translation_disclaimer": ("機器翻譯可能有誤，請以原始報導為準。", "Machine translation can be inaccurate; consult the original reporting."),
    "machine_translation": ("機器翻譯，請以原始報導為準。", "Machine translation; consult original reporting."),
    "original_language_content": ("原始語言內容", "Original-language content"),
    "translation_pending": ("翻譯準備中，暫顯示原文", "Translation pending; showing original text for now"),
    "view_original": ("查看原始標題與摘要", "View original headline and summary"),
}


def t(key: str, lang: str = DEFAULT_LANG, **values: Any) -> str:
    pair = MESSAGES.get(key)
    text = pair[1 if lang == "en" else 0] if pair else key
    return text.format(**values)


def translator(lang: str):
    def translate(key: str, **values: Any) -> str:
        return t(key, lang, **values)
    return translate


def resolve_language(request) -> str:
    """Explicit query wins; invalid explicit values safely reset to default."""
    if "lang" in request.query_params:
        value = request.query_params.get("lang")
        return value if value in LANGUAGES else DEFAULT_LANG
    cookie = request.cookies.get(COOKIE_NAME)
    if cookie in LANGUAGES:
        return cookie
    preferences = []
    for order, part in enumerate(request.headers.get("accept-language", "").split(",")):
        pieces = part.strip().split(";")
        tag, quality = pieces[0].lower(), 1.0
        try:
            for parameter in pieces[1:]:
                if parameter.strip().startswith("q="):
                    quality = float(parameter.strip()[2:])
        except ValueError:
            continue
        if not 0 < quality <= 1:
            continue
        lang = "en" if tag == "en" or tag.startswith("en-") else DEFAULT_LANG if tag == "zh" or tag.startswith("zh-") else None
        if lang:
            preferences.append((-quality, order, lang))
    return min(preferences)[2] if preferences else DEFAULT_LANG


def localized_date(value, lang: str = DEFAULT_LANG, style: str = "full") -> str:
    if not value:
        return t("not_supplied", lang)
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    value = value.astimezone(timezone.utc)
    if lang == "en":
        formats = {"full": "%d %b %Y · %H:%M UTC", "short": "%d %b · %H:%M UTC", "edition": "%a, %d %b %Y · %H:%M UTC"}
        return value.strftime(formats.get(style, formats["full"]))
    date = f"{value.month}月{value.day}日" if style == "short" else f"{value.year}年{value.month}月{value.day}日"
    if style == "edition":
        date += "（星期" + "一二三四五六日"[value.weekday()] + "）"
    return date + value.strftime(" · %H:%M UTC")


def content_language(text: str) -> str | None:
    """Conservative script hint; Han characters alone do not imply zh-Hant.

    A small set of unambiguous script markers helps with source text. Ambiguous
    or mixed Chinese scripts use generic zh rather than claiming a conversion.
    Fresh cache entries already have their target script normalized upstream.
    """
    if re.search(r"[\u3400-\u9fff]", text):
        simplified = bool(set(text) & set("这们说为与来时对会发国过现产业经实关报据术机龙队桥测试载阶预华简体译财闻"))
        traditional = bool(set(text) & set("這們說為與來時對會發國過現後產業經實關報據術機龍隊橋樑測試載階預華簡體譯財聞團"))
        return "zh-Hans" if simplified and not traditional else "zh-Hant" if traditional and not simplified else "zh"
    if re.search(r"[A-Za-z]", text):
        return "en"
    return None


def localize_article_content(item: dict, lang: str, translation: dict | None = None) -> dict:
    """Apply one complete, fresh cache payload or honestly show the source.

    The cache reader validates source-hash freshness before supplying a payload.
    This boundary validates headline and exactly three nonempty summary strings
    together; incomplete translations must never produce mixed-language fields.
    No translation is generated here and source text is never overwritten.
    """
    result = dict(item)
    result["original_title"] = item["title"]
    result["original_summary_bullets"] = list(item["summary_bullets"])
    result["original_title_lang"] = content_language(item["title"])
    result["original_summary_lang"] = content_language(" ".join(item["summary_bullets"]))
    result["title_lang"] = result["original_title_lang"]
    result["summary_lang"] = result["original_summary_lang"]
    result["translation_pending"] = True
    result["translation_is_machine"] = False
    if isinstance(translation, dict) and lang in LANGUAGES:
        title = translation.get("title")
        bullets = translation.get("summary_bullets")
        machine = translation.get("translation_is_machine")
        if (isinstance(title, str) and title.strip()
                and isinstance(bullets, list) and len(bullets) == 3
                and all(isinstance(bullet, str) and bullet.strip() for bullet in bullets)
                and isinstance(machine, bool)):
            result.update(title=title, summary_bullets=list(bullets),
                          title_lang=lang, summary_lang=lang,
                          translation_pending=False, translation_is_machine=machine)
    return result
