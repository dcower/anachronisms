/**
 * Interactive Visual Pipeline & RPN Stack-VM / Piezo Pitch Explorer for VMU CODE.
 *
 * Shows how a 1998 8-bit memory card with 512 bytes of RAM hosts BOTH a
 * code-writing 1.58-bit MinGRU and a live audiovisual bytecode VM:
 *   01. Dual-Engine End-to-End Pipeline (Vibe -> MinGRU -> PROG_BUF -> Bayer LCD + Piezo)
 *   02. Interactive RPN Stack-VM & Piezo Bytebeat Explorer (step opcodes, click pixels, hear T1LR)
 *   03. 512-Byte WRAM & 32 KB Flash Budget Floorplan
 */

import { OPCODE_MNEMS } from './lc8670.js';

const PRESET_PROGRAMS = [
  {
    id: 'plasma',
    vibe: 'PLASMA',
    promptTok: 'PLSM',
    seed: '0x0101',
    ops: [5, 14, 2, 14, 18, 13, 0, 11, 20, 1, 17, 18, 13, 19, 27],
    note: 'Interfering radial sine ripples subtracted from a moving diagonal field.',
  },
  {
    id: 'radar',
    vibe: 'RADAR',
    promptTok: 'RADR',
    seed: '0x0101',
    ops: [6, 8, 20, 2, 16, 19, 13, 5, 14, 2, 18, 21, 13, 27],
    note: 'Twin rotating polar sweep XORed against pulsing distance rings.',
  },
  {
    id: 'waves',
    vibe: 'WAVES',
    promptTok: 'WAVE',
    seed: '0x0101',
    ops: [1, 16, 2, 17, 19, 13, 14, 0, 17, 16, 19, 2, 19, 13, 27],
    note: 'Fast rolling vertical waves interfering with drifting horizontal bands.',
  },
  {
    id: 'matrix',
    vibe: 'MATRIX',
    promptTok: 'MTRX',
    seed: '0x0101',
    ops: [3, 11, 20, 2, 16, 19, 4, 17, 2, 17, 19, 23, 10, 20, 27],
    note: 'Mirrored quadrant bitwise OR lattices scaling across the LCD.',
  },
];

// Build exact ROM lookup tables as pure JS fallbacks (overwritten with ROM bytes when loaded)
function buildFallbackTables() {
  const sinLut = new Uint8Array(256);
  for (let i = 0; i < 256; i++) {
    sinLut[i] = Math.round(128 + 127 * Math.sin((2 * Math.PI * i) / 256));
  }
  const distLut = new Uint8Array(24 * 16);
  const angLut = new Uint8Array(24 * 16);
  for (let y = 0; y < 16; y++) {
    for (let x = 0; x < 24; x++) {
      const idx = y * 24 + x;
      distLut[idx] = Math.min(255, Math.round(Math.hypot(x - 11.5, y - 7.5) * 18.0));
      angLut[idx] = Math.round(((Math.atan2(y - 7.5, x - 11.5) + Math.PI) / (2 * Math.PI)) * 256.0) & 0xFF;
    }
  }
  const B4 = [
    [0, 8, 2, 10],
    [12, 4, 14, 6],
    [3, 11, 1, 9],
    [15, 7, 13, 5],
  ];
  const bayerLut = new Uint8Array(64);
  for (let y1 = 0; y1 < 2; y1++) {
    for (let x1 = 0; x1 < 2; x1++) {
      for (let val4 = 0; val4 < 16; val4++) {
        const b00 = (val4 > B4[y1 * 2 + 0][x1 * 2 + 0] || val4 === 15) ? 1 : 0;
        const b01 = (val4 > B4[y1 * 2 + 0][x1 * 2 + 1] || val4 === 15) ? 1 : 0;
        const b10 = (val4 > B4[y1 * 2 + 1][x1 * 2 + 0] || val4 === 15) ? 1 : 0;
        const b11 = (val4 > B4[y1 * 2 + 1][x1 * 2 + 1] || val4 === 15) ? 1 : 0;
        bayerLut[(y1 << 5) | (x1 << 4) | val4] = (b00 << 3) | (b01 << 2) | (b10 << 1) | b11;
      }
    }
  }
  return { sinLut, distLut, angLut, bayerLut };
}

function hex2(n) {
  return (n & 0xFF).toString(16).toUpperCase().padStart(2, '0');
}

function t1lrToHz(t1lr) {
  const period = Math.max(8, 256 - (t1lr & 0xFF));
  return Math.round(100000 / period);
}

/**
 * Exact 8-bit Stack-VM trace matching `vm_eval_pixel` in `vmu_bytecode.asm`.
 */
