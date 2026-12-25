"""Public, read-only NewsWire HTML routes.

Integration: include ``router`` after API routes and mount ``STATIC_DIR`` at
``/assets``. The backend's get_db function is reused, so its dependency override
also isolates these pages in tests. No network or pipeline operations run here.
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.orm import Session

from .database import get_db
from .schemas import Category, NewsOut
from . import i18n

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
CATEGORY_SLUGS = {
    Category.US_STOCKS.value: "us-stocks",
    Category.HK_STOCKS.value: "hk-stocks",
    Category.MACRO_CB.value: "central-banks-macro",
    Category.GEOPOLITICS.value: "geopolitics",
    Category.SEMIS_AI.value: "semiconductors-ai",
    Category.COMMODITIES.value: "commodities",
}
CATEGORIES = tuple((CATEGORY_SLUGS[category.value], category.value) for category in Category)
CATEGORY_BY_SLUG = dict(CATEGORIES)
SLUG_BY_CATEGORY = {name: slug for slug, name in CATEGORIES}
IMPORTANCE = ("P0", "P1", "P2", "P3")
PRIORITY_LABELS = {level: i18n.t("priority." + level, "en") for level in IMPORTANCE}
FILTER_KEYS = ("category", "importance", "tag", "include_keywords", "exclude_keywords", "page", "limit", "lang")
DESCRIPTION = i18n.t("description", "en")
router = APIRouter(tags=["Website"])
templates = Jinja2Templates(directory=str(ROOT / "templates"))


def utc_date(value, format_string="%d %b %Y · %H:%M UTC"):
    if not value:
        return "Not supplied"
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime(format_string)


def utc_iso(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def safe_source_url(value: str | None) -> str | None:
    """URL attributes need scheme validation in addition to Jinja escaping."""
    if not value or any(char.isspace() or ord(char) < 32 for char in value):
        return None
    try:
        parts = urlsplit(value)
        if parts.scheme in {"http", "https"} and parts.hostname and not parts.username and not parts.password:
            return value
    except ValueError:
        pass
    return None


def public_origin() -> str | None:
    """Never derive canonical URLs from request Host/forwarded headers."""
    value = os.getenv("PUBLIC_SITE_URL", "").strip().rstrip("/")
    if not safe_source_url(value):
        return None
    parts = urlsplit(value)
    if parts.query or parts.fragment:
        return None
    return value


def relative_path(path: str) -> str:
    # Exactly one leading slash; no scheme-relative URLs or query injection.
    return "/" + quote(path.lstrip("/"), safe="/")


def feed_url(filters: dict | None = None, path: str = "/", **changes) -> str:
    values = dict(filters or {})
    values.update(changes)
    if "lang" in values and values["lang"] not in i18n.LANGUAGES:
        values["lang"] = i18n.DEFAULT_LANG
    if path.startswith("/category/"):
        values.pop("category", None)
    query = [(key, values[key]) for key in FILTER_KEYS if values.get(key) not in (None, "", 1) or (key == "limit" and values.get(key) == 1)]
    return relative_path(path) + ("?" + urlencode(query) if query else "")


def language_url(request: Request, lang: str) -> str:
    lang = lang if lang in i18n.LANGUAGES else i18n.DEFAULT_LANG
    query = [(key, value) for key, value in request.query_params.multi_items() if key != "lang"]
    query.append(("lang", lang))
    return relative_path(request.url.path) + "?" + urlencode(query)


def load_translations(db: Session, articles, lang: str) -> dict[int, dict]:
    """Read fresh cached translations only; never prepare them during a GET."""
    from .translation_cache import load_translations as read_cache
    return read_cache(db, articles, lang)


def view_article(article, lang: str = i18n.DEFAULT_LANG, translation: dict | None = None) -> dict:
    # NewsOut excludes content even when PUBLIC_FULL_TEXT is enabled upstream.
    item = NewsOut.model_validate(article).model_dump(mode="json")
    # Keep the two-argument extension point compatible when no cache is ready.
    item = i18n.localize_article_content(item, lang, translation) if translation is not None else i18n.localize_article_content(item, lang)
    item["category_slug"] = SLUG_BY_CATEGORY.get(item["primary_category"], "")
    item["priority_label"] = i18n.t("priority." + item["importance_level"], lang)
    sources = list(item["related_sources"])
    if not any(source["url"] == item["url"] for source in sources):
        sources.insert(0, {"url": item["url"], "media_name": item["media_name"]})
    seen = set()
    item["sources"] = []
    for source in sources:
        if source["url"] not in seen:
            seen.add(source["url"])
            source["safe_url"] = safe_source_url(source["url"])
            item["sources"].append(source)
    return item


def get_update_status(db: Session) -> dict:
    """Read-only adapter; prefer the backend's integration hook when available.

    Only ScheduledTask.last_run_at, written after a successful callback, is used.
    Older result records need no invented processing counts. No DB is consulted
    by about/error pages, which honestly show no supplied successful refresh.
    """
    from . import scheduled
    hook = getattr(scheduled, "get_update_status", None)
    if hook:
        return hook(db)
    last_update = db.scalar(select(scheduled.ScheduledTask.last_run_at).where(
        scheduled.ScheduledTask.name == "rss-fetch",
        scheduled.ScheduledTask.last_run_at.is_not(None),
        scheduled.ScheduledTask.last_result.is_not(None),
    ).order_by(scheduled.ScheduledTask.last_run_at.desc()).limit(1))
    return {"last_update": last_update}


templates.env.filters["utc_date"] = utc_date
templates.env.filters["utc_iso"] = utc_iso


def render(request: Request, template: str, *, title: str, description: str | None = None,
           status_code: int = 200, canonical_path: str | None = None, **context):
    origin = public_origin()
    lang = i18n.resolve_language(request)
    translate = i18n.translator(lang)
    navigation = {key: request.query_params.get(key, "") for key in FILTER_KEYS}
    navigation.update(context.get("filters", {}))
    navigation["lang"] = lang
    def localized_url(filters=None, path="/", **changes):
        values = dict(navigation if filters is None else filters)
        values["lang"] = lang
        return feed_url(values, path, **changes)
    seo_path = relative_path(canonical_path or request.url.path)
    canonical = origin + feed_url({"lang": lang}, seo_path) if origin and status_code == 200 else None
    context.update(
        request=request, title=title, description=description or translate("description"),
        lang=lang, t=translate, category_label=lambda name: translate("category." + name),
        date=lambda value, style="full": i18n.localized_date(value, lang, style),
        feed_url=localized_url, nav_filters=navigation,
        language_urls={code: language_url(request, code) for code in i18n.LANGUAGES},
        og_locale=i18n.OG_LOCALES[lang],
        og_alternate=i18n.OG_LOCALES["en" if lang == "zh-Hant" else "zh-Hant"],
        alternates={code: origin + feed_url({"lang": code}, seo_path) for code in i18n.LANGUAGES} if origin and status_code == 200 else {},
        categories=CATEGORIES, active_category=context.get("active_category"),
        edition=datetime.now(timezone.utc), last_update=context.get("last_update"),
        canonical=canonical,
        share_image=origin + "/assets/share.png" if origin and status_code == 200 else None,
        noindex=status_code != 200, og_type="article" if template == "detail.html" else "website",
    )
    response = templates.TemplateResponse(request=request, name=template, context=context, status_code=status_code)
    response.headers["Content-Language"] = lang
    response.headers["Vary"] = "Accept-Language, Cookie"
    # No GET sets a preference cookie; language links work without JavaScript.
    return response


def error_page(request: Request, code: int, message: str, *, reset_path="/"):
    lang = i18n.resolve_language(request)
    error_keys = {i18n.t(key, "en"): key for key in i18n.MESSAGES if key.startswith("error_")}
    key = error_keys.get(message)
    localized_message = i18n.t(key, lang) if key else message if lang == "en" else i18n.t("error_generic", lang)
    return render(request, "error.html", title=f"{code} — NewsWire", status_code=code,
                  error_code=code, error_message=localized_message,
                  reset_path=feed_url({"lang": lang}, reset_path))


def parse_filters(request: Request, category_name: str | None = None) -> dict:
    # The display locale is not forwarded to the main API's filter arguments.
    from . import main
    query = request.query_params
    values: dict[str, Any] = {key: query.get(key, "").strip() for key in FILTER_KEYS}
    values["lang"] = i18n.resolve_language(request)
    category_value = category_name or values["category"]
    if category_value and category_value not in SLUG_BY_CATEGORY:
        raise HTTPException(422, i18n.t("error_category", "en"))
    values["category"] = category_value or None
    for key in ("page", "limit"):
        try:
            values[key] = int(values[key] or (1 if key == "page" else 20))
        except ValueError as exc:
            raise HTTPException(422, i18n.t(f"error_{key}_number", "en")) from exc
    if values["page"] < 1 or not 1 <= values["limit"] <= 100:
        raise HTTPException(422, i18n.t("error_page_range", "en"))
    if len(values["tag"]) > 100:
        raise HTTPException(422, i18n.t("error_tag", "en"))
    if values["importance"]:
        levels = main.keywords(values["importance"])
        if not levels or set(levels) - set(IMPORTANCE):
            raise HTTPException(422, i18n.t("error_importance", "en"))
        values["importance"] = ",".join(level for level in IMPORTANCE if level in levels)
    for key in ("include_keywords", "exclude_keywords"):
        values[key] = ",".join(main.keywords(values[key]))
    return values


def briefing(request: Request, db: Session, *, category_name: str | None = None):
    from . import main
    path = request.url.path
    lang = i18n.resolve_language(request)
    translate = i18n.translator(lang)
    try:
        filters = parse_filters(request, category_name)
        result = main.list_news(
            db=db, category=Category(filters["category"]) if filters["category"] else None,
            importance=filters["importance"] or None, tag=filters["tag"] or None,
            include_keywords=filters["include_keywords"] or None,
            exclude_keywords=filters["exclude_keywords"] or None,
            page=filters["page"], limit=filters["limit"],
        )
    except HTTPException as exc:
        return error_page(request, exc.status_code, str(exc.detail), reset_path=path)
    total, page, limit = result["total"], result["page"], result["limit"]
    pages = max(1, (total + limit - 1) // limit)
    filtered = any(filters[key] for key in ("category", "importance", "tag", "include_keywords", "exclude_keywords"))
    category_title = translate("category." + filters["category"]) if filters["category"] else None
    articles = list(result["items"])
    translations = load_translations(db, articles, lang)
    return render(
        request, "feed.html", title=f"{category_title or translate('latest')} — NewsWire",
        description=translate("category_description", category=category_title) if category_title else translate("description"),
        items=[view_article(item, lang, translations.get(item.id)) for item in articles], filters=filters,
        trending=main.trending(db=db), active_category=filters["category"],
        last_update=get_update_status(db).get("last_update"),
        page=page, limit=limit, total=total, pages=pages, filtered=filtered,
        start=(page - 1) * limit + 1 if result["items"] else 0,
        end=(page - 1) * limit + len(result["items"]),
        previous_url=feed_url(filters, path, page=page - 1) if page > 1 else None,
        next_url=feed_url(filters, path, page=page + 1) if page < pages else None,
        first_url=feed_url(filters, path, page=1), feed_path=path,
        reset_url=feed_url({"lang": lang}, path if category_name else "/"),
    )


@router.get("/", response_class=HTMLResponse, name="website_home")
def home(request: Request, db: Session = Depends(get_db)):
    return briefing(request, db)


@router.get("/category/{slug}", response_class=HTMLResponse, name="website_category")
def category(request: Request, slug: str, db: Session = Depends(get_db)):
    if slug not in CATEGORY_BY_SLUG:
        return error_page(request, 404, i18n.t("error_desk", "en"))
    return briefing(request, db, category_name=CATEGORY_BY_SLUG[slug])


@router.get("/news/{news_id:int}", response_class=HTMLResponse, name="website_detail")
def detail(request: Request, news_id: int, db: Session = Depends(get_db)):
    from . import main
    lang = i18n.resolve_language(request)
    try:
        article = main.news_detail(news_id=news_id, db=db)
    except HTTPException as exc:
        return error_page(request, exc.status_code, i18n.t("error_article", "en"))
    translations = load_translations(db, [article], lang)
    item = view_article(article, lang, translations.get(article.id))
    description = " ".join(item["summary_bullets"])
    if len(description) > 160:
        description = description[:157].rstrip() + "…"
    return render(request, "detail.html", title=f"{item['title']} — NewsWire",
                  description=description or i18n.t("description", lang), item=item,
                  active_category=item["primary_category"], last_update=get_update_status(db).get("last_update"))


@router.get("/about", response_class=HTMLResponse, name="website_about")
def about(request: Request):
    lang = i18n.resolve_language(request)
    return render(request, "about.html", title=i18n.t("approach", lang) + " — NewsWire", description=i18n.t("about_description", lang))


CHANGELOG_RELEASES = (
    {
        "version": "v2.2.0",
        "date": "2026-12-25",
        "title": ("Phase 4：BYOK／Ollama AIProvider、Cloudflare Workers 邊緣層與全套文件／Skills 同步", "Phase 4: BYOK/Ollama AIProvider, Cloudflare Workers Edge Layer & README/Skills Sync"),
        "highlights": (
            ("新增選配 app/ai_provider.py（預設關閉，支援 OpenAI-Compatible、Gemini 與本地 Ollama，3 次失敗自動熔斷降級回離線規則），並於戰情室詳情抽屜安全顯示可選研判。", "Added optional app/ai_provider.py (default off; OpenAI-Compatible, Gemini, and local Ollama with 3-strike circuit breaker downgrade) plus safe-DOM detail-drawer rendering."),
            ("新增 workers/ Cloudflare Workers Cron + R2/KV 低延遲邊緣層、全面翻新 README.md 與 6 套 Skills，並在 preflight.py 加入 docs_skill_sync 與 workers_guard 檢查。", "Added workers/ Cloudflare Workers Cron + R2/KV edge layer, refreshed README.md and all 6 skills, and added docs_skill_sync & workers_guard checks to preflight.py."),
        ),
    },
    {
        "version": "v2.1.0",
        "date": "2026-12-25",
        "title": ("Phase 3：情報簡報 Skill、靜態訂閱源、多通道告警與後端優化", "Phase 3: Intel Briefing Skill, Static Feeds, Multi-Channel Alerts & Backend Optimization"),
        "highlights": (
            ("新增 newswire-intel-briefing 情報簡報 Skill，以及 RSS 2.0、Atom 1.0、JSON Feed 1.1、OPML 2.0、sitemap.xml 與 robots.txt 靜態輸出。", "Added the newswire-intel-briefing skill plus static RSS 2.0, Atom 1.0, JSON Feed 1.1, OPML 2.0, sitemap.xml, and robots.txt generation."),
            ("擴充 Slack、ntfy、Bark、飛書／釘釘／企微與 Email 早晚報推播通道，並優化 FastAPI 後端 MySQL JSON_TABLE 標籤查詢、/api/news 篩選參數與 /routes.json。", "Expanded alert channels (Slack, ntfy, Bark, Feishu/DingTalk/WeCom, scheduled Email digest) and optimized FastAPI tag filtering, /api/news parameters, generic scheduler auth, and /routes.json."),
        ),
    },
    {
        "version": "v2.0.0",
        "date": "2026-12-25",
        "title": ("Phase 2：Vite + TypeScript 深色戰情室、市場報價條與即時推播", "Phase 2: Vite + TypeScript Dark War-Room UI, Market Strip & Instant Alerts"),
        "highlights": (
            ("全面升級為 Vite + TypeScript 深色三欄戰情室（web/），整合頂部延遲行情條、d3-geo 2D 地緣熱點地圖、24h 熱度 sparkline、多來源聚類抽屜與雙語原文抽屜。", "Upgraded GitHub Pages UI to a dark high-density Vite + TypeScript war room (web/) with sticky market strip, d3-geo 2D geo risk map, 24h sparklines, cluster drawer, and bilingual original-text disclosure."),
            ("新增 URL 雙向狀態同步、j/k/o/s/b///Esc/? 快捷鍵、書籤／已讀標記、27 檔美港股延遲行情快照（data/market.json）與 Telegram／Discord 防洗版推播。", "Added URL state sync, keyboard shortcuts, local bookmarks/read tracking, 27-symbol delayed market quotes (data/market.json), and Telegram/Discord anti-spam alert dispatching."),
        ),
    },
    {
        "version": "v2.0.0-alpha",
        "date": "2026-12-24",
        "title": ("Phase 1：管線加固與 6 大垂直戰情頻道重構", "Phase 1: Pipeline Hardening & 6-Desk Vertical Refactor"),
        "highlights": (
            ("重構為美股、港股、央行宏觀、地緣政治、半導體AI、大宗商品 6 大戰情頻道，並支援可解釋綜合熱度評分與純時間序切換。", "Refactored into 6 vertical war-room desks (US Stocks, HK Stocks, Central Banks & Macro, Geopolitics, Semiconductors & AI, Commodities) with explainable composite scoring."),
            ("改用獨立 data 分支持久化、seen_urls.json 與 ETag 條件式預過濾、滾動月封存與 fail-closed 防護，並啟用官方 argos-net.com 增量離線雙語翻譯。", "Adopted orphan data branch persistence, seen_urls.json + ETag pre-filtering, rolling monthly archives, fail-closed checks, and incremental offline translation via canonical argos-net.com."),
            ("擴充雙語垂直情報源至 16 個來源，並同步升級規則 NLP（繁中標籤、40+ 美港股企業與區域 extract_regions()）。", "Expanded feeds.json to 16 bilingual vertical feeds and upgraded deterministic NLP with Traditional Chinese tags, 40+ US/HK companies, and extract_regions()."),
        ),
    },
    {
        "version": "v1.5.0",
        "date": "2026-12-06",
        "title": ("新增「版本歷程」導覽與頁面", "Added Version History navigation & timeline page"),
        "highlights": (
            ("於主導覽列「全部新聞、政治、財經、股市、工程、時事」之後新增「版本歷程」頁籤。", "Added the Version history tab in the main navigation right after All news and the five category desks."),
            ("以時間軸呈現 NewsWire 各版本演進、發布日期與重點更新。", "Displays chronological release milestones, dates, and key updates."),
        ),
    },
    {
        "version": "v1.4.0",
        "date": "2026-12-06",
        "title": ("GitHub Pages 即時新聞閱讀站與每 5 分鐘自動爬蟲", "Live GitHub Pages news site & 5-minute automated RSS crawler"),
        "highlights": (
            ("GitHub Pages 升級為完整 NewsWire 新聞閱讀介面，並透過 GitHub Actions 每 5 分鐘自動抓取公開 RSS 來源並部署。", "Upgraded GitHub Pages into the full NewsWire news reader with a 5-minute GitHub Actions RSS crawler and deployment."),
            ("後端預設抓取間隔 FETCH_INTERVAL_MINUTES 調整為 5 分鐘。", "Updated backend default FETCH_INTERVAL_MINUTES to 5 minutes."),
        ),
    },
    {
        "version": "v1.3.0",
        "date": "2026-12-06",
        "title": ("改以 GitHub 作為網站入口並清理外部託管連結", "Migrated website entry to GitHub & cleaned external hosting links"),
        "highlights": (
            ("移除外部自動轉址，直接以 GitHub Pages 與 GitHub 版本庫作為入口，並清理舊有外部連結。", "Removed external redirects, switched entry to GitHub, and cleaned legacy external hosting links."),
        ),
    },
    {
        "version": "v1.2.0",
        "date": "2026-11-17",
        "title": ("離線中英雙語新聞標題與三點摘要", "Offline bilingual headlines & three-point summaries"),
        "highlights": (
            ("新增離線 OPUS-MT／Argos 翻譯與 OpenCC 繁體轉換快取表（article_translations），不呼叫外部付費 LLM API。", "Added offline OPUS-MT/Argos translation with OpenCC Traditional Chinese conversion in article_translations without external LLM APIs."),
        ),
    },
    {
        "version": "v1.1.0",
        "date": "2026-11-16",
        "title": ("繁中／英文介面切換與自動本地新聞處理", "Bilingual UI & automated deterministic local processing"),
        "highlights": (
            ("提供繁體中文（zh-Hant）與英文（en）介面切換，並啟用 LOCAL_AUTO_PROCESS 本地規則摘要處理。", "Introduced Traditional Chinese and English UI switching and enabled LOCAL_AUTO_PROCESS deterministic processing."),
        ),
    },
    {
        "version": "v1.0.0",
        "date": "2026-11-13",
        "title": ("NewsWire 初始架構與持久資料庫上線", "Initial NewsWire architecture & durable MySQL persistence"),
        "highlights": (
            ("建立 FastAPI／SQLAlchemy 後端、五個公開 RSS 來源抓取、24 小時 TF-IDF 去重與直接 MySQL 持久化。", "Built the FastAPI/SQLAlchemy backend, five public RSS feeds, 24-hour TF-IDF deduplication, and direct MySQL persistence."),
        ),
    },
)


@router.get("/changelog", response_class=HTMLResponse, name="website_changelog")
def changelog(request: Request):
    lang = i18n.resolve_language(request)
    idx = 1 if lang == "en" else 0
    localized = [
        {
            "version": entry["version"],
            "date": entry["date"],
            "title": entry["title"][idx],
            "highlights": [bullet[idx] for bullet in entry["highlights"]],
        }
        for entry in CHANGELOG_RELEASES
    ]
    return render(
        request,
        "changelog.html",
        title=i18n.t("changelog", lang) + " — NewsWire",
        description=i18n.t("changelog_description", lang),
        releases=localized,
    )


def route_manifest() -> dict:
    """Derive page declarations from the router, expanding the six real desks."""
    titles = {
        "website_home": "Latest briefing — NewsWire",
        "website_about": "Our approach — NewsWire",
        "website_changelog": "Version history — NewsWire",
        "website_detail": "News briefing — NewsWire",
    }
    routes = []
    for route in router.routes:
        if not isinstance(route, APIRoute):
            continue
        if route.name == "website_category":
            routes.extend({"path": f"/category/{slug}", "title": f"{name} — NewsWire"} for slug, name in CATEGORIES)
        elif route.name in titles:
            routes.append({"path": route.path.replace("{news_id:int}", ":id"), "title": titles[route.name]})
    return {"routes": routes}


@router.get("/routes.json", include_in_schema=False)
def routes_json():
    return JSONResponse(route_manifest())


@router.get("/manus-routes.json", include_in_schema=False)
def manus_routes():
    return JSONResponse(route_manifest())


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")
