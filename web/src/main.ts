import './styles/tokens.css';
import './styles/layout.css';

import { renderAboutView } from './components/AboutView';
import { renderChangelogView } from './components/ChangelogView';
import { renderDetailDrawer } from './components/DetailDrawer';
import { getFilteredSortedItems, renderFeedStream } from './components/FeedStream';
import { renderGeoMapPanel } from './components/GeoMapPanel';
import { renderHeaderNav } from './components/HeaderNav';
import { renderHeatChart } from './components/HeatChart';
import { renderMarketStrip } from './components/MarketStrip';
import { renderRadarSidebar } from './components/RadarSidebar';
import { renderShortcutsModal } from './components/ShortcutsModal';
import { fetchArchiveItem, fetchMarketDataset, fetchNewsDataset } from './data/client';
import { tr } from './data/i18n';
import {
  REFRESH_INTERVAL_SEC,
  REPO_URL,
  type MarketQuote,
  type MobileTab,
  type NewsItem,
} from './data/types';
import {
  createInitialState,
  markRead,
  parseLocationIntoState,
  setLanguage,
  setSortMode,
  syncStateToHash,
  toggleBookmark,
} from './state/store';
import { el } from './utils/dom';

const root = document.getElementById('app')!;
const state = createInitialState();
parseLocationIntoState(state);

function findCurrentDetailItem(): NewsItem | null {
  if (state.articleId === null) return null;
  const fromLive = (state.dataset?.items || []).find((it) => it.id === state.articleId);
  if (fromLive) return fromLive;
  if (state.archiveItem && state.archiveItem.id === state.articleId) return state.archiveItem;
  return null;
}

async function ensureArchiveLoaded(): Promise<void> {
  if (state.view !== 'detail' || state.articleId === null) return;
  if (findCurrentDetailItem() || state.archiveLoading) return;
  const targetId = state.articleId;
  state.archiveLoading = true;
  render();
  const found = await fetchArchiveItem(targetId);
  state.archiveLoading = false;
  if (state.articleId === targetId) {
    state.archiveItem = found;
    render();
  }
}

function goHome(): void {
  state.view = 'feed';
  state.articleId = null;
  state.archiveItem = null;
  state.category = '';
  state.page = 1;
  state.selectedIndex = -1;
  syncStateToHash(state);
  render();
}

function selectDesk(desk: string): void {
  state.view = 'feed';
  state.articleId = null;
  state.category = desk;
  state.page = 1;
  state.selectedIndex = -1;
  state.mobileTab = 'feed';
  syncStateToHash(state);
  render();
}

function openDetail(item: NewsItem): void {
  state.view = 'detail';
  state.articleId = item.id;
  state.archiveItem = null;
  markRead(state, item.id);
  syncStateToHash(state);
  render();
}

function closeDetail(): void {
  state.view = 'feed';
  state.articleId = null;
  state.archiveItem = null;
  syncStateToHash(state);
  render();
}

function handleSelectQuote(q: MarketQuote): void {
  state.view = 'feed';
  state.articleId = null;
  state.page = 1;
  state.selectedIndex = -1;
  state.mobileTab = 'feed';

  if (q.symbol.startsWith('^') || q.symbol.includes('=')) {
    // Index / commodity: switch to its desk or filter by alias keyword
    const term = state.lang === 'en' ? q.name_en : q.name_zh;
    if (state.include.toLowerCase() === term.toLowerCase()) {
      state.include = '';
    } else {
      state.category = q.desk || '';
      state.ticker = '';
      state.include = '';
    }
  } else {
    state.ticker = state.ticker.toUpperCase() === q.symbol.toUpperCase() ? '' : q.symbol;
    state.category = '';
  }
  syncStateToHash(state);
  render();
}

function clearFilter(
  key: 'region' | 'ticker' | 'tag' | 'importance' | 'include' | 'exclude' | 'bookmarksOnly' | 'all',
): void {
  if (key === 'all') {
    state.category = '';
    state.region = '';
    state.ticker = '';
    state.tag = '';
    state.importance = '';
    state.include = '';
    state.exclude = '';
    state.bookmarksOnly = false;
  } else if (key === 'bookmarksOnly') {
    state.bookmarksOnly = false;
  } else {
    state[key] = '';
  }
  state.page = 1;
  state.selectedIndex = -1;
  syncStateToHash(state);
  render();
}

let lastVisibleSlice: NewsItem[] = [];

