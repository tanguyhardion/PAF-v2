/*
 * Pages with a cited text and its numbered sources (overview.html, brief.html, partials/cited_sources.html):
 * hovering a citation in the article highlights its source in the list.
 */
(function () {
  'use strict';

  document.addEventListener('mouseover', (e) => {
    const cite = e.target instanceof Element && e.target.closest('article a.cite');
    document.querySelectorAll('.source-hit').forEach((el) => el.classList.remove('source-hit'));
    if (!cite) return;
    const source = document.getElementById('source-' + cite.dataset.n);
    if (source) {
      source.classList.add('source-hit');
      source.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  });
})();
