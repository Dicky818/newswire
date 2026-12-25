import { EdgeStore, isAllowedPublicKey } from './storage.js';
import { runScheduledSync } from './sync.js';
import type { Env } from './types.js';

const DEFAULT_DATA_BASE = 'https://raw.githubusercontent.com/Dicky818/newswire/data/data';

function corsHeaders(env: Env): Record<string, string> {
  return {
    'Access-Control-Allow-Origin': env.CORS_ORIGIN || '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, X-Sync-Token, Authorization',
  };
}

function jsonResponse(body: unknown, status: number, env: Env, cacheControl = 'no-store'): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: {
      'Content-Type': 'application/json; charset=utf-8',
      'Cache-Control': cacheControl,
      ...corsHeaders(env),
    },
  });
}

function timingSafeEqual(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i += 1) {
    diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  }
  return diff === 0;
}

function authorizeSync(request: Request, env: Env): Response | null {
  const expected = (env.SYNC_SECRET || '').trim();
  if (!expected) {
    return jsonResponse({ detail: 'SYNC_SECRET is not configured' }, 503, env);
  }
  const headerToken = (request.headers.get('X-Sync-Token') || '').trim();
  const authHeader = (request.headers.get('Authorization') || '').trim();
  const bearer = authHeader.toLowerCase().startsWith('bearer ') ? authHeader.slice(7).trim() : '';
  const presented = headerToken || bearer;
  if (!presented || !timingSafeEqual(presented, expected)) {
    return jsonResponse({ detail: 'Invalid or missing sync token' }, 401, env);
  }
  return null;
}

export function createHandler(fetchImpl: typeof fetch = fetch) {
  return {
    async fetch(request: Request, env: Env): Promise<Response> {
      const url = new URL(request.url);
      if (request.method === 'OPTIONS') {
        return new Response(null, { status: 204, headers: corsHeaders(env) });
      }

      if (url.pathname === '/health' && request.method === 'GET') {
        return jsonResponse({ status: 'ok', runtime: 'cloudflare-workers' }, 200, env);
      }

      const store = new EdgeStore(env);
      if (url.pathname === '/status' && request.method === 'GET') {
        const raw = await store.getText('status.json');
        if (!raw) {
          return jsonResponse({ status: 'pending_first_sync' }, 200, env);
        }
        return new Response(raw, {
          status: 200,
          headers: {
            'Content-Type': 'application/json; charset=utf-8',
            'Cache-Control': 'no-store',
            ...corsHeaders(env),
          },
        });
      }

      if (url.pathname === '/api/sync' && request.method === 'POST') {
        const denied = authorizeSync(request, env);
        if (denied) return denied;
        const status = await runScheduledSync(env, fetchImpl);
        return jsonResponse(status, 200, env);
      }

      if (url.pathname.startsWith('/data/') && request.method === 'GET') {
        const key = url.pathname.slice('/data/'.length);
        // Explicitly block internal state files and path traversal
        if (!isAllowedPublicKey(key) || key === 'status.json') {
          return jsonResponse({ detail: 'Not found' }, 404, env);
        }
        let raw = await store.getText(key);
        if (raw === null) {
          // Graceful upstream read-through from orphan GitHub data branch
          const base = (env.GITHUB_DATA_BASE || DEFAULT_DATA_BASE).replace(/\/+$/, '');
          try {
            const upstream = await fetchImpl(`${base}/${key}`);
            if (upstream.ok) raw = await upstream.text();
          } catch {
            raw = null;
          }
        }
        if (raw === null) {
          return jsonResponse({ detail: 'Not found' }, 404, env);
        }
        return new Response(raw, {
          status: 200,
          headers: {
            'Content-Type': 'application/json; charset=utf-8',
            'Cache-Control': 'public, max-age=30, stale-while-revalidate=60',
            ...corsHeaders(env),
          },
        });
      }

      return jsonResponse({ detail: 'Not found' }, 404, env);
    },

    async scheduled(_event: ScheduledEvent, env: Env, ctx: ExecutionContext): Promise<void> {
      ctx.waitUntil(runScheduledSync(env, fetchImpl));
    },
  };
}

export default createHandler();
