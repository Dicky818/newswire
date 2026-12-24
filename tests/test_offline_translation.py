from pathlib import Path
from types import SimpleNamespace
import pytest
from app.offline_translation import OfflineTranslator, TranslationError


def test_native_english_never_loads_model(monkeypatch):
    translator = OfflineTranslator('/missing')
    monkeypatch.setattr(translator, '_load', lambda *args: pytest.fail('Native English loaded a model'))
    texts = ['Revenue rose by 12.5%.', 'NASA and NVIDIA announced a project.']
    assert translator.translate_many(texts, 'en') == texts


def test_native_chinese_is_traditional_without_model(monkeypatch):
    translator = OfflineTranslator('/missing')
    monkeypatch.setattr(translator, '_load', lambda *args: pytest.fail('Native Chinese loaded a model'))
    result = translator.translate_many(['公司发布财报，投资人关注市场。'], 'zh-Hant')
    assert result == ['公司釋出財報，投資人關注市場。']


@pytest.mark.parametrize('texts,lang', [([], 'en'), ([''], 'en'), (['valid'], 'fr'), (['x'] * 17, 'en'), (['x' * 12001], 'en')])
def test_invalid_inputs_rejected(texts, lang):
    with pytest.raises(TranslationError):
        OfflineTranslator('/missing').translate_many(texts, lang)


def test_punctuation_does_not_split_decimal_or_price():
    translator = OfflineTranslator('/missing')
    translator._tokenizer = SimpleNamespace(encode=lambda span, out_type: [span])
    assert translator._pieces('The company reported $12.5 billion in Q3. Investors expect 3.25%.') == [
        ['The company reported $12.5 billion in Q3.'], ['Investors expect 3.25%.'],
    ]


def test_long_sentence_is_chunked_without_losing_tokens():
    translator = OfflineTranslator('/missing')
    translator._tokenizer = SimpleNamespace(encode=lambda span, out_type: span.split())
    words = ['word' + str(i) for i in range(500)]
    chunks = translator._pieces(' '.join(words))
    assert max(map(len, chunks)) <= 180
    assert [token for chunk in chunks for token in chunk] == words


def test_detokenization_and_direction_are_offline(monkeypatch):
    translator = OfflineTranslator('/missing')
    translator._tokenizer = SimpleNamespace(encode=lambda span, out_type: [span])
    translator._translator = SimpleNamespace(translate_batch=lambda pieces, **kwargs: [SimpleNamespace(hypotheses=[['▁The', '▁Fed', '▁meets', '.']]) for _ in pieces])
    directions = []
    monkeypatch.setattr(translator, '_load', directions.append)
    assert translator.translate_many(['聯準會召開會議。'], 'en') == ['The Fed meets.']
    assert directions == ['zh_en']


def test_output_truncation_is_not_cached_as_complete(monkeypatch):
    translator = OfflineTranslator('/missing')
    translator._tokenizer = SimpleNamespace(encode=lambda span, out_type: [span])
    translator._translator = SimpleNamespace(translate_batch=lambda pieces, **kwargs: [SimpleNamespace(hypotheses=[['▁x'] * 512])])
    monkeypatch.setattr(translator, '_load', lambda direction: None)
    with pytest.raises(TranslationError, match='safe output length'):
        translator.translate_many(['An English headline.'], 'zh-Hant')


def test_missing_models_fail_without_downloading(tmp_path):
    translator = OfflineTranslator(tmp_path)
    with pytest.raises(TranslationError, match='not installed'):
        translator.translate_many(['An English headline.'], 'zh-Hant')
    assert list(tmp_path.iterdir()) == []


def test_english_headline_with_chinese_place_is_not_false_cache_hit(monkeypatch):
    translator = OfflineTranslator('/missing')
    translator._tokenizer = SimpleNamespace(encode=lambda span, out_type: [span])
    translator._translator = SimpleNamespace(translate_batch=lambda pieces, **kwargs: [SimpleNamespace(hypotheses=[['▁英偉達', '在臺北', '推出新晶片。']]) for _ in pieces])
    directions = []
    monkeypatch.setattr(translator, '_load', directions.append)
    inputs = ['NVIDIA announces new chips at Computex (台北).', 'Investors in 台灣 are watching the new product.', 'The launch in 中國 affects regional markets.', 'Analysts across 亞洲 expect growing demand.']
    outputs = translator.translate_many(inputs, 'zh-Hant')
    assert directions == ['en_zh']
    assert all('announces' not in text and 'Investors' not in text for text in outputs)


def test_chinese_with_brands_and_tickers_remains_native(monkeypatch):
    translator = OfflineTranslator('/missing')
    monkeypatch.setattr(translator, '_load', lambda *args: pytest.fail('Chinese brand names do not require retranslating Chinese'))
    texts = ['NVIDIA 與 AMD 公布新產品，台灣供應鏈關注訂單成長。']
    assert translator.translate_many(texts, 'zh-Hant') == ['NVIDIA 與 AMD 公佈新產品，臺灣供應鏈關注訂單成長。']


def test_english_with_stray_cjk_stays_verbatim_for_en(monkeypatch):
    translator = OfflineTranslator('/missing')
    monkeypatch.setattr(translator, '_load', lambda *args: pytest.fail('English with stray CJK place must not invoke zh_en'))
    texts = ['Fed meets in 台北 to discuss rates.']
    assert translator.translate_many(texts, 'en') == texts

