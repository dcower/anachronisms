(function () {
  'use strict';

  // 1. Unified theme toggle & system-preference sync (shared with dcower.com via localStorage['theme'])
  var themeBtn = document.getElementById('theme-toggle');
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function syncThemeLabel(theme) {
    if (!themeBtn) return;
    themeBtn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
    themeBtn.setAttribute('aria-pressed', theme === 'dark' ? 'true' : 'false');
  }

  function applyTheme(theme, persist) {
    document.documentElement.setAttribute('data-theme', theme);
    if (persist) {
      try {
        localStorage.setItem('theme', theme);
        localStorage.setItem('anach-theme', theme);
      } catch (e) {}
    }
    syncThemeLabel(theme);
    window.dispatchEvent(new CustomEvent('anach-theme-change', { detail: { theme: theme } }));
  }

  syncThemeLabel(document.documentElement.getAttribute('data-theme') || 'light');

  if (themeBtn) {
    themeBtn.addEventListener('click', function () {
      var current = document.documentElement.getAttribute('data-theme') === 'dark' ? 'dark' : 'light';
      applyTheme(current === 'dark' ? 'light' : 'dark', true);
    });
  }

  if (mq && mq.addEventListener) {
    mq.addEventListener('change', function (e) {
      var stored = null;
      try { stored = localStorage.getItem('theme') || localStorage.getItem('anach-theme'); } catch (err) {}
      if (stored !== 'light' && stored !== 'dark') {
        applyTheme(e.matches ? 'dark' : 'light', false);
      }
    });
  }

  window.addEventListener('storage', function (e) {
    if ((e.key === 'theme' || e.key === 'anach-theme') && (e.newValue === 'light' || e.newValue === 'dark')) {
      applyTheme(e.newValue, false);
    }
  });

  // Preserve the editorial Still / Live selectors, with automatic playback
  // only for visible GIFs. The 386 VGA comparison stays manually selectable.
  const hardware = document.getElementById('hardware');
  const topic = document.getElementById('topic');
  const motion = document.getElementById('motion');
  const dialog = document.getElementById('overview');
  const video = dialog.querySelector('video');
  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
  const cards = [...document.querySelectorAll('.exhibit-card')];
  const visible = new Set();
  const choices = new Map();
  let autoplay = !reduced.matches && !navigator.connection?.saveData;

  function preview(card) {
    const img = card.querySelector('.display-media');
    const buttons = card.querySelectorAll('[data-media-src]');
    const automatic = autoplay && buttons[1].dataset.mediaSrc.endsWith('.gif');
    const requested = choices.get(card) ?? (automatic ? 1 : 0);
    const playing = !card.hidden && !document.hidden && !dialog.open && visible.has(card);
    const index = playing ? requested : 0;
    const chosen = buttons[index];
    if (img.getAttribute('src') !== chosen.dataset.mediaSrc) {
      img.src = chosen.dataset.mediaSrc;
      img.alt = chosen.dataset.mediaAlt;
    }
    buttons.forEach((btn, i) => {
      btn.classList.toggle('is-active', i === index);
      btn.setAttribute('aria-pressed', String(i === index));
    });
  }
  function refresh() {
    motion.textContent = autoplay ? 'Pause previews' : 'Play previews';
    cards.forEach(preview);
  }
  cards.forEach(card => {
    card.querySelectorAll('[data-media-src]').forEach((button, i) => {
      button.addEventListener('click', () => { choices.set(card, i); preview(card); });
    });
  });
  if ('IntersectionObserver' in window) {
    const observer = new IntersectionObserver(entries => entries.forEach(entry => {
      if (entry.isIntersecting) visible.add(entry.target);
      else visible.delete(entry.target);
      preview(entry.target);
    }));
    cards.forEach(card => observer.observe(card));
  } else {
    autoplay = false;
    cards.forEach(card => visible.add(card));
  }
  function setMotion(on) {
    autoplay = on;
    for (const card of choices.keys()) {
      if (card.querySelector('[data-media-src$=".gif"]')) choices.delete(card);
    }
    refresh();
  }
  motion.addEventListener('click', () => setMotion(!autoplay));
  reduced.addEventListener?.('change', change => setMotion(!change.matches));
  document.addEventListener('visibilitychange', refresh);
  function filter() {
    for (const card of cards) {
      card.hidden = (hardware.value !== 'all' && card.dataset.platform !== hardware.value) ||
        (topic.value !== 'all' && !card.dataset.category.split(' ').includes(topic.value));
    }
    document.getElementById('empty').hidden = cards.some(card => !card.hidden);
    refresh();
  }
  hardware.addEventListener('change', filter);
  topic.addEventListener('change', filter);
  document.getElementById('reset').addEventListener('click', () => {
    hardware.value = topic.value = 'all'; filter(); hardware.focus();
  });
  filter();

  document.getElementById('watch').addEventListener('click', event => {
    if (!dialog.showModal) return;
    event.preventDefault();
    dialog.showModal(); refresh();
    video.play().catch(() => { /* Playback is still available through native controls. */ });
  });
  dialog.addEventListener('close', () => { video.pause(); refresh(); });
  dialog.addEventListener('click', event => { if (event.target === dialog) dialog.close(); });
})();
