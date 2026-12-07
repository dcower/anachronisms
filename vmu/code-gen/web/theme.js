// Synced from shared/theme.js — edit there and run: uv run shared/sync.py
/**
 * Canonical Light/Dark theme helper for Anachronistic Computing web pages
 * (VMU, SNES, and Hub).
 *
 * - Persists explicit user choice under `localStorage['anach-theme']` (`'dark' | 'light'`).
 * - Defaults to OS `prefers-color-scheme: dark` when no preference is stored.
 * - Tracks live OS `matchMedia` changes until the user explicitly chooses a theme.
 * - Dispatches `window` CustomEvent `'anach-theme-change'` (`detail: { theme }`).
 * - Syncs toggle button ARIA attributes and optional `.theme-toggle-label` text.
 */

export const THEME_STORAGE_KEY = 'anach-theme';
export const THEME_EVENT = 'anach-theme-change';

function getMediaQuery() {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') {
    return null;
  }
  return window.matchMedia('(prefers-color-scheme: dark)');
}

export function getSavedTheme() {
  try {
    const v = localStorage.getItem(THEME_STORAGE_KEY);
    return v === 'light' || v === 'dark' ? v : null;
  } catch (_) {
    return null;
  }
}

export function getSystemTheme() {
  const mql = getMediaQuery();
  if (!mql) return 'dark';
  return mql.matches ? 'dark' : 'light';
}

export function getTheme() {
  const ds = typeof document !== 'undefined' ? document.documentElement.dataset.theme : null;
  if (ds === 'light' || ds === 'dark') return ds;
  return getSavedTheme() || getSystemTheme();
}

export function applyTheme(theme, { persist = false, emit = true } = {}) {
  const normalized = theme === 'light' ? 'light' : 'dark';
  if (typeof document !== 'undefined') {
    document.documentElement.dataset.theme = normalized;
  }
  if (persist) {
    try {
      localStorage.setItem(THEME_STORAGE_KEY, normalized);
    } catch (_) {}
  }
  if (emit && typeof window !== 'undefined') {
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: { theme: normalized } }));
  }
  return normalized;
}

export function syncThemeButton(btn, theme, { pressedWhen = 'dark' } = {}) {
  if (!btn) return;
  const isDark = theme === 'dark';
  btn.setAttribute('aria-label', isDark ? 'Switch to light mode' : 'Switch to dark mode');
  btn.setAttribute('aria-pressed', String(theme === pressedWhen));
  const lbl = btn.querySelector('.theme-toggle-label');
  if (lbl) lbl.textContent = isDark ? 'Light' : 'Dark';
}

/**
 * Bind a Light/Dark theme toggle button and live OS `prefers-color-scheme` listener.
 *
 * @param {object} [options]
 * @param {string|Element|null} [options.button] Selector or button element.
 *   Defaults to `#btn-theme-toggle` or `#theme-toggle`.
 * @param {'dark'|'light'} [options.pressedWhen='dark'] Theme for which `aria-pressed="true"`.
 * @param {(theme: 'dark'|'light') => void} [options.onChange] Callback invoked on init and changes.
 * @returns {{ getTheme: () => 'dark'|'light', setTheme: (t: string, persist?: boolean) => 'dark'|'light', toggle: () => 'dark'|'light', destroy: () => void }}
 */
export function initThemeToggle(options = {}) {
  const {
    button = null,
    pressedWhen = 'dark',
    onChange = null,
  } = options;

  let btn = null;
  if (typeof document !== 'undefined') {
    if (typeof button === 'string') {
      btn = document.querySelector(button);
    } else if (button && typeof button.addEventListener === 'function') {
      btn = button;
    } else {
      btn = document.getElementById('btn-theme-toggle') || document.getElementById('theme-toggle');
    }
  }

  const mql = getMediaQuery();

  const update = (theme, persist, emit) => {
    const applied = applyTheme(theme, { persist, emit });
    syncThemeButton(btn, applied, { pressedWhen });
    if (typeof onChange === 'function') onChange(applied);
    return applied;
  };

  // Sync initial DOM state + button label without firing redundant change event
  update(getTheme(), false, false);

  const onClick = () => {
    const cur = getTheme();
    update(cur === 'dark' ? 'light' : 'dark', true, true);
  };

  const onMediaChange = (e) => {
    if (!getSavedTheme()) {
      update(e.matches ? 'dark' : 'light', false, true);
    }
  };

  const onStorage = (e) => {
    if (e.key === THEME_STORAGE_KEY && (e.newValue === 'light' || e.newValue === 'dark')) {
      update(e.newValue, false, true);
    }
  };

  if (btn) btn.addEventListener('click', onClick);
  if (mql && typeof mql.addEventListener === 'function') {
    mql.addEventListener('change', onMediaChange);
  }
  if (typeof window !== 'undefined') {
    window.addEventListener('storage', onStorage);
  }

  return {
    getTheme,
    setTheme: (theme, persist = true) => update(theme, persist, true),
    toggle: () => {
      const cur = getTheme();
      return update(cur === 'dark' ? 'light' : 'dark', true, true);
    },
    destroy: () => {
      if (btn) btn.removeEventListener('click', onClick);
      if (mql && typeof mql.removeEventListener === 'function') {
        mql.removeEventListener('change', onMediaChange);
      }
      if (typeof window !== 'undefined') {
        window.removeEventListener('storage', onStorage);
      }
    },
  };
}
