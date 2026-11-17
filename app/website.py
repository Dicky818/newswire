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
CATEGORIES = tuple((category.value.lower().replace(" ", "-"), category.value) for category in Category)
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


def route_manifest() -> dict:
    """Derive page declarations from the router, expanding the five real desks."""
    titles = {"website_home": "Latest briefing — NewsWire", "website_about": "Our approach — NewsWire", "website_detail": "News briefing — NewsWire"}
    routes = []
    for route in router.routes:
        if not isinstance(route, APIRoute):
            continue
        if route.name == "website_category":
            routes.extend({"path": f"/category/{slug}", "title": f"{name} — NewsWire"} for slug, name in CATEGORIES)
        elif route.name in titles:
            routes.append({"path": route.path.replace("{news_id:int}", ":id"), "title": titles[route.name]})
    return {"routes": routes}


@router.get("/manus-routes.json", include_in_schema=False)
def manus_routes():
    return JSONResponse(route_manifest())


@router.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(STATIC_DIR / "favicon.svg", media_type="image/svg+xml")
