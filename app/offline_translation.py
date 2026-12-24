"""Offline Argos 1.9 / CTranslate2 translation; never imported by read-only GETs.

Model files are SHA256-pinned at image build time. CPU inference is bounded and
serialized; only one direction is resident at a time on the 1 GiB deployment.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path
from typing import Any

VERSION = 'argos-1.9-ct2-v1'
_CJK = re.compile(r'[\u3400-\u9fff]')
_LATIN = re.compile(r'[A-Za-z]')
_LATIN_WORD = re.compile(r'[A-Za-z]+')
_ENGINE_LOCK = threading.RLock()


def _english_dominant(text: str) -> bool:
    # English reporting can contain a Chinese place/name. Conversely, Chinese
    # prose may contain stock tickers or brand names which should stay verbatim.
    han_count = len(_CJK.findall(text))
    return len(_LATIN_WORD.findall(text)) >= 4 and len(_LATIN.findall(text)) > han_count * 2


class TranslationError(ValueError):
    """Safe retryable failure; callers must not label original text translated."""


class OfflineTranslator:
    version = VERSION

    def __init__(self, model_dir=None):
        from opencc import OpenCC
        self.model_dir = Path(model_dir or os.getenv('TRANSLATION_MODELS_DIR') or
                              Path(__file__).resolve().parent.parent / 'translation_models')
        self.to_traditional = OpenCC('s2twp')
        self.to_simplified = OpenCC('t2s')
        self._direction = None
        self._translator: Any = None
        self._tokenizer: Any = None

    def _load(self, direction):
        if self._direction == direction:
            return
        import ctranslate2
        import sentencepiece
        if self._translator is not None:
            self._translator.unload_model()
            self._translator = None
        path = self.model_dir / direction
        if not (path / 'model' / 'model.bin').is_file() or not (path / 'sentencepiece.model').is_file():
            raise TranslationError('Offline translation models are not installed')
        try:
            self._tokenizer = sentencepiece.SentencePieceProcessor(model_file=str(path / 'sentencepiece.model'))
            self._translator = ctranslate2.Translator(
                str(path / 'model'), device='cpu', compute_type='int8',
                inter_threads=1, intra_threads=1, max_queued_batches=1,
            )
        except Exception:
            raise TranslationError('Offline translation model could not be loaded') from None
        self._direction = direction

    def _pieces(self, text):
        # Keep sentence boundaries when possible and split exceptionally long
        # sentences by tokenizer units. No source truncation at CT2's default limit.
        spans = re.split(r'(?<=[!?。！？；;])\s*|(?<=\.)\s+(?=[A-Z])|\n+', text)
        pieces = []
        for span in spans:
            if not span.strip():
                continue
            tokens = self._tokenizer.encode(span.strip(), out_type=str)
            for offset in range(0, len(tokens), 180):
                pieces.append(tokens[offset:offset + 180])
        return pieces

    def translate_many(self, texts: list[str], target_lang: str) -> list[str]:
        if target_lang not in {'zh-Hant', 'en'}:
            raise TranslationError('Unsupported reading language')
        if not isinstance(texts, list) or not 1 <= len(texts) <= 16:
            raise TranslationError('Translation input batch is invalid')
        if any(not isinstance(text, str) or not text.strip() or len(text) > 12000 for text in texts):
            raise TranslationError('Translation source text is invalid or too long')
        with _ENGINE_LOCK:
            outputs: list[str] = [''] * len(texts)
            pending = []
            for index, text in enumerate(texts):
                if target_lang == 'en':
                    if _CJK.search(text) and not _english_dominant(text):
                        text = text.replace('聯準會', '美聯儲').replace('通膨', '通貨膨脹')
                        pending.append((index, self.to_simplified.convert(text)))
                    else:
                        outputs[index] = text
                elif _CJK.search(text) and not _english_dominant(text):
                    outputs[index] = self.to_traditional.convert(text)
                elif _LATIN.search(text):
                    pending.append((index, text))
                else:
                    outputs[index] = text
            if pending:
                self._load('zh_en' if target_lang == 'en' else 'en_zh')
                pieces, ownership = [], []
                for index, text in pending:
                    tokens = self._pieces(text)
                    if not tokens:
                        raise TranslationError('Translation source has no usable text')
                    pieces.extend(tokens)
                    ownership.extend([index] * len(tokens))
                try:
                    result = self._translator.translate_batch(
                        pieces, beam_size=2, max_batch_size=8,
                        max_input_length=0, max_decoding_length=512,
                        replace_unknowns=True,
                    )
                    fragments = {index: [] for index, _ in pending}
                    for index, row in zip(ownership, result):
                        tokens = row.hypotheses[0]
                        if len(tokens) >= 512:
                            raise TranslationError('Translation exceeded the safe output length')
                        fragment = ''.join(tokens).replace('▁', ' ').strip()
                        if not fragment:
                            raise TranslationError('Translation model returned empty text')
                        fragments[index].append(fragment)
                    if len(result) != len(pieces):
                        raise TranslationError('Translation output count is invalid')
                    for index, _ in pending:
                        translated = (' ' if target_lang == 'en' else '').join(fragments[index])
                        if target_lang == 'zh-Hant':
                            translated = self.to_traditional.convert(translated)
                            if not _CJK.search(translated):
                                raise TranslationError('Chinese translation is not ready')
                        elif _CJK.search(translated):
                            raise TranslationError('English translation is not ready')
                        outputs[index] = translated
                except TranslationError:
                    raise
                except Exception:
                    raise TranslationError('Offline translation could not complete') from None
            if any(not isinstance(text, str) or not text.strip() for text in outputs):
                raise TranslationError('Translation is incomplete')
            return outputs

    def close(self):
        with _ENGINE_LOCK:
            if self._translator is not None:
                self._translator.unload_model()
            self._translator = None
            self._tokenizer = None
            self._direction = None
