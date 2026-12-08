/**
 * Interactive controller for CAT512 — Dreamcast VMU 512-Byte Persian Cat Generator.
 *
 * Boots the real `vmu_cats.vms` binary on the Sanyo LC8670 emulator, renders the
 * 48×32 olive LCD and hardware status icons, wires VMU buttons + tappable status
 * chips + keyboard shortcuts + piezo audio + live 512-byte RAM X-Ray.
 */

import {
  LC8670,
  BTN_UP,
  BTN_DOWN,
  BTN_LEFT,
  BTN_RIGHT,
  BTN_A,
  BTN_B,
  BTN_MODE,
  BTN_SLEEP,
} from './lc8670.js';
import { VMUPiezoAudio } from './audio.js';
import { initThemeToggle } from './theme.js';
import { WramXrayView } from './wram_xray.js';
import { initVisualExplainer } from './explainer.js';
import { createCatCodeTour } from './code_tour.js';

// Curated Persian cat seeds showcasing each coat and sampling temperature
const SAMPLE_CATS = [
  {
    id: 'white_4c3c',
    coatIdx: 1,
    coat: 'White',
    coatTag: 'WHT',
    seed: 0x4C3C,
    tempMul: 4,
    temp: 'CLM',
    caption: 'Fluffy cream Persian with wide bright eyes',
    tiles: [0, 28, 5, 5, 28, 1, 0, 18, 57, 49, 22, 1, 0, 28, 27, 46, 18, 3, 0, 18, 18, 18, 28, 3],
  },
  {
    id: 'ginger_1998',
    coatIdx: 2,
    coat: 'Ginger',
    coatTag: 'GNG',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    caption: 'Warm golden coat with soft forehead shading',
    tiles: [4, 114, 114, 123, 125, 3, 8, 161, 196, 150, 70, 3, 11, 165, 147, 79, 60, 3, 8, 127, 149, 114, 39, 3],
  },
  {
    id: 'silver_1998',
    coatIdx: 3,
    coat: 'Silver',
    coatTag: 'SLV',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    caption: 'Chinchilla silver fur with dark lined eyes',
    tiles: [4, 113, 108, 123, 109, 3, 8, 70, 230, 214, 60, 3, 8, 165, 147, 120, 127, 3, 4, 127, 109, 114, 60, 3],
  },
  {
    id: 'black_1998',
    coatIdx: 4,
    coat: 'Black',
    coatTag: 'BLK',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    caption: 'Dense midnight-black smoke coat',
    tiles: [4, 238, 204, 232, 235, 3, 8, 229, 246, 249, 235, 10, 11, 223, 219, 248, 233, 10, 11, 226, 240, 249, 186, 10],
  },
  {
    id: 'calico_1998',
    coatIdx: 5,
    coat: 'Calico',
    coatTag: 'CAL',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    caption: 'Bicolor patches across cheeks and ears',
    tiles: [4, 114, 114, 114, 94, 3, 8, 114, 118, 118, 70, 10, 8, 94, 106, 87, 94, 10, 8, 114, 114, 114, 94, 10],
  },
  {
    id: 'any_1998',
    coatIdx: 0,
    coat: 'Any Coat',
    coatTag: 'ANY',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    caption: 'Unconditioned roll from the full coat mix',
    tiles: [4, 114, 87, 87, 125, 3, 8, 68, 175, 84, 22, 6, 8, 131, 102, 66, 39, 3, 4, 60, 87, 39, 28, 1],
  },
];

