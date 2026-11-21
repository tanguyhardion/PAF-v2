/*
 * Static site only (aidwatch/static_site.py, e.g. GitHub Pages): there is no server behind the pages.
 * - A signal card opens the signal's own page instead of the detail view.
 * - The feed's filters (search, date, theme, industry, score, sort) work on the cards already in the page, and
 *   stay in the address like on the real app. "Latest day" and "Last 7 days" count from the newest signal,
 *   as the data is a snapshot.
 * Loaded before controls.js upgrades the dropdowns, so the values read from the address show in them.
 */
(function () {
  'use strict';

  // Cards: open the signal page
  document.addEventListener('click', (e) => {
    const card = e.target.closest('[data-card][data-href]');
    if (card && !e.target.closest('a, button')) window.location.href = card.dataset.href;
  });

  const form = document.getElementById('filter-form');
  if (!form) return;
  const DEFAULTS = { query: '', period: 'latest', theme: 'all', industry: 'all', min_score: '0', sort: 'score' };
  const cards = Array.from(document.querySelectorAll('[data-card]'));
  const list = cards.length ? cards[0].parentElement : null;
  const label = document.querySelector('[data-count-label]');
  const empty = document.getElementById('static-empty');
  const latest = cards.map((c) => c.dataset.day).sort().pop() || '';

  // Values from the address go into the form (falling back to the defaults)
  const params = new URLSearchParams(window.location.search);
  Object.keys(DEFAULTS).forEach((name) => {
    const field = form.elements[name];
    if (field) field.value = params.get(name) || DEFAULTS[name];
    if (field && field.tagName === 'SELECT' && field.selectedIndex < 0) field.value = DEFAULTS[name];
  });

  function daysBefore(day, n) {
    const d = new Date(day + 'T00:00:00Z');
    d.setUTCDate(d.getUTCDate() - n);
    return d.toISOString().slice(0, 10);
  }

  function apply() {
    const v = {};
    Object.keys(DEFAULTS).forEach((name) => {
      const field = form.elements[name];
      v[name] = field ? String(field.value || '').trim() : DEFAULTS[name];
    });
    const words = v.query.toLowerCase().split(/\s+/).filter(Boolean);
    const from = v.period === 'latest' ? latest : v.period === '7d' ? daysBefore(latest, 6) : '';
    let shown = 0;
    cards.forEach((c) => {
      const d = c.dataset;
      const ok = (!from || d.day >= from)
        && (v.theme === 'all' || d.theme === v.theme)
        && (v.industry === 'all' || d.industry === v.industry)
        && Number(d.score) >= Number(v.min_score || 0)
        && words.every((w) => d.text.includes(w));
      c.hidden = !ok;
      if (ok) shown += 1;
    });
    // Sort: best score, or by publication date (undated last)
    const key = (c) => (v.sort === 'score' ? Number(c.dataset.score) : c.dataset.published || '');
    const sorted = cards.slice().sort((a, b) => {
      if (v.sort === 'score') return key(b) - key(a);
      const ka = key(a), kb = key(b);
      if (!ka || !kb) return (!ka) - (!kb);
      return v.sort === 'oldest' ? ka.localeCompare(kb) : kb.localeCompare(ka);
    });
    if (list) sorted.forEach((c) => list.appendChild(c));
    if (label) label.innerHTML = '<span class="font-mono font-medium text-fg-2">' + shown + '</span> signal' + (shown === 1 ? '' : 's');
    if (empty) empty.hidden = shown > 0;
    // Keep the filters in the address, leaving out the defaults
    const qs = new URLSearchParams();
    Object.keys(DEFAULTS).forEach((name) => { if (v[name] && v[name] !== DEFAULTS[name]) qs.set(name, v[name]); });
    const url = window.location.pathname + (qs.toString() ? '?' + qs : '');
    window.history.replaceState(null, '', url);
  }

  form.addEventListener('change', apply);
  form.addEventListener('input', apply);
  form.addEventListener('submit', (e) => { e.preventDefault(); apply(); });
  // Day headings only make sense on the server's date-sorted pages
  document.querySelectorAll('#items-container [data-lucide="calendar"]').forEach((i) => i.parentElement.remove());
  apply();
})();
