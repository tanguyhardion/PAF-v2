/*
 * App-wide behavior, loaded on every page (templates/base.html):
 * sliding pill thumbs, the light/dark toggle, the modal, copy buttons, confirmations, icon rendering after htmx swaps, and the Run now button refresh.
 * Page-specific scripts live in static/js/pages/; form controls in static/js/controls.js.
 * (The theme is applied before first paint by static/js/theme.js, loaded in base.html's <head>.)
 * No inline scripts or on* attributes anywhere: the Content Security Policy blocks them (aidwatch/security.py).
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

  // Same-page switch: move the thumb into `pill` and slide it there. This is a plain Web Animation
  // (not a View Transition, which blocks clicks while it runs), so tabs can be switched back and forth instantly.
  window.movePillThumb = function (pill, update) {
    const thumb = pill.closest('[data-pills]').querySelector('.pill-thumb');
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const animate = thumb && !reduced && thumb.parentElement !== pill;
    const from = animate ? thumb.getBoundingClientRect() : null;
    if (thumb) pill.prepend(thumb);
    if (update) update();
    if (!animate) return;
    thumb.getAnimations().forEach((a) => a.cancel());
    const to = thumb.getBoundingClientRect();
    thumb.animate([
      { transformOrigin: 'top left', transform: `translate(${from.left - to.left}px, ${from.top - to.top}px) scale(${from.width / to.width}, ${from.height / to.height})` },
      { transformOrigin: 'top left', transform: 'none' },
    ], { duration: 350, easing: 'cubic-bezier(0.22, 1, 0.36, 1)' });
  };

  /* ── Theme: an explicit choice is remembered; otherwise follow the device, live ── */

  document.addEventListener('click', (e) => {
    if (!(e.target instanceof Element) || !e.target.closest('#theme-toggle')) return;
    const dark = !document.documentElement.classList.contains('dark');
    document.documentElement.classList.toggle('dark', dark);
    try { localStorage.setItem('theme', dark ? 'dark' : 'light'); } catch (err) { /* private mode */ }
  });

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

  /* ── Modal (partials/item_modal.html): closed by its X button, a click on the backdrop, or Escape ── */

  function closeModal() {
    const box = document.getElementById('modal-container');
    if (box) box.innerHTML = '';
  }
  document.addEventListener('click', (e) => {
    if (!(e.target instanceof Element)) return;
    if (e.target.closest('[data-close-modal]') || e.target.matches('[data-modal-backdrop]')) closeModal();
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && document.querySelector('#modal-container [data-modal-backdrop]')) closeModal();
  });

  /* ── Copy buttons (macros/share.html): copy data-copy, or the text of the element named by data-copy-from ── */

  function copyText(text) {
    // Some browsers refuse the clipboard API (embedded views, locked-down settings): the older way may still work
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text).catch(() => copyOldWay(text));
    // Plain http (e.g. on the office network): the older way still works there
    return copyOldWay(text);
  }

  function copyOldWay(text) {
    const before = document.activeElement;
    const area = document.createElement('textarea');
    area.value = text;
    area.setAttribute('readonly', '');
    area.style.position = 'fixed';
    area.style.opacity = '0';
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand('copy');
    area.remove();
    // Selecting the text took the focus: give it back to the button
    if (before instanceof HTMLElement) before.focus({ preventScroll: true });
    return ok ? Promise.resolve() : Promise.reject(new Error('copy refused'));
  }

  document.addEventListener('click', (e) => {
    const btn = e.target instanceof Element && e.target.closest('[data-copy], [data-copy-from]');
    if (!btn) return;
    e.preventDefault();
    const from = btn.dataset.copyFrom && document.querySelector(btn.dataset.copyFrom);
    const text = from ? (from.value !== undefined ? from.value : from.textContent) : btn.dataset.copy;
    const label = btn.querySelector('span');
    copyText((text || '').trim()).then(() => {
      btn.setAttribute('data-copied', '');
      if (label) label.textContent = 'Copied';
    }, () => {
      if (label) label.textContent = 'Copy failed';
    }).finally(() => {
      clearTimeout(btn._copyTimer);
      btn._copyTimer = setTimeout(() => {
        btn.removeAttribute('data-copied');
        if (label) label.textContent = btn.dataset.copyLabel || 'Copy';
      }, 1600);
    });
  });

  /* ── Busy buttons: a submit button with data-busy-label shows it, disabled, while a slow post (AI writing) runs ── */

  document.addEventListener('submit', (e) => {
    const btn = e.submitter;
    if (!btn || !btn.dataset.busyLabel || e.defaultPrevented) return;
    const label = btn.querySelector('span');
    if (label) label.textContent = btn.dataset.busyLabel;
    // After the browser has read the button's formaction
    setTimeout(() => { btn.disabled = true; }, 0);
  });
  // Coming back with the Back button shows the page as it was left: re-enable the button
  window.addEventListener('pageshow', () => {
    document.querySelectorAll('[data-busy-label][disabled]').forEach((btn) => { btn.disabled = false; });
  });

  /* ── Confirmation: a button with data-confirm asks before it submits ── */

  document.addEventListener('click', (e) => {
    const btn = e.target.closest('button[data-confirm]');
    if (btn && !window.confirm(btn.dataset.confirm)) e.preventDefault();
  }, true);

  /* ── Cards with their own buttons: a click on [data-card-votes] (the Useful / Not useful buttons on a feed card) votes
     without opening the card. Cancelled here rather than with an hx-trigger filter, which needs eval. ── */

  document.body.addEventListener('htmx:confirm', (e) => {
    const from = e.detail.triggeringEvent && e.detail.triggeringEvent.target;
    if (e.detail.elt.matches('[data-card]') && from instanceof Element && from.closest('[data-card-votes]')) {
      e.preventDefault();
    }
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
  /* ── Anchored popovers ([popover][data-anchor="#id"]: the run menu, the tool switcher): opened just under the
     element, right edges aligned, or left edges with data-anchor-align="start" ── */

  document.addEventListener('beforetoggle', (e) => {
    const pop = e.target;
    if (e.newState !== 'open' || !(pop instanceof HTMLElement) || !pop.dataset.anchor) return;
    const anchor = document.querySelector(pop.dataset.anchor);
    if (!anchor) return;
    const box = anchor.getBoundingClientRect();
    pop.style.top = `${Math.round(box.bottom + 8)}px`;
    if (pop.dataset.anchorAlign === 'start') {
      pop.style.left = `${Math.max(12, Math.round(box.left))}px`;
    } else {
      pop.style.right = `${Math.max(12, Math.round(window.innerWidth - box.right))}px`;
    }
  }, true);

  window.addEventListener('pageshow', (e) => { if (e.persisted) refreshRunStatus(); });
  document.addEventListener('visibilitychange', () => {
    if (document.visibilityState === 'visible') refreshRunStatus();
  });

  namePills();
  renderIcons();
})();
