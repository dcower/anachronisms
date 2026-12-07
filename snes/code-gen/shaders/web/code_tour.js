/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES AI Demoscene.
 *
 * Shows verbatim excerpts from rom/src/gsu_demo.asm paired via a dynamic glowing
 * SVG curly brace & connector with live hardware-accurate SuperFX GSU-2 visuals:
 *   01. 4 Ternary Weights / Byte & Zero-Skipping     — L319–338, L370–380
 *   02. FMULT; ROL Requant & UMULT MinGRU Gate       — L389–392, L479–510
 *   03. Compile-Time Stack-Specialized DTC Compiler  — L773–799, L832–839
 *   04. All 32 VM Opcodes + 2x2 PLOT in 512 B Cache  — L902–913, L945–950, L979–992, L1040–1050
 */

import {
  VM_W,
  VM_H,
  VM_PIXELS,
  clampI8,
  renderVmFrame,
} from "./dsfx.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcc", "bcs",
  "bra", "jmp", "hib", "lob", "swap", "sex", "not", "asr", "lsr", "rol",
  "move", "moves", "ibt", "iwt", "romb", "ramb", "getb", "getbh", "getbs",
  "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp", "or", "and", "xor",
  "color", "plot", "rpix", "loop", "nop", "cache", "cmode", "stop", "macro", "endmacro",
]);

function escHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function highlightGsuLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(%[A-Za-z0-9_]+\(\))|(\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+)|(#!?\$?-?[0-9A-Fa-f]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[3]) {
      out += `<span class="tok-lbl">${escHtml(tok)}</span>`;
    } else if (m[2]) {
      out += `<span class="tok-op">${escHtml(tok)}</span>`;
    } else if (m[4]) {
      out += `<span class="tok-imm">${escHtml(tok)}</span>`;
    } else if (m[5]) {
      out += `<span class="tok-reg">${escHtml(tok)}</span>`;
    } else if (m[6] && GSU_OPCODES.has(tok.toLowerCase())) {
      out += `<span class="tok-op">${escHtml(tok)}</span>`;
    } else {
      out += escHtml(tok);
    }
    last = m.index + tok.length;
  }
  if (last < codePart.length) out += escHtml(codePart.slice(last));
  if (commentPart) out += `<span class="tok-cmt">${escHtml(commentPart)}</span>`;
  return out;
}

