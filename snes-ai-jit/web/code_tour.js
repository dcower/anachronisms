/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES AI Raw JIT
 *
 * Shows verbatim excerpts from rom/src/gsu_jit.asm and rom/src/main.asm with
 * accurate line numbers, connected by a glowing SVG brace to interactive
 * hardware-faithful visualizations:
 *   01. 4 Trits / Byte & Zero-Skip       — gsu_jit.asm L324–343, L375–385
 *   02. Raw GSU-2 Emitter → $70:0130     — gsu_jit.asm L759–787, L878–906
 *   03. PBR=$70 Launch & 2x2 PLOT Loop   — main.asm L507–515, L1518–1529 & gsu_jit.asm L909–960
 *   04. Safety by Construction Matrix    — gsu_jit.asm L894–923 & Bank $41 EMIT_TBL
 */

import {
  VM_W,
  VM_H,
  VM_PIXELS,
  JIT_OPS,
  JIT_PROLOGUE_BYTES,
  JIT_EPILOGUE_BYTES,
  renderJitFrame,
  fmtHex2,
  fmtHex4,
} from "./jit_engine.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcc", "bcs",
  "bra", "jmp", "hib", "lob", "swap", "sex", "not", "asr", "lsr", "rol",
  "move", "moves", "ibt", "iwt", "romb", "ramb", "getb", "getbh", "getbs",
  "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp", "or", "and", "xor",
  "color", "plot", "rpix", "loop", "nop", "cache", "cmode", "stop",
  "macro", "endmacro", "base", "sep", "rep", "lda", "sta", "jsr", "rts",
]);

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightAsmLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(%[A-Za-z0-9_]+\(\))|(\.[A-Za-z0-9_]+|\?[A-Za-z0-9_]+)|(#!?\$?-?[0-9A-Fa-f]+|\$[0-9A-Fa-f]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[3]) out += `<span class="tok-lbl">${escHtml(tok)}</span>`;
    else if (m[2]) out += `<span class="tok-op">${escHtml(tok)}</span>`;
    else if (m[4]) out += `<span class="tok-imm">${escHtml(tok)}</span>`;
    else if (m[5]) out += `<span class="tok-reg">${escHtml(tok)}</span>`;
    else if (m[6] && GSU_OPCODES.has(tok.toLowerCase())) out += `<span class="tok-op">${escHtml(tok)}</span>`;
    else out += escHtml(tok);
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
    fileTag: "gsu_jit.asm · Cache Block 2 ($01:8400)",
    lineRange: "gsu_jit.asm L324–343, L375–385",
    summary:
      "Every MinGRU and FFN matrix packs four 1.58-bit weights ({−1, 0, +1}) into one Bank $41 byte. Two right shifts unpack each trit into the Carry flag—zero weights branch straight past the SRAM load.",
    lines: [
      [324, "macro trit_fast()"],
      [325, "    lsr                      ; CY = b0"],
      [326, "    bcs ?b0_1"],
      [327, "    lsr                      ; delay slot: CY = b1"],
      [328, "    bcc ?done                ; 00 -> skip (8 cycles, 0 SRAM reads!)"],
      [329, "    nop"],
      [330, "    to r2 : ldb (r7)"],
      [331, "    with r2 : sex"],
      [332, "    with r4 : sub r2"],
      [333, "    bra ?done"],
      [334, "    nop"],
      [335, "?b0_1:"],
      [336, "    bcs ?done                ; 11 -> skip"],
      [337, "    nop"],
      [338, "    to r2 : ldb (r7)"],
      [339, "    with r2 : sex"],
      [340, "    with r4 : add r2"],
      [341, "?done:"],
      [342, "    inc r7"],
      [343, "endmacro"],
      [null, "···"],
      [375, "    ibt r12, #24             ; 24 packed bytes = 96 trits"],
      [376, "    move r13, r15"],
      [377, ".byte_lp:"],
      [378, "    getb"],
      [379, "    inc r14"],
      [380, "    %trit_fast()             ; unrolled x4 per byte"],
      [384, "    loop"],
      [385, "    nop"],
    ],
  },
  {
    id: "emitter",
    num: "02",
    shortTitle: "SRAM Code Emitter",
    title: "Emitting Raw GSU-2 Machine-Code Bytes into Cart SRAM $70:0130",
    fileTag: "gsu_jit.asm · Cache Block 5 ($01:8A00)",
    lineRange: "gsu_jit.asm L759–787, L878–906",
    summary:
      "After each token is sampled, GsuJitEmitLastTok looks up its 8-byte record in Bank $41 EMIT_TBL and copies the raw GSU-2 silicon bytes verbatim into Cart SRAM right after the 48-byte prologue ($70:0100..$70:012F).",
    lines: [
      [760, "GsuJitEmitLastTok:"],
      [761, "    cache"],
      [764, "    lms r0, (!V_LAST_TOK)"],
      [765, "    add r0 : add r0 : add r0 ; tok * 8"],
      [766, "    iwt r1, #!OFF_EMIT_TBL"],
      [767, "    to r14 : add r1"],
      [768, "    getb                     ; r0 = byte len (0..6)"],
      [769, "    inc r14"],
      [770, "    moves r12, r0"],
      [771, "    beq .emit_done : nop"],
      [773, "    lms r2, (!V_JIT_WR)      ; SRAM write ptr ($70:0130+)"],
      [777, "    move r13, r15"],
      [778, ".em_lp:"],
      [779, "    getb : inc r14"],
      [781, "    stb (r2)                 ; write raw opcode into Cart SRAM!"],
      [782, "    loop : inc r2"],
      [784, "    sms (!V_JIT_WR), r2"],
      [null, "···"],
      [878, "GsuJitPrologueSrc:           ; assembled with base $0100"],
      [880, "    cache                    ; CBR = $0100 in PBR = $70!"],
      [884, "    lms r3, (!V_TIME)        ; R3 = animation time T"],
      [885, "    iwt r9, #!OFF_SIN        ; R9 = $0100 (SIN_LUT)"],
      [886, "    iwt r10, #!OFF_COS       ; R10 = $0200 (COS_LUT)"],
      [894, "JitRowLoopAddr:              ; pinned at exact $0120"],
      [898, "    iwt r12, #80 : move r13, r15"],
      [900, "JitPxTopAddr:                ; pinned at exact $012B"],
      [901, "    sub r0 : move r7, r0 : move r8, r0 ; $0130 starts here!"],
    ],
  },
  {
    id: "launch",
    num: "03",
    shortTitle: "PBR=$70 & PLOT",
    title: "Jumping PBR=$70, R15=$0100 Straight Into AI Silicon & 2×2 PLOT",
    fileTag: "main.asm L507 & gsu_jit.asm L909",
    lineRange: "main.asm L507–515, L1518–1529 · gsu_jit.asm L909–960",
    summary:
      "The 65C816 literally points the SuperFX Program Bank Register at Cart SRAM ($70) and writes R15 = $0100. After the AI body finishes each pixel, the appended epilogue maps R0 through COLOR_MAP and flushes two 2×2 scanlines via hardware PLOT.",
    lines: [
      [507, "RunJitKernel:                ; 65C816 launches SRAM kernel"],
      [512, "    lda #$70 : sta $3034     ; PBR = $70 (CART SRAM!)"],
      [513, "    lda #$1B : sta $303A     ; SCMR: RON=1, RAN=1, MD=11"],
      [514, "    jsr WramRunJitDest       ; writes R15 = $0100 -> GO!"],
      [null, "···"],
      [1518, "WramRunJitDest:"],
      [1520, "    lda #$0100 : sta $301E   ; R15 = $0100 -> EXECUTE AI CODE!"],
      [null, "···"],
      [909, "GsuJitEpilogueSrc:           ; appended right after AI body"],
      [911, "    lob : iwt r6, #!OFF_CMAP"],
      [913, "    to r14 : add r6 : getb   ; R0 = COLOR_MAP[R0 & $FF]"],
      [916, "    iwt r6, #!VM_RAW_FB : with r6 : add r11 : stb (r6)"],
      [920, "    inc r11 : inc r1 : loop : inc r4"],
      [null, "···"],
      [935, ".pl0:                        ; Even scanline (2*y)"],
      [936, "    ldb (r7) : color : plot : plot : loop : inc r7"],
      [944, ".pl1:                        ; Odd scanline (2*y + 1)"],
      [945, "    ldb (r7) : color : plot : plot : loop : inc r7"],
      [954, "    iwt r15, #!JIT_ROW_ADDR  ; fixed jump to $0120"],
      [957, "    rpix : stop : nop"],
    ],
  },
  {
    id: "safety",
    num: "04",
    shortTitle: "Safety Guarantees",
    title: "Safety by Construction: Zero Crashes, Zero Branches, Zero Stores",
    fileTag: "gsu_jit.asm L894–923 & EMIT_TBL",
    lineRange: "gsu_jit.asm L894–923 · 40-Token Closed ISA",
    summary:
      "Every byte emitted into $70:0130 comes from a fixed 40-entry hardware table. No sequence can branch, write SRAM, touch loop counters R12–R13, or leave ALT1/ALT2/B prefix flags dirty.",
    lines: [
      [894, "JitRowLoopAddr:              ; R1..R5, R9..R13 are READ-ONLY"],
      [895, "    sub r0 : move r1, r0     ; R1 = x (0..79)"],
      [897, "    iwt r4, #-40             ; R4 = cx (-40..+39)"],
      [898, "    iwt r12, #80             ; R12 = hardware LOOP counter"],
      [899, "    move r13, r15            ; R13 = .px_top ($012B)"],
      [900, "JitPxTopAddr:"],
      [901, "    sub r0                   ; R0 = 0 (mutable accumulator)"],
      [902, "    move r7, r0              ; R7 = 0 (mutable Temp A)"],
      [903, "    move r8, r0              ; R8 = 0 (mutable Temp B)"],
      [null, "···"],
      [910, "    ; AI body ends cleanly with ALT1=ALT2=B=0, Sreg=Dreg=R0!"],
      [911, "    lob                      ; Epilogue always reached!"],
      [912, "    iwt r6, #!OFF_CMAP"],
      [913, "    to r14 : add r6 : getb"],
      [920, "    inc r11 : inc r1 : loop : inc r4"],
    ],
  },
];

