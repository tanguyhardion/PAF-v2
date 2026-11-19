/*
 * Settings page (templates/settings.html): live weight percentages and total, and adding / removing rows
 * in the source and search query tables. New rows are cloned from <template id="…-row-template">, rendered by
 * the same Jinja macro as the saved rows; controls.js upgrades their dropdowns and number fields.
 */
(function () {
  'use strict';

  const WEIGHTS = ['relevance', 'tier', 'recency'];
  const TOTAL_OK = ['bg-emerald-500/10', 'text-emerald-400'];
  const TOTAL_OFF = ['bg-amber-500/10', 'text-amber-400'];

  function updateWeights() {
    let sum = 0;
    WEIGHTS.forEach((name) => {
      const value = parseFloat(document.getElementById('weight_' + name).value) || 0;
      document.getElementById('label-' + name).textContent = Math.round(value * 100) + '%';
      sum += value;
    });
    const total = document.getElementById('weights-total');
    const pct = Math.round(sum * 100);
    total.textContent = 'Total: ' + pct + '%';
    total.classList.remove(...TOTAL_OK, ...TOTAL_OFF);
    total.classList.add(...(pct === 100 ? TOTAL_OK : TOTAL_OFF));
  }

  function addRow(kind) {
    const template = document.getElementById(kind + '-row-template');
    const tbody = document.getElementById(kind + '-tbody');
    const row = template.content.firstElementChild.cloneNode(true);
    row.classList.add('animate-fade-in');
    tbody.appendChild(row);
    if (window.htmx) window.htmx.process(row); // its Test button
    if (window.lucide) window.lucide.createIcons();
    const first = row.querySelector('input');
    if (first) first.focus();
  }

  document.addEventListener('input', (e) => {
    if (e.target.matches('[data-weight]')) updateWeights();
  });
  document.addEventListener('click', (e) => {
    const add = e.target.closest('[data-add-row]');
    if (add) { addRow(add.dataset.addRow); return; }
    const remove = e.target.closest('[data-remove-row]');
    if (remove) remove.closest('tr').remove();
  });

  // A source's Test button sits inside the Settings form, so htmx would send every row and the server would test
  // the last one. Send only the clicked row's fields instead.
  document.body.addEventListener('htmx:configRequest', (e) => {
    const button = e.detail.elt;
    if (!button || !button.matches('[data-source-test]')) return;
    const params = { kind: button.dataset.sourceTest };
    button.closest('tr').querySelectorAll('input[name], select[name]').forEach((field) => {
      params[field.name] = field.value;
    });
    e.detail.parameters = params;
  });

  updateWeights(); // the total shown on load reflects the saved weights
})();
