"""Cached bilingual content contracts: isolated SQLite, no RSS/model/production DB."""
from __future__ import annotations

import pytest
from sqlalchemy import event, select

from app import i18n, translation_cache, website
from app.models import ArticleTranslation, News, RelatedSource
from app.schemas import NewsOut
from test_website import (  # noqa: F401
    BULLETS, NOW, RAW_SECRET, client, html_response, news_factory, session_factory,
)

TRANSLATIONS = {
    "zh-Hant": {
        "title": "橋樑團隊公布最新測試結果",
        "summary_bullets": ["工程團隊公布橋樑測試。", "試驗採用重載條件。", "後續評估預計於十二月進行。"],
        "translation_is_machine": True,
    },
    "en": {
        "title": "Bridge team publishes the latest test results",
        "summary_bullets": ["The engineering team reported bridge tests.", "Trials used heavy loads.", "Further evaluation is planned for December."],
        "translation_is_machine": True,
    },
}


@pytest.fixture
def cache_factory(session_factory):
    def seed(article, lang, payload=None, *, fingerprint=None, version=None):
        payload = payload or TRANSLATIONS[lang]
        with session_factory() as db:
            db.add(ArticleTranslation(
                news_id=article.id, lang=lang,
                source_hash=fingerprint or translation_cache.source_hash(article.title, article.summary_bullets),
                engine_version=version or translation_cache.VERSION,
                title=payload["title"], summary_bullets=payload["summary_bullets"],
                is_machine=payload["translation_is_machine"], translated_at=NOW,
            ))
            db.commit()
    return seed


def children(doc, parent, tag):
    return [node for node in doc.find(tag) if node.parent is parent]


def assert_summary(doc, lang, *, detail=False):
    payload = TRANSLATIONS[lang]
    summary = doc.one("ul", **{"class": "summary-bullets" if detail else "feed-summary-bullets"})
    assert summary.attrs["lang"] == lang
    bullets = children(doc, summary, "li")
    assert len(bullets) == 3
    if detail:
        assert [node.text for node in doc.find("p") if node.parent in bullets] == payload["summary_bullets"]
    else:
        assert [node.text for node in bullets] == payload["summary_bullets"]


