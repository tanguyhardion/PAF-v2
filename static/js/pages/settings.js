/*
 * Settings page (templates/settings.html): live weight percentages and total, and adding / removing rows
 * in the RSS and search query tables. New rows are cloned from <template id="…-row-template">, rendered by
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

  updateWeights(); // the total shown on load reflects the saved weights
})();
