#!/usr/bin/env python3
"""Evaluate a candidate RSS/Atom feed for NewsWire (stdlib-first, Python 3.10+).

Checks public-URL safety, HTTP headers (ETag/Last-Modified), response size,
robots.txt permissions, tracking query parameters, detected language, and
local 3-bullet summary pass rate using app.processor.analyze_locally.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html import unescape
import ipaddress
import json
from pathlib import Path
import re
import socket
import sys
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urljoin, urlsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET

USER_AGENT = "NewsWireFeedProbe/1.0 (+https://github.com/Dicky818/newswire; RSS evaluation)"
MAX_RESPONSE_BYTES = 3_000_000
TRACKING_EXACT = {"fbclid", "gclid", "at_medium", "at_campaign", "ref", "ocid"}
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_SIMPLIFIED_MARKERS = set(
    "万与业个为举于亏产亿价优会伟体余债储党军决净准减划则动历压发变后国学实币布并应开当态总战报拟损无时暂术机条构档桥气汇没测济润涨湾点现电称税签紧纪经统绩续维网联胀腾苹获营规览计认议讯设证试说财货贷资车软辉达过进选采铁银长闭间险预馆验"
)
_TRADITIONAL_MARKERS = set(
    "並佈個偉債價億優儲則動匯國報壓學實幣後態應戰採損擬於時暫會條業構橋機檔歷氣決沒淨減測準漲潤濟灣為無營獲現產畫當發稅稱簽紀統經維網緊總績續聯脹臺與舉萬蘋虧術規覽計訊設試認說證議變財貨貸資車軍軟輝進過達選銀鐵長閉開間險電預餘館騰驗體點黨"
)


def find_repo_root() -> Path | None:
    candidates = [Path(__file__).resolve().parent, Path.cwd()]
    for start in candidates:
        for directory in (start, *start.parents):
            if (directory / "app" / "processor.py").is_file():
                return directory
    return None


def import_processor():
    root = find_repo_root()
    if root is not None and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    from app.processor import InsufficientTextError, analyze_locally

    return analyze_locally, InsufficientTextError


def check_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
        raise ValueError("Only public http(s) URLs without credentials are allowed")
    if parts.port not in {None, 80, 443}:
        raise ValueError("Non-standard destination port is not allowed")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
        raise ValueError("Private, loopback or non-global destination blocked")


def fetch_url(url: str, timeout: float, max_bytes: int = MAX_RESPONSE_BYTES) -> tuple[bytes, dict[str, str], int]:
    current = url
    for _ in range(6):
        check_public_url(current)
        req = Request(current, headers={"User-Agent": USER_AGENT})
        try:
            with urlopen(req, timeout=timeout) as resp:
                status = getattr(resp, "status", 200)
                if status in {301, 302, 303, 307, 308} and resp.headers.get("Location"):
                    current = urljoin(current, resp.headers["Location"])
                    continue
                data = resp.read(max_bytes + 1)
                headers = {k.lower(): v for k, v in resp.headers.items()}
                return data, headers, int(status)
        except HTTPError as exc:
            if exc.code in {301, 302, 303, 307, 308} and exc.headers.get("Location"):
                current = urljoin(current, exc.headers["Location"])
                continue
            raise
    raise ValueError("Too many redirects")


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    if not re.search(r"</?[A-Za-z][^>]*>", raw):
        return unescape(raw).strip()
    try:
        import trafilatura

        extracted = trafilatura.html2txt("<html><body>" + raw + "</body></html>")
        if extracted:
            return extracted.strip()
    except Exception:
        pass
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", unescape(text)).strip()


def detect_tracking_params(url: str) -> list[str]:
    parts = urlsplit(url)
    found = []
    for key, _ in parse_qsl(parts.query, keep_blank_values=True):
        low = key.lower()
        if low.startswith("utm_") or low.startswith("syn-") or low in TRACKING_EXACT:
            found.append(key)
    return sorted(set(found))


def detect_language(samples: list[str]) -> str:
    combined = " ".join(samples)
    cjk_count = len(_CJK_RE.findall(combined))
    alpha_count = sum(1 for ch in combined if ch.isascii() and ch.isalpha())
    if cjk_count == 0 or (alpha_count > 0 and cjk_count / (cjk_count + alpha_count) < 0.15):
        return "en"
    trad = sum(1 for ch in combined if ch in _TRADITIONAL_MARKERS)
    simp = sum(1 for ch in combined if ch in _SIMPLIFIED_MARKERS)
    return "zh-Hans" if simp > trad else "zh-Hant"


def _parse_date(raw: str | None) -> datetime | None:
    if not raw:
        return None
    raw = raw.strip()
    try:
        dt = parsedate_to_datetime(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def parse_feed_bytes(raw: bytes) -> tuple[str, list[dict[str, Any]]]:
    try:
        import feedparser

        parsed = feedparser.parse(raw)
        entries = []
        for entry in parsed.entries:
            summary = entry.get("summary", "")
            if entry.get("content"):
                summary = entry["content"][0].get("value", summary)
            pub_raw = entry.get("published") or entry.get("updated")
            dt = _parse_date(pub_raw)
            entries.append(
                {
                    "title": str(entry.get("title", "")).strip(),
                    "link": str(entry.get("link", "")).strip(),
                    "summary": summary or "",
                    "published_at": dt,
                }
            )
        return str(parsed.feed.get("title", "")).strip(), entries
    except ImportError:
        pass

    root = ET.fromstring(raw)
    tag = root.tag.lower()
    entries: list[dict[str, Any]] = []
    if tag.endswith("feed"):
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        title_node = root.find("atom:title", ns)
        if title_node is None:
            title_node = root.find("title")
        feed_title = (title_node.text or "").strip() if title_node is not None else ""
        nodes = root.findall("atom:entry", ns) or root.findall("entry")
        for node in nodes:
            t_node = node.find("atom:title", ns)
            if t_node is None:
                t_node = node.find("title")
            link = ""
            for l_node in node.findall("atom:link", ns) or node.findall("link"):
                href = l_node.attrib.get("href", "")
                rel = l_node.attrib.get("rel", "alternate")
                if href and rel == "alternate":
                    link = href
                    break
                if href and not link:
                    link = href
            s_node = node.find("atom:content", ns)
            if s_node is None:
                s_node = node.find("atom:summary", ns)
            if s_node is None:
                s_node = node.find("content")
            if s_node is None:
                s_node = node.find("summary")
            p_node = node.find("atom:published", ns)
            if p_node is None:
                p_node = node.find("atom:updated", ns)
            if p_node is None:
                p_node = node.find("published") or node.find("updated")
            entries.append(
                {
                    "title": (t_node.text or "").strip() if t_node is not None else "",
                    "link": link.strip(),
                    "summary": (s_node.text or "").strip() if s_node is not None else "",
                    "published_at": _parse_date(p_node.text if p_node is not None else None),
                }
            )
        return feed_title, entries

    channel_title = (root.findtext(".//channel/title") or "").strip()
    for item in root.findall(".//item"):
        entries.append(
            {
                "title": (item.findtext("title") or "").strip(),
                "link": (item.findtext("link") or "").strip(),
                "summary": (item.findtext("description") or "").strip(),
                "published_at": _parse_date(item.findtext("pubDate")),
            }
        )
    return channel_title, entries


def recommend_tier(entries: list[dict[str, Any]]) -> str:
    dated = sorted((e["published_at"] for e in entries if e.get("published_at")), reverse=True)
    if len(dated) < 2:
        return "slow"
    span_hours = (dated[0] - dated[-1]).total_seconds() / 3600.0
    if span_hours <= 0:
        return "fast"
    per_day = (len(dated) - 1) / (span_hours / 24.0)
    if per_day >= 12:
        return "fast"
    if per_day >= 3:
        return "std"
    return "slow"


def check_robots(url: str, timeout: float, cache: dict[str, RobotFileParser]) -> tuple[bool, str | None]:
    parts = urlsplit(url)
    origin = f"{parts.scheme}://{parts.netloc}"
    if origin not in cache:
        parser = RobotFileParser(origin + "/robots.txt")
        try:
            data, _, _ = fetch_url(origin + "/robots.txt", timeout=timeout, max_bytes=512_000)
            parser.parse(data.decode("utf-8", errors="replace").splitlines())
        except HTTPError as exc:
            if exc.code == 404:
                parser.parse([])
            else:
                parser.parse(["User-agent: *", "Disallow: /"])
                cache[origin] = parser
                return False, f"robots.txt HTTP {exc.code}"
        except Exception as exc:
            parser.parse(["User-agent: *", "Disallow: /"])
            cache[origin] = parser
            return False, f"robots.txt error: {exc}"
        cache[origin] = parser
    allowed = cache[origin].can_fetch(USER_AGENT, url)
    return allowed, None if allowed else "robots.txt disallows article extraction"


def probe_feed(
    *,
    url: str | None,
    file_path: Path | None,
    name: str,
    media: str,
    sample_size: int,
    timeout: float,
    skip_article_fetch: bool,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    headers: dict[str, str] = {}
    http_status: int | None = None
    response_bytes = 0
    offline = file_path is not None

    if file_path is not None:
        raw = file_path.read_bytes()
        response_bytes = len(raw)
        source_label = str(file_path)
    elif url:
        source_label = url
        try:
            raw, headers, http_status = fetch_url(url, timeout=timeout)
            response_bytes = len(raw)
            if response_bytes > MAX_RESPONSE_BYTES:
                warnings.append(f"Feed response exceeds {MAX_RESPONSE_BYTES} bytes")
                raw = raw[:MAX_RESPONSE_BYTES]
        except Exception as exc:
            return {
                "name": name,
                "media_name": media,
                "source": source_label,
                "http_status": getattr(exc, "code", None),
                "entries_total": 0,
                "sampled": 0,
                "pass_count": 0,
                "pass_rate": 0.0,
                "insufficient_count": 0,
                "paywalled_suspected": getattr(exc, "code", None) in {401, 403},
                "category_distribution": {},
                "importance_distribution": {},
                "detected_lang": "unknown",
                "recommended_tier": "slow",
                "tracking_params_found": [],
                "etag_present": False,
                "last_modified_present": False,
                "errors": [str(exc)],
                "warnings": [],
                "verdict": "REJECT",
            }
    else:
        raise ValueError("Provide either --url or --file")

    try:
        feed_title, entries = parse_feed_bytes(raw)
    except Exception as exc:
        return {
            "name": name,
            "media_name": media,
            "source": source_label,
            "http_status": http_status,
            "entries_total": 0,
            "sampled": 0,
            "pass_count": 0,
            "pass_rate": 0.0,
            "insufficient_count": 0,
            "paywalled_suspected": False,
            "category_distribution": {},
            "importance_distribution": {},
            "detected_lang": "unknown",
            "recommended_tier": "slow",
            "tracking_params_found": [],
            "etag_present": "etag" in headers,
            "last_modified_present": "last-modified" in headers,
            "errors": [f"Feed parse error: {exc}"],
            "warnings": warnings,
            "verdict": "REJECT",
        }

    if not entries:
        return {
            "name": name,
            "media_name": media,
            "source": source_label,
            "feed_title": feed_title,
            "http_status": http_status,
            "entries_total": 0,
            "sampled": 0,
            "pass_count": 0,
            "pass_rate": 0.0,
            "insufficient_count": 0,
            "paywalled_suspected": False,
            "category_distribution": {},
            "importance_distribution": {},
            "detected_lang": "unknown",
            "recommended_tier": "slow",
            "tracking_params_found": [],
            "etag_present": "etag" in headers,
            "last_modified_present": "last-modified" in headers,
            "errors": ["No RSS/Atom entries found"],
            "warnings": warnings,
            "verdict": "REJECT",
        }

    analyze_locally, InsufficientTextError = import_processor()
    sampled = entries[: max(1, sample_size)]
    robots_cache: dict[str, RobotFileParser] = {}
    tracking_params: set[str] = set()
    categories: Counter[str] = Counter()
    importance: Counter[str] = Counter()
    lang_samples: list[str] = []
    pass_count = 0
    insufficient_count = 0
    article_blocked_count = 0

    for idx, entry in enumerate(sampled, 1):
        title = entry["title"]
        link = entry["link"]
        if link:
            tracking_params.update(detect_tracking_params(link))
        text = strip_html(entry["summary"])
        if not offline and not skip_article_fetch and link:
            try:
                allowed, reason = check_robots(link, timeout, robots_cache)
                if not allowed:
                    article_blocked_count += 1
                    if reason:
                        warnings.append(f"entry {idx}: {reason}")
                else:
                    html_bytes, _, _ = fetch_url(link, timeout=timeout)
                    html = html_bytes.decode("utf-8", errors="replace")
                    extracted = None
                    try:
                        import trafilatura

                        extracted = trafilatura.extract(
                            html, include_comments=False, include_tables=False, favor_precision=True
                        )
                    except ImportError:
                        extracted = None
                    if extracted and len(extracted.strip()) >= 100:
                        text = extracted.strip()
            except HTTPError as exc:
                if exc.code in {401, 403, 451}:
                    article_blocked_count += 1
                warnings.append(f"entry {idx}: article HTTP {exc.code}")
            except (URLError, ValueError, OSError) as exc:
                warnings.append(f"entry {idx}: article fetch skipped ({exc})")

        lang_samples.append(f"{title} {text}")
        if not title or not text:
            insufficient_count += 1
            continue
        try:
            analysis = analyze_locally(idx, title, text)
            pass_count += 1
            categories[analysis["primary_category"]] += 1
            importance[analysis["importance_level"]] += 1
        except (InsufficientTextError, ValueError):
            insufficient_count += 1

    sampled_count = len(sampled)
    pass_rate = round(pass_count / sampled_count, 2) if sampled_count else 0.0
    paywalled_suspected = article_blocked_count > 0 and article_blocked_count >= max(1, sampled_count // 2)

    if pass_count == 0:
        verdict = "REJECT"
    elif paywalled_suspected or pass_rate < 0.6:
        verdict = "PASS_RSS_ONLY"
    else:
        verdict = "PASS"

    return {
        "name": name,
        "media_name": media or feed_title,
        "feed_title": feed_title,
        "source": source_label,
        "http_status": http_status,
        "response_bytes": response_bytes,
        "entries_total": len(entries),
        "sampled": sampled_count,
        "pass_count": pass_count,
        "pass_rate": pass_rate,
        "insufficient_count": insufficient_count,
        "paywalled_suspected": paywalled_suspected,
        "category_distribution": dict(categories),
        "importance_distribution": dict(importance),
        "detected_lang": detect_language(lang_samples),
        "recommended_tier": recommend_tier(entries),
        "tracking_params_found": sorted(tracking_params),
        "etag_present": "etag" in headers,
        "last_modified_present": "last-modified" in headers,
        "errors": errors,
        "warnings": warnings[:10],
        "verdict": verdict,
    }


def format_markdown(result: dict[str, Any]) -> str:
    lines = [
        f"## Feed Probe Report: `{result['name']}` ({result['verdict']})",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Source | `{result['source']}` |",
        f"| Media | {result.get('media_name', '')} |",
        f"| HTTP Status | {result.get('http_status', 'offline')} |",
        f"| Entries Total / Sampled | {result['entries_total']} / {result['sampled']} |",
        f"| 3-Bullet Pass Rate | {result['pass_count']}/{result['sampled']} ({int(result['pass_rate'] * 100)}%) |",
        f"| Paywalled Suspected | {result['paywalled_suspected']} |",
        f"| Detected Language | `{result['detected_lang']}` |",
        f"| Recommended Tier | `{result['recommended_tier']}` |",
        f"| ETag / Last-Modified | {result['etag_present']} / {result['last_modified_present']} |",
        f"| Tracking Params | {', '.join(result['tracking_params_found']) or 'none'} |",
        f"| Categories | {json.dumps(result['category_distribution'], ensure_ascii=False)} |",
        f"| Importance | {json.dumps(result['importance_distribution'], ensure_ascii=False)} |",
    ]
    if result["errors"]:
        lines += ["", "### Errors", *(f"- {e}" for e in result["errors"])]
    if result["warnings"]:
        lines += ["", "### Warnings", *(f"- {w}" for w in result["warnings"])]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Probe and evaluate a candidate NewsWire RSS/Atom feed.")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--url", help="Live RSS/Atom feed URL (http/https public IP only)")
    group.add_argument("--file", type=Path, help="Local RSS/Atom XML file for offline testing")
    parser.add_argument("--name", default="candidate-feed", help="Proposed feed slug")
    parser.add_argument("--media", default="", help="Publisher display name")
    parser.add_argument("--sample", type=int, default=5, help="Number of entries to analyze")
    parser.add_argument("--timeout", type=float, default=15.0, help="HTTP timeout in seconds")
    parser.add_argument("--skip-article-fetch", action="store_true", help="Analyze RSS text only without fetching article HTML")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    args = parser.parse_args(argv)

    result = probe_feed(
        url=args.url,
        file_path=args.file,
        name=args.name,
        media=args.media,
        sample_size=args.sample,
        timeout=args.timeout,
        skip_article_fetch=args.skip_article_fetch,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(format_markdown(result))
    return 0 if result["verdict"] != "REJECT" else 1


if __name__ == "__main__":
    raise SystemExit(main())