export function traceVmProgram(ops, x, y, t, tables) {
  const S = new Uint8Array(6);
  let sp = 0;
  const px = y * 24 + x;

  const push = (v) => {
    const u = v & 0xFF;
    if (sp < 6) {
      S[sp] = u;
      sp++;
    } else {
      S[5] = u;
    }
  };
  const pop = () => {
    if (sp > 0) {
      sp--;
      return S[sp];
    }
    return 0;
  };
  const peek = () => (sp > 0 ? S[sp - 1] : 0);

  const steps = [];
  for (let pc = 0; pc < ops.length; pc++) {
    const op = ops[pc];
    const mnem = OPCODE_MNEMS[op] || `#${op}`;
    let detail = '';
    let halted = false;

    switch (op) {
      case 0: push(x); detail = `push x = ${x}`; break;
      case 1: push(y); detail = `push y = ${y}`; break;
      case 2: push(t & 0xFF); detail = `push t = ${t & 0xFF}`; break;
      case 3: { const v = Math.abs(x - 12); push(v); detail = `push |${x}−12| = ${v}`; break; }
      case 4: { const v = Math.abs(y - 8); push(v); detail = `push |${y}−8| = ${v}`; break; }
      case 5: { const v = tables.distLut[px]; push(v); detail = `push DIST[${x},${y}] = ${v}`; break; }
      case 6: { const v = tables.angLut[px]; push(v); detail = `push ANG[${x},${y}] = ${v}`; break; }
      case 7: push(1); detail = 'push 1'; break;
      case 8: push(2); detail = 'push 2'; break;
      case 9: push(3); detail = 'push 3'; break;
      case 10: push(4); detail = 'push 4'; break;
      case 11: push(7); detail = 'push 7'; break;
      case 12: push(15); detail = 'push 15'; break;
      case 13: { const a = pop(); const v = tables.sinLut[a]; push(v); detail = `SIN[${a}] → ${v}`; break; }
      case 14: { const a = pop(); const v = a >>> 1; push(v); detail = `${a} >> 1 → ${v}`; break; }
      case 15: { const a = pop(); const v = a >>> 2; push(v); detail = `${a} >> 2 → ${v}`; break; }
      case 16: { const a = pop(); const v = (a << 1) & 0xFF; push(v); detail = `(${a} << 1) & 255 → ${v}`; break; }
      case 17: { const a = pop(); const v = (a << 2) & 0xFF; push(v); detail = `(${a} << 2) & 255 → ${v}`; break; }
      case 18: { const b = pop(); const a = pop(); const v = (a + b) & 0xFF; push(v); detail = `(${a} + ${b}) & 255 → ${v}`; break; }
      case 19: { const b = pop(); const a = pop(); const v = (a - b) & 0xFF; push(v); detail = `(${a} − ${b}) & 255 → ${v}`; break; }
      case 20: { const b = pop(); const a = pop(); const v = (a * b) & 0xFF; push(v); detail = `(${a} × ${b}) & 255 → ${v}`; break; }
      case 21: { const b = pop(); const a = pop(); const v = a ^ b; push(v); detail = `${a} ^ ${b} → ${v}`; break; }
      case 22: { const b = pop(); const a = pop(); const v = a & b; push(v); detail = `${a} & ${b} → ${v}`; break; }
      case 23: { const b = pop(); const a = pop(); const v = a | b; push(v); detail = `${a} | ${b} → ${v}`; break; }
      case 24: { const b = pop(); const a = pop(); const v = (a + b) >>> 1; push(v); detail = `(${a} + ${b}) >> 1 → ${v}`; break; }
      case 25: { const a = peek(); push(a); detail = `dup ${a}`; break; }
      case 26: {
        if (sp >= 2) {
          const tmp = S[sp - 1];
          S[sp - 1] = S[sp - 2];
          S[sp - 2] = tmp;
          detail = `swap → [${S[sp - 2]}, ${S[sp - 1]}]`;
        } else {
          detail = 'swap (sp < 2, no-op)';
        }
        break;
      }
      case 27:
        halted = true;
        detail = `return TOS = ${peek()}`;
        break;
      default:
        detail = `op #${op}`;
        break;
    }

    steps.push({
      pc,
      op,
      mnem,
      detail,
      sp,
      stack: Array.from(S),
      tos: peek(),
    });
    if (halted) break;
  }

  return {
    steps,
    result: peek(),
  };
}

