import { tr } from '../data/i18n';
import type { MarketQuote } from '../data/types';
import type { AppState } from '../state/store';
import { el } from '../utils/dom';
import { buildSparklineSvg, formatDeltaPct, formatPrice } from '../utils/scoring';

export function renderMarketStrip(
  state: AppState,
  onSelectQuote: (quote: MarketQuote) => void,
): HTMLElement {
  const m = state.market;
  const lang = state.lang;
  const isStale = !m || m.stale;

  const meta = el('div', { class: 'market-strip-meta' }, [
    el('div', { class: `market-live-row${isStale ? ' is-stale' : ''}` }, [
      el('span', { class: 'pulse-dot', 'aria-hidden': 'true' }),
      el('span', { text: !m ? tr(lang, 'market_loading') : m.stale ? tr(lang, 'market_stale') : tr(lang, 'market_live') }),
    ]),
    el('span', {
      text: m && m.as_of ? `${m.stats.fetched_ok}/${m.stats.total_symbols}` : '—',
    }),
  ]);

  const track = el('div', { class: 'market-track', role: 'list' });
  if (!m) {
    track.appendChild(el('span', { class: 'ticker-name', text: tr(lang, 'market_loading') }));
  } else {
    const quotes = [...(m.indices || []), ...(m.commodities || [])];
    if (!quotes.length) {
      track.appendChild(el('span', { class: 'ticker-name', text: tr(lang, 'market_unavailable') }));
    }
    for (const q of quotes) {
      const delta = formatDeltaPct(q.change_pct);
      const sparkColor = (q.change_pct ?? 0) >= 0 ? '#2dd4a8' : '#f06a6a';
      const isActive =
        (state.ticker && state.ticker.toUpperCase() === q.symbol.toUpperCase()) ||
        (state.include && state.include.toLowerCase() === (lang === 'en' ? q.name_en : q.name_zh).toLowerCase());
      const btn = el(
        'button',
        {
          type: 'button',
          class: `ticker-chip${isActive ? ' is-active' : ''}${q.is_alert ? ' is-alert' : ''}${q.stale ? ' is-stale' : ''}`,
          role: 'listitem',
          title: `${q.name_en} (${q.symbol})${q.news_count_24h ? ` · 24h ${q.news_count_24h} ${tr(lang, 'stories')}` : ''}`,
          onclick: () => onSelectQuote(q),
        },
        [
          el('div', { class: 'ticker-chip-labels' }, [
            el('span', { class: 'ticker-symbol', text: q.symbol }),
            el('span', { class: 'ticker-name', text: lang === 'en' ? q.name_en : q.name_zh }),
          ]),
          buildSparklineSvg(q.sparkline_5d || [], 42, 16, sparkColor),
          el('div', { class: 'ticker-values' }, [
            el('span', { class: 'ticker-price', text: formatPrice(q.price, q.unit) }),
            el('span', { class: `ticker-chg ${delta.cls}`, text: delta.text }),
          ]),
        ],
      );
      track.appendChild(btn);
    }
  }

  const delayNote = el('div', {
    class: 'market-delay-note',
    text: tr(lang, 'market_delay_short'),
    title: lang === 'en' ? m?.delay_note_en || '' : m?.delay_note_zh || '',
  });

  return el('section', { class: 'market-strip', 'aria-label': tr(lang, 'market_live') }, [
    meta,
    track,
    delayNote,
  ]);
}
