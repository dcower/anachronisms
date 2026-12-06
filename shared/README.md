# `shared/` — Canonical Frontend Primitives

Single source of truth for shared JavaScript modules across the Anachronistic Computing web apps.

## Contents

| File | Purpose |
| --- | --- |
| [`vmu/lc8670.js`](vmu/lc8670.js) | Bit-exact ES6 Sanyo LC8670 / Dreamcast VMU emulator supporting all `.vms` ROMs (`VSSM`, `VCAT`, `VBC1`, and raw `.vms`) with auto-detected ROM weights, hooks, Top-K / WRAM inspection, and Timer-1 piezo event telemetry. |
| [`vmu/audio.js`](vmu/audio.js) | Web Audio API 1-bit ceramic piezo synthesizer supporting both discrete hardware blips (`vmu-ssm-512b`, `vmu-persian-cats`) and continuous Timer-1 Bytebeat pitch modulation (`vmu-ai-bytecode`). |
| [`theme.js`](theme.js) | Zero-dependency Light/Dark mode helper (`localStorage['anach-theme']`, `prefers-color-scheme: dark` default, live `matchMedia` + cross-tab `storage` sync, `anach-theme-change` event, button ARIA/label sync) usable by VMU, SNES, and Hub pages. |
| [`sync.py`](sync.py) | Stdlib-only sync & CI drift-check tool. |

## Standalone Sync (Current Multi-Repo / GitHub Pages Setup)

Every project folder stays **100% self-contained** so it can be deployed directly to its own GitHub Pages site without relative `../shared/` paths breaking.

Edit files **only** in `shared/`, then run:

```bash
uv run shared/sync.py
```

Verify zero drift (ideal for CI or pre-commit checks):

```bash
uv run shared/sync.py --check
```

Each synced copy receives a banner comment at line 1 pointing back to `shared/` so it is never accidentally edited in place.

### Onboarding Additional Pages to `shared/theme.js`

SNES explainers (`snes-superfx-3dgs`, `snes-persian-gen`, `snes-ai-demoscene`, `snes-ai-turtle`) and `hub/` can adopt `shared/theme.js` whenever desired:

1. Add the target path (e.g. `"snes-superfx-3dgs/web/theme.js"` or `"hub/theme.js"`) under `"theme.js"` in `SYNC_TARGETS` inside [`sync.py`](sync.py).
2. Run `uv run shared/sync.py`.
3. Replace the page's inline theme toggle `<script>` with:
   ```html
   <script type="module">
     import { initThemeToggle } from './web/theme.js'; // or './theme.js' in hub/
     initThemeToggle({ button: '#theme-toggle', pressedWhen: 'light' });
   </script>
   ```
   (Keep the tiny FOUC-prevention inline `<script>` in `<head>` so `data-theme` is set before first paint.)

## Migrating to a Single-Repo `../shared/` Layout Later

If all projects are published together from a single repository/domain, you can drop the synced copies cleanly:

1. Update module imports in each project's `web/` files:
   - `./lc8670.js` → `../../shared/vmu/lc8670.js`
   - `./audio.js` → `../../shared/vmu/audio.js`
   - `./theme.js` → `../../shared/theme.js` (or `../shared/theme.js` from `hub/`)
2. Delete the synced target files listed in `SYNC_TARGETS` and remove `sync.py`.
