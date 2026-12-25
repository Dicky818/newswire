import type { MarketDataset, NewsDataset, NewsItem } from './types';
import { safeHttpUrl } from '../utils/security';

function resolveDataBase(): string {
  const raw = (import.meta as { env?: Record<string, string | undefined> }).env?.VITE_DATA_BASE_URL;
  if (raw) {
    const clean = safeHttpUrl(raw.trim());
    if (clean) return clean.replace(/\/+$/, '');
  }
  return './data';
}

const DATA_BASE = resolveDataBase();

export async function fetchNewsDataset(): Promise<NewsDataset> {
  const resp = await fetch(`${DATA_BASE}/news.json?t=${Date.now()}`, { cache: 'no-store' });
  if (!resp.ok) throw new Error(`news.json HTTP ${resp.status}`);
  const data = (await resp.json()) as NewsDataset;
  if (!data || !Array.isArray(data.items)) throw new Error('Invalid news payload');
  return data;
}

export async function fetchMarketDataset(): Promise<MarketDataset | null> {
  try {
    const resp = await fetch(`${DATA_BASE}/market.json?t=${Date.now()}`, { cache: 'no-store' });
    if (!resp.ok) return null;
    const data = (await resp.json()) as MarketDataset;
    if (!data || !Array.isArray(data.indices)) return null;
    return data;
  } catch {
    return null;
  }
}

export async function fetchArchiveItem(id: number): Promise<NewsItem | null> {
  const now = new Date();
  for (let offset = 0; offset < 3; offset += 1) {
    const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - offset, 1));
    const ym = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
    try {
      const resp = await fetch(`${DATA_BASE}/archive/${ym}.json`, { cache: 'force-cache' });
      if (!resp.ok) continue;
      const payload = (await resp.json()) as { items?: NewsItem[] };
      const match = (payload.items || []).find((it) => it.id === id);
      if (match) return match;
    } catch {
      continue;
    }
  }
  return null;
}
