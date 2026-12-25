import { tr } from '../data/i18n';
import type { NewsItem } from '../data/types';
import type { AppState } from '../state/store';
import { el } from '../utils/dom';
import { formatUtc, localizedItem, safeHttpUrl } from '../utils/security';

export interface DetailCallbacks {
  onClose: () => void;
  onSelectTag: (tag: string) => void;
  onSelectTicker: (ticker: string) => void;
  onSelectRegion: (region: string) => void;
  onToggleBookmark: (id: number) => void;
}

export function renderDetailDrawer(
  state: AppState,
  item: NewsItem | null,
  cb: DetailCallbacks,
): HTMLElement {
  const lang = state.lang;
  const backdrop = el('div', {
    class: 'drawer-backdrop',
    role: 'dialog',
    'aria-modal': 'true',
    onclick: (ev) => {
      if (ev.target === backdrop) cb.onClose();
    },
  });

  if (state.archiveLoading) {
    backdrop.appendChild(
      el('div', { class: 'detail-drawer' }, [
        el('div', { class: 'drawer-topline' }, [
          el('span', { class: 'mono', text: `#${state.articleId ?? ''}` }),
          el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'close'), onclick: cb.onClose }),
        ]),
        el('div', { class: 'empty-panel' }, [el('h2', { text: tr(lang, 'archive_loading') })]),
      ]),
    );
    return backdrop;
  }

  if (!item) {
    backdrop.appendChild(
      el('div', { class: 'detail-drawer' }, [
        el('div', { class: 'drawer-topline' }, [
          el('span', { class: 'mono', text: '404' }),
          el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'close'), onclick: cb.onClose }),
        ]),
        el('div', { class: 'empty-panel' }, [
          el('h2', { text: tr(lang, 'not_found_title') }),
          el('p', { text: tr(lang, 'not_found_desc') }),
          el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'back_feed'), onclick: cb.onClose }),
        ]),
      ]),
    );
    return backdrop;
  }

  const loc = localizedItem(item, lang);
  const sources =
    item.cluster_sources && item.cluster_sources.length
      ? item.cluster_sources
      : item.related_sources && item.related_sources.length
        ? item.related_sources
        : [{ url: item.url, media_name: item.media_name }];
  const isSaved = state.bookmarks.has(item.id);
  const copyStatus = el('span', { class: 'mono', style: 'font-size:11px;color:var(--jade);' });

  const copyBtn = el('button', {
    type: 'button',
    class: 'icon-btn',
    text: tr(lang, 'copy_link'),
    onclick: async () => {
      try {
        await navigator.clipboard.writeText(window.location.href);
        copyStatus.textContent = tr(lang, 'copied');
      } catch {
        copyStatus.textContent = tr(lang, 'copy_fail');
      }
    },
  });

  const sb = item.score_breakdown;

  const drawer = el('article', { class: 'detail-drawer' }, [
    el('div', { class: 'drawer-topline' }, [
      el('span', { class: 'mono', style: 'color:var(--muted);font-size:11px', text: `DISPATCH #${item.id}` }),
      el('div', { style: 'display:flex;gap:8px;' }, [
        el('button', {
          type: 'button',
          class: 'icon-btn',
          'aria-pressed': String(isSaved),
          text: isSaved ? tr(lang, 'bookmark_saved') : tr(lang, 'bookmark_save'),
          onclick: () => cb.onToggleBookmark(item.id),
        }),
        el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'close'), onclick: cb.onClose }),
      ]),
    ]),
    el('div', { class: 'card-meta' }, [
      el('span', { class: 'desk-pill', text: tr(lang, `category.${item.primary_category}`) }),
      el('span', {
        class: `prio-badge prio-${item.importance_level}`,
        text: `${item.importance_level} ${tr(lang, `priority.${item.importance_level}`)}`,
      }),
      sb ? el('span', { class: 'score-pill', text: tr(lang, 'score_label', { score: sb.total.toFixed(1) }) }) : null,
      loc.isMachine ? el('span', { class: 'machine-badge', text: tr(lang, 'machine_translation') }) : null,
    ]),
    el('h1', { class: 'detail-title', text: loc.title }),
    sb
      ? el('div', { class: 'score-breakdown-box' }, [
          el('span', {}, [tr(lang, 'score_sev'), ' ', el('strong', { text: sb.severity.toFixed(1) })]),
          el('span', {}, [tr(lang, 'score_conv'), ' ', el('strong', { text: sb.convergence.toFixed(1) })]),
          el('span', {}, [tr(lang, 'score_vel'), ' ', el('strong', { text: sb.velocity.toFixed(1) })]),
          el('span', {}, [tr(lang, 'score_rec'), ' ', el('strong', { text: sb.recency.toFixed(2) })]),
        ])
      : null,
    el(
      'ol',
      { class: 'detail-bullets' },
      loc.bullets.map((b) => el('li', { text: b })),
    ),
    item.ai_enrichment
      ? el('section', { class: 'ai-enrichment-box', 'aria-label': tr(lang, 'ai_brief_title') }, [
          el('div', { class: 'ai-enrichment-head' }, [
            el('span', { class: 'ai-enrichment-title', text: tr(lang, 'ai_brief_title') }),
            el('span', {
              class: 'mono ai-enrichment-badge',
              text: `${item.ai_enrichment.provider} · ${item.ai_enrichment.model}`,
            }),
          ]),
          el('p', {
            class: 'ai-enrichment-body',
            text:
              lang === 'en'
                ? item.ai_enrichment.deep_analysis_en
                : item.ai_enrichment.deep_analysis_zh,
          }),
          item.ai_enrichment.key_implications && item.ai_enrichment.key_implications.length
            ? el('div', { class: 'ai-enrichment-impl' }, [
                el('div', { class: 'stat-label', text: tr(lang, 'ai_implications') }),
                el(
                  'ul',
                  {},
                  item.ai_enrichment.key_implications.map((imp) => el('li', { text: imp })),
                ),
              ])
            : null,
          el('div', { class: 'ai-enrichment-disclaimer', text: tr(lang, 'ai_brief_disclaimer') }),
        ])
      : null,
    loc.hasOriginal
      ? el('details', { class: 'original-content' }, [
          el('summary', { text: tr(lang, 'view_original') }),
          el('div', { class: 'original-content-body' }, [
            el('h3', { text: loc.originalTitle }),
            el(
              'ul',
              {},
              loc.originalBullets.map((b) => el('li', { text: b })),
            ),
          ]),
        ])
      : null,
    el('div', { class: 'detail-meta-grid' }, [
      el('div', {}, [
        el('div', { class: 'stat-label', text: tr(lang, 'published') }),
        el('div', { class: 'mono', text: formatUtc(item.published_at) }),
      ]),
      el('div', {}, [
        el('div', { class: 'stat-label', text: tr(lang, 'fetched') }),
        el('div', { class: 'mono', text: formatUtc(item.fetched_at) }),
      ]),
      el('div', {}, [
        el('div', { class: 'stat-label', text: tr(lang, 'regions') }),
        el(
          'div',
          { class: 'tag-row', style: 'margin-top:4px;' },
          (item.regions || []).length
            ? (item.regions || []).map((r) =>
                el('button', {
                  type: 'button',
                  class: 'tag-btn',
                  text: `${r} ${tr(lang, `region.${r}`)}`,
                  onclick: () => cb.onSelectRegion(r),
                }),
              )
            : [el('span', { style: 'color:var(--muted)', text: tr(lang, 'no_data') })],
        ),
      ]),
      el('div', {}, [
        el('div', { class: 'stat-label', text: tr(lang, 'tickers') }),
        el(
          'div',
          { class: 'tag-row', style: 'margin-top:4px;' },
          (item.related_tickers || []).length
            ? (item.related_tickers || []).map((tk) =>
                el('button', {
                  type: 'button',
                  class: 'tag-btn is-ticker',
                  text: tk,
                  onclick: () => cb.onSelectTicker(tk),
                }),
              )
            : [el('span', { style: 'color:var(--muted)', text: tr(lang, 'no_data') })],
        ),
      ]),
    ]),
    (item.entities || []).length
      ? el('div', {}, [
          el('h2', { class: 'detail-section-title', text: tr(lang, 'entities') }),
          el(
            'div',
            { class: 'tag-row' },
            item.entities.map((ent) =>
              el('button', {
                type: 'button',
                class: 'tag-btn',
                text: ent,
                onclick: () => cb.onSelectTag(ent),
              }),
            ),
          ),
        ])
      : null,
    el('div', {}, [
      el('h2', { class: 'detail-section-title', text: tr(lang, 'follow_sources') }),
      el(
        'ul',
        { class: 'source-cards' },
        sources.map((src) => {
          const href = safeHttpUrl(src.url);
          if (!href) return el('li', { text: `${src.media_name || '—'}` });
          return el('li', {}, [
            el('a', { href, target: '_blank', rel: 'noopener noreferrer' }, [
              el('span', {}, [
                el('strong', { text: src.media_name || item.media_name, style: 'color:var(--text)' }),
                el('span', { class: 'source-url', text: src.title || href }),
              ]),
              el('span', { text: '↗', 'aria-hidden': 'true', style: 'color:var(--jade)' }),
            ]),
          ]);
        }),
      ),
    ]),
    el('p', { style: 'font-size:12px;color:var(--muted);margin:0;', text: tr(lang, 'disclaimer') }),
    el('div', { style: 'display:flex;align-items:center;gap:10px;flex-wrap:wrap;' }, [copyBtn, copyStatus]),
  ]);

  backdrop.appendChild(drawer);
  return backdrop;
}
