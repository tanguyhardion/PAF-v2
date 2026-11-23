/*
 * Header navigation (macros/nav.html): when the icon + text pills no longer fit next to the logo and the
 * actions, the bar gets .is-collapsed. The pills hide and the burger opens the side menu (#nav-drawer).
 * Loaded right after the header, before first paint, so a narrow window never shows overflowing pills.
 * Phones (below 640px) use the bottom bar instead; the pills and the burger are hidden there by CSS.
 */
(function () {
  'use strict';
  const bar = document.querySelector('[data-nav]');
  const nav = bar && bar.querySelector('[data-nav-inline]');
  if (!nav) return;
  const slot = nav.parentElement;
  const burger = bar.querySelector('.nav-burger');
  const drawer = document.getElementById('nav-drawer');

  function update() {
    const collapsed = bar.classList.contains('is-collapsed');
    // Room the pills would have with the burger gone (it only shows while collapsed)
    let room = slot.clientWidth;
    if (collapsed && burger && burger.offsetWidth) {
      room += burger.offsetWidth + (parseFloat(getComputedStyle(bar).columnGap) || 0);
    }
    // Hidden on phones: offsetWidth is 0, so the bar never collapses there
    bar.classList.toggle('is-collapsed', nav.offsetWidth > room);
    // The side menu has no button any more (wide window, or phone): close it
    if (drawer && (!burger || !burger.offsetWidth) && drawer.matches(':popover-open')) drawer.hidePopover();
  }

  update();
  if (window.ResizeObserver) {
    // The pills change width too, when the icons render and the fonts load
    const ro = new ResizeObserver(update);
    ro.observe(bar);
    ro.observe(nav);
  } else {
    window.addEventListener('resize', update);
  }

  // Bottom bar: while the "More" list is open, the highlight moves to its button, then back to the current page
  // (The bar comes after this script in the page, so this waits for it)
  document.addEventListener('DOMContentLoaded', () => {
    const more = document.getElementById('nav-more');
    const bottom = document.querySelector('.bottom-nav');
    if (!more || !bottom) return;
    const moreButton = bottom.querySelector('[popovertarget="nav-more"]');
    const thumb = bottom.querySelector('.pill-thumb');
    const home = thumb && thumb.parentElement;
    const move = (pill) => (window.movePillThumb ? window.movePillThumb(pill) : pill.prepend(thumb));
    more.addEventListener('toggle', (e) => {
      const open = e.newState === 'open';
      bottom.classList.toggle('is-more-open', open);
      moreButton.setAttribute('aria-expanded', String(open));
      if (thumb && home !== moreButton) move(open ? moreButton : home);
    });
  });

  // Following a link in a popover menu closes it, so it is not open on return via the back button
  document.addEventListener('click', (e) => {
    const link = e.target instanceof Element && e.target.closest('[popover] a[href]');
    if (link) link.closest('[popover]').hidePopover();
  });
})();
