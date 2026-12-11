/**
 * Interactive 3-CPU Assembly Walkthrough for SNES AI Symphony (v2) with
 * verbatim excerpts and exact line numbers from:
 *   01. SuperFX GSU-2 — 1.58-Bit Ternary MatVec & Slot-Sliced LM Head (rom/src/gsu_music.asm)
 *   02. SuperFX GSU-2 — Engine B Formant Synth & Filter-1 BRR Encoder (rom/src/gsu_music.asm)
 *   03. SuperFX GSU-2 — 3-Token Macro-Arc Prefix & Top-8 LFSR Sampler (rom/src/gsu_music.asm)
 *   04. Ricoh 65C816  — Dual-Stream IPC: 72 B AI BRR + 32 B Bar       (rom/src/main.asm)
 *   05. Sony SPC700   — Expressive Vibrato/Slide & Voice 4 AI Choir   (rom/src/spc_driver.asm)
 */

import {
  TEMP_NAMES,
  TEMP_VALUES,
  STYLE_INFO,
  AI_TIMBRE_META,
  synthAiBrrPatch,
  decodeBrr,
} from "./music_engine.js";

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
  // Sony SPC700
  "mov", "movw", "addw", "cmpw", "cbne", "dbnz", "set1", "clr1", "bbc", "bbs", "ret", "call",
  "clrc", "setc", "mul",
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
    id: "gsu_mingru",
    num: "01",
    shortTitle: "SuperFX MinGRU",
    file: "rom/src/gsu_music.asm",
    title: "Single-Bank 1.58-Bit Ternary Dot & Slot-Sliced 30-Token LM Head",
    blockTag: "CPU 1 · SuperFX GSU-2 (21.47 MHz) · Bank $41",
    lineRange: "Lines 467–492 · 218–249",
    summary:
      "All 22,006 bytes of weights, LUTs, and formant tables live in linear ROM Bank $41 with zero bank crossings. Each byte unpacks 4 ternary trits with zero-skips, scales via single-cycle FMULT; ROL, and slices the 96-row LM_HEAD down to each slot's valid [lo..hi] window, cutting output matvec work by 84%.",
    lines: [
      [467, ".row_lp:"],
      [468, "    move r14, r9"],
      [469, "    move r7, r10"],
      [470, "    with r4 : sub r4"],
      [471, "    ibt r12, #16             ; K = 64 = 16 packed bytes (4 trits/byte)!"],
      [472, "    move r13, r15"],
      [473, ".byte_lp:"],
      [474, "    getb"],
      [475, "    inc r14"],
      [476, "    %trit_fast()"],
      [477, "    %trit_fast()"],
      [478, "    %trit_fast()"],
      [479, "    %trit_fast()"],
      [480, "    loop"],
      [481, "    nop"],
      [489, "    from r4 : fmult"],
      [490, "    rol"],
      [491, "    add r1"],
      [null, "···"],
      [218, "    ; 4b. Load (lo, hi) = SLOT_BOUNDS[pos] from Bank $41:$00C0"],
      [219, "    lms r0, (!V_POS)"],
      [220, "    add r0                   ; pos * 2"],
      [221, "    iwt r1, #!OFF_SLOTS"],
      [222, "    to r14 : add r1"],
      [223, "    to r2 : getb             ; r2 = lo"],
      [224, "    inc r14"],
      [225, "    to r3 : getb             ; r3 = hi"],
    ],
  },
  {
    id: "gsu_brr",
    num: "02",
    shortTitle: "Live BRR Synth",
    file: "rom/src/gsu_music.asm",
    title: "Engine B: On-Chip Formant Wave Synthesis & Sony BRR Encoder",
    blockTag: "CPU 1 · SuperFX GSU-2 · Blocks 6–9 (~2 ms/bar)",
    lineRange: "Lines 888–910 · 1142–1193",
    summary:
      "Immediately after composing Bar N+1, the SuperFX synthesizes a breathing 128-sample harmonic wave for the chosen vocal/FM timbre and encodes it into 72 bytes of Sony BRR: Filter 0 on Block 0 for click-free loop entry, followed by 16-bit L1 shift search across Filter 1 on Blocks 1–7.",
    lines: [
      [888, ".harm_lp:"],
      [889, "    ; phase = (phase + i) & 127"],
      [890, "    from r5 : add r7"],
      [891, "    iwt r1, #127"],
      [892, "    and r1"],
      [893, "    move r5, r0"],
      [894, "    to r14 : add r10         ; R14 = OFF_SIN128 + phase"],
      [895, "    to r6 : getbs            ; r6 = SIN128[phase] (-127..127)"],
      [896, "    ldw (r3)                 ; r0 = w[j] (-127..127)"],
      [898, "    mult r6                  ; r0 = signed 8x8 -> int16 product p_j"],
      [899, "    to r2 : asr              ; r2 = p_j >> 1, CY = p_j & 1"],
      [904, "    with r4 : add r2         ; r4 += p_j >> 1"],
      [null, "···"],
      [1142, ".m_lp:"],
      [1143, "    ; pred = cur_old1 + ((-cur_old1) >> 4) -> r5"],
      [1144, "    sub r0 : sub r4"],
      [1145, "    asr : asr : asr : asr"],
      [1146, "    add r4"],
      [1147, "    move r5, r0              ; r5 = pred"],
      [1152, "    from r6 : sub r5         ; r0 = x - pred"],
      [1153, "    lms r1, (!V_HALF)"],
      [1154, "    to r2 : add r1           ; r2 = diff + half"],
      [1190, "    ; dec = pred + delta -> r4"],
      [1191, "    from r5 : add r2"],
      [1192, "    move r4, r0"],
    ],
  },
  {
    id: "gsu_arc",
    num: "03",
    shortTitle: "Arc & Sampler",
    file: "rom/src/gsu_music.asm",
    title: "3-Token Macro Song Arc Prefix & 4-Temp Top-8 LFSR Sampler",
    blockTag: "CPU 1 · SuperFX GSU-2 · Cart SRAM $70:0200",
    lineRange: "Lines 186–212 · 747–763",
    summary:
      "The 128-byte MinGRU state h[2][64] never clears between bars. Each bar feeds <STYLE>, <SECTION> (Intro/Verse/Chorus/Bridge), and <PHRASE_POS>, samples 30 tokens via 4 page-aligned temperature EXP_LUTS and a 16-bit Galois LFSR (0xB400), and commits the final expression token back into h.",
    lines: [
      [186, "    ; 2. Step 0: Bar Conditioning Prefix 0 (<STYLE_id> = 96 + (M_STYLE & 7))"],
      [187, "    lms r0, (!M_STYLE)"],
      [188, "    ibt r1, #7 : and r1"],
      [190, "    ibt r1, #96 : add r1"],
      [192, "    sms (!V_CUR_TOK), r0"],
      [193, "    %gsu_call(GsuForwardLayers)"],
      [195, "    ; 3. Step 1: Bar Conditioning Prefix 1 (<SECTION_id> = 104 + (M_SECTION & 3))"],
      [196, "    lms r0, (!M_SECTION)"],
      [197, "    ibt r1, #3 : and r1"],
      [199, "    ibt r1, #104 : add r1"],
      [201, "    sms (!V_CUR_TOK), r0"],
      [202, "    %gsu_call(GsuForwardLayers)"],
      [null, "···"],
      [747, "    ; 4. Advance 16-bit Galois LFSR once: poly $B400"],
      [748, "    lms r0, (!M_RNG)"],
      [749, "    lsr"],
      [750, "    bcc .lfsr_ok"],
      [751, "    nop"],
      [752, "    iwt r1, #$B400"],
      [753, "    xor r1"],
      [754, ".lfsr_ok:"],
      [755, "    sms (!M_RNG), r0"],
      [758, "    lob : move r6, r5 : umult r6 : hib"],
    ],
  },
  {
    id: "cpu_ipc",
    num: "04",
    shortTitle: "65C816 IPC",
    file: "rom/src/main.asm",
    title: "WRAM-Resident Dual-Stream IPC: 72 B AI BRR + 32 B Bar Packet",
    blockTag: "CPU 2 · Ricoh 5A22 65C816 (3.58 MHz) · WRAM $7E:0200",
    lineRange: "Lines 1290–1345",
    summary:
      "Because SuperFX holds the ROM bus while composing, the 65C816 main loop executes cleanly out of WRAM at 60 FPS. Once SuperFX finishes, it uploads the 72-byte vocal BRR patch in 24 three-byte bursts directly into ARAM SRCN 30 ($1300) or 31 ($1380), followed by the 32-byte bar buffer.",
    lines: [
      [1290, "WramUploadNextBarAndBrr:"],
      [1291, "    rep #$30"],
      [1292, "    pha                      ; save CMD ($02 or $03)"],
      [1293, "    cmp #$0002"],
      [1294, "    beq .use_slot_a"],
      [1296, "    sep #$20 : lda #31 : sta !NEXT_BAR_BUF+31"],
      [1297, "    rep #$20 : lda #$1380 : sta !BULK_DST"],
      [1298, "    bra .send_brr"],
      [1299, ".use_slot_a:"],
      [1301, "    sep #$20 : lda #30 : sta !NEXT_BAR_BUF+31"],
      [1302, "    rep #$20 : lda #$1300 : sta !BULK_DST"],
      [1304, ".send_brr:"],
      [1307, "    lda #$05        : sta $2141"],
      [1308, "    lda !BULK_DST   : sta $2142"],
      [1309, "    lda !BULK_DST+1 : sta $2143"],
      [1310, "    jsr WramIpcCommit"],
      [1312, "    lda #24 : sta $2141      ; 24 triplets = 72 bytes exact!"],
      [1318, ".brr_lp:"],
      [1320, "    lda !NEXT_BRR_BUF,x   : sta $2141"],
      [1321, "    lda !NEXT_BRR_BUF+1,x : sta $2142"],
      [1322, "    lda !NEXT_BRR_BUF+2,x : sta $2143"],
      [1323, "    jsr WramIpcCommit"],
      [1325, "    cpx.w #72 : bne .brr_lp"],
    ],
  },
  {
    id: "spc_sdsp",
    num: "05",
    shortTitle: "SPC700 S-DSP",
    file: "rom/src/spc_driver.asm",
    title: "250 Hz Expressive Vibrato/Slide & Live Voice 4 AI BRR Choir",
    blockTag: "CPU 3 · Sony SPC700 + S-DSP (32 kHz) · 64 KB ARAM",
    lineRange: "Lines 556–586 · 630–653 · 1176–1224",
    summary:
      "Timer 0 clocks 4.0 ms ticks inside 64 KB ARAM, driving smooth exponential portamento slides, delayed 5.2 Hz pitch vibrato, 16th-note grace runs, and Voice 4 live AI vocal choir swells (SRCN 30/31 at 250 Hz native rate = SDSP_PITCH << 1) through the 8-tap stereo FIR echo.",
    lines: [
      [556, "    ; 2. Smooth 16th-Note Portamento Slide (LEAD_EXPR == 3: SLIDE_SWELL)"],
      [557, "    mov a, !ZP_SLIDE_ACT : beq .ue_chk_grace"],
      [563, "    ; cur += (tgt - cur) >> 2 (16-bit signed diff)"],
      [565, "    mov a, !ZP_LEAD_TGT_L : sbc a, !ZP_LEAD_CUR_L : mov !ZP_TMP0, a"],
      [566, "    mov a, !ZP_LEAD_TGT_H : sbc a, !ZP_LEAD_CUR_H : mov !ZP_TMP1, a"],
      [584, "    mov $f2, #$02 : mov $f3, !ZP_LEAD_CUR_L"],
      [585, "    mov $f2, #$03 : mov $f3, !ZP_LEAD_CUR_H"],
      [null, "···"],
      [630, "    ; 4. Delayed ~5.5 Hz Expressive Vibrato LFO (LEAD_EXPR == 1: VIBRATO)"],
      [634, "    mov a, !ZP_LEAD_AGE : cmp a, #14 : bcc .ue_ret_fast"],
      [646, "    mov a, !VIB_LUT+x            ; signed int8 (-22..+22)"],
      [652, "    mov y, !ZP_LEAD_TGT_H : mul ya ; pitch-proportional +-18 cents!"],
      [null, "···"],
      [1176, "    ; Trigger live SuperFX-forged 72-byte BRR patch (SRCN 30 or 31)"],
      [1178, "    mov !ZP_VOICE_REG, #$40      ; Voice 4"],
      [1179, "    mov !ZP_SRCN, !ZP_AI_SRCN"],
      [1216, "    mov a, !SDSP_PITCH+x : asl a : mov !ZP_PITCH_L, a"],
      [1219, "    mov a, !SDSP_PITCH+1+x : rol a : mov !ZP_PITCH_H, a"],
      [1222, "    call ProgramVoiceCommon"],
      [1223, "    or !ZP_KON_MASK, #$10"],
    ],
  },
];

