/**
 * Interactive controller for r/VMU.
 *
 * Boots `vmu_ssm.vms` on the Sanyo LC8670 emulator, renders the 48×32 olive LCD
 * and hardware status icons, wires VMU buttons + tappable status chips + keyboard
 * shortcuts + piezo audio + live 512-byte RAM X-Ray.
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
import { initTrainingPipeline, initExperimentExplorer, renderArchitectureDiagram } from './charts.js';
import { initVisualExplainer } from './explainer.js';
import { createVmuCodeTour } from './code_tour.js';

// Curated verified VSSM v4.0 sample seeds across all subreddits and temperatures
const SAMPLE_SEEDS = [
  {
    id: 'askred_song',
    subIdx: 0,
    sub: 'r/ASKRED',
    seed: 0x295C,
    tempMul: 2,
    temp: 'BAL',
    preview: 'WHAT IS YOUR / FAVORITE / SONG OF YOUR / LIFE?',
  },
  {
    id: 'aita_mom',
    subIdx: 1,
    sub: 'r/AITA',
    seed: 0xCAFE,
    tempMul: 4,
    temp: 'CALM',
    preview: 'AITA FOR / BEING UPSET / AT MY MOM?',
  },
  {
    id: 'eli5_sleep',
    subIdx: 2,
    sub: 'r/ELI5',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    preview: 'WHY DOES / SLEEP BRAIN / WORK?',
  },
  {
    id: 'dadjok_micro',
    subIdx: 3,
    sub: 'r/DADJOK',
    seed: 0x730D,
    tempMul: 2,
    temp: 'BAL',
    preview: 'WHAT DO YOU / CALL A / TATTOO TO / MICROWAVE?',
  },
  {
    id: 'askred_life',
    subIdx: 0,
    sub: 'r/ASKRED',
    seed: 0xCAFE,
    tempMul: 4,
    temp: 'CALM',
    preview: 'WHAT WOULD / YOU DO WITH / YOUR LIFE?',
  },
  {
    id: 'aita_moon',
    subIdx: 1,
    sub: 'r/AITA',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    preview: 'AITA FOR / BEING MAD TO / THE MOON?',
  },
  {
    id: 'dadjok_plane',
    subIdx: 3,
    sub: 'r/DADJOK',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    preview: 'MY DAD IS / FAST FROM AN / AIRPLANE',
  },
  {
    id: 'any_face',
    subIdx: 4,
    sub: 'r/ALL',
    seed: 0xFACE,
    tempMul: 4,
    temp: 'CALM',
    preview: 'AITA FOR / SPEAKING UP / WITH MY / FRIEND',
  },
];

// Speed profiles: LC8670 cycles executed per 60 Hz animation frame (VSSM v4.0: ~3.79M cyc/tok)
const SPEED_PROFILES = {
  '600khz': {
    label: '600 kHz',
    cyclesPerSec: 100_000,   // 600 kHz RC / 6 = 100 kHz cycle rate
    maxFrameCycles: 1_667,
    maxWallMs: 8,
    note: '~38 s/token (battery)',
  },
  '6mhz': {
    label: '6 MHz',
    cyclesPerSec: 1_000_000, // 6 MHz controller clock / 6 = 1 MHz
    maxFrameCycles: 16_667,
    maxWallMs: 10,
    note: '~3.8 s/token (docked)',
  },
  'turbo': {
    label: 'Turbo',
    cyclesPerSec: 100_000_000,
    maxFrameCycles: 1_900_000,
    maxWallMs: 14,
    note: '~50 ms/token',
  },
};

class VMULiveApp {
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
    this.lastGenStep = 0;
    this.transcriptText = '';

    // DOM references
    this.lcdCanvas = document.getElementById('vmu-lcd-canvas');
    this.lcdCtx = this.lcdCanvas.getContext('2d');
    this.transcriptTextEl = document.getElementById('vmu-transcript-text');
    this.transcriptMetaEl = document.getElementById('vmu-transcript-meta');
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
      sub: document.getElementById('st-sub'),
      seed: document.getElementById('st-seed'),
      temp: document.getElementById('st-temp'),
      karma: document.getElementById('st-karma'),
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
    this._renderSampleSeeds();
    this.explainer = initVisualExplainer(document.getElementById('visual-explainer'), {
      getLiveHeadline: () => ({
        sub: this.emu.readAppState().subName,
        text: this.transcriptText.trim(),
      }),
    });
    this.codeTour = createVmuCodeTour(document.getElementById('code-tour-root'));
    this._bindArchTabs();
    renderArchitectureDiagram(document.getElementById('arch-diagram-wrap'));
    initTrainingPipeline(document.getElementById('training-pipeline'));
    initExperimentExplorer(document.getElementById('experiment-explorer'));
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
    // 48×32 crisp pixel matrix at 5× scale (240×160 logical pixels)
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
      const res = await fetch('./rom/out/vmu_ssm.vms');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      this.romBytes = new Uint8Array(buf);
      this.emu.loadRom(this.romBytes);

      // Run through cold boot splash (~15k cycles = <1 ms)
      this.emu.run(500_000);
      this.emu.drainBuzzEvents();
      this.booted = true;

      const meta = this.emu.weightsMeta;
      this.explainer?.attachRom(this.romBytes, meta);
      this.codeTour?.attachRom(this.romBytes);
      if (this.romMetaEl && meta) {
        const kb = Math.round(this.romBytes.length / 1024);
        this.romMetaEl.innerHTML =
          `<code>vmu_ssm.vms</code> &middot; ${kb} KB (v${meta.ver}.0) &middot; ${meta.L}-layer ALL-INT4 MinGRU &middot; ${meta.V}-token vocab`;
      }

      this._setStatus('Press A', 'ready');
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

  /**
   * Press a real hardware Port 3 button on the LC8670.
   */
  pressButton(bit, btnEl = null) {
    if (!this.booted) return;
    this.audio.unlock();

    if (bit === BTN_SLEEP) {
      this.hardReset();
      return;
    }

    if (bit === BTN_MODE && !this.emu.halted) {
      this.hardReset();
      return;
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

  /**
   * Send a clean button tap (used by the directly tappable status chips).
   * Mirrors the press onto the matching VMU hardware button for tactile feedback.
   */
  tapButton(bit, hwBtnEl = null, chipEl = null) {
    if (!this.booted) return;
    this.audio.unlock();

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
    this.heldButtons = 0;
    this.pendingTap = 0;
    this.lastGenStep = 0;
    this.transcriptText = '';
    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.audio.processEvents(this.emu.drainBuzzEvents(), this.speedMode);
    this._renderFrame();
  }

  /**
   * Load an exact (subIdx, seed, tempMul) into LC8670 WRAM and press A.
   */
  loadSampleSeed(sample) {
    if (!this.romBytes) return;
    this.audio.unlock();
    this.heldButtons = 0;
    this.pendingTap = 0;
    this.lastGenStep = 0;
    this.transcriptText = '';

    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.emu.drainBuzzEvents();

    this.emu.writeRamDirect(0, 0x5E, sample.seed & 0xFF);
    this.emu.writeRamDirect(0, 0x5F, (sample.seed >> 8) & 0xFF);
    this.emu.writeRamDirect(0, 0x60, sample.tempMul & 0xFF);
    this.emu.writeRamDirect(0, 0x61, sample.subIdx & 0xFF);
    this.emu.writeRamDirect(0, 0x68, 0x00);

    this.emu.cycles = 0;
    this.emu.instrCount = 0;
    this.emu.mulCount = 0;
    this.emu.ldcCount = 0;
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
    // Hardware VMU buttons (pointer events for mouse + touch)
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
      ['chip-sub', BTN_B, 'btn-b'],
      ['chip-temp', BTN_DOWN, 'btn-down'],
      ['chip-seed', BTN_RIGHT, 'btn-right'],
      ['chip-karma', BTN_UP, 'btn-up'],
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
    grid.innerHTML = SAMPLE_SEEDS.map((s) => `
      <button type="button" class="seed-card" data-seed-id="${s.id}">
        <div class="seed-card-top">
          <span class="seed-sub">${s.sub}</span>
          <span class="seed-meta"><code>0x${s.seed.toString(16).toUpperCase().padStart(4, '0')}</code> &middot; ${s.temp}</span>
        </div>
        <div class="seed-preview">${s.preview.replace(/ \/ /g, '<br>')}</div>
        <div class="seed-card-foot">
          <span class="seed-cta">Load in VMU &rarr;</span>
        </div>
      </button>
    `).join('');

    grid.querySelectorAll('.seed-card').forEach((card) => {
      card.addEventListener('click', () => {
        const sample = SAMPLE_SEEDS.find((x) => x.id === card.dataset.seedId);
        if (sample) this.loadSampleSeed(sample);
      });
    });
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
            this._syncTranscript();
            ran += this.emu.cycles - cBefore;
            if (performance.now() - tStart >= prof.maxWallMs) break;
          }
        }
      }

      // Cleanly latch button release once CPU halts at main_idle_loop
      if (this.emu.halted && this.heldButtons === 0 && this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
      }

      // Deliver any tap queued during generation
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

  _syncTranscript() {
    const romStatus = this.emu.ram[0x68];
    const genStep = this.emu.ram[0x63];
    if (romStatus === 0) {
      this.transcriptText = '';
      this.lastGenStep = 0;
      return;
    }
    if (genStep < this.lastGenStep) {
      this.transcriptText = '';
      this.lastGenStep = 0;
    }
    if (genStep > this.lastGenStep) {
      this.lastGenStep = genStep;
      const curTok = this.emu.ram[0x62] | (this.emu.ram[0xA4] << 8);
      if (curTok !== 1 && this.transcriptText.length < 192) {
        const piece = this.emu.vocab[curTok];
        if (piece) {
          const clean = piece.replace(/␣/g, ' ').replace(/\\n/g, ' ').replace(/\n/g, ' ');
          this.transcriptText = (this.transcriptText + clean).slice(0, 192);
        }
      }
    }
  }

  _renderFrame() {
    this._syncTranscript();
    this._renderLcd();
    this._renderIcons();
    this._renderStateStrip();
    this._renderTranscript();
    this.xray.render(this.emu);
  }

  _renderTranscript() {
    if (!this.transcriptTextEl) return;
    const romStatus = this.emu.ram[0x68];
    const streaming = romStatus === 1 && !this.emu.halted;
    const text = this.transcriptText;

    if (romStatus === 0 && !text) {
      this.transcriptTextEl.textContent = 'Press A to generate a post…';
      this.transcriptTextEl.classList.add('is-empty');
      this.transcriptTextEl.classList.remove('is-streaming');
      if (this.transcriptMetaEl) this.transcriptMetaEl.textContent = '0 chars';
      return;
    }

    this.transcriptTextEl.classList.remove('is-empty');
    this.transcriptTextEl.classList.toggle('is-streaming', streaming);
    if (this.transcriptTextEl.textContent !== text) {
      this.transcriptTextEl.textContent = text;
      this.transcriptTextEl.scrollTop = this.transcriptTextEl.scrollHeight;
    }
    if (this.transcriptMetaEl) {
      const scrolled = text.length > 48 ? ' · scrolled' : '';
      this.transcriptMetaEl.textContent = `${text.length} chars${scrolled}`;
    }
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
    if (this.stateStripEls.sub) this.stateStripEls.sub.textContent = app.subName;
    if (this.stateStripEls.seed) {
      this.stateStripEls.seed.textContent = `0x${app.seed.toString(16).toUpperCase().padStart(4, '0')}`;
    }
    if (this.stateStripEls.temp) this.stateStripEls.temp.textContent = app.tempLabel;
    if (this.stateStripEls.karma) this.stateStripEls.karma.textContent = `^${app.karma}`;

    if (app.romStatus === 1 && !app.halted) {
      this._setStatus(`Layer ${app.curLayer + 1}/3 · Tok ${app.genStep}`, 'busy');
    } else if (app.romStatus === 0) {
      this._setStatus('Press A', 'ready');
    } else {
      this._setStatus(`Done · ${app.genStep} tok`, 'ready');
    }
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const app = new VMULiveApp();
  app.boot();
});