function evalFast(ops, x, y, t, tables) {
  const S = new Uint8Array(6);
  let sp = 0;
  const px = y * 24 + x;
  for (let pc = 0; pc < ops.length; pc++) {
    const op = ops[pc];
    if (op === 27) break;
    if (op <= 12) {
      let v = 0;
      if (op === 0) v = x;
      else if (op === 1) v = y;
      else if (op === 2) v = t & 0xFF;
      else if (op === 3) v = Math.abs(x - 12);
      else if (op === 4) v = Math.abs(y - 8);
      else if (op === 5) v = tables.distLut[px];
      else if (op === 6) v = tables.angLut[px];
      else if (op === 7) v = 1;
      else if (op === 8) v = 2;
      else if (op === 9) v = 3;
      else if (op === 10) v = 4;
      else if (op === 11) v = 7;
      else v = 15;
      if (sp < 6) S[sp++] = v; else S[5] = v;
    } else if (op <= 17) {
      const a = sp > 0 ? S[--sp] : 0;
      let v = a;
      if (op === 13) v = tables.sinLut[a];
      else if (op === 14) v = a >>> 1;
      else if (op === 15) v = a >>> 2;
      else if (op === 16) v = (a << 1) & 0xFF;
      else v = (a << 2) & 0xFF;
      if (sp < 6) S[sp++] = v; else S[5] = v;
    } else if (op <= 24) {
      const b = sp > 0 ? S[--sp] : 0;
      const a = sp > 0 ? S[--sp] : 0;
      let v = 0;
      if (op === 18) v = (a + b) & 0xFF;
      else if (op === 19) v = (a - b) & 0xFF;
      else if (op === 20) v = (a * b) & 0xFF;
      else if (op === 21) v = a ^ b;
      else if (op === 22) v = a & b;
      else if (op === 23) v = a | b;
      else v = (a + b) >>> 1;
      if (sp < 6) S[sp++] = v; else S[5] = v;
    } else if (op === 25) {
      const v = sp > 0 ? S[sp - 1] : 0;
      if (sp < 6) S[sp++] = v; else S[5] = v;
    } else if (op === 26 && sp >= 2) {
      const tmp = S[sp - 1];
      S[sp - 1] = S[sp - 2];
      S[sp - 2] = tmp;
    }
  }
  return sp > 0 ? S[sp - 1] : 0;
}

