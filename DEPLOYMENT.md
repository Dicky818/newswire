# Durable deployment

The production backend connects **directly through SQLAlchemy and PyMySQL to the project-managed MySQL database** using the injected `DATABASE_URL`. There is no database HTTP proxy. Visitors use the server's public HTTP endpoints, never database credentials. SQLite remains a local-development/demo option and is rejected when `ENVIRONMENT=production`.

## Runtime configuration

Install the locked project dependencies, including PyMySQL, Jinja2 and PyJWT. Set `ENVIRONMENT=production`, `SCHEDULER_ENABLED=false`, a strong secret `PIPELINE_TOKEN`, and `PUBLIC_SITE_URL` to the actual published HTTPS origin. Keep the database connection string in managed server-side environment storage; never put it in browser bundles, logs, source control, or command-line arguments. The application accepts `NEWS_DATABASE_URL` as an optional override before `DATABASE_URL`; normally leave that override unset so the injected project database is used. With neither variable supplied, development falls back to `sqlite:///./data/news.db` only.

`mysql://` connection strings normalize to `mysql+pymysql://`. Reserved password characters must be percent-encoded. Provider JSON TLS parameters such as `ssl={"rejectUnauthorized":true}` are parsed into a native, certificate/hostname-verified TLS context. Standard CA/certificate/key and verification query parameters are handled without forwarding unsupported provider JSON to PyMySQL. Production refuses disabled TLS, disabled certificate verification, or disabled hostname verification. Do not print the DSN while diagnosing configuration.

The pool uses pre-ping, 300-second recycling, two pooled connections and up to two overflow connections **per server process**. Account for worker and replica counts when budgeting the database's connection limit.

## One-time schema and demo migration

Once the project database is enabled and its environment is injected into the execution environment, run this finite command from the repository root:

```sh
python scripts/migrate_demo.py --create-schema
```

No pasted connection string or separately selected provider is needed. This explicitly creates missing tables from registered ORM metadata, including `scheduled_tasks`, and records schema version 1 in `newswire_schema_versions`. It does not drop tables, alter existing tables, or touch unrelated data. MySQL schema DDL auto-commits; this setup phase is separate from the subsequent atomic demo-data transaction. Run initial schema preparation with one operator and before starting replicas. Later structural changes require a new explicit versioned migration, not an application-startup `create_all`.

The default source is `demo/news_demo.sqlite`. It is opened read-only, contains 9 news articles and 9 attributable source records, and is never changed. An alternate SQLite source may be supplied with `--source /absolute/path/to/file.sqlite`. Migration requires the injected `DATABASE_URL` specifically; it cannot silently migrate into SQLite or take credentials from a command-line argument. Every original article/source ID, naive UTC timestamp and JSON payload is preserved. Missing original-source records in a legacy input are supplied deterministically. MySQL advances its auto-increment counters when those explicit IDs are inserted.

The first import requires both destination article/source tables to be empty. Article and source inserts happen in one transaction; a failure rolls back both. Re-running is an exact-match no-op only when all imported IDs, URLs, timestamps and payloads still match, even if unrelated production rows were added later. Conflicting or partial targets are refused, never overwritten. An intentional later analysis or source update to a demo row makes that exact-match check fail safely; do not try to reset live data by re-importing the demo.

On later application startup, MySQL performs read-only verification of the migration marker and expected tables/columns. Missing migrations or unavailable connectivity cause a sanitized startup error. SQLite alone creates its local tables automatically.

## Deployment and schedule checks

Initial project setup on 13 November 2026 migrated all 9 articles and 9 source records to the managed MySQL database. A second migration run was a verified no-op. The MySQL-backed development website returned HTTP 200 for readiness, the feed, category and article pages; this alone is not proof of successful publication. The final deployment receipt establishes the permanent hosted version.

Use the authenticated external HTTP scheduling integration at `/api/scheduled/rss`. Leave in-process APScheduler disabled in production, especially across replicas. After publication, create the platform RSS task and save its returned `task_uid` with `scripts/register_schedule.py --task-uid <returned-task-uid>`; the callback rejects unregistered identities. Parallel fetches can repeat network requests, but news/source persistence is serialized by `GET_LOCK('newswire-write', 30)`, with analysis batches using the same lock. The owning connection is pinned through commit and `RELEASE_LOCK`; failed cleanup invalidates the connection so no pooled connection retains a leaked lock. A clean earlier read transaction is ended before lock acquisition, and ORM reads refresh identities after acquisition.

The MySQL tables use InnoDB, bounded indexed strings and `utf8mb4_bin` collation. Unique URLs are capped at 768 characters (3072 bytes in a four-byte UTF-8 index), article text uses LONGTEXT, and article/source timestamps use `DATETIME(6)` for naive-UTC microsecond preservation. Reject oversized URLs at the ingestion boundary rather than truncating them into a different URL. Public response contracts and SQLite behavior remain unchanged.

## Safe verification

The offline regression suite must not connect to the injected production database:

```sh
NEWS_DATABASE_URL=sqlite:// DATABASE_URL=sqlite:// PYTHONDONTWRITEBYTECODE=1 python -m pytest -q -p no:cacheprovider
```

