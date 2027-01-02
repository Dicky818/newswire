---
description: Tooling and safety guardrails for NewsWire (Archify/Graphify on-demand CLI, alert/XSS/data-branch exemptions, and bounded NLP metric-loop rules).
---

# NewsWire — Tooling & Safety Guardrails

- **Archify on-demand only**: `[archify explainer: on-demand]` and `[archify pr: on-demand]`. Run via standalone CLI only when explicitly requested (e.g., mapping Python crawler -> orphan `data` branch -> `web/` & `workers/` dataflow).
- **Graphify code AST only**: Use `graphify` (`graphifyy`) strictly on demand when tracing cross-language JSON contract changes across `app/`, `scripts/`, `web/src/`, and `workers/src/`. Never install an `always_on` Graphify rule; keep `graphify-out/` and `.graphify/` gitignored.
- **Security & pipeline fail-closed exemption**: When running `ponytail-review`, `ponytail-audit`, or `metric-loop`, never apply `shortcut:` deferrals or relax protections on alert secret handling (`config/alerts.json`, `dispatch_alerts.py`), XSS-safe manual DOM rendering (`safeHttpUrl()`, zero `innerHTML`/`outerHTML`/`document.write`), `robots.txt` compliance, or orphan `data` branch fail-closed guards (`seen_urls.json` / `alert_state.json` never exposed publicly).
- **Metric-loop scope**: Reserve `metric-loop` strictly for measurable NLP calibration targets in `app/processor.py` / `app/offline_translation.py` (6-desk accuracy, P0-P3 balance, zero Simplified Chinese tag leaks) verified by `pytest`, `sample_audit.py`, and `.agents/skills/newswire-release-ship/scripts/preflight.py`.
