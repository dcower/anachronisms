/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX AI ARC.
 *
 * Shows verbatim excerpts from rom/src/gsu_arc.asm paired via a glowing dynamic
 * SVG curly brace & connector with live hardware-accurate visualizations:
 *   01. 352-Dim Zero-Division Features       — Blocks 2 & 3 (L359–399, L564–569)
 *   02. 1.58-Bit Ternary MatVec + FMULT; ROL — Block 6 (L887–903, L940–958)
 *   03. REPL Early-Stop & Top-8 LFSR Search  — Blocks 4 & 8 (L677–683, L718–733, L1182–1187)
 *   04. 28-Op Grid-DSL VM & Color LUTs       — Blocks 9, 10 & 12 (L1250–1253, L1381–1385, L1688–1714)
 */

import {
  OP_NAMES,
  OP_HALT,
  ARC_PALETTE,
  applyOp,
  extractFeatures,
} from "./arc_engine.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "xor", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcs", "bcc",
  "bra", "hib", "lob", "swap", "move", "moves", "ibt", "iwt", "romb", "ramb",
  "getb", "getbh", "getbs", "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp",
  "or", "and", "lsr", "asr", "rol", "not", "sex", "color", "plot", "rpix",
  "loop", "jmp", "nop", "cache", "cmode", "stop", "macro", "endmacro",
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
    /(^\s*(?:\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+)|(%[A-Za-z0-9_]+\([^)]*\))|(#!?\$?[0-9A-Fa-f-]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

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

// Verbatim excerpts verified directly against snes-ai-arc/rom/src/gsu_arc.asm
const STEPS = [
  {
    id: "features",
    num: "01",
    shortTitle: "352-Dim Features",
    title: "Zero-Division Spatial & Relational Feature Extractor",
    blockTag: "Blocks 2 & 3 · $01:8400 / $01:8600",
    lineRange: "L359–399, L564–569",
    summary:
      "Every (cur, out) grid pair expands into 352 signed bytes in Cart SRAM $70:0400: 144+144 one-hots, a 4×4 color confusion table, bounding boxes, row/column densities, and LR/TB symmetry—pure integer adds with zero division and guaranteed int16 headroom.",
    lines: [
      [359, "    to r5 : ldb (r1)         ; r5 = a = cur[i] (0..3)"],
      [360, "    to r6 : ldb (r2)         ; r6 = b = out[i] (0..3)"],
      [363, "    from r3 : add r5"],
      [365, "    ibt r0, #64"],
      [366, "    stb (r7)"],
      [null, "···"],
      [391, "    from r5 : add r5"],
      [392, "    add r0                   ; a*4"],
      [393, "    add r6                   ; a*4 + b"],
      [394, "    iwt r7, #(!FEAT_BUF+300)"],
      [397, "    ldb (r7)"],
      [398, "    add #3"],
      [399, "    stb (r7)"],
      [null, "···"],
      [564, "    to r4 : ldb (r2)"],
      [565, "    ldb (r3)"],
      [566, "    cmp r4"],
      [567, "    bne .lr_ne"],
      [569, "    with r8 : add #6"],
    ],
  },
  {
    id: "ternary",
    num: "02",
    shortTitle: "1.58-Bit MatVec",
    title: "Zero-Skip Ternary Unpacking & FMULT; ROL Scaling",
    blockTag: "Block 6 · $01:8C00",
    lineRange: "L887–903, L940–958",
    summary:
      "Weights pack 4 ternary trits per byte in linear ROM Bank $41. When a trit is 00, %trit_fast skips the SRAM load completely; 01 adds vec[k] and 10 subtracts it. At row end, hardware FMULT; ROL scales the int16 dot product by mult_q15 in 5 cycles.",
    lines: [
      [887, "macro trit_fast()"],
      [888, "    lsr                      ; CY = b0"],
      [889, "    bcs ?b0_1"],
      [890, "    lsr                      ; delay slot: CY = b1"],
      [891, "    bcc ?done                ; 00 -> 0 (skip!)"],
      [893, "    to r2 : ldb (r7)"],
      [894, "    with r2 : sex"],
      [895, "    with r4 : sub r2         ; 10 -> -1"],
      [898, "?b0_1:"],
      [899, "    bcs ?done                ; 11 -> 0 (skip!)"],
      [901, "    to r2 : ldb (r7)"],
      [902, "    with r2 : sex"],
      [903, "    with r4 : add r2         ; 01 -> +1"],
      [null, "···"],
      [940, ".byte_lp:"],
      [941, "    getb"],
      [942, "    inc r14"],
      [943, "    %trit_fast()"],
      [956, "    from r4 : fmult"],
      [957, "    rol"],
      [958, "    add r1"],
    ],
  },
  {
    id: "repl",
    num: "03",
    shortTitle: "REPL + LFSR Search",
    title: "Execution-Guided Re-Encoding & Top-8 Galois LFSR",
    blockTag: "Blocks 4 & 8 · $01:8800 / $01:9000",
    lineRange: "L677–683, L718–733, L1182–1187",
    summary:
      "After each instruction, GsuTryOne applies the op to CUR1 and CUR2 in Cart SRAM, checks for an immediate 72/72 early stop, and otherwise re-encodes the updated grids. Tries #2–12 sample Top-8 EXP_LUT weights with a 16-bit Galois LFSR (0xB400) + UMULT; HIB.",
    lines: [
      [677, "    moves r0, r0"],
      [678, "    beq .use_ctx0"],
      [680, "    iwt r0, #!CUR1_GRID : sms (!V_E1_CUR), r0"],
      [681, "    iwt r0, #!CUR2_GRID : sms (!V_E2_CUR), r0"],
      [683, "    %gsu_call(GsuEncodePair)"],
      [null, "···"],
      [718, "    iwt r0, #!CUR1_GRID : sms (!V_SRC_GRID), r0"],
      [719, "    %gsu_call(GsuApplyOpInPlace)"],
      [729, "    %gsu_call(GsuMatchGrid)"],
      [731, "    ibt r1, #36"],
      [732, "    cmp r1"],
      [733, "    bne .next_step"],
      [null, "···"],
      [1182, "    lms r0, (!V_RNG)"],
      [1183, "    lsr : bcc .nopoly : nop"],
      [1184, "    iwt r1, #$B400 : xor r1"],
      [1187, "    lob : move r6, r5 : umult r6 : hib"],
    ],
  },
  {
    id: "vm",
    num: "04",
    shortTitle: "28-Op Grid VM",
    title: "Double-Buffered Grid-DSL VM & Packed Color LUTs",
    blockTag: "Blocks 9, 10 & 12 · $01:9200..$01:9800",
    lineRange: "L1250–1253, L1381–1385, L1688–1714",
    summary:
      "All 27 grid transforms read V_SRC_GRID and write TMP_GRID ($70:0208) before copying back, preventing read/write aliasing. Gravity compacts non-zero cells in-column, and all nine color remaps unpack from a single 8-bit 4×2-bit immediate like $00D8 -> [0,2,1,3].",
    lines: [
      [1250, "    ibt r1, #6  : cmp r1 : blt .do_geom : nop      ; 0..5 -> geom"],
      [1251, "    ibt r1, #10 : cmp r1 : blt .go_grav : nop      ; 6..9 -> Block 10"],
      [1252, "    ibt r1, #12 : cmp r1 : blt .go_shift : nop     ; 10..11 -> shift"],
      [1253, "    ibt r1, #15 : cmp r1 : blt .go_topo1 : nop     ; 12..14 -> Block 11"],
      [null, "···"],
      [1381, ".gd_y:"],
      [1382, "    ldb (r1)"],
      [1383, "    moves r0, r0 : beq .gd_z : nop"],
      [1384, "    stb (r2)"],
      [1385, "    with r2 : sub #6"],
      [null, "···"],
      [1688, "    ibt r1, #18 : sub r1     ; idx = 0..8"],
      [1689, "    moves r0, r0 : bne .c1 : nop : iwt r4, #$00D8 : bra .c_unp : nop ; 18 SWAP_1_2 [0,2,1,3]"],
      [1702, ".cu_lp:"],
      [1703, "    from r4 : and #3 : stb (r1)"],
      [1704, "    with r4 : lsr : with r4 : lsr"],
      [1712, ".cl_lp:"],
      [1713, "    ldb (r1) : add r3 : ldb (r0)"],
      [1714, "    stb (r2) : inc r1"],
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

function drawTinyGrid(ctx, grid, x0, y0, cell, gap = 1) {
  for (let y = 0; y < 6; y++) {
    for (let x = 0; x < 6; x++) {
      const v = grid[y * 6 + x];
      const pal = ARC_PALETTE[v] || ARC_PALETTE[0];
      const px = x0 + x * (cell + gap);
      const py = y0 + y * (cell + gap);
      ctx.fillStyle = pal.hex;
      ctx.fillRect(px, py, cell, cell);
      if (v > 0) {
        ctx.fillStyle = pal.hi;
        ctx.fillRect(px, py, cell, 2);
      }
    }
  }
}

export function createArcCodeTour(container) {
  if (!container) {
    return { setVisible() {}, setModel() {} };
  }

  const st = {
    visible: false,
    model: null,
    stepIdx: 0,
    playing: true,
    tritByteIdx: 0,
    replCursor: 0,
    vmOpIdx: 0,
    accumMs: 0,
    lastTs: 0,
    rafId: 0,
    sampleResult: null,
  };

  const VM_DEMO_OPS = [6, 18, 15, 0, 14]; // GRAV_D, SWAP_1_2, OUTLINE, ROT90, FILL_BBOX

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_arc.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 · 21.47 MHz · 13 I-Cache Blocks</span>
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
          <button type="button" class="ct-btn" id="arc-ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="arc-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="arc-ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="arc-ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_arc.asm</span>
            <span class="ct-editor-range" id="arc-ct-range">L359–399</span>
          </div>
          <div class="ct-code-body" id="arc-ct-code">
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
                    .join("\n")}</pre>
                </div>
              </div>`
            ).join("")}
          </div>
        </div>

        <div class="ct-bridge" id="arc-ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="arc-ct-svg" viewBox="0 0 56 560" preserveAspectRatio="none">
            <path class="ct-brace-stroke" id="arc-ct-brace" d="" />
            <path class="ct-conn-stroke" id="arc-ct-conn" d="" />
            <path class="ct-conn-pulse" id="arc-ct-pulse" d="" />
            <circle class="ct-conn-dot" id="arc-ct-dot" cx="50" cy="120" r="4" />
          </svg>
        </div>

        <div class="ct-mobile-link" id="arc-ct-mobile-link">
          <span class="ct-mobile-pill" id="arc-ct-mobile-tag">L359–399 → 352-Dim Features</span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="arc-ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="arc-ct-vis-step">01 / 04</span>
              <span class="ct-vis-tag" id="arc-ct-vis-tag">Blocks 2 & 3</span>
            </div>
            <h4 class="ct-vis-title" id="arc-ct-vis-title"></h4>
            <p class="ct-vis-desc" id="arc-ct-vis-desc"></p>

            <!-- Pane 0: 352-Dim Feature Breakdown -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-wrap">
                <canvas id="arc-ct-c0" width="340" height="156" aria-label="4 by 4 color confusion matrix and feature map"></canvas>
              </div>
              <div class="ct-regs" id="arc-ct-regs-0"></div>
            </div>

            <!-- Pane 1: 1.58-Bit Ternary Byte Unpacker -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-trit-row" id="arc-ct-trits"></div>
              <div class="ct-act-row">
                <button type="button" class="ct-act-btn" id="arc-ct-next-byte">Next ROM Byte →</button>
                <span class="mono ct-inline-note" id="arc-ct-byte-info">W_enc1 byte #0</span>
              </div>
              <div class="ct-regs" id="arc-ct-regs-1"></div>
            </div>

            <!-- Pane 2: REPL + Top-8 LFSR Sampler -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-topk-list" id="arc-ct-topk"></div>
              <div class="ct-act-row">
                <button type="button" class="ct-act-btn" id="arc-ct-next-repl">Step REPL Try →</button>
                <span class="mono ct-inline-note" id="arc-ct-repl-info">Try #1 · Step 0</span>
              </div>
              <div class="ct-regs" id="arc-ct-regs-2"></div>
            </div>

            <!-- Pane 3: 28-Op Grid VM & Packed Color LUTs -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-canvas-wrap">
                <canvas id="arc-ct-c3" width="340" height="148" aria-label="Grid-DSL VM double-buffer transformation"></canvas>
              </div>
              <div class="ct-act-row">
                <button type="button" class="ct-act-btn" id="arc-ct-next-vm">Cycle Opcode →</button>
                <span class="mono ct-inline-note" id="arc-ct-vm-info">GRAV_D (op 6)</span>
              </div>
              <div class="ct-regs" id="arc-ct-regs-3"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    stage: container.querySelector("#arc-ct-stage"),
    codeBody: container.querySelector("#arc-ct-code"),
    range: container.querySelector("#arc-ct-range"),
    pills: container.querySelectorAll(".ct-pill"),
    blocks: container.querySelectorAll(".ct-block"),
    panes: container.querySelectorAll(".ct-pane"),
    btnPrev: container.querySelector("#arc-ct-prev"),
    btnPlay: container.querySelector("#arc-ct-play"),
    btnNext: container.querySelector("#arc-ct-next"),
    svg: container.querySelector("#arc-ct-svg"),
    brace: container.querySelector("#arc-ct-brace"),
    conn: container.querySelector("#arc-ct-conn"),
    pulse: container.querySelector("#arc-ct-pulse"),
    dot: container.querySelector("#arc-ct-dot"),
    mobileTag: container.querySelector("#arc-ct-mobile-tag"),
    visualCard: container.querySelector("#arc-ct-visual-card"),
    visStep: container.querySelector("#arc-ct-vis-step"),
    visTag: container.querySelector("#arc-ct-vis-tag"),
    visTitle: container.querySelector("#arc-ct-vis-title"),
    visDesc: container.querySelector("#arc-ct-vis-desc"),

    c0: container.querySelector("#arc-ct-c0"),
    regs0: container.querySelector("#arc-ct-regs-0"),

    trits: container.querySelector("#arc-ct-trits"),
    btnNextByte: container.querySelector("#arc-ct-next-byte"),
    byteInfo: container.querySelector("#arc-ct-byte-info"),
    regs1: container.querySelector("#arc-ct-regs-1"),

    topk: container.querySelector("#arc-ct-topk"),
    btnNextRepl: container.querySelector("#arc-ct-next-repl"),
    replInfo: container.querySelector("#arc-ct-repl-info"),
    regs2: container.querySelector("#arc-ct-regs-2"),

    c3: container.querySelector("#arc-ct-c3"),
    btnNextVm: container.querySelector("#arc-ct-next-vm"),
    vmInfo: container.querySelector("#arc-ct-vm-info"),
    regs3: container.querySelector("#arc-ct-regs-3"),
  };

  function updateBridge() {
    if (!dom.stage || !dom.svg || !dom.visualCard) return;
    const stageRect = dom.stage.getBoundingClientRect();
    const activeBlk = dom.blocks[st.stepIdx];
    const visRect = dom.visualCard.getBoundingClientRect();
    if (!activeBlk || stageRect.height < 10) return;

    const H = Math.max(200, Math.round(stageRect.height));
    dom.svg.setAttribute("viewBox", `0 0 56 ${H}`);

    const blkRect = activeBlk.getBoundingClientRect();
    const yTop = Math.max(12, Math.min(H - 40, blkRect.top - stageRect.top + 8));
    const yBot = Math.max(yTop + 26, Math.min(H - 12, blkRect.bottom - stageRect.top - 8));
    const yMid = (yTop + yBot) * 0.5;
    const visMid = Math.max(36, Math.min(H - 36, visRect.top - stageRect.top + Math.min(110, visRect.height * 0.35)));

    const r = Math.min(9, (yBot - yTop) * 0.25);
    const bracePath = `M 2 ${yTop} Q 14 ${yTop} 14 ${yTop + r} L 14 ${yMid - r} Q 14 ${yMid} 24 ${yMid} Q 14 ${yMid} 14 ${yMid + r} L 14 ${yBot - r} Q 14 ${yBot} 2 ${yBot}`;
    const connPath = `M 24 ${yMid} C 38 ${yMid}, 38 ${visMid}, 50 ${visMid}`;

    dom.brace.setAttribute("d", bracePath);
    dom.conn.setAttribute("d", connPath);
    dom.pulse.setAttribute("d", connPath);
    dom.dot.setAttribute("cx", "50");
    dom.dot.setAttribute("cy", String(visMid));
  }

  function renderStep0() {
    if (!st.model) return;
    const p = st.model.puzzles[0];
    const feat = extractFeatures(p.ex1In, p.ex1Out);
    const ctx = dom.c0.getContext("2d");
    const W = dom.c0.width;
    const H = dom.c0.height;
    ctx.fillStyle = "#080d1a";
    ctx.fillRect(0, 0, W, H);

    // Draw EX1 IN and EX1 OUT + 4x4 Color Confusion matrix
    ctx.fillStyle = "#889ec0";
    ctx.font = "bold 9px ui-monospace, monospace";
    ctx.fillText("EX1 IN", 12, 16);
    drawTinyGrid(ctx, p.ex1In, 12, 22, 12, 1);

    ctx.fillStyle = "#889ec0";
    ctx.fillText("EX1 OUT", 104, 16);
    drawTinyGrid(ctx, p.ex1Out, 104, 22, 12, 1);

    // 4x4 confusion C[a][b] at FEAT_BUF+300
    const mx = 202;
    const my = 22;
    ctx.fillStyle = "#f8cc28";
    ctx.fillText("4×4 CONFUSION (300..315)", mx, 16);
    for (let a = 0; a < 4; a++) {
      for (let b = 0; b < 4; b++) {
        const val = feat[300 + a * 4 + b];
        const cell = 24;
        const cx = mx + b * (cell + 3);
        const cy = my + a * (cell + 3);
        const alpha = Math.min(1, val / 60);
        ctx.fillStyle = val > 0 ? `rgba(40, 220, 255, ${(0.18 + 0.72 * alpha).toFixed(2)})` : "#121a2d";
        ctx.fillRect(cx, cy, cell, cell);
        ctx.strokeStyle = "rgba(255,255,255,0.1)";
        ctx.strokeRect(cx + 0.5, cy + 0.5, cell - 1, cell - 1);
        ctx.fillStyle = val > 0 ? "#ffffff" : "#4b5a78";
        ctx.font = "bold 9.5px ui-monospace, monospace";
        ctx.textAlign = "center";
        ctx.fillText(String(val / 3), cx + cell / 2, cy + 15);
      }
    }
    ctx.textAlign = "left";

    // Summary footer
    ctx.fillStyle = "#34d399";
    ctx.font = "9px ui-monospace, monospace";
    ctx.fillText(`same_all=${feat[348] / 3}/36  lr_sym=${feat[350] / 6}/18  tb_sym=${feat[351] / 6}/18`, 12, H - 10);

    dom.regs0.innerHTML = regCells([
      ["FEAT_BUF", "$70:0400 (352 B)", "cyan"],
      ["One-Hots", "0..287 (*64)", ""],
      ["Confusion", "300..315 (*3)", "gold"],
      ["L1 Bound", "≤ 9,260 < 32,767", "emerald"],
    ]);
  }

  function renderStep1() {
    if (!st.model) return;
    const blk = st.model.wEnc1;
    const byteIdx = st.tritByteIdx % blk.packed.length;
    const byteVal = blk.packed[byteIdx];
    const row = Math.floor(byteIdx / (blk.k / 4));
    const colBase = (byteIdx % (blk.k / 4)) * 4;
    const mult = blk.multQ15;

    const p = st.model.puzzles[0];
    const feat = extractFeatures(p.ex1In, p.ex1Out);

    const trits = [];
    let partial = 0;
    for (let j = 0; j < 4; j++) {
      const bits = (byteVal >> (j * 2)) & 3;
      const w = bits === 1 ? 1 : bits === 2 ? -1 : 0;
      const x = feat[colBase + j] || 0;
      partial += w * x;
      trits.push({ j, bits: bits.toString(2).padStart(2, "0"), w, x });
    }

    dom.trits.innerHTML = trits
      .map(
        (t) => `
      <div class="ct-trit-cell ${t.w > 0 ? "is-pos" : t.w < 0 ? "is-neg" : "is-zero"}">
        <span class="ct-trit-bits">${t.bits}</span>
        <strong class="ct-trit-w">${t.w > 0 ? "+1" : t.w < 0 ? "−1" : "0 (skip)"}</strong>
        <span class="ct-trit-op">${t.w === 0 ? "no SRAM read" : `r4 ${t.w > 0 ? "+" : "−"}= ${t.x}`}</span>
      </div>`
      )
      .join("");

    dom.byteInfo.textContent = `W_enc1 row ${row} · byte 0x${byteVal.toString(16).toUpperCase().padStart(2, "0")}`;

    dom.regs1.innerHTML = regCells([
      ["R14 · ROM", `$41:$${(0x0400 + byteIdx).toString(16).toUpperCase()}`, "cyan"],
      ["R4 · Delta", String(partial), "gold"],
      ["R6 · Q15", `${mult} (${(mult / 32768).toFixed(3)})`, "emerald"],
      ["Scale Op", "FMULT; ROL", "indigo"],
    ]);
  }

  function renderStep2() {
    if (!st.model || !st.sampleResult) return;
    const allSteps = [];
    st.sampleResult.traces.forEach((tr) => {
      tr.steps.forEach((s) => {
        allSteps.push({ tr, s });
      });
    });
    if (allSteps.length === 0) return;

    const item = allSteps[st.replCursor % allSteps.length];
    const { tr, s } = item;
    const isGreedy = tr.tryIdx === 0;

    dom.topk.innerHTML = s.topK
      .slice(0, 6)
      .map((k) => {
        const picked = k.op === s.tok;
        return `
        <div class="ct-topk-row${picked ? " is-picked" : ""}">
          <span class="ct-topk-name">${k.name}</span>
          <div class="ct-topk-track">
            <div class="ct-topk-fill" style="width:${Math.max(4, Math.round(k.prob * 100))}%"></div>
          </div>
          <span class="ct-topk-val">${k.weight} (${Math.round(k.prob * 100)}%)</span>
        </div>`;
      })
      .join("");

    dom.replInfo.textContent = `Try #${tr.tryIdx + 1} (${isGreedy ? "Greedy" : "Top-8 LFSR"}) · Step ${s.step}`;

    dom.regs2.innerHTML = regCells([
      ["Picked Op", s.name, "gold"],
      ["LFSR ($B400)", `0x${s.rngAfter.toString(16).toUpperCase().padStart(4, "0")}`, "cyan"],
      ["Thresh / Sum", isGreedy ? "argmax" : `${s.thresh} / ${s.sumW}`, "indigo"],
      ["Early Stop", s.earlyStop ? "72/72 HALT!" : `${s.ex1Score ?? tr.ex1Score}+${s.ex2Score ?? tr.ex2Score}/72`, s.earlyStop ? "emerald" : ""],
    ]);
  }

  function renderStep3() {
    if (!st.model) return;
    const opId = VM_DEMO_OPS[st.vmOpIdx % VM_DEMO_OPS.length];
    const p = st.model.puzzles[0];
    const src = p.ex1In;
    const dst = applyOp(opId, src);

    const ctx = dom.c3.getContext("2d");
    const W = dom.c3.width;
    const H = dom.c3.height;
    ctx.fillStyle = "#080d1a";
    ctx.fillRect(0, 0, W, H);

    ctx.fillStyle = "#889ec0";
    ctx.font = "bold 9px ui-monospace, monospace";
    ctx.fillText("V_SRC_GRID ($70:01C0)", 14, 18);
    drawTinyGrid(ctx, src, 14, 24, 16, 2);

    ctx.fillStyle = "#28dcff";
    ctx.font = "bold 18px ui-monospace, monospace";
    ctx.textAlign = "center";
    ctx.fillText("→", W / 2, 82);
    ctx.font = "bold 9px ui-monospace, monospace";
    ctx.fillStyle = "#f8cc28";
    ctx.fillText(OP_NAMES[opId], W / 2, 62);
    ctx.textAlign = "left";

    ctx.fillStyle = "#34d399";
    ctx.font = "bold 9px ui-monospace, monospace";
    ctx.fillText("TMP_GRID ($70:0208)", W - 122, 18);
    drawTinyGrid(ctx, dst, W - 122, 24, 16, 2);

    let changed = 0;
    for (let i = 0; i < 36; i++) if (src[i] !== dst[i]) changed++;

    dom.vmInfo.textContent = `Op ${opId}: ${OP_NAMES[opId]} (${changed} cells changed)`;
    const packedLut = opId === 18 ? "$00D8 → [0,2,1,3]" : "Double-buf copy";
    dom.regs3.innerHTML = regCells([
      ["V_OP_ID", `${opId} (${OP_NAMES[opId]})`, "gold"],
      ["Double-Buf", "SRC → TMP → SRC", "cyan"],
      ["Changed", `${changed} / 36 cells`, "emerald"],
      ["Detail", packedLut, "indigo"],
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

    if (st.playing && st.model) {
      st.accumMs += dt;
      if (st.stepIdx === 1 && st.accumMs >= 900) {
        st.accumMs = 0;
        st.tritByteIdx = (st.tritByteIdx + 7) % st.model.wEnc1.packed.length;
        renderStep1();
      } else if (st.stepIdx === 2 && st.accumMs >= 1300) {
        st.accumMs = 0;
        st.replCursor += 1;
        renderStep2();
      } else if (st.stepIdx === 3 && st.accumMs >= 1400) {
        st.accumMs = 0;
        st.vmOpIdx += 1;
        renderStep3();
      }
    }

    st.rafId = requestAnimationFrame(tick);
  }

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

  dom.btnNextByte.addEventListener("click", () => {
    setPlaying(false);
    st.tritByteIdx += 1;
    renderStep1();
  });
  dom.btnNextRepl.addEventListener("click", () => {
    setPlaying(false);
    st.replCursor += 1;
    renderStep2();
  });
  dom.btnNextVm.addEventListener("click", () => {
    setPlaying(false);
    st.vmOpIdx += 1;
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
      if (model && model.puzzles[0]) {
        st.sampleResult = model.solvePuzzle(model.puzzles[0], model.puzzles[0].seedU16);
      }
      renderActiveVisual();
    },
  };
}
