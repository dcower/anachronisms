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

  // 2. Category filter buttons
  var filterBtns = Array.prototype.slice.call(document.querySelectorAll('.filter-btn[data-filter]'));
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

    filterBtns.forEach(function (btn) {
      var active = btn.getAttribute('data-filter') === category;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', active ? 'true' : 'false');
    });

    
  }

  filterBtns.forEach(function (btn) {
    btn.addEventListener('click', function () {
      applyFilter(btn.getAttribute('data-filter') || 'all');
    });
  });

  // 4. Per-card Still / Live capture toggles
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
