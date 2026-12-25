import { tr } from '../data/i18n';
import type { NewsItem } from '../data/types';
import type { AppState } from '../state/store';
import { el } from '../utils/dom';
import { formatShortTime, localizedItem, safeHttpUrl } from '../utils/security';

function splitTerms(raw: string): string[] {
  return [...new Set(raw.split(',').map((s) => s.trim()).filter(Boolean))].slice(0, 20);
}

export function getFilteredSortedItems(state: AppState): NewsItem[] {
  const all = state.dataset?.items || [];
  const impSet = new Set(
    splitTerms(state.importance)
      .map((s) => s.toUpperCase())
      .filter((s) => ['P0', 'P1', 'P2', 'P3'].includes(s)),
  );
  const tagLower = state.tag.trim().toLowerCase();
  const tickerUpper = state.ticker.trim().toUpperCase();
  const regionUpper = state.region.trim().toUpperCase();
  const includeTerms = splitTerms(state.include).map((s) => s.toLowerCase());
  const excludeTerms = splitTerms(state.exclude).map((s) => s.toLowerCase());

  const filtered = all.filter((item) => {
    if (state.bookmarksOnly && !state.bookmarks.has(item.id)) return false;
    if (state.category && item.primary_category !== state.category) return false;
    if (impSet.size && !impSet.has(item.importance_level)) return false;
    if (regionUpper && !(item.regions || []).map((r) => r.toUpperCase()).includes(regionUpper)) {
      return false;
    }
    if (tickerUpper) {
      const tickers = (item.related_tickers || []).map((t) => t.toUpperCase());
      const inTickers = tickers.includes(tickerUpper);
      const inText = `${item.title} ${(item.summary_bullets || []).join(' ')}`
        .toUpperCase()
        .includes(tickerUpper);
      if (!inTickers && !inText) return false;
    }
    if (tagLower) {
      const pool = [...(item.sub_tags || []), ...(item.entities || [])].map((s) => s.toLowerCase());
      if (!pool.includes(tagLower)) return false;
    }
    if (includeTerms.length || excludeTerms.length) {
      const loc = localizedItem(item, state.lang);
      const hay = [
        item.title,
        loc.title,
        item.media_name,
        ...(item.summary_bullets || []),
        ...(loc.bullets || []),
        ...(item.sub_tags || []),
        ...(item.entities || []),
        ...(item.related_tickers || []),
      ]
        .join(' ')
        .toLowerCase();
      if (includeTerms.length && !includeTerms.some((term) => hay.includes(term))) return false;
      if (excludeTerms.length && excludeTerms.some((term) => hay.includes(term))) return false;
    }
    return true;
  });

  const sorted = filtered.slice();
  if (state.sort === 'chrono') {
    sorted.sort((a, b) => {
      const ta = Date.parse(a.fetched_at || '') || 0;
      const tb = Date.parse(b.fetched_at || '') || 0;
      if (tb !== ta) return tb - ta;
      return b.id - a.id;
    });
  } else {
    sorted.sort((a, b) => {
      const sa = Number(a.score_breakdown?.total) || 0;
      const sb = Number(b.score_breakdown?.total) || 0;
      if (sb !== sa) return sb - sa;
      const ta = Date.parse(a.fetched_at || '') || 0;
      const tb = Date.parse(b.fetched_at || '') || 0;
      if (tb !== ta) return tb - ta;
      return b.id - a.id;
    });
  }
  return sorted;
}

export interface StreamCallbacks {
  onOpenDetail: (item: NewsItem) => void;
  onSelectDesk: (desk: string) => void;
  onSelectTag: (tag: string) => void;
  onSelectTicker: (ticker: string) => void;
  onClearFilter: (key: 'region' | 'ticker' | 'tag' | 'importance' | 'include' | 'exclude' | 'bookmarksOnly' | 'all') => void;
  onApplyRefine: (imp: string, tag: string, exc: string) => void;
  onToggleScore: (id: number) => void;
  onToggleCluster: (id: number) => void;
  onToggleBookmark: (id: number) => void;
  onPage: (page: number) => void;
  onRefresh: () => void;
}

