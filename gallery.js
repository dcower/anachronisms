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

  // 2. Quiet interactive harmonic hairline divider (ported from dcower.com)
  var canvas = document.getElementById('signal-divider');
  if (canvas && canvas.getContext) {
    var ctx = canvas.getContext('2d');
    var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var phase = 0;
    var hoverX = 0.5;
    var hoverEnergy = 0;
    var targetEnergy = 0;

    var resize = function () {
      var dpr = Math.min(window.devicePixelRatio || 1, 2);
      var rect = canvas.getBoundingClientRect();
      canvas.width = Math.max(1, Math.floor(rect.width * dpr));
      canvas.height = Math.max(1, Math.floor(rect.height * dpr));
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    };

    var draw = function () {
      var rect = canvas.getBoundingClientRect();
      var w = rect.width;
      var h = rect.height;
      var mid = h / 2;
      ctx.clearRect(0, 0, w, h);

      var style = getComputedStyle(document.documentElement);
      var borderCol = style.getPropertyValue('--border').trim() || '#e4e1d9';
      var accentCol = style.getPropertyValue('--accent').trim() || '#1d4ed8';

      ctx.strokeStyle = borderCol;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(0, mid);
      ctx.lineTo(w, mid);
      ctx.stroke();

      hoverEnergy += (targetEnergy - hoverEnergy) * 0.08;
      var baseAmp = 2.2 + hoverEnergy * 7.5;
      ctx.strokeStyle = accentCol;
      ctx.globalAlpha = 0.28 + hoverEnergy * 0.45;
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      var steps = Math.min(260, Math.max(120, Math.floor(w / 3)));
      for (var i = 0; i <= steps; i++) {
        var u = i / steps;
        var x = u * w;
        var edgeFade = Math.sin(u * Math.PI);
        var focus = Math.exp(-Math.pow((u - hoverX) * 5.2, 2));
        var amp = baseAmp * edgeFade * (0.25 + 0.75 * focus);
        var y =
          mid +
          amp *
            (0.65 * Math.sin(u * 26 + phase) +
              0.35 * Math.sin(u * 53 - phase * 1.6));
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      }
      ctx.stroke();
      ctx.globalAlpha = 1;

      if (!reduced) {
        phase += 0.018 + hoverEnergy * 0.035;
        requestAnimationFrame(draw);
      }
    };

    resize();
    window.addEventListener('resize', resize);
    canvas.addEventListener('pointermove', function (e) {
      var r = canvas.getBoundingClientRect();
      hoverX = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
      targetEnergy = 1;
    });
    canvas.addEventListener('pointerleave', function () {
      targetEnergy = 0;
    });
    draw();
  }

  // 3. Category filter buttons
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

    if (countEl) {
      countEl.textContent = visible === totalCount
        ? 'Interactive browser exhibits'
        : 'Showing ' + visible + (visible === 1 ? ' exhibit' : ' exhibits') + ' in category';
    }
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
