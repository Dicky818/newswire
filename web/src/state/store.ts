import {
  DESKS,
  REFRESH_INTERVAL_SEC,
  type Lang,
  type MarketDataset,
  type MobileTab,
  type NewsDataset,
  type NewsItem,
  type SortMode,
  type ViewMode,
} from '../data/types';
import {
  loadBookmarks,
  loadReadIds,
  loadSavedLang,
  loadSavedSort,
  saveBookmarks,
  saveLang,
  saveReadIds,
  saveSort,
} from '../utils/storage';

export interface AppState {
  lang: Lang;
  view: ViewMode;
  articleId: number | null;
  archiveItem: NewsItem | null;
  archiveLoading: boolean;
  category: string;
  importance: string;
  tag: string;
  ticker: string;
  region: string;
  include: string;
  exclude: string;
  bookmarksOnly: boolean;
  sort: SortMode;
  page: number;
  limit: number;
  mobileTab: MobileTab;
  selectedIndex: number;
  expandedScores: Set<number>;
  expandedClusters: Set<number>;
  shortcutsOpen: boolean;
  bookmarks: Set<number>;
  readIds: Set<number>;
  dataset: NewsDataset | null;
  market: MarketDataset | null;
  loading: boolean;
  error: string | null;
  secondsUntilRefresh: number;
}

export function createInitialState(): AppState {
  return {
    lang: loadSavedLang(),
    view: 'feed',
    articleId: null,
    archiveItem: null,
    archiveLoading: false,
    category: '',
    importance: '',
    tag: '',
    ticker: '',
    region: '',
    include: '',
    exclude: '',
    bookmarksOnly: false,
    sort: loadSavedSort(),
    page: 1,
    limit: 20,
    mobileTab: 'feed',
    selectedIndex: -1,
    expandedScores: new Set(),
    expandedClusters: new Set(),
    shortcutsOpen: false,
    bookmarks: loadBookmarks(),
    readIds: loadReadIds(),
    dataset: null,
    market: null,
    loading: false,
    error: null,
    secondsUntilRefresh: REFRESH_INTERVAL_SEC,
  };
}

export function parseLocationIntoState(state: AppState): void {
  const rawHash = window.location.hash || '#/';
  const [hashPath, hashQuery] = rawHash.split('?');
  const params = new URLSearchParams(hashQuery || window.location.search);

  const pLang = params.get('lang');
  if (pLang === 'en' || pLang === 'zh-Hant') state.lang = pLang;

  const pSort = params.get('sort');
  if (pSort === 'heat' || pSort === 'chrono') state.sort = pSort;

  state.importance = params.get('importance') || '';
  state.tag = params.get('tag') || '';
  state.ticker = params.get('ticker') || '';
  state.region = params.get('region') || '';
  state.include = params.get('q') || '';
  state.exclude = params.get('exclude') || '';
  state.bookmarksOnly = params.get('bookmarks') === '1';

  const pPage = Number(params.get('page') || '1');
  state.page = Number.isFinite(pPage) && pPage >= 1 ? Math.floor(pPage) : 1;

  if (hashPath === '#/about' || hashPath === '#about') {
    state.view = 'about';
    state.articleId = null;
    return;
  }
  if (hashPath === '#/changelog' || hashPath === '#changelog') {
    state.view = 'changelog';
    state.articleId = null;
    return;
  }
  const detailMatch = hashPath.match(/^#\/?news\/(\d+)$/);
  if (detailMatch) {
    state.view = 'detail';
    state.articleId = Number(detailMatch[1]);
    return;
  }
  const catMatch = hashPath.match(/^#\/?category\/([a-z-]+)$/);
  if (catMatch) {
    const desk = DESKS.find((d) => d.slug === catMatch[1]);
    state.category = desk ? desk.name : '';
  } else {
    state.category = '';
  }
  state.view = 'feed';
  state.articleId = null;
}

export function syncStateToHash(state: AppState): void {
  const params = new URLSearchParams();
  if (state.lang === 'en') params.set('lang', 'en');
  if (state.sort === 'chrono') params.set('sort', 'chrono');
  if (state.importance.trim()) params.set('importance', state.importance.trim());
  if (state.tag.trim()) params.set('tag', state.tag.trim());
  if (state.ticker.trim()) params.set('ticker', state.ticker.trim());
  if (state.region.trim()) params.set('region', state.region.trim());
  if (state.include.trim()) params.set('q', state.include.trim());
  if (state.exclude.trim()) params.set('exclude', state.exclude.trim());
  if (state.bookmarksOnly) params.set('bookmarks', '1');
  if (state.page > 1 && state.view === 'feed') params.set('page', String(state.page));

  let path = '#/';
  if (state.view === 'about') {
    path = '#/about';
  } else if (state.view === 'changelog') {
    path = '#/changelog';
  } else if (state.view === 'detail' && state.articleId !== null) {
    path = `#/news/${state.articleId}`;
  } else if (state.category) {
    const desk = DESKS.find((d) => d.name === state.category);
    if (desk) path = `#/category/${desk.slug}`;
  }

  const qs = params.toString();
  const next = qs ? `${path}?${qs}` : path;
  if (window.location.hash !== next) {
    window.history.replaceState(null, '', next);
  }
}

export function setLanguage(state: AppState, lang: Lang): void {
  state.lang = lang;
  saveLang(lang);
}

export function setSortMode(state: AppState, sort: SortMode): void {
  state.sort = sort;
  state.page = 1;
  state.selectedIndex = -1;
  saveSort(sort);
}

export function toggleBookmark(state: AppState, id: number): void {
  if (state.bookmarks.has(id)) state.bookmarks.delete(id);
  else state.bookmarks.add(id);
  saveBookmarks(state.bookmarks);
}

export function markRead(state: AppState, id: number): void {
  if (!state.readIds.has(id)) {
    state.readIds.add(id);
    saveReadIds(state.readIds);
  }
}
