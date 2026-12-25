---
name: newswire-nlp-calibrator
description: Audit processed and pending NewsWire articles to calibrate deterministic NLP rules in app/processor.py and language detection in app/offline_translation.py — covering 6-desk distribution, P0-P3 severity balance, US/HK tickers, Simplified Chinese tag leaks, and pytest regression tests.
---

# NewsWire NLP Calibrator

Use this skill to measure classification/scoring skew and safely calibrate NewsWire's deterministic NLP rules (`app/processor.py`) and offline translation language detection (`app/offline_translation.py`). Optional `app/ai_provider.py` enrichment runs downstream only when enabled and never replaces deterministic validation.

## Trigger Scenarios
- "Too many articles are rated P2" / "P2 新聞太多"
- "Add missing HK/US stock tickers or company entities" / "很多港股或美股沒標出代碼"
- "Fix Simplified Chinese sub-tags or English-with-CJK translation glitches" / "修正簡中標籤或中英夾雜誤翻"
- "Improve English reporting verb recall so fewer articles fail 3-bullet extraction"

## Workflow

1. **Run the sample audit script**
   ```bash
   python3 .agents/skills/newswire-nlp-calibrator/scripts/sample_audit.py \
     --input data/news.json \
     --limit 200
   ```
   - Add `--rerun-local` to compare stored labels against current `app/processor.py` output and inspect top `InsufficientTextError` skip reasons.
   - Add `--json` for before/after diffs.

2. **Analyze key skew signals**
   - **Importance balance**: Investigate `WARN` when `P2 > 75%` or when `P0`/`P1`/`P3` levels are missing.
   - **6-desk routing**: Verify distribution across `US Stocks`, `HK Stocks`, `Central Banks & Macro`, `Geopolitics`, `Semiconductors & AI`, and `Commodities`.
   - **Simplified Chinese `sub_tags` leak**: Check `simplified_tag_leaks` and Traditional HK/TW variants (e.g., `恆`/`恒`, `滙`/`汇`).
   - **Ticker & entity coverage**: Review `US Stocks` / `HK Stocks` stories missing `related_tickers` or major entities (US/HK tickers, TSMC, HSBC, BYD, OPEC, SEC, SFC).
   - **Sentiment skew & stray-CJK check**: Confirm financial desks do not collapse solely to `"中性"` and English headlines with single CJK tokens do not trigger `zh_en` translation.

3. **Apply targeted calibration changes & regression tests**
   - Edit `app/processor.py` and/or `app/offline_translation.py` (keep `analyze_locally()` strictly stdlib-only and deterministic).
   - For **every** `P0`/`P1` severity addition, add paired **negation and speculation** regression tests in `tests/test_processor.py`.
   - Remember: optional `app/ai_provider.py` cannot override `primary_category`, `importance_level`, or `related_tickers`; it only attaches validated `ai_enrichment`.

4. **Re-run audit and test suite**
   ```bash
   python3 .agents/skills/newswire-nlp-calibrator/scripts/sample_audit.py --input data/news.json --rerun-local
   PYTHONDONTWRITEBYTECODE=1 pytest -q -p no:cacheprovider tests/test_processor.py tests/test_offline_translation.py tests/test_ai_provider.py
   ```
   - When shipping calibration changes in a new version, update `README.md` and `config/releases.json` per `newswire-release-ship`.

## Guardrails
- **Never** invent, pad, or paraphrase sentences to force short articles past `InsufficientTextError`.
- **Never** weaken negation, speculation, historical, or figurative-war guards in `app/processor.py`.
- **Never** commit test fixtures containing copyrighted full-text articles; keep regression snippets concise.
