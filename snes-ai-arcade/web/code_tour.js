/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX AI Arcade.
 *
 * Displays verbatim excerpts from `rom/src/gsu_arcade.asm` (SuperFX GSU-2 Engine A)
 * and `rom/src/game_engine.asm` (65C816 Engine B) with exact line numbers, linked
 * via a glowing SVG curly brace to live interactive hardware visualizations:
 *   01. 1.58-Bit Ternary MatVec        — gsu_arcade.asm   L297–315, L350–370
 *   02. MinGRU Gate & Top-8 Sampler    — gsu_arcade.asm   L452–483, L641–656
 *   03. Linear Bytecode Compiler       — game_engine.asm  L199–253, L278–314
 *   04. 60 FPS Octant Aim & Hitboxes   — game_engine.asm  L575–590, L1375–1388
 */

import {
  OP_NAMES,
  BG_LABELS,
  PAL_LABELS,
  CTRL_LABELS,
  ACT_LABELS,
  GOAL_LABELS,
  ENT_SPR_NAMES,
  octantVel,
} from "./arcade_engine.js";

const ASM_OPCODES = new Set([
  // SuperFX GSU-2
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "xor", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcs", "bcc",
  "bra", "hib", "lob", "swap", "move", "moves", "ibt", "iwt", "romb", "ramb",
  "getb", "getbh", "getbs", "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp",
  "or", "and", "lsr", "asr", "rol", "not", "sex", "loop", "jmp", "nop", "cache", "stop",
  // 65C816
  "lda", "ldx", "ldy", "sta", "stx", "sty", "stz", "adc", "sbc", "ora", "eor",
  "bit", "asl", "ror", "sec", "clc", "inx", "dex", "iny", "dey", "tax", "tay",
  "txa", "tya", "pha", "pla", "phx", "plx", "jsr", "rts", "rep", "sep", "brl", "cpx", "cpy", "xba",
]);

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightAsmLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*|\?[A-Za-z0-9_]+):)|(\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+)|(%[A-Za-z0-9_]+\([^)]*\))|(#!?\$?[0-9A-Fa-f-]+|![A-Za-z0-9_]+|\$[0-9A-Fa-f]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[2]) out += `<span class="tok-lbl">${escHtml(tok)}</span>`;
    else if (m[3]) out += `<span class="tok-op">${escHtml(tok)}</span>`;
    else if (m[4]) out += `<span class="tok-imm">${escHtml(tok)}</span>`;
    else if (m[5]) out += `<span class="tok-reg">${escHtml(tok)}</span>`;
    else if (m[6] && ASM_OPCODES.has(tok.toLowerCase())) out += `<span class="tok-op">${escHtml(tok)}</span>`;
    else out += escHtml(tok);
    last = m.index + tok.length;
  }
  if (last < codePart.length) out += escHtml(codePart.slice(last));
  if (commentPart) out += `<span class="tok-cmt">${escHtml(commentPart)}</span>`;
  return out;
}

