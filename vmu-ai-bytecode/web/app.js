/**
 * Interactive controller for VMU CODE — 512-Byte Dreamcast VMU Shader & Piezo Bytebeat Coder.
 *
 * Boots `rom/out/vmu_bytecode.vms` on the Sanyo LC8670 emulator, drives live
 * 48×32 sub-pixel Bayer LCD rendering and continuous Web Audio Timer-1 piezo
 * Bytebeat synthesis, wires VMU buttons + tappable Vibe/Seed/View/Sound chips +
 * keyboard shortcuts + live 512-byte WRAM X-Ray + Visual Pipeline & Assembly Tour.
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
import { WramXrayView } from './wram_xray.js';
import { initVisualExplainer } from './explainer.js';
import { createVmuCodeTour } from './code_tour.js';

// Verified presets directly reproducible from vmu_bytecode.vms
const SAMPLE_SHADERS = [
  {
    id: 'plasma_0101',
    vibeIdx: 0,
    vibe: 'PLASMA',
    seed: 0x0101,
    tempMul: 2,
    len: 15,
    asm: 'DIST SHR1 T SHR1 ADD SIN X K7 MUL Y SHL2 ADD SIN SUB HALT',
  },
  {
    id: 'radar_0101',
    vibeIdx: 1,
    vibe: 'RADAR',
    seed: 0x0101,
    tempMul: 2,
    len: 14,
    asm: 'ANG K2 MUL T SHL1 SUB SIN DIST SHR1 T ADD XOR SIN HALT',
  },
  {
    id: 'waves_0101',
    vibeIdx: 2,
    vibe: 'WAVES',
    seed: 0x0101,
    tempMul: 2,
    len: 15,
    asm: 'Y SHL1 T SHL2 SUB SIN SHR1 X SHL2 SHL1 SUB T SUB SIN HALT',
  },
  {
    id: 'matrix_0101',
    vibeIdx: 3,
    vibe: 'MATRIX',
    seed: 0x0101,
    tempMul: 2,
    len: 15,
    asm: 'CX K7 MUL T SHL1 SUB CY SHL2 T SHL2 SUB OR K4 MUL HALT',
  },
  {
    id: 'plasma_0000',
    vibeIdx: 0,
    vibe: 'PLASMA',
    seed: 0x0000,
    tempMul: 2,
    len: 16,
    asm: 'X SHL2 SHL1 T SHL1 ADD SIN Y SHL2 SWAP SUB SIN DUP SIN SUB HALT',
  },
  {
    id: 'radar_0202',
    vibeIdx: 1,
    vibe: 'RADAR',
    seed: 0x0202,
    tempMul: 2,
    len: 14,
    asm: 'DIST T SHR1 SUB SIN ANG K2 MUL T SHL1 ADD SIN SUB HALT',
  },
  {
    id: 'waves_0202',
    vibeIdx: 2,
    vibe: 'WAVES',
    seed: 0x0202,
    tempMul: 2,
    len: 12,
    asm: 'X SHL2 T SHL1 ADD SIN Y K7 MUL SUB SIN HALT',
  },
  {
    id: 'matrix_cafe',
    vibeIdx: 3,
    vibe: 'MATRIX',
    seed: 0xCAFE,
    tempMul: 2,
    len: 12,
    asm: 'X SHL2 Y SHL2 MUL T K7 MUL XOR K3 MUL HALT',
  },
];

// Speed profiles: LC8670 cycles per second (Turbo paces live shader at ~12 FPS)
const SPEED_PROFILES = {
  '600khz': {
    label: '600 kHz',
    cyclesPerSec: 100_000,
    maxFrameCycles: 2_500,
    maxWallMs: 8,
    note: 'battery clock (~15 s/op)',
  },
  '6mhz': {
    label: '6 MHz',
    cyclesPerSec: 1_000_000,
    maxFrameCycles: 25_000,
    maxWallMs: 10,
    note: 'docked clock (~3.5 FPS)',
  },
  'turbo': {
    label: 'Turbo',
    cyclesPerSec: 100_000_000,
    maxGenCycles: 1_550_000, // ~1 opcode per animation frame during codegen
    shaderFrameMs: 84,       // ~12 FPS Bayer animation & chiptune tempo
    maxWallMs: 12,
    note: 'fast codegen + 12 FPS VM',
  },
};

class VMUCodeApp {
  constructor() {
    this.emu = new LC8670();
    this.audio = new VMUPiezoAudio();
    this.romBytes = null;
    this.speedMode = 'turbo';
    this.lcdPixels = new Uint8Array(48 * 32);

    // Real Port-3 button state management (supports held buttons + crisp single taps)
    this.heldButtons = 0;
    this.activeTapBit = 0;
    this.queuedTapBit = 0;
    this.booted = false;
    this.lastFrameTime = 0;
    this.lastShaderStepTime = 0;
    this.cycleCarry = 0;

    // DOM refs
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
    this.audioToggleBtn = document.getElementById('btn-audio-toggle');
    this.stateStripEls = {
      vibe: document.getElementById('st-vibe'),
      seed: document.getElementById('st-seed'),
      view: document.getElementById('st-view'),
      sound: document.getElementById('st-sound'),
    };

    this.xray = new WramXrayView({
      canvasB0: document.getElementById('wram-bank0'),
      canvasB1: document.getElementById('wram-bank1'),
      inspectEl: document.getElementById('wram-inspect-bar'),
      progEl: document.getElementById('prog-buf-grid'),
      progMetaEl: document.getElementById('prog-buf-meta'),
      vmStripEl: document.getElementById('vm-piezo-strip'),
      topkEl: document.getElementById('topk-list'),
      audio: this.audio,
      telemetryEls: {
        cycles: document.getElementById('tel-cycles'),
        mul: document.getElementById('tel-mul'),
        ldc: document.getElementById('tel-ldc'),
        wram: document.getElementById('tel-wram'),
        pc: document.getElementById('tel-pc'),
        stage: document.getElementById('tel-stage'),
      },
    });

    this._initLcdCanvas();
    this._bindControls();
    this._renderSampleShaders();

    this.explainer = initVisualExplainer(document.getElementById('visual-explainer'), {
      audio: this.audio,
      getLiveProgram: () => {
        const app = this.emu.readAppState();
        const prog = this.emu.readProgram();
        return { vibeName: app.vibeName, seed: app.seed, ops: prog.ops };
      },
    });
    this.codeTour = createVmuCodeTour(document.getElementById('code-tour-root'), {
      audio: this.audio,
    });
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
      const res = await fetch('./rom/out/vmu_bytecode.vms');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      this.romBytes = new Uint8Array(buf);
      this.emu.loadRom(this.romBytes);

      // Run through cold boot splash (~18k cycles)
      this.emu.run(500_000);
      this.emu.drainBuzzEvents();
      this.booted = true;

      const meta = this.emu.weightsMeta;
      this.explainer?.attachRom(this.romBytes, meta);
      this.codeTour?.attachRom(this.romBytes, meta);
      if (this.romMetaEl && meta) {
        this.romMetaEl.innerHTML =
          `<code>vmu_bytecode.vms</code> &middot; 32 KB &middot; ${meta.L}-layer MinGRU + ${meta.mOut}-op Stack-VM`;
      }

      this._setStatus('Press A', 'ready');
      this._renderFrame();
      this.lastFrameTime = performance.now();
      this.lastShaderStepTime = this.lastFrameTime;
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

  _syncAudioButtonUi() {
    const app = this.emu.readAppState();
    const muted = this.audio.isMuted() || app.muteFlag;
    if (this.audioToggleBtn) {
      this.audioToggleBtn.classList.toggle('is-muted', muted);
      this.audioToggleBtn.setAttribute('aria-pressed', String(!muted));
      const lbl = this.audioToggleBtn.querySelector('.audio-label');
      if (lbl) lbl.textContent = muted ? 'Piezo OFF' : 'Piezo ON';
    }
  }

  /**
   * Press a real hardware Port-3 button on the LC8670.
   */
  pressButton(bit, btnEl = null) {
    if (!this.booted) return;
    this.audio.unlock();

    if (bit === BTN_SLEEP) {
      this.hardReset();
      return;
    }

    if (bit === BTN_MODE && this.emu.readRam(0, 0x68) === 1) {
      this.hardReset();
      return;
    }

    // If user hits Down to unmute ROM while browser audio was muted, unmute browser audio too
    if (bit === BTN_DOWN && this.audio.isMuted()) {
      this.audio.setMuted(false);
    }

    this.heldButtons |= bit;
    if (btnEl) btnEl.classList.add('is-pressed');

    if (this.emu.readRam(0, 0x68) === 1) {
      // Currently mid-generation: queue button so it fires cleanly as soon as generation ends
      this.queuedTapBit = bit;
      return;
    }

    this._applyButtonPress(bit);
  }

  releaseButton(bit, btnEl = null) {
    if (!this.booted) return;
    this.heldButtons &= ~bit;
    if (btnEl) btnEl.classList.remove('is-pressed');

    // Only release P3 immediately if LC8670 has already latched the press in PREV_P3
    if (this.activeTapBit === 0) {
      this.emu.setButtons(this.heldButtons);
      if (this.emu.halted && this.heldButtons === 0) {
        this.emu.run(200);
      }
    }
  }

  /**
   * Send a clean momentary hardware tap (used by the tappable Vibe/Seed/View/Sound chips).
   */
  tapButton(bit, hwBtnEl = null, chipEl = null) {
    if (!this.booted) return;
    this.audio.unlock();

    if (bit === BTN_DOWN && this.audio.isMuted()) {
      this.audio.setMuted(false);
      // If ROM itself was already unmuted, just restoring browser sound is enough
      if (this.emu.readRam(0, 0x69) === 0) {
        this._syncAudioButtonUi();
        return;
      }
    }

    if (hwBtnEl) hwBtnEl.classList.add('is-pressed');
    if (chipEl) chipEl.classList.add('is-pressed');

    if (this.emu.readRam(0, 0x68) === 1) {
      this.queuedTapBit = bit;
    } else {
      this._applyButtonPress(bit);
    }

    setTimeout(() => {
      if (hwBtnEl) hwBtnEl.classList.remove('is-pressed');
      if (chipEl) chipEl.classList.remove('is-pressed');
    }, 110);
  }

  _applyButtonPress(bit) {
    // Ensure PREV_P3 is released (0xFF) before presenting a new rising edge
    if (this.emu.readRam(0, 0x67) !== 0xFF) {
      this.emu.p3Buttons = 0xFF;
      this.emu.halted = 0;
      this.emu.run(400);
    }
    this.activeTapBit = bit;
    this.emu.setButtons(this.heldButtons | bit);

    // Step immediately through poll_buttons so even 1 ms clicks register cleanly
    const statusBefore = this.emu.readRam(0, 0x68);
    if (this.speedMode === 'turbo' && statusBefore !== 1) {
      this.emu.run(600);
      if (this.emu.readRam(0, 0x67) === ((~(this.heldButtons | bit)) & 0xFF)) {
        this.activeTapBit = 0;
        this.emu.setButtons(this.heldButtons);
        if (this.emu.halted && this.heldButtons === 0) {
          this.emu.run(300);
        }
      }
      this.lastShaderStepTime = 0;
      this._renderFrame();
    }
  }

  hardReset() {
    if (!this.romBytes) return;
    this.audio.unlock();
    this.audio.silenceBytebeat();
    this.heldButtons = 0;
    this.activeTapBit = 0;
    this.queuedTapBit = 0;
    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.audio.processEvents(this.emu.drainBuzzEvents(), this.speedMode);
    this._renderFrame();
  }

  /**
   * Load an exact (vibeIdx, seed, tempMul) preset straight into LC8670 WRAM and press A.
   */
  loadSampleShader(sample) {
    if (!this.romBytes) return;
    this.audio.unlock();
    this.audio.silenceBytebeat();
    this.heldButtons = 0;
    this.activeTapBit = 0;
    this.queuedTapBit = 0;

    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.emu.drainBuzzEvents();

    // Write seed, temp, vibe directly into Bank 0 WRAM while sitting on boot splash
    this.emu.writeRamDirect(0, 0x5E, sample.seed & 0xFF);
    this.emu.writeRamDirect(0, 0x5F, (sample.seed >> 8) & 0xFF);
    this.emu.writeRamDirect(0, 0x60, sample.tempMul & 0xFF);
    this.emu.writeRamDirect(0, 0x61, sample.vibeIdx & 0x03);
    this.emu.writeRamDirect(0, 0x68, 0x00);

    this.emu.cycles = 0;
    this.emu.instrCount = 0;
    this.emu.mulCount = 0;
    this.emu.ldcCount = 0;
    this.activeTapBit = BTN_A;
    this.emu.setButtons(BTN_A);

    document.querySelectorAll('.seed-card').forEach((card) => {
      card.classList.toggle('is-active', card.dataset.seedId === sample.id);
    });

    const hero = document.getElementById('live-vmu-stage');
    if (hero) {
      const rect = hero.getBoundingClientRect();
      if (rect.top < -120 || rect.top > window.innerHeight * 0.6) {
        hero.scrollIntoView({ behavior: 'smooth', block: 'start' });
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

    // Directly tappable Vibe / Seed / View / Sound readout chips
    const chipMap = [
      ['chip-vibe', BTN_B, 'btn-b'],
      ['chip-seed', BTN_RIGHT, 'btn-right'],
      ['chip-view', BTN_UP, 'btn-up'],
      ['chip-sound', BTN_DOWN, 'btn-down'],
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

    // Top Piezo Audio toggle button
    if (this.audioToggleBtn) {
      this.audioToggleBtn.addEventListener('click', () => {
        this.audio.unlock();
        const app = this.emu.readAppState();
        const currentlyMuted = this.audio.isMuted() || app.muteFlag;
        if (currentlyMuted) {
          this.audio.setMuted(false);
          if (app.muteFlag) {
            // Unmute ROM's MUTE_FLAG too via real Down tap
            this.tapButton(BTN_DOWN, document.getElementById('btn-down'));
          }
        } else {
          this.audio.setMuted(true);
        }
        this._syncAudioButtonUi();
      });
    }
  }

  _initThemeToggle() {
    const btn = document.getElementById('btn-theme-toggle');
    const mql = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

    const getSaved = () => {
      try {
        const v = localStorage.getItem('anach-theme');
        return v === 'light' || v === 'dark' ? v : null;
      } catch (_) {
        return null;
      }
    };

    const applyTheme = (theme, persist) => {
      document.documentElement.dataset.theme = theme;
      if (persist) {
        try {
          localStorage.setItem('anach-theme', theme);
        } catch (_) {}
      }
      if (btn) {
        const isDark = theme === 'dark';
        btn.setAttribute('aria-label', isDark ? 'Switch to light mode' : 'Switch to dark mode');
        btn.setAttribute('aria-pressed', String(isDark));
        const lbl = btn.querySelector('.theme-toggle-label');
        if (lbl) lbl.textContent = isDark ? 'Light' : 'Dark';
      }
      this.xray?.refreshTheme();
    };

    const initial =
      document.documentElement.dataset.theme === 'dark' ||
      document.documentElement.dataset.theme === 'light'
        ? document.documentElement.dataset.theme
        : (getSaved() || (mql && mql.matches ? 'dark' : 'light'));
    applyTheme(initial, false);

    if (btn) {
      btn.addEventListener('click', () => {
        const cur = document.documentElement.dataset.theme === 'dark' ? 'dark' : 'light';
        applyTheme(cur === 'dark' ? 'light' : 'dark', true);
      });
    }

    if (mql && typeof mql.addEventListener === 'function') {
      mql.addEventListener('change', (e) => {
        if (!getSaved()) {
          applyTheme(e.matches ? 'dark' : 'light', false);
        }
      });
    }
  }

  _renderSampleShaders() {
    const grid = document.getElementById('sample-shaders-grid');
    if (!grid) return;
    grid.innerHTML = SAMPLE_SHADERS.map((s) => `
      <button type="button" class="seed-card" data-seed-id="${s.id}">
        <div class="seed-card-top">
          <span class="seed-sub vibe-${s.vibe.toLowerCase()}">${s.vibe}</span>
          <span class="seed-meta"><code>0x${s.seed.toString(16).toUpperCase().padStart(4, '0')}</code> &middot; ${s.len} B</span>
        </div>
        <div class="seed-preview seed-code">${s.asm}</div>
        <div class="seed-card-foot">
          <span class="seed-cta">Run on VMU &rarr;</span>
        </div>
      </button>
    `).join('');

    grid.querySelectorAll('.seed-card').forEach((card) => {
      card.addEventListener('click', () => {
        const sample = SAMPLE_SHADERS.find((x) => x.id === card.dataset.seedId);
        if (sample) this.loadSampleShader(sample);
      });
    });
  }

  _tick(now) {
    const dtSec = Math.min(0.05, Math.max(0.001, (now - this.lastFrameTime) / 1000));
    this.lastFrameTime = now;

    if (this.booted) {
      const prof = SPEED_PROFILES[this.speedMode] || SPEED_PROFILES.turbo;
      const romStatus = this.emu.readRam(0, 0x68);
      this.emu.decayActivity(this.emu.halted ? 20 : 38);

      if (!this.emu.halted) {
        if (this.speedMode === 'turbo' && romStatus === 2 && this.emu.hooks) {
          // Pace live Bayer shader & Bytebeat cleanly at ~12 FPS
          if (now - this.lastShaderStepTime >= prof.shaderFrameMs) {
            this.lastShaderStepTime = now;
            this.emu.run(600_000, this.emu.hooks.frameDoneHook);
          }
        } else {
          let budget;
          if (this.speedMode === 'turbo') {
            budget = prof.maxGenCycles;
          } else {
            this.cycleCarry += dtSec * prof.cyclesPerSec;
            budget = Math.min(prof.maxFrameCycles * 2, Math.floor(this.cycleCarry));
            this.cycleCarry -= budget;
          }

          if (budget > 0) {
            const tStart = performance.now();
            let ran = 0;
            const chunk = Math.min(budget, 80_000);
            const stopAt = (this.speedMode === 'turbo' && this.emu.hooks)
              ? this.emu.hooks.frameDoneHook
              : 0x10000;
            while (ran < budget && !this.emu.halted) {
              const stepBudget = Math.min(chunk, budget - ran);
              const cBefore = this.emu.cycles;
              const hit = this.emu.run(stepBudget, stopAt);
              ran += this.emu.cycles - cBefore;
              if (hit === 1) {
                this.lastShaderStepTime = now;
                break;
              }
              if (performance.now() - tStart >= prof.maxWallMs) break;
            }
          }
        }
      }

      // Release momentary tap the instant poll_buttons has latched it in PREV_P3
      if (this.activeTapBit) {
        const expectedPrev = (~(this.heldButtons | this.activeTapBit)) & 0xFF;
        if (this.emu.readRam(0, 0x67) === expectedPrev || this.emu.halted) {
          this.activeTapBit = 0;
          this.emu.setButtons(this.heldButtons);
          if (this.emu.halted && this.heldButtons === 0) {
            this.emu.run(200);
          }
        }
      } else if (this.emu.halted && this.heldButtons === 0 && (this.emu.p3Buttons !== 0xFF || this.emu.readRam(0, 0x67) !== 0xFF)) {
        this.emu.p3Buttons = 0xFF;
        this.emu.halted = 0;
        this.emu.run(300);
      }

      // Deliver any button tap queued while the LLM was mid-generation
      const newStatus = this.emu.readRam(0, 0x68);
      if (this.queuedTapBit && newStatus !== 1 && this.activeTapBit === 0) {
        const bit = this.queuedTapBit;
        this.queuedTapBit = 0;
        this._applyButtonPress(bit, true);
      }

      // Drive discrete hardware piezo blips AND continuous Timer-1 Bytebeat oscillator
      const buzz = this.emu.drainBuzzEvents();
      if (buzz.length > 0) {
        this.audio.processEvents(buzz, this.speedMode);
      }
      const app = this.emu.readAppState();
      const continuousOn = app.romStatus === 2 && app.t1On && !app.muteFlag;
      this.audio.syncContinuousBytebeat(continuousOn, app.t1lrLive || app.vmT1lr);

      this._renderFrame();
    }

    requestAnimationFrame((t) => this._tick(t));
  }

  _renderFrame() {
    this._renderLcd();
    this._renderIcons();
    this._renderStateStrip();
    this.xray.render(this.emu);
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
    if (this.stateStripEls.vibe) this.stateStripEls.vibe.textContent = app.vibeName;
    if (this.stateStripEls.seed) {
      this.stateStripEls.seed.textContent = `0x${app.seed.toString(16).toUpperCase().padStart(4, '0')}`;
    }
    if (this.stateStripEls.view) {
      this.stateStripEls.view.textContent =
        app.romStatus === 2 ? 'SHADER' :
        app.romStatus === 3 ? 'CODE' :
        app.romStatus === 1 ? 'WRITING' : 'SPLASH';
    }
    if (this.stateStripEls.sound) {
      const muted = this.audio.isMuted() || app.muteFlag;
      this.stateStripEls.sound.textContent = muted ? 'MUTE' : 'ON';
    }

    this._syncAudioButtonUi();

    if (app.romStatus === 1) {
      this._setStatus(`Writing Op ${app.genStep} · L${app.curLayer + 1}`, 'busy');
    } else if (app.romStatus === 2) {
      this._setStatus(`Live · ${app.progLen}B · t=${app.vmT}`, 'live');
    } else if (app.romStatus === 3) {
      this._setStatus(`Disasm · ${app.progLen}B`, 'ready');
    } else {
      this._setStatus('Press A', 'ready');
    }
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const app = new VMUCodeApp();
  app.boot();
  window.__vmuCodeApp = app;
});
