/*
 * Custom form controls (styles in static/css/controls.css).
 *
 * Upgrades every <select>, <input type="number">, <input type="date"> and <input type="time"> on the page,
 * including ones added later (htmx swaps, rows added by scripts), into components that match the app's own
 * dropdowns. The original element stays in the form, hidden, and remains the source of truth: picking a
 * value writes it back and fires the usual `input` / `change` events, so form posts, onchange handlers and
 * htmx triggers keep working unchanged. Range sliders get their filled-track value here too.
 *
 * Add `data-native` to an element to leave it alone.
 */
(function () {
  'use strict';

  const ICON = {
    chevronDown: '<svg class="ctl-chevron" viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z" clip-rule="evenodd"/></svg>',
    up: '<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M14.77 12.79a.75.75 0 01-1.06-.02L10 8.832 6.29 12.77a.75.75 0 11-1.08-1.04l4.25-4.5a.75.75 0 011.08 0l4.25 4.5a.75.75 0 01-.02 1.06z" clip-rule="evenodd"/></svg>',
    down: '<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M5.23 7.21a.75.75 0 011.06.02L10 11.168l3.71-3.938a.75.75 0 111.08 1.04l-4.25 4.5a.75.75 0 01-1.08 0l-4.25-4.5a.75.75 0 01.02-1.06z" clip-rule="evenodd"/></svg>',
    left: '<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M12.79 5.23a.75.75 0 01-.02 1.06L8.832 10l3.938 3.71a.75.75 0 11-1.04 1.08l-4.5-4.25a.75.75 0 010-1.08l4.5-4.25a.75.75 0 011.06.02z" clip-rule="evenodd"/></svg>',
    right: '<svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true"><path fill-rule="evenodd" d="M7.21 14.77a.75.75 0 01.02-1.06L11.168 10 7.23 6.29a.75.75 0 111.04-1.08l4.5 4.25a.75.75 0 010 1.08l-4.5 4.25a.75.75 0 01-1.06-.02z" clip-rule="evenodd"/></svg>',
    check: '<svg class="ctl-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>',
    calendar: '<svg class="ctl-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M8 2v4"/><path d="M16 2v4"/><rect width="18" height="18" x="3" y="4" rx="2"/><path d="M3 10h18"/></svg>',
    clock: '<svg class="ctl-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/></svg>',
  };

  let uid = 0;
  const pad = (n) => String(n).padStart(2, '0');

  function fire(el) {
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  function isDisabled(el) {
    return el.disabled || !!el.closest('fieldset:disabled');
  }

  // Hide the original and put a trigger button in its place. The trigger goes before the original so a
  // wrapping <label> targets it (clicking the label text opens the control).
  function makeTrigger(el, iconHtml) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = (el.className + ' ctl-trigger').trim();
    btn.setAttribute('aria-expanded', 'false');
    const name = el.getAttribute('aria-label');
    if (name) btn.setAttribute('aria-label', name);
    if (el.title) btn.title = el.title;
    btn.innerHTML = '<span class="ctl-value"></span>' + iconHtml;
    btn.disabled = isDisabled(el);
    el.before(btn);
    el.classList.add('ctl-native');
    el.tabIndex = -1;
    el.setAttribute('aria-hidden', 'true');
    el._ctlTrigger = btn;
    return btn;
  }

  /* ── Popover: one open at a time, fixed to the viewport so cards and modals never clip it ── */

  let current = null; // { anchor, el, onClose }

  function openPopover(anchor, el, onClose) {
    closePopover();
    const r = anchor.getBoundingClientRect();
    if (r.top < 0 || r.bottom > window.innerHeight) anchor.scrollIntoView({ block: 'nearest' });
    el.classList.add('ctl-pop');
    document.body.appendChild(el);
    current = { anchor, el, onClose };
    anchor.setAttribute('aria-expanded', 'true');
    place();
  }

  function closePopover(refocus) {
    if (!current) return;
    const { anchor, el, onClose } = current;
    current = null;
    el.remove();
    anchor.setAttribute('aria-expanded', 'false');
    if (onClose) onClose();
    if (refocus && anchor.isConnected) anchor.focus();
  }

  function place() {
    if (!current) return;
    const { anchor, el } = current;
    if (!anchor.isConnected) return closePopover();
    const r = anchor.getBoundingClientRect();
    const gap = 8;
    const vw = document.documentElement.clientWidth;
    const vh = window.innerHeight;
    if (r.bottom < 0 || r.top > vh) return closePopover();
    if (el.dataset.matchWidth) el.style.minWidth = Math.max(r.width, 160) + 'px';
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    let top = r.bottom + gap;
    if (top + h > vh - gap && r.top - gap - h >= gap) top = r.top - gap - h; // not enough room below: open upwards
    let left = r.left;
    if (left + w > vw - gap) left = Math.max(gap, r.right - w);
    el.style.top = Math.max(gap, top) + 'px';
    el.style.left = left + 'px';
  }

  document.addEventListener('pointerdown', (e) => {
    if (current && !current.el.contains(e.target) && !current.anchor.contains(e.target)) closePopover();
  }, true);
  document.addEventListener('focusin', (e) => {
    if (current && !current.el.contains(e.target) && !current.anchor.contains(e.target)) closePopover();
  });
  document.addEventListener('keydown', (e) => {
    if (current && e.key === 'Escape') { e.preventDefault(); closePopover(true); }
  });
  window.addEventListener('scroll', (e) => {
    if (current && !(e.target instanceof Node && current.el.contains(e.target))) place();
  }, true);
  window.addEventListener('resize', () => place());

  /* ── Select ── */

  function enhanceSelect(sel) {
    if (sel.multiple || sel.size > 1) return;
    const btn = makeTrigger(sel, ICON.chevronDown);
    btn.setAttribute('aria-haspopup', 'listbox');
    const valueEl = btn.querySelector('.ctl-value');
    // Optional muted prefix inside the trigger, e.g. "Date  Latest day"
    if (sel.dataset.label) {
      const prefix = document.createElement('span');
      prefix.className = 'dropdown-label';
      prefix.textContent = sel.dataset.label;
      valueEl.before(prefix);
    }
    const sync = () => {
      const o = sel.options[sel.selectedIndex];
      valueEl.textContent = o ? o.textContent.trim() : '';
    };
    sync();
    sel.addEventListener('change', sync);

    let active = -1;
    let typed = '';
    let typedAt = 0;
    const isOpen = () => !!current && current.anchor === btn;
    const usable = (i) => { const o = sel.options[i]; return !!o && !o.disabled && !o.hidden; };

    function open() {
      const list = document.createElement('div');
      list.className = 'ctl-menu';
      list.setAttribute('role', 'listbox');
      list.id = 'ctl-list-' + (++uid);
      list.dataset.matchWidth = '1';
      btn.setAttribute('aria-controls', list.id);
      Array.from(sel.options).forEach((o, i) => {
        if (o.hidden) return;
        const item = document.createElement('div');
        item.className = 'ctl-option';
        item.id = list.id + '-' + i;
        item.dataset.index = String(i);
        item.setAttribute('role', 'option');
        item.setAttribute('aria-selected', String(i === sel.selectedIndex));
        if (o.disabled) item.setAttribute('aria-disabled', 'true');
        const label = document.createElement('span');
        label.className = 'ctl-option-label';
        label.textContent = o.textContent.trim();
        item.appendChild(label);
        item.insertAdjacentHTML('beforeend', ICON.check);
        item.addEventListener('click', () => choose(i));
        item.addEventListener('pointermove', () => setActive(i, false));
        list.appendChild(item);
      });
      // Keep focus on the trigger; the menu follows it through aria-activedescendant
      list.addEventListener('pointerdown', (e) => e.preventDefault());
      openPopover(btn, list, () => btn.removeAttribute('aria-activedescendant'));
      setActive(usable(sel.selectedIndex) ? sel.selectedIndex : step(-1, 1), true);
    }

    function setActive(i, scroll) {
      if (!isOpen() || i < 0) return;
      const list = current.el;
      list.querySelectorAll('.ctl-option.is-active').forEach((x) => x.classList.remove('is-active'));
      const item = list.querySelector('[data-index="' + i + '"]');
      if (!item) return;
      active = i;
      item.classList.add('is-active');
      btn.setAttribute('aria-activedescendant', item.id);
      if (scroll) item.scrollIntoView({ block: 'nearest' });
    }

    function step(from, dir) {
      for (let i = from + dir; i >= 0 && i < sel.options.length; i += dir) if (usable(i)) return i;
      return from;
    }

    function choose(i) {
      if (!usable(i)) return;
      const changed = sel.selectedIndex !== i;
      sel.selectedIndex = i;
      sync();
      closePopover(true);
      if (changed) fire(sel);
    }

    function typeahead(ch) {
      const now = Date.now();
      typed = now - typedAt > 700 ? ch : typed + ch;
      typedAt = now;
      const n = sel.options.length;
      const start = typed.length === 1 ? active + 1 : Math.max(active, 0);
      for (let k = 0; k < n; k++) {
        const i = (start + k) % n;
        if (usable(i) && sel.options[i].textContent.trim().toLowerCase().startsWith(typed.toLowerCase())) {
          if (!isOpen()) open();
          setActive(i, true);
          return;
        }
      }
    }

    btn.addEventListener('click', () => (isOpen() ? closePopover() : open()));
    btn.addEventListener('keyup', (e) => { if (e.key === ' ') e.preventDefault(); });
    btn.addEventListener('keydown', (e) => {
      const k = e.key;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (!isOpen()) {
        if (k === 'ArrowDown' || k === 'ArrowUp' || k === 'Enter' || k === ' ') { e.preventDefault(); open(); }
        else if (k.length === 1) typeahead(k);
        return;
      }
      if (k === 'ArrowDown') { e.preventDefault(); setActive(step(active, 1), true); }
      else if (k === 'ArrowUp') { e.preventDefault(); setActive(step(active, -1), true); }
      else if (k === 'Home') { e.preventDefault(); setActive(step(-1, 1), true); }
      else if (k === 'End') { e.preventDefault(); setActive(step(sel.options.length, -1), true); }
      else if (k === 'Enter' || k === ' ') { e.preventDefault(); choose(active); }
      else if (k === 'Tab') closePopover();
      else if (k.length === 1) typeahead(k);
    });
  }

  /* ── Number: custom steppers (press and hold to repeat) ── */

  function enhanceNumber(inp) {
    const wrap = document.createElement('span');
    wrap.className = 'ctl-number';
    // Width utilities size the wrapper; the input then fills it
    Array.from(inp.classList)
      .filter((c) => /^([a-z]+:)*!?(min-|max-)?w-/.test(c))
      .forEach((c) => { inp.classList.remove(c); wrap.classList.add(c); });
    inp.before(wrap);
    wrap.appendChild(inp);
    const steps = document.createElement('span');
    steps.className = 'ctl-steps';
    steps.innerHTML =
      '<button type="button" tabindex="-1" class="ctl-step" data-dir="1" aria-label="Increase">' + ICON.up + '</button>' +
      '<button type="button" tabindex="-1" class="ctl-step" data-dir="-1" aria-label="Decrease">' + ICON.down + '</button>';
    wrap.appendChild(steps);

    steps.querySelectorAll('.ctl-step').forEach((b) => {
      let delay = null;
      let repeat = null;
      let changed = false;
      const once = () => {
        if (inp.disabled || inp.readOnly) return;
        const before = inp.value;
        try { b.dataset.dir === '1' ? inp.stepUp() : inp.stepDown(); } catch (err) { return; }
        if (inp.value !== before) { changed = true; inp.dispatchEvent(new Event('input', { bubbles: true })); }
      };
      const stop = () => {
        clearTimeout(delay);
        clearInterval(repeat);
        delay = repeat = null;
        if (changed) { changed = false; inp.dispatchEvent(new Event('change', { bubbles: true })); }
      };
      b.addEventListener('pointerdown', (e) => {
        if (e.button !== 0) return;
        e.preventDefault();
        inp.focus();
        once();
        delay = setTimeout(() => { repeat = setInterval(once, 70); }, 400);
        if (b.setPointerCapture) b.setPointerCapture(e.pointerId);
      });
      ['pointerup', 'pointercancel', 'lostpointercapture'].forEach((t) => b.addEventListener(t, stop));
    });
  }

  /* ── Date picker ── */

  const parseISO = (s) => {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || '');
    return m ? new Date(+m[1], +m[2] - 1, +m[3]) : null;
  };
  const toISO = (d) => d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  const addDays = (d, n) => new Date(d.getFullYear(), d.getMonth(), d.getDate() + n);
  const addMonths = (d, n) => {
    const last = new Date(d.getFullYear(), d.getMonth() + n + 1, 0).getDate();
    return new Date(d.getFullYear(), d.getMonth() + n, Math.min(d.getDate(), last));
  };
  const fmtLong = (d) => d.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });

  function enhanceDate(inp) {
    const btn = makeTrigger(inp, ICON.calendar);
    btn.setAttribute('aria-haspopup', 'dialog');
    const valueEl = btn.querySelector('.ctl-value');
    const sync = () => {
      const d = parseISO(inp.value);
      valueEl.textContent = d ? fmtLong(d) : (inp.getAttribute('placeholder') || 'Pick a date');
      btn.classList.toggle('is-placeholder', !d);
      if (d) btn.classList.remove('is-invalid');
    };
    sync();
    inp.addEventListener('change', sync);
    inp.addEventListener('input', sync);
    const inRange = (iso) => (!inp.min || iso >= inp.min) && (!inp.max || iso <= inp.max);

    function open() {
      const selected = parseISO(inp.value);
      let focusDate = selected || new Date();
      const pop = document.createElement('div');
      pop.className = 'ctl-menu ctl-cal';
      pop.setAttribute('role', 'dialog');
      pop.setAttribute('aria-label', 'Choose a date');
      pop.innerHTML =
        '<div class="ctl-cal-head">' +
          '<button type="button" class="ctl-icon-btn" data-nav="-1" aria-label="Previous month">' + ICON.left + '</button>' +
          '<span class="ctl-cal-title" aria-live="polite"></span>' +
          '<button type="button" class="ctl-icon-btn" data-nav="1" aria-label="Next month">' + ICON.right + '</button>' +
        '</div>' +
        '<div class="ctl-cal-grid" role="grid"></div>' +
        '<div class="ctl-cal-foot">' +
          '<button type="button" class="ctl-text-btn" data-act="today">Today</button>' +
          '<button type="button" class="ctl-text-btn" data-act="close">Close</button>' +
        '</div>';
      const title = pop.querySelector('.ctl-cal-title');
      const grid = pop.querySelector('.ctl-cal-grid');
      const todayBtn = pop.querySelector('[data-act="today"]');
      todayBtn.disabled = !inRange(toISO(new Date()));

      function render(focus) {
        const view = new Date(focusDate.getFullYear(), focusDate.getMonth(), 1);
        title.textContent = view.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
        const start = addDays(view, -((view.getDay() + 6) % 7)); // weeks start on Monday
        const todayISO = toISO(new Date());
        const selISO = selected ? toISO(selected) : '';
        const focusISO = toISO(focusDate);
        let html = '';
        ['Mo', 'Tu', 'We', 'Th', 'Fr', 'Sa', 'Su'].forEach((d) => { html += '<span class="ctl-cal-dow" aria-hidden="true">' + d + '</span>'; });
        for (let i = 0; i < 42; i++) {
          const d = addDays(start, i);
          const iso = toISO(d);
          const cls = ['ctl-day'];
          if (d.getMonth() !== view.getMonth()) cls.push('is-outside');
          if (iso === todayISO) cls.push('is-today');
          if (iso === selISO) cls.push('is-selected');
          html += '<button type="button" class="' + cls.join(' ') + '" data-date="' + iso + '"' +
            ' tabindex="' + (iso === focusISO ? '0' : '-1') + '"' +
            (iso === selISO ? ' aria-pressed="true"' : '') +
            (inRange(iso) ? '' : ' disabled') +
            ' aria-label="' + fmtLong(d) + '">' + d.getDate() + '</button>';
        }
        grid.innerHTML = html;
        if (focus) { const f = grid.querySelector('[data-date="' + focusISO + '"]'); if (f) f.focus(); }
      }

      function pick(iso) {
        if (!inRange(iso)) return;
        const changed = inp.value !== iso;
        inp.value = iso;
        sync();
        closePopover(true);
        if (changed) fire(inp);
      }

      pop.addEventListener('click', (e) => {
        const t = e.target.closest('button');
        if (!t) return;
        if (t.dataset.nav) { focusDate = addMonths(focusDate, +t.dataset.nav); render(false); }
        else if (t.dataset.date) pick(t.dataset.date);
        else if (t.dataset.act === 'today') pick(toISO(new Date()));
        else if (t.dataset.act === 'close') closePopover(true);
      });
      grid.addEventListener('keydown', (e) => {
        const moves = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };
        let next = null;
        if (e.key in moves) next = addDays(focusDate, moves[e.key]);
        else if (e.key === 'PageUp') next = addMonths(focusDate, e.shiftKey ? -12 : -1);
        else if (e.key === 'PageDown') next = addMonths(focusDate, e.shiftKey ? 12 : 1);
        else if (e.key === 'Home') next = addDays(focusDate, -((focusDate.getDay() + 6) % 7));
        else if (e.key === 'End') next = addDays(focusDate, 6 - ((focusDate.getDay() + 6) % 7));
        if (!next) return;
        e.preventDefault();
        focusDate = next;
        render(true);
      });

      openPopover(btn, pop);
      render(true);
      place();
    }

    btn.addEventListener('click', () => (current && current.anchor === btn ? closePopover() : open()));
    btn.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' && !(current && current.anchor === btn)) { e.preventDefault(); open(); }
    });
  }

  /* ── Time picker: hour and minute columns ── */

  function enhanceTime(inp) {
    const btn = makeTrigger(inp, ICON.clock);
    btn.setAttribute('aria-haspopup', 'dialog');
    const valueEl = btn.querySelector('.ctl-value');
    const parts = () => {
      const m = /^(\d{2}):(\d{2})/.exec(inp.value || '');
      return m ? { h: +m[1], m: +m[2] } : null;
    };
    const sync = () => {
      const p = parts();
      valueEl.textContent = p ? pad(p.h) + ':' + pad(p.m) : '--:--';
      btn.classList.toggle('is-placeholder', !p);
      if (p) btn.classList.remove('is-invalid');
    };
    sync();
    inp.addEventListener('change', sync);
    inp.addEventListener('input', sync);
    const stepSeconds = parseInt(inp.getAttribute('step'), 10);
    const minuteStep = stepSeconds >= 60 ? Math.max(1, Math.round(stepSeconds / 60)) : 1;

    function open() {
      const p = parts() || { h: 0, m: 0 };
      const pop = document.createElement('div');
      pop.className = 'ctl-menu ctl-time';
      pop.setAttribute('role', 'dialog');
      pop.setAttribute('aria-label', 'Choose a time');
      const column = (kind, label, count, stepBy, selected) => {
        let items = '';
        for (let v = 0; v < count; v += stepBy) {
          items += '<button type="button" class="ctl-time-item' + (v === selected ? ' is-selected' : '') + '"' +
            ' data-' + kind + '="' + v + '" tabindex="' + (v === selected ? '0' : '-1') + '"' +
            ' aria-pressed="' + (v === selected) + '">' + pad(v) + '</button>';
        }
        return '<div class="ctl-time-col"><div class="ctl-time-head">' + label + '</div>' +
          '<div class="ctl-time-list" data-col="' + kind + '">' + items + '</div></div>';
      };
      pop.innerHTML = column('h', 'Hour', 24, 1, p.h) + '<div class="ctl-time-sep"></div>' + column('m', 'Min', 60, minuteStep, p.m);

      function set(h, m, close) {
        const v = pad(h) + ':' + pad(m);
        const changed = inp.value !== v;
        inp.value = v;
        sync();
        pop.querySelectorAll('.ctl-time-item').forEach((b) => {
          const on = (b.dataset.h !== undefined && +b.dataset.h === h) || (b.dataset.m !== undefined && +b.dataset.m === m);
          b.classList.toggle('is-selected', on);
          b.setAttribute('aria-pressed', String(on));
        });
        if (changed) fire(inp);
        if (close) closePopover(true);
      }

      pop.addEventListener('click', (e) => {
        const b = e.target.closest('.ctl-time-item');
        if (!b) return;
        const cur = parts() || { h: 0, m: 0 };
        if (b.dataset.h !== undefined) set(+b.dataset.h, cur.m, false);
        else set(cur.h, +b.dataset.m, true);
      });
      pop.addEventListener('keydown', (e) => {
        const b = e.target.closest('.ctl-time-item');
        if (!b) return;
        const list = b.parentElement;
        let target = null;
        if (e.key === 'ArrowDown') target = b.nextElementSibling;
        else if (e.key === 'ArrowUp') target = b.previousElementSibling;
        else if (e.key === 'Home') target = list.firstElementChild;
        else if (e.key === 'End') target = list.lastElementChild;
        else if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          const other = pop.querySelector('.ctl-time-list[data-col="' + (list.dataset.col === 'h' ? 'm' : 'h') + '"]');
          target = other.querySelector('.is-selected') || other.firstElementChild;
        }
        if (!target) return;
        e.preventDefault();
        target.focus();
        target.scrollIntoView({ block: 'nearest' });
      });

      openPopover(btn, pop);
      // Center each column on its selected value, then focus the hour
      pop.querySelectorAll('.ctl-time-list').forEach((list) => {
        const sel = list.querySelector('.is-selected');
        if (sel) list.scrollTop = sel.offsetTop - list.offsetTop - list.clientHeight / 2 + sel.offsetHeight / 2;
      });
      const first = pop.querySelector('.ctl-time-list[data-col="h"] .is-selected');
      if (first) first.focus({ preventScroll: true });
    }

    btn.addEventListener('click', () => (current && current.anchor === btn ? closePopover() : open()));
    btn.addEventListener('keydown', (e) => {
      if (e.key === 'ArrowDown' && !(current && current.anchor === btn)) { e.preventDefault(); open(); }
    });
  }

  /* ── Range: filled part of the track follows the value ── */

  function enhanceRange(inp) {
    const paint = () => {
      const min = inp.min === '' ? 0 : +inp.min;
      const max = inp.max === '' ? 100 : +inp.max;
      const pct = max > min ? ((+inp.value - min) / (max - min)) * 100 : 0;
      inp.style.setProperty('--fill', Math.min(100, Math.max(0, pct)) + '%');
    };
    inp.addEventListener('input', paint);
    inp.addEventListener('change', paint);
    paint();
  }

  /* ── Hidden originals cannot show the browser's "required" bubble: flag the custom control instead ── */

  document.addEventListener('submit', (e) => {
    const form = e.target;
    if (!(form instanceof HTMLFormElement) || form.noValidate) return;
    const missing = Array.from(form.querySelectorAll('.ctl-native[required]')).find((el) => !el.value && !el.disabled);
    if (!missing || !missing._ctlTrigger) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    missing._ctlTrigger.classList.add('is-invalid');
    missing._ctlTrigger.focus();
    missing._ctlTrigger.click();
  }, true);

  /* ── Upgrade what is on the page now and whatever gets added later ── */

  const UPGRADES = [
    ['select', enhanceSelect],
    ['input[type="number"]', enhanceNumber],
    ['input[type="date"]', enhanceDate],
    ['input[type="time"]', enhanceTime],
    ['input[type="range"]', enhanceRange],
  ];

  function upgrade(root) {
    if (!(root instanceof Element)) return;
    UPGRADES.forEach(([selector, fn]) => {
      const sel = selector + ':not([data-native]):not([data-ctl])';
      const found = root.matches(sel) ? [root] : [];
      found.concat(Array.from(root.querySelectorAll(sel))).forEach((el) => {
        el.setAttribute('data-ctl', '');
        try { fn(el); } catch (err) { console.error('controls.js: could not upgrade', el, err); }
      });
    });
  }

  function start() {
    upgrade(document.body);
    new MutationObserver((mutations) => {
      mutations.forEach((m) => m.addedNodes.forEach((n) => {
        if (n.nodeType === 1 && !(current && current.el === n)) upgrade(n);
      }));
    }).observe(document.body, { childList: true, subtree: true });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start);
  else start();

  window.AidControls = { upgrade, close: closePopover };
})();
