import assert from 'node:assert/strict';
import test from 'node:test';
import { createHandler } from '../src/index.js';
import { DEFAULT_WATCHLIST, fetchEdgeMarketSnapshot, parseYahooChart } from '../src/market.js';
import { isAllowedPublicKey } from '../src/storage.js';
import type { Env } from '../src/types.js';

function createMemoryKV(): KVNamespace {
  const map = new Map<string, string>();
  return {
    get: async (key: string) => map.get(key) ?? null,
    put: async (key: string, value: string) => {
      map.set(key, value);
    },
  } as unknown as KVNamespace;
}

function createMemoryR2(): R2Bucket {
  const map = new Map<string, string>();
  return {
    get: async (key: string) => {
      const val = map.get(key);
      if (val === undefined) return null;
      return { text: async () => val };
    },
    put: async (key: string, value: string) => {
      map.set(key, value);
    },
  } as unknown as R2Bucket;
}

test('isAllowedPublicKey strictly blocks internal state and traversal', () => {
  assert.equal(isAllowedPublicKey('news.json'), true);
  assert.equal(isAllowedPublicKey('market.json'), true);
  assert.equal(isAllowedPublicKey('archive/2026-12.json'), true);
  assert.equal(isAllowedPublicKey('alert_state.json'), false);
  assert.equal(isAllowedPublicKey('seen_urls.json'), false);
  assert.equal(isAllowedPublicKey('../news.json'), false);
  assert.equal(isAllowedPublicKey('archive/bad.json'), false);
});

test('parseYahooChart avoids 5d chartPreviousClose trap and computes 1d delta', () => {
  const quote = parseYahooChart(
    DEFAULT_WATCHLIST.indices[0],
    {
      chart: {
        result: [
          {
            meta: {
              regularMarketPrice: 22697.41,
              regularMarketPreviousClose: 22593.49,
              chartPreviousClose: 21000.0, // 5d ago - must NOT be used
              regularMarketTime: 1766549354,
              currency: 'HKD',
              exchangeName: 'HKG',
            },
            indicators: { quote: [{ close: [22000, 22200, 22400, 22593.49, 22697.41] }] },
          },
        ],
      },
    },
    '2026-12-25T02:00:00Z',
  );
  assert.ok(quote);
  assert.equal(quote.prev_close, 22593.49);
  assert.equal(quote.change_pct, 0.46);
  assert.equal(quote.is_alert, false);
});

test('fetchEdgeMarketSnapshot carries forward stale quotes when Yahoo fails', async () => {
  const prev = {
    schema_version: 1,
    as_of: '2026-12-25T01:00:00Z',
    generated_at: '2026-12-25T01:00:00Z',
    source: 'yahoo-v8-chart',
    delay_note_zh: 'delay',
    delay_note_en: 'delay',
    stale: false,
    stats: { total_symbols: 1, fetched_ok: 1, failed: 0, alerts: 0 },
    errors: [],
    indices: [
      {
        symbol: '^HSI',
        name_zh: '恒生指數',
        name_en: 'Hang Seng',
        region: 'HK',
        desk: 'HK Stocks',
        price: 22697.41,
        prev_close: 22593.49,
        change: 103.92,
        change_pct: 0.46,
        market_time: '2026-12-24T04:09:14Z',
        fetched_at: '2026-12-25T01:00:00Z',
        sparkline_5d: [22593.49],
        is_alert: false,
        stale: false,
        news_count_24h: 0,
        dominant_sentiment: null,
      },
    ],
    commodities: [],
    focus_tickers: [],
  };
  const failingFetch = async () => new Response('down', { status: 503 });
  const snap = await fetchEdgeMarketSnapshot({
    watchlist: { indices: [DEFAULT_WATCHLIST.indices[0]], commodities: [], focus_tickers: [] },
    existing: prev,
    fetchImpl: failingFetch as typeof fetch,
  });
  assert.equal(snap.stale, true);
  assert.equal(snap.as_of, '2026-12-25T01:00:00Z');
  assert.equal(snap.indices[0].stale, true);
  assert.equal(snap.indices[0].price, 22697.41);
});

test('Worker routes enforce sync auth, serve KV/R2 public data, block internal state & fail closed', async () => {
  const kv = createMemoryKV();
  const r2 = createMemoryR2();
  const env: Env = {
    NEWSWIRE_KV: kv,
    NEWSWIRE_R2: r2,
    CORS_ORIGIN: 'https://dicky818.github.io',
  };

  let newsMode: 'ok' | 'fail' = 'ok';
  const mockFetch = async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes('/news.json')) {
      if (newsMode === 'fail') return new Response('err', { status: 502 });
      return new Response(
        JSON.stringify({
          items: [{ primary_category: 'US Stocks', related_tickers: ['NVDA'], market_sentiment: '利好' }],
        }),
        { status: 200 },
      );
    }
    return new Response(
      JSON.stringify({
        chart: { result: [{ meta: { regularMarketPrice: 141.8, regularMarketPreviousClose: 140.0 } }] },
      }),
      { status: 200 },
    );
  };

  const handler = createHandler(mockFetch as typeof fetch);

  // /api/sync returns 503 when SYNC_SECRET is unset
  const r503 = await handler.fetch(new Request('https://worker.test/api/sync', { method: 'POST' }), env);
  assert.equal(r503.status, 503);

  env.SYNC_SECRET = 'edge-secret-123';
  const r401 = await handler.fetch(
    new Request('https://worker.test/api/sync', { method: 'POST', headers: { 'X-Sync-Token': 'wrong' } }),
    env,
  );
  assert.equal(r401.status, 401);

  const r200 = await handler.fetch(
    new Request('https://worker.test/api/sync', {
      method: 'POST',
      headers: { Authorization: 'Bearer edge-secret-123' },
    }),
    env,
  );
  assert.equal(r200.status, 200);
  const syncBody = (await r200.json()) as { news_mirrored: boolean; news_items: number; market_ok: number };
  assert.equal(syncBody.news_mirrored, true);
  assert.equal(syncBody.news_items, 1);
  assert.equal(syncBody.market_ok, 27);

  // Public data served with CORS
  const newsResp = await handler.fetch(new Request('https://worker.test/data/news.json'), env);
  assert.equal(newsResp.status, 200);
  assert.equal(newsResp.headers.get('Access-Control-Allow-Origin'), 'https://dicky818.github.io');

  // Internal state files and traversal blocked with 404
  for (const blocked of ['/data/alert_state.json', '/data/seen_urls.json', '/data/status.json', '/data/../news.json']) {
    const r = await handler.fetch(new Request(`https://worker.test${blocked}`), env);
    assert.equal(r.status, 404, `Expected 404 for ${blocked}`);
  }

  // Fail-closed: upstream news.json failure preserves existing cached news.json
  newsMode = 'fail';
  const rFail = await handler.fetch(
    new Request('https://worker.test/api/sync', { method: 'POST', headers: { 'X-Sync-Token': 'edge-secret-123' } }),
    env,
  );
  assert.equal(rFail.status, 200);
  const failStatus = (await rFail.json()) as { news_mirrored: boolean; news_items: number; errors: string[] };
  assert.equal(failStatus.news_mirrored, false);
  assert.equal(failStatus.news_items, 1);
  assert.equal(failStatus.errors.length >= 1, true);
});
