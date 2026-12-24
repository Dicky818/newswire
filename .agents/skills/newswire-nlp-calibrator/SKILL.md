---
name: newswire-nlp-calibrator
description: Audit processed and pending NewsWire articles to calibrate deterministic NLP rules in app/processor.py and language detection in app/offline_translation.py — covering category distribution, P0-P3 severity balance, US/HK tickers, Simplified Chinese tag leaks, and pytest regression tests.
---

# NewsWire NLP Calibrator

Use this skill to measure classification/scoring skew and safely calibrate NewsWire's deterministic NLP rules and translation language detection.

## Trigger Scenarios
- "Too many articles are rated P2" / "P2 新聞太多"
- "Add missing HK/US stock tickers or company entities" / "很多港股或美股沒標出代碼"
- "Fix Simplified Chinese sub-tags or English-with-CJK translation glitches" / "修正簡中標籤或中英夾雜誤翻"
- "Improve English reporting verb recall so fewer articles fail 3-bullet extraction"

## Workflow

1. **Run the sample audit script**
   - From the repository root:
     ```bash
     python3 .agents/skills/newswire-nlp-calibrator/scripts/sample_audit.py \
       --input data/news.json \
       --limit 200
     ```
   - Add `--rerun-local` to compare stored labels against the current `app/processor.py` output and inspect top `InsufficientTextError` skip reasons.
   - Add `--json` for structured comparison before and after edits.

2. **Analyze key skew signals**
   - **Importance balance**: Investigate `WARN` when `P2 > 75%` or when `P0`/`P1`/`P3` levels are missing. Check whether central banks (BoE, BoJ, PBOC, HKMA) or systemic financial shocks are under-scored.
   - **Category distribution**: Check whether technology/AI or commodities stories are misrouted into `Current Affairs`.
   - **Simplified Chinese `sub_tags` leak**: Inspect any items flagged by `simplified_tag_leaks` (e.g., `"宏观经济"`, `"银行业"` from `_TAG_DEFAULTS` / `_TAG_RULES` in `app/processor.py`).
   - **Ticker & entity coverage**: Review Finance / Stock Market stories missing `related_tickers` or major entities (US/HK tickers, TSMC, HSBC, BYD, OPEC, SEC, SFC).
   - **Sentiment skew**: Check whether Finance / Stock Market items default overwhelmingly to `"中性"`.
   - **Stray-CJK in English text**: Review flagged titles/bullets matching the single-CJK detection bug in `app/offline_translation.py` (`_CJK.search(text)`).

3. **Apply targeted calibration changes**
   - Edit `app/processor.py` (lexicons, verb list, ticker regexes, P0–P3 scoring, `_TAG_DEFAULTS`/`_TAG_RULES`) and/or `app/offline_translation.py` (symmetric dominant-language check).
   - Keep `analyze_locally()` strictly stdlib-only and deterministic — no external LLM API calls.

4. **Add regression tests before and after**
   - For **every** `P0`/`P1` severity addition, add paired **negation and speculation** regression tests in `tests/test_processor.py` (e.g., "denied invasion", "rumor of emergency rate cut" must NOT escalate to P0/P1).
   - Add tests for new HK/US ticker patterns and Simplified-to-Traditional/English tag localization.
   - For language detection edits, update `tests/test_offline_translation.py`.

5. **Re-run audit and test suite**
   ```bash
   python3 .agents/skills/newswire-nlp-calibrator/scripts/sample_audit.py --input data/news.json --rerun-local
   PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_processor.py tests/test_offline_translation.py
   ```
   - Summarize the before/after distribution table for the user.

## Guardrails
- **Never** invent, pad, or paraphrase sentences to force short articles past `InsufficientTextError`.
- **Never** weaken negation, speculation, historical, or figurative-war guards in `app/processor.py`.
- **Never** commit test fixtures containing copyrighted full-text articles; keep regression snippets concise.
