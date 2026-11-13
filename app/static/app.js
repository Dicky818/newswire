/* The wire is fully server-rendered. JavaScript only adds small conveniences. */
(() => {
  'use strict';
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
  copyButton.hidden = false;
  copyButton.addEventListener('click', async () => {
    const url = new URL(window.location.pathname, window.location.origin).href;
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
      status.textContent = 'Link copied.';
      copyButton.focus();
    } else {
      status.textContent = 'Select and copy the link below.';
    }
  });
})();