@pytest.mark.parametrize("path", ["/", "/category/semiconductors-ai", "detail"])
def test_same_article_switches_complete_content_and_metadata(client, news_factory, cache_factory, path):
    article = news_factory()
    for lang in i18n.LANGUAGES:
        cache_factory(article, lang)
    actual_path = f"/news/{article.id}" if path == "detail" else path
    for lang in i18n.LANGUAGES:
        response = client.get(actual_path, params={"lang": lang, "tag": "Infrastructure"})
        doc = html_response(response)
        payload = TRANSLATIONS[lang]
        assert doc.one("html").attrs["lang"] == lang
        assert response.headers["content-language"] == lang
        assert doc.one("nav", **{"class": "language-switch"}).attrs["aria-label"] == i18n.t("language_label", lang)
        assert_summary(doc, lang, detail=path == "detail")
        assert i18n.t("machine_translation", lang) in doc.root.text
        assert not doc.find("p", **{"class": "translation-notice translation-pending"})
        if path == "detail":
            assert doc.one("h1").text == payload["title"]
            assert doc.one("h1").attrs["lang"] == lang
            title = payload["title"] + " — NewsWire"
            description = " ".join(payload["summary_bullets"])
            if len(description) > 160:
                description = description[:157].rstrip() + "…"
            assert doc.one("title").text == title
            for attr, key in (("property", "og:title"), ("name", "twitter:title")):
                assert doc.one("meta", **{attr: key}).attrs["content"] == title
            for attr, key in (("name", "description"), ("property", "og:description"), ("name", "twitter:description")):
                assert doc.one("meta", **{attr: key}).attrs["content"] == description
        else:
            assert doc.news_ids == [article.id]
            title = doc.one("a", **{"class": "story-link"})
            assert children(doc, title, "span")[0].text == payload["title"]
            assert children(doc, title, "span")[0].attrs["lang"] == lang
            assert article.title not in doc.root.text
            assert not doc.find("details", **{"class": "original-content"})
        other = "en" if lang == "zh-Hant" else "zh-Hant"
        link = doc.one("a", **{"data-language": other}).attrs["href"]
        assert actual_path in link and "tag=Infrastructure" in link and f"lang={other}" in link


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_original_details_keep_escaped_three_points_and_all_sources(client, news_factory, session_factory, cache_factory, lang):
    original_title = '<script>alert("original")</script> source title'
    original_bullets = ['<img src=x onerror=alert(1)>', BULLETS[1], BULLETS[2]]
    article = news_factory(title=original_title, summary_bullets=original_bullets)
    cache_factory(article, lang)
    with session_factory() as db:
        db.add(RelatedSource(news_id=article.id, url="https://another.example.test/report", media_name="Another Wire", discovered_at=NOW))
        db.commit()
    response = client.get(f"/news/{article.id}", params={"lang": lang})
    doc = html_response(response)
    original = doc.one("details", **{"class": "original-content"})
    assert "open" not in original.attrs
    assert children(doc, original, "summary")[0].text.strip().startswith(i18n.t("view_original", lang))
    assert original_title in original.text
    bullets = doc.one("ul", **{"class": "original-summary-bullets"})
    assert [node.text for node in children(doc, bullets, "li")] == original_bullets
    assert not doc.find("img") and len(doc.find("script")) == 1
    assert original_title not in response.text
    assert "&lt;script&gt;" in response.text and "&lt;img" in response.text
    assert RAW_SECRET not in response.text
    assert {node.attrs["href"] for node in doc.find("a", target="_blank")} == {article.url, "https://another.example.test/report"}
    for source in doc.find("a", target="_blank"):
        assert source.attrs["rel"] == "noopener noreferrer"
    assert "Infrastructure" in doc.root.text and "Acme Institute" in doc.root.text


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
@pytest.mark.parametrize("reason", ["missing", "stale_source", "stale_version"])
def test_unavailable_cache_honestly_keeps_entire_source(client, news_factory, cache_factory, lang, reason):
    article = news_factory()
    if reason != "missing":
        cache_factory(article, lang, fingerprint="0" * 64 if reason == "stale_source" else None,
                      version="obsolete" if reason == "stale_version" else None)
    for path in ("/", f"/news/{article.id}"):
        doc = html_response(client.get(path, params={"lang": lang}))
        assert article.title in doc.root.text
        summary = doc.one("ul", **{"class": "summary-bullets" if path != "/" else "feed-summary-bullets"})
        assert all(bullet in summary.text for bullet in BULLETS)
        assert len(children(doc, summary, "li")) == 3
        assert doc.one("p", **{"class": "translation-notice translation-pending"}).text == i18n.t("translation_pending", lang)
        assert TRANSLATIONS[lang]["title"] not in doc.root.text


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_cached_html_remains_plain_text_in_body_and_seo(client, news_factory, cache_factory, lang):
    article = news_factory()
    attack = '<script>alert("translated")</script>'
    payload = {"title": attack, "summary_bullets": ['<img src=x onerror=alert(1)>', '" onmouseover="evil', '<svg onload=alert(1)>'], "translation_is_machine": True}
    cache_factory(article, lang, payload)
    for path in ("/", f"/news/{article.id}"):
        response = client.get(path, params={"lang": lang})
        doc = html_response(response)
        assert attack in doc.root.text and attack not in response.text
        assert len(doc.find("script")) == 1 and not doc.find("img")
        assert all("onload" not in node.attrs for node in doc.find("svg"))
        if path != "/":
            assert doc.one("meta", property="og:title").attrs["content"] == attack + " — NewsWire"
            assert doc.one("meta", name="twitter:description").attrs["content"] == " ".join(payload["summary_bullets"])


INVALID_TRANSLATIONS = [
    None, {}, {**TRANSLATIONS["en"], "title": ""},
    {**TRANSLATIONS["en"], "title": "   "}, {**TRANSLATIONS["en"], "title": 7},
    {**TRANSLATIONS["en"], "summary_bullets": ["One", "Two"]},
    {**TRANSLATIONS["en"], "summary_bullets": ["One", "Two", "Three", "Four"]},
    {**TRANSLATIONS["en"], "summary_bullets": ["One", " ", "Three"]},
    {**TRANSLATIONS["en"], "summary_bullets": ["One", 2, "Three"]},
    {**TRANSLATIONS["en"], "summary_bullets": "One Two Three"},
    {**TRANSLATIONS["en"], "translation_is_machine": "true"},
    {key: value for key, value in TRANSLATIONS["en"].items() if key != "translation_is_machine"},
]


