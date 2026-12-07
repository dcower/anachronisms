/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES AI Sketch.
 *
 * Displays verbatim excerpts from rom/src/gsu_sketch.asm with exact line
 * numbers, paired via a dynamic glowing SVG curly brace bridge to live
 * interactive SuperFX GSU-2 hardware visualizations:
 *   01. 576-Dim Spatial Residual Features      — Block 3, L608–637
 *   02. 1.58-Bit Zero-Skip Ternary MatVec      — Block 4, L647–665, L701–721
 *   03. Division-Free SmartBeam IoU Verifier   — Block 8, L1144–1175
 *   04. 10-Op CSG Rasterizer & 4bpp PLOT       — Blocks 1 & 2, L452–475, L347–360
 */

import {
  CANVAS_CELLS,
  OP_IS_SUB,
  R2_LUT,
  buildFeaturesInt,
  computeInterUnion,
  drawBeveled16x16,
  rasterizeInstr,
  synthesizeFullInt,
} from "./sketch_engine.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "xor", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcs", "bcc",
  "bra", "hib", "lob", "swap", "move", "moves", "ibt", "iwt", "romb", "ramb",
  "getb", "getbh", "getbs", "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp",
  "or", "and", "lsr", "asr", "rol", "not", "sex", "color", "plot", "rpix",
  "loop", "jmp", "nop", "cache", "cmode", "stop", "macro",
]);

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightGsuLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+)|(%[A-Za-z0-9_]+\(\))|(#!?\$?[0-9A-Fa-f-]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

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
    id: "features",
    num: "01",
    shortTitle: "576-Dim Residual",
    title: "Live 576-Dim Spatial Residual Feature Builder",
    blockTag: "Block 3 · $01:8600",
    lineRange: "L608–637",
    summary:
      "Before each synthesis step, GsuBuildFeatures scans TARGET and RENDERED in SRAM, writing +48 for missing ink, -48 for overdrawn ink, and accumulating 4×16 row/column error projections (+3 per pixel, max 48) so the 576-wide dot product never overflows 16 bits.",
    lines: [
      [608, "    to r5 : ldb (r1) : inc r1 ; t"],
      [609, "    to r6 : ldb (r2) : inc r2 ; r"],
      [null, "···"],
      [618, "    from r5 : sub r6"],
      [619, "    beq .bf_d0 : nop"],
      [620, "    bmi .bf_dm : nop"],
      [621, "    ; d == +1 (missing): v_in[idx]=+48, miss_row[y]+=3, miss_col[x]+=3"],
      [622, "    ibt r0, #48 : stb (r3) : inc r3"],
      [623, "    iwt r9, #(!G_V_IN+512) : from r9 : add r7 : move r9, r0"],
      [624, "    ldb (r9) : add #3 : stb (r9)"],
      [null, "···"],
      [629, "    ; d == -1 (overdrawn): v_in[idx]=-48, over_row[y]+=3, over_col[x]+=3"],
      [630, "    ibt r0, #-48 : stb (r3) : inc r3"],
      [631, "    iwt r9, #(!G_V_IN+544) : from r9 : add r7 : move r9, r0"],
      [632, "    ldb (r9) : add #3 : stb (r9)"],
    ],
  },
  {
    id: "ternary",
    num: "02",
    shortTitle: "1.58-Bit MatVec",
    title: "Zero-Skip 1.58-Bit Ternary Dot Product & FMULT",
    blockTag: "Block 4 · $01:8800",
    lineRange: "L647–665, L701–721",
    summary:
      "Every linear layer in Bank $41 packs 4 ternary trits per byte. Zero trits (00) branch straight past the SRAM load in 3 cycles; non-zero trits sign-extend and add or subtract into R4 before a single hardware FMULT; ROL rescales the row.",
    lines: [
      [647, "macro trit_fast()"],
      [648, "    lsr                      ; CY = b0"],
      [649, "    bcs ?b0_1"],
      [650, "    lsr                      ; delay slot: CY = b1"],
      [651, "    bcc ?done                ; 00 -> skip (0 SRAM reads!)"],
      [653, "    to r2 : ldb (r7)"],
      [654, "    with r2 : sex"],
      [655, "    with r4 : sub r2"],
      [658, "?b0_1:"],
      [661, "    to r2 : ldb (r7)"],
      [662, "    with r2 : sex"],
      [663, "    with r4 : add r2"],
      [null, "···"],
      [701, ".mv_byte:"],
      [702, "    getb"],
      [703, "    inc r14"],
      [704, "    %trit_fast()             ; x4 unrolled per byte"],
      [708, "    loop"],
      [null, "···"],
      [719, "    from r4 : fmult"],
      [720, "    rol"],
      [721, "    add r1                   ; val + bias_i8[m]"],
    ],
  },
  {
    id: "smartbeam",
    num: "03",
    shortTitle: "SmartBeam IoU",
    title: "Division-Free Unsigned 16-Bit IoU Candidate Check",
    blockTag: "Block 8 · $01:9000",
    lineRange: "L1144–1175",
    summary:
      "After rasterizing each candidate onto scratch buffer G_CAND_BUF, Block 8 counts intersection (R7) and union (R5) over all 256 pixels and cross-multiplies via LMULT. Because 255 × 256 = 65,280 fits in uint16, the GSU picks the exact best IoU without a single division.",
    lines: [
      [1144, "    iwt r1, #!G_CAND_BUF : iwt r2, #!G_TARGET"],
      [1147, ".ev_iou:"],
      [1148, "    to r3 : ldb (r1) : inc r1"],
      [1149, "    to r6 : ldb (r2) : inc r2"],
      [1150, "    from r3 : and r6 : beq .ev_ni : nop : inc r7"],
      [1152, "    from r3 : or r6 : beq .ev_nu : nop : inc r5"],
      [null, "···"],
      [1164, "    from r8 : cmp r9 : bge .ev_next : nop ; already 100% matched!"],
      [1165, "    from r7 : cmp r5 : beq .ev_win : nop  ; candidate is 100% match!"],
      [1167, "    ; Unsigned 16-bit cross-multiplication via LMULT (max 255*256 = 65,280!)"],
      [1168, "    move r6, r9 : from r7 : lmult : move r10, r4 ; r10 = lhs = inter * best_union"],
      [1169, "    move r6, r5 : from r8 : lmult : move r11, r4 ; r11 = rhs = best_inter * union"],
      [1171, "    from r11 : cmp r10 : bcs .ev_next : nop"],
      [1173, ".ev_win:"],
      [1174, "    sms (!SB_BEST_I), r7 : sms (!SB_BEST_U), r5"],
    ],
  },
  {
    id: "raster",
    num: "04",
    shortTitle: "CSG & 4bpp PLOT",
    title: "Lookup-Table Disc Rasterizer & Hardware 4bpp Bevel PLOT",
    blockTag: "Blocks 1 & 2 · $01:8200 / $01:8400",
    lineRange: "L452–475, L347–360",
    summary:
      "CIRC_ADD and CIRC_SUB replace squares with 16-byte LUT fetches (SQ_LUT + R2_LUT) and early row rejection. To display the result, Block 1 streams each 6×6 beveled cell straight through hardware COLOR + PLOT instructions into 4bpp SNES tiles.",
    lines: [
      [452, "    lms r1, (!R_P1) : iwt r2, #!OFF_R2_LUT : from r1 : to r14 : add r2"],
      [453, "    getb : move r7, r0       ; r7 = r2 (0..64)"],
      [null, "···"],
      [462, "    iwt r6, #!OFF_SQ_LUT : to r14 : add r6"],
      [463, "    getb : move r10, r0      ; r10 = dy2"],
      [464, "    from r7 : cmp r10 : blt .cy_next : nop ; if r2 < dy2 -> skip row!"],
      [473, "    getb : add r10           ; r0 = dy2 + dx2"],
      [474, "    from r7 : cmp r0 : blt .cx_skip : nop ; if r2 < dy2+dx2 -> skip"],
      [475, "    from r9 : stb (r3)"],
      [null, "···"],
      [347, "    ; Row 0: hi x4, mid x1, grid_c x1"],
      [349, "    from r7 : color : plot : plot : plot : plot"],
      [350, "    from r8 : color : plot"],
      [351, "    from r10 : color : plot"],
      [356, ".mid_lp:"],
      [358, "    from r7 : color : plot"],
      [359, "    from r8 : color : plot : plot : plot"],
      [360, "    from r9 : color : plot"],
    ],
  },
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

