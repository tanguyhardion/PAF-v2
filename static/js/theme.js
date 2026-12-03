/*
 * Theme bootstrap, loaded in base.html's <head> without defer so it runs before first paint (no light flash in
 * dark mode): an explicit choice wins, otherwise the device preference. The toggle itself is in app.js.
 */
(function () {
  'use strict';
  let stored = null;
  try { stored = localStorage.getItem('theme'); } catch (e) { /* private mode */ }
  const dark = stored ? stored === 'dark' : window.matchMedia('(prefers-color-scheme: dark)').matches;
  document.documentElement.classList.toggle('dark', dark);
})();
