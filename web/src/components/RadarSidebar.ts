import { tr } from '../data/i18n';
import { DESKS } from '../data/types';
import type { AppState } from '../state/store';
import { el } from '../utils/dom';
import { buildSparklineSvg, formatDeltaPct, formatPrice } from '../utils/scoring';
import { formatUtc } from '../utils/security';

export interface RadarCallbacks {
  onSelectTicker: (symbol: string) => void;
  onSelectDesk: (desk: string) => void;
  onRefresh: () => void;
}

export function renderRadarSidebar(state: AppState, cb: RadarCallbacks): HTMLElement {
  const lang = state.lang;
  const focus = state.market?.focus_tickers || [];

  // 1) US / HK Focus Tickers Radar
  const radarList = el('ul', { class: 'radar-list' });
  if (!focus.length) {
    radarList.appendChild(
      el('li', { class: 'panel-body', style: 'color:var(--muted);font-size:12px;', text: tr(lang, 'market_unavailable') }),
    );
  } else {
    for (const q of focus) {
      const delta = formatDeltaPct(q.change_pct);
      const sparkColor = (q.change_pct ?? 0) >= 0 ? '#2dd4a8' : '#f06a6a';
      const active = state.ticker.toUpperCase() === q.symbol.toUpperCase();
      const sentCls =
        q.dominant_sentiment === '利好'
          ? 'sent-pos'
          : q.dominant_sentiment === '利空'
            ? 'sent-neg'
            : 'sent-neu';
      radarList.appendChild(
        el('li', { class: 'radar-row' }, [
          el(
            'button',
            {
              type: 'button',
              class: `${active ? 'is-active' : ''}${q.is_alert ? ' is-alert' : ''}`,
              onclick: () => cb.onSelectTicker(active ? '' : q.symbol),
            },
            [
              el('div', {}, [
                el('div', { class: 'radar-sym' }, [
                  q.symbol,
                  q.news_count_24h > 0
                    ? el('span', { class: 'desk-count', text: String(q.news_count_24h) })
                    : null,
                  q.dominant_sentiment
                    ? el('span', { class: `sent-pill ${sentCls}`, text: tr(lang, `sentiment.${q.dominant_sentiment}`) })
                    : null,
                ]),
                el('div', { class: 'radar-sub', text: lang === 'en' ? q.name_en : q.name_zh }),
              ]),
              buildSparklineSvg(q.sparkline_5d || [], 52, 18, sparkColor),
              el('div', { class: 'radar-price-col' }, [
                el('div', { class: 'ticker-price', text: formatPrice(q.price, q.unit) }),
                el('div', { class: `ticker-chg ${delta.cls}`, text: delta.text }),
              ]),
            ],
          ),
        ]),
      );
    }
  }

  const radarPanel = el('section', { class: 'panel panel-radar', 'aria-label': tr(lang, 'radar_title') }, [
    el('div', { class: 'panel-header' }, [
      el('h2', { class: 'panel-title', text: tr(lang, 'radar_title') }),
      el('span', {
        class: `panel-badge${state.market?.stale ? ' is-stale' : ''}`,
        text: `${focus.length}`,
      }),
    ]),
    radarList,
  ]);

  // 2) Desk Sentiment Summary Bars
  const items = state.dataset?.items || [];
  const sentWrap = el('div', { class: 'sentiment-bars' });
  const finDesks = DESKS.filter((d) =>
    ['US Stocks', 'HK Stocks', 'Central Banks & Macro', 'Commodities'].includes(d.name),
  );
  for (const desk of finDesks) {
    const deskItems = items.filter((it) => it.primary_category === desk.name);
    const pos = deskItems.filter((it) => it.market_sentiment === '利好').length;
    const neg = deskItems.filter((it) => it.market_sentiment === '利空').length;
    const neu = Math.max(0, deskItems.length - pos - neg);
    const total = Math.max(1, deskItems.length);
    sentWrap.appendChild(
      el(
        'button',
        {
          type: 'button',
          class: 'sent-bar-row',
          style: 'background:none;border:none;padding:2px 0;text-align:left;width:100%;',
          onclick: () => cb.onSelectDesk(desk.name),
        },
        [
          el('div', { class: 'sent-bar-top' }, [
            el('span', { text: tr(lang, `category.${desk.name}`) }),
            el('span', { class: 'mono', style: 'font-size:10px;color:var(--muted)', text: `${pos}/${neu}/${neg}` }),
          ]),
          el('div', { class: 'sent-bar-track' }, [
            pos ? el('div', { class: 'sent-seg-pos', style: `width:${(pos / total) * 100}%` }) : null,
            neu ? el('div', { class: 'sent-seg-neu', style: `width:${(neu / total) * 100}%` }) : null,
            neg ? el('div', { class: 'sent-seg-neg', style: `width:${(neg / total) * 100}%` }) : null,
          ]),
        ],
      ),
    );
  }
  const sentimentPanel = el('section', { class: 'panel panel-sentiment', 'aria-label': tr(lang, 'sentiment_title') }, [
    el('div', { class: 'panel-header' }, [
      el('h2', { class: 'panel-title', text: tr(lang, 'sentiment_title') }),
      el('span', { class: 'mono', style: 'font-size:10px;color:var(--muted)', text: '+ / = / -' }),
    ]),
    el('div', { class: 'panel-body' }, [sentWrap]),
  ]);

  // 3) Crawler Health Panel
  const ds = state.dataset;
  const feeds = ds?.feeds || [];
  const okCount = feeds.filter((f) => f.status === 'ok' || f.status === 'skipped_tier').length;
  const mm = String(Math.floor(state.secondsUntilRefresh / 60)).padStart(2, '0');
  const ss = String(state.secondsUntilRefresh % 60).padStart(2, '0');

  const feedRows = el('ul', { class: 'feed-status-list' });
  for (const f of feeds) {
    const dotCls =
      f.status === 'ok'
        ? 'dot-ok'
        : f.status === 'error'
          ? 'dot-error'
          : f.status === 'skipped_tier'
            ? 'dot-skipped'
            : 'dot-scheduled';
    const label =
      f.status === 'ok'
        ? `${f.fetched} ${tr(lang, 'feed_ok')}`
        : f.status === 'error'
          ? tr(lang, 'feed_error')
          : f.status === 'skipped_tier'
            ? tr(lang, 'feed_skipped')
            : tr(lang, 'feed_scheduled');
    feedRows.appendChild(
      el('li', {}, [
        el('div', { class: 'feed-name-wrap' }, [
          el('span', { class: `status-dot ${dotCls}`, 'aria-hidden': 'true' }),
          el('span', { text: f.name, title: f.media_name || f.name }),
        ]),
        el('span', { class: 'mono', style: 'font-size:10.5px;color:var(--muted)', text: label }),
      ]),
    );
  }

  const crawlerPanel = el('section', { class: 'panel panel-crawler', 'aria-label': tr(lang, 'crawler_title') }, [
    el('div', { class: 'panel-header' }, [
      el('h2', { class: 'panel-title', text: tr(lang, 'crawler_title') }),
      el('span', { class: 'panel-badge', id: 'countdown-badge', text: `${mm}:${ss}` }),
    ]),
    el('div', { class: 'panel-body' }, [
      el('div', { class: 'crawler-meta' }, [
        el('div', { class: 'stat-tile' }, [
          el('div', { class: 'stat-label', text: tr(lang, 'indexed') }),
          el('div', { class: 'stat-value', text: String(ds?.total ?? 0) }),
        ]),
        el('div', { class: 'stat-tile' }, [
          el('div', { class: 'stat-label', text: tr(lang, 'feeds_ok') }),
          el('div', { class: 'stat-value', text: `${okCount}/${feeds.length}` }),
        ]),
      ]),
      el('div', {
        class: 'mono',
        style: 'font-size:10.5px;color:var(--muted);margin-bottom:8px;',
        text: `${tr(lang, 'last_crawl')}: ${formatUtc(ds?.last_crawl_at)}`,
      }),
      el('button', {
        type: 'button',
        class: 'icon-btn',
        style: 'width:100%;justify-content:center;',
        disabled: state.loading,
        text: state.loading ? tr(lang, 'refreshing') : tr(lang, 'refresh_now'),
        onclick: cb.onRefresh,
      }),
      feedRows,
    ]),
  ]);

  return el('aside', { class: 'rail-right' }, [radarPanel, sentimentPanel, crawlerPanel]);
}
