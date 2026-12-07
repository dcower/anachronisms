/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX Turbo Persian Cats.
 *
 * Pairs verbatim SuperFX GSU-2 excerpts from `rom/src/gsu_fastgan.asm` with five
 * interactive hardware visualizers:
 *   01. 4-Ch Unrolled UMULT Pointwise Loop — L273–297 (Block 2)
 *   02. 9-Tap Depthwise 3x3 Kernel         — L523–544 (Block 4)
 *   03. Zero-Division Bit-Shift RMSNorm    — L651–667, L695–705 (Block 5)
 *   04. Instant 16x16 Preview 8x8 PLOT     — L1284–1306 (Block 11)
 *   05. 2x2 Pixel-Shuffle + 16-Slice PLOT  — L1349–1361, L1387–1418 (Block 12)
 */

import { bgr555ToHex, bgr555ToRgb } from "./fastgan.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "adc", "sub", "sbc", "xor", "or", "and", "cmp",
  "bpl", "bmi", "bne", "beq", "bge", "blt", "bra", "jmp",
  "hib", "lob", "swap", "move", "moves", "ibt", "iwt", "romb", "ramb",
  "getb", "getbh", "getbs", "inc", "dec", "ldw", "stw", "ldb", "stb",
  "lsr", "asr", "rol", "ror", "color", "plot", "rpix", "loop", "nop",
  "cache", "cmode", "stop",
]);

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightGsuLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+)|(#!?\$?-?[0-9A-Fa-f]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[2]) {
      out += `<span class="tok-lbl">${escHtml(tok)}</span>`;
    } else if (m[3]) {
      out += `<span class="tok-imm">${escHtml(tok)}</span>`;
    } else if (m[4]) {
      out += `<span class="tok-reg">${escHtml(tok)}</span>`;
    } else if (m[5] && GSU_OPCODES.has(tok.toLowerCase())) {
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
    id: "pw4",
    num: "01",
    shortTitle: "4-Ch UMULT 1×1",
    title: "4-Channel Unrolled UMULT Pointwise Kernel",
    blockTag: "Block 2 · $01:8400 · GsuRunPWBody (398/512 B)",
    lineRange: "L273–297",
    summary:
      "Weights are packed in 4-output-channel groups so one SRAM activation byte feeds four single-cycle UMULTs in parallel (37 cycles per 4 MACs = 9.25 cycles/MAC). The entire kernel + requantizer fits inside one 512-byte I-cache page.",
    lines: [
      [273, ".co_grp_loop:"],
      [274, "    ; 2. 4-output-channel unrolled UMULT loop (37 cycles / 4 MACs = 9.25 c/MAC!)"],
      [275, "    lms r1, (!V_CUR_IN)"],
      [276, "    lms r14, (!V_WCUR)"],
      [277, "    lms r12, (!V_CIN)"],
      [278, "    ibt r2, #0 : ibt r3, #0"],
      [279, "    ibt r4, #0 : ibt r5, #0"],
      [280, "    ibt r7, #0 : ibt r8, #0"],
      [281, "    ibt r9, #0"],
      [282, "    ibt r10, #0 : ibt r11, #0"],
      [283, "    move r13, r15"],
      [284, ".mac4_lp:"],
      [285, "    to r6 : ldb (r1)"],
      [286, "    getb : inc r14 : umult r6 : with r2 : add r0 : with r3 : adc r9"],
      [287, "    getb : inc r14 : umult r6 : with r4 : add r0 : with r5 : adc r9"],
      [288, "    getb : inc r14 : umult r6 : with r7 : add r0 : with r8 : adc r9"],
      [289, "    getb : inc r14 : umult r6 : with r10 : add r0 : with r11 : adc r9"],
      [290, "    loop"],
      [291, "    inc r1"],
      [293, "    sms (!V_WCUR), r14"],
      [294, "    sms (!V_ACC0_LO), r2  : sms (!V_ACC0_HI), r3"],
      [295, "    sms (!V_ACC1_LO), r4  : sms (!V_ACC1_HI), r5"],
      [296, "    sms (!V_ACC2_LO), r7  : sms (!V_ACC2_HI), r8"],
      [297, "    sms (!V_ACC3_LO), r10 : sms (!V_ACC3_HI), r11"],
    ],
  },
  {
    id: "dw9",
    num: "02",
    shortTitle: "9-Tap Depthwise",
    title: "9-Tap Depthwise 3×3 Spatial Kernel",
    blockTag: "Block 4 · $01:8800 · GsuRunDWChan (250/512 B)",
    lineRange: "L523–544",
    summary:
      "Instead of mixing channels inside 3×3 spatial passes, each channel convolves independently across 9 precomputed SRAM row pointers. Out-of-bounds edges load neutral biased zero (128) cleanly with zero border copies.",
    lines: [
      [523, "    ibt r10, #!V_TAP0"],
      [524, "    ibt r12, #9"],
      [525, "    move r13, r15"],
      [526, ".tap9_lp:"],
      [527, "    ldw (r10) : inc r10 : inc r10"],
      [528, "    moves r0, r0"],
      [529, "    beq .t_pad128 : nop"],
      [530, "    to r1 : add r8"],
      [531, "    to r6 : ldb (r1)"],
      [532, "    bra .t_mac : nop"],
      [533, ".t_pad128:"],
      [534, "    iwt r6, #128"],
      [535, ".t_mac:"],
      [536, "    getb : inc r14"],
      [537, "    umult r6"],
      [538, "    with r2 : add r0"],
      [539, "    with r3 : adc r9"],
      [540, "    with r7 : add r6"],
      [541, "    loop"],
      [542, "    nop"],
      [544, "    sms (!V_WCUR), r14"],
    ],
  },
  {
    id: "rms",
    num: "03",
    shortTitle: "Bit-Shift RMSNorm",
    title: "Zero-Division Power-of-Two RMSNorm + StyleMod",
    blockTag: "Block 5 · $01:8A00 · GsuRmsNormAda (197/512 B)",
    lineRange: "L651–667, L695–705",
    summary:
      "Locking every stage width to 32 or 64 channels removes all division from normalization: mean-square is a 5- or 6-bit right shift, followed by a split inverse-sqrt LUT lookup and hardware FMULT; ROL style scaling.",
    lines: [
      [651, ".sq_lp:"],
      [652, "    ldb (r1) : inc r1"],
      [653, "    sub r5"],
      [654, "    mult r0"],
      [655, "    with r2 : add r0"],
      [656, "    with r3 : adc r9"],
      [657, "    loop"],
      [658, "    nop"],
      [660, "    ; C in {32, 64}: shift right 5 for 32, or 6 for 64!"],
      [661, "    ibt r12, #5"],
      [662, ".ms5:"],
      [663, "    with r3 : lsr : with r2 : ror"],
      [664, "    dec r12 : bne .ms5 : nop"],
      [665, "    lms r0, (!V_C)"],
      [666, "    ibt r1, #32 : cmp r1 : beq .have_ms : nop"],
      [667, "    with r3 : lsr : with r2 : ror"],
      [null, "···"],
      [695, ".rn_ch_lp:"],
      [696, "    ldb (r1)"],
      [697, "    sub r5"],
      [698, "    lob : swap"],
      [699, "    move r6, r7"],
      [700, "    fmult"],
      [701, "    to r6 : ldw (r4) : inc r4 : inc r4"],
      [702, "    fmult : rol"],
      [703, "    to r2 : ldw (r4) : inc r4 : inc r4"],
      [704, "    add r2"],
      [705, "    add r5"],
    ],
  },
  {
    id: "prev16",
    num: "04",
    shortTitle: "16×16 8×8 PLOT",
    title: "Instant 16×16 Coarse Preview via 8×8 Hardware PLOT",
    blockTag: "Block 11 · $01:9600 · GsuPlotPreview16 (202/512 B)",
    lineRange: "L1284–1306",
    summary:
      "At 1.28s, Stages 0–2 finish and the preview head resolves each of the 256 coarse pixels through the 32 KB RGB555 LUT, then fires an unrolled 8-PLOT loop across 8 scanlines to fill the 128×128 Mode 3 framebuffer in one burst.",
    lines: [
      [1284, "    add r0 : add r0 : swap"],
      [1285, "    or r7"],
      [1287, "    move r14, r0"],
      [1288, "    getb                     ; R0 = mode3_idx (4..255)"],
      [1290, "    lms r4, (!V_PLOT_IDX)"],
      [1291, "    stb (r4) : inc r4"],
      [1292, "    sms (!V_PLOT_IDX), r4"],
      [1294, "    ; Plot solid 8x8 block at (col*8, row*8) using hardware COLOR + PLOT!"],
      [1295, "    color"],
      [1296, "    lms r0, (!V_PLOT_COL) : add r0 : add r0 : to r1 : add r0 ; R1 = col * 8"],
      [1297, "    lms r0, (!V_PLOT_ROW) : add r0 : add r0 : to r2 : add r0 ; R2 = row * 8"],
      [1298, "    ibt r3, #8"],
      [1299, "    ibt r12, #8"],
      [1300, "    move r13, r15"],
      [1301, ".p16_blk_lp:"],
      [1302, "    plot : plot : plot : plot : plot : plot : plot : plot"],
      [1303, "    with r1 : sub r3"],
      [1304, "    inc r2"],
      [1305, "    loop"],
      [1306, "    nop"],
    ],
  },
  {
    id: "ps2x2",
    num: "05",
    shortTitle: "2×2 Pixel-Shuffle",
    title: "Zero-Copy 2×2 Pixel-Shuffle Unpack + 16-Slice PLOT",
    blockTag: "Block 12 · $01:9800 · GsuPlotStripPS (234/512 B)",
    lineRange: "L1349–1361, L1387–1418",
    summary:
      "Stage 3 outputs 12 channels per 32×32 pixel ([TL, TR, BL, BR] RGB). Instead of allocating a 64×64 buffer, GsuPlotStripPS strides through S32_RGB12 by +384 and +6 bytes on the fly, dithers at exact (y64, x64), and fires 2×2 hardware PLOTs directly into VRAM tiles.",
    lines: [
      [1349, "    ; Compute start ptr = !S32_RGB12 + (row4 >= 2 ? 384 : 0) + ((row4 & 1) ? 6 : 0)"],
      [1350, "    iwt r2, #!S32_RGB12"],
      [1351, "    lms r0, (!V_PLOT_ROW)"],
      [1352, "    and #2 : beq .ps_no_ry1 : nop"],
      [1353, "    iwt r1, #384"],
      [1354, "    with r2 : add r1"],
      [1355, ".ps_no_ry1:"],
      [1356, "    lms r0, (!V_PLOT_ROW)"],
      [1357, "    and #1 : beq .ps_no_dy1 : nop"],
      [1358, "    ibt r1, #6"],
      [1359, "    with r2 : add r1"],
      [1360, ".ps_no_dy1:"],
      [1361, "    sms (!V_PLOT_SRC), r2"],
      [null, "···"],
      [1387, "    ; b5 << 10 -> R0 = bgr555; if (col & 1) == 1, skip 6B to next x32 pixel!"],
      [1388, "    to r8 : ldb (r4) : inc r4"],
      [1389, "    lms r0, (!V_PLOT_COL) : and #1"],
      [1390, "    beq .ps_no_skip : nop"],
      [1391, "    ibt r1, #6"],
      [1392, "    with r4 : add r1"],
      [1393, ".ps_no_skip:"],
      [null, "···"],
      [1411, "    color"],
      [1412, "    lms r0, (!V_PLOT_COL) : to r1 : add r0 ; R1 = col * 2"],
      [1413, "    lms r0, (!V_GY)       : to r2 : add r0 ; R2 = gy * 2"],
      [1414, "    plot"],
      [1415, "    plot"],
      [1416, "    dec r1 : dec r1 : inc r2"],
      [1417, "    plot"],
      [1418, "    plot"],
    ],
  },
];

