/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX AI Turtle.
 *
 * Shows verbatim excerpts from rom/src/gsu_turtle.asm paired via a glowing
 * dynamic SVG curly brace & connector with live hardware-accurate SuperFX GSU-2
 * visualizations:
 *   01. 1.58-Bit MinGRU Streams Bytecode        — L431–449, L750–766
 *   02. Zero-Drift 24-Angle Q10.6 Headings      — L967–990
 *   03. 4-Deep PUSH/POP Stack & REP Loops       — L1535–1629
 *   04. Hardware PLOT Lines, Discs & Triangles  — L1054–1065, L1372–1428
 */

import {
  OP_NAMES,
  CANVAS_W,
  CANVAS_H,
  buildDirLuts,
  executeTurtle,
  createLlmSession,
  stepLlmSession,
} from "./trtl.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcs", "bcc",
  "bra", "hib", "lob", "swap", "move", "moves", "ibt", "iwt", "romb", "ramb",
  "getb", "getbh", "getbs", "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp",
  "or", "and", "lsr", "asr", "rol", "not", "sex", "color", "plot", "rpix",
  "loop", "jmp", "nop", "cache", "cmode", "stop",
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
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+)|(%[A-Za-z0-9_]+\(\))|(#!?\$?[0-9A-Fa-f-]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[2]) {
      out += `<span class="tok-lbl">${escHtml(tok)}</span>`;
    } else if (m[3]) {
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
    id: "mingru",
    num: "01",
    shortTitle: "1.58-Bit MinGRU",
    title: "1.58-Bit MinGRU Streams Bytecode to SRAM",
    blockTag: "Blocks 2 & 4 · $01:8400 / $01:8800",
    lineRange: "L431–449, L750–765",
    summary:
      "Each weight byte unpacks 4 ternary trits ({-1, 0, +1}) via shifts—skipping SRAM reads on zeros. One FMULT; ROL scales the row, and Top-8 sampling appends the chosen opcode straight into PROG_BUF ($70:0100).",
    lines: [
      [431, ".byte_lp:"],
      [432, "    getb"],
      [433, "    inc r14"],
      [434, "    %trit_fast()             ; 00->skip, 01->+x, 10->-x"],
      [435, "    %trit_fast()"],
      [436, "    %trit_fast()"],
      [437, "    %trit_fast()"],
      [438, "    loop"],
      [439, "    nop"],
      [null, "···"],
      [447, "    from r4 : fmult          ; exact Q15 scale"],
      [448, "    rol"],
      [449, "    add r1                   ; + int8 bias"],
      [null, "···"],
      [750, "    lms r1, (!V_STEP)"],
      [751, "    iwt r2, #!PROG_BUF       ; SRAM $70:0100"],
      [752, "    with r2 : add r1"],
      [753, "    from r4 : stb (r2)       ; append opcode!"],
      [758, "    sms (!V_CUR_TOK), r4"],
    ],
  },
  {
    id: "q106",
    num: "02",
    shortTitle: "Q10.6 Headings",
    title: "Zero-Drift 24-Angle Q10.6 Fixed-Point Motion",
    blockTag: "Cache Block 6 · $01:8C00",
    lineRange: "L967–990",
    summary:
      "The turtle tracks subpixel coordinates with 64 units per pixel (Q10.6) across 24 directions (15° increments). Multiplying distance by DX_Q6/DY_Q6 in ROM and rounding via +32 then 6× ASR closes 8- and 12-fold symmetry with zero drift.",
    lines: [
      [967, "    ; x_fp = to_i16(x_fp + dist * DX_Q6[ang])"],
      [968, "    lms r2, (!V_TURTLE_ANG)"],
      [969, "    iwt r1, #!OFF_DX_Q6"],
      [970, "    from r1 : to r14 : add r2"],
      [971, "    getbs                    ; r0 = DX_Q6[ang] (-64..+64)"],
      [972, "    lmult                    ; r4 = lo16(DX_Q6 * dist)"],
      [973, "    lms r0, (!V_X_FP)"],
      [974, "    add r4"],
      [975, "    sms (!V_X_FP), r0"],
      [976, "    iwt r1, #32 : add r1"],
      [977, "    asr : asr : asr : asr : asr : asr"],
      [978, "    sms (!V_TMP_A), r0       ; V_TMP_A = x1"],
      [null, "···"],
      [981, "    iwt r1, #!OFF_DY_Q6"],
      [982, "    from r1 : to r14 : add r2"],
      [983, "    getbs                    ; r0 = DY_Q6[ang] (-64..+64)"],
      [984, "    lmult"],
    ],
  },
  {
    id: "stack",
    num: "03",
    shortTitle: "Stack & REP Loops",
    title: "4-Deep PUSH/POP Branch Stack & Bounded REP Loops",
    blockTag: "Cache Block 9 · $01:9200",
    lineRange: "L1543–1629",
    summary:
      "Every PUSH writes an 8-byte snapshot (x_fp, y_fp, ang, col_idx) into Cart SRAM $0140 so towers, fins, and petals branch symmetrically and snap back on POP. Bounded REP_4..12 loops rewind V_VM_PC until V_LOOP_REM reaches zero.",
    lines: [
      [1543, ".push_ok:"],
      [1544, "    from r1 : add r1 : add r0 : add r0 ; sp * 8"],
      [1545, "    iwt r2, #!VM_STACK       ; SRAM $70:0140"],
      [1546, "    add r2 : move r3, r0"],
      [1548, "    lms r0, (!V_X_FP) : stw (r3) : inc r3 : inc r3"],
      [1549, "    lms r0, (!V_Y_FP) : stw (r3) : inc r3 : inc r3"],
      [1550, "    lms r0, (!V_TURTLE_ANG) : stw (r3) : inc r3 : inc r3"],
      [1551, "    lms r0, (!V_COL_IDX) : stw (r3)"],
      [1552, "    inc r1 : sms (!V_SP), r1"],
      [null, "···"],
      [1613, ".do_end_rep:"],
      [1618, "    lms r0, (!V_LOOP_REM)"],
      [1619, "    dec r0 : sms (!V_LOOP_REM), r0"],
      [1621, "    beq .rep_fin"],
      [1623, "    lms r0, (!V_LOOP_PC)"],
      [1624, "    sms (!V_VM_PC), r0       ; rewind to loop body!"],
    ],
  },
  {
    id: "plot",
    num: "04",
    shortTitle: "Hardware PLOT",
    title: "Hardware PLOT Lines, Discs & 45° Triangles",
    blockTag: "Blocks 6 & 8 · $01:8C00 / $01:9000",
    lineRange: "L1054–1065, L1372–1426",
    summary:
      "Inside the 512-byte instruction cache, Bresenham lines plot pixel-by-pixel while filled discs, rectangles, and zero-multiply 45° triangles call GsuHline—a 2-instruction LOOP; PLOT inner span that auto-increments R1 across Mode 3 bitplanes.",
    lines: [
      [1054, ".ln_lp:                      ; Clipped Bresenham PLOT"],
      [1056, "    from r3 : cmp r10        ; clip X < 160"],
      [1057, "    bcs .ln_skip : nop"],
      [1059, "    from r4 : cmp r11        ; clip Y < 128"],
      [1060, "    bcs .ln_skip : nop"],
      [1062, "    move r1, r3 : move r2, r4"],
      [1064, "    plot                     ; hardware 8bpp PLOT!"],
      [null, "···"],
      [1372, ".t_lp:                       ; 45-deg triangle (0 mul!)"],
      [1373, "    from r6 : to r3 : sub r5 ; x0 = cx - row"],
      [1374, "    from r6 : to r4 : add r5 ; x1 = cx + row"],
      [1375, "    %call_hl()"],
      [1376, "    inc r2 : inc r5"],
      [null, "···"],
      [1418, "    move r1, r3              ; R1 = xa"],
      [1419, "    from r4 : sub r3 : inc r0"],
      [1421, "    move r12, r0             ; R12 = span pixels"],
      [1422, "    move r13, r15"],
      [1423, ".hl_lp:"],
      [1424, "    loop"],
      [1425, "    plot                     ; auto-increments R1!"],
    ],
  },
];

