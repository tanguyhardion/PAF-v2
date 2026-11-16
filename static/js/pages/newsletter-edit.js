/*
 * Newsletter editor (templates/newsletter_edit.html): reorder, remove and re-add signal blocks, keep the
 * counters current, and warn before leaving with unsaved changes. List styling is in static/css/pages.css.
 */
(function () {
  const included = document.getElementById('nl-included');
  const available = document.getElementById('nl-available');
  const form = document.getElementById('nl-form');
  let dirty = false;

  function refresh() {
    document.getElementById('nl-count').textContent = included.children.length;
    document.getElementById('nl-empty').classList.toggle('hidden', included.children.length > 0);
    if (available) document.getElementById('nl-available-count').textContent = available.children.length;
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
    else if (act === 'add') included.append(item);
    else return;
    markDirty();
    refresh();
  });
  form.addEventListener('input', markDirty);
  form.addEventListener('submit', () => { dirty = false; });
  window.addEventListener('beforeunload', (e) => { if (dirty) e.preventDefault(); });
})();