const DEMO_PATCH_6X6 = [
  118, 134, 152, 160, 142, 121,
  126, 158, 194, 188, 162, 130,
  132, 176, 212, 205, 171, 135,
  129, 168, 196, 190, 164, 128,
  122, 148, 165, 158, 141, 119,
  114, 128, 139, 134, 124, 112,
];

const DEMO_KERNEL_3X3 = [112, 148, 116, 152, 196, 146, 114, 142, 110];

function fmtHex4(v) {
  return "$" + ((v & 0xffff) >>> 0).toString(16).toUpperCase().padStart(4, "0");
}

function fmtSigned(v) {
  return v >= 0 ? `+${v}` : `${v}`;
}

export function createFastCodeTour(container) {
  if (!container) {
    return { setVisible() {}, init() {}, updateCat() {} };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,
    model: null,
    cat: null,

    // Step 0: 4-ch UMULT loop
    pwCi: 0,
    pwAccumMs: 0,

    // Step 1: 9-tap DW
    convPos: "center",
    tapIdx: 4,
    tapAccumMs: 0,

    // Step 2: Bit-shift RMSNorm
    rmsWidth: 32, // 32 or 64
    rmsX: 52,
    rmsGain: 5120,

    // Step 3: 16x16 8x8 PLOT
    prevCursor: 85, // 0..255
    prevAccumMs: 0,

    // Step 4: 2x2 Pixel-Shuffle unpack
    psRow4: 1, // 0..3 inside 4x64 slice
    psCol64: 13, // 0..63
    psAccumMs: 0,

    lastTs: 0,
    rafId: 0,
  };

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_fastgan.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 · 16 I-Cache Blocks (max 398/512 B)</span>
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
          <button type="button" class="ct-btn" id="fast-ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="fast-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="fast-ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="fast-ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_fastgan.asm</span>
            <span class="ct-editor-range" id="fast-ct-range">L273–297</span>
          </div>
          <div class="ct-code-body" id="fast-ct-code">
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
          <svg class="ct-bridge-svg" id="fast-ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="fast-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="var(--gold)" stop-opacity="0.95" />
                <stop offset="100%" stop-color="var(--emerald)" stop-opacity="0.95" />
              </linearGradient>
              <filter id="fast-brace-glow" x="-30%" y="-10%" width="160%" height="120%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="fast-ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="fast-ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="fast-ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="fast-ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="fast-ct-conn-dot" r="4.5" class="ct-conn-dot" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span class="ct-mobile-link-tag" id="fast-ct-mobile-tag">L273–297 → Live GSU-2 State</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="fast-ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="fast-ct-vis-step">01 / 05</span>
              <span class="ct-vis-tag" id="fast-ct-vis-tag">Block 2 · $01:8400</span>
            </div>
            <h4 class="ct-vis-title" id="fast-ct-vis-title"></h4>
            <p class="ct-vis-desc" id="fast-ct-vis-desc"></p>

            <!-- Pane 0: 4-Channel Unrolled UMULT -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap">1 Activation Byte (R6) → 4 Interleaved ROM Weights → 4 Accumulators</div>
                <canvas id="fast-ct-c0" width="360" height="154"></canvas>
              </div>
              <div class="ct-icache-strip">
                <div class="ct-icache-head">
                  <span>Block 2 · GsuRunPWBody</span>
                  <span class="emerald">398 / 512 B (77.7%) · 0 I-cache misses</span>
                </div>
                <div class="ct-icache-bar"><span style="width: 77.7%"></span></div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="fast-ct-step-ci">Step Channel ci →</button>
              </div>
              <div class="ct-reg-grid" id="fast-ct-regs-0"></div>
            </div>

            <!-- Pane 1: 9-Tap Depthwise 3x3 -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">3×3 Tap Window (V_TAP0..8)</div>
                  <canvas id="fast-ct-c1-win" width="176" height="156"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">9-Tap UMULT Accumulator</div>
                  <canvas id="fast-ct-c1-acc" width="176" height="156"></canvas>
                </div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-chip-btn active" data-ct-pos="center">Center (2,2)</button>
                <button type="button" class="ct-chip-btn" data-ct-pos="edge">Left Edge (0,2)</button>
                <button type="button" class="ct-chip-btn" data-ct-pos="corner">Top-Left (0,0)</button>
                <button type="button" class="ct-act-btn" id="fast-ct-step-tap">Step Tap →</button>
              </div>
              <div class="ct-reg-grid" id="fast-ct-regs-1"></div>
            </div>

            <!-- Pane 2: Zero-Division Bit-Shift RMSNorm -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap">Pure Right-Shift MeanSq → INVSQRT LUT → FMULT; ROL StyleMod</div>
                <canvas id="fast-ct-c2-rms" width="360" height="148"></canvas>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-chip-btn active" data-ct-c="32">C = 32 (>> 5)</button>
                <button type="button" class="ct-chip-btn" data-ct-c="64">C = 64 (>> 6)</button>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="fast-ct-rms-x">
                  <span>Channel Value (x − 128)</span>
                  <span class="mono gold" id="fast-ct-rms-x-val">+52</span>
                </label>
                <input type="range" class="studio-range" id="fast-ct-rms-x" min="-120" max="120" value="52" />
              </div>
              <div class="ct-reg-grid" id="fast-ct-regs-2"></div>
            </div>

            <!-- Pane 3: Instant 16x16 Preview 8x8 PLOT -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">16×16 Preview Grid (click cell)</div>
                  <canvas id="fast-ct-c3-prev" width="176" height="176"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">Hardware 8×8 PLOT Burst</div>
                  <canvas id="fast-ct-c3-plot" width="176" height="176"></canvas>
                </div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="fast-ct-step-prev">Step Block →</button>
              </div>
              <div class="ct-reg-grid" id="fast-ct-regs-3"></div>
            </div>

            <!-- Pane 4: 2x2 Pixel-Shuffle Unpack + 16-Slice PLOT -->
            <div class="ct-pane" data-ct-pane="4" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">S32_RGB12 [TL, TR, BL, BR] Stride</div>
                  <canvas id="fast-ct-c4-mem" width="176" height="168"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">Unpacked 4×64 Slice → 2×2 PLOT</div>
                  <canvas id="fast-ct-c4-out" width="176" height="168"></canvas>
                </div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-chip-btn" data-ct-row4="0">row 0 (TL/TR)</button>
                <button type="button" class="ct-chip-btn active" data-ct-row4="1">row 1 (BL/BR)</button>
                <button type="button" class="ct-chip-btn" data-ct-row4="2">row 2 (+384)</button>
                <button type="button" class="ct-chip-btn" data-ct-row4="3">row 3 (+390)</button>
              </div>
              <div class="ct-reg-grid" id="fast-ct-regs-4"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    codeBody: container.querySelector("#fast-ct-code"),
    range: container.querySelector("#fast-ct-range"),
    mobileTag: container.querySelector("#fast-ct-mobile-tag"),
    visualCard: container.querySelector("#fast-ct-visual-card"),
    visStep: container.querySelector("#fast-ct-vis-step"),
    visTag: container.querySelector("#fast-ct-vis-tag"),
    visTitle: container.querySelector("#fast-ct-vis-title"),
    visDesc: container.querySelector("#fast-ct-vis-desc"),
    bridgeSvg: container.querySelector("#fast-ct-bridge-svg"),
    bracePath: container.querySelector("#fast-ct-brace-path"),
    connGlow: container.querySelector("#fast-ct-conn-glow"),
    connPath: container.querySelector("#fast-ct-conn-path"),
    connPulse: container.querySelector("#fast-ct-conn-pulse"),
    connDot: container.querySelector("#fast-ct-conn-dot"),
    btnPrev: container.querySelector("#fast-ct-prev"),
    btnPlay: container.querySelector("#fast-ct-play"),
    btnNext: container.querySelector("#fast-ct-next"),
    pills: Array.from(container.querySelectorAll("[data-ct-step]")),
    blocks: Array.from(container.querySelectorAll("[data-ct-block]")),
    panes: Array.from(container.querySelectorAll("[data-ct-pane]")),

    c0: container.querySelector("#fast-ct-c0"),
    btnStepCi: container.querySelector("#fast-ct-step-ci"),
    regs0: container.querySelector("#fast-ct-regs-0"),

    c1Win: container.querySelector("#fast-ct-c1-win"),
    c1Acc: container.querySelector("#fast-ct-c1-acc"),
    posBtns: Array.from(container.querySelectorAll("[data-ct-pos]")),
    btnStepTap: container.querySelector("#fast-ct-step-tap"),
    regs1: container.querySelector("#fast-ct-regs-1"),

    c2Rms: container.querySelector("#fast-ct-c2-rms"),
    cBtns: Array.from(container.querySelectorAll("[data-ct-c]")),
    rmsXSlider: container.querySelector("#fast-ct-rms-x"),
    rmsXVal: container.querySelector("#fast-ct-rms-x-val"),
    regs2: container.querySelector("#fast-ct-regs-2"),

    c3Prev: container.querySelector("#fast-ct-c3-prev"),
    c3Plot: container.querySelector("#fast-ct-c3-plot"),
    btnStepPrev: container.querySelector("#fast-ct-step-prev"),
    regs3: container.querySelector("#fast-ct-regs-3"),

    c4Mem: container.querySelector("#fast-ct-c4-mem"),
    c4Out: container.querySelector("#fast-ct-c4-out"),
    row4Btns: Array.from(container.querySelectorAll("[data-ct-row4]")),
    regs4: container.querySelector("#fast-ct-regs-4"),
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

  // ---- Step 0: 4-Channel Unrolled UMULT ----
  function renderStep0() {
    const ctx = dom.c0.getContext("2d");
    const w = dom.c0.width;
    const h = dom.c0.height;
    ctx.fillStyle = "#090c13";
    ctx.fillRect(0, 0, w, h);

    const ci = st.pwCi & 31;
    const actByte = st.cat?.stageMaps?.s2 ? st.cat.stageMaps.s2[ci] : 148 + ((ci * 11) % 60);
    const weights = [164, 98, 192, 114].map((v, k) => (v + ci * (k + 3)) & 255);
    const prods = weights.map((wt) => actByte * wt);

    // Draw R6 activation box on left
    ctx.fillStyle = "rgba(242, 193, 78, 0.16)";
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 1.6;
    ctx.fillRect(14, 48, 70, 54);
    ctx.strokeRect(14, 48, 70, 54);
    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 10px ui-monospace, monospace";
    ctx.fillText(`R6 (ci=${ci})`, 20, 68);
    ctx.fillStyle = "#eef1f6";
    ctx.font = "bold 14px ui-monospace, monospace";
    ctx.fillText(String(actByte), 36, 90);

    // Four parallel UMULT lanes
    const laneCols = ["#38bdf8", "#34d399", "#f2c14e", "#a78bfa"];
    const regNames = ["R3:R2", "R5:R4", "R8:R7", "R11:R10"];
    for (let k = 0; k < 4; k++) {
      const y = 14 + k * 34;
      ctx.strokeStyle = laneCols[k];
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(84, 75);
      ctx.lineTo(120, y + 13);
      ctx.stroke();

      // Weight box
      ctx.fillStyle = "rgba(255,255,255,0.04)";
      ctx.strokeStyle = laneCols[k];
      ctx.fillRect(120, y, 76, 26);
      ctx.strokeRect(120, y, 76, 26);
      ctx.fillStyle = laneCols[k];
      ctx.font = "9.5px ui-monospace, monospace";
      ctx.fillText(`w[co+${k}]=${weights[k]}`, 125, y + 16);

      // Arrow to accumulator
      ctx.beginPath();
      ctx.moveTo(196, y + 13);
      ctx.lineTo(222, y + 13);
      ctx.stroke();

      // Accumulator box
      ctx.fillStyle = "rgba(52, 211, 153, 0.1)";
      ctx.strokeStyle = "rgba(255,255,255,0.22)";
      ctx.fillRect(222, y, 126, 26);
      ctx.strokeRect(222, y, 126, 26);
      ctx.fillStyle = "#eef1f6";
      ctx.fillText(`${regNames[k]} += ${prods[k]}`, 228, y + 16);
    }

    dom.regs0.innerHTML = regCells([
      ["R12 · Loop", `${32 - ci} left`, "gold"],
      ["R6 · a_u8", String(actByte), "cyan"],
      ["UMULT", "1 cycle × 4", "emerald"],
      ["R3:R2 · co+0", `+${prods[0]}`, ""],
      ["R5:R4 · co+1", `+${prods[1]}`, ""],
      ["Throughput", "9.25 c/MAC", "gold"],
    ]);
  }

  // ---- Step 1: 9-Tap Depthwise 3x3 ----
  function renderStep1() {
    const posMap = { center: { gx: 2, gy: 2 }, edge: { gx: 0, gy: 2 }, corner: { gx: 0, gy: 0 } };
    const { gx, gy } = posMap[st.convPos] || posMap.center;
    dom.posBtns.forEach((b) => b.classList.toggle("active", b.dataset.ctPos === st.convPos));

    const cw = dom.c1Win.getContext("2d");
    const ww = dom.c1Win.width;
    const hw = dom.c1Win.height;
    cw.fillStyle = "#090c13";
    cw.fillRect(0, 0, ww, hw);

    const cell = 22;
    const ox = 22;
    const oy = 12;

    for (let y = 0; y < 6; y++) {
      for (let x = 0; x < 6; x++) {
        const v = DEMO_PATCH_6X6[y * 6 + x];
        const lum = Math.max(25, Math.min(230, v));
        cw.fillStyle = `rgb(${Math.round(lum * 0.85)},${Math.round(lum * 0.72)},${Math.round(lum * 0.55)})`;
        cw.fillRect(ox + x * cell, oy + y * cell, cell - 1, cell - 1);
      }
    }

    const activeTap = st.tapIdx % 9;
    let sumAW = 0;
    let sumA = 0;
    let curVal = 128;
    let curOob = false;
    let curW = 128;

    for (let k = 0; k < 9; k++) {
      const dy = Math.floor(k / 3) - 1;
      const dx = (k % 3) - 1;
      const tx = gx + dx;
      const ty = gy + dy;
      const oob = tx < 0 || tx >= 6 || ty < 0 || ty >= 6;
      const aVal = oob ? 128 : DEMO_PATCH_6X6[ty * 6 + tx];
      const wVal = DEMO_KERNEL_3X3[k];
      if (k <= activeTap) {
        sumAW += aVal * wVal;
        sumA += aVal;
      }
      if (k === activeTap) {
        curVal = aVal;
        curOob = oob;
        curW = wVal;
      }

      const px = ox + tx * cell;
      const py = oy + ty * cell;
      if (oob) {
        cw.fillStyle = "rgba(139, 128, 249, 0.32)";
        cw.fillRect(px, py, cell - 1, cell - 1);
      }
      cw.strokeStyle = k === activeTap ? "#34d399" : oob ? "#8b80f9" : "rgba(242,193,78,0.65)";
      cw.lineWidth = k === activeTap ? 2.2 : 1;
      cw.strokeRect(px + 0.5, py + 0.5, cell - 2, cell - 2);
    }

    // Right canvas: 9 tap product bars
    const ca = dom.c1Acc.getContext("2d");
    const wa = dom.c1Acc.width;
    const ha = dom.c1Acc.height;
    ca.fillStyle = "#090c13";
    ca.fillRect(0, 0, wa, ha);

    for (let k = 0; k < 9; k++) {
      const dy = Math.floor(k / 3) - 1;
      const dx = (k % 3) - 1;
      const tx = gx + dx;
      const ty = gy + dy;
      const oob = tx < 0 || tx >= 6 || ty < 0 || ty >= 6;
      const aVal = oob ? 128 : DEMO_PATCH_6X6[ty * 6 + tx];
      const prod = aVal * DEMO_KERNEL_3X3[k];
      const y = 10 + k * 15;
      const barW = Math.max(4, Math.round((prod / 45000) * (wa - 58)));
      ca.fillStyle = k === activeTap ? "#34d399" : k < activeTap ? "rgba(242,193,78,0.75)" : "rgba(255,255,255,0.12)";
      ca.fillRect(46, y, barW, 10);
      ca.fillStyle = k === activeTap ? "#eef1f6" : "#98a2b3";
      ca.font = "9px ui-monospace, monospace";
      ca.fillText(`t${k}${oob ? "*" : ""}`, 8, y + 9);
    }

    dom.regs1.innerHTML = regCells([
      ["Tap k", `${activeTap} / 8`, "gold"],
      ["R6 · a_u8", curOob ? "128 (pad)" : String(curVal), curOob ? "indigo" : "emerald"],
      ["w_u8", String(curW), ""],
      ["R3:R2 sumAW", String(sumAW), "gold"],
      ["R7 · sumA", String(sumA), ""],
      ["Block 4", "250 / 512 B", "emerald"],
    ]);
  }

  // ---- Step 2: Zero-Division Bit-Shift RMSNorm ----
  function renderStep2() {
    const c = st.rmsWidth;
    const xI8 = st.rmsX;
    dom.cBtns.forEach((b) => b.classList.toggle("active", Number(b.dataset.ctC) === c));
    dom.rmsXVal.textContent = fmtSigned(xI8);

    const shift = c === 32 ? 5 : 6;
    const sumSq = c * Math.max(256, Math.round((xI8 * xI8) * 0.65 + 420));
    const meanSq = sumSq >> shift;
    const useLo = meanSq < 256;
    let invRms = 1400;
    if (st.model) {
      invRms = useLo ? st.model.invsqrtLo[meanSq] : st.model.invsqrtHi[Math.min(255, meanSq >> 6)];
    }
    const hNormQ8 = ((xI8 << 8) * invRms) >> 16;
    const yOut = Math.max(-128, Math.min(127, ((hNormQ8 * st.rmsGain) >> 15) + 6));

    const ctx = dom.c2Rms.getContext("2d");
    const w = dom.c2Rms.width;
    const h = dom.c2Rms.height;
    ctx.fillStyle = "#090c13";
    ctx.fillRect(0, 0, w, h);

    // Plot INVSQRT curve + highlight active lookup
    ctx.strokeStyle = "rgba(56, 189, 248, 0.7)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    for (let px = 0; px < w - 32; px++) {
      const m = (px / (w - 32)) * 2048;
      const inv = Math.min(8000, 65536 / Math.sqrt(m + 4));
      const py = h - 24 - (inv / 8000) * (h - 46);
      if (px === 0) ctx.moveTo(16 + px, py);
      else ctx.lineTo(16 + px, py);
    }
    ctx.stroke();

    // Active point
    const actX = 16 + Math.min(w - 36, (meanSq / 2048) * (w - 32));
    const actY = h - 24 - (Math.min(8000, invRms) / 8000) * (h - 46);
    ctx.fillStyle = "#f2c14e";
    ctx.beginPath();
    ctx.arc(actX, actY, 5, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = "#98a2b3";
    ctx.font = "10px ui-monospace, monospace";
    ctx.fillText(`mean_sq = sum_sq >> ${shift} = ${meanSq} (${useLo ? "INVSQRT_LO" : "INVSQRT_HI"})`, 14, 18);
    ctx.fillStyle = "#34d399";
    ctx.fillText(`FMULT; ROL -> out_u8 = ${yOut + 128} (${fmtSigned(yOut)})`, 14, h - 8);

    dom.regs2.innerHTML = regCells([
      ["V_C", `${c} ch`, "gold"],
      ["Bit Shift", `>> ${shift} (0 div)`, "emerald"],
      ["mean_sq", String(meanSq), ""],
      ["R7 inv_rms", String(invRms), "cyan"],
      ["h_norm_q8", String(hNormQ8), ""],
      ["out_u8", String(yOut + 128), "gold"],
    ]);
  }

  // ---- Step 3: Instant 16x16 Preview 8x8 PLOT ----
  function renderStep3() {
    const idx = st.prevCursor & 255;
    const row = idx >> 4;
    const col = idx & 15;
    const pal = st.model?.paletteRgba;
    const cgramIdx = st.cat?.prev16Idx ? st.cat.prev16Idx[idx] : 42;
    const hex = st.model ? bgr555ToHex(st.model.cgramPal[cgramIdx]) : "#d9a066";

    // Left: 16x16 preview grid with cursor
    const cp = dom.c3Prev.getContext("2d", { alpha: false });
    const wp = dom.c3Prev.width;
    cp.fillStyle = "#090c13";
    cp.fillRect(0, 0, wp, wp);
    const cell = wp / 16;

    if (st.cat?.prev16Idx && pal) {
      const off = document.createElement("canvas");
      off.width = 16;
      off.height = 16;
      const octx = off.getContext("2d");
      const img = octx.createImageData(16, 16);
      const u32 = new Uint32Array(img.data.buffer);
      for (let i = 0; i < 256; i++) u32[i] = pal[st.cat.prev16Idx[i]];
      octx.putImageData(img, 0, 0);
      cp.imageSmoothingEnabled = false;
      cp.drawImage(off, 0, 0, wp, wp);
    }

    cp.strokeStyle = "#38bdf8";
    cp.lineWidth = 2;
    cp.strokeRect(col * cell + 1, row * cell + 1, cell - 2, cell - 2);

    // Right: magnified 8x8 hardware PLOT burst showing 64 plotted pixels
    const cb = dom.c3Plot.getContext("2d");
    const wb = dom.c3Plot.width;
    cb.fillStyle = "#090c13";
    cb.fillRect(0, 0, wb, wb);
    const pad = 16;
    const pxCell = (wb - pad * 2) / 8;
    for (let y = 0; y < 8; y++) {
      for (let x = 0; x < 8; x++) {
        cb.fillStyle = hex;
        cb.fillRect(pad + x * pxCell + 1, pad + y * pxCell + 1, pxCell - 2, pxCell - 2);
      }
    }
    cb.strokeStyle = "#f2c14e";
    cb.lineWidth = 1.5;
    cb.strokeRect(pad, pad, wb - pad * 2, wb - pad * 2);
    cb.fillStyle = "#eef1f6";
    cb.font = "9.5px ui-monospace, monospace";
    cb.fillText(`PLOT (${col * 8}..${col * 8 + 7}, ${row * 8}..${row * 8 + 7})`, 14, wb - 4);

    dom.regs3.innerHTML = regCells([
      ["Cell (r,c)", `(${row}, ${col})`, "cyan"],
      ["CGRAM #", String(cgramIdx), "gold"],
      ["R1 · X_fb", String(col * 8), ""],
      ["R2 · Y_fb", String(row * 8), ""],
      ["PLOTs/cell", "64 (8×8)", "emerald"],
      ["bsnes Time", "1.28s (F77)", "gold"],
    ]);
  }

  // ---- Step 4: 2x2 Pixel-Shuffle Unpack + 16-Slice PLOT ----
  function renderStep4() {
    const row4 = st.psRow4 & 3;
    const col64 = st.psCol64 & 63;
    dom.row4Btns.forEach((b) => b.classList.toggle("active", Number(b.dataset.ctRow4) === row4));

    const ry = row4 >> 1; // 0 or 1
    const dy = row4 & 1; // 0 (top) or 1 (bottom)
    const rx = col64 >> 1; // 0..31
    const dx = col64 & 1; // 0 (left) or 1 (right)
    const startOff = (ry ? 384 : 0) + (dy ? 6 : 0);
    const curOff = ry * 384 + rx * 12 + dy * 6 + dx * 3;
    const quadNames = ["TL (0..2)", "TR (3..5)", "BL (6..8)", "BR (9..11)"];
    const quadIdx = dy * 2 + dx;

    // Left: 12-channel S32_RGB12 layout for one 32x32 pixel
    const cm = dom.c4Mem.getContext("2d");
    const wm = dom.c4Mem.width;
    const hm = dom.c4Mem.height;
    cm.fillStyle = "#090c13";
    cm.fillRect(0, 0, wm, hm);

    const qCols = ["#38bdf8", "#f2c14e", "#34d399", "#a78bfa"];
    for (let q = 0; q < 4; q++) {
      const y = 14 + q * 34;
      const isAct = q === quadIdx;
      cm.fillStyle = isAct ? "rgba(242,193,78,0.18)" : "rgba(255,255,255,0.04)";
      cm.strokeStyle = isAct ? qCols[q] : "rgba(255,255,255,0.14)";
      cm.lineWidth = isAct ? 1.8 : 1;
      cm.fillRect(12, y, wm - 24, 26);
      cm.strokeRect(12, y, wm - 24, 26);
      cm.fillStyle = isAct ? qCols[q] : "#98a2b3";
      cm.font = "10px ui-monospace, monospace";
      cm.fillText(`ch ${quadNames[q]} · RGB`, 20, y + 17);
    }
    cm.fillStyle = "#98a2b3";
    cm.font = "9px ui-monospace, monospace";
    cm.fillText(`row4=${row4} start: +${startOff}B`, 12, hm - 6);

    // Right: 2x2 unpacked quadrant grid showing active output subpixel
    const co = dom.c4Out.getContext("2d");
    const wo = dom.c4Out.width;
    const ho = dom.c4Out.height;
    co.fillStyle = "#090c13";
    co.fillRect(0, 0, wo, ho);

    const box = 58;
    const gx0 = (wo - box * 2) / 2;
    const gy0 = 18;
    const labels = ["TL", "TR", "BL", "BR"];
    for (let q = 0; q < 4; q++) {
      const qy = q >> 1;
      const qx = q & 1;
      const isAct = q === quadIdx;
      const bx = gx0 + qx * box;
      const by = gy0 + qy * box;
      co.fillStyle = isAct ? "rgba(56, 189, 248, 0.28)" : "rgba(255,255,255,0.05)";
      co.strokeStyle = isAct ? "#38bdf8" : "rgba(255,255,255,0.18)";
      co.lineWidth = isAct ? 2.2 : 1;
      co.fillRect(bx + 2, by + 2, box - 4, box - 4);
      co.strokeRect(bx + 2, by + 2, box - 4, box - 4);
      co.fillStyle = isAct ? "#eef1f6" : "#98a2b3";
      co.font = "bold 11px ui-monospace, monospace";
      co.fillText(labels[q], bx + 20, by + 27);
      co.font = "9px ui-monospace, monospace";
      co.fillText(`2×2 PLOT`, bx + 8, by + 43);
    }
    co.fillStyle = "#34d399";
    co.font = "9.5px ui-monospace, monospace";
    co.fillText(`col&1=${dx} -> ${dx ? "skip +6B" : "next +3B"}`, 14, ho - 8);

    dom.regs4.innerHTML = regCells([
      ["V_PLOT_ROW", `${row4} / 3`, "gold"],
      ["V_PLOT_COL", `${col64} / 63`, "cyan"],
      ["S32_RGB12", fmtHex4(0x9000 + curOff), ""],
      ["Subpixel", labels[quadIdx], "emerald"],
      ["Skip Odd", dx ? "+6 bytes" : "0 bytes", ""],
      ["DMA/Slice", "1,024 B", "gold"],
    ]);
  }

  function renderActiveStep() {
    if (st.stepIdx === 0) renderStep0();
    else if (st.stepIdx === 1) renderStep1();
    else if (st.stepIdx === 2) renderStep2();
    else if (st.stepIdx === 3) renderStep3();
    else renderStep4();
  }

  function selectStep(idx, scrollEditor = false) {
    st.stepIdx = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
    const s = STEPS[st.stepIdx];
    dom.range.textContent = s.lineRange;
    dom.mobileTag.textContent = `${s.lineRange} → Live GSU-2 State`;
    dom.visStep.textContent = `${s.num} / 0${STEPS.length}`;
    dom.visTag.textContent = s.blockTag;
    dom.visTitle.textContent = s.title;
    dom.visDesc.textContent = s.summary;

    dom.pills.forEach((p, i) => {
      const on = i === st.stepIdx;
      p.classList.toggle("active", on);
      p.setAttribute("aria-selected", String(on));
    });
    dom.blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    dom.panes.forEach((pane, i) => {
      pane.hidden = i !== st.stepIdx;
    });

    if (scrollEditor && dom.blocks[st.stepIdx]) {
      dom.blocks[st.stepIdx].scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
    renderActiveStep();
    requestAnimationFrame(updateBridge);
  }

  function tick(ts) {
    if (!st.visible) {
      st.rafId = 0;
      return;
    }
    const dt = st.lastTs ? Math.min(100, ts - st.lastTs) : 16;
    st.lastTs = ts;

    if (st.playing) {
      if (st.stepIdx === 0) {
        st.pwAccumMs += dt;
        if (st.pwAccumMs >= 380) {
          st.pwAccumMs = 0;
          st.pwCi = (st.pwCi + 1) & 31;
          renderStep0();
        }
      } else if (st.stepIdx === 1) {
        st.tapAccumMs += dt;
        if (st.tapAccumMs >= 460) {
          st.tapAccumMs = 0;
          st.tapIdx = (st.tapIdx + 1) % 9;
          renderStep1();
        }
      } else if (st.stepIdx === 3) {
        st.prevAccumMs += dt;
        if (st.prevAccumMs >= 260) {
          st.prevAccumMs = 0;
          st.prevCursor = (st.prevCursor + 1) & 255;
          renderStep3();
        }
      } else if (st.stepIdx === 4) {
        st.psAccumMs += dt;
        if (st.psAccumMs >= 420) {
          st.psAccumMs = 0;
          st.psCol64 = (st.psCol64 + 1) & 63;
          renderStep4();
        }
      }
    }

    st.rafId = requestAnimationFrame(tick);
  }

  // Event bindings
  dom.pills.forEach((p) => {
    p.addEventListener("click", () => selectStep(Number(p.dataset.ctStep), true));
  });
  dom.blocks.forEach((b) => {
    b.addEventListener("click", () => selectStep(Number(b.dataset.ctBlock), false));
  });
  dom.btnPrev.addEventListener("click", () => selectStep(st.stepIdx - 1, true));
  dom.btnNext.addEventListener("click", () => selectStep(st.stepIdx + 1, true));
  dom.btnPlay.addEventListener("click", () => {
    st.playing = !st.playing;
    dom.btnPlay.classList.toggle("active", st.playing);
    dom.btnPlay.setAttribute("aria-pressed", String(st.playing));
    dom.btnPlay.textContent = st.playing ? "❚❚ Pause" : "▶ Play";
  });

  dom.btnStepCi.addEventListener("click", () => {
    st.pwCi = (st.pwCi + 1) & 31;
    renderStep0();
  });
  dom.posBtns.forEach((b) => {
    b.addEventListener("click", () => {
      st.convPos = b.dataset.ctPos;
      renderStep1();
    });
  });
  dom.btnStepTap.addEventListener("click", () => {
    st.tapIdx = (st.tapIdx + 1) % 9;
    renderStep1();
  });
  dom.cBtns.forEach((b) => {
    b.addEventListener("click", () => {
      st.rmsWidth = Number(b.dataset.ctC);
      renderStep2();
    });
  });
  dom.rmsXSlider.addEventListener("input", () => {
    st.rmsX = Number(dom.rmsXSlider.value);
    renderStep2();
  });
  dom.btnStepPrev.addEventListener("click", () => {
    st.prevCursor = (st.prevCursor + 1) & 255;
    renderStep3();
  });
  dom.c3Prev.addEventListener("click", (e) => {
    const rect = dom.c3Prev.getBoundingClientRect();
    const cx = Math.min(15, Math.max(0, Math.floor(((e.clientX - rect.left) / rect.width) * 16)));
    const cy = Math.min(15, Math.max(0, Math.floor(((e.clientY - rect.top) / rect.height) * 16)));
    st.prevCursor = cy * 16 + cx;
    renderStep3();
  });
  dom.row4Btns.forEach((b) => {
    b.addEventListener("click", () => {
      st.psRow4 = Number(b.dataset.ctRow4);
      renderStep4();
    });
  });

  dom.codeBody.addEventListener("scroll", updateBridge, { passive: true });
  window.addEventListener("resize", updateBridge);
  selectStep(0, false);

  return {
    init(model) {
      st.model = model;
      renderActiveStep();
    },
    updateCat(catSession) {
      st.cat = catSession;
      if (st.visible) renderActiveStep();
    },
    setVisible(vis) {
      st.visible = Boolean(vis);
      if (st.visible) {
        renderActiveStep();
        requestAnimationFrame(updateBridge);
        if (!st.rafId) {
          st.lastTs = 0;
          st.rafId = requestAnimationFrame(tick);
        }
      }
    },
  };
}
