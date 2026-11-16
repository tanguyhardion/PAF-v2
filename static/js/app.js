/*
 * App-wide behavior, loaded on every page (templates/base.html):
 * sliding pill thumbs, the light/dark toggle, icon rendering after htmx swaps, and the Run now button refresh.
 * Page-specific scripts live in static/js/pages/; form controls in static/js/controls.js.
 * (The theme is applied before first paint by a tiny inline script in base.html's <head>.)
 */
(function () {
  'use strict';

  /* ── Pills: the selected background slides between pills (styles in components.css) ── */

  // Stable view-transition names let the browser slide the thumb from the old pill to the new one
  // across page loads (labels are named too so they paint above it).
  function namePills() {
    document.querySelectorAll('[data-pills]').forEach((group) => {
      const name = group.dataset.pills;
      const thumb = group.querySelector('.pill-thumb');
      if (thumb) {
        thumb.style.viewTransitionName = name + '-thumb';
        thumb.style.viewTransitionClass = 'pill-thumb';
      }
      group.querySelectorAll('.pill-label').forEach((label, i) => {
        label.style.viewTransitionName = name + '-label-' + i;
      });
    });
  }

  // Same-page switch: move the thumb into `pill`, animated where View Transitions are supported
  window.movePillThumb = function (pill, update) {
    const thumb = pill.closest('[data-pills]').querySelector('.pill-thumb');
    const apply = () => { if (thumb) pill.prepend(thumb); if (update) update(); };
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (document.startViewTransition && !reduced && thumb && thumb.parentElement !== pill) {
      document.startViewTransition(apply);
    } else {
      apply();
    }
  };

  /* ── Theme: an explicit choice is remembered; otherwise follow the device, live ── */

  window.toggleTheme = function () {
    const dark = !document.documentElement.classList.contains('dark');
    document.documentElement.classList.toggle('dark', dark);
    try { localStorage.setItem('theme', dark ? 'dark' : 'light'); } catch (e) { /* private mode */ }
  };

  window.matchMedia('(prefers-color-scheme: dark)').addEventListener('change', (e) => {
    let stored = null;
    try { stored = localStorage.getItem('theme'); } catch (err) { /* private mode */ }
    if (!stored) document.documentElement.classList.toggle('dark', e.matches);
  });

  /* ── Forms: a control marked data-autosubmit submits its form when its value changes (filter bars) ── */

  document.addEventListener('change', (e) => {
    const el = e.target;
    if (el instanceof Element && el.matches('[data-autosubmit]') && el.form) el.form.requestSubmit();
  });

  /* ── Icons: render Lucide icons on load and in content swapped in by htmx ── */

  const renderIcons = () => window.lucide && window.lucide.createIcons();
  document.body.addEventListener('htmx:afterSwap', renderIcons);
  document.body.addEventListener('htmx:afterSettle', renderIcons);

  /* ── Run now button: refresh at once when the page comes back from the back/forward cache or the tab
     becomes visible again (it also polls every 2s). Plain listeners rather than hx-trigger filters,
     which need eval and are blocked by the Content Security Policy. ── */

  function refreshRunStatus() {
    const box = document.getElementById('run-button-container');
    if (box && window.htmx) window.htmx.trigger(box, 'run-status-refresh');
  }
  window.addEventListener('pageshow', (e) => { if (e.persisted) refreshRunStatus(); });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') refreshRunStatus();
  });

  namePills();
  renderIcons();
})();