const STEPS = [
  {
    id: "trit",
    num: "01",
    shortTitle: "4 Trits & Zero-Skip",
    title: "Packing 4 Ternary Weights per Byte with Zero-Trit Skipping",
    blockTag: "Cache Block 2 · $01:8400",
    lineRange: "L319–338, L370–380",
    summary:
      "Every linear layer packs four 1.58-bit weights ({−1, 0, +1}) into one ROM byte LSB-first. Two right shifts decode each trit into the Carry flag—when a weight is 00, the branch skips SRAM completely.",
    lines: [
      [319, "macro trit_fast()"],
      [320, "    lsr                      ; CY = b0"],
      [321, "    bcs ?b0_1"],
      [322, "    lsr                      ; delay slot: CY = b1"],
      [323, "    bcc ?done                ; 00 -> skip (0 SRAM reads!)"],
      [324, "    nop"],
      [325, "    to r2 : ldb (r7)"],
      [326, "    with r2 : sex"],
      [327, "    with r4 : sub r2         ; 10 -> acc -= vec[k]"],
      [328, "    bra ?done"],
      [329, "    nop"],
      [330, "?b0_1:"],
      [331, "    bcs ?done                ; 11 -> skip"],
      [332, "    nop"],
      [333, "    to r2 : ldb (r7)"],
      [334, "    with r2 : sex"],
      [335, "    with r4 : add r2         ; 01 -> acc += vec[k]"],
      [336, "?done:"],
      [337, "    inc r7"],
      [338, "endmacro"],
      [null, "···"],
      [370, "    ibt r12, #24             ; 24 packed bytes = 96 trits"],
      [371, "    move r13, r15"],
      [372, ".byte_lp:"],
      [373, "    getb : inc r14"],
      [375, "    %trit_fast()             ; x4 unrolled per byte"],
      [379, "    loop : nop"],
    ],
  },
  {
    id: "mingru",
    num: "02",
    shortTitle: "FMULT & MinGRU Gate",
    title: "Exact FMULT; ROL Requantization & UMULT MinGRU Blend",
    blockTag: "Blocks 2 & 3 · $01:8400 / $8600",
    lineRange: "L389–392, L479–510",
    summary:
      "After accumulating 96 trits in R4, FMULT followed by ROL computes (acc × mult_q15) >> 15 in two instructions. Block 3 then reads page-aligned SIGMOID and TANH LUTs and blends the hidden state using 1-cycle UMULT + HIB.",
    lines: [
      [389, "; Exact GSU-2 FMULT; ROL: val = (acc * mult_q15) >> 15"],
      [390, "    from r4 : fmult"],
      [391, "    rol"],
      [392, "    add r1                   ; val + bias_i8[m]"],
      [null, "···"],
      [479, "; z_u8 = SIGMOID_LUT[z_pre + 128]"],
      [480, "    ldb (r7) : sex : add r10"],
      [483, "    iwt r1, #!OFF_SIGMOID"],
      [484, "    to r14 : add r1"],
      [485, "    to r2 : getb             ; r2 = z_u8 (0..255)"],
      [487, "; ht_i8 = TANH_LUT[h_pre + 128]"],
      [491, "    iwt r1, #!OFF_TANH : to r14 : add r1"],
      [493, "    to r3 : getbs            ; r3 = ht_i8 (-127..127)"],
      [495, "; term1 = (255 - z_u8) * (h_i + 128)"],
      [496, "    ldb (r9) : sex : to r6 : add r10"],
      [499, "    from r11 : sub r2"],
      [500, "    umult r6 : move r4, r0"],
      [503, "; term2 = z_u8 * (ht_i8 + 128)"],
      [504, "    from r3 : to r6 : add r10"],
      [505, "    from r2 : umult r6"],
      [506, "    add r4 : add r10"],
      [508, "    hib                      ; num >> 8"],
      [509, "    sub r10                  ; (num >> 8) - 128"],
    ],
  },
  {
    id: "compiler",
    num: "03",
    shortTitle: "Stack DTC Compiler",
    title: "On-Chip Direct-Threaded Compiler Eliminates Runtime Checks",
    blockTag: "Cache Block 5 · $01:8A00",
    lineRange: "L773–799, L832–839",
    summary:
      "Because AI shaders are straight-line bytecode, Block 5 walks the 8–24 bytes once per frame, tracks compile-time stack depth in R3 (0..8), strips NOPs, and emits fused Spill+Push jump addresses directly into SRAM.",
    lines: [
      [773, "; Check op < 14 (Push 0..13)"],
      [774, "    ibt r6, #14 : cmp r6 : bge .chk_unary : nop"],
      [775, "    moves r3, r3 : beq .p_sp0 : nop"],
      [776, "    ibt r6, #8 : from r3 : cmp r6 : blt .p_spill : nop"],
      [777, "    iwt r15, #.emit_op : nop"],
      [778, ".p_spill:"],
      [779, "    ; 1 <= sp < 8: emit fused Spill+Push single handler!"],
      [780, "    inc r3"],
      [781, "    iwt r6, #VmSpillPushTbl"],
      [782, "    from r4 : add r4"],
      [783, "    to r14 : add r6"],
      [784, "    getb : inc r14 : getbh"],
      [786, "    stw (r2) : inc r2 : inc r2"],
      [788, "    iwt r15, #.c_next : nop"],
      [789, ".p_sp0:"],
      [790, "    inc r3"],
      [791, "    iwt r15, #.emit_op : nop"],
      [null, "···"],
      [832, ".emit_op:"],
      [833, "    from r4 : add r4 : to r14 : add r5"],
      [835, "    getb : inc r14 : getbh"],
      [837, "    stw (r2) : inc r2 : inc r2"],
    ],
  },
  {
    id: "vm512",
    num: "04",
    shortTitle: "32 Ops + 2×2 PLOT",
    title: "All 32 VM Opcodes & Hardware 2×2 PLOT in One 512-Byte Block",
    blockTag: "Cache Block 6 · $01:8C00",
    lineRange: "L902–992, L1040–1050",
    summary:
      "Every single VM opcode, fused Spill+Push entry point, central threaded dispatch hub, and 2×2 Mode 3 hardware PLOT flush fits inside one 512-byte I-cache block—zero cache misses across all 5,120 pixels.",
    lines: [
      [902, "VmOp00_X_S:   stw (r8) : inc r8 : inc r8"],
      [903, "VmOp00_X:     move r0, r1 : iwt r15, #VmNext : nop"],
      [912, "VmOp05_RAD_S: stw (r8) : inc r8 : inc r8"],
      [913, "VmOp05_RAD:   iwt r0, #!OFF_RAD : to r14 : add r3 : bra VmNext : getb"],
      [null, "···"],
      [945, "; ---- CENTRAL DISPATCH HUB (4 instructions!) ----"],
      [946, "VmNext:"],
      [947, "    to r11 : ldw (r7)        ; fetch next handler PC"],
      [948, "    inc r7"],
      [949, "    jmp r11                  ; threaded dispatch"],
      [950, "    inc r7                   ; delay slot advances DTC ptr"],
      [null, "···"],
      [979, "VmOp21_ADD:   dec r8 : dec r8 : to r6 : ldw (r8) : bra VmNext : add r6"],
      [982, "VmOp22_SUB:   dec r8 : dec r8 : move r6, r0 : ldw (r8) : bra VmNext : sub r6"],
      [991, "VmOp27_MIX:   dec r8 : dec r8 : to r6 : ldw (r8) : add r6 : bra VmNext : asr"],
      [null, "···"],
      [1040, ".pl0:                        ; Even scanline (2*y)"],
      [1041, "    ldb (r7) : color : plot : plot : loop : inc r7"],
      [1049, ".pl1:                        ; Odd scanline (2*y + 1)"],
      [1050, "    ldb (r7) : color : plot : plot : loop : inc r7"],
    ],
  },
];

function fmtHex2(v) {
  return "$" + (v & 0xff).toString(16).toUpperCase().padStart(2, "0");
}

function fmtHex4(v) {
  return "$" + (v & 0xffff).toString(16).toUpperCase().padStart(4, "0");
}

function fmtSigned(v) {
  return v >= 0 ? `+${v}` : `${v}`;
}

