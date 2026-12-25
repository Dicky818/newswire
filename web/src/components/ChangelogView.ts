import { tr } from '../data/i18n';
import { RELEASES } from '../data/releases';
import { REPO_URL, type Lang } from '../data/types';
import { el } from '../utils/dom';

export function renderChangelogView(lang: Lang, onBack: () => void): HTMLElement {
  const list = el(
    'ol',
    { class: 'release-list' },
    RELEASES.map((rel) =>
      el('li', { class: 'release-card' }, [
        el('div', { class: 'release-meta' }, [
          el('span', { class: 'version-badge', text: rel.version }),
          el('time', { datetime: rel.date, text: rel.date }),
        ]),
        el('h2', { text: rel.title[lang] || rel.title['zh-Hant'] }),
        el(
          'ul',
          {},
          (rel.highlights[lang] || rel.highlights['zh-Hant']).map((pt) => el('li', { text: pt })),
        ),
        rel.commits.length
          ? el(
              'div',
              { class: 'commit-chips' },
              rel.commits.map((sha) =>
                el('a', {
                  class: 'commit-chip',
                  href: `${REPO_URL}/commit/${sha}`,
                  target: '_blank',
                  rel: 'noopener noreferrer',
                  text: `${sha} ↗`,
                }),
              ),
            )
          : null,
      ]),
    ),
  );

  return el('section', { class: 'page-container' }, [
    el('div', { class: 'page-header' }, [
      el('button', { type: 'button', class: 'link-btn', text: tr(lang, 'back_feed'), onclick: onBack }),
      el('h1', { text: tr(lang, 'changelog_title') }),
      el('p', { text: tr(lang, 'changelog_lede') }),
    ]),
    list,
    el('div', { style: 'display:flex;gap:10px;flex-wrap:wrap;' }, [
      el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'back_feed'), onclick: onBack }),
      el('a', {
        class: 'icon-btn',
        href: `${REPO_URL}/commits/main`,
        target: '_blank',
        rel: 'noopener noreferrer',
        text: tr(lang, 'commits_cta'),
      }),
    ]),
  ]);
}