Database contract tests use isolated SQLite, compiled MySQL DDL and mocked connection/lock outcomes. They cover engine/URL normalization, production protection, TLS verification and cleanup on exceptions. A separate, explicitly authorized migration and runtime smoke test are still required against the actual managed database. Back up the project database using the hosting platform's supported backup/export mechanism before future schema or data changes.

## Published project and news updates

The hosted address is https://newswire-qbwe2ady.manus.space. The first successful deployment was confirmed on 13 November 2026. Hosting is observed as on-demand: the address and MySQL data persist, but the first request after idle sleep may experience a cold start. No paid always-on hosting or custom domain was purchased. The first publication is owner-only by platform default; select **Public** in the publication card for access by other visitors. This access setting is separate from publication and database persistence.

The production image uses the confirmed hosted origin for canonical, Open Graph and Twitter metadata. If a custom domain is configured later, update `PUBLIC_SITE_URL` to that actual canonical HTTPS origin.

The registered RSS job is `rss-fetch`, task UID `FZgJcAcmPnSHG3kmEF4VgM`, cron `0 0 * * * *` (UTC), with callback `/api/scheduled/rss`. On 16 November 2026 the existing job was updated from every 30 minutes to once per hour, without creating another schedule. The returned task UID remains stored in MySQL and verified through the platform identity lookup. Prior scheduled fetches have returned HTTP 200; the latest inspected successful run finished at 2026-11-16T05:31:57Z. View run results in the project's Schedules panel.

The 16 November request also changes production ingestion from fetch-only to fetch plus deterministic local processing (`LOCAL_AUTO_PROCESS=true`). Valid pending articles are classified and receive exactly three extractive summary bullets before becoming visible as processed news. Already processed Manus articles are preserved. Insufficient source text remains pending with a reason rather than fabricated analysis. New articles receive priority so old insufficient-text records do not block an hourly update. This processing calls neither Manus agents nor external paid LLM APIs. Local/development configuration retains an explicit opt-in default.

For future updates, open this website project so its saved `PIPELINE_TOKEN` is injected server-side. Once the site is public, run these commands from the project workspace. Never put the token into chat, source control, a browser query string or a shell command literal:

```sh
python scripts/newsctl.py --base-url https://newswire-qbwe2ady.manus.space fetch --max-per-feed 5
python scripts/newsctl.py --base-url https://newswire-qbwe2ady.manus.space pending --output /tmp/pending.json
# Manus reads that queue and produces validated JSON; it does not call an external LLM API.
python scripts/newsctl.py --base-url https://newswire-qbwe2ady.manus.space apply --file /tmp/manus_analysis.json
```

Alternatively explicitly run `newsctl.py --base-url <site-url> local --limit 100` for deterministic local analysis. While the site is owner-only, direct external CLI calls encounter the platform access gate before the application's pipeline-token check; use the project's local server endpoint or choose Public in the publication card rather than bypassing the access gate.

## Bilingual article content (17 November 2026)

The reader has authorized language switching for the interface, article headlines and all three summary bullets. Original `news` records are preserved. A separate `article_translations` table stores `en` and `zh-Hant` versions, source-content SHA-256, engine version and translation timestamp. Cached content is used only when its hash matches the current original title and summary array. Read-only page requests load the selected language in one query; they do not run translation, download models or write to the database. The original headline and three original points remain available on detail pages. Machine-translated versions carry a warning; an unavailable or stale version shows clearly labeled original text.

Apply the additive table migration once before deploying the new code:

```sh
python scripts/migrate_translations.py
```

This creates only the translation table and adds migration marker 2. It does not re-import demo data, alter existing news, or drop tables. The old application may continue serving during preparation. Original migration marker 1 remains intact. Local SQLite tests create isolated metadata; they must not run against shared production MySQL.

The image build installs locked CTranslate2, SentencePiece and OpenCC dependencies, then runs `scripts/prepare_translation_models.py`. Exact upstream Argos 1.9 archive checksums and sizes are committed in `scripts/translation_models.json`; model weights are excluded from Git. The builder must have access to the pinned public archive URLs. Installed model README attribution is retained. See `TRANSLATION_MODELS.md` for model sources and CC-BY 4.0 attribution.

Production sets `TRANSLATION_ENABLED=true`, `TRANSLATION_LIMIT=40`, `TRANSLATION_BUDGET_SECONDS=35` and `TRANSLATION_MODELS_DIR=/app/translation_models`. The same hourly RSS callback prepares missing bilingual versions after source ingestion and deterministic summary processing. Translation uses one CPU worker and one model direction resident at a time; the budget is checked between articles, so an in-progress article may finish after the budget. Deferred or failed translations remain eligible for later hourly retries. News fetching is not failed merely because a translation failed, and page warnings distinguish this from fully ready content. Scheduled run results include `translations_updated`, `translations_failed_count` and `translations_deferred_count`.

To backfill current processed articles without exposing tokens or paying an external LLM service:

```sh
python scripts/prepare_translation_models.py
python scripts/translate_news.py --limit 500
```

The CLI writes translation cache only, not original news analysis or timestamps. Repeating it is a cache hit/no-op for unchanged originals. Native English stays verbatim for the English view; Chinese text is converted to traditional script for `zh-Hant`, and cross-language text is translated offline. Translation quality is not a substitute for checking the original reporting.