export function createMusicCodeTour(model) {
  const root = document.getElementById("code-tour-root");
  if (!root) return { setActiveBar() {}, setVisible() {} };

  root.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge" id="ct-file-badge">${STEPS[0].file}</span>
          <span class="ct-hw-note">3-CPU Parallel Symphony: SuperFX Engine A + Engine B + 65C816 WRAM + SPC700 S-DSP</span>
        </div>
        <div class="ct-step-pills" id="ct-step-pills" role="tablist" aria-label="Assembly walkthrough steps">
          ${STEPS.map(
            (s, i) => `
              <button type="button" class="ct-pill${i === 0 ? " active" : ""}" data-ct-step="${i}" role="tab" aria-selected="${i === 0 ? "true" : "false"}">
                <span class="ct-pill-num">${s.num}</span>
                <span>${s.shortTitle}</span>
              </button>
            `
          ).join("")}
        </div>
      </div>

      <div class="ct-stage" id="ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots" aria-hidden="true"><span></span><span></span><span></span></span>
            <span class="ct-editor-path" id="ct-editor-path">${STEPS[0].file}</span>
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
                          : `<span class="ct-line"><span class="ct-ln">${String(ln).padStart(4, " ")}</span><span class="ct-src">${highlightAsmLine(txt)}</span></span>`
                      )
                      .join("")}</pre>
                  </div>
                </div>
              `
            ).join("")}
          </div>
        </div>

        <div class="ct-bridge" id="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="smus-brace-grad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stop-color="#f2c14e" />
                <stop offset="100%" stop-color="#e879f9" />
              </linearGradient>
              <filter id="smus-brace-glow" x="-40%" y="-40%" width="180%" height="180%">
                <feGaussianBlur stdDeviation="2.4" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>
            <path class="ct-brace-stroke" id="ct-brace-path" fill="none" />
            <path class="ct-conn-glow" id="ct-conn-glow" fill="none" />
            <path class="ct-conn-stroke" id="ct-conn-path" fill="none" />
            <path class="ct-conn-pulse" id="ct-conn-pulse" fill="none" />
            <circle class="ct-conn-dot" id="ct-conn-dot" r="4" cx="50" cy="120" />
          </svg>
        </div>

        <div class="ct-mobile-link" aria-hidden="true">
          <span class="ct-mobile-link-line"></span>
          <span>Live Hardware View</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="ct-vis-step">STEP 01 / 05</span>
              <span class="ct-vis-tag" id="ct-vis-tag">${STEPS[0].blockTag}</span>
            </div>
            <h4 class="ct-vis-title" id="ct-vis-title">${STEPS[0].title}</h4>
            <p class="ct-vis-desc" id="ct-vis-desc">${STEPS[0].summary}</p>

            <!-- Pane 0: Slot-Sliced 96-Row LM_HEAD -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-box">
                <canvas id="ct-slot-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">Slot-sliced LM_HEAD scores 456 rows/bar instead of 2,880 (84% less output compute)</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">ROM Model</div><div class="ct-reg-v gold">21.5 KB</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">MACs / Bar</div><div class="ct-reg-v cyan">1.38M</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">SuperFX Bar</div><div class="ct-reg-v emerald">~1.15 s</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Bank Cross</div><div class="ct-reg-v">0 ($41)</div></div>
              </div>
            </div>

            <!-- Pane 1: Engine B On-Chip BRR Synthesizer -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-act-row" id="ct-brr-btns">
                ${AI_TIMBRE_META.slice(0, 6).map(
                  (t, idx) => `<button type="button" class="ct-act-btn${idx === 0 ? " active" : ""}" data-ct-brr="${t.id}">${t.name}</button>`
                ).join("")}
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-brr-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">128-sample formant wave encoded live into 8 Sony BRR blocks (Filter 0 @ Blk 0, Filter 1 @ Blk 1–7)</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">Patch Size</div><div class="ct-reg-v magenta">72 Bytes</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Synth Time</div><div class="ct-reg-v emerald">~2 ms</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Loop Drift</div><div class="ct-reg-v cyan">0 samps</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">ARAM Slots</div><div class="ct-reg-v gold">SRCN 30/31</div></div>
              </div>
            </div>

            <!-- Pane 2: Interactive 4-Temperature Top-8 Sampler -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-act-row" id="ct-temp-btns">
                ${TEMP_NAMES.map(
                  (t, idx) => `<button type="button" class="ct-act-btn${idx === 1 ? " active" : ""}" data-ct-temp="${idx}">${t} (${TEMP_VALUES[idx]})</button>`
                ).join("")}
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-temp-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">EXP_LUTS[temp][max_logit − logit] shapes Top-8 probabilities without floats or division</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">Memory h</div><div class="ct-reg-v emerald">128 B</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Arc Length</div><div class="ct-reg-v magenta">16 Bars</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">LFSR Poly</div><div class="ct-reg-v gold">0xB400</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Tail Commit</div><div class="ct-reg-v">EXPR_B3</div></div>
              </div>
            </div>

            <!-- Pane 3: Live 30-Byte Bar Packet + 72 B BRR IPC -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-ipc-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">Live 30-token bar packet + 72 B AI BRR streamed from WRAM across $2140–$2143</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">Bar Packet</div><div class="ct-reg-v gold">32 Bytes</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">AI BRR Burst</div><div class="ct-reg-v magenta">24×3 B</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Transfer</div><div class="ct-reg-v emerald">&lt; 0.9 ms</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">HUD Rate</div><div class="ct-reg-v cyan">60.0 FPS</div></div>
              </div>
            </div>

            <!-- Pane 4: SPC700 8-Voice S-DSP & Stereo FIR Echo Registers -->
            <div class="ct-pane" data-ct-pane="4" hidden>
              <div class="ct-act-row" id="ct-style-btns">
                ${[0, 1, 2, 3, 4, 7].map(
                  (sid, idx) => `<button type="button" class="ct-act-btn${idx === 0 ? " active" : ""}" data-ct-style="${sid}">${STYLE_INFO[sid].name}</button>`
                ).join("")}
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-sdsp-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">8-Voice Sony S-DSP assignment (Voice 4 = Live AI BRR Choir) + per-style FIR Echo</div>
              </div>
              <div class="ct-reg-grid" id="ct-sdsp-regs"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  let activeStep = 0;
  let selBrr = 0;
  let selTemp = 1;
  let selStyle = 0;
  let latestBar = null;

  const pills = Array.from(root.querySelectorAll("[data-ct-step]"));
  const blocks = Array.from(root.querySelectorAll("[data-ct-block]"));
  const panes = Array.from(root.querySelectorAll("[data-ct-pane]"));
  const fileBadge = root.querySelector("#ct-file-badge");
  const editorPath = root.querySelector("#ct-editor-path");
  const editorRange = root.querySelector("#ct-editor-range");
  const visStep = root.querySelector("#ct-vis-step");
  const visTag = root.querySelector("#ct-vis-tag");
  const visTitle = root.querySelector("#ct-vis-title");
  const visDesc = root.querySelector("#ct-vis-desc");
  const stageEl = root.querySelector("#ct-stage");
  const bridgeSvg = root.querySelector("#ct-bridge-svg");
  const bracePath = root.querySelector("#ct-brace-path");
  const connPath = root.querySelector("#ct-conn-path");
  const connGlow = root.querySelector("#ct-conn-glow");
  const connPulse = root.querySelector("#ct-conn-pulse");
  const connDot = root.querySelector("#ct-conn-dot");
  const visualCard = root.querySelector("#ct-visual-card");

  function updateBridge() {
    if (!stageEl || !bridgeSvg || !visualCard) return;
    const activeBlock = blocks[activeStep];
    const codeBody = root.querySelector("#ct-code-body");
    if (!activeBlock || !codeBody) return;
    const stRect = stageEl.getBoundingClientRect();
    const bRect = activeBlock.getBoundingClientRect();
    const cRect = codeBody.getBoundingClientRect();
    const vRect = visualCard.getBoundingClientRect();
    if (stRect.width < 10 || bRect.height < 4) return;

    const svgRect = bridgeSvg.getBoundingClientRect();
    const minY = Math.max(8, cRect.top - svgRect.top + 6);
    const maxY = Math.min(svgRect.height - 8, cRect.bottom - svgRect.top - 6);
    const rawTop = bRect.top - svgRect.top + 8;
    const rawBot = bRect.bottom - svgRect.top - 8;
    const yTop = Math.max(minY, Math.min(maxY - 24, rawTop));
    const yBot = Math.max(yTop + 20, Math.min(maxY, rawBot));
    const yMid = (yTop + yBot) / 2;
    const targetY = Math.max(24, Math.min(svgRect.height - 24, vRect.top - svgRect.top + 68));
    const w = Math.max(40, svgRect.width);

    const bx = 4;
    const tipX = 18;
    const r = Math.min(10, (yBot - yTop) / 4);
    const dBrace = `M ${bx} ${yTop} Q ${bx + r} ${yTop} ${bx + r} ${yTop + r} L ${bx + r} ${yMid - r} Q ${bx + r} ${yMid} ${tipX} ${yMid} Q ${bx + r} ${yMid} ${bx + r} ${yMid + r} L ${bx + r} ${yBot - r} Q ${bx + r} ${yBot} ${bx} ${yBot}`;
    const dConn = `M ${tipX} ${yMid} C ${w * 0.55} ${yMid}, ${w * 0.48} ${targetY}, ${w - 4} ${targetY}`;

    bracePath.setAttribute("d", dBrace);
    connPath.setAttribute("d", dConn);
    connGlow.setAttribute("d", dConn);
    connPulse.setAttribute("d", dConn);
    connDot.setAttribute("cx", String(w - 4));
    connDot.setAttribute("cy", String(targetY));
  }

  function drawPane0() {
    const c = root.querySelector("#ct-slot-canvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    const w = c.width;
    const h = c.height;
    ctx.fillStyle = "#090c14";
    ctx.fillRect(0, 0, w, h);

    const groups = [
      { label: "CHD×2", rows: 16, col: "#34d399" },
      { label: "ARP", rows: 8, col: "#20e8f8" },
      { label: "VOX×2", rows: 8, col: "#e879f9" },
      { label: "DRM×4", rows: 8, col: "#fb7185" },
      { label: "BSS×8", rows: 16, col: "#f2c14e" },
      { label: "LD×8", rows: 28, col: "#38bdf8" },
      { label: "EXP×4", rows: 4, col: "#a78bfa" },
    ];
    const barW = (w - 20) / groups.length;
    ctx.font = "600 8.5px ui-monospace, Menlo, monospace";

    groups.forEach((g, idx) => {
      const x = 10 + idx * barW + 3;
      const bw = barW - 6;
      const fullH = 92;
      const activeH = Math.max(7, (g.rows / 96) * fullH);
      const y0 = 18;

      ctx.fillStyle = "rgba(255,255,255,0.04)";
      ctx.strokeStyle = "rgba(255,255,255,0.12)";
      ctx.strokeRect(x, y0, bw, fullH);
      ctx.fillRect(x, y0, bw, fullH);

      ctx.fillStyle = g.col;
      ctx.fillRect(x + 1, y0 + fullH - activeH, bw - 2, activeH);

      ctx.fillStyle = "#eef1f6";
      ctx.fillText(`${g.rows}/96`, x + 3, y0 + fullH - activeH - 4);
      ctx.fillStyle = "#98a2b3";
      ctx.fillText(g.label, x + 2, y0 + fullH + 16);
    });
  }

  function drawPane1() {
    const c = root.querySelector("#ct-brr-canvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    const w = c.width;
    const h = c.height;
    ctx.fillStyle = "#090c14";
    ctx.fillRect(0, 0, w, h);

    const brr = synthAiBrrPatch(model, selBrr, 0);
    const pcm = decodeBrr(brr);

    ctx.strokeStyle = "rgba(255,255,255,0.08)";
    ctx.beginPath();
    ctx.moveTo(0, 74);
    ctx.lineTo(w, 74);
    ctx.stroke();

    // 8 BRR block columns
    const blkW = w / 8;
    ctx.font = "600 8px ui-monospace, Menlo, monospace";
    for (let b = 0; b < 8; b++) {
      const hdr = brr[b * 9];
      const bx = b * blkW;
      ctx.strokeStyle = "rgba(255,255,255,0.06)";
      ctx.strokeRect(bx, 20, blkW, 108);
      ctx.fillStyle = b === 0 ? "#34d399" : "#98a2b3";
      ctx.fillText(b === 0 ? "F0" : "F1", bx + 4, 14);
      ctx.fillStyle = "#e879f9";
      ctx.fillText(`$${hdr.toString(16).toUpperCase().padStart(2, "0")}`, bx + 4, 140);
    }

    ctx.beginPath();
    for (let i = 0; i < 128; i++) {
      const x = (i / 127) * w;
      const y = 74 - (pcm[i] / 15500) * 46;
      if (i === 0) ctx.moveTo(x, y);
      else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = "#e879f9";
    ctx.lineWidth = 2;
    ctx.stroke();
  }

  function drawPane2() {
    const c = root.querySelector("#ct-temp-canvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    const w = c.width;
    const h = c.height;
    ctx.fillStyle = "#090c14";
    ctx.fillRect(0, 0, w, h);

    const sampleDiffs = [0, 3, 6, 10, 15, 21, 28, 36];
    const labels = ["C5", "G4", "E5", "A4", "D5", "F5", "B4", "HOLD"];
    const lut = model.expLuts[selTemp];
    const weights = sampleDiffs.map((d) => lut[d]);
    const sum = weights.reduce((a, b) => a + b, 0) || 1;

    const padL = 18;
    const colW = (w - 36) / 8;
    ctx.font = "600 9.5px ui-monospace, Menlo, monospace";

    weights.forEach((wt, i) => {
      const prob = wt / sum;
      const bh = Math.max(4, prob * 94);
      const x = padL + i * colW + 4;
      const y = 116 - bh;
      ctx.fillStyle = i === 0 ? "#f2c14e" : i < 3 ? "#20e8f8" : "#8b80f9";
      ctx.fillRect(x, y, colW - 8, bh);

      ctx.fillStyle = "#eef1f6";
      ctx.fillText(`${Math.round(prob * 100)}%`, x + 1, y - 4);
      ctx.fillStyle = "#98a2b3";
      ctx.fillText(labels[i], x + 2, 134);
    });
  }

  function drawPane3() {
    const c = root.querySelector("#ct-ipc-canvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    const w = c.width;
    const h = c.height;
    ctx.fillStyle = "#090c14";
    ctx.fillRect(0, 0, w, h);

    const tokens = latestBar
      ? latestBar.tokens
      : [0, 14, 17, 25, 28, 37, 42, 43, 42, 43, 58, 48, 53, 58, 57, 48, 60, 54, 83, 64, 81, 83, 86, 64, 64, 65, 93, 94, 93, 92];

    const colors = (pos) =>
      pos < 2 ? "#34d399"
        : pos === 2 ? "#20e8f8"
        : pos === 3 ? "#8b80f9"
        : pos < 6 ? "#e879f9"
        : pos < 10 ? "#fb7185"
        : pos < 18 ? "#f2c14e"
        : pos < 26 ? "#38bdf8"
        : "#a78bfa";

    ctx.font = "600 9px ui-monospace, Menlo, monospace";
    ctx.fillStyle = "#98a2b3";
    ctx.fillText("WRAM !NEXT_BAR_BUF · 30-Token Bar Packet (+ 72 B AI BRR)", 10, 14);

    const cols = 10;
    const cw = (w - 20) / cols;
    const ch = 34;
    for (let i = 0; i < 30; i++) {
      const r = Math.floor(i / cols);
      const col = i % cols;
      const x = 10 + col * cw + 1.5;
      const y = 23 + r * (ch + 6);
      const colHex = colors(i);

      ctx.fillStyle = "rgba(255,255,255,0.04)";
      ctx.strokeStyle = colHex;
      ctx.lineWidth = 1;
      ctx.strokeRect(x, y, cw - 3, ch);
      ctx.fillRect(x, y, cw - 3, ch);

      ctx.fillStyle = colHex;
      ctx.font = "700 9.5px ui-monospace, Menlo, monospace";
      ctx.fillText(`$${tokens[i].toString(16).toUpperCase().padStart(2, "0")}`, x + 4, y + 14);
      ctx.fillStyle = "#98a2b3";
      ctx.font = "500 7.5px ui-monospace, Menlo, monospace";
      const tag = i === 0 ? "CH1"
        : i === 1 ? "CH2"
        : i === 2 ? "ARP"
        : i === 3 ? "DYN"
        : i === 4 ? "TIM"
        : i === 5 ? "ROL"
        : i < 10 ? `D${i - 6}`
        : i < 18 ? `B${i - 10}`
        : i < 26 ? `L${i - 18}`
        : `E${i - 26}`;
      ctx.fillText(tag, x + 4, y + 27);
    }
  }

  function drawPane4() {
    const c = root.querySelector("#ct-sdsp-canvas");
    const regs = root.querySelector("#ct-sdsp-regs");
    if (!c) return;
    const ctx = c.getContext("2d");
    const w = c.width;
    const h = c.height;
    const sp = model.styleMeta[selStyle];

    ctx.fillStyle = "#090c14";
    ctx.fillRect(0, 0, w, h);

    const voices = [
      { id: "V0", role: "Lead", col: "#38bdf8", vol: sp.leadVol },
      { id: "V1", role: "Bass", col: "#f2c14e", vol: sp.bassVol },
      { id: "V2", role: "Chd L", col: "#34d399", vol: sp.chordVol },
      { id: "V3", role: "Chd R", col: "#34d399", vol: sp.chordVol },
      { id: "V4", role: "AI Vox", col: "#e879f9", vol: Math.round(sp.leadVol * 0.75) },
      { id: "V5", role: "Kick", col: "#fb7185", vol: sp.drumVol },
      { id: "V6", role: "Sn/Rm", col: "#fb7185", vol: sp.drumVol },
      { id: "V7", role: "Ht/Cr", col: "#fb7185", vol: sp.drumVol },
    ];

    const colW = (w - 24) / 8;
    ctx.font = "600 9px ui-monospace, Menlo, monospace";
    voices.forEach((v, i) => {
      const x = 12 + i * colW + 3;
      const bw = colW - 6;
      const bh = Math.round((v.vol / 127) * 86);
      ctx.fillStyle = "rgba(255,255,255,0.05)";
      ctx.fillRect(x, 22, bw, 86);
      ctx.fillStyle = v.col;
      ctx.fillRect(x, 108 - bh, bw, bh);

      ctx.fillStyle = "#eef1f6";
      ctx.fillText(v.id, x + 7, 15);
      ctx.fillStyle = i === 4 ? "#e879f9" : "#98a2b3";
      ctx.fillText(v.role, x + 1, 126);
    });

    if (regs) {
      regs.innerHTML = `
        <div class="ct-reg-cell"><div class="ct-reg-k">Timer0 (250Hz)</div><div class="ct-reg-v cyan">${sp.ticks250hz} ticks</div></div>
        <div class="ct-reg-cell"><div class="ct-reg-k">Echo FB ($0D)</div><div class="ct-reg-v gold">${sp.echoFb}</div></div>
        <div class="ct-reg-cell"><div class="ct-reg-k">Echo EDL ($7D)</div><div class="ct-reg-v emerald">${sp.echoDelay * 16} ms</div></div>
        <div class="ct-reg-cell"><div class="ct-reg-k">Echo EVOL</div><div class="ct-reg-v">${sp.echoVol}</div></div>
      `;
    }
  }

  function selectStep(idx) {
    activeStep = Math.max(0, Math.min(STEPS.length - 1, idx));
    const s = STEPS[activeStep];

    pills.forEach((p, i) => {
      p.classList.toggle("active", i === activeStep);
      p.setAttribute("aria-selected", i === activeStep ? "true" : "false");
    });
    blocks.forEach((b, i) => b.classList.toggle("is-active", i === activeStep));
    panes.forEach((p, i) => { p.hidden = i !== activeStep; });

    fileBadge.textContent = s.file;
    editorPath.textContent = s.file;
    editorRange.textContent = s.lineRange;
    visStep.textContent = `STEP ${s.num} / 0${STEPS.length}`;
    visTag.textContent = s.blockTag;
    visTitle.textContent = s.title;
    visDesc.textContent = s.summary;

    if (activeStep === 0) drawPane0();
    else if (activeStep === 1) drawPane1();
    else if (activeStep === 2) drawPane2();
    else if (activeStep === 3) drawPane3();
    else drawPane4();

    const codeBody = root.querySelector("#ct-code-body");
    const activeBlock = blocks[activeStep];
    if (codeBody && activeBlock) {
      const targetTop = Math.max(0, activeBlock.offsetTop - 12);
      codeBody.scrollTop = targetTop;
    }

    requestAnimationFrame(updateBridge);
  }

  pills.forEach((p) => {
    p.addEventListener("click", () => selectStep(Number(p.dataset.ctStep)));
  });
  blocks.forEach((b) => {
    b.addEventListener("click", () => selectStep(Number(b.dataset.ctBlock)));
  });

  root.querySelector("#ct-brr-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ct-brr]");
    if (!btn) return;
    selBrr = Number(btn.dataset.ctBrr);
    root.querySelectorAll("#ct-brr-btns .ct-act-btn").forEach((b) => b.classList.toggle("active", b === btn));
    drawPane1();
  });

  root.querySelector("#ct-temp-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ct-temp]");
    if (!btn) return;
    selTemp = Number(btn.dataset.ctTemp);
    root.querySelectorAll("#ct-temp-btns .ct-act-btn").forEach((b) => b.classList.toggle("active", b === btn));
    drawPane2();
  });

  root.querySelector("#ct-style-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ct-style]");
    if (!btn) return;
    selStyle = Number(btn.dataset.ctStyle);
    root.querySelectorAll("#ct-style-btns .ct-act-btn").forEach((b) => b.classList.toggle("active", b === btn));
    drawPane4();
  });

  root.querySelector("#ct-code-body")?.addEventListener("scroll", () => requestAnimationFrame(updateBridge));
  window.addEventListener("resize", () => requestAnimationFrame(updateBridge));
  selectStep(0);

  return {
    setActiveBar(decBar) {
      latestBar = decBar;
      if (activeStep === 3) drawPane3();
    },
    setVisible(isVis) {
      if (isVis) {
        selectStep(activeStep);
      }
    },
  };
}
