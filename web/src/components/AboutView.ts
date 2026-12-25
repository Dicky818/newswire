import { ABOUT_SECTIONS, tr } from '../data/i18n';
import { REPO_URL, type Lang } from '../data/types';
import { el } from '../utils/dom';

export function renderAboutView(lang: Lang, onBack: () => void): HTMLElement {
  const sections = ABOUT_SECTIONS[lang] || ABOUT_SECTIONS['zh-Hant'];
  return el('section', { class: 'page-container' }, [
    el('div', { class: 'page-header' }, [
      el('button', { type: 'button', class: 'link-btn', text: tr(lang, 'back_feed'), onclick: onBack }),
      el('h1', { text: tr(lang, 'about_title') }),
      el('p', { text: tr(lang, 'about_lede') }),
    ]),
    el(
      'div',
      { class: 'release-list' },
      sections.map(([num, heading, body]) =>
        el('div', { class: 'release-card' }, [
          el('div', { class: 'release-meta' }, [el('span', { class: 'mono', style: 'color:var(--jade)', text: num })]),
          el('h2', { text: heading }),
          el('p', { style: 'margin:0;color:var(--text-soft);line-height:1.75;', text: body }),
        ]),
      ),
    ),
    el('div', { style: 'display:flex;gap:10px;flex-wrap:wrap;' }, [
      el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'back_feed'), onclick: onBack }),
      el('a', {
        class: 'icon-btn',
        href: REPO_URL,
        target: '_blank',
        rel: 'noopener noreferrer',
        text: 'GitHub ↗',
      }),
    ]),
  ]);
}
