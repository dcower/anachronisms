/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX Persian Cat Diffusion.
 *
 * Pairs verbatim SuperFX GSU-2 excerpts from rom/src/gsu_diff.asm via a glowing
 * SVG brace and connector with five interactive hardware visualizations:
 *   01. On-Chip Noise Static           — L1304–1324 (Block 11 · GsuCmd0NoiseInit)
 *   02. 4-Ch Unrolled 1-Cycle UMULT    — L331–348   (Block 2  · GsuRunPWBody)
 *   03. Rectified Flow FMULT; ROL Step — L1084–1120 (Block 9  · GsuStepUpdate)
 *   04. 8-Strip SRAM Sliding Window    — L1624–1655 (Block 16 · GsuCmd3Strip)
 *   05. Unpatchify + Bayer4 + 2x2 PLOT — L1192–1246 (Block 10 · GsuPlotPatchStrip)
 */

import {
  initNoiseXState,
  xStateToRgb64Step0,
  getDiffStripGeometry,
  bgr555ToHex,
  bgr555ToRgb,
} from "./diff_engine.js";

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
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+)|(#!?\$?-?[0-9A-Fa-f]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+|%gsu_call)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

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
    id: "noise",
    num: "01",
    shortTitle: "On-Chip Noise",
    title: "16-Bit LCG → 12 KB Gaussian Static in X_STATE",
    blockTag: "Block 11 · $01:9600 · 153 / 512 B",
    lineRange: "L1304–1324",
    summary:
      "Pressing A seeds a 16-bit LCG (seed ^ $ACE1) and indexes Bank $41's 256-byte GAUSS_LUT 12,288 times straight into persistent X_STATE ($D000)—filling the 64×64 canvas with pure TV static before denoising starts.",
    lines: [
      [1304, "; 3. PRNG fill X_STATE ($D000, 12,288 B): state = (seed ^ 0xACE1)"],
      [1305, "    ibt r0, #!LUT_BANK : romb"],
      [1306, "    lms r0, (!V_SEED)"],
      [1307, "    iwt r1, #$ACE1"],
      [1308, "    xor r1"],
      [1309, "    move r2, r0"],
      [1310, "    iwt r1, #!X_STATE"],
      [1311, "    iwt r3, #!GAUSS_LUT"],
      [1312, "    iwt r6, #25173"],
      [1313, "    iwt r7, #13849"],
      [1314, "    iwt r12, #12288"],
      [1315, "    move r13, r15"],
      [1316, ".prng_lp:"],
      [1317, "    from r2 : lmult"],
      [1318, "    from r4 : to r2 : add r7"],
      [1319, "    from r2 : hib"],
      [1320, "    to r14 : add r3"],
      [1321, "    getb"],
      [1322, "    stb (r1)"],
      [1323, "    loop"],
      [1324, "    inc r1"],
    ],
  },
  {
    id: "umult",
    num: "02",
    shortTitle: "4-Ch UMULT",
    title: "4-Channel Unrolled 1-Cycle UMULT Pointwise Loop",
    blockTag: "Block 2 · $01:8400 · 398 / 512 B",
    lineRange: "L331–348",
    summary:
      "Every activation byte read from SRAM feeds four consecutive ROM weights interleaved by output channel, accumulating 4× 32-bit dot products at once inside the 512-byte SuperFX instruction cache.",
    lines: [
      [331, ".co_grp_loop:"],
      [332, "    lms r1, (!V_CUR_IN)"],
      [333, "    lms r14, (!V_WCUR)"],
      [334, "    lms r12, (!V_CIN)"],
      [335, "    ibt r2, #0 : ibt r3, #0"],
      [336, "    ibt r4, #0 : ibt r5, #0"],
      [337, "    ibt r7, #0 : ibt r8, #0"],
      [338, "    ibt r9, #0"],
      [339, "    ibt r10, #0 : ibt r11, #0"],
      [340, "    move r13, r15"],
      [341, ".mac4_lp:"],
      [342, "    to r6 : ldb (r1)"],
      [343, "    getb : inc r14 : umult r6 : with r2 : add r0 : with r3 : adc r9"],
      [344, "    getb : inc r14 : umult r6 : with r4 : add r0 : with r5 : adc r9"],
      [345, "    getb : inc r14 : umult r6 : with r7 : add r0 : with r8 : adc r9"],
      [346, "    getb : inc r14 : umult r6 : with r10 : add r0 : with r11 : adc r9"],
      [347, "    loop"],
      [348, "    inc r1"],
    ],
  },
  {
    id: "rfstep",
    num: "03",
    shortTitle: "Euler Flow Step",
    title: "Hardware FMULT; ROL Rectified Flow Update",
    blockTag: "Block 9 · $01:9200 · 172 / 512 B",
    lineRange: "L1084–1120",
    summary:
      "For each strip's 1,536 patch bytes, GsuStepUpdate computes diff = x̂₁ − xₜ, scales it by Q15 step weight alpha via a single hardware FMULT; ROL, updates persistent X_STATE in place, and writes display RGB8.",
    lines: [
      [1084, ".su_interp:"],
      [1085, "    ; Intermediate step (alpha_q15 > 0): exact FMULT; ROL interpolation!"],
      [1086, "    move r13, r15"],
      [1087, ".su_int_lp:"],
      [1088, "    ldb (r1)"],
      [1089, "    sub r4"],
      [1090, "    add r0 : add r0          ; xt_q7 = (x_u8 - 128) << 2"],
      [1091, "    move r3, r0"],
      [1092, "    ldb (r2)"],
      [1093, "    sub r4                   ; x1_q7 = p_u8 - 128"],
      [1094, "    sub r3                   ; diff_q7 = x1_q7 - xt_q7"],
      [1095, "    fmult : rol              ; delta_q7 = (diff_q7 * alpha_q15) >> 15"],
      [1096, "    add r3                   ; xn_q7 = xt_q7 + delta_q7"],
      [1097, "    move r7, r0"],
      [1099, "    ; X_STATE = clamp_i8((xn_q7 + 2) >> 2) + 128 = clamp_u8(((xn_q7 + 2) >> 2) + 128)"],
      [1100, "    add #2 : asr : asr"],
      [1101, "    add r4"],
      [null, "···"],
      [1108, "    stb (r1) : inc r1"],
      [1110, "    ; rgb8 = clamp_u8(xn_q7 + 128)"],
      [1111, "    from r7 : add r4"],
      [null, "···"],
      [1118, "    stb (r2) : inc r2"],
      [1119, "    loop"],
      [1120, "    nop"],
    ],
  },
  {
    id: "strip",
    num: "04",
    shortTitle: "8-Strip Window",
    title: "8-Strip 32×32 Decoder Halo Inside 64 KB SRAM",
    blockTag: "Block 16 · $01:A000 · 324 / 512 B",
    lineRange: "L1624–1655",
    summary:
      "Each strip decodes 4 rows of 32×32 patches (= 8 rows at 64×64) with a ±1-row overlap halo into the 13 KB strip arena ($9400..$C7FF), leaving room for the 16 KB Mode 3 FB, 16 KB SKIP32, and 12 KB X_STATE.",
    lines: [
      [1624, "    lms r0, (!V_STRIP)"],
      [1625, "    add r0 : add r0          ; y32_lo"],
      [1626, "    sms (!V_Y32_LO), r0"],
      [1627, "    move r1, r0"],
      [1628, "    add #3 : sms (!V_Y32_HI), r0"],
      [1629, "    move r2, r0"],
      [1631, "    from r1 : sub #1 : bpl .s32l : nop : ibt r0, #0"],
      [1632, ".s32l:"],
      [1633, "    sms (!V_Y32_IN_LO), r0"],
      [1635, "    from r2 : add #1 : ibt r4, #31 : cmp r4 : blt .s32h : nop : move r0, r4"],
      [1636, ".s32h:"],
      [1637, "    sms (!V_Y32_IN_HI), r0"],
      [null, "···"],
      [1645, "    iwt r0, #!RES16_DEC : sms (!V_INPTR), r0"],
      [1646, "    iwt r0, #!S32_IN    : sms (!V_OUTPTR), r0"],
      [1647, "    %gsu_call(GsuBilinear2x)"],
      [null, "···"],
      [1653, "    iwt r0, #!SKIP32 : add r4 : sms (!V_RES_PTR), r0"],
      [1654, "    iwt r0, #!S32_IN : sms (!V_INPTR), r0 : sms (!V_OUTPTR), r0"],
      [1655, "    %gsu_call(GsuResAdd)"],
    ],
  },
  {
    id: "plot",
    num: "05",
    shortTitle: "Bayer + 2×2 PLOT",
    title: "Unpatchify + 4×4 Bayer + 32 KB LUT + Hardware PLOT",
    blockTag: "Block 10 · $01:9400 · 243 / 512 B",
    lineRange: "L1192–1246",
    summary:
      "Because 2×2 patches store [TL, TR, BL, BR] RGB triples contiguously, GsuPlotPatchStrip reads R/G/B straight out of S32_PRED, applies 4×4 Bayer dithering, resolves a Mode 3 swatch via one GETB, and fires four hardware PLOTs.",
    lines: [
      [1192, "    ; d = BAYER_SRAM[(gy & 3)*4 + (col & 3)] -> R3"],
      [1193, "    lms r0, (!V_GY) : and #3 : add r0 : add r0 : move r2, r0"],
      [1194, "    lms r0, (!V_PLOT_COL) : and #3 : add r2"],
      [1195, "    iwt r1, #!BAYER_SRAM : to r4 : add r1"],
      [1196, "    to r3 : ldb (r4)         ; R3 = d (0..7)"],
      [null, "···"],
      [1201, "    ldb (r4) : inc r4"],
      [1202, "    add r3 : lsr : lsr : lsr"],
      [null, "···"],
      [1228, "    add r0 : add r0 : swap   ; b5 << 10"],
      [1229, "    or r7                    ; R0 = bgr555 (0..32767)"],
      [1231, "    move r14, r0"],
      [1232, "    getb                     ; R0 = mode3_idx (4..255)"],
      [null, "···"],
      [1238, "    ; Hardware COLOR + 2x2 PLOT into 128x128 Mode 3 FB!"],
      [1239, "    color"],
      [1240, "    lms r0, (!V_PLOT_COL) : to r1 : add r0"],
      [1241, "    lms r0, (!V_GY)       : to r2 : add r0"],
      [1242, "    plot"],
      [1243, "    plot"],
      [1244, "    dec r1 : dec r1 : inc r2"],
      [1245, "    plot"],
      [1246, "    plot"],
    ],
  },
];

