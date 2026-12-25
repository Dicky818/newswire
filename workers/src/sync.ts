import { fetchEdgeMarketSnapshot } from './market.js';
import { EdgeStore } from './storage.js';
import type { Env, MarketDataset, SyncStatus } from './types.js';

const DEFAULT_DATA_BASE = 'https://raw.githubusercontent.com/Dicky818/newswire/data/data';
const USER_AGENT = 'NewsWireEdgeWorker/1.0 (+https://github.com/Dicky818/newswire)';

interface NewsPayloadLike {
  items?: Array<{
    published_at?: string | null;
    fetched_at?: string | null;
    primary_category?: string;
    related_tickers?: string[] | null;
    market_sentiment?: '利好' | '利空' | '中性' | null;
  }>;
}

export async function runScheduledSync(
  env: Env,
  fetchImpl: typeof fetch = fetch,
  now: Date = new Date(),
): Promise<SyncStatus> {
  const store = new EdgeStore(env);
  const dataBase = (env.GITHUB_DATA_BASE || DEFAULT_DATA_BASE).replace(/\/+$/, '');
  const errors: string[] = [];

  // 1) Mirror latest news.json (fail-closed: never overwrite valid cache with bad response)
  let newsPayload: NewsPayloadLike | null = null;
  let newsMirrored = false;
  const cachedNewsRaw = await store.getText('news.json');
  if (cachedNewsRaw) {
    try {
      newsPayload = JSON.parse(cachedNewsRaw) as NewsPayloadLike;
    } catch {
      newsPayload = null;
    }
  }

  try {
    const resp = await fetchImpl(`${dataBase}/news.json?t=${now.getTime()}`, {
      headers: { 'User-Agent': USER_AGENT, 'Cache-Control': 'no-cache' },
    });
    if (!resp.ok) throw new Error(`news.json HTTP ${resp.status}`);
    const fetched = (await resp.json()) as NewsPayloadLike;
    if (!fetched || !Array.isArray(fetched.items) || fetched.items.length === 0) {
      throw new Error('news.json payload missing items');
    }
    await store.putJson('news.json', fetched);
    newsPayload = fetched;
    newsMirrored = true;
  } catch (err) {
    errors.push(`news_mirror: ${err instanceof Error ? err.message : String(err)}`);
  }

  // 2) Fetch fresh delayed market snapshot directly from edge
  let existingMarket: MarketDataset | null = null;
  const cachedMarketRaw = await store.getText('market.json');
  if (cachedMarketRaw) {
    try {
      existingMarket = JSON.parse(cachedMarketRaw) as MarketDataset;
    } catch {
      existingMarket = null;
    }
  }

  const market = await fetchEdgeMarketSnapshot({
    existing: existingMarket,
    newsItems: newsPayload?.items ?? [],
    now,
    fetchImpl,
  });
  await store.putJson('market.json', market);

  // 3) Optionally trigger self-hosted FastAPI backend cron endpoint
  let backendTriggered = false;
  const backendUrl = (env.TRIGGER_BACKEND_URL || '').trim();
  if (backendUrl && env.SCHEDULER_TOKEN) {
    try {
      const resp = await fetchImpl(backendUrl, {
        method: 'POST',
        headers: {
          'User-Agent': USER_AGENT,
          'X-Scheduler-Token': env.SCHEDULER_TOKEN,
        },
      });
      if (!resp.ok) throw new Error(`backend HTTP ${resp.status}`);
      backendTriggered = true;
    } catch (err) {
      errors.push(`backend_trigger: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  // 4) Optionally dispatch GitHub Actions workflow_dispatch
  let workflowDispatched = false;
  if (env.DISPATCH_GITHUB_WORKFLOW === 'true' && env.GITHUB_TOKEN && env.GITHUB_REPO) {
    const wfFile = env.GITHUB_WORKFLOW_FILE || 'crawl-news.yml';
    const ref = env.GITHUB_WORKFLOW_REF || 'main';
    const ghUrl = `https://api.github.com/repos/${env.GITHUB_REPO}/actions/workflows/${wfFile}/dispatches`;
    try {
      const resp = await fetchImpl(ghUrl, {
        method: 'POST',
        headers: {
          'User-Agent': USER_AGENT,
          Accept: 'application/vnd.github+json',
          Authorization: `Bearer ${env.GITHUB_TOKEN}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ref }),
      });
      if (!resp.ok) throw new Error(`github dispatch HTTP ${resp.status}`);
      workflowDispatched = true;
    } catch (err) {
      errors.push(`workflow_dispatch: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  const status: SyncStatus = {
    last_sync_at: now.toISOString(),
    news_mirrored: newsMirrored,
    news_items: newsPayload?.items?.length ?? 0,
    market_ok: market.stats.fetched_ok,
    market_failed: market.stats.failed,
    market_stale: market.stale,
    backend_triggered: backendTriggered,
    workflow_dispatched: workflowDispatched,
    errors,
  };
  await store.putJson('status.json', status);
  return status;
}
