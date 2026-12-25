import { tr } from '../data/i18n';
import { RELEASES } from '../data/releases';
import { DESKS, REPO_URL, type Lang, type SortMode } from '../data/types';
import type { AppState } from '../state/store';
import { el, svgEl } from '../utils/dom';

export interface HeaderCallbacks {
  onHome: () => void;
  onSelectDesk: (deskName: string) => void;
  onChangelog: () => void;
  onAbout: () => void;
  onSearch: (query: string) => void;
  onSort: (mode: SortMode) => void;
  onToggleBookmarks: () => void;
  onLang: (lang: Lang) => void;
  onOpenShortcuts: () => void;
}

export function renderHeaderNav(state: AppState, cb: HeaderCallbacks): HTMLElement {
  const lang = state.lang;
  const allItems = state.dataset?.items || [];
  const counts = new Map<string, number>();
  for (const item of allItems) {
    counts.set(item.primary_category, (counts.get(item.primary_category) || 0) + 1);
  }

  const brandMark = svgEl('svg', { class: 'brand-mark', viewBox: '0 0 40 40', 'aria-hidden': 'true' }, [
    svgEl('rect', { width: '40', height: '40', rx: '6', fill: '#172124', stroke: '#2dd4a8', 'stroke-width': '1.6' }),
    svgEl('path', {
      d: 'M8 29V11h5l14 18h5V11h-5v18L13 11H8',
      fill: 'none',
      stroke: '#2dd4a8',
      'stroke-width': '2.6',
      'stroke-linejoin': 'round',
    }),
  ]);

  const searchInput = el('input', {
    id: 'warroom-search',
    type: 'search',
    placeholder: tr(lang, 'search_placeholder'),
    value: state.include,
    'aria-label': tr(lang, 'search_placeholder'),
  });

  const searchForm = el(
    'form',
    {
      class: 'search-box',
      onsubmit: (ev) => {
        ev.preventDefault();
        cb.onSearch(searchInput.value.trim());
      },
    },
    [
      searchInput,
      el('kbd', { class: 'kbd-hint', text: '/' }),
    ],
  );

  const sortToggle = el('div', { class: 'segmented', role: 'group', 'aria-label': 'Sort' }, [
    el('button', {
      type: 'button',
      id: 'sort-heat-btn',
      'aria-pressed': String(state.sort === 'heat'),
      text: tr(lang, 'sort_heat'),
      onclick: () => cb.onSort('heat'),
    }),
    el('button', {
      type: 'button',
      id: 'sort-chrono-btn',
      'aria-pressed': String(state.sort === 'chrono'),
      text: tr(lang, 'sort_chrono'),
      onclick: () => cb.onSort('chrono'),
    }),
  ]);

  const langToggle = el('div', { class: 'segmented', role: 'group', 'aria-label': 'Language' }, [
    el('button', {
      type: 'button',
      'aria-pressed': String(lang === 'zh-Hant'),
      text: '繁中',
      onclick: () => cb.onLang('zh-Hant'),
    }),
    el('button', {
      type: 'button',
      'aria-pressed': String(lang === 'en'),
      text: 'EN',
      onclick: () => cb.onLang('en'),
    }),
  ]);

  const navButtons: HTMLElement[] = [
    el(
      'button',
      {
        type: 'button',
        class: 'desk-tab',
        'aria-current': state.view === 'feed' && !state.category ? 'page' : null,
        onclick: cb.onHome,
      },
      [
        tr(lang, 'all_news'),
        el('span', { class: 'desk-count', text: String(allItems.length) }),
      ],
    ),
  ];

  for (const desk of DESKS) {
    navButtons.push(
      el(
        'button',
        {
          type: 'button',
          class: 'desk-tab',
          'aria-current': state.view === 'feed' && state.category === desk.name ? 'page' : null,
          onclick: () => cb.onSelectDesk(desk.name),
        },
        [
          tr(lang, `category.${desk.name}`),
          el('span', { class: 'desk-count', text: String(counts.get(desk.name) || 0) }),
        ],
      ),
    );
  }

  // Version History tab MUST sit immediately after the 6 vertical desk tabs.
  const latestVersion = RELEASES[0]?.version || 'v2.0.0';
  navButtons.push(
    el(
      'button',
      {
        type: 'button',
        class: 'desk-tab desk-tab-changelog',
        'aria-current': state.view === 'changelog' ? 'page' : null,
        onclick: cb.onChangelog,
      },
      [
        tr(lang, 'changelog'),
        el('span', { class: 'desk-count', text: latestVersion }),
      ],
    ),
  );

  return el('header', { class: 'site-header' }, [
    el('div', { class: 'masthead-row' }, [
      el('div', { class: 'brand-group' }, [
        el(
          'a',
          {
            class: 'brand-link',
            href: '#/',
            onclick: (ev) => {
              ev.preventDefault();
              cb.onHome();
            },
          },
          [
            brandMark,
            el('span', {}, ['News', el('span', { class: 'wire-accent', text: 'Wire' }), '.']),
          ],
        ),
        el('span', { class: 'brand-tagline', text: tr(lang, 'tagline') }),
      ]),
      el('div', { class: 'header-controls' }, [
        searchForm,
        sortToggle,
        el('button', {
          type: 'button',
          class: 'icon-btn',
          'aria-pressed': String(state.bookmarksOnly),
          text: `${tr(lang, 'bookmarks')} (${state.bookmarks.size})`,
          onclick: cb.onToggleBookmarks,
        }),
        langToggle,
        el('button', {
          type: 'button',
          class: 'icon-btn',
          text: '?',
          title: tr(lang, 'shortcuts'),
          'aria-label': tr(lang, 'shortcuts'),
          onclick: cb.onOpenShortcuts,
        }),
        el('button', {
          type: 'button',
          class: 'icon-btn',
          'aria-pressed': String(state.view === 'about'),
          text: tr(lang, 'about'),
          onclick: cb.onAbout,
        }),
        el('a', {
          class: 'icon-btn',
          href: REPO_URL,
          target: '_blank',
          rel: 'noopener noreferrer',
          text: 'GitHub ↗',
        }),
      ]),
    ]),
    el('nav', { class: 'desk-nav', 'aria-label': tr(lang, 'all_news') }, navButtons),
  ]);
}
