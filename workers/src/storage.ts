import type { Env } from './types.js';

const ARCHIVE_RE = /^archive\/\d{4}-\d{2}\.json$/;
const STATIC_PUBLIC_KEYS = new Set(['news.json', 'market.json', 'status.json']);

export function isAllowedPublicKey(key: string): boolean {
  const clean = key.replace(/^\/+/, '');
  if (clean.includes('..') || clean.includes('\\') || clean.startsWith('data/')) {
    return false;
  }
  return STATIC_PUBLIC_KEYS.has(clean) || ARCHIVE_RE.test(clean);
}

export class EdgeStore {
  constructor(private readonly env: Env) {}

  async getText(key: string): Promise<string | null> {
    if (!isAllowedPublicKey(key)) return null;
    if (this.env.NEWSWIRE_KV) {
      try {
        const val = await this.env.NEWSWIRE_KV.get(key, 'text');
        if (val !== null) return val;
      } catch {
        // Fall through to R2
      }
    }
    if (this.env.NEWSWIRE_R2) {
      try {
        const obj = await this.env.NEWSWIRE_R2.get(key);
        if (obj) return await obj.text();
      } catch {
        return null;
      }
    }
    return null;
  }

  async putJson(key: string, payload: unknown): Promise<void> {
    if (!isAllowedPublicKey(key)) {
      throw new Error(`Refusing to store disallowed key: ${key}`);
    }
    const serialized = JSON.stringify(payload);
    if (this.env.NEWSWIRE_KV) {
      await this.env.NEWSWIRE_KV.put(key, serialized);
    }
    if (this.env.NEWSWIRE_R2) {
      await this.env.NEWSWIRE_R2.put(key, serialized, {
        httpMetadata: { contentType: 'application/json; charset=utf-8' },
      });
    }
  }
}
