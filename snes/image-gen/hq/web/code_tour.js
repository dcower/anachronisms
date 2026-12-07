/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES Persian Cat Generator.
 *
 * Pairs verbatim SuperFX GSU-2 excerpts from rom/src/gsu_catgan.asm via a glowing
 * SVG brace and connector with five interactive hardware visualizations:
 *   01. Noise & Coat Seed -> 4x4 Grid    — L932–951, L964–974 (Block 8)
 *   02. 1-Cycle UMULT 3x3 Conv (I-Cache) — L523–542 (Block 4)
 *   03. 8-Strip SRAM Overlap Halo        — L1463–1484 (Block 14)
 *   04. FMULT; ROL Requant + SiLU LUT    — L701–711, L852–858 (Blocks 5 & 7)
 *   05. 4x4 Bayer Dither + Hardware PLOT — L1248–1297 (Block 11)
 */

import {
  COAT_NAMES,
  prngZ,
  getStripGeometry,
  bgr555ToHex,
  bgr555ToRgb,
} from "./pcfx.js";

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
    id: "seed",
    num: "01",
    shortTitle: "Seed → 4×4 Grid",
    title: "Noise & Coat Seed → 4×4 Latent Grid",
    blockTag: "Block 8 · $01:9000 · GsuMapAndStyle",
    lineRange: "L932–951, L964–974",
    summary:
      "A 16-bit LCG turns the seed into 32 Gaussian bytes via a ROM lookup table, adds the selected coat embedding, and modulates the learned 4×4×96 pose grid.",
    lines: [
      [932, "; PRNG: state = (V_SEED ^ 0xACE1); state = (state * 25173 + 13849) & 0xFFFF"],
      [933, "    lms r0, (!V_SEED)"],
      [934, "    iwt r1, #$ACE1"],
      [935, "    xor r1"],
      [936, "    move r2, r0"],
      [937, "    iwt r1, #!VEC_Z"],
      [938, "    iwt r3, #!GAUSS_LUT"],
      [939, "    iwt r6, #25173"],
      [940, "    iwt r7, #13849"],
      [941, "    ibt r12, #32"],
      [942, "    move r13, r15"],
      [943, ".prng_lp:"],
      [944, "    from r2 : lmult"],
      [945, "    from r4 : to r2 : add r7"],
      [946, "    from r2 : hib"],
      [947, "    to r14 : add r3"],
      [948, "    getb"],
      [949, "    stb (r1)"],
      [950, "    loop"],
      [951, "    inc r1"],
      [null, "···"],
      [964, "    lms r0, (!V_COAT)"],
      [965, "    add r0 : add r0 : add r0 : add r0 : add r0 : add r0"],
      [966, "    lms r1, (!V_WADDR) : to r14 : add r1"],
      [971, ".cemb_lp:"],
      [972, "    ldb (r1)"],
      [973, "    to r2 : getbs : inc r14"],
      [974, "    add r2"],
    ],
  },
  {
    id: "umult",
    num: "02",
    shortTitle: "1-Cycle UMULT 3×3",
    title: "1-Cycle UMULT 3×3 Convolution in I-Cache",
    blockTag: "Block 4 · $01:8800 · GsuRunDWChan",
    lineRange: "L523–542",
    summary:
      "Every activation and weight is biased by +128 so the 9-tap depthwise kernel runs with single-cycle unsigned UMULT inside its own 512-byte instruction cache block. Out-of-bounds taps load neutral 128.",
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
    ],
  },
  {
    id: "halo",
    num: "03",
    shortTitle: "8-Strip SRAM Halo",
    title: "8-Strip Overlap Halo in 64 KB SRAM",
    blockTag: "Block 14 · $01:9C00 · GsuStripOrch",
    lineRange: "L1463–1484",
    summary:
      "Full 32×32 and 64×64 feature maps would overflow the cartridge's 64 KB SRAM. Computing 8 rows at a time with a ±1-row overlap halo keeps peak RAM under 46 KB with zero seams.",
    lines: [
      [1463, "    lms r0, (!V_STRIP)"],
      [1464, "    add r0 : add r0 : add r0 ; y64_lo = strip * 8"],
      [1465, "    sms (!V_Y64_LO), r0"],
      [1466, "    move r1, r0"],
      [1467, "    add #7 : sms (!V_Y64_HI), r0"],
      [1468, "    move r2, r0"],
      [1470, "    ; y64_in_lo = max(0, y64_lo - 1)"],
      [1471, "    from r1 : sub #1 : bpl .g64l : nop : ibt r0, #0"],
      [1472, ".g64l:"],
      [1473, "    sms (!V_Y64_IN_LO), r0"],
      [1474, "    move r3, r0"],
      [1475, "    ; y64_in_hi = min(63, y64_hi + 1)"],
      [1476, "    from r2 : add #1 : ibt r4, #63 : cmp r4 : blt .g64h : nop : move r0, r4"],
      [1477, ".g64h:"],
      [1478, "    sms (!V_Y64_IN_HI), r0"],
      [1479, "    move r5, r0"],
      [1481, "    ; y32_out_lo = max(0, (y64_in_lo - 1) >> 1)"],
      [1482, "    from r3 : sub #1 : asr : bpl .g32ol : nop : ibt r0, #0"],
      [1483, ".g32ol:"],
      [1484, "    sms (!V_Y32_OUT_LO), r0"],
    ],
  },
  {
    id: "requant",
    num: "04",
    shortTitle: "FMULT; ROL + SiLU",
    title: "Hardware FMULT; ROL Requant + SiLU LUT",
    blockTag: "Blocks 5 & 7 · $01:8A00 / $01:8E00",
    lineRange: "L701–711, L852–858",
    summary:
      "Per-pixel RMSNorm and fused style modulation scale channels with hardware FMULT; ROL (Q1.15 fixed-point multiply without floats), then SiLU runs in one ROM GETB from a 256-byte table.",
    lines: [
      [701, ".rn_ch_lp:"],
      [702, "    ldb (r1)"],
      [703, "    sub r5"],
      [704, "    lob : swap"],
      [705, "    move r6, r7"],
      [706, "    fmult"],
      [707, "    to r6 : ldw (r4) : inc r4 : inc r4"],
      [708, "    fmult : rol"],
      [709, "    to r2 : ldw (r4) : inc r4 : inc r4"],
      [710, "    add r2"],
      [711, "    add r5"],
      [null, "···"],
      [852, ".silu_lp:"],
      [853, "    ldb (r1)"],
      [854, "    to r14 : add r2"],
      [855, "    getb"],
      [856, "    stb (r1)"],
      [857, "    loop"],
      [858, "    inc r1"],
    ],
  },
  {
    id: "plot",
    num: "05",
    shortTitle: "Bayer + Hardware PLOT",
    title: "4×4 Bayer Dither + Hardware 2×2 PLOT",
    blockTag: "Block 11 · $01:9600 · GsuPlotStrip",
    lineRange: "L1248–1258, L1277–1297",
    summary:
      "Each RGB pixel adds a 4×4 Bayer offset, packs into 15-bit BGR555, resolves its nearest Mode 3 fur swatch in one 32 KB ROM read, and fires four hardware PLOTs to pack a 2×2 tile directly into 8bpp bitplanes.",
    lines: [
      [1248, "    ; d = BAYER_SRAM[(gy & 3)*4 + (col & 3)] -> R3"],
      [1249, "    lms r0, (!V_GY) : and #3 : add r0 : add r0 : move r2, r0"],
      [1250, "    lms r0, (!V_PLOT_COL) : and #3 : add r2"],
      [1251, "    iwt r1, #!BAYER_SRAM : to r4 : add r1"],
      [1252, "    to r3 : ldb (r4)         ; R3 = d (0..7)"],
      [null, "···"],
      [1257, "    ldb (r4) : inc r4"],
      [1258, "    add r3 : lsr : lsr : lsr"],
      [null, "···"],
      [1277, "    add r0 : add r0 : swap   ; b5 << 10!"],
      [1278, "    or r7                    ; R0 = bgr555 (0..32767)"],
      [1280, "    ; 1 single GETB from 32KB RGB555_LUT at $41:0000!"],
      [1281, "    move r14, r0"],
      [1282, "    getb                     ; R0 = mode3_idx (4..255)!"],
      [1289, "    ; Hardware COLOR + 2x2 PLOT into 128x128 Mode 3 FB!"],
      [1290, "    color"],
      [1291, "    lms r0, (!V_PLOT_COL) : to r1 : add r0 ; R1 = col * 2"],
      [1292, "    lms r0, (!V_GY)       : to r2 : add r0 ; R2 = gy * 2"],
      [1293, "    plot"],
      [1294, "    plot"],
      [1295, "    dec r1 : dec r1 : inc r2"],
      [1296, "    plot"],
      [1297, "    plot"],
    ],
  },
];

