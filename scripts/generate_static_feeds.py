#!/usr/bin/env python3
"""Generate static RSS 2.0, Atom 1.0, JSON Feed 1.1, OPML 2.0, sitemap.xml & robots.txt."""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from email.utils import format_datetime
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlsplit
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
ATOM_NS = "http://www.w3.org/2005/Atom"
SITEMAP_NS = "http://www.sitemaps.org/schemas/sitemap/0.9"
XML_INVALID_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
DEFAULT_SITE_URL = "https://dicky818.github.io/newswire"


def clean_xml_text(value: Any) -> str:
    if value is None:
        return ""
    return XML_INVALID_RE.sub("", str(value)).strip()


def safe_http_url(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    if any(ch.isspace() or ord(ch) < 32 for ch in raw):
        return None
    try:
        parts = urlsplit(raw)
    except ValueError:
        return None
    if parts.scheme in {"http", "https"} and parts.hostname and not parts.username and not parts.password:
        return raw
    return None


def parse_iso_utc(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _localize(item: dict[str, Any], lang: str) -> tuple[str, list[str]]:
    translations = item.get("translations") if isinstance(item.get("translations"), dict) else {}
    tr = translations.get(lang) if isinstance(translations.get(lang), dict) else None
    if tr and tr.get("title"):
        bullets = tr.get("summary_bullets") if isinstance(tr.get("summary_bullets"), list) else []
        return clean_xml_text(tr["title"]), [clean_xml_text(b) for b in bullets if clean_xml_text(b)]
    bullets = item.get("summary_bullets") if isinstance(item.get("summary_bullets"), list) else []
    return clean_xml_text(item.get("title") or "Untitled"), [clean_xml_text(b) for b in bullets if clean_xml_text(b)]


def _prepare_items(news_payload: dict[str, Any], site_url: str, max_items: int, lang: str) -> list[dict[str, Any]]:
    raw_items = news_payload.get("items") if isinstance(news_payload.get("items"), list) else []
    prepared: list[dict[str, Any]] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        title, bullets = _localize(item, lang)
        dt = parse_iso_utc(item.get("published_at")) or parse_iso_utc(item.get("fetched_at")) or datetime.now(timezone.utc)
        item_id = item.get("id")
        permalink = f"{site_url}/#/news/{item_id}" if item_id is not None else f"{site_url}/"
        ext_url = safe_http_url(item.get("url"))
        media_name = clean_xml_text(item.get("media_name") or "NewsWire")
        category = clean_xml_text(item.get("primary_category") or "")
        importance = clean_xml_text(item.get("importance_level") or "P2")
        sub_tags = [clean_xml_text(t) for t in (item.get("sub_tags") or []) if clean_xml_text(t)]
        tickers = [clean_xml_text(t) for t in (item.get("related_tickers") or []) if clean_xml_text(t)]
        summary_lines = [f"• {b}" for b in bullets[:3]]
        summary_lines.append(f"Source: {media_name}" + (f" ({ext_url})" if ext_url else ""))
        prepared.append({
            "id": str(item_id) if item_id is not None else (ext_url or title),
            "title": title,
            "permalink": permalink,
            "external_url": ext_url,
            "media_name": media_name,
            "category": category,
            "importance": importance,
            "tags": list(dict.fromkeys([t for t in [category, importance, *sub_tags] if t])),
            "tickers": tickers,
            "summary_text": clean_xml_text("\n".join(summary_lines)),
            "dt": dt,
        })
    prepared.sort(key=lambda r: r["dt"], reverse=True)
    return prepared[: max(1, max_items)]


def build_rss_xml(items: list[dict[str, Any]], site_url: str, updated_at: datetime) -> bytes:
    ET.register_namespace("atom", ATOM_NS)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "NewsWire — Global & Markets War Room"
    ET.SubElement(channel, "link").text = f"{site_url}/"
    ET.SubElement(channel, "description").text = (
        "Non-personalized RSS briefing covering US Stocks, HK Stocks, Central Banks & Macro, "
        "Geopolitics, Semiconductors & AI, and Commodities."
    )
    ET.SubElement(channel, "language").text = "zh-Hant"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(updated_at, usegmt=True)
    ET.SubElement(
        channel,
        f"{{{ATOM_NS}}}link",
        {"href": f"{site_url}/feed.xml", "rel": "self", "type": "application/rss+xml"},
    )
    for item in items:
        entry = ET.SubElement(channel, "item")
        ET.SubElement(entry, "title").text = f"[{item['importance']}] {item['title']}"
        ET.SubElement(entry, "link").text = item["external_url"] or item["permalink"]
        guid = ET.SubElement(entry, "guid", {"isPermaLink": "false"})
        guid.text = f"newswire:{item['id']}"
        ET.SubElement(entry, "pubDate").text = format_datetime(item["dt"], usegmt=True)
        if item["category"]:
            ET.SubElement(entry, "category").text = item["category"]
        ET.SubElement(entry, "description").text = item["summary_text"]
        ET.SubElement(entry, "author").text = item["media_name"]
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True) + b"\n"


def build_atom_xml(items: list[dict[str, Any]], site_url: str, updated_at: datetime) -> bytes:
    ET.register_namespace("", ATOM_NS)
    feed = ET.Element(f"{{{ATOM_NS}}}feed")
    ET.SubElement(feed, f"{{{ATOM_NS}}}id").text = f"{site_url}/"
    ET.SubElement(feed, f"{{{ATOM_NS}}}title").text = "NewsWire — Global & Markets War Room"
    ET.SubElement(feed, f"{{{ATOM_NS}}}subtitle").text = (
        "Explainable composite-heat briefings across 6 vertical desks with source attribution."
    )
    ET.SubElement(feed, f"{{{ATOM_NS}}}updated").text = updated_at.isoformat().replace("+00:00", "Z")
    ET.SubElement(feed, f"{{{ATOM_NS}}}link", {"href": f"{site_url}/", "rel": "alternate", "type": "text/html"})
    ET.SubElement(feed, f"{{{ATOM_NS}}}link", {"href": f"{site_url}/atom.xml", "rel": "self", "type": "application/atom+xml"})
    for item in items:
        entry = ET.SubElement(feed, f"{{{ATOM_NS}}}entry")
        ET.SubElement(entry, f"{{{ATOM_NS}}}id").text = f"urn:newswire:item:{item['id']}"
        ET.SubElement(entry, f"{{{ATOM_NS}}}title").text = f"[{item['importance']}] {item['title']}"
        ET.SubElement(entry, f"{{{ATOM_NS}}}updated").text = item["dt"].isoformat().replace("+00:00", "Z")
        ET.SubElement(entry, f"{{{ATOM_NS}}}published").text = item["dt"].isoformat().replace("+00:00", "Z")
        ET.SubElement(entry, f"{{{ATOM_NS}}}link", {"href": item["external_url"] or item["permalink"], "rel": "alternate"})
        author = ET.SubElement(entry, f"{{{ATOM_NS}}}author")
        ET.SubElement(author, f"{{{ATOM_NS}}}name").text = item["media_name"]
        if item["category"]:
            ET.SubElement(entry, f"{{{ATOM_NS}}}category", {"term": item["category"]})
        ET.SubElement(entry, f"{{{ATOM_NS}}}summary", {"type": "text"}).text = item["summary_text"]
    return ET.tostring(feed, encoding="utf-8", xml_declaration=True) + b"\n"


def build_json_feed(items: list[dict[str, Any]], site_url: str) -> str:
    payload: dict[str, Any] = {
        "version": "https://jsonfeed.org/version/1.1",
        "title": "NewsWire — Global & Markets War Room",
        "home_page_url": f"{site_url}/",
        "feed_url": f"{site_url}/feed.json",
        "description": "Source-attributed multi-desk newsroom feed with deterministic offline summaries.",
        "language": "zh-Hant",
        "items": [],
    }
    for item in items:
        entry: dict[str, Any] = {
            "id": str(item["id"]),
            "url": item["permalink"],
            "title": f"[{item['importance']}] {item['title']}",
            "content_text": item["summary_text"],
            "date_published": item["dt"].isoformat().replace("+00:00", "Z"),
            "tags": item["tags"],
            "authors": [{"name": item["media_name"]}],
            "_newswire": {
                "desk": item["category"],
                "importance": item["importance"],
                "tickers": item["tickers"],
            },
        }
        if item["external_url"]:
            entry["external_url"] = item["external_url"]
        payload["items"].append(entry)
    return json.dumps(payload, ensure_ascii=False, indent=2) + "\n"


def build_opml(feeds: list[dict[str, Any]], updated_at: datetime) -> bytes:
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "NewsWire Verified Sources"
    ET.SubElement(head, "dateCreated").text = format_datetime(updated_at, usegmt=True)
    body = ET.SubElement(opml, "body")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for f in feeds:
        if not isinstance(f, dict) or not f.get("enabled", True):
            continue
        url = safe_http_url(f.get("url"))
        if not url:
            continue
        desk = clean_xml_text(f.get("category_hint") or "General")
        grouped[desk].append({
            "title": clean_xml_text(f.get("media_name") or f.get("name") or url),
            "xmlUrl": url,
            "name": clean_xml_text(f.get("name") or ""),
        })

    for desk in sorted(grouped):
        folder = ET.SubElement(body, "outline", {"text": desk, "title": desk})
        for src in sorted(grouped[desk], key=lambda s: s["title"].lower()):
            ET.SubElement(
                folder,
                "outline",
                {
                    "type": "rss",
                    "text": src["title"],
                    "title": src["title"],
                    "xmlUrl": src["xmlUrl"],
                },
            )
    return ET.tostring(opml, encoding="utf-8", xml_declaration=True) + b"\n"


def build_sitemap_xml(site_url: str, updated_at: datetime) -> bytes:
    ET.register_namespace("", SITEMAP_NS)
    urlset = ET.Element(f"{{{SITEMAP_NS}}}urlset")
    lastmod = updated_at.date().isoformat()
    paths = [
        (f"{site_url}/", "1.0", "hourly"),
        (f"{site_url}/feed.xml", "0.8", "hourly"),
        (f"{site_url}/atom.xml", "0.8", "hourly"),
        (f"{site_url}/feed.json", "0.8", "hourly"),
        (f"{site_url}/feeds.opml", "0.6", "weekly"),
    ]
    for loc, priority, changefreq in paths:
        url_el = ET.SubElement(urlset, f"{{{SITEMAP_NS}}}url")
        ET.SubElement(url_el, f"{{{SITEMAP_NS}}}loc").text = loc
        ET.SubElement(url_el, f"{{{SITEMAP_NS}}}lastmod").text = lastmod
        ET.SubElement(url_el, f"{{{SITEMAP_NS}}}changefreq").text = changefreq
        ET.SubElement(url_el, f"{{{SITEMAP_NS}}}priority").text = priority
    return ET.tostring(urlset, encoding="utf-8", xml_declaration=True) + b"\n"


def build_robots_txt(site_url: str) -> str:
    return f"User-agent: *\nAllow: /\n\nSitemap: {site_url}/sitemap.xml\n"


def atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def generate_all(
    news_payload: dict[str, Any],
    feeds: list[dict[str, Any]],
    output_dir: Path,
    *,
    site_url: str = DEFAULT_SITE_URL,
    max_items: int = 50,
    lang: str = "zh-Hant",
) -> list[str]:
    clean_site = site_url.rstrip("/")
    updated_at = (
        parse_iso_utc(news_payload.get("last_crawl_at"))
        or parse_iso_utc(news_payload.get("generated_at"))
        or datetime.now(timezone.utc)
    )
    items = _prepare_items(news_payload, clean_site, max_items, lang)
    outputs: dict[str, bytes] = {
        "feed.xml": build_rss_xml(items, clean_site, updated_at),
        "atom.xml": build_atom_xml(items, clean_site, updated_at),
        "feed.json": build_json_feed(items, clean_site).encode("utf-8"),
        "feeds.opml": build_opml(feeds, updated_at),
        "sitemap.xml": build_sitemap_xml(clean_site, updated_at),
        "robots.txt": build_robots_txt(clean_site).encode("utf-8"),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, content in outputs.items():
        atomic_write_bytes(output_dir / name, content)
    return list(outputs.keys())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate static RSS/Atom/JSON Feed/OPML/sitemap/robots outputs.")
    parser.add_argument("--news", type=Path, default=ROOT / "data" / "news.json")
    parser.add_argument("--feeds", type=Path, default=ROOT / "feeds.json")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "_site")
    parser.add_argument("--site-url", default=DEFAULT_SITE_URL)
    parser.add_argument("--max-items", type=int, default=50)
    parser.add_argument("--lang", choices=("zh-Hant", "en"), default="zh-Hant")
    args = parser.parse_args(argv)

    news_payload = json.loads(args.news.read_text(encoding="utf-8")) if args.news.is_file() else {}
    feeds = json.loads(args.feeds.read_text(encoding="utf-8")) if args.feeds.is_file() else []
    written = generate_all(
        news_payload,
        feeds if isinstance(feeds, list) else [],
        args.output_dir,
        site_url=args.site_url,
        max_items=args.max_items,
        lang=args.lang,
    )
    print(f"Generated static feeds in {args.output_dir}: {', '.join(written)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