function fmtHex4(v) {
  return "$" + ((v & 0xffff) >>> 0).toString(16).toUpperCase().padStart(4, "0");
}

function fmtSigned(v) {
  return v >= 0 ? `+${v}` : `${v}`;
}

function clampI8(v) {
  return v < -128 ? -128 : v > 127 ? 127 : v;
}

function clampU8(v) {
  return v < 0 ? 0 : v > 255 ? 255 : v;
}

export function createDiffCodeTour(container) {
  if (!container) {
    return { setVisible() {}, init() {}, updateTrajectory() {} };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,
    model: null,
    traj: null,

    // Step 0: On-Chip Noise
    seedVal: 7,

    // Step 1: 4-Ch Unrolled UMULT
    macTap: 0,
    macAccumMs: 0,

    // Step 2: Rectified Flow FMULT; ROL
    rfXt: -92, // Q2.5 signed (-128..127)
    rfPred: 196, // uint8 (0..255)
    rfAlphaIdx: 2, // 0..5 -> 5461, 6554, 8192, 10923, 16384, 0

    // Step 3: 8-Strip Sliding Window
    stripIdx: 2,
    stripAccumMs: 0,

    // Step 4: Unpatchify + Bayer4 + PLOT
    bayerOn: true,
    plotCursor: 27, // 0..63 in 8x8 cat patch
    plotAccumMs: 0,

    lastTs: 0,
    rafId: 0,
  };

  const ALPHAS = [5461, 6554, 8192, 10923, 16384, 0];

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_diff.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 · 17 I-Cache Blocks</span>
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
          <button type="button" class="ct-btn" id="diff-ct-prev">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="diff-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="diff-ct-next">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="diff-ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_diff.asm</span>
            <span class="ct-editor-range" id="diff-ct-range">L1304–1324</span>
          </div>
          <div class="ct-code-body" id="diff-ct-code">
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
          <svg class="ct-bridge-svg" id="diff-ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="diff-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="var(--gold)" stop-opacity="0.95" />
                <stop offset="100%" stop-color="var(--emerald)" stop-opacity="0.95" />
              </linearGradient>
              <filter id="diff-brace-glow" x="-30%" y="-10%" width="160%" height="120%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="diff-ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="diff-ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="diff-ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="diff-ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="diff-ct-conn-dot" r="4.5" class="ct-conn-dot" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span class="ct-mobile-link-tag" id="diff-ct-mobile-tag">L1304–1324 → Live GSU-2 State</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="diff-ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="diff-ct-vis-step">01 / 05</span>
              <span class="ct-vis-tag" id="diff-ct-vis-tag">Block 11 · $01:9600</span>
            </div>
            <h4 class="ct-vis-title" id="diff-ct-vis-title"></h4>
            <p class="ct-vis-desc" id="diff-ct-vis-desc"></p>

            <!-- Pane 0: On-Chip Noise Static -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">X_STATE ($D000, 12,288 B)</div>
                  <canvas id="diff-ct-c0-noise" width="144" height="144"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">GAUSS_LUT Histogram (Q2.5)</div>
                  <canvas id="diff-ct-c0-hist" width="160" height="144"></canvas>
                </div>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="diff-ct-seed-slider">
                  <span>16-Bit Seed (V_SEED)</span>
                  <span class="mono gold" id="diff-ct-seed-val">#00007</span>
                </label>
                <input type="range" class="studio-range" id="diff-ct-seed-slider" min="0" max="255" value="7" />
              </div>
              <div class="ct-reg-grid" id="diff-ct-regs-0"></div>
            </div>

            <!-- Pane 1: 4-Ch Unrolled UMULT -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap">4 Output Channels Accumulated Per Activation Read (UMULT R6)</div>
                <canvas id="diff-ct-c1-mac" width="340" height="150"></canvas>
              </div>
              <div class="ct-icache-strip">
                <div class="ct-icache-head">
                  <span>Block 2 (GsuRunPWBody) I-Cache Fit</span>
                  <span class="emerald">398 / 512 B (77.7%)</span>
                </div>
                <div class="ct-icache-bar"><span style="width:77.7%"></span></div>
              </div>
              <div class="ct-reg-grid" id="diff-ct-regs-1"></div>
            </div>

            <!-- Pane 2: Rectified Flow FMULT; ROL -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap">Signed Fixed-Point Interpolation: x_next = xₜ + (diff × α) >> 15</div>
                <canvas id="diff-ct-c2-rf" width="340" height="126"></canvas>
              </div>
              <div class="ct-inline-actions" id="diff-ct-alpha-pills">
                ${ALPHAS.map(
                  (a, i) =>
                    `<button type="button" class="ct-chip-btn${i === 2 ? " active" : ""}" data-ct-alpha="${i}">${
                      a === 0 ? "Final (α=0)" : `S${i + 1} (${a})`
                    }</button>`
                ).join("")}
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="diff-ct-xt-slider">
                  <span>Current xₜ (Q2.5)</span>
                  <span class="mono gold" id="diff-ct-xt-val">-92</span>
                </label>
                <input type="range" class="studio-range" id="diff-ct-xt-slider" min="-120" max="120" value="-92" />
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="diff-ct-pred-slider">
                  <span>U-Net Prediction x̂₁ (uint8)</span>
                  <span class="mono gold" id="diff-ct-pred-val">196</span>
                </label>
                <input type="range" class="studio-range" id="diff-ct-pred-slider" min="0" max="255" value="196" />
              </div>
              <div class="ct-reg-grid" id="diff-ct-regs-2"></div>
            </div>

            <!-- Pane 3: 8-Strip SRAM Sliding Window -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">Active Strip + ±1-Row Halo</div>
                  <canvas id="diff-ct-c3-strip" width="144" height="144"></canvas>
                </div>
                <div class="ct-sram-map" id="diff-ct-sram-map"></div>
              </div>
              <div class="ct-inline-actions" id="diff-ct-strip-pills">
                ${Array.from({ length: 8 }, (_, s) =>
                  `<button type="button" class="ct-chip-btn${s === 2 ? " active" : ""}" data-ct-strip="${s}">S${s + 1}</button>`
                ).join("")}
              </div>
              <div class="ct-reg-grid" id="diff-ct-regs-3"></div>
            </div>

            <!-- Pane 4: Unpatchify + Bayer4 + 2x2 PLOT -->
            <div class="ct-pane" data-ct-pane="4" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">8×8 Patch (Click Pixel)</div>
                  <canvas id="diff-ct-c4-patch" width="144" height="144"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">2×2 Hardware PLOT Bitplanes</div>
                  <canvas id="diff-ct-c4-plot" width="144" height="144"></canvas>
                </div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-chip-btn active" id="diff-ct-bayer-btn">4×4 Bayer: ON</button>
              </div>
              <div class="ct-reg-grid" id="diff-ct-regs-4"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const pills = Array.from(container.querySelectorAll("[data-ct-step]"));
  const blocks = Array.from(container.querySelectorAll("[data-ct-block]"));
  const panes = Array.from(container.querySelectorAll("[data-ct-pane]"));
  const codeBody = container.querySelector("#diff-ct-code");
  const stageEl = container.querySelector("#diff-ct-stage");
  const visualCard = container.querySelector("#diff-ct-visual-card");
  const bridgeSvg = container.querySelector("#diff-ct-bridge-svg");
  const bracePath = container.querySelector("#diff-ct-brace-path");
  const connGlow = container.querySelector("#diff-ct-conn-glow");
  const connPath = container.querySelector("#diff-ct-conn-path");
  const connPulse = container.querySelector("#diff-ct-conn-pulse");
  const connDot = container.querySelector("#diff-ct-conn-dot");

  const rangeLbl = container.querySelector("#diff-ct-range");
  const mobileTag = container.querySelector("#diff-ct-mobile-tag");
  const visStep = container.querySelector("#diff-ct-vis-step");
  const visTag = container.querySelector("#diff-ct-vis-tag");
  const visTitle = container.querySelector("#diff-ct-vis-title");
  const visDesc = container.querySelector("#diff-ct-vis-desc");
  const btnPrev = container.querySelector("#diff-ct-prev");
  const btnNext = container.querySelector("#diff-ct-next");
  const btnPlay = container.querySelector("#diff-ct-play");

  function renderRegs(targetId, entries) {
    const el = container.querySelector(`#${targetId}`);
    if (!el) return;
    el.innerHTML = entries
      .map(
        ([k, v, cls = ""]) =>
          `<div class="ct-reg"><span class="ct-reg-k">${k}</span><span class="ct-reg-v ${cls}">${v}</span></div>`
      )
      .join("");
  }

  function updateBridge() {
    if (!st.visible || !bridgeSvg || !stageEl || !visualCard) return;
    const activeBlock = blocks[st.stepIdx];
    if (!activeBlock) return;

    const svgRect = bridgeSvg.getBoundingClientRect();
    if (svgRect.width < 4 || svgRect.height < 10) return;

    const bRect = activeBlock.getBoundingClientRect();
    const codeRect = codeBody.getBoundingClientRect();
    const vRect = visualCard.getBoundingClientRect();

    const yTop = Math.max(codeRect.top + 4, bRect.top + 6) - svgRect.top;
    const yBot = Math.min(codeRect.bottom - 4, bRect.bottom - 6) - svgRect.top;
    const yMid = (yTop + yBot) / 2;
    const vMid = Math.max(24, Math.min(svgRect.height - 24, vRect.top + 42 - svgRect.top));

    const w = svgRect.width;
    const xBrace = 14;
    const r = Math.min(8, Math.max(2, (yBot - yTop) / 4));

    const dBrace = `M 2 ${yTop} Q ${xBrace} ${yTop} ${xBrace} ${yTop + r} L ${xBrace} ${yMid - r} Q ${xBrace} ${yMid} ${xBrace + 6} ${yMid} Q ${xBrace} ${yMid} ${xBrace} ${yMid + r} L ${xBrace} ${yBot - r} Q ${xBrace} ${yBot} 2 ${yBot}`;
    const dConn = `M ${xBrace + 6} ${yMid} C ${w * 0.56} ${yMid}, ${w * 0.44} ${vMid}, ${w - 3} ${vMid}`;

    bracePath.setAttribute("d", dBrace);
    connGlow.setAttribute("d", dConn);
    connPath.setAttribute("d", dConn);
    connPulse.setAttribute("d", dConn);
    connDot.setAttribute("cx", String(w - 3));
    connDot.setAttribute("cy", String(vMid));
  }

  // ---- Pane 0: On-Chip Noise Static ----
  function renderPane0() {
    if (!st.model) return;
    const cNoise = container.querySelector("#diff-ct-c0-noise");
    const cHist = container.querySelector("#diff-ct-c0-hist");
    const xState = initNoiseXState(st.seedVal, st.model.gaussLut);
    const rgb0 = xStateToRgb64Step0(xState);

    if (cNoise) {
      const ctx = cNoise.getContext("2d", { alpha: false });
      const off = document.createElement("canvas");
      off.width = 64;
      off.height = 64;
      const oCtx = off.getContext("2d");
      const img = oCtx.createImageData(64, 64);
      for (let i = 0, j = 0; i < 4096; i++, j += 3) {
        const o = i * 4;
        img.data[o] = rgb0[j];
        img.data[o + 1] = rgb0[j + 1];
        img.data[o + 2] = rgb0[j + 2];
        img.data[o + 3] = 255;
      }
      oCtx.putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, 0, 0, cNoise.width, cNoise.height);
    }

    if (cHist) {
      const ctx = cHist.getContext("2d");
      const w = cHist.width;
      const h = cHist.height;
      const light = document.documentElement.dataset.theme === "light";
      ctx.fillStyle = light ? "#f8f9fc" : "#0b0f17";
      ctx.fillRect(0, 0, w, h);

      const bins = new Int32Array(24);
      for (let i = 0; i < xState.length; i++) {
        const b = Math.min(23, Math.floor((xState[i] / 256) * 24));
        bins[b]++;
      }
      let maxB = 1;
      for (let b = 0; b < 24; b++) if (bins[b] > maxB) maxB = bins[b];

      const bw = (w - 16) / 24;
      for (let b = 0; b < 24; b++) {
        const bh = (bins[b] / maxB) * (h - 28);
        ctx.fillStyle = b === 11 || b === 12 ? "#f2c14e" : "#8b80f9";
        ctx.fillRect(8 + b * bw, h - 18 - bh, Math.max(2, bw - 1.5), bh);
      }
      ctx.fillStyle = light ? "#475569" : "#98a2b3";
      ctx.font = "600 9px ui-monospace, Menlo, monospace";
      ctx.fillText("-4.0", 6, h - 5);
      ctx.fillText("0.0", w / 2 - 8, h - 5);
      ctx.fillText("+4.0", w - 28, h - 5);
    }

    const s0 = ((st.seedVal ^ 0xace1) & 0xffff);
    const s1 = (s0 * 25173 + 13849) & 0xffff;
    renderRegs("diff-ct-regs-0", [
      ["V_SEED", `#${String(st.seedVal).padStart(5, "0")}`, "gold"],
      ["R2 (LCG0)", fmtHex4(s0), "indigo"],
      ["R2 (LCG1)", fmtHex4(s1), "emerald"],
      ["GAUSS[0]", String(xState[0]), "cyan"],
      ["X_STATE", "$D000 (12 KB)", "gold"],
      ["R12 Loop", "12,288 bytes", ""],
    ]);
  }

  // ---- Pane 1: 4-Ch Unrolled UMULT ----
  function renderPane1() {
    const cMac = container.querySelector("#diff-ct-c1-mac");
    if (!cMac) return;
    const ctx = cMac.getContext("2d");
    const w = cMac.width;
    const h = cMac.height;
    const light = document.documentElement.dataset.theme === "light";

    ctx.fillStyle = light ? "#f8f9fc" : "#0b0f17";
    ctx.fillRect(0, 0, w, h);

    const aVal = 112 + ((st.macTap * 19) % 72);
    const weights = [142, 98, 168, 121];
    const prods = weights.map((wt) => aVal * wt);
    const accNames = ["R2:R3 (co+0)", "R4:R5 (co+1)", "R7:R8 (co+2)", "R10:R11 (co+3)"];

    // Left activation box
    ctx.fillStyle = light ? "rgba(161,98,7,0.12)" : "rgba(242,193,78,0.16)";
    ctx.strokeStyle = light ? "#a16207" : "#f2c14e";
    ctx.lineWidth = 1.4;
    ctx.fillRect(10, 44, 72, 58);
    ctx.strokeRect(10, 44, 72, 58);
    ctx.fillStyle = light ? "#0f172a" : "#eef1f6";
    ctx.font = "700 10px ui-monospace, Menlo, monospace";
    ctx.fillText(`R6 = ${aVal}`, 18, 68);
    ctx.fillStyle = light ? "#475569" : "#98a2b3";
    ctx.font = "600 9px ui-monospace, Menlo, monospace";
    ctx.fillText(`ci = ${st.macTap}/16`, 18, 86);

    // Four parallel UMULT lanes
    for (let i = 0; i < 4; i++) {
      const y = 14 + i * 33;
      ctx.strokeStyle = light ? "rgba(79,70,229,0.5)" : "rgba(139,128,249,0.5)";
      ctx.beginPath();
      ctx.moveTo(82, 73);
      ctx.lineTo(116, y + 12);
      ctx.stroke();

      ctx.fillStyle = light ? "#ffffff" : "#151a25";
      ctx.strokeStyle = i === st.macTap % 4 ? "#34d399" : light ? "rgba(15,23,42,0.18)" : "rgba(255,255,255,0.16)";
      ctx.fillRect(116, y, 214, 24);
      ctx.strokeRect(116, y, 214, 24);

      ctx.fillStyle = light ? "#0f172a" : "#eef1f6";
      ctx.font = "600 9.5px ui-monospace, Menlo, monospace";
      ctx.fillText(`w=${weights[i]} × ${aVal} = ${prods[i]}  →  ${accNames[i]}`, 122, y + 15);
    }

    renderRegs("diff-ct-regs-1", [
      ["R6 (Act)", `${aVal} (i8 ${fmtSigned(aVal - 128)})`, "gold"],
      ["UMULT", "1 cycle/lane", "emerald"],
      ["Output/Pass", "4 channels", "indigo"],
    ]);
  }

  // ---- Pane 2: Rectified Flow FMULT; ROL ----
  function renderPane2() {
    const alpha = ALPHAS[st.rfAlphaIdx];
    const xU8 = clampU8(st.rfXt + 128);
    const xtQ7 = (xU8 - 128) << 2;
    const x1Q7 = st.rfPred - 128;
    const diffQ7 = x1Q7 - xtQ7;
    const deltaQ7 = alpha === 0 ? diffQ7 : (diffQ7 * alpha) >> 15;
    const xnQ7 = alpha === 0 ? x1Q7 : xtQ7 + deltaQ7;
    const xNextU8 = clampI8((xnQ7 + 2) >> 2) + 128;
    const rgb8 = alpha === 0 ? st.rfPred : clampU8(xnQ7 + 128);

    const cRf = container.querySelector("#diff-ct-c2-rf");
    if (cRf) {
      const ctx = cRf.getContext("2d");
      const w = cRf.width;
      const h = cRf.height;
      const light = document.documentElement.dataset.theme === "light";
      ctx.fillStyle = light ? "#f8f9fc" : "#0b0f17";
      ctx.fillRect(0, 0, w, h);

      const mapX = (q7) => 38 + ((q7 + 512) / 1024) * (w - 76);
      const yLine = 74;

      // Number line [-512 .. +512]
      ctx.strokeStyle = light ? "rgba(15,23,42,0.22)" : "rgba(255,255,255,0.2)";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(22, yLine);
      ctx.lineTo(w - 22, yLine);
      ctx.stroke();

      const x0 = mapX(xtQ7);
      const x1 = mapX(x1Q7);
      const xn = mapX(xnQ7);

      // Velocity segment xt -> x1
      ctx.strokeStyle = "#8b80f9";
      ctx.lineWidth = 2.5;
      ctx.setLineDash([4, 3]);
      ctx.beginPath();
      ctx.moveTo(x0, yLine - 28);
      ctx.lineTo(x1, yLine - 28);
      ctx.stroke();
      ctx.setLineDash([]);

      // Actual Euler jump xt -> x_next
      ctx.strokeStyle = "#34d399";
      ctx.lineWidth = 4;
      ctx.beginPath();
      ctx.moveTo(x0, yLine);
      ctx.lineTo(xn, yLine);
      ctx.stroke();

      const drawPt = (px, py, col, lbl, offsetY) => {
        ctx.beginPath();
        ctx.arc(px, py, 5.5, 0, Math.PI * 2);
        ctx.fillStyle = col;
        ctx.fill();
        ctx.font = "700 9.5px ui-monospace, Menlo, monospace";
        ctx.textAlign = "center";
        ctx.fillText(lbl, Math.max(36, Math.min(w - 36, px)), py + offsetY);
      };

      drawPt(x0, yLine, "#f2c14e", `xₜ(${xtQ7})`, 20);
      drawPt(x1, yLine - 28, "#8b80f9", `x̂₁(${x1Q7})`, -12);
      drawPt(xn, yLine, "#34d399", `x_next(${xnQ7})`, -11);
      ctx.textAlign = "left";

      ctx.fillStyle = light ? "#475569" : "#98a2b3";
      ctx.font = "600 9px ui-monospace, Menlo, monospace";
      ctx.fillText("Q0.7 fixed-point lane [-512 .. +512]", 10, h - 8);
    }

    renderRegs("diff-ct-regs-2", [
      ["R3 (xt_q7)", fmtSigned(xtQ7), "gold"],
      ["diff_q7", fmtSigned(diffQ7), "indigo"],
      ["R6 (alpha)", String(alpha), "cyan"],
      ["delta_q7", fmtSigned(deltaQ7), "emerald"],
      ["X_STATE'", String(xNextU8), ""],
      ["Display RGB8", String(rgb8), "gold"],
    ]);
  }

  // ---- Pane 3: 8-Strip SRAM Sliding Window ----
  function renderPane3() {
    if (!st.traj || !st.model) return;
    const g = getDiffStripGeometry(st.stripIdx);
    const cStrip = container.querySelector("#diff-ct-c3-strip");
    if (cStrip) {
      const ctx = cStrip.getContext("2d", { alpha: false });
      const off = document.createElement("canvas");
      off.width = 64;
      off.height = 64;
      const oCtx = off.getContext("2d");
      const img = oCtx.createImageData(64, 64);
      const u32 = new Uint32Array(img.data.buffer);
      const idx = st.traj.steps[st.traj.nSteps].idx64;
      const pal = st.model.paletteRgba;
      for (let i = 0; i < 4096; i++) u32[i] = pal[idx[i]];
      oCtx.putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, 0, 0, cStrip.width, cStrip.height);

      const sc = cStrip.width / 64;
      ctx.strokeStyle = "#8b80f9";
      ctx.setLineDash([3, 2]);
      ctx.strokeRect(1, g.y64InLo * sc, cStrip.width - 2, (g.y64InHi - g.y64InLo + 1) * sc);
      ctx.setLineDash([]);
      ctx.strokeStyle = "#f2c14e";
      ctx.lineWidth = 2;
      ctx.strokeRect(1, g.y64Lo * sc + 1, cStrip.width - 2, 8 * sc - 2);
    }

    const sramEl = container.querySelector("#diff-ct-sram-map");
    if (sramEl) {
      sramEl.innerHTML = `
        <div class="ct-sram-row"><span class="ct-sram-addr">$0400</span><span class="ct-sram-name">Mode 3 FB</span><span class="ct-sram-kb gold">16 KB</span></div>
        <div class="ct-sram-row"><span class="ct-sram-addr">$4400</span><span class="ct-sram-name">RES16_DEC</span><span class="ct-sram-kb">4 KB</span></div>
        <div class="ct-sram-row"><span class="ct-sram-addr">$5400</span><span class="ct-sram-name">SKIP32</span><span class="ct-sram-kb indigo">16 KB</span></div>
        <div class="ct-sram-row"><span class="ct-sram-addr">$9400</span><span class="ct-sram-name">S32 Arena</span><span class="ct-sram-kb emerald">${(g.mem.stripArenaBytes / 1024).toFixed(1)} KB</span></div>
        <div class="ct-sram-row"><span class="ct-sram-addr">$D000</span><span class="ct-sram-name">X_STATE</span><span class="ct-sram-kb cyan">12 KB</span></div>
      `;
    }

    renderRegs("diff-ct-regs-3", [
      ["V_STRIP", `${g.strip} (of 8)`, "gold"],
      ["32×32 Out", `rows ${g.y32Lo}..${g.y32Hi}`, "emerald"],
      ["Halo Window", `rows ${g.y32InLo}..${g.y32InHi}`, "indigo"],
    ]);
  }

  // ---- Pane 4: Unpatchify + Bayer4 + 2x2 PLOT ----
  function renderPane4() {
    if (!st.traj || !st.model) return;
    const cPatch = container.querySelector("#diff-ct-c4-patch");
    const cPlot = container.querySelector("#diff-ct-c4-plot");
    const finalStep = st.traj.steps[st.traj.nSteps];
    const x0 = 28;
    const y0 = 24;
    const lx = st.plotCursor & 7;
    const ly = (st.plotCursor >> 3) & 7;
    const gx = x0 + lx;
    const gy = y0 + ly;

    const p3 = (gy * 64 + gx) * 3;
    const r8 = finalStep.rgb64[p3];
    const g8 = finalStep.rgb64[p3 + 1];
    const b8 = finalStep.rgb64[p3 + 2];
    const d = st.bayerOn ? st.model.bayer4[((gy & 3) << 2) | (gx & 3)] : 0;
    const r5 = Math.min(31, (r8 + d) >> 3);
    const g5 = Math.min(31, (g8 + d) >> 3);
    const b5 = Math.min(31, (b8 + d) >> 3);
    const bgr555 = (b5 << 10) | (g5 << 5) | r5;
    const cgramIdx = st.model.rgb555Lut[bgr555];
    const palHex = bgr555ToHex(st.model.cgramPal[cgramIdx]);

    if (cPatch) {
      const ctx = cPatch.getContext("2d", { alpha: false });
      const cell = cPatch.width / 8;
      for (let py = 0; py < 8; py++) {
        for (let px = 0; px < 8; px++) {
          const sx = x0 + px;
          const sy = y0 + py;
          const q = (sy * 64 + sx) * 3;
          const dd = st.bayerOn ? st.model.bayer4[((sy & 3) << 2) | (sx & 3)] : 0;
          const bgr =
            (Math.min(31, (finalStep.rgb64[q + 2] + dd) >> 3) << 10) |
            (Math.min(31, (finalStep.rgb64[q + 1] + dd) >> 3) << 5) |
            Math.min(31, (finalStep.rgb64[q] + dd) >> 3);
          const idx = st.model.rgb555Lut[bgr];
          ctx.fillStyle = bgr555ToHex(st.model.cgramPal[idx]);
          ctx.fillRect(px * cell, py * cell, cell, cell);
        }
      }
      ctx.strokeStyle = "#f2c14e";
      ctx.lineWidth = 2;
      ctx.strokeRect(lx * cell + 1, ly * cell + 1, cell - 2, cell - 2);
    }

    if (cPlot) {
      const ctx = cPlot.getContext("2d");
      const w = cPlot.width;
      const h = cPlot.height;
      const light = document.documentElement.dataset.theme === "light";
      ctx.fillStyle = light ? "#f8f9fc" : "#0b0f17";
      ctx.fillRect(0, 0, w, h);

      // Draw 2x2 hardware PLOT quad
      const qSz = 42;
      const qx = (w - qSz * 2) / 2;
      const qy = 20;
      for (let dy = 0; dy < 2; dy++) {
        for (let dx = 0; dx < 2; dx++) {
          ctx.fillStyle = palHex;
          ctx.fillRect(qx + dx * qSz + 2, qy + dy * qSz + 2, qSz - 4, qSz - 4);
          ctx.strokeStyle = light ? "rgba(15,23,42,0.35)" : "rgba(255,255,255,0.4)";
          ctx.strokeRect(qx + dx * qSz + 2, qy + dy * qSz + 2, qSz - 4, qSz - 4);
        }
      }
      ctx.fillStyle = light ? "#0f172a" : "#eef1f6";
      ctx.font = "700 9.5px ui-monospace, Menlo, monospace";
      ctx.textAlign = "center";
      ctx.fillText(`4× PLOT @ (${gx * 2},${gy * 2})`, w / 2, h - 22);
      ctx.fillStyle = "#f2c14e";
      ctx.fillText(`CGRAM #${cgramIdx} (${palHex})`, w / 2, h - 8);
      ctx.textAlign = "left";
    }

    const [pr, pg, pb] = bgr555ToRgb(st.model.cgramPal[cgramIdx]);
    renderRegs("diff-ct-regs-4", [
      ["Pixel (x,y)", `(${gx}, ${gy})`, "gold"],
      ["Bayer R3", `+${d}`, "indigo"],
      ["BGR555", fmtHex4(bgr555), "cyan"],
      ["GETB LUT", `CGRAM #${cgramIdx}`, "emerald"],
      ["2×2 PLOT", `(${gx * 2},${gy * 2})`, ""],
      ["RGB888", `${pr},${pg},${pb}`, ""],
    ]);
  }

  function renderActivePane() {
    if (st.stepIdx === 0) renderPane0();
    else if (st.stepIdx === 1) renderPane1();
    else if (st.stepIdx === 2) renderPane2();
    else if (st.stepIdx === 3) renderPane3();
    else renderPane4();
  }

  function selectStep(idx, scrollIntoView = true) {
    st.stepIdx = (idx + STEPS.length) % STEPS.length;
    const s = STEPS[st.stepIdx];

    pills.forEach((p, i) => {
      const on = i === st.stepIdx;
      p.classList.toggle("active", on);
      p.setAttribute("aria-selected", String(on));
    });
    blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    panes.forEach((p, i) => {
      p.hidden = i !== st.stepIdx;
    });

    if (rangeLbl) rangeLbl.textContent = s.lineRange;
    if (mobileTag) mobileTag.textContent = `${s.lineRange} → Live GSU-2 State`;
    if (visStep) visStep.textContent = `${s.num} / 0${STEPS.length}`;
    if (visTag) visTag.textContent = s.blockTag;
    if (visTitle) visTitle.textContent = s.title;
    if (visDesc) visDesc.textContent = s.summary;

    if (scrollIntoView && blocks[st.stepIdx] && codeBody) {
      const blk = blocks[st.stepIdx];
      const top = blk.offsetTop - 14;
      codeBody.scrollTo({ top, behavior: "smooth" });
    }

    renderActivePane();
    requestAnimationFrame(updateBridge);
  }

  function tick(ts) {
    if (!st.visible) {
      st.rafId = 0;
      return;
    }
    const dt = st.lastTs ? Math.min(80, ts - st.lastTs) : 16;
    st.lastTs = ts;

    if (st.playing) {
      if (st.stepIdx === 1) {
        st.macAccumMs += dt;
        if (st.macAccumMs >= 650) {
          st.macAccumMs = 0;
          st.macTap = (st.macTap + 1) % 16;
          renderPane1();
        }
      } else if (st.stepIdx === 3) {
        st.stripAccumMs += dt;
        if (st.stripAccumMs >= 750) {
          st.stripAccumMs = 0;
          st.stripIdx = (st.stripIdx + 1) % 8;
          container.querySelectorAll("[data-ct-strip]").forEach((b, i) =>
            b.classList.toggle("active", i === st.stripIdx)
          );
          renderPane3();
        }
      } else if (st.stepIdx === 4) {
        st.plotAccumMs += dt;
        if (st.plotAccumMs >= 520) {
          st.plotAccumMs = 0;
          st.plotCursor = (st.plotCursor + 1) % 64;
          renderPane4();
        }
      }
    }

    updateBridge();
    st.rafId = requestAnimationFrame(tick);
  }

  // Bind UI events
  pills.forEach((btn, i) => btn.addEventListener("click", () => selectStep(i, true)));
  blocks.forEach((blk, i) => {
    blk.addEventListener("click", () => selectStep(i, false));
    blk.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        selectStep(i, false);
      }
    });
  });

  btnPrev.addEventListener("click", () => selectStep(st.stepIdx - 1, true));
  btnNext.addEventListener("click", () => selectStep(st.stepIdx + 1, true));
  btnPlay.addEventListener("click", () => {
    st.playing = !st.playing;
    btnPlay.classList.toggle("active", st.playing);
    btnPlay.setAttribute("aria-pressed", String(st.playing));
    btnPlay.textContent = st.playing ? "❚❚ Pause" : "▶ Play";
  });

  const seedSlider = container.querySelector("#diff-ct-seed-slider");
  const seedValEl = container.querySelector("#diff-ct-seed-val");
  seedSlider.addEventListener("input", () => {
    st.seedVal = Number(seedSlider.value);
    seedValEl.textContent = `#${String(st.seedVal).padStart(5, "0")}`;
    renderPane0();
  });

  const xtSlider = container.querySelector("#diff-ct-xt-slider");
  const xtValEl = container.querySelector("#diff-ct-xt-val");
  xtSlider.addEventListener("input", () => {
    st.rfXt = Number(xtSlider.value);
    xtValEl.textContent = String(st.rfXt);
    renderPane2();
  });

  const predSlider = container.querySelector("#diff-ct-pred-slider");
  const predValEl = container.querySelector("#diff-ct-pred-val");
  predSlider.addEventListener("input", () => {
    st.rfPred = Number(predSlider.value);
    predValEl.textContent = String(st.rfPred);
    renderPane2();
  });

  container.querySelectorAll("[data-ct-alpha]").forEach((btn) => {
    btn.addEventListener("click", () => {
      st.rfAlphaIdx = Number(btn.dataset.ctAlpha);
      container.querySelectorAll("[data-ct-alpha]").forEach((b) => b.classList.toggle("active", b === btn));
      renderPane2();
    });
  });

  container.querySelectorAll("[data-ct-strip]").forEach((btn) => {
    btn.addEventListener("click", () => {
      st.stripIdx = Number(btn.dataset.ctStrip);
      container.querySelectorAll("[data-ct-strip]").forEach((b) => b.classList.toggle("active", b === btn));
      renderPane3();
    });
  });

  const bayerBtn = container.querySelector("#diff-ct-bayer-btn");
  bayerBtn.addEventListener("click", () => {
    st.bayerOn = !st.bayerOn;
    bayerBtn.classList.toggle("active", st.bayerOn);
    bayerBtn.textContent = `4×4 Bayer: ${st.bayerOn ? "ON" : "OFF"}`;
    renderPane4();
  });

  const patchCanvas = container.querySelector("#diff-ct-c4-patch");
  patchCanvas.addEventListener("pointerdown", (e) => {
    const r = patchCanvas.getBoundingClientRect();
    const lx = Math.max(0, Math.min(7, Math.floor(((e.clientX - r.left) / r.width) * 8)));
    const ly = Math.max(0, Math.min(7, Math.floor(((e.clientY - r.top) / r.height) * 8)));
    st.plotCursor = (ly << 3) | lx;
    renderPane4();
  });

  codeBody.addEventListener("scroll", updateBridge, { passive: true });
  window.addEventListener("resize", updateBridge, { passive: true });
  window.addEventListener("anach-theme-change", () => {
    if (st.visible) renderActivePane();
  });

  selectStep(0, false);

  return {
    init(model) {
      st.model = model;
      if (st.visible) renderActivePane();
    },
    updateTrajectory(traj) {
      st.traj = traj;
      st.seedVal = traj.seed & 255;
      if (seedSlider) seedSlider.value = String(st.seedVal);
      if (seedValEl) seedValEl.textContent = `#${String(traj.seed).padStart(5, "0")}`;
      if (st.visible) renderActivePane();
    },
    setVisible(vis) {
      st.visible = !!vis;
      if (st.visible) {
        renderActivePane();
        requestAnimationFrame(updateBridge);
        if (!st.rafId) {
          st.lastTs = 0;
          st.rafId = requestAnimationFrame(tick);
        }
      } else if (st.rafId) {
        cancelAnimationFrame(st.rafId);
        st.rafId = 0;
      }
    },
  };
}