const STEPS = [
  {
    id: "matvec",
    num: "01",
    shortTitle: "Ternary MatVec",
    file: "rom/src/gsu_arcade.asm",
    title: "4-Trit/Byte Zero-Skip MatVec & FMULT; ROL Scaling",
    blockTag: "GSU-2 Block 2 · $01:8400 · 276 B",
    lineRange: "L297–315, L350–370",
    summary:
      "Every ROM weight byte packs 4 ternary weights {-1, 0, +1} LSB-first. Zero trits branch past Cart SRAM reads in 8 cycles, non-zero trits accumulate directly into r4, and one hardware FMULT; ROL rescales the entire 96-element dot product.",
    lines: [
      [297, "macro trit_fast()"],
      [298, "    lsr                      ; CY = b0"],
      [299, "    bcs ?b0_1"],
      [300, "    lsr                      ; delay slot: CY = b1"],
      [301, "    bcc ?done                ; 00 -> skip (8 cycles, 0 SRAM reads!)"],
      [303, "    to r2 : ldb (r7)"],
      [304, "    with r2 : sex"],
      [305, "    with r4 : sub r2"],
      [306, "    bra ?done"],
      [308, "?b0_1:"],
      [309, "    bcs ?done                ; 11 -> skip"],
      [311, "    to r2 : ldb (r7)"],
      [312, "    with r2 : sex"],
      [313, "    with r4 : add r2"],
      [314, "?done:"],
      [315, "    inc r7"],
      [null, "···"],
      [350, ".byte_lp:"],
      [351, "    getb"],
      [352, "    inc r14"],
      [353, "    %trit_fast()"],
      [354, "    %trit_fast()"],
      [355, "    %trit_fast()"],
      [356, "    %trit_fast()"],
      [357, "    loop"],
      [null, "···"],
      [368, "    from r4 : fmult"],
      [369, "    rol"],
      [370, "    add r1                   ; val + bias_i8[m]"],
    ],
  },
  {
    id: "mingru",
    num: "02",
    shortTitle: "MinGRU & Top-8",
    file: "rom/src/gsu_arcade.asm",
    title: "LUT MinGRU Update & Division-Free Galois LFSR Sampler",
    blockTag: "GSU-2 Blocks 3 & 4 · $01:8600 / $01:8800",
    lineRange: "L452–483, L641–656",
    summary:
      "Page-aligned SIGMOID and TANH tables drive the recurrent state blend using two single-cycle UMULTs and a high-byte shift (HIB). Top-8 sampling turns a 16-bit Galois LFSR step into a weighted opcode pick with zero division.",
    lines: [
      [452, ".mg_lp:"],
      [454, "    ldb (r7)"],
      [455, "    sex"],
      [456, "    add r10"],
      [457, "    iwt r1, #!OFF_SIGMOID"],
      [458, "    to r14 : add r1"],
      [459, "    to r2 : getb             ; r2 = z_u8 (0..255)"],
      [null, "···"],
      [472, "    to r6 : add r10          ; r6 = h_i + 128 (1..255)"],
      [473, "    from r11 : sub r2        ; r0 = 255 - z_u8 (0..255)"],
      [474, "    umult r6                 ; r0 = term1 (uint16)"],
      [475, "    move r4, r0"],
      [478, "    from r3 : to r6 : add r10 ; r6 = ht_i8 + 128 (1..255)"],
      [479, "    from r2 : umult r6       ; r0 = term2 (uint16)"],
      [480, "    add r4"],
      [481, "    add r10                  ; num = term1 + term2 + 128 (<= 65153)"],
      [482, "    hib                      ; num >> 8 (unsigned 0..254)"],
      [483, "    sub r10                  ; (num >> 8) - 128 (-128..126)"],
      [null, "···"],
      [642, "    lms r0, (!V_RNG)"],
      [643, "    lsr"],
      [644, "    bcc .no_poly"],
      [646, "    iwt r1, #$B400"],
      [647, "    xor r1"],
      [null, "···"],
      [652, "    lob"],
      [653, "    move r6, r5"],
      [654, "    umult r6"],
      [655, "    hib"],
      [656, "    move r4, r0              ; r4 = thresh"],
    ],
  },
  {
    id: "compiler",
    num: "03",
    shortTitle: "Rule Compiler",
    file: "rom/src/game_engine.asm",
    title: "Single-Pass 65C816 Bytecode Compiler & Entity Clauses",
    blockTag: "65C816 Bank $00 · CompileGame",
    lineRange: "L199–253, L278–314",
    summary:
      "Once the SuperFX writes HALT into Cart SRAM at $70:0100, the 65C816 scans the 24–40 byte program once, dispatching opcodes into WRAM GameConfig slots. ENT_A and ENT_B switch index register Y and reset per-entity triggers so every rule comes strictly from explicit ON_* bytes.",
    lines: [
      [199, ".cg_lp:"],
      [200, "    cpx !TEL_PROGLEN"],
      [201, "    bcc .cg_has"],
      [202, "    jmp .cg_done"],
      [203, ".cg_has:"],
      [204, "    lda $700100,x"],
      [205, "    and.w #$00FF"],
      [206, "    cmp.w #78                  ; HALT?"],
      [207, "    bne .cg_not_halt"],
      [208, "    jmp .cg_done"],
      [null, "···"],
      [242, "    ; 35: ENT_A"],
      [243, "    bne .cg_36"],
      [244, "    ldy.w #$0000"],
      [245, "    lda.w #$0001 : sta !EC_ENABLED,y"],
      [246, "    lda.w #$0000"],
      [247, "    sta !EC_ON_SHOT,y : sta !EC_ON_TOUCH,y : sta !EC_ON_MISS,y"],
      [250, "    ; 36: ENT_B"],
      [251, "    cmp.w #36 : bne .cg_37"],
      [252, "    ldy.w #!EC_STRIDE"],
      [253, "    lda.w #$0001 : sta !EC_ENABLED,y"],
      [null, "···"],
      [278, "    cmp.w #64 : bne .cg_65"],
      [279, "    lda.w #$0001 : sta !EC_ON_SHOT,y : jmp .cg_next"],
      [284, "    cmp.w #66 : bne .cg_67"],
      [285, "    lda.w #$0001 : sta !EC_ON_TOUCH,y : jmp .cg_next"],
      [null, "···"],
      [310, ".cg_done:"],
      [311, "    lda !EC_ENABLED"],
      [312, "    bne .cg_ok"],
      [313, "    lda.w #$0001"],
      [314, "    sta !EC_ENABLED"],
    ],
  },
  {
    id: "physics",
    num: "04",
    shortTitle: "60 FPS Runtime",
    file: "rom/src/game_engine.asm",
    title: "Zero-Divide Octant Aiming & Live Rule-Hit Triggers",
    blockTag: "65C816 Bank $00 · OctantVel & GameTick",
    lineRange: "L575–590, L1375–1388",
    summary:
      "Every aimed bullet and chasing drone resolves 8-way velocity vectors using only shifts and compares (|dx| > 2|dy|). Collision passes use unsigned wrap-around range checks (bx - ex + 6 <= 20) and call RecordRuleHit so the RPG inspector flashes the exact opcode that fired.",
    lines: [
      [575, ".ov_nz:"],
      [576, "    ; if adx > (ady << 1) -> horizontal cardinal"],
      [577, "    lda !G_SCR1 : asl a"],
      [578, "    cmp !G_SCR0              ; (ady<<1) - adx: C=0 means (ady<<1) < adx!"],
      [579, "    bcs .ov_chk_y"],
      [580, "    stz !G_OCT_VY"],
      [581, "    lda !G_OCT_DX : bmi .ov_nx"],
      [582, "    lda !G_OCT_CARD : sta !G_OCT_VX : rts"],
      [null, "···"],
      [586, ".ov_chk_y:"],
      [587, "    ; if ady > (adx << 1) -> vertical cardinal"],
      [588, "    lda !G_SCR0 : asl a"],
      [589, "    cmp !G_SCR1              ; (adx<<1) < ady?"],
      [590, "    bcs .ov_diag"],
      [null, "···"],
      [1375, "    ; Check (bx - ex + 6) <=u 20 and (by - ey + 6) <=u 20"],
      [1376, "    lda !ENT_X,x : xba : and.w #$00FF : sta !G_SCR3"],
      [1377, "    lda !G_SCR0 : sec : sbc !G_SCR3 : clc : adc.w #6 : cmp.w #21 : bcc + : jmp .gt_8a_enx : +"],
      [1378, "    lda !ENT_Y,x : xba : and.w #$00FF : sta !G_SCR4"],
      [1379, "    lda !G_SCR1 : sec : sbc !G_SCR4 : clc : adc.w #6 : cmp.w #21 : bcc + : jmp .gt_8a_enx : +"],
      [1384, "    ; ON_SHOT_KILL (64)"],
      [1385, "    ldy !G_SCR2 : lda.w #$0000 : sta !PBUL_ACTIVE,y"],
      [1386, "    stz !ENT_ACTIVE,x"],
      [1387, "    inc !G_SCORE"],
      [1388, "    lda.w #64 : jsr RecordRuleHit"],
    ],
  },
];

