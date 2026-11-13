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