@pytest.mark.parametrize("payload", INVALID_TRANSLATIONS)
def test_invalid_payload_never_partially_localizes_or_mutates_original(news_factory, payload):
    article = news_factory()
    source = NewsOut.model_validate(article).model_dump(mode="json")
    result = i18n.localize_article_content(source, "en", payload)
    assert result["title"] == source["title"]
    assert result["summary_bullets"] == BULLETS
    assert result["title_lang"] == "en" and result["summary_lang"] == "zh-Hant"
    assert result["translation_pending"] is True
    assert result["translation_is_machine"] is False
    assert result["original_title"] == source["title"]
    assert result["original_summary_bullets"] == BULLETS
    assert "original_title" not in source


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_original_language_copy_cache_is_not_labeled_machine(client, news_factory, cache_factory, lang):
    title = "原始新聞標題" if lang == "zh-Hant" else "Original source title"
    bullets = BULLETS if lang == "zh-Hant" else ["First source point.", "Second source point.", "Third source point."]
    article = news_factory(title=title, summary_bullets=bullets)
    cache_factory(article, lang, {"title": title, "summary_bullets": bullets, "translation_is_machine": False})
    doc = html_response(client.get(f"/news/{article.id}", params={"lang": lang}))
    assert doc.one("p", **{"class": "translation-notice"}).text == i18n.t("original_language_content", lang)
    assert doc.one("h1").attrs["lang"] == lang
    assert doc.one("ul", **{"class": "summary-bullets"}).attrs["lang"] == lang
    assert not doc.find("p", **{"class": "translation-notice translation-pending"})


def test_bulk_cache_once_per_page_and_get_never_writes_or_runs_inference(client, news_factory, session_factory, cache_factory, monkeypatch):
    articles = [news_factory() for _ in range(3)]
    for article in articles:
        cache_factory(article, "en")
    calls = []
    real_load = website.load_translations
    def observed(db, items, lang):
        calls.append(([item.id for item in items], lang))
        return real_load(db, items, lang)
    def forbidden(*args, **kwargs):
        pytest.fail("A public GET attempted translation generation")
    monkeypatch.setattr(website, "load_translations", observed)
    monkeypatch.setattr(translation_cache, "populate_translations", forbidden)
    monkeypatch.setattr(translation_cache, "_translate", forbidden)
    with session_factory() as db:
        engine = db.get_bind()
    statements = []
    def capture(_conn, _cursor, statement, _params, _context, _many):
        statements.append(statement.strip().upper())
    event.listen(engine, "before_cursor_execute", capture)
    try:
        for path in ("/", "/category/semiconductors-ai", f"/news/{articles[0].id}"):
            html_response(client.get(path, params={"lang": "en"}))
        html_response(client.get("/about", params={"lang": "en"}))
    finally:
        event.remove(engine, "before_cursor_execute", capture)
    expected_ids = [article.id for article in reversed(articles)]
    assert calls == [(expected_ids, "en"), (expected_ids, "en"), ([articles[0].id], "en")]
    assert len([sql for sql in statements if "FROM ARTICLE_TRANSLATIONS" in sql]) == 3
    assert all(sql.startswith("SELECT") for sql in statements)
    with session_factory() as db:
        records = list(db.scalars(select(News).order_by(News.id)))
        assert [(row.title, row.summary_bullets, row.fetched_at, row.processed_by) for row in records] == [(article.title, BULLETS, NOW, "manus") for article in articles]


def test_source_language_does_not_claim_simplified_chinese_is_traditional():
    assert i18n.content_language("工程团队完成桥梁测试") == "zh-Hans"
    assert i18n.content_language("工程團隊完成橋樑測試") == "zh-Hant"
    assert i18n.content_language("中文") == "zh"
    assert i18n.content_language("English source report") == "en"
    assert i18n.content_language("1234") is None


@pytest.mark.parametrize("lang", i18n.LANGUAGES)
def test_about_and_footer_truthfully_describe_cached_offline_translation(client, lang):
    doc = html_response(client.get("/about", params={"lang": lang}))
    section = doc.one("section", **{"class": "about-translation"})
    for key in ("about_translation_title", "about_translation_a", "about_translation_b", "about_translation_attribution"):
        assert i18n.t(key, lang) in section.text
    assert i18n.t("content_switching", lang) in doc.root.text
    assert i18n.t("translation_disclaimer", lang) in doc.root.text
    assert "headlines and summaries retain their source text" not in doc.root.text
    assert "Jörg Tiedemann" in section.text and "Santhosh Thottingal" in section.text
    assert doc.one("a", href="https://github.com/argosopentech/argos-translate").text == "Argos Translate"
    assert doc.one("a", href="https://creativecommons.org/licenses/by/4.0/").text == "CC BY 4.0"