function render(): void {
  document.documentElement.lang = state.lang;
  document.title = tr(state.lang, 'title');

  const filtered = getFilteredSortedItems(state);
  const start = (state.page - 1) * state.limit;
  lastVisibleSlice = filtered.slice(start, start + state.limit);

  const skip = el('a', { class: 'skip-link', href: '#main-content', text: tr(state.lang, 'skip') });
  const marketStrip = renderMarketStrip(state, handleSelectQuote);
  const header = renderHeaderNav(state, {
    onHome: goHome,
    onSelectDesk: selectDesk,
    onChangelog: () => {
      state.view = 'changelog';
      state.articleId = null;
      syncStateToHash(state);
      render();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    onAbout: () => {
      state.view = 'about';
      state.articleId = null;
      syncStateToHash(state);
      render();
      window.scrollTo({ top: 0, behavior: 'smooth' });
    },
    onSearch: (q) => {
      state.view = 'feed';
      state.include = q;
      state.page = 1;
      state.selectedIndex = -1;
      state.mobileTab = 'feed';
      syncStateToHash(state);
      render();
    },
    onSort: (mode) => {
      setSortMode(state, mode);
      syncStateToHash(state);
      render();
    },
    onToggleBookmarks: () => {
      state.view = 'feed';
      state.bookmarksOnly = !state.bookmarksOnly;
      state.page = 1;
      state.mobileTab = 'feed';
      syncStateToHash(state);
      render();
    },
    onLang: (lang) => {
      setLanguage(state, lang);
      syncStateToHash(state);
      render();
    },
    onOpenShortcuts: () => {
      state.shortcutsOpen = !state.shortcutsOpen;
      render();
    },
  });

  const nodes: HTMLElement[] = [skip, marketStrip, header];

  if (state.view === 'changelog') {
    nodes.push(el('main', { id: 'main-content' }, [renderChangelogView(state.lang, goHome)]));
  } else if (state.view === 'about') {
    nodes.push(el('main', { id: 'main-content' }, [renderAboutView(state.lang, goHome)]));
  } else {
    const mobileTabs: Array<[MobileTab, string]> = [
      ['feed', tr(state.lang, 'tab_feed')],
      ['map', tr(state.lang, 'tab_map')],
      ['radar', tr(state.lang, 'tab_radar')],
      ['sources', tr(state.lang, 'tab_sources')],
    ];
    nodes.push(
      el(
        'nav',
        { class: 'mobile-panel-tabs', role: 'tablist', 'aria-label': 'Panels' },
        mobileTabs.map(([tab, label]) =>
          el('button', {
            type: 'button',
            role: 'tab',
            'aria-selected': String(state.mobileTab === tab),
            text: label,
            onclick: () => {
              state.mobileTab = tab;
              render();
            },
          }),
        ),
      ),
    );

    const leftRail = el('aside', { class: 'rail-left' }, [
      renderGeoMapPanel(state, (region) => {
        state.view = 'feed';
        state.region = region;
        state.page = 1;
        state.selectedIndex = -1;
        state.mobileTab = 'feed';
        syncStateToHash(state);
        render();
      }),
      renderHeatChart(state, (tag) => {
        state.view = 'feed';
        state.tag = tag;
        state.page = 1;
        state.selectedIndex = -1;
        state.mobileTab = 'feed';
        syncStateToHash(state);
        render();
      }),
    ]);

    const center = renderFeedStream(state, filtered, {
      onOpenDetail: openDetail,
      onSelectDesk: selectDesk,
      onSelectTag: (tag) => {
        state.view = 'feed';
        state.tag = tag;
        state.page = 1;
        syncStateToHash(state);
        render();
      },
      onSelectTicker: (ticker) => {
        state.view = 'feed';
        state.ticker = ticker;
        state.page = 1;
        syncStateToHash(state);
        render();
      },
      onClearFilter: clearFilter,
      onApplyRefine: (imp, tag, exc) => {
        state.importance = imp;
        state.tag = tag;
        state.exclude = exc;
        state.page = 1;
        syncStateToHash(state);
        render();
      },
      onToggleScore: (id) => {
        if (state.expandedScores.has(id)) state.expandedScores.delete(id);
        else state.expandedScores.add(id);
        render();
      },
      onToggleCluster: (id) => {
        if (state.expandedClusters.has(id)) state.expandedClusters.delete(id);
        else state.expandedClusters.add(id);
        render();
      },
      onToggleBookmark: (id) => {
        toggleBookmark(state, id);
        render();
      },
      onPage: (nextPage) => {
        state.page = Math.max(1, nextPage);
        state.selectedIndex = -1;
        syncStateToHash(state);
        render();
        window.scrollTo({ top: 0, behavior: 'smooth' });
      },
      onRefresh: () => void loadAll(),
    });

    const rightRail = renderRadarSidebar(state, {
      onSelectTicker: (sym) => {
        state.view = 'feed';
        state.ticker = sym;
        state.page = 1;
        state.mobileTab = 'feed';
        syncStateToHash(state);
        render();
      },
      onSelectDesk: selectDesk,
      onRefresh: () => void loadAll(),
    });

    nodes.push(
      el('main', { id: 'main-content', class: 'warroom-main' }, [
        el('div', { class: 'warroom-grid', 'data-mobile-tab': state.mobileTab }, [
          leftRail,
          center,
          rightRail,
        ]),
      ]),
    );
  }

  nodes.push(
    el('footer', { class: 'site-footer' }, [
      el('span', { text: tr(state.lang, 'footer_tagline') }),
      el('div', { class: 'footer-links' }, [
        el('a', { href: REPO_URL, target: '_blank', rel: 'noopener noreferrer', text: 'GitHub ↗' }),
        el('a', { href: `${REPO_URL}/blob/main/SOURCES.md`, target: '_blank', rel: 'noopener noreferrer', text: 'SOURCES' }),
        el('a', { href: `${REPO_URL}/blob/main/DEPLOYMENT.md`, target: '_blank', rel: 'noopener noreferrer', text: 'DEPLOYMENT' }),
      ]),
    ]),
  );

  if (state.view === 'detail') {
    const detailItem = findCurrentDetailItem();
    nodes.push(
      renderDetailDrawer(state, detailItem, {
        onClose: closeDetail,
        onSelectTag: (tag) => {
          state.view = 'feed';
          state.articleId = null;
          state.tag = tag;
          state.page = 1;
          syncStateToHash(state);
          render();
        },
        onSelectTicker: (tk) => {
          state.view = 'feed';
          state.articleId = null;
          state.ticker = tk;
          state.page = 1;
          syncStateToHash(state);
          render();
        },
        onSelectRegion: (reg) => {
          state.view = 'feed';
          state.articleId = null;
          state.region = reg;
          state.page = 1;
          syncStateToHash(state);
          render();
        },
        onToggleBookmark: (id) => {
          toggleBookmark(state, id);
          render();
        },
      }),
    );
  }

  if (state.shortcutsOpen) {
    nodes.push(
      renderShortcutsModal(state.lang, () => {
        state.shortcutsOpen = false;
        render();
      }),
    );
  }

  root.replaceChildren(...nodes);
}

async function loadAll(): Promise<void> {
  if (state.loading) return;
  state.loading = true;
  state.error = null;
  render();
  try {
    const [news, market] = await Promise.all([fetchNewsDataset(), fetchMarketDataset()]);
    state.dataset = news;
    if (market) state.market = market;
    state.secondsUntilRefresh = REFRESH_INTERVAL_SEC;
  } catch (err) {
    state.error = err instanceof Error ? err.message : String(err);
  } finally {
    state.loading = false;
    render();
    if (state.view === 'detail') {
      void ensureArchiveLoaded();
    }
  }
}

function tickCountdown(): void {
  if (state.secondsUntilRefresh > 0) {
    state.secondsUntilRefresh -= 1;
  } else {
    state.secondsUntilRefresh = REFRESH_INTERVAL_SEC;
    void loadAll();
  }
  const badge = document.getElementById('countdown-badge');
  if (badge) {
    const mm = String(Math.floor(state.secondsUntilRefresh / 60)).padStart(2, '0');
    const ss = String(state.secondsUntilRefresh % 60).padStart(2, '0');
    badge.textContent = `${mm}:${ss}`;
  }
}

function handleKeydown(ev: KeyboardEvent): void {
  const target = ev.target;
  const editing =
    target instanceof Element &&
    (target.matches('input, textarea, select') || (target as HTMLElement).isContentEditable);

  if (ev.key === 'Escape') {
    if (state.shortcutsOpen) {
      state.shortcutsOpen = false;
      render();
      return;
    }
    if (state.view === 'detail') {
      closeDetail();
      return;
    }
    if (editing && target instanceof HTMLElement) {
      target.blur();
    }
    return;
  }

  if (editing || ev.ctrlKey || ev.metaKey || ev.altKey) return;

  if (ev.key === '/') {
    ev.preventDefault();
    const input = document.getElementById('warroom-search') as HTMLInputElement | null;
    input?.focus();
    return;
  }
  if (ev.key === '?') {
    ev.preventDefault();
    state.shortcutsOpen = !state.shortcutsOpen;
    render();
    return;
  }
  if (ev.key === 's') {
    setSortMode(state, state.sort === 'heat' ? 'chrono' : 'heat');
    syncStateToHash(state);
    render();
    return;
  }
  if (state.view !== 'feed' || !lastVisibleSlice.length) return;

  if (ev.key === 'j') {
    state.selectedIndex = Math.min(lastVisibleSlice.length - 1, state.selectedIndex + 1);
    render();
    const card = document.querySelector(`[data-selected="true"]`);
    card?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  } else if (ev.key === 'k') {
    state.selectedIndex = Math.max(0, state.selectedIndex - 1);
    render();
    const card = document.querySelector(`[data-selected="true"]`);
    card?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  } else if ((ev.key === 'o' || ev.key === 'Enter') && state.selectedIndex >= 0) {
    const picked = lastVisibleSlice[state.selectedIndex];
    if (picked) openDetail(picked);
  } else if (ev.key === 'b' && state.selectedIndex >= 0) {
    const picked = lastVisibleSlice[state.selectedIndex];
    if (picked) {
      toggleBookmark(state, picked.id);
      render();
    }
  }
}

window.addEventListener('keydown', handleKeydown);
window.addEventListener('hashchange', () => {
  parseLocationIntoState(state);
  render();
  if (state.view === 'detail') {
    void ensureArchiveLoaded();
  }
});

render();
void loadAll();
window.setInterval(tickCountdown, 1000);