export function initVisualExplainer(container, opts = {}) {
  if (!container) {
    return { attachRom() {}, syncLiveProgram() {} };
  }

  const tables = buildFallbackTables();
  const audio = opts.audio || null;
  const getLiveProgram = opts.getLiveProgram || null;

  const state = {
    progIdx: 0,
    customProg: null, // { vibe, promptTok, seed, ops, note }
    pc: 0,
    x: 15,
    y: 6,
    t: 14,
    animating: false,
    audioLoopTimer: null,
    rafId: 0,
    lastFrameTs: 0,
  };

  function activeProgram() {
    if (state.customProg) return state.customProg;
    return PRESET_PROGRAMS[state.progIdx] || PRESET_PROGRAMS[0];
  }

  container.innerHTML = `
    <!-- Card 01: Dual-Engine Architecture Flow -->
    <article class="vexp-card">
      <div class="vexp-head">
        <div>
          <div class="vexp-title-row">
            <span class="vexp-num">01</span>
            <h3>Two Engines Sharing One 512-Byte Scratchpad</h3>
          </div>
          <p class="vexp-sub">
            First, a 3-layer 1.58-bit MinGRU writes a fresh 9–16 byte bytecode program directly into Bank 0 RAM.
            The moment it emits <code>HALT</code>, an 8-bit Stack-VM takes over and executes those exact RAM bytes
            to draw 48&times;32 Bayer halftones and play matching piezo Bytebeat tones.
          </p>
        </div>
      </div>

      <div class="dual-flow">
        <div class="df-node is-llm">
          <div class="df-step">Engine A &middot; Step 1</div>
          <h4>Vibe Prompt &rarr; 4-Bit Embed</h4>
          <p>Start token (<code>PLSM</code>, <code>RADR</code>, <code>WAVE</code>, or <code>MTRX</code>) unpacks 32 nibble-packed ROM bytes into Bank 1 <code>x[64]</code>.</p>
          <span class="df-pill">Bank 1 &middot; 64 B</span>
        </div>
        <div class="df-arrow" aria-hidden="true">&rarr;</div>
        <div class="df-node is-llm">
          <div class="df-step">Engine A &middot; Step 2</div>
          <h4>1.58-Bit MinGRU Brain</h4>
          <p>3 ternary layers keep 192 B of fixed hidden state and reuse one 48 B FFN buffer twice per layer. Zero multiplies in the ternary dot loops.</p>
          <span class="df-pill">192 B state + 48 B tmp</span>
        </div>
        <div class="df-arrow" aria-hidden="true">&rarr;</div>
        <div class="df-node is-ram">
          <div class="df-step">Handoff &middot; Bank 0</div>
          <h4>Writes Into <code>PROG_BUF</code></h4>
          <p>Top-8 LFSR sampling streams 9–16 single-byte opcodes straight into <code>$A0..$AF</code>—no heap, no compiler, executable immediately.</p>
          <span class="df-pill is-green">Bank 0 $A0..$AF &middot; 16 B</span>
        </div>
        <div class="df-arrow" aria-hidden="true">&rarr;</div>
        <div class="df-node is-vm">
          <div class="df-step">Engine B &middot; Video</div>
          <h4>Stack-VM + Bayer 4&times;4</h4>
          <p>Runs <code>PROG_BUF</code> on a 6-byte stack across 24&times;16 pixels; one 64-byte ROM lookup expands each pixel into a 2&times;2 olive halftone.</p>
          <span class="df-pill is-pink">VM_STK $B0..$B5 &middot; 6 B</span>
        </div>
        <div class="df-arrow" aria-hidden="true">&rarr;</div>
        <div class="df-node is-audio">
          <div class="df-step">Engine B &middot; Audio</div>
          <h4>Unified Piezo Bytebeat</h4>
          <p>Evaluates the exact same bytecode once per frame at <code>(t&amp;15, (t&gt;&gt;2)&amp;15, t)</code> to drive Timer-1 <code>T1LR</code> square-wave pitches.</p>
          <span class="df-pill is-teal">Timer-1 PWM &middot; 568–2041 Hz</span>
        </div>
      </div>
    </article>

    <!-- Card 02: Interactive RPN Stack-VM & Piezo Pitch Explorer -->
    <article class="vexp-card" id="vm-explorer-card">
      <div class="vexp-head">
        <div>
          <div class="vexp-title-row">
            <span class="vexp-num">02</span>
            <h3>Interactive RPN Stack-VM &amp; Piezo Pitch Explorer</h3>
          </div>
          <p class="vexp-sub">
            Step through a real AI-written bytecode program opcode by opcode. Click any pixel on the 48&times;32
            LCD to trace its 6-byte stack, see the 64-byte Bayer lookup turn an 8-bit value into 4 olive dots,
            and hear the exact Timer-1 Bytebeat pitch it generates.
          </p>
        </div>
      </div>

      <div class="vmx-toolbar">
        <div class="vmx-presets" role="group" aria-label="Choose shader program">
          ${PRESET_PROGRAMS.map((p, i) => `
            <button type="button" class="vmx-chip${i === 0 ? ' is-active' : ''}" data-vmx-prog="${i}">${p.vibe}</button>
          `).join('')}
          <button type="button" class="vmx-chip vmx-chip-live" id="vmx-use-live" title="Import whatever bytecode is currently inside the live VMU's PROG_BUF">Import Live VMU</button>
        </div>

        <div class="vmx-t-ctrl">
          <button type="button" class="vexp-play-btn" id="vmx-anim-btn">
            <span class="vexp-play-ico">&#9654;</span> Animate t
          </button>
          <label class="vmx-t-label" for="vmx-t-slider">
            <span>Frame <code>t</code></span>
            <strong id="vmx-t-val">14</strong>
          </label>
          <input type="range" class="vexp-range" id="vmx-t-slider" min="0" max="255" value="14" />
        </div>
      </div>

      <div class="vmx-tape-wrap">
        <div class="vmx-tape-head">
          <span id="vmx-prog-title">PLASMA &middot; 15 bytes in PROG_BUF ($A0..$AE)</span>
          <div class="vmx-step-btns">
            <button type="button" class="vmx-mini-btn" id="vmx-pc-prev">&larr; Prev Op</button>
            <button type="button" class="vmx-mini-btn is-primary" id="vmx-pc-next">Step Op &rarr;</button>
          </div>
        </div>
        <div class="vmx-tape" id="vmx-tape"></div>
      </div>

      <div class="vmx-grid">
        <!-- Left: Live 48x32 Olive Shader Canvas + Zoomed 2x2 Bayer Sub-Pixel -->
        <div class="vmx-panel">
          <div class="vmx-panel-head">
            <span>48&times;32 Bayer LCD (click any pixel)</span>
            <code id="vmx-coord-tag">(x=15, y=6)</code>
          </div>
          <div class="vmx-lcd-bezel">
            <canvas id="vmx-shader-canvas" width="240" height="160" aria-label="Interactive 48 by 32 Bayer shader preview"></canvas>
          </div>
          <div class="vmx-bayer-row" id="vmx-bayer-row"></div>
        </div>

        <!-- Middle: 6-Deep Stack-VM Trace -->
        <div class="vmx-panel">
          <div class="vmx-panel-head">
            <span>Stack-VM Execution (<code>VM_STK $B0..$B5</code>)</span>
            <code id="vmx-pc-tag">PC=0</code>
          </div>
          <div class="vmx-op-banner" id="vmx-op-banner"></div>
          <div class="vmx-stack-viz" id="vmx-stack-viz"></div>
          <div class="vmx-trace-note" id="vmx-trace-note"></div>
        </div>

        <!-- Right: Unified Piezo Bytebeat Pitch & 16-Frame Melody -->
        <div class="vmx-panel">
          <div class="vmx-panel-head">
            <span>Piezo Bytebeat (Timer-1 Square Wave)</span>
            <strong class="vmx-hz-badge" id="vmx-hz-badge">880 Hz</strong>
          </div>
          <p class="vmx-audio-eq">
            Evaluates the same bytecode at <code>x = t&amp;15</code>, <code>y = (t&gt;&gt;2)&amp;15</code>:
            <code>T1LR = $50 + (tos &gt;&gt; 1)</code>.
          </p>
          <div class="vmx-melody-bars" id="vmx-melody-bars" aria-label="16-frame piezo pitch sequence"></div>
          <div class="vmx-piezo-regs" id="vmx-piezo-regs"></div>
          <div class="vmx-audio-actions">
            <button type="button" class="vmx-mini-btn is-primary" id="vmx-play-note">&#9834; Play Note</button>
            <button type="button" class="vmx-mini-btn" id="vmx-play-loop">&#9654; Play 16-Step Loop</button>
          </div>
        </div>
      </div>
    </article>

    <!-- Card 03: 512-Byte RAM & 32 KB Flash Budget -->
    <article class="vexp-card">
      <div class="vexp-head">
        <div>
          <div class="vexp-title-row">
            <span class="vexp-num">03</span>
            <h3>How Both Engines Fit Inside 512 Bytes of RAM</h3>
          </div>
          <p class="vexp-sub">
            The Sanyo LC8670 splits its 512 bytes of work RAM into two 256-byte banks. Bank 1 is dedicated
            to neural math, while Bank 0 holds the third recurrent layer, the 16-byte AI-written program,
            the 6-byte VM stack, and every UI and audio register.
          </p>
        </div>
      </div>

      <div class="budget-bars">
        <div class="budget-row">
          <div class="budget-head">
            <strong>WRAM Bank 0 (256 B)</strong>
            <span>238 B active &middot; System, Top-8, <code>PROG_BUF</code>, <code>VM_STK</code>, Layer 3 state</span>
          </div>
          <div class="budget-track">
            <div class="bseg" style="width:25%;background:#475569" title="ROM pointers & MinGRU vars (64 B)"><span>Ctrl 64B</span></div>
            <div class="bseg" style="width:6.25%;background:#B45309" title="Top-8 sampler (16 B)"><span>8</span></div>
            <div class="bseg" style="width:18.75%;background:#64748B" title="RNG, LCD, VM_T (48 B)"><span>UI 48B</span></div>
            <div class="bseg" style="width:9.375%;background:#7C3AED" title="CPU Stack (24 B)"><span>SP</span></div>
            <div class="bseg" style="width:3.125%;background:#0284C7" title="VM coords (8 B)"></div>
            <div class="bseg" style="width:6.25%;background:#15803D" title="PROG_BUF $A0..$AF (16 B)"><span>PRG</span></div>
            <div class="bseg" style="width:2.35%;background:#BE185D" title="VM_STK $B0..$B5 (6 B)"></div>
            <div class="bseg" style="width:3.9%;background:#0284C7" title="Bayer & Piezo (10 B)"></div>
            <div class="bseg" style="width:25%;background:#E85D22" title="Layer 3 h[2] (64 B)"><span>h[2] 64B</span></div>
          </div>
        </div>

        <div class="budget-row">
          <div class="budget-head">
            <strong>WRAM Bank 1 (256 B)</strong>
            <span>248 B active &middot; Dedicated neural vector compute + 6 B free</span>
          </div>
          <div class="budget-track">
            <div class="bseg" style="width:3.9%;background:#475569" title="Dot registers (10 B)"></div>
            <div class="bseg is-free" style="width:2.35%" title="Unused headroom (6 B)"></div>
            <div class="bseg" style="width:25%;background:#E85D22" title="Layer 1 h[0] (64 B)"><span>h[0] 64B</span></div>
            <div class="bseg" style="width:25%;background:#F97316" title="Layer 2 h[1] (64 B)"><span>h[1] 64B</span></div>
            <div class="bseg" style="width:25%;background:#2B6CB0" title="Activation x (64 B)"><span>x[64] 64B</span></div>
            <div class="bseg" style="width:18.75%;background:#0D9488" title="Reused FFN scratch tmp (48 B)"><span>tmp 48B</span></div>
          </div>
        </div>

        <div class="budget-row">
          <div class="budget-head">
            <strong>Single-Bank Flash ROM (32 KB / 64 KB cap)</strong>
            <span>63 VMU blocks &middot; 2-cycle direct <code>LDC</code> reads</span>
          </div>
          <div class="budget-track">
            <div class="bseg" style="width:18.1%;background:var(--rom-kernel-bg)" title="LC8670 kernel, VM, font, splash (5.8 KB)"><span>Kernel 5.8 KB</span></div>
            <div class="bseg is-free" style="width:8.3%" title="Alignment gap"></div>
            <div class="bseg" style="width:6.4%;background:#0D9488" title="LUTs: Sigmoid, Tanh, Exp, Sin, Dist, Ang, Bayer (2.0 KB)"><span>LUTs</span></div>
            <div class="bseg" style="width:3.2%;background:#2B6CB0" title="4-bit Embeddings (1.0 KB)"></div>
            <div class="bseg" style="width:61.1%;background:#E85D22" title="3 Ternary MinGRU + Dual-FFN Layers (19.7 KB)"><span>3 Ternary MinGRU Layers &middot; 19.7 KB</span></div>
            <div class="bseg" style="width:2.9%;background:#B45309" title="INT4 Output Head (0.9 KB)"></div>
          </div>
        </div>
      </div>
    </article>
  `;

  const dom = {
    progBtns: Array.from(container.querySelectorAll('[data-vmx-prog]')),
    liveBtn: container.querySelector('#vmx-use-live'),
    animBtn: container.querySelector('#vmx-anim-btn'),
    tSlider: container.querySelector('#vmx-t-slider'),
    tVal: container.querySelector('#vmx-t-val'),
    progTitle: container.querySelector('#vmx-prog-title'),
    pcPrev: container.querySelector('#vmx-pc-prev'),
    pcNext: container.querySelector('#vmx-pc-next'),
    tape: container.querySelector('#vmx-tape'),
    canvas: container.querySelector('#vmx-shader-canvas'),
    coordTag: container.querySelector('#vmx-coord-tag'),
    bayerRow: container.querySelector('#vmx-bayer-row'),
    pcTag: container.querySelector('#vmx-pc-tag'),
    opBanner: container.querySelector('#vmx-op-banner'),
    stackViz: container.querySelector('#vmx-stack-viz'),
    traceNote: container.querySelector('#vmx-trace-note'),
    hzBadge: container.querySelector('#vmx-hz-badge'),
    melodyBars: container.querySelector('#vmx-melody-bars'),
    piezoRegs: container.querySelector('#vmx-piezo-regs'),
    playNoteBtn: container.querySelector('#vmx-play-note'),
    playLoopBtn: container.querySelector('#vmx-play-loop'),
  };

  const ctx = dom.canvas.getContext('2d');
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  dom.canvas.width = 240 * dpr;
  dom.canvas.height = 160 * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  function renderShaderCanvas(ops) {
    const s = 5; // 48*5 = 240, 32*5 = 160
    ctx.fillStyle = '#9EB393';
    ctx.fillRect(0, 0, 240, 160);

    // Subtle olive pixel grid
    ctx.fillStyle = '#92A788';
    for (let py = 0; py < 32; py++) {
      for (let px = 0; px < 48; px++) {
        ctx.fillRect(px * s, py * s, s - 1, s - 1);
      }
    }

    ctx.fillStyle = '#18261C';
    for (let y = 0; y < 16; y++) {
      for (let x = 0; x < 24; x++) {
        const tos = evalFast(ops, x, y, state.t, tables);
        const b = tables.bayerLut[((y & 1) << 5) | ((x & 1) << 4) | (tos >> 4)];
        const x0 = (x * 2) * s;
        const y0 = (y * 2) * s;
        if (b & 0x08) ctx.fillRect(x0, y0, s - 1, s - 1);
        if (b & 0x04) ctx.fillRect(x0 + s, y0, s - 1, s - 1);
        if (b & 0x02) ctx.fillRect(x0, y0 + s, s - 1, s - 1);
        if (b & 0x01) ctx.fillRect(x0 + s, y0 + s, s - 1, s - 1);
      }
    }

    // Highlight selected logical pixel (2x2 physical sub-pixels)
    ctx.strokeStyle = '#E85D22';
    ctx.lineWidth = 2;
    ctx.strokeRect(state.x * 2 * s + 0.5, state.y * 2 * s + 0.5, s * 2 - 1, s * 2 - 1);

    // Highlight audio probe coordinate for current frame t
    const ax = state.t & 15;
    const ay = (state.t >> 2) & 15;
    ctx.strokeStyle = '#0D9488';
    ctx.lineWidth = 1.5;
    ctx.strokeRect(ax * 2 * s + 1, ay * 2 * s + 1, s * 2 - 2, s * 2 - 2);
  }

  function renderAll() {
    const prog = activeProgram();
    const ops = prog.ops;
    if (state.pc >= ops.length) state.pc = ops.length - 1;
    if (state.pc < 0) state.pc = 0;

    dom.tVal.textContent = String(state.t);
    dom.tSlider.value = String(state.t);
    dom.progTitle.textContent =
      `${prog.vibe} (${prog.seed}) · ${ops.length} bytes in PROG_BUF ($A0..$${hex2(0xA0 + ops.length - 1)})`;

    // Render clickable opcode tape
    dom.tape.innerHTML = ops.map((op, i) => {
      const active = i === state.pc;
      const done = i < state.pc;
      const mnem = OPCODE_MNEMS[op] || `#${op}`;
      return `
        <button type="button" class="vmx-op-pill${active ? ' is-active' : ''}${done ? ' is-done' : ''}" data-vmx-pc="${i}">
          <em>${hex2(0xA0 + i)}</em>
          <strong>${mnem}</strong>
        </button>`;
    }).join('');

    dom.tape.querySelectorAll('[data-vmx-pc]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.pc = Number(btn.dataset.vmxPc);
        renderAll();
      });
    });

    // Trace selected pixel (x, y, t)
    const trace = traceVmProgram(ops, state.x, state.y, state.t, tables);
    const step = trace.steps[Math.min(state.pc, trace.steps.length - 1)] || trace.steps[0];
    const finalTos = trace.result;

    dom.coordTag.textContent = `(x=${state.x}, y=${state.y}, t=${state.t})`;
    dom.pcTag.textContent = `PC=${step.pc} / ${ops.length - 1}`;
    dom.opBanner.innerHTML = `
      <span class="vmx-op-name">${step.mnem}</span>
      <span class="vmx-op-detail">${step.detail}</span>
    `;

    // Render 6-deep VM_STK ($B0..$B5)
    dom.stackViz.innerHTML = step.stack.map((val, idx) => {
      const filled = idx < step.sp;
      const isTos = idx === step.sp - 1;
      return `
        <div class="vmx-stk-slot${filled ? ' is-filled' : ''}${isTos ? ' is-tos' : ''}">
          <span class="vmx-stk-addr">$${hex2(0xB0 + idx)}</span>
          <strong>${filled ? val : '·'}</strong>
          <em class="vmx-stk-tag">${isTos ? 'TOS' : (filled ? `S[${idx}]` : 'empty')}</em>
        </div>`;
    }).join('');

    dom.traceNote.innerHTML =
      `Final pixel brightness at <code>(${state.x}, ${state.y})</code>: <strong>${finalTos} / 255</strong> &middot; ${prog.note}`;

    // Bayer 2x2 sub-pixel breakdown
    const val4 = finalTos >> 4;
    const bIdx = ((state.y & 1) << 5) | ((state.x & 1) << 4) | val4;
    const bNibble = tables.bayerLut[bIdx];
    const bits = [
      (bNibble >> 3) & 1,
      (bNibble >> 2) & 1,
      (bNibble >> 1) & 1,
      bNibble & 1,
    ];
    dom.bayerRow.innerHTML = `
      <div class="vmx-bayer-tile" aria-label="2 by 2 sub-pixel halftone tile">
        ${bits.map((on) => `<span class="vmx-bdot${on ? ' is-on' : ''}"></span>`).join('')}
      </div>
      <div class="vmx-bayer-info">
        <div><strong>val4 = ${finalTos} &gt;&gt; 4 = ${val4}</strong> (level ${val4}/15)</div>
        <div><code>BAYER2X2[$${hex2(bIdx)}] = 0b${bNibble.toString(2).padStart(4, '0')}</code> &rarr; 4 olive sub-pixels</div>
      </div>
    `;

    // Render 48x32 shader canvas
    renderShaderCanvas(ops);

    // Unified Piezo Bytebeat across 16 frames starting at (t & ~15)
    const baseT = state.t & 0xF0;
    const axNow = state.t & 15;
    const ayNow = (state.t >> 2) & 15;
    const audTos = evalFast(ops, axNow, ayNow, state.t, tables);
    const t1lr = 0x50 + (audTos >> 1);
    const t1lc = t1lr >> 1;
    const hz = t1lrToHz(t1lr);

    dom.hzBadge.textContent = `${hz} Hz`;

    let barsHtml = '';
    for (let k = 0; k < 16; k++) {
      const tk = (baseT + k) & 0xFF;
      const aTos = evalFast(ops, tk & 15, (tk >> 2) & 15, tk, tables);
      const lr = 0x50 + (aTos >> 1);
      const pct = Math.max(12, Math.round(((lr - 0x50) / 0x7F) * 100));
      const isCur = tk === state.t;
      barsHtml += `
        <button type="button" class="vmx-mbar${isCur ? ' is-cur' : ''}" data-vmx-t="${tk}" title="t=${tk}: T1LR=$${hex2(lr)} (${t1lrToHz(lr)} Hz)">
          <span class="vmx-mbar-fill" style="height:${pct}%"></span>
        </button>`;
    }
    dom.melodyBars.innerHTML = barsHtml;
    dom.melodyBars.querySelectorAll('[data-vmx-t]').forEach((bar) => {
      bar.addEventListener('click', () => {
        state.t = Number(bar.dataset.vmxT);
        renderAll();
        const a = evalFast(ops, state.t & 15, (state.t >> 2) & 15, state.t, tables);
        audio?.previewT1lr(0x50 + (a >> 1), 0.09);
      });
    });

    dom.piezoRegs.innerHTML = `
      <div class="vmx-preg"><span>Probe (x, y)</span><strong>(${axNow}, ${ayNow})</strong></div>
      <div class="vmx-preg"><span>audio_tos</span><strong>${audTos}</strong></div>
      <div class="vmx-preg"><span>T1LR</span><strong>$${hex2(t1lr)}</strong></div>
      <div class="vmx-preg"><span>T1LC (50%)</span><strong>$${hex2(t1lc)}</strong></div>
    `;
  }

  function stopAudioLoop() {
    if (state.audioLoopTimer) {
      clearInterval(state.audioLoopTimer);
      state.audioLoopTimer = null;
      dom.playLoopBtn.classList.remove('is-active');
      dom.playLoopBtn.innerHTML = '&#9654; Play 16-Step Loop';
    }
  }

  function setAnimating(on) {
    state.animating = Boolean(on);
    dom.animBtn.classList.toggle('is-playing', state.animating);
    dom.animBtn.innerHTML = state.animating
      ? '<span class="vexp-play-ico">&#10074;&#10074;</span> Pause'
      : '<span class="vexp-play-ico">&#9654;</span> Animate t';
    if (state.animating && !state.rafId) {
      state.lastFrameTs = performance.now();
      state.rafId = requestAnimationFrame(animTick);
    } else if (!state.animating && state.rafId) {
      cancelAnimationFrame(state.rafId);
      state.rafId = 0;
    }
  }

  function animTick(ts) {
    state.rafId = 0;
    if (!state.animating) return;
    if (ts - state.lastFrameTs >= 95) {
      state.lastFrameTs = ts;
      state.t = (state.t + 1) & 0xFF;
      renderAll();
    }
    state.rafId = requestAnimationFrame(animTick);
  }

  // Bind controls
  dom.progBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      stopAudioLoop();
      state.customProg = null;
      state.progIdx = Number(btn.dataset.vmxProg);
      state.pc = activeProgram().ops.length - 1;
      dom.progBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
      dom.liveBtn.classList.remove('is-active');
      renderAll();
    });
  });

  dom.liveBtn.addEventListener('click', () => {
    stopAudioLoop();
    const live = getLiveProgram?.();
    if (!live || !live.ops || live.ops.length === 0) {
      dom.liveBtn.textContent = 'Run VMU first!';
      setTimeout(() => { dom.liveBtn.textContent = 'Import Live VMU'; }, 1200);
      return;
    }
    state.customProg = {
      vibe: live.vibeName,
      promptTok: live.vibeName.slice(0, 4),
      seed: `0x${live.seed.toString(16).toUpperCase().padStart(4, '0')}`,
      ops: live.ops.map((x) => x.op),
      note: 'Imported live from Bank 0 PROG_BUF ($A0..$AF) in the running LC8670 emulator.',
    };
    state.pc = state.customProg.ops.length - 1;
    dom.progBtns.forEach((b) => b.classList.remove('is-active'));
    dom.liveBtn.classList.add('is-active');
    renderAll();
  });

  dom.pcPrev.addEventListener('click', () => {
    state.pc = Math.max(0, state.pc - 1);
    renderAll();
  });

  dom.pcNext.addEventListener('click', () => {
    const len = activeProgram().ops.length;
    state.pc = (state.pc + 1) % len;
    renderAll();
  });

  dom.tSlider.addEventListener('input', () => {
    stopAudioLoop();
    setAnimating(false);
    state.t = Number(dom.tSlider.value);
    renderAll();
  });

  dom.animBtn.addEventListener('click', () => {
    stopAudioLoop();
    setAnimating(!state.animating);
  });

  dom.canvas.addEventListener('pointerdown', (e) => {
    const rect = dom.canvas.getBoundingClientRect();
    const lx = Math.floor(((e.clientX - rect.left) / rect.width) * 24);
    const ly = Math.floor(((e.clientY - rect.top) / rect.height) * 16);
    state.x = Math.max(0, Math.min(23, lx));
    state.y = Math.max(0, Math.min(15, ly));
    renderAll();
  });

  dom.playNoteBtn.addEventListener('click', () => {
    const ops = activeProgram().ops;
    const audTos = evalFast(ops, state.t & 15, (state.t >> 2) & 15, state.t, tables);
    const t1lr = 0x50 + (audTos >> 1);
    audio?.previewT1lr(t1lr, 0.14);
  });

  dom.playLoopBtn.addEventListener('click', () => {
    if (state.audioLoopTimer) {
      stopAudioLoop();
      return;
    }
    setAnimating(false);
    audio?.unlock();
    dom.playLoopBtn.classList.add('is-active');
    dom.playLoopBtn.innerHTML = '&#9632; Stop Loop';
    let stepsLeft = 16;
    const playStep = () => {
      const ops = activeProgram().ops;
      const audTos = evalFast(ops, state.t & 15, (state.t >> 2) & 15, state.t, tables);
      audio?.previewT1lr(0x50 + (audTos >> 1), 0.105);
      renderAll();
      state.t = (state.t + 1) & 0xFF;
      stepsLeft--;
      if (stepsLeft <= 0) {
        stopAudioLoop();
      }
    };
    playStep();
    state.audioLoopTimer = setInterval(playStep, 125);
  });

  state.pc = activeProgram().ops.length - 1;
  renderAll();

  return {
    attachRom(romBytes, meta) {
      if (!romBytes || !meta) return;
      tables.sinLut.set(romBytes.subarray(meta.sinLutAddr, meta.sinLutAddr + 256));
      tables.distLut.set(romBytes.subarray(meta.distLutAddr, meta.distLutAddr + 384));
      tables.angLut.set(romBytes.subarray(meta.angLutAddr, meta.angLutAddr + 384));
      tables.bayerLut.set(romBytes.subarray(meta.bayerLutAddr, meta.bayerLutAddr + 64));
      renderAll();
    },
  };
}