export function createSketchCodeTour(container) {
  if (!container) {
    return { setVisible() {}, setModel() {} };
  }

  const st = {
    visible: false,
    model: null,
    houseRes: null,
    stepIdx: 0,
    playing: true,
    rafId: null,
    lastTs: 0,

    // Step 0: Residual builder step cursor
    featStep: 3, // Step 4 of HOUSE (doorway carving!)
    featAccum: 0,

    // Step 1: Ternary trit byte cursor
    byteCursor: 0,
    tritAccum: 0,

    // Step 2: SmartBeam candidate cursor
    candIdx: 0,
    candAccum: 0,

    // Step 3: CSG primitive demo selector
    primMode: "circ_sub", // "rect_add" | "circ_sub" | "tri_add" | "diag_l"
    primAccum: 0,
  };

  // Render full shell
  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_sketch.asm</span>
          <span class="ct-hw-note">10 I-Cache Blocks (&le;512 B each) · Bank $41 (62.9 KB)</span>
        </div>
        <div class="ct-step-pills" id="ct-step-pills">
          ${STEPS.map(
            (s, i) => `
            <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}">
              <span class="ct-pill-num">${s.num}</span>
              <span>${s.shortTitle}</span>
            </button>`
          ).join("")}
        </div>
        <div class="ct-controls">
          <button type="button" class="ct-btn ct-btn-play active" id="ct-play-btn">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="ct-next-btn">Next →</button>
        </div>
      </div>

      <div class="ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_sketch.asm</span>
            <span class="ct-editor-range" id="ct-editor-range">${STEPS[0].lineRange}</span>
          </div>
          <div class="ct-code-body" id="ct-code-body">
            ${STEPS.map((s, idx) => {
              const codeLines = s.lines
                .map(([ln, src]) => {
                  if (ln === null) {
                    return `<span class="ct-line ct-ellipsis"><span class="ct-ln"></span><span class="ct-src">${escHtml(src)}</span></span>`;
                  }
                  return `<span class="ct-line"><span class="ct-ln">${ln}</span><span class="ct-src">${highlightGsuLine(src)}</span></span>`;
                })
                .join("");
              return `
                ${idx > 0 ? `<div class="ct-fold">···</div>` : ""}
                <div class="ct-block${idx === 0 ? " is-active" : ""}" data-ct-block="${idx}">
                  <div class="ct-block-banner">
                    <span class="ct-block-num">${s.num}</span>
                    <span class="ct-block-name">${s.shortTitle}</span>
                    <span class="ct-block-tag">${s.blockTag}</span>
                  </div>
                  <div class="ct-code-scroll">
                    <pre class="ct-pre">${codeLines}</pre>
                  </div>
                </div>`;
            }).join("")}
          </div>
        </div>

        <div class="ct-bridge" id="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="ct-bridge-svg">
            <defs>
              <linearGradient id="sktc-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="#f2c14e" />
                <stop offset="100%" stop-color="#24d8f8" />
              </linearGradient>
              <filter id="sktc-brace-glow" x="-40%" y="-40%" width="180%" height="180%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="ct-conn-dot" class="ct-conn-dot" r="4" cx="0" cy="0" />
          </svg>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="ct-vis-step">STEP 01 / 04</span>
              <span class="ct-vis-tag" id="ct-vis-tag">${STEPS[0].blockTag}</span>
            </div>
            <h3 class="ct-vis-title" id="ct-vis-title">${STEPS[0].title}</h3>
            <p class="ct-vis-desc" id="ct-vis-desc">${STEPS[0].summary}</p>

            <!-- Pane 0: 576-Dim Residual -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-box">
                <canvas id="ct-cv-feat" width="320" height="176"></canvas>
                <div class="ct-canvas-cap">
                  <span>SRAM !G_V_IN ($70:0700 · 576 B)</span>
                  <span id="ct-feat-cap">HOUSE Step 4</span>
                </div>
              </div>
              <div class="ct-reg-grid" id="ct-feat-regs"></div>
            </div>

            <!-- Pane 1: 1.58-Bit Zero-Skip MatVec -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-trit" width="320" height="168"></canvas>
                <div class="ct-canvas-cap">
                  <span>Bank $41 W_enc1 Packed Trits</span>
                  <span id="ct-trit-cap">Byte #0 / 144</span>
                </div>
              </div>
              <div class="ct-reg-grid" id="ct-trit-regs"></div>
            </div>

            <!-- Pane 2: SmartBeam Division-Free IoU -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-beam" width="320" height="176"></canvas>
                <div class="ct-canvas-cap">
                  <span>SRAM !G_CAND_BUF vs !G_TARGET</span>
                  <span id="ct-beam-cap">Candidate 1 / 16</span>
                </div>
              </div>
              <div class="ct-reg-grid" id="ct-beam-regs"></div>
            </div>

            <!-- Pane 3: CSG Rasterizer & 4bpp PLOT -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-mini-controls" id="ct-prim-pills">
                <button type="button" class="ct-pill active" data-prim="circ_sub">CIRC- Carve</button>
                <button type="button" class="ct-pill" data-prim="rect_add">RECT+ Box</button>
                <button type="button" class="ct-pill" data-prim="tri_add">TRI+ Roof</button>
                <button type="button" class="ct-pill" data-prim="diag_l">DGL+ Blade</button>
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-ras" width="320" height="168"></canvas>
                <div class="ct-canvas-cap">
                  <span>16×16 Rasterizer → 6×6 Hardware 4bpp PLOT</span>
                  <span id="ct-ras-cap">SCMR = $19</span>
                </div>
              </div>
              <div class="ct-reg-grid" id="ct-ras-regs"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const codeBody = container.querySelector("#ct-code-body");
  const editorRange = container.querySelector("#ct-editor-range");
  const visStep = container.querySelector("#ct-vis-step");
  const visTag = container.querySelector("#ct-vis-tag");
  const visTitle = container.querySelector("#ct-vis-title");
  const visDesc = container.querySelector("#ct-vis-desc");
  const playBtn = container.querySelector("#ct-play-btn");
  const nextBtn = container.querySelector("#ct-next-btn");
  const bridge = container.querySelector("#ct-bridge");
  const bracePath = container.querySelector("#ct-brace-path");
  const connGlow = container.querySelector("#ct-conn-glow");
  const connPath = container.querySelector("#ct-conn-path");
  const connPulse = container.querySelector("#ct-conn-pulse");
  const connDot = container.querySelector("#ct-conn-dot");
  const visualCard = container.querySelector("#ct-visual-card");

  const blocks = Array.from(container.querySelectorAll("[data-ct-block]"));
  const pills = Array.from(container.querySelectorAll("[data-ct-step]"));
  const panes = Array.from(container.querySelectorAll("[data-ct-pane]"));

  function updateBrace() {
    if (!st.visible || !bridge || bridge.offsetParent === null) return;
    const activeBlock = blocks[st.stepIdx];
    if (!activeBlock) return;

    const br = bridge.getBoundingClientRect();
    const blk = activeBlock.getBoundingClientRect();
    const card = visualCard.getBoundingClientRect();
    if (br.width <= 0 || br.height <= 0) return;

    const topY = Math.max(8, Math.min(br.height - 24, blk.top - br.top + 8));
    const botY = Math.max(topY + 24, Math.min(br.height - 8, blk.bottom - br.top - 8));
    const midY = (topY + botY) * 0.5;
    const tipX = 16;
    const x0 = 2;
    const r = Math.min(10, (botY - topY) * 0.22);

    const braceD = [
      `M ${x0} ${topY}`,
      `Q ${x0 + r} ${topY} ${x0 + r} ${topY + r}`,
      `L ${x0 + r} ${midY - r}`,
      `Q ${x0 + r} ${midY} ${tipX} ${midY}`,
      `Q ${x0 + r} ${midY} ${x0 + r} ${midY + r}`,
      `L ${x0 + r} ${botY - r}`,
      `Q ${x0 + r} ${botY} ${x0} ${botY}`,
    ].join(" ");
    bracePath.setAttribute("d", braceD);

    const endX = br.width - 2;
    const endY = Math.max(24, Math.min(br.height - 24, card.top - br.top + 48));
    const c1x = tipX + (endX - tipX) * 0.45;
    const c2x = tipX + (endX - tipX) * 0.55;
    const connD = `M ${tipX} ${midY} C ${c1x} ${midY}, ${c2x} ${endY}, ${endX} ${endY}`;

    connGlow.setAttribute("d", connD);
    connPath.setAttribute("d", connD);
    connPulse.setAttribute("d", connD);
    connDot.setAttribute("cx", String(endX));
    connDot.setAttribute("cy", String(endY));
  }

  function renderPane0() {
    const cv = container.querySelector("#ct-cv-feat");
    const cap = container.querySelector("#ct-feat-cap");
    const regs = container.querySelector("#ct-feat-regs");
    if (!cv || !st.model || !st.houseRes) return;

    const target = st.model.presets[2].grid; // HOUSE
    const stepIdx = st.featStep % st.houseRes.trace.length;
    const rendered = st.houseRes.snapshots[stepIdx];
    const v = buildFeaturesInt(target, rendered);
    const m = computeInterUnion(rendered, target);

    const c = cv.getContext("2d");
    const W = cv.width;
    const H = cv.height;
    c.fillStyle = "#080c18";
    c.fillRect(0, 0, W, H);

    // 16x16 residual grid (8px/cell = 128x128 at x=12, y=22)
    drawBeveled16x16(c, 12, 22, 8, target, rendered, "diff");

    // 4 x 16-bar margin charts on the right side
    const panels = [
      { title: "MISS ROW [512..527]", off: 512, col: "#24e068", x: 154, y: 22 },
      { title: "MISS COL [528..543]", off: 528, col: "#34d399", x: 154, y: 60 },
      { title: "OVER ROW [544..559]", off: 544, col: "#ff4058", x: 154, y: 98 },
      { title: "OVER COL [560..575]", off: 560, col: "#fb7185", x: 154, y: 136 },
    ];
    for (const p of panels) {
      c.font = "bold 7.5px ui-monospace, monospace";
      c.fillStyle = p.col;
      c.fillText(p.title, p.x, p.y - 3);
      for (let i = 0; i < 16; i++) {
        const bx = p.x + i * 9.5;
        const bh = Math.round((v[p.off + i] / 48) * 22);
        c.fillStyle = "#141d34";
        c.fillRect(bx, p.y, 7, 22);
        if (bh > 0) {
          c.fillStyle = p.col;
          c.fillRect(bx, p.y + (22 - bh), 7, bh);
        }
      }
    }

    c.font = "bold 8.5px ui-monospace, monospace";
    c.fillStyle = "#eef1f6";
    c.fillText(`HOUSE · BEFORE STEP ${stepIdx + 1}`, 12, 14);
    c.fillStyle = "#98a2b3";
    c.fillText("v_in[0..255] ∈ {-48, 0, +48}", 12, 166);

    if (cap) cap.textContent = `HOUSE Step ${stepIdx + 1} · IoU ${m.iouPct}%`;
    if (regs) {
      regs.innerHTML = regCells([
        ["+Missing", `${m.missing} px`, "emerald"],
        ["-Overdrawn", `${m.overdrawn} px`, "coral"],
        ["Max |acc|", "≤ 27,648", "gold"],
      ]);
    }
  }

  function renderPane1() {
    const cv = container.querySelector("#ct-cv-trit");
    const cap = container.querySelector("#ct-trit-cap");
    const regs = container.querySelector("#ct-trit-regs");
    if (!cv || !st.model) return;

    const blk = st.model.wEnc1;
    const byteIdx = st.byteCursor % 144;
    const byteVal = blk.packed[byteIdx];
    const target = st.model.presets[2].grid;
    const vIn = buildFeaturesInt(target, new Uint8Array(CANVAS_CELLS));

    const c = cv.getContext("2d");
    const W = cv.width;
    const H = cv.height;
    c.fillStyle = "#080c18";
    c.fillRect(0, 0, W, H);

    c.font = "bold 9px ui-monospace, monospace";
    c.fillStyle = "#f2c14e";
    c.fillText(`ROM $41:${(0x1f80 + byteIdx).toString(16).toUpperCase()}  BYTE = 0x${byteVal.toString(16).toUpperCase().padStart(2, "0")}`, 12, 18);

    // Draw 4 unpacked trits as tactile hardware lanes
    let accDelta = 0;
    let skipped = 0;
    for (let j = 0; j < 4; j++) {
      const code = (byteVal >> (2 * j)) & 3;
      const trit = code === 1 ? 1 : code === 2 ? -1 : 0;
      const xVal = vIn[byteIdx * 4 + j];
      if (trit === 0) skipped++;
      else accDelta += trit * xVal;

      const lx = 12 + j * 75;
      const ly = 32;
      const col = trit === 1 ? "#34d399" : trit === -1 ? "#ff5c70" : "#475569";
      const bg = trit === 1 ? "rgba(52,211,153,0.14)" : trit === -1 ? "rgba(255,92,112,0.14)" : "rgba(71,85,105,0.16)";

      c.fillStyle = bg;
      c.fillRect(lx, ly, 69, 86);
      c.strokeStyle = col;
      c.lineWidth = 1.2;
      c.strokeRect(lx + 0.5, ly + 0.5, 68, 85);

      c.font = "bold 8px ui-monospace, monospace";
      c.fillStyle = "#98a2b3";
      c.fillText(`bits ${2 * j + 1}:${2 * j}`, lx + 6, ly + 14);

      c.font = "bold 14px ui-monospace, monospace";
      c.fillStyle = col;
      c.fillText(code.toString(2).padStart(2, "0"), lx + 6, ly + 36);

      c.font = "bold 10px ui-monospace, monospace";
      c.fillText(trit === 1 ? "+1 ADD" : trit === -1 ? "-1 SUB" : " 0 SKIP", lx + 6, ly + 56);

      c.font = "8px ui-monospace, monospace";
      c.fillStyle = "#cbd5e1";
      c.fillText(trit === 0 ? "0 SRAM rd" : `v=${xVal >= 0 ? "+" : ""}${xVal}`, lx + 6, ly + 74);
    }

    // Bottom FMULT; ROL bar
    c.fillStyle = "#121a30";
    c.fillRect(12, 130, W - 24, 26);
    c.strokeStyle = "#2b3d63";
    c.strokeRect(12.5, 130.5, W - 25, 25);
    c.font = "bold 8.5px ui-monospace, monospace";
    c.fillStyle = "#24d8f8";
    c.fillText(`FMULT; ROL · mult_q15 = ${blk.multQ15} · bias = ${blk.bias[0]}`, 20, 146);

    if (cap) cap.textContent = `Byte #${byteIdx} / 144 (4 trits)`;
    if (regs) {
      regs.innerHTML = regCells([
        ["Zero-Skipped", `${skipped} / 4`, "cyan"],
        ["Byte Δ R4", `${accDelta >= 0 ? "+" : ""}${accDelta}`, accDelta >= 0 ? "emerald" : "coral"],
        ["R6 (mult_q15)", String(blk.multQ15), "gold"],
      ]);
    }
  }

  function renderPane2() {
    const cv = container.querySelector("#ct-cv-beam");
    const cap = container.querySelector("#ct-beam-cap");
    const regs = container.querySelector("#ct-beam-regs");
    if (!cv || !st.model || !st.houseRes) return;

    // Step 4 of HOUSE (index 3: first subtractive doorway carve RECT- 7,C 2x3!)
    const tr = st.houseRes.trace[3] || st.houseRes.trace[0];
    const cands = tr.candidates || [];
    if (!cands.length) return;
    const ci = st.candIdx % cands.length;
    const cand = cands[ci];
    const target = st.model.presets[2].grid;
    const baseCanv = st.houseRes.snapshots[3];
    const testCanv = new Uint8Array(baseCanv);
    rasterizeInstr(testCanv, cand.cmd[0], cand.cmd[1], cand.cmd[2], cand.cmd[3]);

    const c = cv.getContext("2d");
    const W = cv.width;
    const H = cv.height;
    c.fillStyle = "#080c18";
    c.fillRect(0, 0, W, H);

    // Left: Candidate diff canvas (8px/cell = 128x128 at x=12, y=22)
    drawBeveled16x16(c, 12, 22, 8, target, testCanv, "diff");

    c.font = "bold 8.5px ui-monospace, monospace";
    c.fillStyle = cand.wonAtEval ? "#34d399" : "#98a2b3";
    c.fillText(`CAND #${ci + 1}: ${cand.asm}`, 12, 14);

    // Right: Cross-multiplication ledger
    const rx = 152;
    c.fillStyle = "#11192e";
    c.fillRect(rx, 22, 156, 128);
    c.strokeStyle = cand.wonAtEval ? "#34d399" : "#293b62";
    c.strokeRect(rx + 0.5, 22.5, 155, 127);

    c.font = "bold 8.5px ui-monospace, monospace";
    c.fillStyle = "#f2c14e";
    c.fillText("LMULT CROSS-CHECK", rx + 8, 38);

    c.font = "8px ui-monospace, monospace";
    c.fillStyle = "#cbd5e1";
    c.fillText(`cand:  ${cand.inter} / ${cand.union} (${cand.iouPct}%)`, rx + 8, 58);
    c.fillText(`R10 (lhs) = ${cand.lhs}`, rx + 8, 78);
    c.fillText(`R11 (rhs) = ${cand.rhs}`, rx + 8, 94);

    c.font = "bold 9px ui-monospace, monospace";
    c.fillStyle = cand.wonAtEval ? "#34d399" : "#ff5c70";
    c.fillText(cand.wonAtEval ? "R10 > R11 → NEW BEST!" : "R10 ≤ R11 → REJECT", rx + 8, 118);

    c.font = "7.5px ui-monospace, monospace";
    c.fillStyle = "#98a2b3";
    c.fillText(`Step winner: ${tr.asm}`, rx + 8, 138);

    c.fillStyle = "#667085";
    c.fillText("uint16 max: 255 × 256 = 65,280 ≤ 65,535", 12, 166);

    if (cap) cap.textContent = `Candidate ${ci + 1} / ${cands.length}`;
    if (regs) {
      regs.innerHTML = regCells([
        ["R10 (lhs)", String(cand.lhs), cand.wonAtEval ? "emerald" : "cyan"],
        ["R11 (rhs)", String(cand.rhs), "gold"],
        ["Decision", cand.wonAtEval ? "COMMIT" : "SKIP", cand.wonAtEval ? "emerald" : "coral"],
      ]);
    }
  }

  function renderPane3() {
    const cv = container.querySelector("#ct-cv-ras");
    const cap = container.querySelector("#ct-ras-cap");
    const regs = container.querySelector("#ct-ras-regs");
    if (!cv) return;

    const canv = new Uint8Array(CANVAS_CELLS);
    let label = "";
    let rInfo = [];
    if (st.primMode === "circ_sub") {
      rasterizeInstr(canv, 2, 8, 8, (12 << 4) | 0);
      rasterizeInstr(canv, 3, 8, 8, (6 << 4) | 0);
      label = "CIRC+ 8,8 r12 → CIRC- 8,8 r6";
      rInfo = [
        ["R2_LUT[12]", String(R2_LUT[12]), "gold"],
        ["R2_LUT[6]", String(R2_LUT[6]), "coral"],
        ["Pixels", String(canv.reduce((a, b) => a + b, 0)), "cyan"],
      ];
    } else if (st.primMode === "rect_add") {
      rasterizeInstr(canv, 0, 2, 3, (11 << 4) | 10);
      rasterizeInstr(canv, 1, 6, 8, (3 << 4) | 5);
      label = "RECT+ 2,3 12x11 → RECT- 6,8 4x6";
      rInfo = [
        ["Ops", "RECT+ / -", "emerald"],
        ["Write Val", "R9 = 1 / 0", "gold"],
        ["Pixels", String(canv.reduce((a, b) => a + b, 0)), "cyan"],
      ];
    } else if (st.primMode === "tri_add") {
      rasterizeInstr(canv, 8, 7, 1, (6 << 4) | 0);
      rasterizeInstr(canv, 0, 3, 8, (8 << 4) | 6);
      label = "TRI+ 7,1 H7U + RECT+ 3,8 9x7";
      rInfo = [
        ["Opcode", "TRI_ADD (8)", "emerald"],
        ["Direction", "d=0 Upright", "gold"],
        ["Pixels", String(canv.reduce((a, b) => a + b, 0)), "cyan"],
      ];
    } else {
      rasterizeInstr(canv, 7, 14, 1, (12 << 4) | 2);
      rasterizeInstr(canv, 6, 3, 9, (4 << 4) | 1);
      label = "DGL+ E,1 L13t3 + DGR+ 3,9 L5t2";
      rInfo = [
        ["Opcode", "DGL+ / DGR+", "emerald"],
        ["Thick", "3 px / 2 px", "gold"],
        ["Pixels", String(canv.reduce((a, b) => a + b, 0)), "cyan"],
      ];
    }

    const c = cv.getContext("2d");
    const W = cv.width;
    const H = cv.height;
    c.fillStyle = "#080c18";
    c.fillRect(0, 0, W, H);

    // Left: 16x16 beveled canvas (8px/cell = 128x128 at x=12, y=22)
    drawBeveled16x16(c, 12, 22, 8, canv, canv, "ai");

    // Right: Magnified 6x6 Hardware PLOT Bevel Anatomy!
    const bx = 164;
    const by = 34;
    const ps = 18;
    const bevelColors = [
      // Row 0: hi x4, mid, grid
      ["#fff0a8", "#fff0a8", "#fff0a8", "#fff0a8", "#ffb828", "#293b62"],
      ["#fff0a8", "#ffb828", "#ffb828", "#ffb828", "#c07010", "#293b62"],
      ["#fff0a8", "#ffb828", "#ffb828", "#ffb828", "#c07010", "#293b62"],
      ["#fff0a8", "#ffb828", "#ffb828", "#ffb828", "#c07010", "#293b62"],
      ["#ffb828", "#c07010", "#c07010", "#c07010", "#c07010", "#293b62"],
      ["#293b62", "#293b62", "#293b62", "#293b62", "#293b62", "#293b62"],
    ];
    for (let r = 0; r < 6; r++) {
      for (let col = 0; col < 6; col++) {
        c.fillStyle = bevelColors[r][col];
        c.fillRect(bx + col * ps, by + r * ps, ps - 1, ps - 1);
      }
    }
    c.font = "bold 8px ui-monospace, monospace";
    c.fillStyle = "#f2c14e";
    c.fillText(label, 12, 14);
    c.fillStyle = "#cbd5e1";
    c.fillText("6×6 PLOT CELL ANATOMY", bx, 26);
    c.fillStyle = "#98a2b3";
    c.fillText("R7=Hi  R8=Mid  R9=Sh  R10=Grid", bx - 10, 154);

    if (cap) cap.textContent = "SCMR = $19 (4bpp PLOT)";
    if (regs) regs.innerHTML = regCells(rInfo);
  }

  function renderActivePane() {
    if (st.stepIdx === 0) renderPane0();
    else if (st.stepIdx === 1) renderPane1();
    else if (st.stepIdx === 2) renderPane2();
    else renderPane3();
  }

  function selectStep(idx) {
    st.stepIdx = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
    const s = STEPS[st.stepIdx];

    pills.forEach((p, i) => p.classList.toggle("active", i === st.stepIdx));
    blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    panes.forEach((p, i) => { p.hidden = i !== st.stepIdx; });

    editorRange.textContent = s.lineRange;
    visStep.textContent = `STEP ${s.num} / 0${STEPS.length}`;
    visTag.textContent = s.blockTag;
    visTitle.textContent = s.title;
    visDesc.textContent = s.summary;

    const blk = blocks[st.stepIdx];
    if (blk && codeBody) {
      const top = blk.offsetTop - 24;
      codeBody.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }
    renderActivePane();
    requestAnimationFrame(updateBrace);
  }

  function loop(ts) {
    if (!st.visible) {
      st.rafId = null;
      return;
    }
    const dt = st.lastTs ? Math.min(100, ts - st.lastTs) : 16;
    st.lastTs = ts;

    if (st.playing && st.model) {
      if (st.stepIdx === 0) {
        st.featAccum += dt;
        if (st.featAccum >= 1400) {
          st.featAccum = 0;
          st.featStep++;
          renderPane0();
        }
      } else if (st.stepIdx === 1) {
        st.tritAccum += dt;
        if (st.tritAccum >= 950) {
          st.tritAccum = 0;
          st.byteCursor = (st.byteCursor + 1) % 144;
          renderPane1();
        }
      } else if (st.stepIdx === 2) {
        st.candAccum += dt;
        if (st.candAccum >= 900) {
          st.candAccum = 0;
          st.candIdx++;
          renderPane2();
        }
      }
    }
    st.rafId = requestAnimationFrame(loop);
  }

  // Event listeners
  pills.forEach((p) => {
    p.addEventListener("click", () => selectStep(Number(p.dataset.ctStep)));
  });
  blocks.forEach((b) => {
    b.addEventListener("click", () => selectStep(Number(b.dataset.ctBlock)));
  });
  playBtn.addEventListener("click", () => {
    st.playing = !st.playing;
    playBtn.classList.toggle("active", st.playing);
    playBtn.textContent = st.playing ? "❚❚ Pause" : "▶ Play";
  });
  nextBtn.addEventListener("click", () => selectStep(st.stepIdx + 1));

  container.querySelectorAll("[data-prim]").forEach((btn) => {
    btn.addEventListener("click", () => {
      st.primMode = btn.dataset.prim;
      container.querySelectorAll("[data-prim]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      renderPane3();
    });
  });

  if (codeBody) {
    codeBody.addEventListener("scroll", () => requestAnimationFrame(updateBrace), { passive: true });
  }
  window.addEventListener("resize", () => requestAnimationFrame(updateBrace));

  return {
    setModel(loadedModel) {
      st.model = loadedModel;
      st.houseRes = synthesizeFullInt(loadedModel, loadedModel.presets[2].grid, true);
      if (st.visible) renderActivePane();
    },
    setVisible(vis) {
      st.visible = Boolean(vis);
      if (st.visible) {
        renderActivePane();
        requestAnimationFrame(updateBrace);
        if (!st.rafId) {
          st.lastTs = 0;
          st.rafId = requestAnimationFrame(loop);
        }
      }
    },
  };
}