// Speed profiles: LC8670 cycles executed per 60 Hz animation frame
const SPEED_PROFILES = {
  '600khz': {
    label: '600 kHz',
    cyclesPerSec: 100_000,   // 600 kHz RC / 6 = 100 kHz cycle rate
    maxFrameCycles: 1_667,
    maxWallMs: 8,
    note: '~24 s/tile (battery)',
  },
  '6mhz': {
    label: '6 MHz',
    cyclesPerSec: 1_000_000, // 6 MHz controller clock / 6 = 1 MHz
    maxFrameCycles: 16_667,
    maxWallMs: 10,
    note: '~2.4 s/tile (docked)',
  },
  'turbo': {
    label: 'Turbo',
    cyclesPerSec: 120_000_000,
    maxFrameCycles: 1_550_000,
    maxWallMs: 13,
    note: '~55 ms/tile',
  },
};

class VMUCatApp {
  constructor() {
    this.emu = new LC8670();
    this.audio = new VMUPiezoAudio();
    this.romBytes = null;
    this.speedMode = 'turbo';
    this.lcdPixels = new Uint8Array(48 * 32);
    this.heldButtons = 0;
    this.pendingTap = 0;
    this.booted = false;
    this.lastFrameTime = 0;
    this.cycleCarry = 0;
    this.autoMode = true;
    this.autoTimer = null;
    this._awaitingCatFinish = false;

    // DOM references
    this.autoBtn = document.getElementById('btn-auto-toggle');
    this.lcdCanvas = document.getElementById('vmu-lcd-canvas');
    this.lcdCtx = this.lcdCanvas.getContext('2d');
    this.iconEls = {
      file: document.getElementById('icon-file'),
      game: document.getElementById('icon-game'),
      clock: document.getElementById('icon-clock'),
      flash: document.getElementById('icon-flash'),
    };
    this.statusBadge = document.getElementById('vmu-live-status');
    this.romMetaEl = document.getElementById('rom-header-meta');
    this.speedNoteEl = document.getElementById('speed-note');
    this.stateStripEls = {
      coat: document.getElementById('st-coat'),
      seed: document.getElementById('st-seed'),
      temp: document.getElementById('st-temp'),
      hud: document.getElementById('st-hud'),
    };

    this.xray = new WramXrayView({
      canvasB0: document.getElementById('wram-bank0'),
      canvasB1: document.getElementById('wram-bank1'),
      inspectEl: document.getElementById('wram-inspect-bar'),
      topkEl: document.getElementById('topk-list'),
      telemetryEls: {
        cycles: document.getElementById('tel-cycles'),
        mul: document.getElementById('tel-mul'),
        ldc: document.getElementById('tel-ldc'),
        wram: document.getElementById('tel-wram'),
        pc: document.getElementById('tel-pc'),
        layer: document.getElementById('tel-layer'),
      },
    });

    this._initLcdCanvas();
    this._bindControls();
    this._syncAutoBtn();
    this._renderSampleSeeds();
    this.explainer = initVisualExplainer(document.getElementById('visual-explainer'), {
      onInspectCodebook: () => this.pauseAutoMode(),
    });
    this.codeTour = createCatCodeTour(document.getElementById('code-tour-root'));
    this._bindArchTabs();
  }

  _bindArchTabs() {
    const tabs = Array.from(document.querySelectorAll('[data-arch-tab]'));
    const panelVisual = document.getElementById('arch-panel-visual');
    const panelAsm = document.getElementById('arch-panel-assembly');
    if (!tabs.length || !panelVisual || !panelAsm) return;

    const activate = (which) => {
      const isAsm = which === 'assembly';
      tabs.forEach((btn) => {
        const on = btn.dataset.archTab === which;
        btn.classList.toggle('is-active', on);
        btn.setAttribute('aria-selected', String(on));
      });
      panelVisual.hidden = isAsm;
      panelVisual.classList.toggle('is-active', !isAsm);
      panelAsm.hidden = !isAsm;
      panelAsm.classList.toggle('is-active', isAsm);
      this.codeTour?.setVisible(isAsm);
    };

    tabs.forEach((btn) => {
      btn.addEventListener('click', () => activate(btn.dataset.archTab));
    });
  }

