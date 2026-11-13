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
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.routing import APIRoute
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from .database import get_db
from .schemas import Category, NewsOut

ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
CATEGORIES = tuple((category.value.lower().replace(" ", "-"), category.value) for category in Category)
CATEGORY_BY_SLUG = dict(CATEGORIES)
SLUG_BY_CATEGORY = {name: slug for slug, name in CATEGORIES}
IMPORTANCE = ("P0", "P1", "P2", "P3")
PRIORITY_LABELS = {"P0": "Critical", "P1": "High", "P2": "Standard", "P3": "Low"}
FILTER_KEYS = ("category", "importance", "tag", "include_keywords", "exclude_keywords", "page", "limit")
DESCRIPTION = "A source-based news briefing across politics, finance, markets, engineering and current affairs. No personalized ranking. No external LLM API."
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


def feed_url(filters: dict | None = None, path: str = "/", **changes) -> str:
    values = dict(filters or {})
    values.update(changes)
    # A category path is authoritative; avoid a conflicting hidden query value.
    if path.startswith("/category/"):
        values.pop("category", None)
    query = [(key, values[key]) for key in FILTER_KEYS if values.get(key) not in (None, "", 1) or (key == "limit" and values.get(key) == 1)]
    return path + ("?" + urlencode(query) if query else "")


def view_article(article) -> dict:
    # NewsOut excludes content even when PUBLIC_FULL_TEXT is enabled upstream.
    item = NewsOut.model_validate(article).model_dump(mode="json")
    item["category_slug"] = SLUG_BY_CATEGORY.get(item["primary_category"], "")
    item["priority_label"] = PRIORITY_LABELS.get(item["importance_level"], "")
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


templates.env.filters["utc_date"] = utc_date
templates.env.filters["utc_iso"] = utc_iso
templates.env.globals.update(feed_url=feed_url, priority_labels=PRIORITY_LABELS)


def render(request: Request, template: str, *, title: str, description: str = DESCRIPTION,
           status_code: int = 200, canonical_path: str | None = None, **context):
    origin = public_origin()
    context.update(
        request=request, title=title, description=description,
        categories=CATEGORIES, active_category=context.get("active_category"),
        edition=datetime.now(timezone.utc),
        canonical=origin + (canonical_path or request.url.path) if origin and status_code == 200 else None,
        share_image=origin + "/assets/share.png" if origin and status_code == 200 else None,
        noindex=status_code != 200, og_type="article" if template == "detail.html" else "website",
    )
    return templates.TemplateResponse(request=request, name=template, context=context, status_code=status_code)


def error_page(request: Request, code: int, message: str, *, reset_path="/"):
    return render(request, "error.html", title=f"{code} — NewsWire", status_code=code,
                  error_code=code, error_message=message, reset_path=reset_path)


def parse_filters(request: Request, category_name: str | None = None) -> dict:
    # Parse here instead of FastAPI Query defaults so invalid forms get a useful HTML response.
    from . import main
    query = request.query_params
    values: dict[str, Any] = {key: query.get(key, "").strip() for key in FILTER_KEYS}
    category_value = category_name or values["category"]
    if category_value and category_value not in SLUG_BY_CATEGORY:
        raise HTTPException(422, "Choose one of the five listed categories.")
    values["category"] = category_value or None
    for key in ("page", "limit"):
        try:
            values[key] = int(values[key] or (1 if key == "page" else 20))
        except ValueError as exc:
            raise HTTPException(422, f"{key.capitalize()} must be a whole number.") from exc
    if values["page"] < 1 or not 1 <= values["limit"] <= 100:
        raise HTTPException(422, "Page must be at least 1 and page size must be between 1 and 100.")
    if len(values["tag"]) > 100:
        raise HTTPException(422, "An exact tag must be at most 100 characters.")
    if values["importance"]:
        levels = main.keywords(values["importance"])
        if not levels or set(levels) - set(IMPORTANCE):
            raise HTTPException(422, "Importance must be comma-separated P0, P1, P2 or P3.")
        values["importance"] = ",".join(level for level in IMPORTANCE if level in levels)
    for key in ("include_keywords", "exclude_keywords"):
        values[key] = ",".join(main.keywords(values[key]))
    return values


def briefing(request: Request, db: Session, *, category_name: str | None = None):
    from . import main
    path = request.url.path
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
    return render(
        request, "feed.html", title=f"{filters['category'] or 'Latest briefing'} — NewsWire",
        description=f"{filters['category']} news, source-linked summaries and a chronological briefing. No personalized ranking." if filters["category"] else DESCRIPTION,
        items=[view_article(item) for item in result["items"]], filters=filters,
        trending=main.trending(db=db), active_category=filters["category"],
        page=page, limit=limit, total=total, pages=pages, filtered=filtered,
        start=(page - 1) * limit + 1 if result["items"] else 0,
        end=(page - 1) * limit + len(result["items"]),
        previous_url=feed_url(filters, path, page=page - 1) if page > 1 else None,
        next_url=feed_url(filters, path, page=page + 1) if page < pages else None,
        first_url=feed_url(filters, path, page=1), feed_path=path,
        reset_url=path if category_name else "/",
    )


@router.get("/", response_class=HTMLResponse, name="website_home")
def home(request: Request, db: Session = Depends(get_db)):
    return briefing(request, db)


@router.get("/category/{slug}", response_class=HTMLResponse, name="website_category")
def category(request: Request, slug: str, db: Session = Depends(get_db)):
    if slug not in CATEGORY_BY_SLUG:
        return error_page(request, 404, "This desk does not exist. Choose a category from the navigation.")
    return briefing(request, db, category_name=CATEGORY_BY_SLUG[slug])


@router.get("/news/{news_id:int}", response_class=HTMLResponse, name="website_detail")
def detail(request: Request, news_id: int, db: Session = Depends(get_db)):
    from . import main
    try:
        item = view_article(main.news_detail(news_id=news_id, db=db))
    except HTTPException as exc:
        return error_page(request, exc.status_code, "This briefing is not available. It may not have been processed yet.")
    description = " ".join(item["summary_bullets"])
    if len(description) > 160:
        description = description[:157].rstrip() + "…"
    return render(request, "detail.html", title=f"{item['title']} — NewsWire",
                  description=description or DESCRIPTION, item=item, active_category=item["primary_category"])


@router.get("/about", response_class=HTMLResponse, name="website_about")
def about(request: Request):
    return render(request, "about.html", title="Our approach — NewsWire", description="How NewsWire works: source-linked analysis, deterministic filters and chronological news. No personalized feed and no external LLM API.")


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
