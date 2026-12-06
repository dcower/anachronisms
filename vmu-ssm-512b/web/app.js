/**
 * Main Interactive Controller for `r/VMU` (`dcower/vmu-smol-language-model`).
 *
 * Boots the real compiled 59,392-byte Sega Dreamcast VMU binary (`./rom/out/vmu_ssm.vms`)
 * on our bit-exact pure-JS Sanyo LC8670 emulator, renders the authentic 48×32 reflective
 * olive-green LCD + hardware XRAM Bank 2 icons, wires D-Pad/A/B/MODE controls + keyboard
 * shortcuts + Web Audio Timer-1 piezo buzzer + Live 512-byte WRAM X-Ray Inspector.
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
  SUB_NAMES,
  TEMP_LABELS,
} from './lc8670.js';
import { VMUPiezoAudio } from './audio.js';
import { WramXrayView } from './wram_xray.js';
import { initExperimentExplorer, renderArchitectureDiagram } from './charts.js';

// Verified bit-exact VSSM v3.4 curated sample seeds (from README.md & golden_tests.json)
const SAMPLE_SEEDS = [
  {
    id: 'askred_sound',
    subIdx: 0,
    sub: 'r/ASKRED',
    seed: 0x295C,
    tempMul: 2,
    temp: 'BAL',
    preview: 'REDDIT, WHAT / IS YOUR / FAVORITE / SOUND?',
  },
  {
    id: 'aita_son',
    subIdx: 1,
    sub: 'r/AITA',
    seed: 0xA909,
    tempMul: 2,
    temp: 'BAL',
    preview: 'AITA FOR / BEING UPSET / MY SON?',
  },
  {
    id: 'eli5_romans',
    subIdx: 2,
    sub: 'r/ELI5',
    seed: 0x010D,
    tempMul: 4,
    temp: 'CALM',
    preview: 'HOW DID THE / ROMANS GET / MILKING / SOUNDING?',
  },
  {
    id: 'dadjok_dream',
    subIdx: 3,
    sub: 'r/DADJOK',
    seed: 0x730D,
    tempMul: 2,
    temp: 'BAL',
    preview: 'WHAT DO YOU / CALL A DOG / BEEN STREET / OF A DREAM?',
  },
  {
    id: 'askred_1998',
    subIdx: 0,
    sub: 'r/ASKRED',
    seed: 0x1998,
    tempMul: 2,
    temp: 'BAL',
    preview: 'WHAT IS YOUR / FAVORITE / FREE BIGGEST / BIRTHDAY?',
  },
  {
    id: 'aita_greedy',
    subIdx: 1,
    sub: 'r/AITA',
    seed: 0xACE1,
    tempMul: 0,
    temp: 'GRDY',
    preview: "AITA FOR / BEING UPSET / MY FRIEND'S / PARTY?",
  },
  {
    id: 'dadjok_told',
    subIdx: 3,
    sub: 'r/DADJOK',
    seed: 0xEEC9,
    tempMul: 2,
    temp: 'BAL',
    preview: 'I WAS TOLD / MY DAD JOKES',
  },
  {
    id: 'any_dc01',
    subIdx: 4,
    sub: 'r/ALL',
    seed: 0xDC01,
    tempMul: 2,
    temp: 'BAL',
    preview: 'AITA FOR / TELLING MY / SISTER OUT / OF MY MOM?',
  },
];

// Speed profiles: LC8670 cycles executed per 60 Hz animation frame
const SPEED_PROFILES = {
  '600khz': {
    label: '600 kHz Standalone',
    cyclesPerSec: 100_000,   // Authentic 600 kHz RC / 6 = 100 kHz cycle rate
    maxFrameCycles: 1_667,
    maxWallMs: 8,
    note: 'Authentic 1998 CR2032 battery clock (~25s/token)',
  },
  '6mhz': {
    label: '6 MHz Docked',
    cyclesPerSec: 1_000_000, // Authentic 6 MHz Dreamcast controller clock / 6 = 1 MHz
    maxFrameCycles: 16_667,
    maxWallMs: 10,
    note: 'Authentic controller-docked clock (~2.5s/token)',
  },
  'turbo': {
    label: 'Turbo (Live)',
    cyclesPerSec: 100_000_000,
    maxFrameCycles: 1_270_000, // ~0.5 token per frame -> live token streaming in ~0.6s/post!
    maxWallMs: 12,
    note: 'Full LC8670 execution ~1,000× speed (~40ms/token)',
  },
};

class VMULiveApp {
  constructor() {
    this.emu = new LC8670();
    this.audio = new VMUPiezoAudio();
    this.romBytes = null;
    this.speedMode = 'turbo';
    this.shellTheme = 'pearl';
    this.lcdPixels = new Uint8Array(48 * 32);
    this.heldButtons = 0;
    this.booted = false;
    this.wasHalted = false;
    this.lastFrameTime = 0;
    this.cycleCarry = 0;

    // DOM references
    this.lcdCanvas = document.getElementById('vmu-lcd-canvas');
    this.lcdCtx = this.lcdCanvas.getContext('2d');
    this.vmuShell = document.getElementById('vmu-shell');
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
        sp: document.getElementById('tel-sp'),
        pc: document.getElementById('tel-pc'),
        layer: document.getElementById('tel-layer'),
        vtrbf: document.getElementById('tel-vtrbf'),
      },
    });

    this._initLcdCanvas();
    this._bindControls();
    this._renderSampleSeeds();
    renderArchitectureDiagram(document.getElementById('arch-diagram-wrap'));
    initExperimentExplorer(document.getElementById('experiment-explorer'));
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
    this._setStatus('Loading vmu_ssm.vms…', 'busy');
    try {
      const res = await fetch('./rom/out/vmu_ssm.vms');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const buf = await res.arrayBuffer();
      this.romBytes = new Uint8Array(buf);
      this.emu.loadRom(this.romBytes);

      // Run through cold boot splash (takes ~15k cycles = <1 ms)
      this.emu.run(500_000);
      this.emu.drainBuzzEvents(); // Don't blast audio before user interaction
      this.booted = true;
      this.wasHalted = this.emu.halted !== 0;

      const hdr = this.emu.vmsHeader;
      const meta = this.emu.weightsMeta;
      if (this.romMetaEl && hdr && meta) {
        this.romMetaEl.innerHTML =
          `<code>vmu_ssm.vms</code> &middot; ${hdr.sizeBytes.toLocaleString()} B (${hdr.blocks512b} blocks) &middot; ` +
          `VMS CRC-16 <code>0x${hdr.crc16Stored.toString(16).toUpperCase().padStart(4, '0')}</code> ${hdr.crc16Valid ? '✓' : '✗'} &middot; ` +
          `VSSM v${meta.ver} (L=${meta.L} D=${meta.D} V=${meta.V})`;
      }

      this._setStatus('Booted · Press A', 'ready');
      this._renderFrame();
      this.lastFrameTime = performance.now();
      requestAnimationFrame((t) => this._tick(t));
    } catch (err) {
      this._setStatus(`ROM Load Error: ${err.message}`, 'error');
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

    // If the user presses a button while currently in slow 600kHz/6MHz generation,
    // allow MODE to return to splash immediately; otherwise apply real P3 state.
    if (bit === BTN_MODE && !this.emu.halted) {
      this.hardReset();
      return;
    }

    this.heldButtons |= bit;
    if (btnEl) btnEl.classList.add('is-pressed');

    if (this.emu.halted) {
      // Ensure previous release edge was latched before pressing again
      if (this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
      }
      this.emu.setButtons(this.heldButtons);
    }
  }

  releaseButton(bit, btnEl = null) {
    if (!this.booted) return;
    this.heldButtons &= ~bit;
    if (btnEl) btnEl.classList.remove('is-pressed');

    // Only release P3 immediately if CPU is already halted; otherwise _tick() will
    // cleanly deliver the rising edge as soon as `run_generation` halts at `main_idle_loop`.
    if (this.emu.halted && this.heldButtons === 0 && this.emu.p3Buttons !== 0xFF) {
      this.emu.setButtons(0);
      this.emu.run(200);
    }
  }

  hardReset() {
    if (!this.romBytes) return;
    this.audio.unlock();
    this.heldButtons = 0;
    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.audio.processEvents(this.emu.drainBuzzEvents(), this.speedMode);
    this.wasHalted = this.emu.halted !== 0;
    this._renderFrame();
  }

  /**
   * Load an exact `(subIdx, seed, tempMul)` directly into the LC8670 WRAM and
   * trigger a real `BTN_A` generation from Step 0.
   */
  loadSampleSeed(sample) {
    if (!this.romBytes) return;
    this.audio.unlock();
    this.heldButtons = 0;

    // Fresh boot to `main_idle_loop` (ROM_STATUS = 0) so BTN_A uses the exact seed without +1
    this.emu.loadRom(this.romBytes);
    this.emu.run(500_000);
    this.emu.drainBuzzEvents();

    this.emu.writeRamDirect(0, 0x5E, sample.seed & 0xFF);
    this.emu.writeRamDirect(0, 0x5F, (sample.seed >> 8) & 0xFF);
    this.emu.writeRamDirect(0, 0x60, sample.tempMul & 0xFF);
    this.emu.writeRamDirect(0, 0x61, sample.subIdx & 0xFF);
    this.emu.writeRamDirect(0, 0x68, 0x00); // ROM_STATUS = 0 -> keep exact seed

    this.emu.cycles = 0;
    this.emu.instrCount = 0;
    this.emu.mulCount = 0;
    this.emu.ldcCount = 0;
    this.emu.setButtons(BTN_A);
    this.wasHalted = false;

    // Highlight active sample card
    document.querySelectorAll('.seed-card').forEach((card) => {
      card.classList.toggle('is-active', card.dataset.seedId === sample.id);
    });

    // Smoothly bring the VMU stage into view if user clicked from lower on page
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
      // Keyboard accessibility on focused button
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
      if (!entry) return;
      if (e.repeat) return;
      // Avoid hijacking arrow keys when user isn't near the VMU hero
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

    // Shell finish toggle (Pearl White / Translucent Smoke)
    document.querySelectorAll('[data-shell]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.shellTheme = btn.getAttribute('data-shell');
        this.vmuShell?.setAttribute('data-theme', this.shellTheme);
        document.querySelectorAll('[data-shell]').forEach((b) => {
          b.classList.toggle('is-active', b === btn);
        });
      });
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
        muteBtn.querySelector('.audio-label').textContent = nextMuted ? 'Piezo Muted' : 'Piezo ON';
      });
    }

    // Quick action toolbar buttons (Random Post / Upvote / Reset)
    document.getElementById('btn-quick-new')?.addEventListener('click', () => {
      const aEl = document.getElementById('btn-a');
      this.pressButton(BTN_A, aEl);
      setTimeout(() => this.releaseButton(BTN_A, aEl), 90);
    });
    document.getElementById('btn-quick-sub')?.addEventListener('click', () => {
      const bEl = document.getElementById('btn-b');
      this.pressButton(BTN_B, bEl);
      setTimeout(() => this.releaseButton(BTN_B, bEl), 90);
    });
    document.getElementById('btn-quick-upv')?.addEventListener('click', () => {
      const upEl = document.getElementById('btn-up');
      this.pressButton(BTN_UP, upEl);
      setTimeout(() => this.releaseButton(BTN_UP, upEl), 90);
    });
    document.getElementById('btn-quick-reset')?.addEventListener('click', () => {
      this.hardReset();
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
            ran += this.emu.cycles - cBefore;
            if (performance.now() - tStart >= prof.maxWallMs) break;
          }
        }
      }

      // Cleanly latch button release once CPU halts at `main_idle_loop`
      if (this.emu.halted && this.heldButtons === 0 && this.emu.p3Buttons !== 0xFF) {
        this.emu.setButtons(0);
        this.emu.run(200);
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
  }

  _renderLcd() {
    const px = this.emu.getLcdPixels(this.lcdPixels);
    const ctx = this.lcdCtx;
    const s = this.lcdScale;
    const w = 48 * s;
    const h = 32 * s;

    // Authentic reflective olive-green 1998 Sega Dreamcast VMU LCD palette
    ctx.fillStyle = '#9EB393';
    ctx.fillRect(0, 0, w, h);

    const cell = s - 1;
    // Subtle inactive pixel matrix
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

    // Active dark LCD pixels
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
      this._setStatus(`Computing L${app.curLayer} · Step ${app.genStep}`, 'busy');
    } else if (app.romStatus === 0) {
      this._setStatus('Boot Splash · Press A', 'ready');
    } else {
      this._setStatus(`Idle · ${app.genStep} tok / ${app.charCount} ch`, 'ready');
    }
  }
}

document.addEventListener('DOMContentLoaded', () => {
  const app = new VMULiveApp();
  app.boot();
});