  _initLcdCanvas() {
    this.lcdScale = 5;
    const w = 48 * this.lcdScale;
    const h = 32 * this.lcdScale;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    this.lcdCanvas.width = w * dpr;
    this.lcdCanvas.height = h * dpr;
    this.lcdCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  async boot() {
    this._setStatus('Loading ROM…', 'busy');
    try {
      const res = await fetch('./rom/out/vmu_cats.vms');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      this.romBytes = new Uint8Array(buf);
      this.emu.loadRom(this.romBytes);

      // Run through cold boot splash (~15k cycles)
      this.emu.run(500_000);
      this.emu.drainBuzzEvents();
      this.booted = true;

      const meta = this.emu.weightsMeta;
      this.explainer?.attachRom(this.romBytes, meta);
      this.codeTour?.attachRom(this.romBytes, meta);
      this._renderSampleSeedPreviews();

      if (this.romMetaEl && meta) {
        this.romMetaEl.innerHTML =
          `<code>vmu_cats.vms</code> &middot; 51.7 KB &middot; ${meta.L}-layer MinGRU &middot; ${meta.mTiles}-tile codebook`;
      }

      // Immediately launch our flagship Persian cat (White 0x4C3C CLM) so visitors watch it paint live!
      this.loadSampleSeed(SAMPLE_CATS[0], { scroll: false, unlockAudio: false });

      this._renderFrame();
      this.lastFrameTime = performance.now();
      requestAnimationFrame((t) => this._tick(t));
    } catch (err) {
      this._setStatus(`Load error: ${err.message}`, 'error');
    }
  }

  _setStatus(text, state) {
    if (!this.statusBadge) return;
    this.statusBadge.textContent = text;
    this.statusBadge.dataset.state = state;
  }

  _syncAutoBtn() {
    if (!this.autoBtn) return;
    this.autoBtn.classList.toggle('is-muted', !this.autoMode);
    this.autoBtn.setAttribute('aria-pressed', String(this.autoMode));
    const lbl = this.autoBtn.querySelector('.audio-label');
    if (lbl) lbl.textContent = this.autoMode ? 'Auto ON' : 'Auto OFF';
  }

  _clearAutoTimer() {
    if (this.autoTimer) {
      clearTimeout(this.autoTimer);
      this.autoTimer = null;
    }
  }

  pauseAutoMode() {
    this._clearAutoTimer();
    if (!this.autoMode) return;
    this.autoMode = false;
    this._syncAutoBtn();
  }

  toggleAutoMode() {
    this.autoMode = !this.autoMode;
    this._syncAutoBtn();
    if (this.autoMode) {
      if (this.booted) {
        const app = this.emu.readAppState();
        if (app.romStatus === 2 && app.halted) {
          this._scheduleAutoCat();
        }
      }
    } else {
      this._clearAutoTimer();
    }
  }

  _scheduleAutoCat() {
    this._clearAutoTimer();
    if (!this.autoMode || !this.booted || document.hidden) return;
    this.autoTimer = setTimeout(() => {
      this.autoTimer = null;
      if (!this.autoMode || !this.booted || document.hidden) return;
      const app = this.emu.readAppState();
      if (app.romStatus === 1 && !app.halted) return;
      this._triggerAutoNextCat();
    }, 2500);
  }

  _triggerAutoNextCat() {
    if (!this.booted) return;
    const btnA = document.getElementById('btn-a');
    if (btnA) btnA.classList.add('is-pressed');
    setTimeout(() => {
      if (btnA) btnA.classList.remove('is-pressed');
    }, 110);

    if (this.emu.halted) {
      if (this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
      }
      this._awaitingCatFinish = true;
      this.emu.setButtons(BTN_A);
    } else {
      this._awaitingCatFinish = true;
      this.pendingTap = BTN_A;
    }
  }

  pressButton(bit, btnEl = null) {
    if (!this.booted) return;
    this.audio.unlock();
    this._clearAutoTimer();

    if (bit === BTN_SLEEP) {
      this.hardReset();
      return;
    }

    if (bit === BTN_MODE && !this.emu.halted) {
      this.hardReset();
      return;
    }

    if (bit === BTN_MODE) {
      this.pauseAutoMode();
    } else if (bit !== BTN_UP) {
      this._awaitingCatFinish = true;
    }

    this.heldButtons |= bit;
    if (btnEl) btnEl.classList.add('is-pressed');

    if (this.emu.halted) {
      if (this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
      }
      this.emu.setButtons(this.heldButtons);
    } else {
      this.pendingTap = bit;
    }
  }

  releaseButton(bit, btnEl = null) {
    if (!this.booted) return;
    this.heldButtons &= ~bit;
    if (btnEl) btnEl.classList.remove('is-pressed');

    if (this.emu.halted && this.heldButtons === 0 && this.emu.p3Buttons !== 0xFF) {
      this.emu.setButtons(0);
      this.emu.run(200);
    }
  }

  tapButton(bit, hwBtnEl = null, chipEl = null) {
    if (!this.booted) return;
    this.audio.unlock();
    this._clearAutoTimer();
    if (bit !== BTN_UP && bit !== BTN_SLEEP && bit !== BTN_MODE) {
      this._awaitingCatFinish = true;
    }

    if (hwBtnEl) hwBtnEl.classList.add('is-pressed');
    if (chipEl) chipEl.classList.add('is-pressed');

    if (this.emu.halted) {
      if (this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
      }
      this.emu.setButtons(bit);
    } else {
      this.pendingTap = bit;
    }

    setTimeout(() => {
      if (hwBtnEl) hwBtnEl.classList.remove('is-pressed');
      if (chipEl) chipEl.classList.remove('is-pressed');
    }, 110);
  }

  hardReset() {
    if (!this.romBytes) return;
    this.audio.unlock();
    this._awaitingCatFinish = false;
    this.pauseAutoMode();
    this.heldButtons = 0;
    this.pendingTap = 0;
    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.audio.processEvents(this.emu.drainBuzzEvents(), this.speedMode);
    this._renderFrame();
  }

  /**
   * Load an exact (coatIdx, seed, tempMul) into LC8670 WRAM and press A.
   */
  loadSampleSeed(sample, opts = { scroll: true, unlockAudio: true }) {
    if (!this.romBytes) return;
    this._clearAutoTimer();
    if (opts.unlockAudio !== false) {
      this.audio.unlock();
      this.pauseAutoMode();
    }
    this._awaitingCatFinish = true;
    this.heldButtons = 0;
    this.pendingTap = 0;

    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.emu.drainBuzzEvents();

    this.emu.writeRamDirect(0, 0x5E, sample.seed & 0xFF);
    this.emu.writeRamDirect(0, 0x5F, (sample.seed >> 8) & 0xFF);
    this.emu.writeRamDirect(0, 0x60, sample.tempMul & 0xFF);
    this.emu.writeRamDirect(0, 0x61, sample.coatIdx & 0xFF);
    this.emu.writeRamDirect(0, 0x68, 0x00);

    this.emu.cycles = 0;
    this.emu.instrCount = 0;
    this.emu.mulCount = 0;
    this.emu.ldcCount = 0;
    this.emu.setButtons(BTN_A);

    document.querySelectorAll('.cat-seed-card').forEach((card) => {
      card.classList.toggle('is-active', card.dataset.seedId === sample.id);
    });

    if (opts.scroll !== false) {
      const hero = document.getElementById('live-vmu-stage');
      if (hero) {
        const rect = hero.getBoundingClientRect();
        if (rect.top < -120 || rect.top > window.innerHeight * 0.6) {
          hero.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      }
    }
  }

  _bindControls() {
    const btnMap = [
      ['btn-up', BTN_UP],
      ['btn-down', BTN_DOWN],
      ['btn-left', BTN_LEFT],
      ['btn-right', BTN_RIGHT],
      ['btn-a', BTN_A],
      ['btn-b', BTN_B],
      ['btn-mode', BTN_MODE],
      ['btn-sleep', BTN_SLEEP],
    ];

    for (const [id, bit] of btnMap) {
      const el = document.getElementById(id);
      if (!el) continue;
      el.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        el.setPointerCapture?.(e.pointerId);
        this.pressButton(bit, el);
      });
      const onUp = () => this.releaseButton(bit, el);
      el.addEventListener('pointerup', onUp);
      el.addEventListener('pointercancel', onUp);
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          this.pressButton(bit, el);
        }
      });
      el.addEventListener('keyup', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          this.releaseButton(bit, el);
        }
      });
    }

    // Directly tappable status chips mapped 1:1 to real LC8670 buttons
    const chipMap = [
      ['chip-coat', BTN_B, 'btn-b'],
      ['chip-temp', BTN_DOWN, 'btn-down'],
      ['chip-seed', BTN_RIGHT, 'btn-right'],
      ['chip-hud', BTN_UP, 'btn-up'],
    ];

    for (const [chipId, bit, hwId] of chipMap) {
      const chipEl = document.getElementById(chipId);
      const hwEl = document.getElementById(hwId);
      if (!chipEl) continue;
      chipEl.addEventListener('click', () => {
        this.tapButton(bit, hwEl, chipEl);
      });
    }

    // Global keyboard shortcuts
    const keyMap = {
      ArrowUp: [BTN_UP, 'btn-up'],
      ArrowDown: [BTN_DOWN, 'btn-down'],
      ArrowLeft: [BTN_LEFT, 'btn-left'],
      ArrowRight: [BTN_RIGHT, 'btn-right'],
      KeyZ: [BTN_A, 'btn-a'],
      KeyA: [BTN_A, 'btn-a'],
      KeyX: [BTN_B, 'btn-b'],
      KeyB: [BTN_B, 'btn-b'],
      KeyM: [BTN_MODE, 'btn-mode'],
    };

    window.addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      const entry = keyMap[e.code];
      if (!entry || e.repeat) return;
      if (e.code.startsWith('Arrow')) {
        const hero = document.getElementById('live-vmu-stage');
        if (hero && hero.getBoundingClientRect().bottom < 80) return;
        e.preventDefault();
      }
      const [bit, id] = entry;
      this.pressButton(bit, document.getElementById(id));
    });

    window.addEventListener('keyup', (e) => {
      const entry = keyMap[e.code];
      if (!entry) return;
      const [bit, id] = entry;
      this.releaseButton(bit, document.getElementById(id));
    });

    // Speed selector
    document.querySelectorAll('[data-speed]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const mode = btn.getAttribute('data-speed');
        if (!SPEED_PROFILES[mode]) return;
        this.speedMode = mode;
        this.cycleCarry = 0;
        document.querySelectorAll('[data-speed]').forEach((b) => {
          b.classList.toggle('is-active', b === btn);
        });
        if (this.speedNoteEl) {
          this.speedNoteEl.textContent = SPEED_PROFILES[mode].note;
        }
      });
    });

    // Color theme toggle (Light = Pearl VMU, Dark = Smoke VMU)
    this._initThemeToggle();

    // Auto-generation toggle
    if (this.autoBtn) {
      this.autoBtn.addEventListener('click', () => {
        this.toggleAutoMode();
      });
    }

    document.addEventListener('visibilitychange', () => {
      if (!this.booted) return;
      if (document.hidden) {
        this._clearAutoTimer();
      } else if (this.autoMode) {
        const app = this.emu.readAppState();
        if (app.romStatus === 2 && app.halted && !this.autoTimer) {
          this._scheduleAutoCat();
        }
      }
    });

    // Piezo Audio Mute toggle
    const muteBtn = document.getElementById('btn-audio-toggle');
    if (muteBtn) {
      muteBtn.addEventListener('click', () => {
        this.audio.unlock();
        const nextMuted = !this.audio.isMuted();
        this.audio.setMuted(nextMuted);
        muteBtn.classList.toggle('is-muted', nextMuted);
        muteBtn.setAttribute('aria-pressed', String(!nextMuted));
        muteBtn.querySelector('.audio-label').textContent = nextMuted ? 'Piezo OFF' : 'Piezo ON';
      });
    }
  }

  _initThemeToggle() {
    initThemeToggle({
      button: '#btn-theme-toggle',
      onChange: () => this.xray?.refreshTheme(),
    });
  }

  _renderSampleSeeds() {
    const grid = document.getElementById('sample-seeds-grid');
    if (!grid) return;
    grid.innerHTML = SAMPLE_CATS.map((s) => `
      <button type="button" class="cat-seed-card" data-seed-id="${s.id}">
        <div class="seed-card-top">
          <span class="seed-sub">${s.coat}</span>
          <span class="seed-meta"><code>0x${s.seed.toString(16).toUpperCase().padStart(4, '0')}</code> &middot; ${s.temp}</span>
        </div>
        <div class="cat-seed-lcd-wrap">
          <canvas class="cat-seed-canvas" data-preview-id="${s.id}" width="144" height="96" aria-hidden="true"></canvas>
        </div>
        <div class="cat-seed-caption">${s.caption}</div>
        <div class="seed-card-foot">
          <span class="seed-cta">Run on VMU &rarr;</span>
        </div>
      </button>
    `).join('');

    grid.querySelectorAll('.cat-seed-card').forEach((card) => {
      card.addEventListener('click', () => {
        const sample = SAMPLE_CATS.find((x) => x.id === card.dataset.seedId);
        if (sample) this.loadSampleSeed(sample, { scroll: true, unlockAudio: true });
      });
    });
  }

  _renderSampleSeedPreviews() {
    if (!this.emu.codebook) return;
    for (const s of SAMPLE_CATS) {
      const canvas = document.querySelector(`[data-preview-id="${s.id}"]`);
      if (!canvas) continue;
      const scale = 3;
      const w = 48 * scale;
      const h = 32 * scale;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      const ctx = canvas.getContext('2d');
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      ctx.fillStyle = '#9EB393';
      ctx.fillRect(0, 0, w, h);

      const cell = scale - 0.5;
      for (let p = 0; p < 24; p++) {
        const tr = Math.floor(p / 6);
        const tc = p % 6;
        const tb = this.emu.getTileBytes(s.tiles[p]);
        if (!tb) continue;
        for (let r = 0; r < 8; r++) {
          const byte = tb[r];
          const py = (tr * 8 + r) * scale;
          for (let c = 0; c < 8; c++) {
            const on = (byte & (0x80 >> c)) !== 0;
            ctx.fillStyle = on ? '#18261C' : '#92A788';
            ctx.fillRect((tc * 8 + c) * scale, py, cell, cell);
          }
        }
      }
    }
  }

  _tick(now) {
    const dtSec = Math.min(0.05, Math.max(0.001, (now - this.lastFrameTime) / 1000));
    this.lastFrameTime = now;

    if (this.booted) {
      const prof = SPEED_PROFILES[this.speedMode] || SPEED_PROFILES.turbo;
      this.emu.decayActivity(this.emu.halted ? 20 : 42);

      if (!this.emu.halted) {
        let budget;
        if (this.speedMode === 'turbo') {
          budget = prof.maxFrameCycles;
        } else {
          this.cycleCarry += dtSec * prof.cyclesPerSec;
          budget = Math.min(prof.maxFrameCycles * 2, Math.floor(this.cycleCarry));
          this.cycleCarry -= budget;
        }

        if (budget > 0) {
          const tStart = performance.now();
          let ran = 0;
          const chunk = Math.min(budget, 80_000);
          while (ran < budget && !this.emu.halted) {
            const stepBudget = Math.min(chunk, budget - ran);
            const cBefore = this.emu.cycles;
            this.emu.run(stepBudget);
            ran += this.emu.cycles - cBefore;
            if (performance.now() - tStart >= prof.maxWallMs) break;
          }
        }
      }

      if (this.emu.halted && this.heldButtons === 0 && this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
      }

      if (this.emu.halted && this.pendingTap) {
        const nextBit = this.pendingTap;
        this.pendingTap = 0;
        if (this.emu.p3Buttons !== 0xFF) {
          this.emu.setButtons(0);
          this.emu.run(200);
        }
        this.emu.setButtons(nextBit);
      }

      const buzz = this.emu.drainBuzzEvents();
      if (buzz.length > 0) {
        this.audio.processEvents(buzz, this.speedMode);
      }

      this._renderFrame();
    }

    requestAnimationFrame((t) => this._tick(t));
  }

  _renderFrame() {
    this._renderLcd();
    this._renderIcons();
    this._renderStateStrip();
    this.xray.render(this.emu);
    this.explainer?.updateLiveCatPixels(this.lcdPixels);
  }

  _renderLcd() {
    const px = this.emu.getLcdPixels(this.lcdPixels);
    const ctx = this.lcdCtx;
    const s = this.lcdScale;
    const w = 48 * s;
    const h = 32 * s;

    ctx.fillStyle = '#9EB393';
    ctx.fillRect(0, 0, w, h);

    const cell = s - 1;
    ctx.fillStyle = '#92A788';
    for (let y = 0; y < 32; y++) {
      const py = y * s;
      const rowOff = y * 48;
      for (let x = 0; x < 48; x++) {
        if (!px[rowOff + x]) {
          ctx.fillRect(x * s, py, cell, cell);
        }
      }
    }

    ctx.fillStyle = '#18261C';
    for (let y = 0; y < 32; y++) {
      const py = y * s;
      const rowOff = y * 48;
      for (let x = 0; x < 48; x++) {
        if (px[rowOff + x]) {
          ctx.fillRect(x * s, py, cell, cell);
        }
      }
    }
  }

  _renderIcons() {
    const icons = this.emu.getIcons();
    this.iconEls.file?.classList.toggle('is-lit', icons.file);
    this.iconEls.game?.classList.toggle('is-lit', icons.game);
    this.iconEls.clock?.classList.toggle('is-lit', icons.clock);
    this.iconEls.flash?.classList.toggle('is-lit', icons.flash);
  }

  _renderStateStrip() {
    const app = this.emu.readAppState();
    if (this.stateStripEls.coat) this.stateStripEls.coat.textContent = app.coatName;
    if (this.stateStripEls.seed) {
      this.stateStripEls.seed.textContent = `0x${app.seed.toString(16).toUpperCase().padStart(4, '0')}`;
    }
    if (this.stateStripEls.temp) this.stateStripEls.temp.textContent = app.tempLabel;
    if (this.stateStripEls.hud) this.stateStripEls.hud.textContent = app.hudOn ? 'ON' : 'OFF';

    if (app.romStatus === 1 && !app.halted) {
      this._awaitingCatFinish = true;
      this._setStatus(`Tile ${app.tilePos + 1}/24 · L${app.curLayer + 1}`, 'busy');
    } else if (app.romStatus === 0) {
      this._awaitingCatFinish = false;
      this._setStatus('Press A', 'ready');
    } else {
      if (this._awaitingCatFinish) {
        this._awaitingCatFinish = false;
        if (this.autoMode) this._scheduleAutoCat();
      }
      this._setStatus(`${app.coatFull} · 24/24`, 'ready');
    }
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const app = new VMUCatApp();
  app.boot();
});