export function createArcadeCodeTour() {
  const root = document.getElementById("code-tour-root");
  if (!root) return { setModel() {}, setActiveGame() {}, setVisible() {} };

  root.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge" id="ct-file-badge">rom/src/gsu_arcade.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 (21.47 MHz) + 65C816 (3.58 MHz)</span>
        </div>
        <div class="ct-step-pills" id="ct-step-pills" role="tablist" aria-label="Assembly walkthrough steps">
          ${STEPS.map(
            (s, i) => `
              <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}" role="tab" aria-selected="${i === 0 ? "true" : "false"}">
                <span class="ct-pill-num">${s.num}</span>
                <span>${s.shortTitle}</span>
              </button>
            `,
          ).join("")}
        </div>
        <div class="ct-controls">
          <button type="button" class="ct-btn" id="ct-prev">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play" id="ct-play" aria-pressed="false">▶ Auto</button>
          <button type="button" class="ct-btn" id="ct-next">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file" id="ct-editor-file">rom/src/gsu_arcade.asm</span>
            <span class="ct-editor-range" id="ct-editor-range">L297–315, L350–370</span>
          </div>
          <div class="ct-code-body" id="ct-code-body">
            ${STEPS.map(
              (s, i) => `
                <section class="ct-block${i === 0 ? " is-active" : ""}" data-ct-block="${i}">
                  <div class="ct-block-banner">
                    <span class="ct-block-num">${s.num}</span>
                    <span class="ct-block-name">${s.shortTitle}</span>
                    <span class="ct-block-tag">${s.file} · ${s.lineRange}</span>
                  </div>
                  <div class="ct-code-scroll">
                    <pre class="ct-pre">${s.lines
                      .map(([ln, text]) =>
                        ln === null
                          ? `<span class="ct-line ct-ellipsis"><span class="ct-ln"></span><span class="ct-src">   ···</span></span>`
                          : `<span class="ct-line"><span class="ct-ln">${ln}</span><span class="ct-src">${highlightAsmLine(text)}</span></span>`,
                      )
                      .join("\n")}</pre>
                  </div>
                </section>
              `,
            ).join("")}
          </div>
        </div>

        <div class="ct-bridge" id="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="ct-bridge-svg" viewBox="0 0 56 400" preserveAspectRatio="none">
            <defs>
              <linearGradient id="arcade-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="#f2c14e" />
                <stop offset="100%" stop-color="#20e8f8" />
              </linearGradient>
              <filter id="arcade-brace-glow" x="-40%" y="-40%" width="180%" height="180%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path class="ct-brace-stroke" id="ct-brace-path" fill="none" d="" />
            <path class="ct-conn-glow" id="ct-conn-glow" fill="none" d="" />
            <path class="ct-conn-stroke" id="ct-conn-path" fill="none" d="" />
            <path class="ct-conn-pulse" id="ct-conn-pulse" fill="none" d="" />
            <circle class="ct-conn-dot" id="ct-conn-dot" cx="50" cy="200" r="4" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span id="ct-mobile-lbl">Step 01 · Live Hardware View</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="ct-vis-step">STEP 01</span>
              <span class="ct-vis-tag" id="ct-vis-tag">GSU-2 Block 2 · $01:8400 · 276 B</span>
            </div>
            <h3 class="ct-vis-title" id="ct-vis-title"></h3>
            <p class="ct-vis-desc" id="ct-vis-desc"></p>

            <!-- Pane 0: Ternary 4-Trit/Byte MatVec Visualizer -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-box">
                <canvas id="ct-c-matvec" width="320" height="148" aria-label="4-trit per byte zero-skip ternary dot product visualizer"></canvas>
                <div class="ct-canvas-cap" id="ct-cap-matvec">Scanning 24 packed bytes (96 trits) from Bank $41…</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">Packed ROM</div><div class="ct-reg-v gold" id="ct-r-byte">0x00</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Zero Skips</div><div class="ct-reg-v emerald" id="ct-r-skip">0%</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">R4 Acc</div><div class="ct-reg-v cyan" id="ct-r-acc">0</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">FMULT;ROL</div><div class="ct-reg-v" id="ct-r-out">0</div></div>
              </div>
            </div>

            <!-- Pane 1: MinGRU Gate & LFSR Top-8 Visualizer -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-c-mingru" width="320" height="156" aria-label="MinGRU sigmoid and tanh LUT blend with LFSR Top-8 picker"></canvas>
                <div class="ct-canvas-cap" id="ct-cap-mingru">Live SIGMOID_LUT + TANH_LUT update &amp; Top-8 EXP_LUT draw</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">V_STEP</div><div class="ct-reg-v gold" id="ct-r-step">0</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">V_RNG</div><div class="ct-reg-v cyan" id="ct-r-rng">$0000</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">THRESH</div><div class="ct-reg-v" id="ct-r-thr">0 / 0</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">EMITTED</div><div class="ct-reg-v emerald" id="ct-r-tok">—</div></div>
              </div>
            </div>

            <!-- Pane 2: Linear Bytecode Compiler WRAM Inspector -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-c-comp" width="320" height="154" aria-label="65C816 linear bytecode compiler mapping PROG_BUF to WRAM registers"></canvas>
                <div class="ct-canvas-cap" id="ct-cap-comp">Compiling $70:0100.. PROG_BUF into $7E:1000 WRAM GameConfig</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">CFG_CTRL</div><div class="ct-reg-v cyan" id="ct-r-ctrl">—</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">CFG_ACT</div><div class="ct-reg-v gold" id="ct-r-act">—</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">CFG_GOAL</div><div class="ct-reg-v emerald" id="ct-r-goal">—</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">ENT_A / B</div><div class="ct-reg-v" id="ct-r-ents">—</div></div>
              </div>
            </div>

            <!-- Pane 3: Interactive Zero-Divide OctantVel Compass & Hitbox -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-c-oct" width="320" height="156" aria-label="Interactive 8-way OctantVel aim compass and unsigned hitbox check"></canvas>
                <div class="ct-canvas-cap" id="ct-cap-oct">Move or click inside the arena to test zero-divide OctantVel</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">dx, dy</div><div class="ct-reg-v" id="ct-r-dxy">0, 0</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Octant</div><div class="ct-reg-v gold" id="ct-r-oct">CARD</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Q8.8 vx</div><div class="ct-reg-v cyan" id="ct-r-vx">$0000</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Q8.8 vy</div><div class="ct-reg-v emerald" id="ct-r-vy">$0000</div></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const pills = Array.from(root.querySelectorAll("[data-ct-step]"));
  const blocks = Array.from(root.querySelectorAll("[data-ct-block]"));
  const panes = Array.from(root.querySelectorAll("[data-ct-pane]"));

  const fileBadge = root.querySelector("#ct-file-badge");
  const editorFile = root.querySelector("#ct-editor-file");
  const editorRange = root.querySelector("#ct-editor-range");
  const visStep = root.querySelector("#ct-vis-step");
  const visTag = root.querySelector("#ct-vis-tag");
  const visTitle = root.querySelector("#ct-vis-title");
  const visDesc = root.querySelector("#ct-vis-desc");
  const mobileLbl = root.querySelector("#ct-mobile-lbl");
  const codeBody = root.querySelector("#ct-code-body");
  const bridge = root.querySelector("#ct-bridge");
  const bridgeSvg = root.querySelector("#ct-bridge-svg");
  const bracePath = root.querySelector("#ct-brace-path");
  const connGlow = root.querySelector("#ct-conn-glow");
  const connPath = root.querySelector("#ct-conn-path");
  const connPulse = root.querySelector("#ct-conn-pulse");
  const connDot = root.querySelector("#ct-conn-dot");
  const visualCard = root.querySelector("#ct-visual-card");

  const btnPrev = root.querySelector("#ct-prev");
  const btnNext = root.querySelector("#ct-next");
  const btnPlay = root.querySelector("#ct-play");

  const cMatvec = root.querySelector("#ct-c-matvec");
  const cMingru = root.querySelector("#ct-c-mingru");
  const cComp = root.querySelector("#ct-c-comp");
  const cOct = root.querySelector("#ct-c-oct");

  const st = {
    model: null,
    activeGame: null,
    visible: false,
    stepIdx: 0,
    autoPlay: false,
    autoAccumMs: 0,
    animMs: 0,
    lastTs: 0,
    rafId: 0,
    octTargetX: 230,
    octTargetY: 46,
    octHover: false,
  };

  function updateBrace() {
    if (!st.visible || !bridge || bridge.offsetWidth === 0) return;
    const stageRect = root.querySelector("#ct-stage").getBoundingClientRect();
    const blkRect = blocks[st.stepIdx].getBoundingClientRect();
    const cardRect = visualCard.getBoundingClientRect();

    const h = Math.max(200, Math.round(stageRect.height));
    bridgeSvg.setAttribute("viewBox", `0 0 56 ${h}`);

    const y1 = Math.max(12, blkRect.top - stageRect.top + 8);
    const y2 = Math.min(h - 12, blkRect.bottom - stageRect.top - 8);
    const ym = (y1 + y2) * 0.5;
    const yt = Math.max(24, Math.min(h - 24, cardRect.top - stageRect.top + 68));

    const r = Math.min(10, Math.max(4, (y2 - y1) * 0.16));
    const braceD = `M 2 ${y1} Q 14 ${y1} 14 ${y1 + r} L 14 ${ym - r} Q 14 ${ym} 24 ${ym} Q 14 ${ym} 14 ${ym + r} L 14 ${y2 - r} Q 14 ${y2} 2 ${y2}`;
    const connD = `M 24 ${ym} C 38 ${ym}, 38 ${yt}, 52 ${yt}`;

    bracePath.setAttribute("d", braceD);
    connGlow.setAttribute("d", connD);
    connPath.setAttribute("d", connD);
    connPulse.setAttribute("d", connD);
    connDot.setAttribute("cx", "52");
    connDot.setAttribute("cy", String(yt));
  }

  function setStep(idx, scrollInto = true) {
    st.stepIdx = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
    const s = STEPS[st.stepIdx];
    fileBadge.textContent = s.file;
    editorFile.textContent = s.file;
    editorRange.textContent = s.lineRange;
    visStep.textContent = `STEP ${s.num}`;
    visTag.textContent = s.blockTag;
    visTitle.textContent = s.title;
    visDesc.textContent = s.summary;
    mobileLbl.textContent = `Step ${s.num} · ${s.shortTitle}`;

    pills.forEach((p, i) => {
      const a = i === st.stepIdx;
      p.classList.toggle("active", a);
      p.setAttribute("aria-selected", a ? "true" : "false");
    });
    blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    panes.forEach((p, i) => {
      p.hidden = i !== st.stepIdx;
    });

    if (scrollInto && blocks[st.stepIdx]) {
      const blk = blocks[st.stepIdx];
      const targetTop = Math.max(0, blk.offsetTop - 16);
      codeBody.scrollTo({ top: targetTop, behavior: "smooth" });
    }
    requestAnimationFrame(updateBrace);
    renderActivePane();
  }

  function renderPane0Matvec() {
    if (!st.model) return;
    const ctx = cMatvec.getContext("2d");
    const W = cMatvec.width;
    const H = cMatvec.height;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, W, H);

    const wRow = st.model.layers[0].wZ.weights;
    const mult = st.model.layers[0].wZ.multQ15;
    const bias = st.model.layers[0].wZ.bias[0];
    const xVec = st.model.emb;
    const activeByte = Math.floor(st.animMs / 420) % 24;

    let zeros = 0;
    let acc = 0;
    for (let k = 0; k < 96; k++) {
      const w = wRow[k];
      if (w === 0) zeros++;
      else acc += w * xVec[80 * 96 + k];
    }

    // Draw 24 packed bytes (4 trits each)
    ctx.font = "bold 7.5px ui-monospace, monospace";
    ctx.fillStyle = "#94a3b8";
    ctx.fillText("24 PACKED ROM BYTES (96 TRITS) · ROW 0 OF W_z", 8, 12);

    for (let b = 0; b < 24; b++) {
      const col = b % 12;
      const row = (b / 12) | 0;
      const bx = 8 + col * 25.5;
      const by = 20 + row * 32;
      const isCur = b === activeByte;
      ctx.fillStyle = isCur ? "rgba(242, 193, 78, 0.2)" : "#121828";
      ctx.fillRect(bx, by, 23, 26);
      ctx.strokeStyle = isCur ? "#f2c14e" : "#25304a";
      ctx.strokeRect(bx + 0.5, by + 0.5, 22, 25);

      for (let j = 0; j < 4; j++) {
        const w = wRow[b * 4 + j];
        const tx = bx + 2 + (j % 2) * 10;
        const ty = by + 3 + ((j / 2) | 0) * 11;
        ctx.fillStyle = w === 1 ? "#34d399" : w === -1 ? "#fb7185" : "#2a334a";
        ctx.fillRect(tx, ty, 8, 8);
      }
    }

    // Unpacked detail bar for current activeByte
    let packedHex = 0;
    const tritLabels = [];
    for (let j = 0; j < 4; j++) {
      const w = wRow[activeByte * 4 + j];
      const code = w === 1 ? 1 : w === -1 ? 2 : 0;
      packedHex |= code << (2 * j);
      tritLabels.push(w === 1 ? "+1 ADD" : w === -1 ? "-1 SUB" : " 0 SKIP");
    }

    ctx.fillStyle = "#121828";
    ctx.fillRect(8, 92, W - 16, 48);
    ctx.strokeStyle = "#2b3856";
    ctx.strokeRect(8.5, 92.5, W - 17, 47);

    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText(`BYTE[${activeByte}] = $${packedHex.toString(16).toUpperCase().padStart(2, "0")}`, 14, 106);
    ctx.fillStyle = "#94a3b8";
    ctx.fillText(`mult_q15=${mult}  bias=${bias}`, 148, 106);

    for (let j = 0; j < 4; j++) {
      const w = wRow[activeByte * 4 + j];
      ctx.fillStyle = w === 1 ? "#34d399" : w === -1 ? "#fb7185" : "#64748b";
      ctx.fillText(`T${j}:${tritLabels[j]}`, 14 + j * 74, 128);
    }

    const out = Math.max(-127, Math.min(127, ((acc * mult) >> 15) + bias));
    root.querySelector("#ct-r-byte").textContent = `$${packedHex.toString(16).toUpperCase().padStart(2, "0")}`;
    root.querySelector("#ct-r-skip").textContent = `${Math.round((zeros / 96) * 100)}%`;
    root.querySelector("#ct-r-acc").textContent = String(acc);
    root.querySelector("#ct-r-out").textContent = String(out);
  }

  function renderPane1Mingru() {
    if (!st.model || !st.activeGame || !st.activeGame.trace.length) return;
    const trace = st.activeGame.trace;
    const tIdx = Math.floor(st.animMs / 850) % trace.length;
    const rec = trace[tIdx];

    const ctx = cMingru.getContext("2d");
    const W = cMingru.width;
    const H = cMingru.height;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, W, H);

    // Top half: SIGMOID_LUT & TANH_LUT curves side by side
    ctx.font = "bold 7.5px ui-monospace, monospace";
    ctx.fillStyle = "#20e8f8";
    ctx.fillText("SIGMOID_LUT ($0100)", 8, 12);
    ctx.fillStyle = "#f2c14e";
    ctx.fillText("TANH_LUT ($0200)", 168, 12);

    ctx.strokeStyle = "#20e8f8";
    ctx.lineWidth = 1.5;
    ctx.beginPath();
    for (let i = 0; i < 140; i++) {
      const u = Math.floor((i * 255) / 139);
      const y = 62 - (st.model.sigmoidLut[u] / 255) * 42;
      if (i === 0) ctx.moveTo(8 + i, y);
      else ctx.lineTo(8 + i, y);
    }
    ctx.stroke();

    ctx.strokeStyle = "#f2c14e";
    ctx.beginPath();
    for (let i = 0; i < 140; i++) {
      const u = Math.floor((i * 255) / 139);
      const y = 41 - (st.model.tanhLut[u] / 127) * 20;
      if (i === 0) ctx.moveTo(168 + i, y);
      else ctx.lineTo(168 + i, y);
    }
    ctx.stroke();

    // Bottom half: Top-8 cumulative threshold bar (UMULT + HIB)
    ctx.fillStyle = "#94a3b8";
    ctx.fillText("TOP-8 CUMULATIVE WEIGHTS + GALOIS LFSR PICK", 8, 82);
    const barX = 8;
    const barW = W - 16;
    const barY = 92;
    const sumW = Math.max(1, rec.sumW || 1);
    const colors = ["#34d399", "#20e8f8", "#f2c14e", "#8b80f9", "#fb7185", "#38bdf8", "#a78bfa", "#64748b"];
    let curX = barX;
    for (let i = 0; i < (rec.weights ? rec.weights.length : 1); i++) {
      const w = rec.weights ? rec.weights[i] : sumW;
      const segW = Math.max(1, (barW * w) / sumW);
      ctx.fillStyle = colors[i % colors.length];
      ctx.fillRect(curX, barY, segW, 20);
      curX += segW;
    }

    const thr = rec.thresh || 0;
    const tx = barX + (barW * thr) / sumW;
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(tx - 1, barY - 4, 2, 28);

    ctx.fillStyle = "#34d399";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText(`▶ PICKED: ${OP_NAMES[rec.outTok]} (thresh=${thr} / sum=${sumW})`, 8, 138);

    root.querySelector("#ct-r-step").textContent = `${rec.step + 1}/${trace.length}`;
    root.querySelector("#ct-r-rng").textContent = `$${(rec.rngAfter || 0).toString(16).toUpperCase().padStart(4, "0")}`;
    root.querySelector("#ct-r-thr").textContent = `${thr}/${sumW}`;
    root.querySelector("#ct-r-tok").textContent = OP_NAMES[rec.outTok];
  }

  function renderPane2Compiler() {
    if (!st.activeGame) return;
    const { prog, cfg } = st.activeGame;
    const ctx = cComp.getContext("2d");
    const W = cComp.width;
    const H = cComp.height;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, W, H);

    const scanIdx = Math.floor(st.animMs / 320) % Math.max(1, prog.length);
    ctx.font = "bold 7.5px ui-monospace, monospace";
    ctx.fillStyle = "#f2c14e";
    ctx.fillText(`$70:0100 PROG_BUF [${prog.length} B]  →  $7E:1000 WRAM`, 8, 13);

    // Bytecode tape across top
    for (let i = 0; i < Math.min(28, prog.length); i++) {
      const col = i % 14;
      const row = (i / 14) | 0;
      const x = 8 + col * 21.8;
      const y = 22 + row * 19;
      const isCur = i === scanIdx;
      ctx.fillStyle = isCur ? "#34d399" : i < scanIdx ? "#1b2842" : "#101524";
      ctx.fillRect(x, y, 19, 15);
      ctx.strokeStyle = isCur ? "#ffffff" : "#283552";
      ctx.strokeRect(x + 0.5, y + 0.5, 18, 14);
      ctx.fillStyle = isCur ? "#080b12" : "#cbd5e1";
      ctx.font = "bold 6.5px ui-monospace, monospace";
      ctx.fillText(String(prog[i]).padStart(2, "0"), x + 4, y + 10);
    }

    const curOp = prog[scanIdx];
    ctx.fillStyle = "#121828";
    ctx.fillRect(8, 66, W - 16, 80);
    ctx.strokeStyle = "#2b3856";
    ctx.strokeRect(8.5, 66.5, W - 17, 79);

    ctx.fillStyle = "#34d399";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText(`X=${scanIdx}  OP=${curOp} (${OP_NAMES[curOp]})`, 14, 81);

    ctx.fillStyle = "#cbd5e1";
    ctx.font = "7.5px ui-monospace, monospace";
    ctx.fillText(`BG: ${BG_LABELS[cfg.bg]}   PAL: ${PAL_LABELS[cfg.pal]}   HP: ${cfg.hpMax}`, 14, 99);
    ctx.fillText(`ENT_A: ${ENT_SPR_NAMES[cfg.ent[0].spr]} (ai=${cfg.ent[0].ai}, shot=${cfg.ent[0].onShot}, touch=${cfg.ent[0].onTouch})`, 14, 115);
    ctx.fillText(
      cfg.ent[1].enabled
        ? `ENT_B: ${ENT_SPR_NAMES[cfg.ent[1].spr]} (ai=${cfg.ent[1].ai}, shot=${cfg.ent[1].onShot}, touch=${cfg.ent[1].onTouch})`
        : "ENT_B: disabled",
      14,
      131,
    );

    root.querySelector("#ct-r-ctrl").textContent = CTRL_LABELS[cfg.ctrl];
    root.querySelector("#ct-r-act").textContent = ACT_LABELS[cfg.act];
    root.querySelector("#ct-r-goal").textContent = GOAL_LABELS[cfg.goal];
    root.querySelector("#ct-r-ents").textContent = cfg.ent[1].enabled ? "A + B" : "A only";
  }

  function renderPane3Physics() {
    const ctx = cOct.getContext("2d");
    const W = cOct.width;
    const H = cOct.height;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, W, H);

    const cx = 110;
    const cy = 78;
    if (!st.octHover) {
      const ang = (st.animMs * 0.0014) % (Math.PI * 2);
      st.octTargetX = Math.round(cx + Math.cos(ang) * 62);
      st.octTargetY = Math.round(cy + Math.sin(ang) * 52);
    }

    // Draw 8-sector boundary lines (|dx| = 2|dy| and |dy| = 2|dx|)
    ctx.strokeStyle = "rgba(148, 163, 184, 0.22)";
    ctx.lineWidth = 1;
    const dirs = [[2, 1], [2, -1], [1, 2], [-1, 2]];
    for (const [a, b] of dirs) {
      ctx.beginPath();
      ctx.moveTo(cx - a * 42, cy - b * 42);
      ctx.lineTo(cx + a * 42, cy + b * 42);
      ctx.stroke();
    }

    const dx = st.octTargetX - cx;
    const dy = st.octTargetY - cy;
    const [vx, vy] = octantVel(dx, dy, 0x0400, 0x02d0, -0x0400);

    // Line to target
    ctx.strokeStyle = "rgba(242, 193, 78, 0.5)";
    ctx.setLineDash([3, 3]);
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(st.octTargetX, st.octTargetY);
    ctx.stroke();
    ctx.setLineDash([]);

    // Resolved 8-way Q8.8 velocity arrow
    const ax = cx + (vx / 0x0400) * 52;
    const ay = cy + (vy / 0x0400) * 52;
    ctx.strokeStyle = "#20e8f8";
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(ax, ay);
    ctx.stroke();

    // Origin (player) & target (enemy)
    ctx.fillStyle = "#34d399";
    ctx.fillRect(cx - 5, cy - 5, 10, 10);
    ctx.fillStyle = "#fb7185";
    ctx.fillRect(st.octTargetX - 4, st.octTargetY - 4, 8, 8);

    // Right side: Unsigned Hitbox Diagram
    const hx = 216;
    const hy = 38;
    ctx.fillStyle = "#121828";
    ctx.fillRect(hx - 10, hy - 14, 96, 104);
    ctx.strokeStyle = "#2b3856";
    ctx.lineWidth = 1;
    ctx.strokeRect(hx - 9.5, hy - 13.5, 95, 103);

    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 7.2px ui-monospace, monospace";
    ctx.fillText("HITBOX CHECK", hx - 3, hy - 2);
    ctx.strokeStyle = "#34d399";
    ctx.strokeRect(hx + 8, hy + 12, 46, 46);
    ctx.fillStyle = "rgba(52, 211, 153, 0.16)";
    ctx.fillRect(hx + 8, hy + 12, 46, 46);
    ctx.fillStyle = "#fb7185";
    ctx.fillRect(hx + 22, hy + 26, 22, 22);
    ctx.fillStyle = "#20e8f8";
    ctx.fillRect(hx + 16, hy + 20, 8, 8);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "6.8px ui-monospace, monospace";
    ctx.fillText("(bx-ex+6)<=20", hx - 3, hy + 72);
    ctx.fillStyle = "#34d399";
    ctx.fillText("▶ ON_SHOT_KILL", hx - 3, hy + 83);

    const fmtHex16 = (v) => `$${(v & 0xffff).toString(16).toUpperCase().padStart(4, "0")}`;
    root.querySelector("#ct-r-dxy").textContent = `${dx}, ${dy}`;
    root.querySelector("#ct-r-oct").textContent = vx === 0 || vy === 0 ? "CARDINAL" : "DIAGONAL";
    root.querySelector("#ct-r-vx").textContent = fmtHex16(vx);
    root.querySelector("#ct-r-vy").textContent = fmtHex16(vy);
  }

  function renderActivePane() {
    if (st.stepIdx === 0) renderPane0Matvec();
    else if (st.stepIdx === 1) renderPane1Mingru();
    else if (st.stepIdx === 2) renderPane2Compiler();
    else renderPane3Physics();
  }

  // Interactive mouse/touch targeting for Pane 3
  const updateOctTarget = (ev) => {
    const rect = cOct.getBoundingClientRect();
    const x = ((ev.clientX - rect.left) * cOct.width) / rect.width;
    const y = ((ev.clientY - rect.top) * cOct.height) / rect.height;
    st.octTargetX = Math.max(18, Math.min(196, Math.round(x)));
    st.octTargetY = Math.max(16, Math.min(140, Math.round(y)));
    st.octHover = true;
    renderPane3Physics();
  };
  cOct.addEventListener("pointermove", (ev) => {
    if (ev.buttons || ev.pointerType === "mouse") updateOctTarget(ev);
  });
  cOct.addEventListener("pointerdown", updateOctTarget);
  cOct.addEventListener("pointerleave", () => {
    st.octHover = false;
  });

  pills.forEach((p) => p.addEventListener("click", () => setStep(Number(p.dataset.ctStep))));
  blocks.forEach((b) => b.addEventListener("click", () => setStep(Number(b.dataset.ctBlock), false)));
  btnPrev.addEventListener("click", () => setStep(st.stepIdx - 1));
  btnNext.addEventListener("click", () => setStep(st.stepIdx + 1));
  btnPlay.addEventListener("click", () => {
    st.autoPlay = !st.autoPlay;
    btnPlay.classList.toggle("active", st.autoPlay);
    btnPlay.setAttribute("aria-pressed", st.autoPlay ? "true" : "false");
    btnPlay.textContent = st.autoPlay ? "❚❚ Pause" : "▶ Auto";
  });

  codeBody.addEventListener("scroll", () => requestAnimationFrame(updateBrace), { passive: true });
  window.addEventListener("resize", () => requestAnimationFrame(updateBrace));

  function loop(ts) {
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(60, ts - st.lastTs);
    st.lastTs = ts;

    if (st.visible) {
      st.animMs += dt;
      if (st.autoPlay) {
        st.autoAccumMs += dt;
        if (st.autoAccumMs >= 4500) {
          st.autoAccumMs = 0;
          setStep(st.stepIdx + 1);
        }
      }
      renderActivePane();
    }

    st.rafId = requestAnimationFrame(loop);
  }

  setStep(0, false);

  return {
    setModel(model) {
      st.model = model;
      renderActivePane();
      if (!st.rafId) st.rafId = requestAnimationFrame(loop);
    },
    setActiveGame(game) {
      st.activeGame = game;
      if (st.visible) renderActivePane();
    },
    setVisible(vis) {
      st.visible = vis;
      if (vis) {
        requestAnimationFrame(() => {
          updateBrace();
          renderActivePane();
        });
      }
    },
  };
}
