import { tr } from '../data/i18n';
import type { AppState } from '../state/store';
import { el } from '../utils/dom';
import { buildSparklineSvg } from '../utils/scoring';

function buildTagSeries(state: AppState, tag: string): number[] {
  const items = state.dataset?.items || [];
  const lower = tag.toLowerCase();
  const buckets = new Array<number>(8).fill(0);
  const now = Date.now();
  const bucketMs = 3 * 60 * 60 * 1000;
  for (const item of items) {
    const matched =
      (item.sub_tags || []).some((t) => t.toLowerCase() === lower) ||
      (item.entities || []).some((e) => e.toLowerCase() === lower);
    if (!matched) continue;
    const ts = Date.parse(item.fetched_at || '');
    if (Number.isNaN(ts)) continue;
    const age = now - ts;
    if (age < 0 || age > 8 * bucketMs) continue;
    const idx = Math.min(7, Math.max(0, 7 - Math.floor(age / bucketMs)));
    buckets[idx] += 1;
  }
  return buckets;
}

export function renderHeatChart(
  state: AppState,
  onSelectTag: (tag: string) => void,
): HTMLElement {
  const lang = state.lang;
  const trending = state.dataset?.trending?.items || [];
  const list = el('ol', { class: 'heat-list' });

  if (!trending.length) {
    list.appendChild(
      el('li', { class: 'panel-body', style: 'color:var(--muted);font-size:12px;', text: tr(lang, 'no_data') }),
    );
  } else {
    trending.slice(0, 10).forEach((entry, idx) => {
      const series = buildTagSeries(state, entry.tag);
      const trendingUp = series[series.length - 1] >= series[0];
      list.appendChild(
        el('li', { class: 'heat-item' }, [
          el(
            'button',
            {
              type: 'button',
              onclick: () => onSelectTag(entry.tag),
            },
            [
              el('span', { class: 'heat-rank', text: String(idx + 1).padStart(2, '0') }),
              el('span', { class: 'heat-label', text: entry.tag }),
              buildSparklineSvg(series, 54, 18, trendingUp ? '#2dd4a8' : '#f5b14c'),
              el('span', { class: 'heat-count', text: String(entry.count) }),
            ],
          ),
        ]),
      );
    });
  }

  return el('section', { class: 'panel panel-heat', 'aria-label': tr(lang, 'heat_title') }, [
    el('div', { class: 'panel-header' }, [
      el('h2', { class: 'panel-title', text: tr(lang, 'heat_title') }),
      el('span', { class: 'panel-badge', text: '24H' }),
    ]),
    list,
  ]);
}
