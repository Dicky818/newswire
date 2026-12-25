import type { Lang, SortMode } from '../data/types';

const KEY_LANG = 'newswire_lang';
const KEY_SORT = 'newswire_sort';
const KEY_BOOKMARKS = 'newswire_bookmarks';
const KEY_READ = 'newswire_read_ids';

function readJsonSet(key: string): Set<number> {
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.filter((x) => typeof x === 'number' && Number.isFinite(x)));
  } catch {
    return new Set();
  }
}

function writeJsonSet(key: string, values: Set<number>, maxSize = 500): void {
  try {
    const arr = [...values].slice(-maxSize);
    window.localStorage.setItem(key, JSON.stringify(arr));
  } catch {
    // Ignore storage quota errors
  }
}

export function loadSavedLang(): Lang {
  try {
    const val = window.localStorage.getItem(KEY_LANG);
    if (val === 'en' || val === 'zh-Hant') return val;
  } catch {
    // ignore
  }
  return 'zh-Hant';
}

export function saveLang(lang: Lang): void {
  try {
    window.localStorage.setItem(KEY_LANG, lang);
  } catch {
    // ignore
  }
}

export function loadSavedSort(): SortMode {
  try {
    const val = window.localStorage.getItem(KEY_SORT);
    if (val === 'chrono' || val === 'heat') return val;
  } catch {
    // ignore
  }
  return 'heat';
}

export function saveSort(sort: SortMode): void {
  try {
    window.localStorage.setItem(KEY_SORT, sort);
  } catch {
    // ignore
  }
}

export function loadBookmarks(): Set<number> {
  return readJsonSet(KEY_BOOKMARKS);
}

export function saveBookmarks(ids: Set<number>): void {
  writeJsonSet(KEY_BOOKMARKS, ids, 300);
}

export function loadReadIds(): Set<number> {
  return readJsonSet(KEY_READ);
}

export function saveReadIds(ids: Set<number>): void {
  writeJsonSet(KEY_READ, ids, 600);
}
