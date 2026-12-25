import type { Lang, NewsItem } from '../data/types';

export function safeHttpUrl(value: unknown): string | null {
  if (typeof value !== 'string' || !value.trim()) return null;
  try {
    const parsed = new URL(value.trim());
    if ((parsed.protocol === 'http:' || parsed.protocol === 'https:') && !parsed.username && !parsed.password) {
      return parsed.href;
    }
  } catch {
    return null;
  }
  return null;
}

export function formatUtc(iso: string | null | undefined, fallback = '—'): string {
  if (!iso) return fallback;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const yyyy = date.getUTCFullYear();
  const mm = String(date.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(date.getUTCDate()).padStart(2, '0');
  const hh = String(date.getUTCHours()).padStart(2, '0');
  const mi = String(date.getUTCMinutes()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd} ${hh}:${mi} UTC`;
}

export function formatShortTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  const mm = String(date.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(date.getUTCDate()).padStart(2, '0');
  const hh = String(date.getUTCHours()).padStart(2, '0');
  const mi = String(date.getUTCMinutes()).padStart(2, '0');
  return `${mm}-${dd} ${hh}:${mi}`;
}

export interface LocalizedView {
  title: string;
  bullets: string[];
  isMachine: boolean;
  hasOriginal: boolean;
  originalTitle: string;
  originalBullets: string[];
}

export function localizedItem(item: NewsItem, lang: Lang): LocalizedView {
  const originalTitle = item.title || '';
  const originalBullets = Array.isArray(item.summary_bullets) ? item.summary_bullets : [];
  const tr = item.translations?.[lang];
  if (
    tr &&
    typeof tr.title === 'string' &&
    tr.title.trim() &&
    Array.isArray(tr.summary_bullets) &&
    tr.summary_bullets.length === 3
  ) {
    const differs =
      tr.title !== originalTitle ||
      tr.summary_bullets.some((b, i) => b !== originalBullets[i]);
    return {
      title: tr.title,
      bullets: tr.summary_bullets,
      isMachine: Boolean(tr.is_machine && differs),
      hasOriginal: differs,
      originalTitle,
      originalBullets,
    };
  }
  return {
    title: originalTitle,
    bullets: originalBullets,
    isMachine: false,
    hasOriginal: false,
    originalTitle,
    originalBullets,
  };
}
