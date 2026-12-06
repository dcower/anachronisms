(function () {
  'use strict';

  // Theme toggle & system-preference sync
  var themeBtn = document.getElementById('theme-toggle');
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  function syncThemeLabel(theme) {
    if (!themeBtn) return;
    themeBtn.setAttribute('aria-label', theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode');
    themeBtn.setAttribute('aria-pressed', theme === 'light' ? 'true' : 'false');
  }

  function applyTheme(theme, persist) {
    document.documentElement.dataset.theme = theme;
    if (persist) {
      try { localStorage.setItem('anach-theme', theme); } catch (e) {}
    }
    syncThemeLabel(theme);
    window.dispatchEvent(new CustomEvent('anach-theme-change', { detail: { theme: theme } }));
  }

  syncThemeLabel(document.documentElement.dataset.theme || 'dark');

  if (themeBtn) {
    themeBtn.addEventListener('click', function () {
      var current = document.documentElement.dataset.theme === 'light' ? 'light' : 'dark';
      applyTheme(current === 'dark' ? 'light' : 'dark', true);
    });
  }

  if (mq && mq.addEventListener) {
    mq.addEventListener('change', function (e) {
      var stored = null;
      try { stored = localStorage.getItem('anach-theme'); } catch (err) {}
      if (stored !== 'light' && stored !== 'dark') {
        applyTheme(e.matches ? 'dark' : 'light', false);
      }
    });
  }

  // Category filter pills
  var pills = Array.prototype.slice.call(document.querySelectorAll('.filter-pill[data-filter]'));
  var cards = Array.prototype.slice.call(document.querySelectorAll('.exhibit-card[data-category]'));
  var countEl = document.getElementById('exhibit-count');
  var totalCount = cards.length;

  function applyFilter(category) {
    var visible = 0;
    cards.forEach(function (card) {
      var match = category === 'all' || card.getAttribute('data-category') === category;
      card.hidden = !match;
      if (match) visible += 1;
    });

    pills.forEach(function (pill) {
      var active = pill.getAttribute('data-filter') === category;
      pill.classList.toggle('is-active', active);
      pill.setAttribute('aria-pressed', active ? 'true' : 'false');
    });

    if (countEl) {
      countEl.textContent = visible === totalCount
        ? totalCount + ' INTERACTIVE EXHIBITS'
        : 'SHOWING ' + visible + ' OF ' + totalCount + ' EXHIBITS';
    }
  }

  pills.forEach(function (pill) {
    pill.addEventListener('click', function () {
      applyFilter(pill.getAttribute('data-filter') || 'all');
    });
  });

  // Per-card Live / Grid capture toggles
  var toggles = Array.prototype.slice.call(document.querySelectorAll('.media-toggle'));
  toggles.forEach(function (group) {
    var card = group.closest('.exhibit-card');
    if (!card) return;
    var img = card.querySelector('.display-media');
    if (!img) return;
    var buttons = Array.prototype.slice.call(group.querySelectorAll('.toggle-btn[data-media-src]'));

    buttons.forEach(function (btn) {
      btn.addEventListener('click', function () {
        var nextSrc = btn.getAttribute('data-media-src');
        var nextAlt = btn.getAttribute('data-media-alt');
        if (nextSrc) img.src = nextSrc;
        if (nextAlt) img.alt = nextAlt;
        buttons.forEach(function (b) {
          var isAct = b === btn;
          b.classList.toggle('is-active', isAct);
          b.setAttribute('aria-pressed', isAct ? 'true' : 'false');
        });
      });
    });
  });
})();