export function renderFeedStream(
  state: AppState,
  items: NewsItem[],
  cb: StreamCallbacks,
): HTMLElement {
  const lang = state.lang;
  const limit = Math.max(1, Math.min(100, state.limit));
  const pages = Math.max(1, Math.ceil(items.length / limit));
  if (state.page > pages) state.page = pages;
  const start = (state.page - 1) * limit;
  const slice = items.slice(start, start + limit);

  const isFiltered = Boolean(
    state.category ||
      state.importance ||
      state.tag ||
      state.ticker ||
      state.region ||
      state.include ||
      state.exclude ||
      state.bookmarksOnly,
  );

  const chips: HTMLElement[] = [];
  const addChip = (
    key: 'region' | 'ticker' | 'tag' | 'importance' | 'include' | 'exclude' | 'bookmarksOnly',
    label: string,
  ) => {
    chips.push(
      el('span', { class: 'chip' }, [
        label,
        el('button', {
          type: 'button',
          text: '×',
          'aria-label': tr(lang, 'close'),
          onclick: () => cb.onClearFilter(key),
        }),
      ]),
    );
  };
  if (state.region) addChip('region', `${tr(lang, 'chip_region')}: ${tr(lang, `region.${state.region}`)}`);
  if (state.ticker) addChip('ticker', `${tr(lang, 'chip_ticker')}: ${state.ticker}`);
  if (state.tag) addChip('tag', `${tr(lang, 'chip_tag')}: ${state.tag}`);
  if (state.importance) addChip('importance', `${tr(lang, 'chip_imp')}: ${state.importance}`);
  if (state.include) addChip('include', `${tr(lang, 'chip_query')}: ${state.include}`);
  if (state.exclude) addChip('exclude', `${tr(lang, 'chip_exclude')}: ${state.exclude}`);
  if (state.bookmarksOnly) addChip('bookmarksOnly', tr(lang, 'chip_bookmarks'));

  const impInput = el('input', { type: 'text', value: state.importance, placeholder: 'P0,P1' });
  const tagInput = el('input', { type: 'text', value: state.tag, placeholder: 'NVIDIA' });
  const excInput = el('input', { type: 'text', value: state.exclude, placeholder: 'rumor' });

  const refineForm = el(
    'form',
    {
      class: 'filter-grid',
      onsubmit: (ev) => {
        ev.preventDefault();
        cb.onApplyRefine(impInput.value.trim(), tagInput.value.trim(), excInput.value.trim());
      },
    },
    [
      el('div', { class: 'filter-field' }, [el('label', { text: tr(lang, 'filter_importance') }), impInput]),
      el('div', { class: 'filter-field' }, [el('label', { text: tr(lang, 'filter_tag') }), tagInput]),
      el('div', { class: 'filter-field' }, [el('label', { text: tr(lang, 'filter_exclude') }), excInput]),
      el('div', { style: 'grid-column:1 / -1;display:flex;gap:8px;justify-content:flex-end;' }, [
        el('button', { type: 'submit', class: 'icon-btn', text: tr(lang, 'filter_apply') }),
        el('button', {
          type: 'button',
          class: 'link-btn',
          text: tr(lang, 'filter_reset'),
          onclick: () => cb.onClearFilter('all'),
        }),
      ]),
    ],
  );

  const headingTitle = state.category
    ? tr(lang, `category.${state.category}`)
    : isFiltered
      ? tr(lang, 'filtered_heading')
      : tr(lang, 'latest_heading');

  const toolbar = el('div', { class: 'stream-toolbar' }, [
    el('div', { class: 'stream-top-row' }, [
      el('div', { class: 'stream-heading' }, [
        el('h1', { text: headingTitle }),
        el('span', {
          class: 'stream-count tabular',
          text: slice.length
            ? `${items.length} ${tr(lang, 'stories')} · ${start + 1}–${start + slice.length}`
            : `0 ${tr(lang, 'stories')}`,
        }),
      ]),
      isFiltered
        ? el('button', {
            type: 'button',
            class: 'link-btn',
            text: tr(lang, 'filter_reset'),
            onclick: () => cb.onClearFilter('all'),
          })
        : null,
    ]),
    chips.length ? el('div', { class: 'active-chips' }, chips) : null,
    el('details', { class: 'filter-drawer' }, [
      el('summary', { text: tr(lang, 'filter_drawer') }),
      refineForm,
    ]),
  ]);

  const list = el('div', { class: 'news-list' });
  if (state.error && !state.dataset) {
    list.appendChild(
      el('div', { class: 'empty-panel' }, [
        el('h2', { text: tr(lang, 'load_error') }),
        el('p', { text: state.error }),
        el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'refresh_now'), onclick: cb.onRefresh }),
      ]),
    );
  } else if (!slice.length) {
    list.appendChild(
      el('div', { class: 'empty-panel' }, [
        el('h2', { text: tr(lang, 'empty_title') }),
        el('p', { text: tr(lang, 'empty_desc') }),
        isFiltered
          ? el('button', {
              type: 'button',
              class: 'icon-btn',
              text: tr(lang, 'filter_reset'),
              onclick: () => cb.onClearFilter('all'),
            })
          : null,
      ]),
    );
  } else {
    slice.forEach((item, idx) => {
      const loc = localizedItem(item, lang);
      const sb = item.score_breakdown;
      const cluster =
        item.cluster_sources && item.cluster_sources.length
          ? item.cluster_sources
          : item.related_sources || [];
      const uniqueSources = Math.max(1, cluster.length);
      const safeUrl = safeHttpUrl(item.url);
      const isSelected = idx === state.selectedIndex;
      const isRead = state.readIds.has(item.id);
      const isSaved = state.bookmarks.has(item.id);
      const scoreOpen = state.expandedScores.has(item.id);
      const clusterOpen = state.expandedClusters.has(item.id);

      const scoreBreakdownBox =
        scoreOpen && sb
          ? el('div', { class: 'score-breakdown-box' }, [
              el('span', {}, [tr(lang, 'score_sev'), ' ', el('strong', { text: sb.severity.toFixed(1) })]),
              el('span', {}, [tr(lang, 'score_conv'), ' ', el('strong', { text: sb.convergence.toFixed(1) })]),
              el('span', {}, [tr(lang, 'score_vel'), ' ', el('strong', { text: sb.velocity.toFixed(1) })]),
              el('span', {}, [tr(lang, 'score_rec'), ' ', el('strong', { text: sb.recency.toFixed(2) })]),
            ])
          : null;

      const clusterDrawer = clusterOpen
        ? el('div', { class: 'cluster-drawer' }, [
            el('div', { class: 'cluster-drawer-title', text: tr(lang, 'cluster_title') }),
            el(
              'ul',
              { class: 'cluster-list' },
              cluster.map((src) => {
                const href = safeHttpUrl(src.url);
                return el('li', {}, [
                  href
                    ? el('a', {
                        href,
                        target: '_blank',
                        rel: 'noopener noreferrer',
                        text: src.title || src.media_name || href,
                      })
                    : el('span', { text: src.media_name || '—' }),
                  el('span', { class: 'mono', style: 'color:var(--muted);font-size:10px;white-space:nowrap', text: src.media_name || '' }),
                ]);
              }),
            ),
          ])
        : null;

      const tagNodes: HTMLElement[] = [];
      for (const tk of (item.related_tickers || []).slice(0, 4)) {
        tagNodes.push(
          el('button', {
            type: 'button',
            class: 'tag-btn is-ticker',
            text: tk,
            onclick: () => cb.onSelectTicker(tk),
          }),
        );
      }
      for (const tg of (item.sub_tags || []).slice(0, 3)) {
        tagNodes.push(
          el('button', {
            type: 'button',
            class: 'tag-btn',
            text: tg,
            onclick: () => cb.onSelectTag(tg),
          }),
        );
      }

      list.appendChild(
        el(
          'article',
          {
            class: `news-card${isRead ? ' is-read' : ''}`,
            'data-priority': item.importance_level,
            'data-selected': isSelected ? 'true' : null,
            'data-article-id': item.id,
          },
          [
            el('div', { class: 'card-meta' }, [
              el('button', {
                type: 'button',
                class: 'desk-pill',
                text: tr(lang, `category.${item.primary_category}`),
                onclick: () => cb.onSelectDesk(item.primary_category),
              }),
              el('span', {
                class: `prio-badge prio-${item.importance_level}`,
                text: `${item.importance_level} ${tr(lang, `priority.${item.importance_level}`)}`,
              }),
              sb
                ? el('button', {
                    type: 'button',
                    class: 'score-pill',
                    'aria-expanded': String(scoreOpen),
                    text: tr(lang, 'score_label', { score: sb.total.toFixed(1) }),
                    onclick: () => cb.onToggleScore(item.id),
                  })
                : null,
              item.market_sentiment
                ? el('span', {
                    class: `sent-pill ${item.market_sentiment === '利好' ? 'sent-pos' : item.market_sentiment === '利空' ? 'sent-neg' : 'sent-neu'}`,
                    text: tr(lang, `sentiment.${item.market_sentiment}`),
                  })
                : null,
              el('time', { class: 'card-time tabular', datetime: item.fetched_at, text: formatShortTime(item.fetched_at) }),
            ]),
            scoreBreakdownBox,
            el('h2', { class: 'card-title' }, [
              el('a', {
                href: `#/news/${item.id}`,
                text: loc.title,
                onclick: (ev) => {
                  ev.preventDefault();
                  cb.onOpenDetail(item);
                },
              }),
            ]),
            el(
              'ul',
              { class: 'card-bullets' },
              loc.bullets.map((b) => el('li', { text: b })),
            ),
            el('div', { class: 'card-footer' }, [
              el('div', { class: 'card-source-row' }, [
                el('strong', { text: item.media_name, style: 'color:var(--text-soft)' }),
                uniqueSources > 1
                  ? el('button', {
                      type: 'button',
                      class: 'cluster-btn',
                      'aria-expanded': String(clusterOpen),
                      text: tr(lang, 'sources_count', { count: uniqueSources }),
                      onclick: () => cb.onToggleCluster(item.id),
                    })
                  : null,
                loc.isMachine
                  ? el('span', { class: 'machine-badge', text: tr(lang, 'machine_translation') })
                  : null,
              ]),
              el('div', { class: 'card-actions' }, [
                el('button', {
                  type: 'button',
                  class: 'mini-btn',
                  'aria-pressed': String(isSaved),
                  text: isSaved ? tr(lang, 'bookmark_saved') : tr(lang, 'bookmark_save'),
                  onclick: () => cb.onToggleBookmark(item.id),
                }),
                el('button', {
                  type: 'button',
                  class: 'mini-btn',
                  text: tr(lang, 'read_detail'),
                  onclick: () => cb.onOpenDetail(item),
                }),
                safeUrl
                  ? el('a', {
                      class: 'mini-btn',
                      href: safeUrl,
                      target: '_blank',
                      rel: 'noopener noreferrer',
                      text: tr(lang, 'open_source'),
                    })
                  : null,
              ]),
            ]),
            tagNodes.length ? el('div', { class: 'tag-row', style: 'margin-top:8px;' }, tagNodes) : null,
            clusterDrawer,
          ],
        ),
      );
    });
  }

  const pagination = el('nav', { class: 'pagination-bar', 'aria-label': 'Pagination' }, [
    el('button', {
      type: 'button',
      disabled: state.page <= 1,
      text: tr(lang, 'prev_page'),
      onclick: () => cb.onPage(state.page - 1),
    }),
    el('span', { text: tr(lang, 'page_of', { page: state.page, pages }) }),
    el('button', {
      type: 'button',
      disabled: state.page >= pages,
      text: tr(lang, 'next_page'),
      onclick: () => cb.onPage(state.page + 1),
    }),
  ]);

  return el('section', { class: 'center-stream', 'aria-label': headingTitle }, [
    toolbar,
    list,
    pagination,
  ]);
}