// Representative 6x6 biased uint8 feature patch and 3x3 depthwise weights for Step 2
const DEMO_PATCH_6X6 = [
  118, 134, 152, 160, 142, 121,
  126, 158, 194, 188, 162, 130,
  132, 176, 212, 205, 171, 135,
  129, 168, 196, 190, 164, 128,
  122, 148, 165, 158, 141, 119,
  114, 128, 139, 134, 124, 112,
];

const DEMO_KERNEL_3X3 = [
  112, 148, 116,
  152, 196, 146,
  114, 142, 110,
];

function fmtHex4(v) {
  return "$" + ((v & 0xffff) >>> 0).toString(16).toUpperCase().padStart(4, "0");
}

function fmtSigned(v) {
  return v >= 0 ? `+${v}` : `${v}`;
}

function clampU8(v) {
  return v < 0 ? 0 : v > 255 ? 255 : v;
}

export function createCatCodeTour(container) {
  if (!container) {
    return {
      setVisible() {},
      init() {},
      updateCat() {},
    };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,
    model: null,
    cat: null,

    // Step 0: Seed -> 4x4 grid
    seedVal: 1,
    coatVal: 0,
    prngIdx: 0,
    prngAccumMs: 0,

    // Step 1: 1-Cycle UMULT 3x3 Conv
    convPos: "center", // "center" (2,2) | "edge" (0,2) | "corner" (0,0)
    tapIdx: 4,
    tapAccumMs: 0,

    // Step 2: 8-Strip SRAM Overlap Halo
    stripIdx: 2,
    haloOn: true,
    stripAccumMs: 0,

    // Step 3: FMULT; ROL + SiLU LUT
    reqX: 46, // signed -128..127
    reqInvRms: 1400, // realistic INVSQRT_LO/HI entry (~1/23 in Q15)
    reqGain: 5400, // gain_q12 (~1.32x)
    reqShift: 8, // shift_q5
    reqPhase: 0.45,

    // Step 4: 4x4 Bayer + Hardware 2x2 PLOT
    bayerOn: true,
    plotCursor: 21, // 0..63 inside 8x8 cat patch
    plotAccumMs: 0,

    lastTs: 0,
    rafId: 0,
  };

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_catgan.asm</span>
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
          <button type="button" class="ct-btn" id="cat-ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="cat-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="cat-ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="cat-ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_catgan.asm</span>
            <span class="ct-editor-range" id="cat-ct-range">L932–951, L964–974</span>
          </div>
          <div class="ct-code-body" id="cat-ct-code">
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
          <svg class="ct-bridge-svg" id="cat-ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="cat-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="var(--gold)" stop-opacity="0.95" />
                <stop offset="100%" stop-color="var(--emerald)" stop-opacity="0.95" />
              </linearGradient>
              <filter id="cat-brace-glow" x="-30%" y="-10%" width="160%" height="120%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="cat-ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="cat-ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="cat-ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="cat-ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="cat-ct-conn-dot" r="4.5" class="ct-conn-dot" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span class="ct-mobile-link-tag" id="cat-ct-mobile-tag">L932–951 → Live GSU-2 State</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="cat-ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="cat-ct-vis-step">01 / 05</span>
              <span class="ct-vis-tag" id="cat-ct-vis-tag">Block 8 · $01:9000</span>
            </div>
            <h4 class="ct-vis-title" id="cat-ct-vis-title"></h4>
            <p class="ct-vis-desc" id="cat-ct-vis-desc"></p>

            <!-- Panel 0: Noise & Coat Seed -> 4x4 Grid -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">VEC_Z[0..31] (LCG → GAUSS_LUT)</div>
                  <canvas id="cat-ct-c0-z" width="210" height="136"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">Modulated 4×4 Coarse Grid</div>
                  <canvas id="cat-ct-c0-grid" width="136" height="136"></canvas>
                </div>
              </div>
              <div class="ct-mini-ctrl">
                <label class="ct-slider-lbl" for="cat-ct-seed-slider">
                  <span>16-Bit Seed (V_SEED)</span>
                  <span class="mono gold" id="cat-ct-seed-val">#00001</span>
                </label>
                <input type="range" class="studio-range" id="cat-ct-seed-slider" min="1" max="256" value="1" />
              </div>
              <div class="ct-inline-actions" id="cat-ct-coat-pills" role="group" aria-label="Coat class embedding">
                ${COAT_NAMES.map(
                  (name, i) =>
                    `<button type="button" class="ct-chip-btn${i === 0 ? " active" : ""}" data-ct-coat="${i}">${name}</button>`
                ).join("")}
              </div>
              <div class="ct-reg-grid" id="cat-ct-regs-0"></div>
            </div>

            <!-- Panel 1: 1-Cycle UMULT 3x3 Conv in I-Cache -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">3×3 Tap Window (click tap)</div>
                  <canvas id="cat-ct-c1-win" width="176" height="156"></canvas>
                </div>
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">9-Tap UMULT Accumulator</div>
                  <canvas id="cat-ct-c1-acc" width="176" height="156"></canvas>
                </div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-chip-btn active" data-ct-pos="center">Center (2,2)</button>
                <button type="button" class="ct-chip-btn" data-ct-pos="edge">Left Edge (0,2)</button>
                <button type="button" class="ct-chip-btn" data-ct-pos="corner">Top-Left (0,0)</button>
                <button type="button" class="ct-act-btn" id="cat-ct-step-tap">Step Tap →</button>
              </div>
              <div class="ct-icache-strip">
                <div class="ct-icache-head">
                  <span>Block 4 · 512-Byte I-Cache</span>
                  <span class="emerald">Fits in 1 cache page · 0 misses</span>
                </div>
                <div class="ct-icache-bar"><span style="width:74%"></span></div>
              </div>
              <div class="ct-reg-grid" id="cat-ct-regs-1"></div>
            </div>

            <!-- Panel 2: 8-Strip SRAM Overlap Halo -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-strip-split">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">64×64 Strip + ±1-Row Halo</div>
                  <canvas id="cat-ct-c2-strip" width="168" height="168"></canvas>
                </div>
                <div class="ct-sram-map" id="cat-ct-sram-map"></div>
              </div>
              <div class="ct-inline-actions">
                <div class="ct-strip-btns" id="cat-ct-strip-btns" role="group" aria-label="Select strip 1 to 8">
                  ${Array.from({ length: 8 }, (_, i) => `<button type="button" class="ct-strip-btn${i === 2 ? " active" : ""}" data-ct-strip="${i}">${i + 1}</button>`).join("")}
                </div>
                <button type="button" class="ct-chip-btn active" id="cat-ct-halo-toggle" aria-pressed="true">±1 Halo: ON</button>
              </div>
              <div class="ct-reg-grid" id="cat-ct-regs-2"></div>
            </div>

            <!-- Panel 3: Hardware FMULT; ROL Requant + SiLU LUT -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-canvas-box">
                <div class="ct-canvas-cap">FMULT; ROL Style Gain → 256-Byte SILU_LUT (ROM $41:$8200)</div>
                <canvas id="cat-ct-c3-silu" width="360" height="148"></canvas>
              </div>
              <div class="ct-req-sliders">
                <div class="ct-mini-ctrl">
                  <label class="ct-slider-lbl" for="cat-ct-req-x">
                    <span>Channel Input (x − 128)</span>
                    <span class="mono gold" id="cat-ct-req-x-val">+46</span>
                  </label>
                  <input type="range" class="studio-range" id="cat-ct-req-x" min="-120" max="120" value="46" />
                </div>
                <div class="ct-mini-ctrl">
                  <label class="ct-slider-lbl" for="cat-ct-req-gain">
                    <span>Style Gain (gain_q12)</span>
                    <span class="mono gold" id="cat-ct-req-gain-val">1.32×</span>
                  </label>
                  <input type="range" class="studio-range" id="cat-ct-req-gain" min="1024" max="10240" step="128" value="5400" />
                </div>
              </div>
              <div class="ct-reg-grid" id="cat-ct-regs-3"></div>
            </div>

            <!-- Panel 4: 4x4 Bayer Dither + Hardware 2x2 PLOT -->
            <div class="ct-pane" data-ct-pane="4" hidden>
              <div class="ct-plot-layout">
                <div class="ct-canvas-box">
                  <div class="ct-canvas-cap">8×8 Fur Crop → 2×2 Hardware PLOT</div>
                  <canvas id="cat-ct-c4-patch" width="192" height="192"></canvas>
                </div>
                <div class="ct-plot-side">
                  <div class="ct-plot-decision is-plot" id="cat-ct-plot-swatch">
                    <span class="ct-sw-chip" id="cat-ct-sw-chip"></span>
                    <span id="cat-ct-sw-label">CGRAM #— · 2×2 PLOT</span>
                  </div>
                  <div class="ct-plot-formula" id="cat-ct-plot-formula"></div>
                  <div class="ct-inline-actions">
                    <button type="button" class="ct-chip-btn active" id="cat-ct-bayer-toggle" aria-pressed="true">Bayer 4×4: ON</button>
                    <button type="button" class="ct-act-btn" id="cat-ct-step-px">Step Pixel</button>
                  </div>
                </div>
              </div>
              <div class="ct-reg-grid" id="cat-ct-regs-4"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    stage: container.querySelector("#cat-ct-stage"),
    codeBody: container.querySelector("#cat-ct-code"),
    range: container.querySelector("#cat-ct-range"),
    mobileTag: container.querySelector("#cat-ct-mobile-tag"),
    visualCard: container.querySelector("#cat-ct-visual-card"),
    visStep: container.querySelector("#cat-ct-vis-step"),
    visTag: container.querySelector("#cat-ct-vis-tag"),
    visTitle: container.querySelector("#cat-ct-vis-title"),
    visDesc: container.querySelector("#cat-ct-vis-desc"),
    bridgeSvg: container.querySelector("#cat-ct-bridge-svg"),
    bracePath: container.querySelector("#cat-ct-brace-path"),
    connGlow: container.querySelector("#cat-ct-conn-glow"),
    connPath: container.querySelector("#cat-ct-conn-path"),
    connPulse: container.querySelector("#cat-ct-conn-pulse"),
    connDot: container.querySelector("#cat-ct-conn-dot"),
    btnPrev: container.querySelector("#cat-ct-prev"),
    btnPlay: container.querySelector("#cat-ct-play"),
    btnNext: container.querySelector("#cat-ct-next"),
    pills: Array.from(container.querySelectorAll("[data-ct-step]")),
    blocks: Array.from(container.querySelectorAll("[data-ct-block]")),
    panes: Array.from(container.querySelectorAll("[data-ct-pane]")),

    // Step 0
    c0Z: container.querySelector("#cat-ct-c0-z"),
    c0Grid: container.querySelector("#cat-ct-c0-grid"),
    seedSlider: container.querySelector("#cat-ct-seed-slider"),
    seedVal: container.querySelector("#cat-ct-seed-val"),
    coatBtns: Array.from(container.querySelectorAll("[data-ct-coat]")),
    regs0: container.querySelector("#cat-ct-regs-0"),

    // Step 1
    c1Win: container.querySelector("#cat-ct-c1-win"),
    c1Acc: container.querySelector("#cat-ct-c1-acc"),
    posBtns: Array.from(container.querySelectorAll("[data-ct-pos]")),
    btnStepTap: container.querySelector("#cat-ct-step-tap"),
    regs1: container.querySelector("#cat-ct-regs-1"),

    // Step 2
    c2Strip: container.querySelector("#cat-ct-c2-strip"),
    sramMap: container.querySelector("#cat-ct-sram-map"),
    stripBtns: Array.from(container.querySelectorAll("[data-ct-strip]")),
    haloToggle: container.querySelector("#cat-ct-halo-toggle"),
    regs2: container.querySelector("#cat-ct-regs-2"),

    // Step 3
    c3Silu: container.querySelector("#cat-ct-c3-silu"),
    reqXSlider: container.querySelector("#cat-ct-req-x"),
    reqXVal: container.querySelector("#cat-ct-req-x-val"),
    reqGainSlider: container.querySelector("#cat-ct-req-gain"),
    reqGainVal: container.querySelector("#cat-ct-req-gain-val"),
    regs3: container.querySelector("#cat-ct-regs-3"),

    // Step 4
    c4Patch: container.querySelector("#cat-ct-c4-patch"),
    swChip: container.querySelector("#cat-ct-sw-chip"),
    swLabel: container.querySelector("#cat-ct-sw-label"),
    plotFormula: container.querySelector("#cat-ct-plot-formula"),
    bayerToggle: container.querySelector("#cat-ct-bayer-toggle"),
    btnStepPx: container.querySelector("#cat-ct-step-px"),
    regs4: container.querySelector("#cat-ct-regs-4"),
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

  // ---- Step 0: Noise & Coat Seed -> 4x4 Latent Grid ----
  function renderStep0() {
    const seed = st.seedVal & 0xffff;
    const coat = st.coatVal;
    const activeI = st.prngIdx & 31;

    dom.seedSlider.value = String(Math.max(1, Math.min(256, seed || 1)));
    dom.seedVal.textContent = `#${String(seed).padStart(5, "0")} · ${COAT_NAMES[coat]}`;
    dom.coatBtns.forEach((b, i) => b.classList.toggle("active", i === coat));

    // Trace exact 16-bit LCG state for all 32 elements
    const lcgStates = new Uint16Array(32);
    let s = ((seed ^ 0xace1) & 0xffff) >>> 0;
    for (let i = 0; i < 32; i++) {
      s = (s * 25173 + 13849) & 0xffff;
      lcgStates[i] = s;
    }

    const zU8 = st.model
      ? prngZ(seed, st.model.gaussLut, 32)
      : Uint8Array.from(lcgStates, (v) => 64 + ((v >> 8) >> 1));

    // Draw 32-element VEC_Z bar chart
    const cz = dom.c0Z.getContext("2d");
    const wz = dom.c0Z.width;
    const hz = dom.c0Z.height;
    cz.fillStyle = "#090c13";
    cz.fillRect(0, 0, wz, hz);

    const midY = hz * 0.52;
    cz.strokeStyle = "rgba(255,255,255,0.12)";
    cz.lineWidth = 1;
    cz.beginPath();
    cz.moveTo(6, midY);
    cz.lineTo(wz - 6, midY);
    cz.stroke();

    const barSpan = (wz - 16) / 32;
    for (let i = 0; i < 32; i++) {
      const signed = zU8[i] - 128;
      const barH = Math.max(2, (Math.abs(signed) / 110) * (hz * 0.42));
      const x = 8 + i * barSpan;
      const y = signed >= 0 ? midY - barH : midY;
      const isActive = i === activeI;
      if (isActive) {
        cz.fillStyle = "#34d399";
      } else {
        cz.fillStyle = signed >= 0 ? "rgba(242,193,78,0.8)" : "rgba(139,128,249,0.8)";
      }
      cz.fillRect(x, y, Math.max(2, barSpan - 1.5), barH);
    }

    cz.fillStyle = "#98a2b3";
    cz.font = "9.5px ui-monospace, monospace";
    cz.fillText(`z[${activeI}] = ${fmtSigned(zU8[activeI] - 128)}`, 8, hz - 6);

    // Draw 4x4 modulated coarse grid on right canvas
    const cg = dom.c0Grid.getContext("2d");
    const wg = dom.c0Grid.width;
    const hg = dom.c0Grid.height;
    cg.fillStyle = "#090c13";
    cg.fillRect(0, 0, wg, hg);

    const coatTints = [
      [230, 195, 145], // Any
      [244, 238, 224], // White
      [238, 168, 86],  // Ginger
      [182, 190, 204], // Silver
      [110, 118, 138], // Black
      [226, 174, 128], // Calico
    ];
    const tint = coatTints[coat] || coatTints[0];
    const cell = (wg - 12) / 4;
    const useLive = st.cat && st.cat.seed === seed && st.cat.coatId === coat && st.cat.stageMaps?.s0;
    const c0Arr = useLive ? st.cat.stageMaps.s0 : st.model?.const4x4U8;

    for (let gy = 0; gy < 4; gy++) {
      for (let gx = 0; gx < 4; gx++) {
        const p = gy * 4 + gx;
        let vNorm = 0.5;
        if (c0Arr && st.model) {
          const ch = st.model.ch[0];
          let sum = 0;
          for (let c = 0; c < Math.min(24, ch); c++) {
            const zMod = (zU8[(c + p) & 31] - 128) * 0.0025;
            sum += (c0Arr[p * ch + c] - 128) * (1 + zMod);
          }
          vNorm = Math.max(0.16, Math.min(0.95, 0.56 + sum / 700));
        } else {
          vNorm = 0.35 + (((zU8[p] + coat * 29) & 127) / 180);
        }
        // Subtle coat embedding nudge
        const embBoost = st.model ? st.model.classEmbI8[coat * st.model.wDim + p] * 0.004 : 0;
        const lum = Math.max(0.14, Math.min(0.98, vNorm + embBoost));
        const r = Math.min(255, Math.round(tint[0] * lum));
        const g = Math.min(255, Math.round(tint[1] * lum));
        const b = Math.min(255, Math.round(tint[2] * lum));

        const px = 6 + gx * cell;
        const py = 6 + gy * cell;
        cg.fillStyle = `rgb(${r},${g},${b})`;
        cg.fillRect(px + 1, py + 1, cell - 2, cell - 2);
        cg.strokeStyle = "rgba(9,11,16,0.65)";
        cg.lineWidth = 1;
        cg.strokeRect(px + 1, py + 1, cell - 2, cell - 2);
      }
    }

    const activeLcg = lcgStates[activeI];
    const lutOff = 0x8300 + (activeLcg >> 8);
    const embVal = st.model ? st.model.classEmbI8[coat * st.model.wDim + activeI] : 0;
    dom.regs0.innerHTML = regCells([
      ["V_SEED", fmtHex4(seed), "gold"],
      ["R2 · LCG", fmtHex4(activeLcg), ""],
      ["R14 · LUT", fmtHex4(lutOff), "indigo"],
      ["VEC_Z[i]", String(zU8[activeI]), "emerald"],
      ["V_COAT", `${coat} (${COAT_NAMES[coat]})`, ""],
      ["class_emb", fmtSigned(embVal), "gold"],
    ]);
  }

  // ---- Step 1: 1-Cycle UMULT 3x3 Convolution in I-Cache ----
  function renderStep1() {
    const posMap = {
      center: { gx: 2, gy: 2 },
      edge: { gx: 0, gy: 2 },
      corner: { gx: 0, gy: 0 },
    };
    const { gx, gy } = posMap[st.convPos] || posMap.center;
    const activeTap = st.tapIdx % 9;

    dom.posBtns.forEach((b) => b.classList.toggle("active", b.dataset.ctPos === st.convPos));

    // Evaluate all 9 taps
    const taps = [];
    let accRun = 0;
    let sumARun = 0;
    for (let t = 0; t < 9; t++) {
      const dy = Math.floor(t / 3) - 1;
      const dx = (t % 3) - 1;
      const sx = gx + dx;
      const sy = gy + dy;
      const oob = sx < 0 || sy < 0 || sx >= 6 || sy >= 6;
      const aU8 = oob ? 128 : DEMO_PATCH_6X6[sy * 6 + sx];
      const wU8 = DEMO_KERNEL_3X3[t];
      const prod = aU8 * wU8;
      if (t <= activeTap) {
        accRun += prod;
        sumARun += aU8;
      }
      taps.push({ t, dx, dy, oob, aU8, wU8, prod });
    }

    // Left canvas: 3x3 tap grid with values and OOB pad=128 indicator
    const cw = dom.c1Win.getContext("2d");
    const ww = dom.c1Win.width;
    const hw = dom.c1Win.height;
    cw.fillStyle = "#090c13";
    cw.fillRect(0, 0, ww, hw);

    const padX = 12;
    const padY = 8;
    const cellW = (ww - padX * 2) / 3;
    const cellH = (hw - padY * 2) / 3;

    for (const tp of taps) {
      const col = tp.t % 3;
      const row = Math.floor(tp.t / 3);
      const x = padX + col * cellW;
      const y = padY + row * cellH;
      const isCur = tp.t === activeTap;
      const done = tp.t <= activeTap;

      if (tp.oob) {
        cw.fillStyle = isCur ? "rgba(139,128,249,0.34)" : "rgba(139,128,249,0.14)";
      } else {
        const intensity = (tp.aU8 - 96) / 140;
        cw.fillStyle = done
          ? `rgba(242,193,78,${(0.14 + intensity * 0.25).toFixed(2)})`
          : "rgba(255,255,255,0.03)";
      }
      cw.fillRect(x + 2, y + 2, cellW - 4, cellH - 4);

      cw.strokeStyle = isCur
        ? "#34d399"
        : tp.oob
          ? "rgba(139,128,249,0.65)"
          : "rgba(255,255,255,0.12)";
      cw.lineWidth = isCur ? 2.2 : 1;
      cw.strokeRect(x + 2, y + 2, cellW - 4, cellH - 4);

      cw.font = "600 9.5px ui-monospace, monospace";
      cw.textAlign = "center";
      cw.fillStyle = tp.oob ? "#a5b4fc" : "#eef1f6";
      cw.fillText(tp.oob ? "PAD 128" : `a=${tp.aU8}`, x + cellW * 0.5, y + cellH * 0.42);
      cw.font = "9px ui-monospace, monospace";
      cw.fillStyle = "#f2c14e";
      cw.fillText(`w=${tp.wU8}`, x + cellW * 0.5, y + cellH * 0.74);
    }
    cw.textAlign = "left";

    // Right canvas: 9-tap UMULT bar chart + running accumulation
    const ca = dom.c1Acc.getContext("2d");
    const wa = dom.c1Acc.width;
    const ha = dom.c1Acc.height;
    ca.fillStyle = "#090c13";
    ca.fillRect(0, 0, wa, ha);

    const maxProd = 255 * 220;
    const bPad = 10;
    const bw = (wa - bPad * 2) / 9;
    const plotH = ha - 44;

    for (const tp of taps) {
      const bh = Math.max(3, (tp.prod / maxProd) * plotH);
      const bx = bPad + tp.t * bw;
      const by = ha - 26 - bh;
      const isCur = tp.t === activeTap;
      const done = tp.t <= activeTap;
      ca.fillStyle = isCur
        ? "#34d399"
        : done
          ? tp.oob
            ? "#8b80f9"
            : "#f2c14e"
          : "rgba(255,255,255,0.12)";
      ca.fillRect(bx + 2, by, bw - 4, bh);

      ca.fillStyle = isCur ? "#34d399" : "#667085";
      ca.font = "8.5px ui-monospace, monospace";
      ca.textAlign = "center";
      ca.fillText(String(tp.t), bx + bw * 0.5, ha - 12);
    }
    ca.textAlign = "left";
    ca.fillStyle = "#eef1f6";
    ca.font = "9.5px ui-monospace, monospace";
    ca.fillText(`acc = ${accRun.toLocaleString()}`, 10, 15);

    const cur = taps[activeTap];
    dom.regs1.innerHTML = regCells([
      ["Tap", `${activeTap + 1} / 9`, ""],
      ["R6 · a_u8", cur.oob ? "128 (pad)" : String(cur.aU8), cur.oob ? "indigo" : ""],
      ["R0 · w_u8", String(cur.wU8), "gold"],
      ["UMULT", cur.prod.toLocaleString(), "emerald"],
      ["R3:R2 · acc", accRun.toLocaleString(), "gold"],
      ["R7 · sum_a", String(sumARun), ""],
    ]);
  }

  // ---- Step 2: 8-Strip SRAM Overlap Halo ----
  function renderStep2() {
    const strip = st.stripIdx;
    const g = getStripGeometry(strip);

    dom.stripBtns.forEach((b, i) => b.classList.toggle("active", i === strip));
    dom.haloToggle.classList.toggle("active", st.haloOn);
    dom.haloToggle.setAttribute("aria-pressed", String(st.haloOn));
    dom.haloToggle.textContent = st.haloOn ? "±1 Halo: ON" : "±1 Halo: OFF (Seams)";

    // Left canvas: live cat with strip & halo
    const ctx = dom.c2Strip.getContext("2d", { alpha: false });
    const cw = dom.c2Strip.width;
    const ch = dom.c2Strip.height;
    const scale = cw / 64;

    if (st.cat && st.model) {
      const off = document.createElement("canvas");
      off.width = 64;
      off.height = 64;
      const oCtx = off.getContext("2d");
      const img = oCtx.createImageData(64, 64);
      const u32 = new Uint32Array(img.data.buffer);
      const pal = st.model.paletteRgba;
      for (let i = 0; i < 4096; i++) u32[i] = pal[st.cat.mode3Idx[i]];
      oCtx.putImageData(img, 0, 0);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(off, 0, 0, cw, ch);
    } else {
      ctx.fillStyle = "#11151e";
      ctx.fillRect(0, 0, cw, ch);
    }

    // Dim rows outside current strip
    ctx.fillStyle = "rgba(9, 11, 16, 0.58)";
    if (g.y64Lo > 0) ctx.fillRect(0, 0, cw, g.y64Lo * scale);
    if (g.y64Hi + 1 < 64) ctx.fillRect(0, (g.y64Hi + 1) * scale, cw, ch - (g.y64Hi + 1) * scale);

    if (st.haloOn) {
      if (g.y64InLo < g.y64Lo) {
        ctx.fillStyle = "rgba(139, 128, 249, 0.55)";
        ctx.fillRect(0, g.y64InLo * scale, cw, scale);
      }
      if (g.y64InHi > g.y64Hi) {
        ctx.fillStyle = "rgba(139, 128, 249, 0.55)";
        ctx.fillRect(0, (g.y64Hi + 1) * scale, cw, scale);
      }
      ctx.save();
      ctx.setLineDash([3, 2]);
      ctx.strokeStyle = "#8b80f9";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(1, g.y64InLo * scale + 0.5, cw - 2, (g.y64InHi - g.y64InLo + 1) * scale - 1);
      ctx.restore();
    } else {
      // Visualize seam artifacts along strip boundaries when halo is disabled
      ctx.fillStyle = "rgba(248, 113, 113, 0.85)";
      for (let s = 1; s < 8; s++) {
        ctx.fillRect(0, s * 8 * scale - 1, cw, 2);
      }
    }

    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 2;
    ctx.strokeRect(1, g.y64Lo * scale + 1, cw - 2, 8 * scale - 2);

    // Right side: Live 64 KB SRAM single-bank map
    const blocks = [
      { addr: "$0400", name: "Mode 3 FB", kb: "16 KB", cls: "gold", active: true },
      { addr: "$4400", name: "RES16 16×16", kb: "8 KB", cls: "indigo", active: true },
      {
        addr: "$7000",
        name: `S32_IN (${g.rows32In}r)`,
        kb: `${((g.rows32In * 32 * 32) / 1024).toFixed(0)} KB`,
        cls: "emerald",
        active: true,
      },
      {
        addr: "$A800",
        name: `S64_IN (${st.haloOn ? g.rows64In : 8}r)`,
        kb: `${(((st.haloOn ? g.rows64In : 8) * 64 * 16) / 1024).toFixed(0)} KB`,
        cls: "emerald",
        active: true,
      },
      { addr: "$D000", name: "S64_OUT (8r)", kb: "8 KB", cls: "gold", active: true },
    ];

    dom.sramMap.innerHTML = `
      <div class="ct-sram-title">64 KB Cart SRAM ($70:0000–FFFF)</div>
      ${blocks
        .map(
          (b) => `
          <div class="ct-sram-row">
            <span class="ct-sram-addr">${b.addr}</span>
            <span class="ct-sram-name">${b.name}</span>
            <span class="ct-sram-kb ${b.cls}">${b.kb}</span>
          </div>
        `
        )
        .join("")}
      <div class="ct-sram-foot">
        <span>Peak: <strong class="gold">${(g.mem.peakBytes / 1024).toFixed(1)} KB</strong> / 64 KB</span>
        <span class="${st.haloOn ? "emerald" : "warn"}">${st.haloOn ? "0 seams" : "border seams!"}</span>
      </div>
    `;

    dom.regs2.innerHTML = regCells([
      ["V_STRIP", `${strip} (Strip ${strip + 1}/8)`, "gold"],
      ["V_Y64_LO..HI", `${g.y64Lo}..${g.y64Hi}`, ""],
      ["V_Y64_IN", st.haloOn ? `${g.y64InLo}..${g.y64InHi}` : `${g.y64Lo}..${g.y64Hi} (none)`, st.haloOn ? "indigo" : ""],
      ["V_Y32_OUT", `${g.y32OutLo}..${g.y32OutHi}`, ""],
      ["V_Y32_IN", `${g.y32InLo}..${g.y32InHi}`, ""],
      ["RAMBR", "$00 (64 KB)", "emerald"],
    ]);
  }

  // ---- Step 3: Hardware FMULT; ROL Requant + SiLU LUT ----
  function renderStep3() {
    const xI8 = st.reqX;
    const invRms = st.reqInvRms;
    const gainQ12 = st.reqGain;
    const shiftQ5 = st.reqShift;

    dom.reqXSlider.value = String(xI8);
    dom.reqXVal.textContent = fmtSigned(xI8);
    dom.reqGainSlider.value = String(gainQ12);
    dom.reqGainVal.textContent = `${(gainQ12 / 4096).toFixed(2)}× (${gainQ12})`;

    // Exact hardware math from GsuRmsNormAda lines 702-711:
    // h_norm_q8 = ((xI8 << 8) * invRms) >> 16   (hardware FMULT)
    // y_styled  = ((h_norm_q8 * gainQ12) >> 15) + shiftQ5  (hardware FMULT; ROL)
    const hNormQ8 = ((xI8 << 8) * invRms) >> 16;
    const scaled = (hNormQ8 * gainQ12) >> 15;
    const biased = clampU8(scaled + shiftQ5 + 128);
    const siluOut = st.model
      ? st.model.siluLut[biased]
      : clampU8(Math.round(128 + (biased - 128) / (1 + Math.exp(-(biased - 128) / 24))));

    // Draw 256-entry SILU_LUT curve + live signal marker
    const ctx = dom.c3Silu.getContext("2d");
    const w = dom.c3Silu.width;
    const h = dom.c3Silu.height;
    ctx.fillStyle = "#090c13";
    ctx.fillRect(0, 0, w, h);

    const pad = { l: 28, r: 14, t: 14, b: 22 };
    const pw = w - pad.l - pad.r;
    const ph = h - pad.t - pad.b;

    const xOf = (u) => pad.l + (u / 255) * pw;
    const yOf = (u) => pad.t + ph - (u / 255) * ph;

    // Grid & zero axes (u = 128)
    ctx.strokeStyle = "rgba(255,255,255,0.07)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(xOf(128), pad.t);
    ctx.lineTo(xOf(128), pad.t + ph);
    ctx.moveTo(pad.l, yOf(128));
    ctx.lineTo(pad.l + pw, yOf(128));
    ctx.stroke();

    // Identity reference line
    ctx.strokeStyle = "rgba(255,255,255,0.12)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(xOf(0), yOf(0));
    ctx.lineTo(xOf(255), yOf(255));
    ctx.stroke();
    ctx.setLineDash([]);

    // SILU_LUT curve
    ctx.beginPath();
    for (let i = 0; i < 256; i++) {
      const sv = st.model
        ? st.model.siluLut[i]
        : clampU8(Math.round(128 + (i - 128) / (1 + Math.exp(-(i - 128) / 24))));
      const px = xOf(i);
      const py = yOf(sv);
      if (i === 0) ctx.moveTo(px, py);
      else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 2;
    ctx.stroke();

    // Active lookup crosshair
    const cx = xOf(biased);
    const cy = yOf(siluOut);
    ctx.strokeStyle = "rgba(52,211,153,0.7)";
    ctx.setLineDash([3, 2]);
    ctx.beginPath();
    ctx.moveTo(cx, pad.t + ph);
    ctx.lineTo(cx, cy);
    ctx.lineTo(pad.l, cy);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.fillStyle = "#34d399";
    ctx.beginPath();
    ctx.arc(cx, cy, 5, 0, Math.PI * 2);
    ctx.fill();
    ctx.strokeStyle = "#090c13";
    ctx.lineWidth = 1.6;
    ctx.stroke();

    ctx.fillStyle = "#98a2b3";
    ctx.font = "9px ui-monospace, monospace";
    ctx.fillText("0 (-128)", pad.l, h - 6);
    ctx.fillText("128 (0)", xOf(128) - 18, h - 6);
    ctx.fillText("255 (+127)", w - 66, h - 6);
    ctx.fillStyle = "#34d399";
    ctx.font = "600 10px ui-monospace, monospace";
    ctx.fillText(`SILU_LUT[${biased}] → ${siluOut}`, pad.l + 4, pad.t + 12);

    dom.regs3.innerHTML = regCells([
      ["x − 128", fmtSigned(xI8), ""],
      ["FMULT norm", fmtSigned(hNormQ8), "indigo"],
      ["FMULT; ROL", fmtSigned(scaled), "gold"],
      ["+ shift +128", String(biased), ""],
      ["R14 · SILU", fmtHex4(0x8200 + biased), "indigo"],
      ["GETB out", `${siluOut} (${fmtSigned(siluOut - 128)})`, "emerald"],
    ]);
  }

  // ---- Step 4: 4x4 Bayer Dither + Hardware 2x2 PLOT ----
  function renderStep4() {
    const cursor = st.plotCursor & 63;
    const lx = cursor & 7;
    const ly = cursor >> 3;
    // Sample an 8x8 fur/eye patch from the active cat (centered at 24, 24)
    const x0 = 24;
    const y0 = 24;

    dom.bayerToggle.classList.toggle("active", st.bayerOn);
    dom.bayerToggle.setAttribute("aria-pressed", String(st.bayerOn));
    dom.bayerToggle.textContent = st.bayerOn ? "Bayer 4×4: ON" : "Bayer 4×4: OFF";

    const ctx = dom.c4Patch.getContext("2d", { alpha: false });
    const size = dom.c4Patch.width;
    const cell = size / 8;
    ctx.fillStyle = "#090c13";
    ctx.fillRect(0, 0, size, size);

    let actR = 204;
    let actG = 166;
    let actB = 122;
    let actD = 0;
    let actBgr = 0;
    let actIdx = 4;
    let actHex = "#cca67a";

    for (let y = 0; y < 8; y++) {
      for (let x = 0; x < 8; x++) {
        const gx = x0 + x;
        const gy = y0 + y;
        let r8 = 180 + ((x * 7 + y * 5) & 63);
        let g8 = 148 + ((x * 5 + y * 6) & 55);
        let b8 = 112 + ((x * 4 + y * 4) & 47);

        if (st.cat) {
          const p3 = (gy * 64 + gx) * 3;
          r8 = st.cat.rawRgb[p3];
          g8 = st.cat.rawRgb[p3 + 1];
          b8 = st.cat.rawRgb[p3 + 2];
        }

        const bIdx = ((gy & 3) << 2) | (gx & 3);
        const d = st.bayerOn && st.model ? st.model.bayer4D3[bIdx] : 0;
        const r5 = Math.min(31, (r8 + d) >> 3);
        const g5 = Math.min(31, (g8 + d) >> 3);
        const b5 = Math.min(31, (b8 + d) >> 3);
        const bgr555 = (b5 << 10) | (g5 << 5) | r5;
        const idx = st.model ? st.model.rgb555Lut[bgr555] : 4;
        const palHex = st.model ? bgr555ToHex(st.model.cgramPal[idx]) : bgr555ToHex(bgr555);

        const px = x * cell;
        const py = y * cell;
        ctx.fillStyle = palHex;
        ctx.fillRect(px, py, cell, cell);

        // Subtle 2x2 sub-pixel quad lines showing hardware 2x2 PLOT
        ctx.strokeStyle = "rgba(0,0,0,0.18)";
        ctx.lineWidth = 0.75;
        ctx.strokeRect(px + 0.5, py + 0.5, cell - 1, cell - 1);

        if (x === lx && y === ly) {
          actR = r8;
          actG = g8;
          actB = b8;
          actD = d;
          actBgr = bgr555;
          actIdx = idx;
          actHex = palHex;
        }
      }
    }

    // Highlight active 2x2 PLOT cell
    const hx = lx * cell;
    const hy = ly * cell;
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 2.4;
    ctx.strokeRect(hx + 1.5, hy + 1.5, cell - 3, cell - 3);
    // Inner cross to emphasize 4 PLOT writes (2x2 hardware pixels)
    ctx.strokeStyle = "rgba(9,11,16,0.75)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(hx + cell * 0.5, hy + 3);
    ctx.lineTo(hx + cell * 0.5, hy + cell - 3);
    ctx.moveTo(hx + 3, hy + cell * 0.5);
    ctx.lineTo(hx + cell - 3, hy + cell * 0.5);
    ctx.stroke();

    const gx = x0 + lx;
    const gy = y0 + ly;
    dom.swChip.style.background = actHex;
    dom.swLabel.textContent = `COLOR #${actIdx} → 2×2 PLOT`;
    dom.plotFormula.innerHTML =
      `<code>rgb(${actR},${actG},${actB}) + Bayer(${actD}) → <strong>${fmtHex4(actBgr)}</strong> → LUT → <strong>#${actIdx}</strong></code>`;

    const palRgb = st.model ? bgr555ToRgb(st.model.cgramPal[actIdx]) : [actR, actG, actB];
    dom.regs4.innerHTML = regCells([
      ["R3 · Bayer", `+${actD}`, "indigo"],
      ["R0 · BGR555", fmtHex4(actBgr), "gold"],
      ["R14 · LUT", `$41:${fmtHex4(actBgr).slice(1)}`, ""],
      ["COLOR", `#${actIdx} (${palRgb[0]},${palRgb[1]},${palRgb[2]})`, "emerald"],
      ["R1 · PLOT X", `${gx * 2}..${gx * 2 + 1}`, ""],
      ["R2 · PLOT Y", `${gy * 2}..${gy * 2 + 1}`, ""],
    ]);
  }

  function renderActiveVisual() {
    if (st.stepIdx === 0) renderStep0();
    else if (st.stepIdx === 1) renderStep1();
    else if (st.stepIdx === 2) renderStep2();
    else if (st.stepIdx === 3) renderStep3();
    else renderStep4();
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
    dom.blocks.forEach((b, i) => {
      b.classList.toggle("is-active", i === st.stepIdx);
    });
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
        st.prngAccumMs += dt;
        if (st.prngAccumMs >= 160) {
          st.prngAccumMs = 0;
          st.prngIdx = (st.prngIdx + 1) & 31;
          renderStep0();
        }
      } else if (st.stepIdx === 1) {
        st.tapAccumMs += dt;
        if (st.tapAccumMs >= 520) {
          st.tapAccumMs = 0;
          st.tapIdx = (st.tapIdx + 1) % 9;
          renderStep1();
        }
      } else if (st.stepIdx === 2) {
        st.stripAccumMs += dt;
        if (st.stripAccumMs >= 950) {
          st.stripAccumMs = 0;
          st.stripIdx = (st.stripIdx + 1) & 7;
          renderStep2();
        }
      } else if (st.stepIdx === 3) {
        st.reqPhase += dt * 0.0014;
        st.reqX = Math.round(Math.sin(st.reqPhase) * 96);
        renderStep3();
      } else if (st.stepIdx === 4) {
        st.plotAccumMs += dt;
        if (st.plotAccumMs >= 210) {
          st.plotAccumMs = 0;
          st.plotCursor = (st.plotCursor + 1) & 63;
          renderStep4();
        }
      }
    }

    st.rafId = requestAnimationFrame(tick);
  }

  // ---- Event bindings ----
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

  // Step 0 controls
  dom.seedSlider.addEventListener("input", () => {
    setPlaying(false);
    st.seedVal = Number(dom.seedSlider.value);
    renderStep0();
  });
  dom.coatBtns.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      st.coatVal = i;
      renderStep0();
    });
  });

  // Step 1 controls
  dom.posBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      st.convPos = btn.dataset.ctPos;
      renderStep1();
    });
  });
  dom.btnStepTap.addEventListener("click", () => {
    setPlaying(false);
    st.tapIdx = (st.tapIdx + 1) % 9;
    renderStep1();
  });
  dom.c1Win.addEventListener("click", (e) => {
    const rect = dom.c1Win.getBoundingClientRect();
    const nx = Math.max(0, Math.min(0.999, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(0.999, (e.clientY - rect.top) / rect.height));
    setPlaying(false);
    st.tapIdx = Math.floor(ny * 3) * 3 + Math.floor(nx * 3);
    renderStep1();
  });

  // Step 2 controls
  dom.stripBtns.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      setPlaying(false);
      st.stripIdx = i;
      renderStep2();
    });
  });
  dom.haloToggle.addEventListener("click", () => {
    st.haloOn = !st.haloOn;
    renderStep2();
  });

  // Step 3 controls
  dom.reqXSlider.addEventListener("input", () => {
    setPlaying(false);
    st.reqX = Number(dom.reqXSlider.value);
    renderStep3();
  });
  dom.reqGainSlider.addEventListener("input", () => {
    st.reqGain = Number(dom.reqGainSlider.value);
    renderStep3();
  });

  // Step 4 controls
  dom.bayerToggle.addEventListener("click", () => {
    st.bayerOn = !st.bayerOn;
    renderStep4();
  });
  dom.btnStepPx.addEventListener("click", () => {
    setPlaying(false);
    st.plotCursor = (st.plotCursor + 1) & 63;
    renderStep4();
  });
  const pickPatchPixel = (e) => {
    const rect = dom.c4Patch.getBoundingClientRect();
    const nx = Math.max(0, Math.min(0.999, (e.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(0.999, (e.clientY - rect.top) / rect.height));
    setPlaying(false);
    st.plotCursor = (Math.floor(ny * 8) << 3) | Math.floor(nx * 8);
    renderStep4();
  };
  dom.c4Patch.addEventListener("pointerdown", pickPatchPixel);
  dom.c4Patch.addEventListener("pointermove", (e) => {
    if (e.buttons === 1) pickPatchPixel(e);
  });

  const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(() => updateBridge()) : null;
  ro?.observe(dom.stage);
  ro?.observe(dom.visualCard);
  dom.codeBody.addEventListener("scroll", updateBridge, { passive: true });
  window.addEventListener("resize", updateBridge);
  window.addEventListener(
    "scroll",
    () => {
      if (st.visible) updateBridge();
    },
    { passive: true }
  );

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
    init(model) {
      st.model = model;
      renderActiveVisual();
    },
    updateCat(catSession) {
      st.cat = catSession;
      if (catSession) {
        st.seedVal = catSession.seed;
        st.coatVal = catSession.coatId;
      }
      renderActiveVisual();
    },
  };
}
