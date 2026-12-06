/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX AI Game Mixer.
 *
 * Displays verbatim excerpts from `rom/src/gsu_mixer.asm` (SuperFX GSU-2 Engine A)
 * and `rom/src/game_engine.asm` (65C816 Engine B) with exact line numbers, linked
 * via a glowing SVG curly brace to live interactive hardware visualizations:
 *   01. 4-Slot Prefill & 1.58-Bit MinGRU      — gsu_mixer.asm   L181–203, L428–446, L524–551
 *   02. AI Art Forge, Outline & 4bpp Packer   — gsu_mixer.asm   L978–994, L1043–1101, L1191–1214
 *   03. Bytecode Compiler & Safety Guards     — game_engine.asm L263–296, L331–345
 *   04. 60 FPS Q8.8 Physics & Octant Aiming   — game_engine.asm L127–162, L557–588
 */

import {
  OP_NAMES,
  bgr555ToHex,
  createLlmSession,
  stepLlmSession,
  compileAndForge,
  stampPartOntoCanvas,
  applyAutoOutline,
  packCanvasToSnes4bpp,
} from "./gmix.js";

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
  "txa", "tya", "pha", "pla", "phx", "plx", "jsr", "rts", "rep", "sep", "brl", "cpx", "cpy",
]);

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightAsmLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+)|(%[A-Za-z0-9_]+\([^)]*\))|(#!?\$?[0-9A-Fa-f-]+|![A-Za-z0-9_]+|\$[0-9A-Fa-f]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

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
    id: "mingru",
    num: "01",
    shortTitle: "MinGRU LLM",
    file: "rom/src/gsu_mixer.asm",
    title: "3-Token Prompt Prefill & 1.58-Bit Ternary MinGRU",
    blockTag: "GSU-2 Blocks 0, 2 & 3 · $01:8000 / $01:8400 / $01:8600",
    lineRange: "L181–203, L428–446, L524–551",
    summary:
      "Three prefill passes fold Game A, Game B, and Game C into a 288-byte MinGRU state before Twist launches generation. Each ROM weight byte unpacks 4 ternary trits with zero-skips, scales via FMULT; ROL, and updates h[l] via page-aligned SIGMOID and TANH tables.",
    lines: [
      [181, "    lms r0, (!V_GAME_A)"],
      [182, "    iwt r1, #!TOK_A_BASE"],
      [183, "    add r1"],
      [184, "    sms (!V_CUR_TOK), r0"],
      [185, "    %gsu_call(GsuRunLayers)"],
      [null, "···"],
      [200, "    lms r0, (!V_TWIST)"],
      [201, "    iwt r1, #!TOK_T_BASE"],
      [202, "    add r1"],
      [203, "    sms (!V_CUR_TOK), r0"],
      [null, "···"],
      [428, ".byte_lp:"],
      [429, "    getb"],
      [430, "    inc r14"],
      [431, "    %trit_fast()"],
      [432, "    %trit_fast()"],
      [433, "    %trit_fast()"],
      [434, "    %trit_fast()"],
      [435, "    loop"],
      [null, "···"],
      [444, "    from r4 : fmult"],
      [445, "    rol"],
      [446, "    add r1"],
      [null, "···"],
      [542, "    from r11 : sub r2"],
      [543, "    umult r6"],
      [544, "    move r4, r0"],
      [546, "    from r3 : to r6 : add r10"],
      [547, "    from r2 : umult r6"],
      [548, "    add r4 : add r10 : hib : sub r10"],
    ],
  },
  {
    id: "artforge",
    num: "02",
    shortTitle: "AI Art Forge",
    file: "rom/src/gsu_mixer.asm",
    title: "2bpp Part Stamper, Single-Pass Outline & 4bpp OBJ Packer",
    blockTag: "GSU-2 Blocks 5, 6 & 7 · $01:8A00 / $01:8C00 / $01:8E00",
    lineRange: "L978–994, L1043–1101, L1191–1214",
    summary:
      "The SuperFX stamps 2bpp modular pixel-art parts onto 4 chunky SRAM canvases, runs a single-pass 4-neighbor outline (checking neighbors >= 2 so outline pixels never cascade), and shifts all 4 bitplanes into 512 bytes of native SNES OBJ tiles.",
    lines: [
      [978, ".sp_byte:"],
      [979, "    getb"],
      [980, "    inc r14"],
      [981, "    move r4, r0              ; r4 = packed 4 pixels (2 bits each, LSB-first)"],
      [984, "    ibt r1, #3"],
      [985, "    from r4 : and r1"],
      [986, "    beq .sp_p1"],
      [988, "    add r5"],
      [989, "    stb (r7)"],
      [null, "···"],
      [1043, ".ol_x:"],
      [1044, "    ldb (r7)"],
      [1045, "    moves r0, r0"],
      [1046, "    bne .ol_nx               ; already non-zero -> skip!"],
      [1055, "    ldb (r0)"],
      [1056, "    ibt r1, #2"],
      [1057, "    cmp r1"],
      [1058, "    bge .set_1"],
      [null, "···"],
      [1099, ".set_1:"],
      [1100, "    ibt r0, #1"],
      [1101, "    stb (r7)"],
      [null, "···"],
      [1191, ".pk_rx:"],
      [1192, "    ldb (r8)                 ; r0 = pixel (0..15)"],
      [1193, "    lsr : with r4 : rol      ; bp0"],
      [1195, "    lsr : with r5 : rol      ; bp1"],
      [1197, "    lsr : with r6 : rol      ; bp2"],
      [1199, "    lsr : with r7 : rol      ; bp3"],
      [1201, "    loop : inc r8"],
    ],
  },
  {
    id: "compiler",
    num: "03",
    shortTitle: "Rule Compiler",
    file: "rom/src/game_engine.asm",
    title: "Orthogonal Bitmask Compiler & 65C816 Safety Guards",
    blockTag: "65C816 Bank $00 · CompileMix",
    lineRange: "L263–296, L331–345",
    summary:
      "After the SuperFX halts, the 65C816 scans PROG_BUF and ORs concurrent tool and world flags into CFG_TOOLS and CFG_WORLD. Three tiny safety guards ensure every unseen combination always has an active target, a usable weapon, and scoring rules.",
    lines: [
      [263, ".cm_lp:"],
      [264, "    cpx !TEL_PROGLEN : bcc + : jmp .cm_done : +"],
      [265, "    lda !SRAM_PROG_BUF,x"],
      [266, "    and.w #$00FF"],
      [268, "    cmp.w #102 : bne + : jmp .cm_done : +  ; HALT"],
      [null, "···"],
      [288, ".cm_tools:"],
      [289, "    cmp.w #74 : bcs .cm_world"],
      [290, "    sec : sbc.w #69 : asl a : tay"],
      [291, "    lda BitMaskTbl,y : ora !CFG_TOOLS : sta !CFG_TOOLS : jmp .cm_lp"],
      [292, ".cm_world:"],
      [293, "    cmp.w #77 : bcs .cm_enemy"],
      [294, "    sec : sbc.w #74 : asl a : tay"],
      [295, "    lda BitMaskTbl,y : ora !CFG_WORLD : sta !CFG_WORLD : jmp .cm_lp"],
      [null, "···"],
      [331, ".cm_done:"],
      [333, "    lda !CFG_WORLD : ora !CFG_ENEMY : ora !CFG_PICKUP : bne .cm_sg2"],
      [334, "    lda.w #$0001 : sta !CFG_ENEMY"],
      [335, ".cm_sg2:"],
      [336, "    lda !CFG_TOOLS : bne .cm_sg3"],
      [337, "    lda !CFG_ENEMY : bne .cm_set_l"],
      [338, "    lda !CFG_WORLD : bit.w #$0002 : beq .cm_sg3"],
      [339, ".cm_set_l:"],
      [340, "    lda.w #$0001 : sta !CFG_TOOLS"],
      [341, ".cm_sg3:"],
      [342, "    lda !CFG_SCORE_MASK : bne .cm_ret"],
      [343, "    lda.w #$000F : sta !CFG_SCORE_MASK"],
    ],
  },
  {
    id: "physics",
    num: "04",
    shortTitle: "60 FPS Physics",
    file: "rom/src/game_engine.asm",
    title: "Zero-Divide Octant Aiming & Q8.8 Twist Physics",
    blockTag: "65C816 Bank $00 · OctantVel & GameTick",
    lineRange: "L127–162, L557–588",
    summary:
      "Homing lasers, chasing drones, and aimed shots resolve 8-way velocity vectors using only shifts and comparisons (|dx| > 2|dy|). Meanwhile, Q8.8 fixed-point movement pulls gravity, flap impulse, and speeds straight from twist-indexed lookup tables.",
    lines: [
      [127, ".ov_nz:"],
      [128, "    ; if adx > (ady << 1) -> (±card, 0)"],
      [129, "    lda !G_SCR1 : asl a"],
      [130, "    cmp !G_SCR0"],
      [131, "    bcs .ov_chk_y            ; if (ady<<1) >= adx -> not horiz"],
      [132, "    stz !G_OCT_VY"],
      [133, "    lda !G_OCT_DX : bmi .ov_xn"],
      [134, "    lda !G_OCT_CARD : sta !G_OCT_VX : rts"],
      [null, "···"],
      [139, "    ; if ady > (adx << 1) -> (0, ±card)"],
      [140, "    lda !G_SCR0 : asl a"],
      [141, "    cmp !G_SCR1"],
      [142, "    bcs .ov_diag"],
      [null, "···"],
      [569, "    ldy !G_TW_OFF"],
      [570, "    lda !G_PRESSED : bit.w #(!BTN_UP|!BTN_B) : beq .mf_grav"],
      [571, "    lda FlapVelTbl,y : sta !G_PVY"],
      [572, ".mf_grav:"],
      [573, "    lda !G_PVY : clc : adc FlapGravTbl,y"],
      [575, "    bmi .mf_vyok"],
      [576, "    cmp.w #$0481 : bcc .mf_vyok"],
      [577, "    lda.w #$0480"],
      [578, ".mf_vyok:"],
      [579, "    sta !G_PVY"],
      [580, "    clc : adc !G_PY : sta !G_PY"],
    ],
  },
];

