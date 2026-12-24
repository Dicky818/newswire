"""Bilingual UI contract: isolated SQLite, no lifespan, production DB or RSS."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urlsplit

import pytest
from starlette.requests import Request

from app import i18n, scheduled, website
from test_website import BULLETS, NOW, Document, html_response, client, news_factory, session_factory  # noqa: F401


@pytest.fixture
def locale_client(client):
    client.default_language = None
    return client


def query(href):
    return parse_qs(urlsplit(href).query)


@pytest.mark.parametrize("params,cookie,header,expected", [
    ({}, None, None, "zh-Hant"),
    ({}, None, "en-US,en;q=0.9", "en"),
    ({}, None, "zh-TW,en;q=0.8", "zh-Hant"),
    ({}, None, "fr-FR, en-GB;q=0.7,zh;q=0.8", "zh-Hant"),
    ({}, None, "zh;q=0,en;q=0.2", "en"),
    ({}, None, "en;q=bad,fr;q=1", "zh-Hant"),
    ({}, None, "en;q=2,zh;q=0", "zh-Hant"),
    ({}, "en", "zh-TW", "en"),
    ({}, "zh-Hant", "en-US", "zh-Hant"),
    ({}, "invalid", "en-US", "en"),
    ({"lang": "zh-Hant"}, "en", "en-US", "zh-Hant"),
    ({"lang": "en"}, "zh-Hant", "zh-TW", "en"),
    ({"lang": "zh-CN"}, "en", "en-US", "zh-Hant"),
    ({"lang": ""}, "en", "en-US", "zh-Hant"),
    ({"lang": "https://evil.test"}, "en", "en-US", "zh-Hant"),
])
def test_language_precedence(locale_client, params, cookie, header, expected):
    if cookie:
        locale_client.cookies.set(i18n.COOKIE_NAME, cookie)
    headers = {"Accept-Language": header} if header else {}
    response = locale_client.get("/about", params=params, headers=headers)
    doc = html_response(response)
    assert doc.one("html").attrs["lang"] == expected
    assert response.headers["content-language"] == expected
    assert "Accept-Language" in response.headers["vary"]
    assert "Cookie" in response.headers["vary"]
    assert "set-cookie" not in response.headers
    assert doc.one("a", **{"data-language": expected}).attrs["aria-current"] == "true"
    alternate = "en" if expected == "zh-Hant" else "zh-Hant"
    assert "aria-current" not in doc.one("a", **{"data-language": alternate}).attrs


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_feed_ui_and_api_values(locale_client, news_factory, lang):
    article = news_factory()
    doc = html_response(locale_client.get("/", params={"lang": lang}))
    assert doc.news_ids == [article.id]
    assert doc.one("h1").text == i18n.t("latest", lang) + "."
    assert doc.one("input", name="lang").attrs == {"type": "hidden", "name": "lang", "value": lang}
    assert doc.one("input", name="include_keywords").attrs["placeholder"] == i18n.t("search_placeholder", lang)
    options = doc.find("option")
    for _, category in website.CATEGORIES:
        option = next(node for node in options if node.attrs.get("value") == category)
        assert option.text == i18n.t("category." + category, lang)
    assert "P2" in doc.root.text
    assert i18n.t("priority.P2", lang) in doc.root.text
    assert i18n.t("read_summary", lang) in doc.root.text
    assert i18n.t("updated_hourly", lang) in doc.root.text
    assert i18n.t("no_refresh", lang) in doc.root.text
    assert i18n.t("content_switching", lang) in doc.root.text
    assert article.title in doc.root.text and BULLETS[0] in doc.root.text
    # Source names, topics, entities and backend enums remain verbatim.
    assert "Infrastructure" in doc.root.text
    assert doc.one("p", **{"class": "summary-preview"}).attrs["lang"] == "zh-Hant"
    assert i18n.t("pagination", lang) == doc.one("nav", **{"class": "pagination"}).attrs["aria-label"]


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("slug,name", website.CATEGORIES)
def test_category_ui(locale_client, news_factory, lang, slug, name):
    article = news_factory(primary_category=name)
    doc = html_response(locale_client.get(f"/category/{slug}", params={"lang": lang}))
    assert doc.news_ids == [article.id]
    assert doc.one("title").text == i18n.t("category." + name, lang) + " — NewsWire"
    assert doc.one("a", **{"aria-current": "page"}).text == i18n.t("category." + name, lang)
    assert not doc.find("select", name="category")


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("path", ["/", "/about", "/category/semiconductors-ai"])
def test_language_specific_seo(locale_client, monkeypatch, lang, path):
    monkeypatch.setenv("PUBLIC_SITE_URL", "https://news.example.test")
    response = locale_client.get(path, params={"lang": lang}, headers={"Host": "secret.internal", "X-Forwarded-Host": "evil.test"})
    doc = html_response(response)
    assert doc.one("meta", property="og:locale").attrs["content"] == i18n.OG_LOCALES[lang]
    other = "en" if lang == "zh-Hant" else "zh-Hant"
    assert doc.one("meta", property="og:locale:alternate").attrs["content"] == i18n.OG_LOCALES[other]
    assert doc.one("link", rel="canonical").attrs["href"] == f"https://news.example.test{path}?lang={lang}"
    for code in i18n.LANGUAGES:
        assert doc.one("link", rel="alternate", hreflang=code).attrs["href"] == f"https://news.example.test{path}?lang={code}"
    assert doc.one("link", rel="alternate", hreflang="x-default").attrs["href"].endswith("lang=zh-Hant")
    assert doc.one("meta", name="description").attrs["content"] == i18n.t("about_description" if path == "/about" else "category_description" if path.startswith("/category") else "description", lang, category=i18n.t("category.Semiconductors & AI", lang))
    assert "secret.internal" not in response.text and "evil.test" not in response.text


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_filters_pages_detail_and_toggle_preserved(locale_client, news_factory, lang):
    articles = [news_factory(importance_level="P1", title=f"Bridge report {n}") for n in range(4)]
    params = {"lang": lang, "category": "Semiconductors & AI", "importance": "P1,P2", "tag": "Infrastructure", "include_keywords": "Bridge", "exclude_keywords": "rumor", "page": "2", "limit": "1"}
    doc = html_response(locale_client.get("/", params=params))
    assert doc.news_ids == [articles[2].id]
    assert doc.one("input", name="page").attrs["value"] == "2"
    other = "en" if lang == "zh-Hant" else "zh-Hant"
    toggle = doc.one("a", **{"data-language": other}).attrs["href"]
    assert urlsplit(toggle).path == "/"
    assert query(toggle) == {key: [value] for key, value in {**params, "lang": other}.items()}
    switched = html_response(locale_client.get(toggle))
    assert switched.news_ids == doc.news_ids
    assert query(doc.one("a", rel="next").attrs["href"]) == {key: [value] for key, value in {**params, "page": "3"}.items()}
    article_link = doc.one("a", **{"class": "story-link"}).attrs["href"]
    assert query(article_link) == {key: [value] for key, value in params.items()}
    detail = html_response(locale_client.get(article_link))
    detail_toggle = detail.one("a", **{"data-language": other}).attrs["href"]
    assert urlsplit(detail_toggle).path == f"/news/{articles[2].id}"
    assert query(detail_toggle) == {key: [value] for key, value in {**params, "lang": other}.items()}
    back = detail.one("a", **{"class": "back-link"}).attrs["href"]
    assert query(back) == {key: [value] for key, value in params.items() if key != "category"}
    about_link = doc.one("a", **{"class": "approach-link utility"}).attrs["href"]
    assert query(about_link) == {key: [value] for key, value in params.items()}
    about_doc = html_response(locale_client.get(about_link))
    assert query(about_doc.one("a", **{"data-language": other}).attrs["href"])["page"] == ["2"]
    # Tag changes preserve all other controls, including current page.
    tag_link = next(node for node in detail.find("a") if query(node.attrs.get("href", "")).get("tag") == ["Acme Institute"])
    assert query(tag_link.attrs["href"]) == {key: [value] for key, value in {**params, "tag": "Acme Institute"}.items()}


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("params,key", [
    ({"category": "nope"}, "error_category"), ({"importance": "P9"}, "error_importance"),
    ({"page": "two"}, "error_page_number"), ({"limit": "two"}, "error_limit_number"),
    ({"page": "0"}, "error_page_range"), ({"tag": "x" * 101}, "error_tag"),
    ({"include_keywords": "x" * 101}, "error_keywords"),
])
def test_filter_errors_bilingual(locale_client, lang, params, key):
    doc = html_response(locale_client.get("/", params={**params, "lang": lang}), 422)
    assert i18n.t(key, lang) in doc.root.text
    assert doc.one("meta", name="robots").attrs["content"] == "noindex, follow"
    assert not doc.find("link", rel="canonical")
    assert doc.one("a", **{"class": "button primary"}).attrs["href"] == f"/?lang={lang}"


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("path,key", [("/news/999", "error_article"), ("/category/nope", "error_desk"), ("/unknown", "error_not_found"), ("/news/not-a-number", "error_not_found")])
def test_missing_pages_bilingual(locale_client, lang, path, key):
    doc = html_response(locale_client.get(path, params={"lang": lang}), 404)
    assert i18n.t(key, lang) in doc.root.text
    assert i18n.t("error_404_title", lang) == doc.one("h1").text
    assert i18n.t("no_refresh", lang) in doc.root.text


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_detail_ui_sentiment_and_original_content(locale_client, news_factory, lang):
    item = news_factory(primary_category="US Stocks", market_sentiment="利好", content_origin="rss", published_at=None, entities=[], related_tickers=[])
    doc = html_response(locale_client.get(f"/news/{item.id}", params={"lang": lang}))
    assert doc.one("h1").text == item.title
    summary = doc.one("ul", **{"class": "summary-bullets"})
    assert len([node for node in doc.find("li") if node.parent is summary]) == 3
    assert all(bullet in summary.text for bullet in BULLETS)
    assert doc.one("span", **{"class": "sentiment"}).text == i18n.t("sentiment.利好", lang)
    assert doc.one("span", **{"class": "sentiment"}).attrs["data-sentiment"] == "利好"
    for key in ("rss", "rss_note", "no_entities", "no_tickers", "market_note", "sources_deck", "not_supplied_source", "material", "entities", "topics"):
        assert i18n.t(key, lang) in doc.root.text
    copy = doc.one("button", id="copy-link")
    assert copy.text == i18n.t("copy", lang)
    assert copy.attrs["data-success"] == i18n.t("copy_success", lang)
    assert copy.attrs["data-failure"] == i18n.t("copy_failure", lang)


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_actual_refresh_utc_not_render_time(locale_client, session_factory, lang):
    actual = datetime(2026, 11, 16, 5, 31, 58)
    with session_factory() as db:
        db.add(scheduled.ScheduledTask(task_uid="test-success", name="rss-fetch", enabled=True, last_run_at=actual, last_result={"fetched": 25, "error_count": 5}))
        db.add(scheduled.ScheduledTask(task_uid="never-ran", name="rss-fetch", enabled=True, last_run_at=None))
        db.commit()
    doc = html_response(locale_client.get("/", params={"lang": lang}))
    section = doc.one("section", **{"class": "refresh-note"})
    time = next(node for node in doc.find("time") if node.parent and node.parent.parent is section)
    assert time.attrs["datetime"] == "2026-11-16T05:31:58+00:00"
    assert time.text == i18n.localized_date(actual, lang)
    assert i18n.t("last_success", lang) in section.text
    assert i18n.t("no_refresh", lang) not in section.text
    # About/error intentionally do not open a DB connection for status.
    about = html_response(locale_client.get("/about", params={"lang": lang}))
    assert i18n.t("no_refresh", lang) in about.root.text


def test_update_status_and_content_hooks(locale_client, news_factory, monkeypatch):
    instant = datetime(2020, 1, 2, 3, 4, tzinfo=timezone.utc)
    monkeypatch.setattr(scheduled, "get_update_status", lambda db: {"last_update": instant}, raising=False)
    item = news_factory()
    def approved_content(item, lang):
        assert lang == "en"
        return {**item, "title": "Approved content", "summary_bullets": ["One", "Two", "Three"], "title_lang": "en", "summary_lang": "en"}
    monkeypatch.setattr(i18n, "localize_article_content", approved_content)
    doc = html_response(locale_client.get(f"/news/{item.id}", params={"lang": "en"}))
    assert doc.one("h1").text == "Approved content"
    assert doc.one("ul", **{"class": "summary-bullets"}).attrs["lang"] == "en"
    assert "02 Jan 2020 · 03:04 UTC" in doc.root.text


def test_date_styles_are_traditional_and_utc():
    instant = datetime(2026, 11, 16, 13, 31, tzinfo=timezone(timedelta(hours=8)))
    assert i18n.localized_date(instant, "zh-Hant", "edition") == "2026年11月16日（星期一） · 05:31 UTC"
    assert i18n.localized_date(instant, "zh-Hant", "short") == "11月16日 · 05:31 UTC"
    assert i18n.localized_date(None, "zh-Hant") == "未提供"
    assert i18n.localized_date(instant, "en", "edition") == "Mon, 16 Nov 2026 · 05:31 UTC"


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_xss_unsafe_urls_and_language_links(locale_client, news_factory, lang):
    attack = '<script>alert("xss")</script>'
    article = news_factory(title=attack, url="javascript:alert(1)", media_name=attack)
    response = locale_client.get(f"/news/{article.id}", params={"lang": lang, "tag": attack})
    doc = html_response(response)
    assert attack in doc.root.text and attack not in response.text
    assert not doc.find("a", target="_blank")
    assert i18n.t("source_unavailable", lang) in doc.root.text
    assert len(doc.find("script")) == 1
    for node in doc.find("a"):
        href = node.attrs.get("href", "")
        assert href.startswith(("/", "#")) and not href.startswith("//")
    toggle = doc.one("a", **{"data-language": "en"}).attrs["href"]
    assert query(toggle)["tag"] == [attack]


def test_dictionary_complete_plain_strings_and_safe_format(locale_client, monkeypatch):
    assert all(len(pair) == 2 and all(isinstance(text, str) and text for text in pair) for pair in i18n.MESSAGES.values())
    for template in website.templates.env.list_templates():
        source = (website.ROOT / "templates" / template).read_text()
        for key in re.findall(r"t\('([^']+)'\)", source):
            assert key in i18n.MESSAGES, (template, key)
    assert i18n.t("desk", "zh-Hant", category="<script>") == "<script>新聞台"
    monkeypatch.setitem(i18n.MESSAGES, "approach", ("<script>翻譯</script>", "Approach"))
    response = locale_client.get("/about")
    assert "<script>翻譯</script>" not in response.text
    assert "&lt;script&gt;翻譯&lt;/script&gt;" in response.text


JS_HARNESS = r"""
const fs = require('fs');
const vm = require('vm');
const config = JSON.parse(fs.readFileSync(0, 'utf8'));
const code = fs.readFileSync('app/static/app.js', 'utf8');
const events = {}, output = {cookies: [], stored: [], copied: [], replacement: null};
const button = {hidden: true, disabled: false, dataset: {success: config.success, failure: config.failure}, addEventListener: (name, fn) => events[name] = fn, focus: () => {}};
const status = {textContent: ''}, fallback = {hidden: true}, field = {value: '', focus: () => {}, select: () => {}};
const elements = {'copy-link': button, 'share-status': status, 'share-fallback': fallback, 'share-url': field};
const document = {documentElement: {lang: config.lang}, getElementById: (id) => config.share ? elements[id] : null, querySelectorAll: () => [], execCommand: () => false};
Object.defineProperty(document, 'cookie', {get: () => config.cookie || '', set: value => output.cookies.push(value)});
const location = {href: config.url, protocol: new URL(config.url).protocol, replace: (url) => output.replacement = url};
const localStorage = {getItem: () => {if(config.blocked) throw Error('blocked'); return config.saved || null;}, setItem: (k,v) => {if(config.blocked) throw Error('blocked'); output.stored.push([k,v]);}};
const navigator = {clipboard: {writeText: async url => {if(config.denied) throw Error('denied'); output.copied.push(url);}}};
vm.runInNewContext(code, {URL, document, window: {location, localStorage, isSecureContext: location.protocol === 'https:'}, navigator});
(async () => { if(config.share && events.click) await events.click(); output.status = status.textContent; output.fallback = fallback.hidden; output.field = field.value; console.log(JSON.stringify(output)); })();
"""


def run_js(**config):
    result = subprocess.run(["node", "-e", JS_HARNESS], input=json.dumps(config), text=True, capture_output=True, cwd=website.ROOT.parent, check=True)
    return json.loads(result.stdout)


@pytest.mark.parametrize("protocol,policy", [("https", "SameSite=None; Secure"), ("http", "SameSite=Lax")])
def test_js_preference_cookie_policy(protocol, policy):
    result = run_js(url=f"{protocol}://example.test/about?lang=en", lang="en")
    assert result["stored"] == [["newswire_lang", "en"]]
    assert "Path=/" in result["cookies"][0] and policy in result["cookies"][0]
    assert "app_session_id" not in result["cookies"][0]


def test_js_restores_storage_without_losing_route_and_filters():
    result = run_js(url="https://example.test/news/7?tag=AI&page=2", lang="zh-Hant", saved="en")
    assert result["replacement"] == "/news/7?tag=AI&page=2&lang=en"
    result = run_js(url="https://example.test/news/7?lang=invalid&tag=AI", lang="zh-Hant", saved="en")
    assert result["replacement"] is None and result["cookies"] == [] and result["stored"] == []
    result = run_js(url="https://example.test/about?lang=en", lang="en", blocked=True)
    assert result["replacement"] is None


def test_js_cookie_precedes_stale_storage_and_invalid_storage_ignored():
    result = run_js(url="https://example.test/about", lang="en", saved="zh-Hant", cookie="newswire_lang=en")
    assert result["replacement"] is None
    assert result["stored"] == [["newswire_lang", "en"]]
    assert result["cookies"] == []
    result = run_js(url="https://example.test/about", lang="zh-Hant", saved="//evil.test")
    assert result["replacement"] is None and result["stored"] == []


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("denied", [False, True])
def test_js_copy_localized_and_language_aware(lang, denied):
    result = run_js(url=f"https://example.test/news/7?tag=AI&page=2&lang={lang}", lang=lang, share=True, denied=denied, success=i18n.t("copy_success", lang), failure=i18n.t("copy_failure", lang))
    assert query(result["field"]) == {"tag": ["AI"], "page": ["2"], "lang": [lang]}
    assert result["status"] == i18n.t("copy_failure" if denied else "copy_success", lang)
    assert result["fallback"] is not denied
