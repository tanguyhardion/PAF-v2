/*
 * Newsletter editor (templates/newsletter_edit.html): reorder, remove and re-add signal blocks, keep the
 * counters current, search the period's signals, and warn before leaving with unsaved changes.
 * Signals added by hand (data-pick="manual") are limited to #nl-added's data-max; the server enforces it too.
 * List styling is in static/css/pages.css.
 */
(function () {
  const included = document.getElementById('nl-included');
  const available = document.getElementById('nl-available');
  const form = document.getElementById('nl-form');
  const addedCount = document.getElementById('nl-added');
  const search = document.getElementById('nl-search');
  const maxAdded = addedCount ? Number(addedCount.dataset.max) : Infinity;
  let dirty = false;

  const added = () => included.querySelectorAll('.nl-item[data-pick="manual"]').length;

  function refresh() {
    document.getElementById('nl-count').textContent = included.children.length;
    document.getElementById('nl-empty').classList.toggle('hidden', included.children.length > 0);
    if (addedCount) addedCount.textContent = added();
    if (!available) return;
    document.getElementById('nl-available-count').textContent = available.children.length;
    // A removed top pick can always come back; another signal only while there is room
    const full = added() >= maxAdded;
    available.querySelectorAll('.nl-item').forEach((item) => {
      item.querySelector('[data-act="add"]').disabled = full && item.dataset.pick === 'manual';
    });
    document.getElementById('nl-full').classList.toggle('hidden', !full);
  }
  function filter() {
    const words = (search.value || '').toLowerCase().split(/\s+/).filter(Boolean);
    available.querySelectorAll('.nl-item').forEach((item) => {
      item.hidden = !words.every((w) => item.dataset.text.includes(w));
    });
  }
  function markDirty() {
    dirty = true;
    const note = document.getElementById('nl-dirty');
    if (note) note.textContent = 'Unsaved changes.';
  }

  document.addEventListener('click', (e) => {
    const btn = e.target.closest('[data-act]');
    const item = btn && btn.closest('.nl-item');
    if (!item) return;
    const act = btn.dataset.act;
    if (act === 'up' && item.previousElementSibling) included.insertBefore(item, item.previousElementSibling);
    else if (act === 'down' && item.nextElementSibling) included.insertBefore(item.nextElementSibling, item);
    else if (act === 'remove' && available) available.prepend(item);
    else if (act === 'add') {
      if (item.dataset.pick === 'manual' && added() >= maxAdded) return;
      item.hidden = false;
      included.append(item);
    } else return;
    markDirty();
    refresh();
  });
  form.addEventListener('input', markDirty);
  if (search && available) search.addEventListener('input', filter);
  refresh();
  form.addEventListener('submit', () => { dirty = false; });
  window.addEventListener('beforeunload', (e) => { if (dirty) e.preventDefault(); });
})();
