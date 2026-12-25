import { tr } from '../data/i18n';
import type { Lang } from '../data/types';
import { el } from '../utils/dom';

const KEYS: Array<[string, string]> = [
  ['j', 'sc.j'],
  ['k', 'sc.k'],
  ['o / Enter', 'sc.o'],
  ['s', 'sc.s'],
  ['b', 'sc.b'],
  ['/', 'sc./'],
  ['Esc', 'sc.esc'],
  ['?', 'sc.?'],
];

export function renderShortcutsModal(lang: Lang, onClose: () => void): HTMLElement {
  const backdrop = el('div', {
    class: 'modal-backdrop',
    role: 'dialog',
    'aria-modal': 'true',
    onclick: (ev) => {
      if (ev.target === backdrop) onClose();
    },
  });

  backdrop.appendChild(
    el('div', { class: 'modal-card' }, [
      el('div', { class: 'drawer-topline' }, [
        el('h2', { class: 'panel-title', text: tr(lang, 'shortcuts_title') }),
        el('button', { type: 'button', class: 'icon-btn', text: tr(lang, 'close'), onclick: onClose }),
      ]),
      el(
        'table',
        { class: 'shortcut-table' },
        [
          el(
            'tbody',
            {},
            KEYS.map(([key, labelKey]) =>
              el('tr', {}, [
                el('td', { text: key }),
                el('td', { text: tr(lang, labelKey) }),
              ]),
            ),
          ),
        ],
      ),
    ]),
  );
  return backdrop;
}