// Mini radial demo program for Step 3 (Stack & REP Loops)
const MINI_STACK_PROG = [
  21, // HOME
  40, // COL_0
  37, // REP_8
  22, // PUSH
  3,  // FWD_24
  11, // TR_45
  2,  // FWD_16
  24, // CIRC_6
  23, // POP
  11, // TR_45
  39, // END_REP
  48, // HALT
];

function regCells(items) {
  return items
    .map(
      ([k, v, cls]) => `
      <div class="ct-reg">
        <span class="ct-reg-k">${k}</span>
        <strong class="ct-reg-v${cls ? " " + cls : ""}">${v}</strong>
      </div>`
    )
    .join("");
}

export function createTurtleCodeTour(container) {
  if (!container) {
    return { setVisible() {}, setModel() {} };
  }

  const { dx: DX_Q6, dy: DY_Q6 } = buildDirLuts();

  const st = {
    visible: false,
    model: null,
    stepIdx: 0,
    playing: true,

    // Step 0: MinGRU token streaming
    llmSampleSteps: [],
    llmStepCursor: 0,
    llmAccumMs: 0,

    // Step 1: Q10.6 24-angle compass
    ang: 3,
    dist: 24,
    angAccumMs: 0,

    // Step 2: Stack & REP loop trace
    stackTrace: [],
    stackCursor: 12,
    stackAccumMs: 0,

    // Step 3: Hardware PLOT primitive rasterizer
    primMode: "tri", // "line" | "disc" | "tri"
    primCursor: 18,
    primAccumMs: 0,

    lastTs: 0,
    rafId: 0,
  };

  // Precompute Step 2 trace
  const miniRes = executeTurtle(MINI_STACK_PROG, DX_Q6, DY_Q6, 128, true);
  st.stackTrace = miniRes.trace;

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_turtle.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 · 21.47 MHz · 512 B I-Cache</span>
        </div>

        <div class="ct-step-pills" role="tablist" aria-label="Assembly walkthrough steps">
          ${STEPS.map(
            (s, i) => `
            <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}" role="tab" aria-selected="${i === 0}">
              <span class="ct-pill-num">${s.num}</span>
              <span class="ct-pill-lbl">${s.shortTitle}</span>
            </button>`
          ).join("")}
        </div>

        <div class="ct-controls">
          <button type="button" class="ct-btn" id="trtl-ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="trtl-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="trtl-ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="trtl-ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_turtle.asm</span>
            <span class="ct-editor-range" id="trtl-ct-range">L431–449</span>
          </div>
          <div class="ct-code-body" id="trtl-ct-code">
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
              </div>`
            ).join("")}
          </div>
        </div>

        <div class="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="trtl-ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="trtl-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="var(--gold)" stop-opacity="0.95" />
                <stop offset="100%" stop-color="var(--cyan)" stop-opacity="0.95" />
              </linearGradient>
              <filter id="trtl-brace-glow" x="-30%" y="-10%" width="160%" height="120%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="trtl-ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="trtl-ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="trtl-ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="trtl-ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="trtl-ct-conn-dot" r="4.5" class="ct-conn-dot" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span class="ct-mobile-link-tag" id="trtl-ct-mobile-tag">L431–449 → Live GSU-2 State</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="trtl-ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="trtl-ct-vis-step">01 / 04</span>
              <span class="ct-vis-tag" id="trtl-ct-vis-tag"></span>
            </div>
            <h4 class="ct-vis-title" id="trtl-ct-vis-title"></h4>
            <p class="ct-vis-desc" id="trtl-ct-vis-desc"></p>

            <!-- Pane 0: 1.58-bit Ternary Unpack & Top-8 Streaming -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-cap">1 Packed ROM Weight Byte → 4 Ternary Trits (LSB-first)</div>
              <div class="ct-trit-strip" id="trtl-ct-trits"></div>
              <div class="ct-canvas-cap">Top-8 Candidate Opcodes → Cart SRAM $70:0100</div>
              <div class="ct-topk-list" id="trtl-ct-topk"></div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="trtl-ct-next-tok">Emit Next Token</button>
              </div>
              <div class="ct-reg-grid" id="trtl-ct-regs-0"></div>
            </div>

            <!-- Pane 1: 24-Angle Q10.6 Fixed-Point Headings -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">24-Angle Compass (DX_Q6 / DY_Q6)</div>
                  <canvas id="trtl-ct-c1-compass" width="180" height="148"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">Zero-Drift Octagon Closure</div>
                  <canvas id="trtl-ct-c1-poly" width="180" height="148"></canvas>
                </div>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="trtl-ct-ang-slider">
                  <span>Heading Index (15° increments)</span>
                  <span class="mono gold" id="trtl-ct-ang-val">ang = 3 (45°)</span>
                </label>
                <input type="range" class="studio-range" id="trtl-ct-ang-slider" min="0" max="23" step="1" value="3" />
              </div>
              <div class="ct-reg-grid" id="trtl-ct-regs-1"></div>
            </div>

            <!-- Pane 2: 4-Deep PUSH/POP Stack & Bounded REP Loops -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">Radial Branch Preview</div>
                  <canvas id="trtl-ct-c2-canvas" width="160" height="128"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">SRAM $0140 · 4-Deep Stack</div>
                  <div class="ct-stack-board" id="trtl-ct-stack-board"></div>
                </div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="trtl-ct-step-vm">Step VM Op</button>
                <button type="button" class="ct-act-btn ct-act-ghost" id="trtl-ct-reset-vm">Reset</button>
              </div>
              <div class="ct-reg-grid" id="trtl-ct-regs-2"></div>
            </div>

            <!-- Pane 3: Hardware PLOT Rasterizer -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-inline-actions" id="trtl-ct-prim-btns">
                <button type="button" class="ct-act-btn active" data-prim="tri">45° Triangle</button>
                <button type="button" class="ct-act-btn ct-act-ghost" data-prim="disc">Midpoint Disc</button>
                <button type="button" class="ct-act-btn ct-act-ghost" data-prim="line">Bresenham Line</button>
              </div>
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap" id="trtl-ct-prim-cap">Hardware PLOT Pixel Grid (24×20 zoomed)</div>
                <canvas id="trtl-ct-c3-grid" width="336" height="224"></canvas>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="trtl-ct-step-prim">Step Span / Pixel</button>
                <button type="button" class="ct-act-btn ct-act-ghost" id="trtl-ct-reset-prim">Reset</button>
              </div>
              <div class="ct-reg-grid" id="trtl-ct-regs-3"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    stage: container.querySelector("#trtl-ct-stage"),
    codeBody: container.querySelector("#trtl-ct-code"),
    range: container.querySelector("#trtl-ct-range"),
    mobileTag: container.querySelector("#trtl-ct-mobile-tag"),
    visStep: container.querySelector("#trtl-ct-vis-step"),
    visTag: container.querySelector("#trtl-ct-vis-tag"),
    visTitle: container.querySelector("#trtl-ct-vis-title"),
    visDesc: container.querySelector("#trtl-ct-vis-desc"),
    visualCard: container.querySelector("#trtl-ct-visual-card"),
    bridgeSvg: container.querySelector("#trtl-ct-bridge-svg"),
    bracePath: container.querySelector("#trtl-ct-brace-path"),
    connGlow: container.querySelector("#trtl-ct-conn-glow"),
    connPath: container.querySelector("#trtl-ct-conn-path"),
    connPulse: container.querySelector("#trtl-ct-conn-pulse"),
    connDot: container.querySelector("#trtl-ct-conn-dot"),
    pills: Array.from(container.querySelectorAll("[data-ct-step]")),
    blocks: Array.from(container.querySelectorAll("[data-ct-block]")),
    panes: Array.from(container.querySelectorAll("[data-ct-pane]")),
    btnPrev: container.querySelector("#trtl-ct-prev"),
    btnNext: container.querySelector("#trtl-ct-next"),
    btnPlay: container.querySelector("#trtl-ct-play"),

    // Pane 0
    trits: container.querySelector("#trtl-ct-trits"),
    topk: container.querySelector("#trtl-ct-topk"),
    btnNextTok: container.querySelector("#trtl-ct-next-tok"),
    regs0: container.querySelector("#trtl-ct-regs-0"),

    // Pane 1
    c1Compass: container.querySelector("#trtl-ct-c1-compass"),
    c1Poly: container.querySelector("#trtl-ct-c1-poly"),
    angSlider: container.querySelector("#trtl-ct-ang-slider"),
    angVal: container.querySelector("#trtl-ct-ang-val"),
    regs1: container.querySelector("#trtl-ct-regs-1"),

    // Pane 2
    c2Canvas: container.querySelector("#trtl-ct-c2-canvas"),
    stackBoard: container.querySelector("#trtl-ct-stack-board"),
    btnStepVm: container.querySelector("#trtl-ct-step-vm"),
    btnResetVm: container.querySelector("#trtl-ct-reset-vm"),
    regs2: container.querySelector("#trtl-ct-regs-2"),

    // Pane 3
    primBtns: Array.from(container.querySelectorAll("[data-prim]")),
    primCap: container.querySelector("#trtl-ct-prim-cap"),
    c3Grid: container.querySelector("#trtl-ct-c3-grid"),
    btnStepPrim: container.querySelector("#trtl-ct-step-prim"),
    btnResetPrim: container.querySelector("#trtl-ct-reset-prim"),
    regs3: container.querySelector("#trtl-ct-regs-3"),
  };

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

    const targetY = Math.max(
      28,
      Math.min(h - 28, visRect.top - bRect.top + Math.min(112, visRect.height * 0.34))
    );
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

  function buildLlmSamples() {
    if (!st.model) return;
    const session = createLlmSession(st.model, 5, 0); // Mandala seed 0
    const samples = [];
    while (!session.done) {
      const tok = stepLlmSession(session);
      // Sample 4 real trits from LM_HEAD row for this token
      const rowOff = (tok < 50 ? tok : 0) * 96 + ((samples.length * 4) % 92);
      const trits = [
        st.model.lmHead.weights[rowOff],
        st.model.lmHead.weights[rowOff + 1],
        st.model.lmHead.weights[rowOff + 2],
        st.model.lmHead.weights[rowOff + 3],
      ];
      samples.push({
        step: session.step - 1,
        tok,
        rng: session.rng,
        topK: session.lastTopK.slice(0, 5),
        trits,
      });
    }
    st.llmSampleSteps = samples;
    st.llmStepCursor = 2;
  }

  // ---- Render Pane 0: 1.58-Bit MinGRU & Top-8 Streaming ----
  function renderStep0() {
    const sample =
      st.llmSampleSteps[st.llmStepCursor % Math.max(1, st.llmSampleSteps.length)] || {
        step: 2,
        tok: 37,
        rng: 0x9e37,
        topK: [
          { op: 37, logit: 48, prob: 0.58, chosen: true },
          { op: 22, logit: 36, prob: 0.22, chosen: false },
          { op: 42, logit: 28, prob: 0.12, chosen: false },
          { op: 3, logit: 21, prob: 0.05, chosen: false },
          { op: 11, logit: 14, prob: 0.03, chosen: false },
        ],
        trits: [1, 0, -1, 0],
      };

    dom.trits.innerHTML = sample.trits
      .map((t, k) => {
        const bits = t === 1 ? "01" : t === -1 ? "10" : "00";
        const cls = t === 1 ? "is-pos" : t === -1 ? "is-neg" : "is-zero";
        const act = t === 1 ? "+x (ADD)" : t === -1 ? "−x (SUB)" : "0 (SKIP)";
        return `
          <div class="ct-trit-cell ${cls}">
            <div class="ct-trit-bits">trit ${k} · ${bits}</div>
            <div class="ct-trit-op">${act}</div>
          </div>`;
      })
      .join("");

    dom.topk.innerHTML = sample.topK
      .map((item) => {
        const pct = Math.max(4, Math.round((item.prob || 0.05) * 100));
        return `
          <div class="ct-topk-row${item.chosen ? " is-chosen" : ""}">
            <span>${OP_NAMES[item.op]}</span>
            <div class="ct-topk-track"><div class="ct-topk-fill" style="width:${pct}%"></div></div>
            <span>${pct}%</span>
          </div>`;
      })
      .join("");

    const sramAddr = "$" + (0x0100 + sample.step).toString(16).toUpperCase().padStart(4, "0");
    dom.regs0.innerHTML = regCells([
      ["V_STEP", String(sample.step), ""],
      ["SRAM Write", sramAddr, "gold"],
      ["R4 · Opcode", OP_NAMES[sample.tok], "cyan"],
      ["Zero Skips", `${sample.trits.filter((t) => t === 0).length} / 4`, "emerald"],
      ["LFSR RNG", "$" + sample.rng.toString(16).toUpperCase().padStart(4, "0"), "indigo"],
      ["ROM Bank", "$41 (1 bank)", ""],
    ]);
  }

  // ---- Render Pane 1: 24-Angle Q10.6 Compass ----
  function renderStep1() {
    const a = st.ang;
    const dx = DX_Q6[a];
    const dy = DY_Q6[a];
    const deg = a * 15;
    dom.angSlider.value = String(a);
    dom.angVal.textContent = `ang = ${a} (${deg}°)`;

    // Left canvas: 24-spoke compass
    const c1 = dom.c1Compass.getContext("2d");
    const w = dom.c1Compass.width;
    const h = dom.c1Compass.height;
    const cx = w * 0.5;
    const cy = h * 0.5;
    const R = 52;
    c1.fillStyle = "#090c13";
    c1.fillRect(0, 0, w, h);

    c1.strokeStyle = "rgba(255,255,255,0.1)";
    c1.lineWidth = 1;
    c1.beginPath();
    c1.arc(cx, cy, R, 0, Math.PI * 2);
    c1.stroke();

    for (let i = 0; i < 24; i++) {
      const vx = (DX_Q6[i] / 64) * R;
      const vy = (DY_Q6[i] / 64) * R;
      c1.strokeStyle = i === a ? "#20e8f8" : "rgba(152,162,179,0.22)";
      c1.lineWidth = i === a ? 2.2 : 1;
      c1.beginPath();
      c1.moveTo(cx, cy);
      c1.lineTo(cx + vx, cy + vy);
      c1.stroke();
      if (i % 6 === 0) {
        c1.fillStyle = "rgba(242,193,78,0.8)";
        c1.beginPath();
        c1.arc(cx + vx, cy + vy, 2.2, 0, Math.PI * 2);
        c1.fill();
      }
    }

    const ax = cx + (dx / 64) * R;
    const ay = cy + (dy / 64) * R;
    c1.fillStyle = "#20e8f8";
    c1.beginPath();
    c1.arc(ax, ay, 4.2, 0, Math.PI * 2);
    c1.fill();

    // Right canvas: Zero-drift 8-gon traced with exact Q10.6 math
    const c2 = dom.c1Poly.getContext("2d");
    c2.fillStyle = "#090c13";
    c2.fillRect(0, 0, w, h);

    let xFp = 90 << 6;
    let yFp = 74 << 6;
    let curA = a;
    c2.strokeStyle = "#34d399";
    c2.lineWidth = 1.6;
    c2.beginPath();
    // Center the 8-gon nicely by offsetting start
    let pts = [[0, 0]];
    let ox = 0;
    let oy = 0;
    for (let s = 0; s < 8; s++) {
      ox += 24 * DX_Q6[curA];
      oy += 24 * DY_Q6[curA];
      pts.push([ox, oy]);
      curA = (curA + 3) % 24; // +45°
    }
    const minX = Math.min(...pts.map((p) => p[0]));
    const maxX = Math.max(...pts.map((p) => p[0]));
    const minY = Math.min(...pts.map((p) => p[1]));
    const maxY = Math.max(...pts.map((p) => p[1]));
    const midX = (minX + maxX) * 0.5;
    const midY = (minY + maxY) * 0.5;
    const scale = 1.55 / 64;

    pts.forEach(([px, py], i) => {
      const sx = cx + (px - midX) * scale;
      const sy = cy + (py - midY) * scale;
      if (i === 0) c2.moveTo(sx, sy);
      else c2.lineTo(sx, sy);
    });
    c2.stroke();

    // Start & end dot (exact closure!)
    const sx0 = cx + (0 - midX) * scale;
    const sy0 = cy + (0 - midY) * scale;
    c2.fillStyle = "#f2c14e";
    c2.beginPath();
    c2.arc(sx0, sy0, 4, 0, Math.PI * 2);
    c2.fill();

    c2.fillStyle = "#98a2b3";
    c2.font = "9px ui-monospace, monospace";
    c2.fillText(`Closure Δ=(${ox}, ${oy})`, 10, h - 10);

    const dxStep = 24 * dx;
    const dyStep = 24 * dy;
    const nextX = (xFp + dxStep + 32) >> 6;
    const nextY = (yFp + dyStep + 32) >> 6;

    dom.regs1.innerHTML = regCells([
      ["R2 · ANG", `${a} (${deg}°)`, "gold"],
      ["DX_Q6[ang]", `${dx >= 0 ? "+" : ""}${dx}`, "cyan"],
      ["DY_Q6[ang]", `${dy >= 0 ? "+" : ""}${dy}`, "cyan"],
      ["R4 · 24×DX", `${dxStep >= 0 ? "+" : ""}${dxStep}`, ""],
      ["Rounded Δpx", `(${nextX - 90}, ${nextY - 74})`, "emerald"],
      ["8-gon Drift", "0 subpx", "emerald"],
    ]);
  }

  // ---- Render Pane 2: 4-Deep Stack & REP Loops ----
  function renderStep2() {
    const idx = Math.max(1, Math.min(st.stackTrace.length, st.stackCursor));
    const entry = st.stackTrace[idx - 1];
    const vm = executeTurtle(MINI_STACK_PROG, DX_Q6, DY_Q6, idx, false);

    const ctx = dom.c2Canvas.getContext("2d");
    const img = ctx.createImageData(CANVAS_W, CANVAS_H);
    const dst = img.data;
    for (let i = 0; i < vm.fb.length; i++) {
      const o = i << 2;
      if (vm.fb[i] === 7) {
        dst[o] = 12;
        dst[o + 1] = 10;
        dst[o + 2] = 28;
      } else {
        dst[o] = 40;
        dst[o + 1] = 232;
        dst[o + 2] = 248;
      }
      dst[o + 3] = 255;
    }
    ctx.putImageData(img, 0, 0);

    // Draw turtle dot
    ctx.fillStyle = "#f2c14e";
    ctx.beginPath();
    ctx.arc(vm.px + 0.5, vm.py + 0.5, 3, 0, Math.PI * 2);
    ctx.fill();

    // Render 4 SRAM stack frames ($0140..$015F)
    let boardHtml = "";
    for (let s = 0; s < 4; s++) {
      const addr = "$" + (0x0140 + s * 8).toString(16).toUpperCase().padStart(4, "0");
      const f = entry.stack[s];
      if (f) {
        const fx = (f.xFp + 32) >> 6;
        const fy = (f.yFp + 32) >> 6;
        boardHtml += `
          <div class="ct-stack-frame is-filled">
            <strong>Slot ${s} · ${addr}</strong>
            (${fx},${fy}) ${f.ang * 15}°
          </div>`;
      } else {
        boardHtml += `
          <div class="ct-stack-frame">
            <strong>Slot ${s} · ${addr}</strong>
            empty
          </div>`;
      }
    }
    dom.stackBoard.innerHTML = boardHtml;

    dom.regs2.innerHTML = regCells([
      ["VM Step", `${idx} / ${st.stackTrace.length}`, ""],
      ["Op Executed", OP_NAMES[entry.op], "cyan"],
      ["V_SP", `${entry.stack.length} / 4`, "indigo"],
      ["V_LOOP_PC", `#${String(entry.loopStartPc).padStart(2, "0")}`, "gold"],
      ["V_LOOP_REM", entry.loopActive ? `${entry.loopRem} left` : "0", "gold"],
      ["Turtle", `(${entry.px}, ${entry.py})`, "emerald"],
    ]);
  }

  // ---- Render Pane 3: Hardware PLOT Rasterizer ----
  function getPrimitivePixels(mode) {
    const pts = [];
    if (mode === "tri") {
      // 45° triangle h=8 centered at (12, 9) -> y0 = 5..12
      const cx = 12;
      const y0 = 5;
      for (let row = 0; row < 8; row++) {
        for (let x = cx - row; x <= cx + row; x++) {
          pts.push({ x, y: y0 + row, spanLen: row * 2 + 1, tag: `row ${row}` });
        }
      }
    } else if (mode === "disc") {
      // Midpoint disc r=6 centered at (12, 9)
      const cx = 12;
      const cy = 9;
      let x = 6;
      let y = 0;
      let d = 1 - 6;
      const spans = [];
      while (x >= y) {
        spans.push([cx - x, cx + x, cy + y]);
        if (y !== 0) spans.push([cx - x, cx + x, cy - y]);
        if (x !== y) {
          spans.push([cx - y, cx + y, cy + x]);
          spans.push([cx - y, cx + y, cy - x]);
        }
        y++;
        if (d < 0) d += (y << 1) + 1;
        else {
          x--;
          d += ((y - x) << 1) + 1;
        }
      }
      for (const [xa, xb, py] of spans) {
        for (let px = xa; px <= xb; px++) {
          pts.push({ x: px, y: py, spanLen: xb - xa + 1, tag: `y=${py}` });
        }
      }
    } else {
      // Bresenham line from (3, 14) to (20, 4)
      let x0 = 3, y0 = 14, x1 = 20, y1 = 4;
      const dx = Math.abs(x1 - x0);
      const sx = x0 < x1 ? 1 : -1;
      const dy = -Math.abs(y1 - y0);
      const sy = y0 < y1 ? 1 : -1;
      let err = dx + dy;
      let x = x0, y = y0;
      for (;;) {
        pts.push({ x, y, spanLen: 1, tag: `err=${err}` });
        if (x === x1 && y === y1) break;
        const e2 = err << 1;
        if (e2 >= dy) { err += dy; x += sx; }
        if (e2 <= dx) { err += dx; y += sy; }
      }
    }
    return pts;
  }

  function renderStep3() {
    const pts = getPrimitivePixels(st.primMode);
    const cur = st.primCursor % pts.length;
    const active = pts[cur];

    const ctx = dom.c3Grid.getContext("2d");
    const gw = 24;
    const gh = 16;
    const cell = 14;
    const W = gw * cell;
    const H = gh * cell;

    ctx.fillStyle = "#090c13";
    ctx.fillRect(0, 0, W, H);

    // Grid lines
    ctx.strokeStyle = "rgba(255,255,255,0.06)";
    ctx.lineWidth = 1;
    for (let x = 0; x <= gw; x++) {
      ctx.beginPath();
      ctx.moveTo(x * cell + 0.5, 0);
      ctx.lineTo(x * cell + 0.5, H);
      ctx.stroke();
    }
    for (let y = 0; y <= gh; y++) {
      ctx.beginPath();
      ctx.moveTo(0, y * cell + 0.5);
      ctx.lineTo(W, y * cell + 0.5);
      ctx.stroke();
    }

    // Ghost full shape
    for (const p of pts) {
      ctx.fillStyle = "rgba(139, 128, 249, 0.14)";
      ctx.fillRect(p.x * cell + 1, p.y * cell + 1, cell - 2, cell - 2);
    }

    // Plotted pixels so far
    const fillHex =
      st.primMode === "tri" ? "#f2c14e" : st.primMode === "disc" ? "#34d399" : "#20e8f8";
    for (let i = 0; i <= cur; i++) {
      const p = pts[i];
      ctx.fillStyle = fillHex;
      ctx.fillRect(p.x * cell + 1.5, p.y * cell + 1.5, cell - 3, cell - 3);
    }

    // Highlight active hardware PLOT cursor
    ctx.strokeStyle = "#ffffff";
    ctx.lineWidth = 2;
    ctx.strokeRect(active.x * cell + 1, active.y * cell + 1, cell - 2, cell - 2);

    dom.regs3.innerHTML = regCells([
      ["R1 · PLOT X", String(68 + active.x), "cyan"],
      ["R2 · PLOT Y", String(55 + active.y), "cyan"],
      ["R12 · Span", `${active.spanLen} px`, "gold"],
      ["Plotted", `${cur + 1} / ${pts.length}`, "emerald"],
      ["Detail", active.tag, ""],
      ["Opcode", st.primMode === "line" ? "PLOT" : "LOOP; PLOT", "indigo"],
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
    dom.panes.forEach((p, i) => {
      p.hidden = i !== st.stepIdx;
    });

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
        st.llmAccumMs += dt;
        if (st.llmAccumMs >= 950) {
          st.llmAccumMs = 0;
          st.llmStepCursor = (st.llmStepCursor + 1) % Math.max(1, st.llmSampleSteps.length);
          renderStep0();
        }
      } else if (st.stepIdx === 1) {
        st.angAccumMs += dt;
        if (st.angAccumMs >= 420) {
          st.angAccumMs = 0;
          st.ang = (st.ang + 1) % 24;
          renderStep1();
        }
      } else if (st.stepIdx === 2) {
        st.stackAccumMs += dt;
        if (st.stackAccumMs >= 260) {
          st.stackAccumMs = 0;
          st.stackCursor = st.stackCursor >= st.stackTrace.length ? 1 : st.stackCursor + 1;
          renderStep2();
        }
      } else {
        st.primAccumMs += dt;
        if (st.primAccumMs >= 95) {
          st.primAccumMs = 0;
          st.primCursor += 1;
          renderStep3();
        }
      }
    }

    st.rafId = requestAnimationFrame(tick);
  }

  // Events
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

  dom.btnNextTok.addEventListener("click", () => {
    setPlaying(false);
    st.llmStepCursor = (st.llmStepCursor + 1) % Math.max(1, st.llmSampleSteps.length);
    renderStep0();
  });

  dom.angSlider.addEventListener("input", () => {
    setPlaying(false);
    st.ang = Number(dom.angSlider.value);
    renderStep1();
  });

  dom.btnStepVm.addEventListener("click", () => {
    setPlaying(false);
    st.stackCursor = st.stackCursor >= st.stackTrace.length ? 1 : st.stackCursor + 1;
    renderStep2();
  });
  dom.btnResetVm.addEventListener("click", () => {
    setPlaying(false);
    st.stackCursor = 1;
    renderStep2();
  });

  dom.primBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      st.primMode = btn.dataset.prim;
      st.primCursor = 0;
      dom.primBtns.forEach((b) => {
        const on = b.dataset.prim === st.primMode;
        b.classList.toggle("active", on);
        b.classList.toggle("ct-act-ghost", !on);
      });
      renderStep3();
    });
  });

  dom.btnStepPrim.addEventListener("click", () => {
    setPlaying(false);
    st.primCursor += 1;
    renderStep3();
  });
  dom.btnResetPrim.addEventListener("click", () => {
    st.primCursor = 0;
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
      buildLlmSamples();
      renderActiveVisual();
    },
  };
}
