/* The wire is fully server-rendered. JavaScript only adds small conveniences. */
(() => {
  'use strict';
  const languages = ['zh-Hant', 'en'];
  const storageKey = 'newswire_lang';
  const current = new URL(window.location.href);
  const rememberLanguage = (language) => {
    if (!languages.includes(language)) return;
    try { window.localStorage.setItem(storageKey, language); } catch (_) { /* Storage may be blocked in previews. */ }
    try {
      const existing = document.cookie.split(';').some((part) => part.trim() === `${storageKey}=${language}`);
      if (!existing) {
        const policy = window.location.protocol === 'https:' ? '; SameSite=None; Secure' : '; SameSite=Lax';
        document.cookie = `${storageKey}=${language}; Path=/; Max-Age=31536000${policy}`;
      }
    } catch (_) { /* Explicit language links remain functional without cookies. */ }
  };
  if (current.searchParams.has('lang')) {
    // Invalid explicit input must reset to the SSR default, never to storage.
    if (languages.includes(current.searchParams.get('lang'))) rememberLanguage(current.searchParams.get('lang'));
  } else {
    let saved = null;
    try { saved = window.localStorage.getItem(storageKey); } catch (_) { /* Optional enhancement only. */ }
    try {
      const cookie = document.cookie.split(';').map((part) => part.trim()).find((part) => part.startsWith(`${storageKey}=`));
      const preference = cookie ? cookie.slice(storageKey.length + 1) : null;
      if (languages.includes(preference)) saved = preference;
    } catch (_) { /* Storage can restore a choice when preview cookies are blocked. */ }
    if (languages.includes(saved)) {
      rememberLanguage(saved);
      if (saved !== document.documentElement.lang) {
        current.searchParams.set('lang', saved);
        window.location.replace(current.pathname + current.search + current.hash);
        return;
      }
    }
  }
  document.querySelectorAll('[data-language]').forEach((link) => {
    link.addEventListener('click', () => rememberLanguage(link.dataset.language));
  });

  const search = document.getElementById('include-keywords');
  if (search) {
    const hint = document.querySelector('.search-hint');
    if (hint) hint.hidden = false;
    document.addEventListener('keydown', (event) => {
      const target = event.target;
      const editing = target instanceof Element && (target.matches('input, textarea, select') || target.isContentEditable);
      if (event.key === '/' && !editing && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        search.focus();
      }
    });
  }

  const copyButton = document.getElementById('copy-link');
  if (!copyButton) return;
  const status = document.getElementById('share-status');
  const fallback = document.getElementById('share-fallback');
  const field = document.getElementById('share-url');
  if (!status || !fallback || !field) return;
  copyButton.hidden = false;
  copyButton.addEventListener('click', async () => {
    const share = new URL(window.location.href);
    share.hash = '';
    share.searchParams.set('lang', document.documentElement.lang);
    const url = share.href;
    field.value = url;
    status.textContent = '';
    fallback.hidden = true;
    copyButton.disabled = true;
    let copied = false;
    try {
      if (navigator.clipboard && window.isSecureContext) {
        await navigator.clipboard.writeText(url);
        copied = true;
      }
    } catch (_) {
      // Denied clipboard access (including embedded previews) is not fatal.
    }
    if (!copied) {
      fallback.hidden = false;
      field.focus();
      field.select();
      try {
        copied = typeof document.execCommand === 'function' && document.execCommand('copy');
      } catch (_) {
        copied = false;
      }
    }
    copyButton.disabled = false;
    if (copied) {
      fallback.hidden = true;
      status.textContent = copyButton.dataset.success;
      copyButton.focus();
    } else {
      status.textContent = copyButton.dataset.failure;
    }
  });
})();