export function createDemosceneCodeTour(container) {
  if (!container) {
    return {
      setVisible() {},
      setModel() {},
      setShader() {},
    };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,
    model: null,
    vibeId: 0,
    prog: [],
    analysis: null,

    // Step 0: packed trit byte stepper
    byteIdx: 0,
    tritSub: 0,
    tritAccumMs: 0,

    // Step 1: FMULT; ROL + MinGRU gate
    accVal: 1420,
    zPre: 18,
    hPre: 34,
    hOld: -44,
    mgPhase: 0,

    // Step 2: DTC compiler stepper
    compIdx: 0,
    compAccumMs: 0,

    // Step 3: 512B VM + 2x2 PLOT scanline
    plotRow: 28,
    plotCol: 32,
    plotAccumMs: 0,
    fb80: new Uint8Array(VM_PIXELS),

    lastTs: 0,
    rafId: 0,
  };

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_demo.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 · 21.47 MHz</span>
        </div>

        <div class="ct-step-pills" role="tablist" aria-label="Assembly walkthrough steps">
          ${STEPS.map(
            (s, i) => `
            <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}" role="tab" aria-selected="${i === 0}">
              <span class="ct-pill-num">${s.num}</span>
              <span class="ct-pill-lbl">${s.shortTitle}</span>
            </button>
          `
          ).join("")}
        </div>

        <div class="ct-controls">
          <button type="button" class="ct-btn" id="dsfx-ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="dsfx-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="dsfx-ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="dsfx-ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_demo.asm</span>
            <span class="ct-editor-range" id="dsfx-ct-range">L319–338, L370–380</span>
          </div>
          <div class="ct-code-body" id="dsfx-ct-code">
            ${STEPS.map(
              (s, idx) => `
              ${idx > 0 ? `<div class="ct-fold" aria-hidden="true"><span>···</span></div>` : ""}
              <div class="ct-block${idx === 0 ? " is-active" : ""}" data-ct-block="${idx}" tabindex="0" role="button" aria-label="Inspect step ${s.num}: ${s.title}">
                <div class="ct-block-banner">
                  <span class="ct-block-num">${s.num}</span>
                  <span class="ct-block-name">${s.shortTitle}</span>
                  <span class="ct-block-tag">${s.blockTag}</span>
                </div>
                <div class="ct-code-scroll">
                  <pre class="ct-pre">${s.lines
                    .map(([ln, text]) =>
                      ln === null
                        ? `<span class="ct-line ct-ellipsis"><span class="ct-ln"></span><span class="ct-src">${escHtml(text)}</span></span>`
                        : `<span class="ct-line"><span class="ct-ln">${ln}</span><span class="ct-src">${highlightGsuLine(text)}</span></span>`
                    )
                    .join("")}</pre>
                </div>
              </div>
            `
            ).join("")}
          </div>
        </div>

        <div class="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="dsfx-ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="dsfx-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="var(--gold)" stop-opacity="0.95" />
                <stop offset="100%" stop-color="var(--emerald)" stop-opacity="0.95" />
              </linearGradient>
              <filter id="dsfx-brace-glow" x="-30%" y="-10%" width="160%" height="120%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="dsfx-ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="dsfx-ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="dsfx-ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="dsfx-ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="dsfx-ct-conn-dot" r="4.5" class="ct-conn-dot" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span class="ct-mobile-link-tag" id="dsfx-ct-mobile-tag">L319–338 → Live GSU-2 State</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="dsfx-ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="dsfx-ct-vis-step">01 / 04</span>
              <span class="ct-vis-tag" id="dsfx-ct-vis-tag">Cache Block 2 · $01:8400</span>
            </div>
            <h4 class="ct-vis-title" id="dsfx-ct-vis-title"></h4>
            <p class="ct-vis-desc" id="dsfx-ct-vis-desc"></p>

            <!-- Pane 0: 4 Trits / Byte & Zero-Skipping -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-trit-byte-board">
                <div class="ct-trit-head">
                  <span>Layer 0 W_z Row 0 · Real ROM Byte</span>
                  <strong id="dsfx-ct-byte-hex">$00 · 00000000</strong>
                </div>
                <div class="ct-trit-slots" id="dsfx-ct-trit-slots"></div>
                <div class="ct-verdict skip" id="dsfx-ct-trit-verdict">00 → bcc ?done (0 SRAM reads!)</div>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="dsfx-ct-byte-slider">
                  <span>Packed Byte (0..23 of 96-dim row)</span>
                  <span class="mono gold" id="dsfx-ct-byte-val">Byte 0 / 23</span>
                </label>
                <input type="range" class="studio-range" id="dsfx-ct-byte-slider" min="0" max="23" value="0" />
              </div>
              <div class="ct-reg-grid" id="dsfx-ct-regs-0"></div>
            </div>

            <!-- Pane 1: FMULT; ROL & MinGRU Gate -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">SIGMOID_LUT[256] · ROM $0300</div>
                  <canvas id="dsfx-ct-c1-sig" width="180" height="116"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">TANH_LUT[256] · ROM $0400</div>
                  <canvas id="dsfx-ct-c1-tanh" width="180" height="116"></canvas>
                </div>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="dsfx-ct-zpre">
                  <span>Gate pre-activation z_pre (from FMULT; ROL)</span>
                  <span class="mono gold" id="dsfx-ct-zpre-val">+18</span>
                </label>
                <input type="range" class="studio-range" id="dsfx-ct-zpre" min="-127" max="127" value="18" />
              </div>
              <div class="ct-reg-grid" id="dsfx-ct-regs-1"></div>
            </div>

            <!-- Pane 2: Compile-Time Stack-Specialized DTC Compiler -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-dtc-board" id="dsfx-ct-dtc-board"></div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="dsfx-ct-comp-step">Compile Next Op →</button>
                <button type="button" class="ct-act-btn ct-act-ghost" id="dsfx-ct-comp-reset">Reset Compiler</button>
              </div>
              <div class="ct-reg-grid" id="dsfx-ct-regs-2"></div>
            </div>

            <!-- Pane 3: All 32 VM Opcodes + 2x2 PLOT in 512 B -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap">2×2 Hardware PLOT Scanline Flush (Even 2y + Odd 2y+1)</div>
                <canvas id="dsfx-ct-c3-plot" width="320" height="148"></canvas>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="dsfx-ct-row-slider">
                  <span>Active VM Scanline y (0..63)</span>
                  <span class="mono gold" id="dsfx-ct-row-val">y = 28 → Mode 3 rows 56–57</span>
                </label>
                <input type="range" class="studio-range" id="dsfx-ct-row-slider" min="0" max="63" value="28" />
              </div>
              <div class="ct-reg-grid" id="dsfx-ct-regs-3"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    stage: container.querySelector("#dsfx-ct-stage"),
    codeBody: container.querySelector("#dsfx-ct-code"),
    range: container.querySelector("#dsfx-ct-range"),
    mobileTag: container.querySelector("#dsfx-ct-mobile-tag"),
    visualCard: container.querySelector("#dsfx-ct-visual-card"),
    visStep: container.querySelector("#dsfx-ct-vis-step"),
    visTag: container.querySelector("#dsfx-ct-vis-tag"),
    visTitle: container.querySelector("#dsfx-ct-vis-title"),
    visDesc: container.querySelector("#dsfx-ct-vis-desc"),
    bridgeSvg: container.querySelector("#dsfx-ct-bridge-svg"),
    bracePath: container.querySelector("#dsfx-ct-brace-path"),
    connGlow: container.querySelector("#dsfx-ct-conn-glow"),
    connPath: container.querySelector("#dsfx-ct-conn-path"),
    connPulse: container.querySelector("#dsfx-ct-conn-pulse"),
    connDot: container.querySelector("#dsfx-ct-conn-dot"),
    btnPrev: container.querySelector("#dsfx-ct-prev"),
    btnPlay: container.querySelector("#dsfx-ct-play"),
    btnNext: container.querySelector("#dsfx-ct-next"),
    pills: Array.from(container.querySelectorAll("[data-ct-step]")),
    blocks: Array.from(container.querySelectorAll("[data-ct-block]")),
    panes: Array.from(container.querySelectorAll("[data-ct-pane]")),

    byteHex: container.querySelector("#dsfx-ct-byte-hex"),
    tritSlots: container.querySelector("#dsfx-ct-trit-slots"),
    tritVerdict: container.querySelector("#dsfx-ct-trit-verdict"),
    byteSlider: container.querySelector("#dsfx-ct-byte-slider"),
    byteVal: container.querySelector("#dsfx-ct-byte-val"),
    regs0: container.querySelector("#dsfx-ct-regs-0"),

    c1Sig: container.querySelector("#dsfx-ct-c1-sig"),
    c1Tanh: container.querySelector("#dsfx-ct-c1-tanh"),
    zpreSlider: container.querySelector("#dsfx-ct-zpre"),
    zpreVal: container.querySelector("#dsfx-ct-zpre-val"),
    regs1: container.querySelector("#dsfx-ct-regs-1"),

    dtcBoard: container.querySelector("#dsfx-ct-dtc-board"),
    btnCompStep: container.querySelector("#dsfx-ct-comp-step"),
    btnCompReset: container.querySelector("#dsfx-ct-comp-reset"),
    regs2: container.querySelector("#dsfx-ct-regs-2"),

    c3Plot: container.querySelector("#dsfx-ct-c3-plot"),
    rowSlider: container.querySelector("#dsfx-ct-row-slider"),
    rowVal: container.querySelector("#dsfx-ct-row-val"),
    regs3: container.querySelector("#dsfx-ct-regs-3"),
  };

  function regCells(items) {
    return items
      .map(
        ([k, v, cls]) => `
        <div class="ct-reg">
          <span class="ct-reg-k">${k}</span>
          <strong class="ct-reg-v${cls ? " " + cls : ""}">${v}</strong>
        </div>
      `
      )
      .join("");
  }

  function updateBridge() {
    if (!st.visible) return;
    const bridgeWrap = dom.bridgeSvg.parentElement;
    if (!bridgeWrap || getComputedStyle(bridgeWrap).display === "none") return;

    const activeBlock = dom.blocks[st.stepIdx];
    if (!activeBlock) return;

    const bRect = bridgeWrap.getBoundingClientRect();
    const edRect = dom.codeBody.getBoundingClientRect();
    const blkRect = activeBlock.getBoundingClientRect();
    const visRect = dom.visualCard.getBoundingClientRect();

    const w = Math.max(48, Math.round(bRect.width));
    const h = Math.max(200, Math.round(bRect.height));
    dom.bridgeSvg.setAttribute("viewBox", `0 0 ${w} ${h}`);

    const minY = Math.max(6, edRect.top - bRect.top + 4);
    const maxY = Math.min(h - 6, edRect.bottom - bRect.top - 4);
    const topY = Math.max(minY, Math.min(maxY - 24, blkRect.top - bRect.top + 6));
    const botY = Math.max(topY + 24, Math.min(maxY, blkRect.bottom - bRect.top - 6));
    const midY = (topY + botY) * 0.5;
    const span = Math.max(24, botY - topY);
    const r = Math.min(11, span * 0.18);

    const x0 = 2;
    const xStem = 11;
    const xTip = 20;

    const braceD = [
      `M ${x0} ${topY}`,
      `Q ${xStem} ${topY} ${xStem} ${topY + r}`,
      `L ${xStem} ${midY - r}`,
      `Q ${xStem} ${midY} ${xTip} ${midY}`,
      `Q ${xStem} ${midY} ${xStem} ${midY + r}`,
      `L ${xStem} ${botY - r}`,
      `Q ${xStem} ${botY} ${x0} ${botY}`,
    ].join(" ");

    const targetY = Math.max(28, Math.min(h - 28, visRect.top - bRect.top + Math.min(112, visRect.height * 0.34)));
    const xEnd = w - 6;
    const c1x = xTip + (xEnd - xTip) * 0.48;
    const c2x = xTip + (xEnd - xTip) * 0.52;
    const connD = `M ${xTip} ${midY} C ${c1x} ${midY}, ${c2x} ${targetY}, ${xEnd} ${targetY}`;

    dom.bracePath.setAttribute("d", braceD);
    dom.connGlow.setAttribute("d", connD);
    dom.connPath.setAttribute("d", connD);
    dom.connPulse.setAttribute("d", connD);
    dom.connDot.setAttribute("cx", String(xEnd));
    dom.connDot.setAttribute("cy", String(targetY));
  }

  /* ---- Step 0: 4 Trits / Byte & Zero-Skipping ---- */
  function renderStep0() {
    const packed = st.model ? st.model.layers[0].w_z.packed : null;
    const embRow = st.model ? st.model.emb[32 + st.vibeId] : null;
    const byteVal = packed ? packed[st.byteIdx] : 0x49;
    const binStr = byteVal.toString(2).padStart(8, "0");

    dom.byteSlider.value = String(st.byteIdx);
    dom.byteVal.textContent = `Byte ${st.byteIdx} / 23 (k=${st.byteIdx * 4}..${st.byteIdx * 4 + 3})`;
    dom.byteHex.textContent = `${fmtHex2(byteVal)} · ${binStr}`;

    let acc = 0;
    let zeroCount = 0;
    const cards = [];
    let activeCode = 0;
    let activeK = st.byteIdx * 4 + st.tritSub;
    let activeVec = 0;

    // Accumulate up through current byte & trit from start of row 0
    if (packed && embRow) {
      for (let b = 0; b <= st.byteIdx; b++) {
        const bv = packed[b];
        const maxT = b === st.byteIdx ? st.tritSub : 3;
        for (let t = 0; t <= maxT; t++) {
          const code = (bv >> (t * 2)) & 3;
          const k = b * 4 + t;
          if (code === 1) acc += embRow[k];
          else if (code === 2) acc -= embRow[k];
          else zeroCount++;
        }
      }
    }

    for (let t = 0; t < 4; t++) {
      const code = (byteVal >> (t * 2)) & 3;
      const bits = code.toString(2).padStart(2, "0");
      const k = st.byteIdx * 4 + t;
      const vk = embRow ? embRow[k] : (t * 17 - 20);
      const isAct = t === st.tritSub;
      if (isAct) {
        activeCode = code;
        activeK = k;
        activeVec = vk;
      }
      const cls = code === 1 ? "plus" : code === 2 ? "minus" : "zero";
      const valTxt = code === 1 ? "+1" : code === 2 ? "−1" : "0";
      const actTxt = code === 1 ? `add ${fmtSigned(vk)}` : code === 2 ? `sub ${fmtSigned(vk)}` : "SKIP SRAM";
      cards.push(`
        <div class="ct-trit-card${isAct ? " is-active" : ""}">
          <span class="ct-trit-bits">b${t * 2 + 1}:${t * 2} = ${bits}</span>
          <span class="ct-trit-val ${cls}">${valTxt}</span>
          <span class="ct-trit-act">${actTxt}</span>
        </div>
      `);
    }
    dom.tritSlots.innerHTML = cards.join("");

    if (activeCode === 1) {
      dom.tritVerdict.className = "ct-verdict add";
      dom.tritVerdict.textContent = `01 (+1) → ldb (r7) = ${fmtSigned(activeVec)} → R4 += ${activeVec}`;
    } else if (activeCode === 2) {
      dom.tritVerdict.className = "ct-verdict sub";
      dom.tritVerdict.textContent = `10 (−1) → ldb (r7) = ${fmtSigned(activeVec)} → R4 −= ${activeVec}`;
    } else {
      dom.tritVerdict.className = "ct-verdict skip";
      dom.tritVerdict.textContent = `00 (0) → bcc ?done — skipped SRAM load!`;
    }

    const totalSeen = st.byteIdx * 4 + st.tritSub + 1;
    const skipPct = Math.round((zeroCount / Math.max(1, totalSeen)) * 100);
    dom.regs0.innerHTML = regCells([
      ["R0 · Packed Byte", fmtHex2(byteVal), "gold"],
      ["R7 · &x[k]", fmtHex4(0x0320 + activeK), ""],
      ["R2 · vec[k]", activeCode === 0 || activeCode === 3 ? "(skipped)" : fmtSigned(activeVec), activeCode === 0 ? "emerald" : ""],
      ["R4 · int16 acc", fmtSigned(acc), "indigo"],
      ["SRAM Skipped", `${skipPct}% zeros`, "emerald"],
      ["ROM Density", "4 trits / B", "gold"],
    ]);
  }

  /* ---- Step 1: FMULT; ROL & MinGRU Gate ---- */
  function drawLutCurve(canvas, lut, isSigned, activeIdx, accent) {
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    ctx.fillStyle = "#080a10";
    ctx.fillRect(0, 0, w, h);

    const padX = 10;
    const padY = 12;
    const pw = w - padX * 2;
    const ph = h - padY * 2;

    // Grid & center axes
    ctx.strokeStyle = "rgba(255,255,255,0.08)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padX, padY + ph * 0.5); ctx.lineTo(padX + pw, padY + ph * 0.5);
    ctx.moveTo(padX + pw * 0.5, padY); ctx.lineTo(padX + pw * 0.5, padY + ph);
    ctx.stroke();

    // Curve
    ctx.strokeStyle = accent;
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let i = 0; i < 256; i++) {
      const x = padX + (i / 255) * pw;
      const norm = isSigned ? (lut[i] + 128) / 255 : lut[i] / 255;
      const y = padY + (1 - norm) * ph;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.stroke();

    // Active dot
    const ax = padX + (activeIdx / 255) * pw;
    const anorm = isSigned ? (lut[activeIdx] + 128) / 255 : lut[activeIdx] / 255;
    const ay = padY + (1 - anorm) * ph;

    ctx.strokeStyle = "rgba(242,193,78,0.45)";
    ctx.setLineDash([2, 2]);
    ctx.beginPath();
    ctx.moveTo(ax, padY + ph); ctx.lineTo(ax, ay);
    ctx.moveTo(padX, ay); ctx.lineTo(ax, ay);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "#f2c14e";
    ctx.beginPath();
    ctx.arc(ax, ay, 4, 0, Math.PI * 2);
    ctx.fill();
  }

  function renderStep1() {
    const multQ15 = st.model ? st.model.layers[0].w_z.multQ15 : 8192;
    const bias = st.model ? st.model.layers[0].w_z.bias[0] : 4;
    const sigLut = st.model ? st.model.sigmoidLut : null;
    const tanhLut = st.model ? st.model.tanhLut : null;

    const zPre = clampI8(st.zPre);
    const hPre = clampI8(Math.round(Math.sin(st.zPre * 0.05) * 90));
    const zIdx = zPre + 128;
    const hIdx = hPre + 128;

    const zU8 = sigLut ? sigLut[zIdx] : Math.round(255 / (1 + Math.exp(-zPre / 32)));
    const htI8 = tanhLut ? tanhLut[hIdx] : Math.round(127 * Math.tanh(hPre / 32));
    const num = (255 - zU8) * (st.hOld + 128) + zU8 * (htI8 + 128) + 128;
    const hNew = clampI8((num >> 8) - 128);

    // Back-solve an illustrative int16 accumulator that produces zPre via FMULT; ROL
    const estAcc = multQ15 > 0 ? Math.round(((zPre - bias) * 32768) / multQ15) : 0;
    const fmultRol = (estAcc * multQ15) >> 15;

    dom.zpreSlider.value = String(zPre);
    dom.zpreVal.textContent = `z_pre = ${fmtSigned(zPre)} → z_u8 = ${zU8} (${Math.round((zU8 / 255) * 100)}% new)`;

    if (sigLut) drawLutCurve(dom.c1Sig, sigLut, false, zIdx, "#34d399");
    if (tanhLut) drawLutCurve(dom.c1Tanh, tanhLut, true, hIdx, "#8b80f9");

    dom.regs1.innerHTML = regCells([
      ["FMULT; ROL", `${fmtSigned(fmultRol)} + b${fmtSigned(bias)}`, "gold"],
      ["R2 · z_u8", `${zU8} / 255`, "emerald"],
      ["R3 · ht_i8", fmtSigned(htI8), "indigo"],
      ["Old h[l][i]", fmtSigned(st.hOld), ""],
      ["UMULT Blend", `${num} >> 8`, ""],
      ["New h[l][i]", fmtSigned(hNew), "gold"],
    ]);
  }

  /* ---- Step 2: Compile-Time Stack-Specialized DTC Compiler ---- */
  function renderStep2() {
    const items = st.analysis ? st.analysis.items : [];
    if (items.length === 0) return;

    const idx = Math.max(0, Math.min(items.length - 1, st.compIdx));
    st.compIdx = idx;

    let addr = 0x0120;
    let fusedTotal = 0;
    const rows = items.map((it, i) => {
      const h = it.emitted[it.emitted.length - 1] || { handler: "—", note: "", fused: false };
      if (i <= idx && h.fused) fusedTotal++;
      const rowAddr = fmtHex4(addr);
      addr += it.emitted.length * 2;
      return `
        <div class="ct-dtc-line${i === idx ? " is-active" : ""}">
          <span class="ct-dtc-addr">${rowAddr}</span>
          <span class="ct-dtc-op">${escHtml(it.name)}</span>
          <span class="ct-dtc-handler">${escHtml(h.handler)}</span>
          <span class="ct-dtc-tag">${h.fused ? "FUSED" : `sp:${it.spBefore}→${it.spAfter}`}</span>
        </div>
      `;
    });

    dom.dtcBoard.innerHTML = rows.join("");
    const activeRow = dom.dtcBoard.querySelector(".ct-dtc-line.is-active");
    if (activeRow) {
      dom.dtcBoard.scrollTop = Math.max(0, activeRow.offsetTop - 70);
    }

    const cur = items[idx];
    const h = cur.emitted[cur.emitted.length - 1] || { handler: "—", note: "" };
    dom.regs2.innerHTML = regCells([
      ["R1 · PROG_BUF", fmtHex4(0x0100 + idx), ""],
      ["R4 · Opcode", `${cur.op} (${cur.name})`, "gold"],
      ["R3 · sp depth", `${cur.spBefore} → ${cur.spAfter}`, "indigo"],
      ["DTC Handler", h.handler.replace("VmOp", ""), "emerald"],
      ["Fused Push", `${fusedTotal} so far`, "emerald"],
      ["Runtime Checks", "0 branches", "gold"],
    ]);
  }

  /* ---- Step 3: All 32 VM Opcodes + 2x2 PLOT in One 512 B Block ---- */
  function renderStep3() {
    if (!st.model || st.prog.length === 0) return;
    renderVmFrame(st.prog, 12, st.model, st.fb80, -1);

    const y = st.plotRow;
    const col = st.plotCol;
    const palHex = st.model.palettesHex[st.vibeId];

    dom.rowSlider.value = String(y);
    dom.rowVal.textContent = `y = ${y} → Mode 3 rows ${y * 2} & ${y * 2 + 1}`;

    const ctx = dom.c3Plot.getContext("2d");
    const w = dom.c3Plot.width;
    const h = dom.c3Plot.height;
    ctx.fillStyle = "#080a10";
    ctx.fillRect(0, 0, w, h);

    // Top mini preview of 80x64 shader with highlighted scanline y
    const miniW = 120;
    const miniH = 96;
    const mx = 10;
    const my = 12;
    const sx = miniW / VM_W;
    const sy = miniH / VM_H;
    for (let py = 0; py < VM_H; py += 2) {
      for (let px = 0; px < VM_W; px += 2) {
        ctx.fillStyle = palHex[st.fb80[py * VM_W + px]];
        ctx.fillRect(mx + px * sx, my + py * sy, sx * 2 + 0.4, sy * 2 + 0.4);
      }
    }
    ctx.strokeStyle = "rgba(255,255,255,0.16)";
    ctx.strokeRect(mx, my, miniW, miniH);
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(mx - 1, my + y * sy - 1, miniW + 2, 3);

    // Right side: zoomed 12-pixel 2x2 hardware PLOT expansion of scanline y
    const zx = 144;
    const startX = Math.max(0, Math.min(VM_W - 12, col - 5));
    ctx.fillStyle = "#98a2b3";
    ctx.font = "9.5px ui-monospace, monospace";
    ctx.fillText(`VM_RAW_FB[y=${y}, x=${startX}..${startX + 11}]`, zx, 20);

    const cell = 13;
    for (let i = 0; i < 12; i++) {
      const px = startX + i;
      const cIdx = st.fb80[y * VM_W + px];
      const isCur = px === col;
      // Top strip: 1x native 80x64 VM output
      ctx.fillStyle = palHex[cIdx];
      ctx.fillRect(zx + i * cell, 28, cell - 1, 14);
      if (isCur) {
        ctx.strokeStyle = "#ffffff";
        ctx.lineWidth = 1.5;
        ctx.strokeRect(zx + i * cell, 28, cell - 1, 14);
      }
    }

    ctx.fillStyle = "#f2c14e";
    ctx.fillText("color : plot : plot  (even 2y)", zx, 60);
    ctx.fillStyle = "#34d399";
    ctx.fillText("color : plot : plot  (odd 2y+1)", zx, 108);

    // 2x2 expanded Mode 3 pixels
    for (let i = 0; i < 12; i++) {
      const px = startX + i;
      const cIdx = st.fb80[y * VM_W + px];
      const visited = px <= col;
      ctx.fillStyle = visited ? palHex[cIdx] : "rgba(255,255,255,0.06)";
      // Even scanline (2 pixels wide)
      ctx.fillRect(zx + i * cell, 66, cell / 2 - 1, 16);
      ctx.fillRect(zx + i * cell + cell / 2, 66, cell / 2 - 1, 16);
      // Odd scanline (2 pixels wide)
      ctx.fillRect(zx + i * cell, 114, cell / 2 - 1, 16);
      ctx.fillRect(zx + i * cell + cell / 2, 114, cell / 2 - 1, 16);
    }

    // Bottom note on left
    ctx.fillStyle = "#98a2b3";
    ctx.font = "9px ui-monospace, monospace";
    ctx.fillText("Block 6: 375 / 512 B", mx, 126);
    ctx.fillStyle = "#34d399";
    ctx.fillText("0 I-cache misses!", mx, 139);

    const activeColor = st.fb80[y * VM_W + col];
    dom.regs3.innerHTML = regCells([
      ["R1 · PLOT X", `${col * 2}..${col * 2 + 1}`, ""],
      ["R2 · PLOT Y", `${y * 2} / ${y * 2 + 1}`, ""],
      ["COLOR Latch", `#${activeColor}`, "gold"],
      ["R0 · TOS", "Live in reg", "emerald"],
      ["VmNext Hub", "4 ops / jump", "indigo"],
      ["I-Cache Fit", "375 / 512 B", "emerald"],
    ]);
  }

  function renderActiveVisual() {
    if (st.stepIdx === 0) renderStep0();
    else if (st.stepIdx === 1) renderStep1();
    else if (st.stepIdx === 2) renderStep2();
    else renderStep3();
  }

  function setStep(idx) {
    st.stepIdx = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
    const step = STEPS[st.stepIdx];

    dom.range.textContent = step.lineRange;
    dom.mobileTag.textContent = `${step.lineRange} → ${step.shortTitle}`;
    dom.visStep.textContent = `${step.num} / 0${STEPS.length}`;
    dom.visTag.textContent = step.blockTag;
    dom.visTitle.textContent = step.title;
    dom.visDesc.textContent = step.summary;

    dom.pills.forEach((p, i) => {
      const on = i === st.stepIdx;
      p.classList.toggle("active", on);
      p.setAttribute("aria-selected", String(on));
    });
    dom.blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    dom.panes.forEach((p, i) => { p.hidden = i !== st.stepIdx; });

    const activeBlk = dom.blocks[st.stepIdx];
    if (activeBlk && dom.codeBody) {
      const targetTop = Math.max(
        0,
        activeBlk.offsetTop - Math.max(12, (dom.codeBody.clientHeight - activeBlk.offsetHeight) * 0.35)
      );
      dom.codeBody.scrollTop = targetTop;
    }

    renderActiveVisual();
    requestAnimationFrame(updateBridge);
  }

  function setPlaying(on) {
    st.playing = Boolean(on);
    dom.btnPlay.classList.toggle("active", st.playing);
    dom.btnPlay.setAttribute("aria-pressed", String(st.playing));
    dom.btnPlay.textContent = st.playing ? "❚❚ Pause" : "▶ Play";
  }

  function tick(ts) {
    st.rafId = 0;
    if (!st.visible) return;
    const dt = st.lastTs ? Math.min(100, ts - st.lastTs) : 16;
    st.lastTs = ts;

    if (st.playing) {
      if (st.stepIdx === 0) {
        st.tritAccumMs += dt;
        if (st.tritAccumMs >= 650) {
          st.tritAccumMs = 0;
          st.tritSub = (st.tritSub + 1) % 4;
          if (st.tritSub === 0) st.byteIdx = (st.byteIdx + 1) % 24;
          renderStep0();
        }
      } else if (st.stepIdx === 1) {
        st.mgPhase += dt * 0.0014;
        st.zPre = Math.round(Math.sin(st.mgPhase) * 96);
        renderStep1();
      } else if (st.stepIdx === 2) {
        st.compAccumMs += dt;
        if (st.compAccumMs >= 780 && st.analysis && st.analysis.items.length > 0) {
          st.compAccumMs = 0;
          st.compIdx = (st.compIdx + 1) % st.analysis.items.length;
          renderStep2();
        }
      } else if (st.stepIdx === 3) {
        st.plotAccumMs += dt;
        if (st.plotAccumMs >= 160) {
          st.plotAccumMs = 0;
          st.plotCol = (st.plotCol + 1) % VM_W;
          if (st.plotCol === 0) st.plotRow = (st.plotRow + 4) % VM_H;
          renderStep3();
        }
      }
    }

    st.rafId = requestAnimationFrame(tick);
  }

  // Event bindings
  dom.pills.forEach((btn, i) => btn.addEventListener("click", () => setStep(i)));
  dom.blocks.forEach((blk, i) => {
    blk.addEventListener("click", () => setStep(i));
    blk.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        setStep(i);
      }
    });
  });

  dom.btnPrev.addEventListener("click", () => setStep(st.stepIdx - 1));
  dom.btnNext.addEventListener("click", () => setStep(st.stepIdx + 1));
  dom.btnPlay.addEventListener("click", () => setPlaying(!st.playing));

  dom.byteSlider.addEventListener("input", () => {
    setPlaying(false);
    st.byteIdx = Number(dom.byteSlider.value);
    st.tritSub = 0;
    renderStep0();
  });

  dom.zpreSlider.addEventListener("input", () => {
    setPlaying(false);
    st.zPre = Number(dom.zpreSlider.value);
    renderStep1();
  });

  dom.btnCompStep.addEventListener("click", () => {
    setPlaying(false);
    if (st.analysis && st.analysis.items.length > 0) {
      st.compIdx = (st.compIdx + 1) % st.analysis.items.length;
      renderStep2();
    }
  });
  dom.btnCompReset.addEventListener("click", () => {
    setPlaying(false);
    st.compIdx = 0;
    renderStep2();
  });

  dom.rowSlider.addEventListener("input", () => {
    setPlaying(false);
    st.plotRow = Number(dom.rowSlider.value);
    renderStep3();
  });

  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => updateBridge()) : null;
  ro?.observe(dom.stage);
  ro?.observe(dom.visualCard);
  dom.codeBody.addEventListener("scroll", updateBridge, { passive: true });
  window.addEventListener("resize", updateBridge);
  window.addEventListener("scroll", () => {
    if (st.visible) updateBridge();
  }, { passive: true });

  setStep(0);

  return {
    setVisible(vis) {
      st.visible = Boolean(vis);
      if (st.visible) {
        st.lastTs = 0;
        renderActiveVisual();
        requestAnimationFrame(() => {
          updateBridge();
          if (!st.rafId) st.rafId = requestAnimationFrame(tick);
        });
      } else if (st.rafId) {
        cancelAnimationFrame(st.rafId);
        st.rafId = 0;
      }
    },
    setModel(model) {
      st.model = model;
      if (st.visible) renderActiveVisual();
    },
    setShader({ vibeId, prog, analysis }) {
      st.vibeId = vibeId;
      st.prog = prog ? prog.slice() : [];
      st.analysis = analysis;
      st.compIdx = 0;
      if (st.visible) renderActiveVisual();
    },
  };
}
