import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import generate_static_feeds as gsf  # noqa: E402


def test_generate_static_feeds_xml_json_escaping_and_filtering(tmp_path):
    news = {
        "last_crawl_at": "2026-12-25T01:00:00Z",
        "items": [
            {
                "id": 1,
                "title": "Markets & <Tech> \"rally\" 'today'\x00",
                "url": "https://example.test/markets?a=1&b=2",
                "media_name": "CNBC",
                "primary_category": "US Stocks",
                "importance_level": "P1",
                "sub_tags": ["Earnings"],
                "related_tickers": ["NVDA"],
                "published_at": "2026-12-25T00:50:00Z",
                "summary_bullets": ["Point <1> & more.", "Point 2.", "Point 3."],
            },
            {
                "id": 2,
                "title": "Unsafe link item",
                "url": "javascript:alert(1)",
                "media_name": "Bad Wire",
                "primary_category": "Geopolitics",
                "importance_level": "P2",
                "published_at": "2026-12-25T00:40:00Z",
                "summary_bullets": ["Summary line."],
            },
        ],
    }
    feeds = [
        {"name": "cnbc-markets", "media_name": "CNBC Markets", "url": "https://example.test/rss.xml", "category_hint": "US Stocks", "enabled": True},
        {"name": "disabled-feed", "media_name": "Disabled", "url": "https://example.test/off.xml", "category_hint": "HK Stocks", "enabled": False},
        {"name": "bad-scheme", "media_name": "Bad", "url": "javascript:alert(1)", "category_hint": "Geopolitics", "enabled": True},
    ]

    written = gsf.generate_all(news, feeds, tmp_path, site_url="https://dicky818.github.io/newswire", max_items=10)
    assert set(written) == {"feed.xml", "atom.xml", "feed.json", "feeds.opml", "sitemap.xml", "robots.txt"}

    # RSS 2.0 parses cleanly and sanitizes javascript: URLs
    rss_root = ET.fromstring((tmp_path / "feed.xml").read_bytes())
    rss_items = rss_root.findall("./channel/item")
    assert len(rss_items) == 2
    assert "Markets & <Tech>" in rss_items[0].findtext("title")
    assert rss_items[0].findtext("link") == "https://example.test/markets?a=1&b=2"
    assert rss_items[1].findtext("link") == "https://dicky818.github.io/newswire/#/news/2"

    # Atom 1.0 parses cleanly
    atom_root = ET.fromstring((tmp_path / "atom.xml").read_bytes())
    ns = {"a": "http://www.w3.org/2005/Atom"}
    assert len(atom_root.findall("a:entry", ns)) == 2

    # JSON Feed 1.1 validates schema & excludes unsafe external_url
    jf = json.loads((tmp_path / "feed.json").read_text(encoding="utf-8"))
    assert jf["version"] == "https://jsonfeed.org/version/1.1"
    assert len(jf["items"]) == 2
    assert jf["items"][0]["external_url"] == "https://example.test/markets?a=1&b=2"
    assert "external_url" not in jf["items"][1]

    # OPML groups enabled valid feeds only
    opml_root = ET.fromstring((tmp_path / "feeds.opml").read_bytes())
    leaf_outlines = opml_root.findall(".//outline[@type='rss']")
    assert [o.attrib["title"] for o in leaf_outlines] == ["CNBC Markets"]

    # Sitemap has no # fragments
    sm_root = ET.fromstring((tmp_path / "sitemap.xml").read_bytes())
    locs = [el.text for el in sm_root.findall(".//{http://www.sitemaps.org/schemas/sitemap/0.9}loc")]
    assert "https://dicky818.github.io/newswire/" in locs
    assert "https://dicky818.github.io/newswire/feed.xml" in locs
    assert all("#" not in loc for loc in locs)

    # robots.txt points to sitemap.xml
    robots = (tmp_path / "robots.txt").read_text(encoding="utf-8")
    assert "Sitemap: https://dicky818.github.io/newswire/sitemap.xml" in robots