export function createMixerCodeTour() {
  const root = document.getElementById("code-tour-root");
  if (!root) return { setModel() {}, setVisible() {} };

  root.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge" id="ct-file-badge">rom/src/gsu_mixer.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 (21.47 MHz) + 65C816 (3.58 MHz)</span>
        </div>
        <div class="ct-step-pills" id="ct-step-pills" role="tablist" aria-label="Assembly walkthrough steps">
          ${STEPS.map(
            (s, i) => `
              <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}" role="tab" aria-selected="${i === 0 ? "true" : "false"}">
                <span class="ct-pill-num">${s.num}</span>
                <span class="ct-pill-lbl">${s.shortTitle}</span>
              </button>`
          ).join("")}
        </div>
        <div class="ct-controls">
          <button type="button" class="ct-btn" id="ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="ct-play" aria-pressed="true">❚❚ Live</button>
          <button type="button" class="ct-btn" id="ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file" id="ct-editor-file">rom/src/gsu_mixer.asm</span>
            <span class="ct-editor-range" id="ct-editor-range">${STEPS[0].lineRange}</span>
          </div>
          <div class="ct-code-body" id="ct-code-body">
            ${STEPS.map(
              (s, i) => `
                <div class="ct-block${i === 0 ? " is-active" : ""}" data-ct-block="${i}">
                  <div class="ct-block-banner">
                    <span class="ct-block-num">${s.num}</span>
                    <span class="ct-block-name">${s.shortTitle}</span>
                    <span class="ct-block-tag">${s.file}</span>
                  </div>
                  <div class="ct-code-scroll">
                    <pre class="ct-pre">${s.lines
                      .map(([ln, txt]) =>
                        ln === null
                          ? `<span class="ct-line ct-ellipsis"><span class="ct-ln"></span><span class="ct-src">···</span></span>`
                          : `<span class="ct-line"><span class="ct-ln">${ln}</span><span class="ct-src">${highlightAsmLine(txt)}</span></span>`
                      )
                      .join("")}</pre>
                  </div>
                </div>`
            ).join("")}
          </div>
        </div>

        <div class="ct-bridge" id="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="ct-bridge-svg">
            <defs>
              <linearGradient id="gmix-brace-grad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stop-color="#f2c14e" />
                <stop offset="100%" stop-color="#20e8f8" />
              </linearGradient>
              <filter id="gmix-brace-glow" x="-40%" y="-40%" width="180%" height="180%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>
            <path class="ct-brace-stroke" id="ct-brace-path" fill="none" d="" />
            <path class="ct-conn-glow" id="ct-conn-glow" fill="none" d="" />
            <path class="ct-conn-stroke" id="ct-conn-path" fill="none" d="" />
            <path class="ct-conn-pulse" id="ct-conn-pulse" fill="none" d="" />
            <circle class="ct-conn-dot" id="ct-conn-dot" cx="0" cy="0" r="4" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span id="ct-mobile-link-txt">Hardware output</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="ct-vis-step">STEP 01</span>
              <span class="ct-vis-tag" id="ct-vis-tag">${STEPS[0].blockTag}</span>
            </div>
            <h3 class="ct-vis-title" id="ct-vis-title">${STEPS[0].title}</h3>
            <p class="ct-vis-desc" id="ct-vis-desc">${STEPS[0].summary}</p>

            <!-- Pane 0: 1.58-Bit MinGRU Top-8 Sampler -->
            <div class="ct-pane" id="ct-pane-0">
              <div class="ct-act-row">
                <button type="button" class="ct-act-btn active" id="ct-llm-step-btn">Step Next Token</button>
                <button type="button" class="ct-act-btn" id="ct-llm-reset-btn">Reset Prefill</button>
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-mingru" width="320" height="176" aria-label="Live Top-8 probability bars and ternary trit weights"></canvas>
                <div class="ct-canvas-cap" id="ct-cap-mingru">Top-8 EXP_LUT weights from live mixer_llm.bin</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">V_STEP</div><div class="ct-reg-v cyan" id="ct-r-step">0</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">V_LAST_TOK</div><div class="ct-reg-v gold" id="ct-r-tok">—</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">V_RNG</div><div class="ct-reg-v" id="ct-r-rng">$0000</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">SUM_W</div><div class="ct-reg-v emerald" id="ct-r-sumw">0</div></div>
              </div>
            </div>

            <!-- Pane 1: AI Art Forge Outline & 4bpp Bitplanes -->
            <div class="ct-pane" id="ct-pane-1" hidden>
              <div class="ct-act-row" id="ct-af-slot-btns">
                <button type="button" class="ct-act-btn active" data-af-slot="0">HERO</button>
                <button type="button" class="ct-act-btn" data-af-slot="1">ENEMY</button>
                <button type="button" class="ct-act-btn" data-af-slot="2">HAZARD</button>
                <button type="button" class="ct-act-btn" data-af-slot="3">PICKUP</button>
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-artforge" width="320" height="168" aria-label="Raw stamps vs auto-outline vs SNES 4bpp bitplanes"></canvas>
                <div class="ct-canvas-cap">Raw 2bpp stamps → Single-pass dark ink outline → 4 SNES bitplanes (BP0–BP3)</div>
              </div>
            </div>

            <!-- Pane 2: Bytecode Compiler & Safety Guards -->
            <div class="ct-pane" id="ct-pane-2" hidden>
              <div class="ct-act-row" id="ct-cmp-btns">
                <button type="button" class="ct-act-btn active" data-cmp-mode="0">FLAPPY+SPACE+BRICK</button>
                <button type="button" class="ct-act-btn" data-cmp-mode="1">SNAKE+FROGGER</button>
                <button type="button" class="ct-act-btn" data-cmp-mode="2">Empty-Program Guard</button>
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-compiler" width="320" height="172" aria-label="Live 65C816 bitmask registers and compiler safety guards"></canvas>
                <div class="ct-canvas-cap">Concurrent CFG_TOOLS and CFG_WORLD bitmasks + 65C816 safety guard logic</div>
              </div>
            </div>

            <!-- Pane 3: Octant Aiming & Q8.8 Twist Physics -->
            <div class="ct-pane" id="ct-pane-3" hidden>
              <div class="ct-act-row" id="ct-phy-twists">
                <button type="button" class="ct-act-btn active" data-tw="0">CLASSIC</button>
                <button type="button" class="ct-act-btn" data-tw="1">LOW-GRAV</button>
                <button type="button" class="ct-act-btn" data-tw="2">TURBO</button>
                <button type="button" class="ct-act-btn" data-tw="3">CHAOS</button>
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-cv-physics" width="320" height="176" aria-label="Interactive 8-way OctantVel compass and Q8.8 flap arc"></canvas>
                <div class="ct-canvas-cap">Left: Zero-divide OctantVel (|dx| &gt; 2|dy|) · Right: Q8.8 Flap arc per Twist</div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const pills = Array.from(root.querySelectorAll("[data-ct-step]"));
  const blocks = Array.from(root.querySelectorAll("[data-ct-block]"));
  const panes = [0, 1, 2, 3].map((i) => document.getElementById(`ct-pane-${i}`));
  const fileBadge = document.getElementById("ct-file-badge");
  const editorFile = document.getElementById("ct-editor-file");
  const editorRange = document.getElementById("ct-editor-range");
  const visStep = document.getElementById("ct-vis-step");
  const visTag = document.getElementById("ct-vis-tag");
  const visTitle = document.getElementById("ct-vis-title");
  const visDesc = document.getElementById("ct-vis-desc");
  const codeBody = document.getElementById("ct-code-body");
  const stageEl = document.getElementById("ct-stage");
  const bridgeEl = document.getElementById("ct-bridge");
  const visualCard = document.getElementById("ct-visual-card");
  const bracePath = document.getElementById("ct-brace-path");
  const connPath = document.getElementById("ct-conn-path");
  const connGlow = document.getElementById("ct-conn-glow");
  const connPulse = document.getElementById("ct-conn-pulse");
  const connDot = document.getElementById("ct-conn-dot");
  const playBtn = document.getElementById("ct-play");

  const st = {
    model: null,
    visible: false,
    stepIdx: 0,
    playing: true,
    llmSess: null,
    afSlot: 0,
    cmpMode: 0,
    phyTwist: 0,
    angleRad: 0.4,
    accumMs: 0,
    lastTs: 0,
    rafId: 0,
  };

  function updateBrace() {
    if (!st.visible || window.innerWidth <= 980) return;
    const activeBlock = blocks[st.stepIdx];
    if (!activeBlock || !bridgeEl || !visualCard) return;
    const bridgeRect = bridgeEl.getBoundingClientRect();
    const blkRect = activeBlock.getBoundingClientRect();
    const bodyRect = codeBody.getBoundingClientRect();
    const cardRect = visualCard.getBoundingClientRect();
    if (bridgeRect.width < 10 || bridgeRect.height < 10) return;

    const top = Math.max(bodyRect.top + 8, blkRect.top + 6) - bridgeRect.top;
    const bot = Math.min(bodyRect.bottom - 8, blkRect.bottom - 6) - bridgeRect.top;
    const y0 = Math.max(8, top);
    const y1 = Math.max(y0 + 24, bot);
    const midY = (y0 + y1) / 2;
    const targetY = Math.max(24, Math.min(bridgeRect.height - 24, cardRect.top + 68 - bridgeRect.top));

    const r = Math.min(8, (y1 - y0) / 4);
    const bx = 14;
    const braceD = `M 2 ${y0} Q ${bx} ${y0} ${bx} ${y0 + r} L ${bx} ${midY - r} Q ${bx} ${midY} ${bx + 7} ${midY} Q ${bx} ${midY} ${bx} ${midY + r} L ${bx} ${y1 - r} Q ${bx} ${y1} 2 ${y1}`;
    const connD = `M ${bx + 7} ${midY} C ${bx + 26} ${midY}, ${bridgeRect.width - 22} ${targetY}, ${bridgeRect.width - 2} ${targetY}`;

    bracePath.setAttribute("d", braceD);
    connPath.setAttribute("d", connD);
    connGlow.setAttribute("d", connD);
    connPulse.setAttribute("d", connD);
    connDot.setAttribute("cx", String(bridgeRect.width - 2));
    connDot.setAttribute("cy", String(targetY));
  }

  function resetLlmDemo() {
    if (!st.model) return;
    st.llmSess = createLlmSession(st.model, 1, 0, 3, 2, 2); // FLAPPY+SPACE+BRICK [TURBO]
    stepLlmSession(st.llmSess);
    drawPane0();
  }

  function drawPane0() {
    if (!st.llmSess) return;
    const cv = document.getElementById("ct-cv-mingru");
    const ctx = cv.getContext("2d");
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, 320, 176);

    const tk = st.llmSess.lastTopK;
    document.getElementById("ct-r-step").textContent = String(st.llmSess.step);
    document.getElementById("ct-r-tok").textContent = tk ? OP_NAMES[tk.chosen] : "—";
    document.getElementById("ct-r-rng").textContent = "$" + st.llmSess.rng.toString(16).toUpperCase().padStart(4, "0");
    document.getElementById("ct-r-sumw").textContent = tk ? String(tk.sumW) : "0";

    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 9px ui-monospace, monospace";
    ctx.fillText("TOP-8 EXP_LUT CANDIDATES (FLAPPY+SPACE+BRICK)", 10, 16);

    if (tk) {
      const maxW = Math.max(1, tk.weights[0]);
      for (let i = 0; i < tk.topTok.length; i++) {
        const y = 26 + i * 18;
        const tokId = tk.topTok[i];
        const w = tk.weights[i];
        const isChosen = tokId === tk.chosen;
        ctx.fillStyle = isChosen ? "#34d399" : "#94a3b8";
        ctx.font = (isChosen ? "bold " : "") + "8.5px ui-monospace, monospace";
        ctx.fillText(OP_NAMES[tokId].slice(0, 14), 10, y + 10);

        const barW = Math.round((w / maxW) * 155);
        ctx.fillStyle = "#161d2e";
        ctx.fillRect(112, y + 2, 155, 11);
        ctx.fillStyle = isChosen ? "#34d399" : "#6366f1";
        ctx.fillRect(112, y + 2, barW, 11);

        ctx.fillStyle = "#cbd5e1";
        ctx.fillText(`w=${String(w).padStart(2, "0")}`, 274, y + 10);
      }
    }
  }

  function drawPane1() {
    if (!st.model) return;
    const cv = document.getElementById("ct-cv-artforge");
    const ctx = cv.getContext("2d");
    ctx.imageSmoothingEnabled = false;
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, 320, 168);

    // Run FLAPPY+SPACE [CLASSIC] seed=1
    const sess = createLlmSession(st.model, 1, 0, 0, 0, 1);
    while (!sess.done) stepLlmSession(sess);
    const forged = compileAndForge(sess.prog, st.model, { applyDefaults: true });

    // Build pre-outline version of the selected slot
    const rawCanvas = new Uint8Array(256);
    for (const layer of forged.slotLayers[st.afSlot]) {
      stampPartOntoCanvas(rawCanvas, st.model.artParts[layer.partId], layer.ramp);
    }
    const outlined = new Uint8Array(rawCanvas);
    applyAutoOutline(outlined);
    const packed = packCanvasToSnes4bpp(outlined);
    const hexPal = Array.from(forged.objPal, (c) => bgr555ToHex(c));

    // Draw Raw (left) and Outlined (middle)
    const draw16 = (arr, ox, oy, title) => {
      ctx.fillStyle = "#121828";
      ctx.fillRect(ox, oy, 72, 72);
      ctx.strokeStyle = "#2c3854";
      ctx.strokeRect(ox + 0.5, oy + 0.5, 71, 71);
      for (let y = 0; y < 16; y++) {
        for (let x = 0; x < 16; x++) {
          const ci = arr[y * 16 + x] & 0x0f;
          if (!ci) continue;
          ctx.fillStyle = hexPal[ci];
          ctx.fillRect(ox + 4 + x * 4, oy + 4 + y * 4, 4, 4);
        }
      }
      ctx.fillStyle = "#94a3b8";
      ctx.font = "8px ui-monospace, monospace";
      ctx.fillText(title, ox, oy + 85);
    };

    draw16(rawCanvas, 10, 14, "1. 2bpp Stamps");
    draw16(outlined, 96, 14, "2. +Auto Outline");

    // Draw 4 bitplanes (BP0..BP3) of top-left 8x8 tile (bytes 0..31 of packed)
    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText("3. 4bpp Planes (Tile 0)", 184, 22);
    const planeColors = ["#38bdf8", "#34d399", "#f2c14e", "#fb7185"];
    for (let bp = 0; bp < 4; bp++) {
      const px0 = 184 + (bp % 2) * 64;
      const py0 = 30 + ((bp / 2) | 0) * 62;
      ctx.fillStyle = "#121828";
      ctx.fillRect(px0, py0, 48, 48);
      for (let ry = 0; ry < 8; ry++) {
        const byte =
          bp === 0
            ? packed[ry * 2]
            : bp === 1
              ? packed[ry * 2 + 1]
              : bp === 2
                ? packed[16 + ry * 2]
                : packed[16 + ry * 2 + 1];
        for (let rx = 0; rx < 8; rx++) {
          if ((byte >> (7 - rx)) & 1) {
            ctx.fillStyle = planeColors[bp];
            ctx.fillRect(px0 + 4 + rx * 5, py0 + 4 + ry * 5, 4, 4);
          }
        }
      }
      ctx.fillStyle = planeColors[bp];
      ctx.font = "7.5px ui-monospace, monospace";
      ctx.fillText(`BP${bp}`, px0, py0 + 57);
    }

    ctx.fillStyle = "#64748b";
    ctx.font = "7.5px ui-monospace, monospace";
    ctx.fillText("Check >= 2 prevents outline cascading in 1 pass!", 10, 144);
  }

  function drawPane2() {
    if (!st.model) return;
    const cv = document.getElementById("ct-cv-compiler");
    const ctx = cv.getContext("2d");
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, 320, 172);

    let cfg;
    let label;
    let guardHit = false;
    if (st.cmpMode === 2) {
      // Simulate empty program hitting safety guards
      cfg = compileAndForge([102], st.model).cfg;
      label = "Empty bytecode → 3 Safety Guards triggered!";
      guardHit = true;
    } else {
      const [ga, gb, gc, tw, seed] = st.cmpMode === 0 ? [1, 0, 3, 2, 2] : [3, 4, 0, 0, 3];
      const sess = createLlmSession(st.model, ga, gb, gc, tw, seed);
      while (!sess.done) stepLlmSession(sess);
      cfg = compileAndForge(sess.prog, st.model).cfg;
      label = st.cmpMode === 0 ? "FLAPPY + SPACE + BRICK [TURBO]" : "SNAKE + FROGGER [CLASSIC]";
    }

    ctx.fillStyle = guardHit ? "#fb7185" : "#f2c14e";
    ctx.font = "bold 9px ui-monospace, monospace";
    ctx.fillText(label, 10, 18);

    const drawBitRow = (title, mask, names, y, color) => {
      ctx.fillStyle = "#94a3b8";
      ctx.font = "8px ui-monospace, monospace";
      ctx.fillText(title, 10, y);
      names.forEach((n, bit) => {
        const on = Boolean(mask & (1 << bit));
        const x = 10 + bit * 60;
        ctx.fillStyle = on ? color : "#141b2c";
        ctx.fillRect(x, y + 5, 56, 20);
        ctx.strokeStyle = on ? "#ffffff" : "#28334e";
        ctx.strokeRect(x + 0.5, y + 5.5, 55, 19);
        ctx.fillStyle = on ? "#090b10" : "#64748b";
        ctx.font = "bold 7.5px ui-monospace, monospace";
        ctx.fillText(n, x + 5, y + 18);
      });
    };

    drawBitRow("CFG_TOOLS ($100A · concurrent bitmask)", cfg.tools, ["LAS_UP", "LAS_FW", "BALL", "TRAIL", "SHIELD"], 34, "#34d399");
    drawBitRow("CFG_WORLD ($100C · concurrent bitmask)", cfg.worldMask, ["PIPES", "BRICKS", "TRAFFIC"], 78, "#f2c14e");
    drawBitRow("CFG_SCORE_MASK ($1016)", cfg.scoreMask, ["KILL", "GATE", "BRICK", "PICKUP"], 122, "#20e8f8");

    ctx.fillStyle = guardHit ? "#34d399" : "#94a3b8";
    ctx.font = "8px ui-monospace, monospace";
    ctx.fillText(
      guardHit
        ? "GUARD: enemy->ALIENS, tools->LASER_UP, score->0x0F"
        : `ENEMY=${["NONE", "ALIENS", "METEORS", "DRONES"][cfg.enemy]}  GOAL=${cfg.goal}  HP=${cfg.hpMax}`,
      10,
      162
    );
  }

  function drawPane3() {
    const cv = document.getElementById("ct-cv-physics");
    const ctx = cv.getContext("2d");
    ctx.fillStyle = "#080b12";
    ctx.fillRect(0, 0, 320, 176);

    // Left: Interactive OctantVel compass (center 78, 92)
    const cx = 78;
    const cy = 92;
    const rad = 52;
    ctx.strokeStyle = "#1e293b";
    ctx.beginPath();
    ctx.arc(cx, cy, rad, 0, Math.PI * 2);
    ctx.stroke();

    // Draw the 8 octant boundary lines (slope ±2 and ±1/2)
    ctx.strokeStyle = "rgba(148, 163, 184, 0.25)";
    const slopes = [0.5, 2, -0.5, -2];
    for (const s of slopes) {
      const ang = Math.atan(s);
      ctx.beginPath();
      ctx.moveTo(cx - Math.cos(ang) * rad, cy - Math.sin(ang) * rad);
      ctx.lineTo(cx + Math.cos(ang) * rad, cy + Math.sin(ang) * rad);
      ctx.stroke();
    }

    const dx = Math.round(Math.cos(st.angleRad) * 44);
    const dy = Math.round(Math.sin(st.angleRad) * 44);
    const adx = Math.abs(dx);
    const ady = Math.abs(dy);
    let vx = 0;
    let vy = 0;
    let region = "DIAG";
    if (adx > (ady << 1)) { vx = dx >= 0 ? 1 : -1; region = "|dx|>2|dy|"; }
    else if (ady > (adx << 1)) { vy = dy >= 0 ? 1 : -1; region = "|dy|>2|dx|"; }
    else { vx = dx >= 0 ? 0.71 : -0.71; vy = dy >= 0 ? 0.71 : -0.71; region = "DIAG (±diag)"; }

    // Target line
    ctx.strokeStyle = "#64748b";
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + dx, cy + dy);
    ctx.stroke();
    ctx.fillStyle = "#fb7185";
    ctx.fillRect(cx + dx - 3, cy + dy - 3, 6, 6);

    // Resolved OctantVel arrow
    ctx.strokeStyle = "#20e8f8";
    ctx.lineWidth = 2.5;
    ctx.beginPath();
    ctx.moveTo(cx, cy);
    ctx.lineTo(cx + vx * 44, cy + vy * 44);
    ctx.stroke();
    ctx.lineWidth = 1;

    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText("OctantVel (0 div)", 18, 18);
    ctx.fillStyle = "#20e8f8";
    ctx.font = "7.5px ui-monospace, monospace";
    ctx.fillText(region, 18, 162);

    // Right: Q8.8 Flap Arc across Twist LUTs
    const gx = 166;
    const gy = 26;
    const gw = 142;
    const gh = 120;
    ctx.fillStyle = "#101626";
    ctx.fillRect(gx, gy, gw, gh);
    ctx.strokeStyle = "#28334e";
    ctx.strokeRect(gx + 0.5, gy + 0.5, gw - 1, gh - 1);

    const gravs = [0x002c, 0x0018, 0x0038, 0x0030];
    const vels = [-0x03e0, -0x02e0, -0x0480, -0x0420];
    const colors = ["#94a3b8", "#20e8f8", "#f2c14e", "#fb7185"];

    for (let tw = 0; tw < 4; tw++) {
      let yfp = 92 << 8;
      let vyfp = vels[tw];
      ctx.strokeStyle = colors[tw];
      ctx.lineWidth = tw === st.phyTwist ? 2.2 : 1;
      ctx.globalAlpha = tw === st.phyTwist ? 1 : 0.32;
      ctx.beginPath();
      for (let f = 0; f < 46; f++) {
        vyfp = Math.min(0x0480, vyfp + gravs[tw]);
        yfp = Math.max(24 << 8, Math.min(192 << 8, yfp + vyfp));
        const px = gx + 8 + f * 2.8;
        const py = gy + 10 + ((yfp >> 8) - 24) * 0.58;
        if (f === 0) ctx.moveTo(px, py);
        else ctx.lineTo(px, py);
      }
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
    ctx.lineWidth = 1;

    ctx.fillStyle = "#f2c14e";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText(`Q8.8 FLAP (${["CLASSIC", "LOW-GRAV", "TURBO", "CHAOS"][st.phyTwist]})`, gx, 18);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "7.5px ui-monospace, monospace";
    ctx.fillText(
      `GRAV=$${gravs[st.phyTwist].toString(16).toUpperCase().padStart(4, "0")}  VEL=-$${(-vels[st.phyTwist]).toString(16).toUpperCase().padStart(4, "0")}`,
      gx,
      162
    );
  }

  function selectStep(idx) {
    st.stepIdx = (idx + STEPS.length) % STEPS.length;
    const s = STEPS[st.stepIdx];
    fileBadge.textContent = s.file;
    editorFile.textContent = s.file;
    editorRange.textContent = s.lineRange;
    visStep.textContent = `STEP ${s.num}`;
    visTag.textContent = s.blockTag;
    visTitle.textContent = s.title;
    visDesc.textContent = s.summary;

    pills.forEach((p, i) => {
      const active = i === st.stepIdx;
      p.classList.toggle("active", active);
      p.setAttribute("aria-selected", active ? "true" : "false");
    });
    blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    panes.forEach((p, i) => { p.hidden = i !== st.stepIdx; });

    const blk = blocks[st.stepIdx];
    if (blk && st.visible) {
      const targetTop = Math.max(0, blk.offsetTop - 24);
      codeBody.scrollTo({ top: targetTop, behavior: "smooth" });
    }

    if (st.stepIdx === 0) drawPane0();
    else if (st.stepIdx === 1) drawPane1();
    else if (st.stepIdx === 2) drawPane2();
    else if (st.stepIdx === 3) drawPane3();

    requestAnimationFrame(updateBrace);
  }

  pills.forEach((p) => p.addEventListener("click", () => selectStep(Number(p.dataset.ctStep))));
  blocks.forEach((b) => b.addEventListener("click", () => selectStep(Number(b.dataset.ctBlock))));
  document.getElementById("ct-prev").addEventListener("click", () => selectStep(st.stepIdx - 1));
  document.getElementById("ct-next").addEventListener("click", () => selectStep(st.stepIdx + 1));
  playBtn.addEventListener("click", () => {
    st.playing = !st.playing;
    playBtn.classList.toggle("active", st.playing);
    playBtn.setAttribute("aria-pressed", st.playing ? "true" : "false");
    playBtn.textContent = st.playing ? "❚❚ Live" : "▶ Live";
  });

  document.getElementById("ct-llm-step-btn").addEventListener("click", () => {
    if (!st.llmSess) return;
    if (st.llmSess.done) resetLlmDemo();
    else {
      stepLlmSession(st.llmSess);
      drawPane0();
    }
  });
  document.getElementById("ct-llm-reset-btn").addEventListener("click", resetLlmDemo);

  root.querySelectorAll("[data-af-slot]").forEach((btn) => {
    btn.addEventListener("click", () => {
      st.afSlot = Number(btn.dataset.afSlot);
      root.querySelectorAll("[data-af-slot]").forEach((b) => b.classList.toggle("active", b === btn));
      drawPane1();
    });
  });

  root.querySelectorAll("[data-cmp-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      st.cmpMode = Number(btn.dataset.cmpMode);
      root.querySelectorAll("[data-cmp-mode]").forEach((b) => b.classList.toggle("active", b === btn));
      drawPane2();
    });
  });

  root.querySelectorAll("[data-tw]").forEach((btn) => {
    btn.addEventListener("click", () => {
      st.phyTwist = Number(btn.dataset.tw);
      root.querySelectorAll("[data-tw]").forEach((b) => b.classList.toggle("active", b === btn));
      drawPane3();
    });
  });

  codeBody.addEventListener("scroll", updateBrace, { passive: true });
  window.addEventListener("resize", updateBrace);

  function loop(ts) {
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(80, ts - st.lastTs);
    st.lastTs = ts;

    if (st.visible && st.model && st.playing) {
      if (st.stepIdx === 0 && st.llmSess) {
        st.accumMs += dt;
        if (st.accumMs >= 950) {
          st.accumMs = 0;
          if (st.llmSess.done) resetLlmDemo();
          else {
            stepLlmSession(st.llmSess);
            drawPane0();
          }
        }
      } else if (st.stepIdx === 3) {
        st.angleRad = (st.angleRad + dt * 0.0014) % (Math.PI * 2);
        drawPane3();
      }
    }
    st.rafId = requestAnimationFrame(loop);
  }

  return {
    setModel(model) {
      st.model = model;
      resetLlmDemo();
      drawPane1();
      drawPane2();
      drawPane3();
      if (!st.rafId) st.rafId = requestAnimationFrame(loop);
    },
    setVisible(vis) {
      st.visible = vis;
      if (vis) {
        selectStep(st.stepIdx);
        setTimeout(updateBrace, 60);
      }
    },
  };
}