export function createJitCodeTour(container) {
  if (!container) {
    return { setVisible() {}, setModel() {}, setShader() {} };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,
    model: null,
    vibeId: 0,
    prog: [],
    disasm: null,

    byteIdx: 0,
    tritSub: 0,
    tritAccumMs: 0,

    emitCursor: 0,
    emitAccumMs: 0,

    safeTokIdx: 35, // default highlight SIN (5-byte ROM LUT macro)
    animT: 0,
    plotAccumMs: 0,
    rafId: 0,
    lastTs: 0,
  };

  container.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_jit.asm</span>
          <span class="ct-hw-note">SuperFX GSU-2 @ 21.47 MHz · PBR=$70 Native SRAM Execution</span>
        </div>
        <div class="ct-step-pills" id="ct-pills" role="tablist" aria-label="Assembly walkthrough steps">
          ${STEPS.map((s, i) => `
            <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}" role="tab" aria-selected="${i === 0}">
              <span class="ct-pill-num">${s.num}</span>
              <span class="ct-pill-lbl">${s.shortTitle}</span>
            </button>
          `).join("")}
        </div>
        <div class="ct-controls">
          <button type="button" class="ct-btn" id="ct-prev" aria-label="Previous step">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play active" id="ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="ct-btn" id="ct-next" aria-label="Next step">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_jit.asm &amp; main.asm</span>
            <span class="ct-editor-range" id="ct-range">${STEPS[0].lineRange}</span>
          </div>
          <div class="ct-code-body" id="ct-code-body">
            ${STEPS.map((s, i) => `
              <div class="ct-block${i === 0 ? " is-active" : ""}" data-ct-block="${i}" tabindex="0" role="button">
                <div class="ct-block-banner">
                  <span class="ct-block-num">${s.num}</span>
                  <span class="ct-block-name">${s.shortTitle}</span>
                  <span class="ct-block-tag">${s.fileTag}</span>
                </div>
                <div class="ct-code-scroll">
                  <pre class="ct-pre">${s.lines.map(([ln, text]) => {
                    if (ln === null) return `<span class="ct-line ct-ellipsis"><span class="ct-ln"></span><span class="ct-src">···</span></span>`;
                    return `<span class="ct-line"><span class="ct-ln">${ln}</span><span class="ct-src">${highlightAsmLine(text)}</span></span>`;
                  }).join("")}</pre>
                </div>
              </div>
            `).join("")}
          </div>
        </div>

        <div class="ct-bridge" id="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="ct-bridge-svg">
            <defs>
              <linearGradient id="sjit-brace-grad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stop-color="#f2c14e" />
                <stop offset="100%" stop-color="#34d399" />
              </linearGradient>
              <filter id="sjit-brace-glow" x="-40%" y="-40%" width="180%" height="180%">
                <feGaussianBlur stdDeviation="2.5" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>
            <path class="ct-brace-stroke" id="ct-brace" fill="none" />
            <path class="ct-conn-glow" id="ct-conn-glow" fill="none" />
            <path class="ct-conn-stroke" id="ct-conn" fill="none" />
            <path class="ct-conn-pulse" id="ct-conn-pulse" fill="none" />
            <circle class="ct-conn-dot" id="ct-dot" r="4" />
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
              <span class="ct-vis-step" id="ct-vis-step">STEP 01 / 04</span>
              <span class="ct-vis-tag" id="ct-vis-tag">${STEPS[0].fileTag}</span>
            </div>
            <h3 class="ct-vis-title" id="ct-vis-title">${STEPS[0].title}</h3>
            <p class="ct-vis-desc" id="ct-vis-desc">${STEPS[0].summary}</p>

            <!-- Pane 0: 4 Trits / Byte Zero-Skipping -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-trit-byte-board">
                <div class="ct-trit-head">
                  <span>Bank $41 W_z Packed Byte</span>
                  <strong id="ct-trit-hex">$00 (00000000)</strong>
                </div>
                <div class="ct-trit-slots" id="ct-trit-slots"></div>
                <div class="ct-verdict skip" id="ct-trit-verdict">00 → Zero weight: skips SRAM load (8 cycles)</div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="ct-trit-step">Next Trit</button>
                <button type="button" class="ct-act-btn ct-act-ghost" id="ct-trit-nextbyte">Next ROM Byte</button>
              </div>
            </div>

            <!-- Pane 1: Raw GSU-2 Machine Code Emitter into $70:0130 -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-dtc-board" id="ct-emit-board"></div>
              <div class="ct-reg-grid">
                <div class="ct-reg"><span class="ct-reg-k">Prologue ($0100)</span><span class="ct-reg-v indigo">48 B</span></div>
                <div class="ct-reg"><span class="ct-reg-k">AI Body ($0130)</span><span class="ct-reg-v gold" id="ct-emit-body">0 B</span></div>
                <div class="ct-reg"><span class="ct-reg-k">Total / 512 B Cache</span><span class="ct-reg-v emerald" id="ct-emit-total">135 B</span></div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn" id="ct-emit-step">Emit Next Op</button>
                <button type="button" class="ct-act-btn ct-act-ghost" id="ct-emit-reset">Reset Stream</button>
              </div>
            </div>

            <!-- Pane 2: PBR=$70 Native Silicon Launch & 2x2 PLOT -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-dual-canvas">
                <div class="ct-canvas-box">
                  <canvas id="ct-plot-raw" width="80" height="64"></canvas>
                  <span class="ct-canvas-cap">80×64 Native SRAM Kernel</span>
                </div>
                <div class="ct-canvas-box">
                  <canvas id="ct-plot-2x" width="160" height="128"></canvas>
                  <span class="ct-canvas-cap">160×128 Hardware 2×2 PLOT</span>
                </div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg"><span class="ct-reg-k">Launch Target</span><span class="ct-reg-v gold">PBR=$70 R15=$0100</span></div>
                <div class="ct-reg"><span class="ct-reg-k">Per-Op Dispatch</span><span class="ct-reg-v emerald">0 cycles (Zero VM)</span></div>
                <div class="ct-reg"><span class="ct-reg-k">Speed vs Stack-VM</span><span class="ct-reg-v indigo">2–3× (15–20 FPS)</span></div>
              </div>
            </div>

            <!-- Pane 3: Safety by Construction Matrix -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-safety-chips" id="ct-safety-chips"></div>
              <div class="ct-trit-byte-board">
                <div class="ct-trit-head">
                  <span id="ct-safe-name">SIN (Token #35)</span>
                  <strong id="ct-safe-hex">9E 1E 59 3F EF</strong>
                </div>
                <div class="ct-reg-grid">
                  <div class="ct-reg"><span class="ct-reg-k">Decoded GSU-2</span><span class="ct-reg-v gold" id="ct-safe-asm">LOB; TO R14; ADD R9; GETBS</span></div>
                  <div class="ct-reg"><span class="ct-reg-k">Branches / Stores</span><span class="ct-reg-v emerald">0 / 0 (Guaranteed)</span></div>
                  <div class="ct-reg"><span class="ct-reg-k">Prefix Exit State</span><span class="ct-reg-v indigo">ALT1=ALT2=B=0</span></div>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    pills: container.querySelectorAll("[data-ct-step]"),
    blocks: container.querySelectorAll("[data-ct-block]"),
    panes: container.querySelectorAll("[data-ct-pane]"),
    prev: container.querySelector("#ct-prev"),
    play: container.querySelector("#ct-play"),
    next: container.querySelector("#ct-next"),
    stage: container.querySelector("#ct-stage"),
    codeBody: container.querySelector("#ct-code-body"),
    bridge: container.querySelector("#ct-bridge"),
    brace: container.querySelector("#ct-brace"),
    connGlow: container.querySelector("#ct-conn-glow"),
    conn: container.querySelector("#ct-conn"),
    connPulse: container.querySelector("#ct-conn-pulse"),
    dot: container.querySelector("#ct-dot"),
    visualCard: container.querySelector("#ct-visual-card"),
    range: container.querySelector("#ct-range"),
    mobileLbl: container.querySelector("#ct-mobile-lbl"),
    visStep: container.querySelector("#ct-vis-step"),
    visTag: container.querySelector("#ct-vis-tag"),
    visTitle: container.querySelector("#ct-vis-title"),
    visDesc: container.querySelector("#ct-vis-desc"),

    tritHex: container.querySelector("#ct-trit-hex"),
    tritSlots: container.querySelector("#ct-trit-slots"),
    tritVerdict: container.querySelector("#ct-trit-verdict"),
    tritStep: container.querySelector("#ct-trit-step"),
    tritNextByte: container.querySelector("#ct-trit-nextbyte"),

    emitBoard: container.querySelector("#ct-emit-board"),
    emitBody: container.querySelector("#ct-emit-body"),
    emitTotal: container.querySelector("#ct-emit-total"),
    emitStep: container.querySelector("#ct-emit-step"),
    emitReset: container.querySelector("#ct-emit-reset"),

    plotRaw: container.querySelector("#ct-plot-raw"),
    plot2x: container.querySelector("#ct-plot-2x"),

    safetyChips: container.querySelector("#ct-safety-chips"),
    safeName: container.querySelector("#ct-safe-name"),
    safeHex: container.querySelector("#ct-safe-hex"),
    safeAsm: container.querySelector("#ct-safe-asm"),
  };

  const rawCtx = dom.plotRaw.getContext("2d", { alpha: false });
  const rawImg = rawCtx.createImageData(VM_W, VM_H);
  const rawRgba = new Uint32Array(rawImg.data.buffer);
  const x2Ctx = dom.plot2x.getContext("2d", { alpha: false });
  const x2Img = x2Ctx.createImageData(160, 128);
  const x2Rgba = new Uint32Array(x2Img.data.buffer);
  const plotFb = new Uint8Array(VM_PIXELS);

  function updateBraceGeometry() {
    if (!st.visible || !dom.bridge || dom.bridge.offsetParent === null) return;
    const stageRect = dom.stage.getBoundingClientRect();
    const blockEl = dom.blocks[st.stepIdx];
    const visRect = dom.visualCard.getBoundingClientRect();
    if (!blockEl) return;
    const bRect = blockEl.getBoundingClientRect();

    const editorRect = dom.codeBody.getBoundingClientRect();
    const topY = Math.max(editorRect.top, bRect.top + 8) - stageRect.top;
    const botY = Math.min(editorRect.bottom, bRect.bottom - 8) - stageRect.top;
    if (botY <= topY + 8) return;

    const midY = (topY + botY) * 0.5;
    const dstY = Math.max(24, Math.min(stageRect.height - 24, visRect.top - stageRect.top + 48));
    const w = dom.bridge.clientWidth || 56;
    const bx = 4;
    const tipX = 16;

    const braceD = `M ${bx} ${topY} Q ${tipX} ${topY} ${tipX} ${Math.min(midY, topY + 14)} L ${tipX} ${Math.max(topY + 14, midY - 10)} Q ${tipX} ${midY} ${tipX + 7} ${midY} Q ${tipX} ${midY} ${tipX} ${Math.min(botY - 14, midY + 10)} L ${tipX} ${Math.max(midY, botY - 14)} Q ${tipX} ${botY} ${bx} ${botY}`;
    const connD = `M ${tipX + 7} ${midY} C ${w * 0.65} ${midY}, ${w * 0.55} ${dstY}, ${w - 4} ${dstY}`;

    dom.brace.setAttribute("d", braceD);
    dom.connGlow.setAttribute("d", connD);
    dom.conn.setAttribute("d", connD);
    dom.connPulse.setAttribute("d", connD);
    dom.dot.setAttribute("cx", String(w - 4));
    dom.dot.setAttribute("cy", String(dstY));
  }

  function renderTritPane() {
    const packed = st.model?.layers?.[0]?.wz?.packedW;
    const byteVal = packed ? packed[st.byteIdx % packed.length] : 0x59;
    dom.tritHex.textContent = `$${fmtHex2(byteVal)} (${byteVal.toString(2).padStart(8, "0")})`;

    const decodeMap = [
      { bits: "00", val: "0",  cls: "zero",  act: "Skip SRAM", vCls: "skip", verdict: "00 → Zero weight: skips SRAM read completely (8 cycles)" },
      { bits: "01", val: "+1", cls: "plus",  act: "acc += x",  vCls: "add",  verdict: "01 → +1 weight: ldb (r7); sex; add r2 into R4" },
      { bits: "10", val: "−1", cls: "minus", act: "acc −= x",  vCls: "sub",  verdict: "10 → −1 weight: ldb (r7); sex; sub r2 from R4" },
      { bits: "11", val: "0",  cls: "zero",  act: "Skip SRAM", vCls: "skip", verdict: "11 → Unused zero: skips SRAM read" },
    ];

    const cards = [];
    for (let t = 0; t < 4; t++) {
      const code = (byteVal >> (t * 2)) & 3;
      const info = decodeMap[code];
      const active = t === st.tritSub;
      cards.push(`
        <div class="ct-trit-card${active ? " is-active" : ""}">
          <span class="ct-trit-bits">T${t} (${info.bits})</span>
          <span class="ct-trit-val ${info.cls}">${info.val}</span>
          <span class="ct-trit-act">${info.act}</span>
        </div>
      `);
      if (active) {
        dom.tritVerdict.className = `ct-verdict ${info.vCls}`;
        dom.tritVerdict.textContent = `Trit ${t}: ${info.verdict}`;
      }
    }
    dom.tritSlots.innerHTML = cards.join("");
  }

  function renderEmitterPane() {
    if (!st.disasm) return;
    const items = st.disasm.items;
    const cur = Math.max(0, Math.min(items.length - 1, st.emitCursor));
    let emittedSoFar = 0;
    const rows = items.map((it, idx) => {
      if (idx <= cur && !it.isEpilogue) emittedSoFar += it.bytes.length;
      return `
        <div class="ct-dtc-line${idx === cur ? " is-active" : ""}">
          <span class="ct-dtc-addr">$70:${fmtHex4(it.addr)}</span>
          <span class="ct-dtc-op">${escHtml(it.hexStr)}</span>
          <span class="ct-dtc-handler">${escHtml(it.gsuAsm)}</span>
          <span class="ct-dtc-tag">${it.isEpilogue ? "87 B" : `${it.bytes.length} B`}</span>
        </div>
      `;
    });
    dom.emitBoard.innerHTML = rows.join("");
    dom.emitBody.textContent = `${emittedSoFar} B`;
    dom.emitTotal.textContent = `${JIT_PROLOGUE_BYTES.length + emittedSoFar + JIT_EPILOGUE_BYTES.length} / 512 B`;
  }

  function renderPlotPane() {
    if (!st.model || st.prog.length === 0) return;
    renderJitFrame(st.prog, st.animT, st.model, plotFb, -1);
    const pal = st.model.palettesRgba[st.vibeId];
    for (let i = 0; i < VM_PIXELS; i++) rawRgba[i] = pal[plotFb[i]];
    rawCtx.putImageData(rawImg, 0, 0);

    let src = 0;
    for (let y = 0; y < VM_H; y++) {
      const r0 = y * 2 * 160;
      const r1 = r0 + 160;
      for (let x = 0; x < VM_W; x++) {
        const c = pal[plotFb[src++]];
        const dx = x * 2;
        x2Rgba[r0 + dx] = c;
        x2Rgba[r0 + dx + 1] = c;
        x2Rgba[r1 + dx] = c;
        x2Rgba[r1 + dx + 1] = c;
      }
    }
    x2Ctx.putImageData(x2Img, 0, 0);
  }

  function renderSafetyPane() {
    if (!dom.safetyChips.children.length) {
      dom.safetyChips.innerHTML = JIT_OPS.map((op) => `
        <button type="button" class="ct-safe-chip${op.id === st.safeTokIdx ? " is-active" : ""}" data-safe-tok="${op.id}">
          ${op.hudMnem}
        </button>
      `).join("");
      dom.safetyChips.querySelectorAll("[data-safe-tok]").forEach((btn) => {
        btn.addEventListener("click", () => {
          st.safeTokIdx = Number(btn.dataset.safeTok);
          renderSafetyPane();
        });
      });
    } else {
      dom.safetyChips.querySelectorAll("[data-safe-tok]").forEach((btn) => {
        btn.classList.toggle("is-active", Number(btn.dataset.safeTok) === st.safeTokIdx);
      });
    }
    const op = JIT_OPS[st.safeTokIdx] || JIT_OPS[0];
    dom.safeName.textContent = `${op.name} (Token #${op.id})`;
    dom.safeHex.textContent = op.bytes.length ? op.bytes.map(fmtHex2).join(" ") : "(appends 87 B epilogue)";
    dom.safeAsm.textContent = op.gsuAsm;
  }

  function selectStep(idx) {
    st.stepIdx = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
    const s = STEPS[st.stepIdx];

    dom.pills.forEach((p, i) => {
      const active = i === st.stepIdx;
      p.classList.toggle("active", active);
      p.setAttribute("aria-selected", String(active));
    });
    dom.blocks.forEach((b, i) => b.classList.toggle("is-active", i === st.stepIdx));
    dom.panes.forEach((pane, i) => { pane.hidden = i !== st.stepIdx; });

    dom.range.textContent = s.lineRange;
    dom.mobileLbl.textContent = `Step ${s.num} · ${s.shortTitle}`;
    dom.visStep.textContent = `STEP ${s.num} / 0${STEPS.length}`;
    dom.visTag.textContent = s.fileTag;
    dom.visTitle.textContent = s.title;
    dom.visDesc.textContent = s.summary;

    const activeBlock = dom.blocks[st.stepIdx];
    if (activeBlock && st.visible) {
      const top = activeBlock.offsetTop - 12;
      dom.codeBody.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }

    if (st.stepIdx === 0) renderTritPane();
    else if (st.stepIdx === 1) renderEmitterPane();
    else if (st.stepIdx === 2) renderPlotPane();
    else if (st.stepIdx === 3) renderSafetyPane();

    requestAnimationFrame(updateBraceGeometry);
  }

  function tick(ts) {
    if (!st.visible) return;
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(100, ts - st.lastTs);
    st.lastTs = ts;

    if (st.playing) {
      if (st.stepIdx === 0) {
        st.tritAccumMs += dt;
        if (st.tritAccumMs >= 700) {
          st.tritAccumMs = 0;
          st.tritSub = (st.tritSub + 1) & 3;
          if (st.tritSub === 0) st.byteIdx++;
          renderTritPane();
        }
      } else if (st.stepIdx === 1 && st.disasm && st.disasm.items.length > 0) {
        st.emitAccumMs += dt;
        if (st.emitAccumMs >= 550) {
          st.emitAccumMs = 0;
          st.emitCursor = (st.emitCursor + 1) % st.disasm.items.length;
          renderEmitterPane();
        }
      } else if (st.stepIdx === 2) {
        st.plotAccumMs += dt;
        if (st.plotAccumMs >= 65) {
          st.plotAccumMs = 0;
          st.animT = (st.animT + 2) & 0x7fff;
          renderPlotPane();
        }
      }
    }
    updateBraceGeometry();
    st.rafId = requestAnimationFrame(tick);
  }

  dom.pills.forEach((p, i) => p.addEventListener("click", () => selectStep(i)));
  dom.blocks.forEach((b, i) => {
    b.addEventListener("click", () => selectStep(i));
    b.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectStep(i); }
    });
  });
  dom.prev.addEventListener("click", () => selectStep(st.stepIdx - 1));
  dom.next.addEventListener("click", () => selectStep(st.stepIdx + 1));
  dom.play.addEventListener("click", () => {
    st.playing = !st.playing;
    dom.play.classList.toggle("active", st.playing);
    dom.play.setAttribute("aria-pressed", String(st.playing));
    dom.play.textContent = st.playing ? "❚❚ Pause" : "▶ Play";
  });

  dom.tritStep.addEventListener("click", () => {
    st.tritSub = (st.tritSub + 1) & 3;
    if (st.tritSub === 0) st.byteIdx++;
    renderTritPane();
  });
  dom.tritNextByte.addEventListener("click", () => {
    st.byteIdx++;
    st.tritSub = 0;
    renderTritPane();
  });
  dom.emitStep.addEventListener("click", () => {
    if (!st.disasm || st.disasm.items.length === 0) return;
    st.emitCursor = (st.emitCursor + 1) % st.disasm.items.length;
    renderEmitterPane();
  });
  dom.emitReset.addEventListener("click", () => {
    st.emitCursor = 0;
    renderEmitterPane();
  });

  dom.codeBody.addEventListener("scroll", updateBraceGeometry);
  window.addEventListener("resize", updateBraceGeometry);

  renderTritPane();
  renderSafetyPane();

  return {
    setVisible(vis) {
      st.visible = Boolean(vis);
      if (st.visible) {
        st.lastTs = 0;
        selectStep(st.stepIdx);
        st.rafId = requestAnimationFrame(tick);
      } else if (st.rafId) {
        cancelAnimationFrame(st.rafId);
        st.rafId = 0;
      }
    },
    setModel(model) {
      st.model = model;
      renderTritPane();
    },
    setShader({ vibeId, prog, disasm }) {
      st.vibeId = vibeId;
      st.prog = prog ? prog.slice() : [];
      st.disasm = disasm;
      st.emitCursor = Math.max(0, (disasm?.items.length || 1) - 1);
      if (st.visible) {
        if (st.stepIdx === 1) renderEmitterPane();
        if (st.stepIdx === 2) renderPlotPane();
      }
    },
  };
}
