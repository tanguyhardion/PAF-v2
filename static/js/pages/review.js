/*
 * Review page (templates/review.html): keyboard shortcuts.
 * J / K next and previous card, A approve, R reasons menu (1-9 picks one), U back to pending, O open the source,
 * Esc close the menu, ? show the list. An approval or a rejection moves on to the next card.
 * The buttons themselves are htmx (partials/review_actions.html); this only clicks them.
 */
(function () {
  'use strict';

  const cards = () => Array.from(document.querySelectorAll('[data-review-card]'));
  let current = null;

  function select(card) {
    if (!card) return;
    if (current) current.classList.remove('is-current');
    current = card;
    card.classList.add('is-current');
    card.focus({ preventScroll: true });
    card.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
  }
  function move(step) {
    const list = cards();
    if (!list.length) return;
    const i = list.indexOf(current);
    select(list[Math.min(list.length - 1, Math.max(0, i < 0 ? 0 : i + step))]);
  }
  const openMenu = () => document.querySelector('[data-reject-menu][open]');
  function closeMenus() {
    document.querySelectorAll('[data-reject-menu][open]').forEach((d) => d.removeAttribute('open'));
  }
  function act(selector) {
    const btn = current && current.querySelector(selector);
    if (!btn) return false;
    btn.click();
    return true;
  }

  // Clicking a card makes it the current one
  document.addEventListener('click', (e) => {
    const card = e.target.closest('[data-review-card]');
    if (card && card !== current) {
      if (current) current.classList.remove('is-current');
      current = card;
      card.classList.add('is-current');
    }
    // A click outside an open reasons menu closes it
    if (!e.target.closest('[data-reject-menu]')) closeMenus();
  });

  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (e.target.closest('input, textarea, select, [contenteditable="true"]')) return;
    const key = e.key;
    const menu = openMenu();

    if (menu) {
      if (key === 'Escape') { closeMenus(); e.preventDefault(); return; }
      if (/^[1-9]$/.test(key)) {
        const choice = menu.querySelectorAll('[data-reason]')[Number(key) - 1];
        if (choice) { choice.click(); closeMenus(); move(1); }
        e.preventDefault();
        return;
      }
    }
    switch (key.toLowerCase()) {
      case 'j': move(1); break;
      case 'k': move(-1); break;
      case 'a': if (!current) select(cards()[0]); if (act('[data-review="approved"]')) move(1); break;
      case 'u': act('[data-review="pending"]'); break;
      case 'r': {
        if (!current) select(cards()[0]);
        const details = current && current.querySelector('[data-reject-menu]');
        if (!details) return;
        closeMenus();
        details.setAttribute('open', '');
        break;
      }
      case 'o': {
        const url = current && current.dataset.sourceUrl;
        if (url) window.open(url, '_blank', 'noopener');
        break;
      }
      case '?': {
        const help = document.getElementById('review-keys');
        if (help) help.open = !help.open;
        break;
      }
      default: return;
    }
    e.preventDefault();
  });
})();
