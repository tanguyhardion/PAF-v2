/*
 * Feed page (templates/index.html): Feed / Digest tabs and the digest's table of contents.
 * The filter dropdowns are plain <select>s handled by controls.js; a change submits the filter form via htmx.
 */
(function () {
  'use strict';

  // Feed / Digest tabs (called from the tab buttons)
  window.switchTab = function (tab) {
    const feedContent = document.getElementById('feed-tab-content');
    const digestContent = document.getElementById('digest-tab-content');
    const feedBtn = document.getElementById('tab-feed-btn');
    const digestBtn = document.getElementById('tab-digest-btn');
    const isFeed = tab === 'feed';
    // Only the tab bar slides; the content swaps outside the transition so it isn't delayed
    feedContent.classList.toggle('hidden', !isFeed);
    digestContent.classList.toggle('hidden', isFeed);
    window.movePillThumb(isFeed ? feedBtn : digestBtn, () => {
      feedBtn.setAttribute('aria-selected', String(isFeed));
      digestBtn.setAttribute('aria-selected', String(!isFeed));
    });
  };

  // Highlight the digest picked in the history list (called from each history button)
  window.markDigest = function (el) {
    document.querySelectorAll('.digest-link').forEach((b) => b.setAttribute('aria-current', String(b === el)));
  };

  // Table of contents: built from the open digest's headings, with scroll-spy
  let tocObserver = null;

  function buildToc() {
    const toc = document.getElementById('digest-toc');
    const prose = document.querySelector('#digest-viewer .digest-prose');
    if (tocObserver) { tocObserver.disconnect(); tocObserver = null; }
    if (!toc) return;
    const heads = prose ? Array.from(prose.querySelectorAll('h2, h3')) : [];
    if (!heads.length) { toc.innerHTML = ''; return; }

    const list = document.createElement('div');
    list.className = 'space-y-0.5';
    const title = document.createElement('h3');
    title.className = 'text-[13px] font-medium text-fg-3 mb-2 px-3';
    title.textContent = 'On this page';
    const links = new Map();

    heads.forEach((h, i) => {
      h.id = h.id || 'digest-h-' + i;
      h.style.scrollMarginTop = '6rem';
      const a = document.createElement('a');
      a.href = '#' + h.id;
      a.textContent = h.textContent.trim();
      const isGroup = h.tagName === 'H2';
      a.className = isGroup
        ? 'block px-3 pt-3 pb-1 text-[11px] font-semibold uppercase tracking-wide text-fg-4 hover:text-fg transition-colors'
        : 'toc-link block pl-5 pr-3 py-1.5 rounded-lg text-[13px] leading-snug text-fg-3 hover:text-fg hover:bg-ink/[0.04] transition-colors line-clamp-2';
      a.addEventListener('click', (e) => {
        e.preventDefault();
        h.scrollIntoView({ behavior: 'smooth', block: 'start' });
      });
      list.appendChild(a);
      if (!isGroup) links.set(h, a);
    });
    toc.replaceChildren(title, list);

    const setActive = (h) => {
      links.forEach((a, el) => {
        const on = el === h;
        a.classList.toggle('text-fg', on);
        a.classList.toggle('bg-surface', on);
        a.classList.toggle('text-fg-3', !on);
      });
    };
    const visible = new Set();
    tocObserver = new IntersectionObserver((entries) => {
      entries.forEach((en) => (en.isIntersecting ? visible.add(en.target) : visible.delete(en.target)));
      const first = Array.from(links.keys()).find((h) => visible.has(h));
      if (first) setActive(first);
    }, { rootMargin: '-90px 0px -60% 0px' });
    links.forEach((_, h) => tocObserver.observe(h));
    setActive(Array.from(links.keys())[0]);
  }

  buildToc();
  document.body.addEventListener('htmx:afterSwap', (e) => {
    if (e.detail.target && e.detail.target.id === 'digest-viewer') buildToc();
  });
})();
