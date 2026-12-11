/**
 * Interactive 3-CPU Assembly Walkthrough for SNES AI Music:
 *   01. SuperFX GSU-2 — 1.58-Bit Ternary MinGRU & Slot-Sliced LM Head (rom/src/gsu_music.asm)
 *   02. SuperFX GSU-2 — Persistent State & Top-8 Galois LFSR Sampler   (rom/src/gsu_music.asm)
 *   03. Ricoh 65C816  — $2140–$2143 APU IPC Double-Buffer Streamer     (rom/src/main.asm)
 *   04. Sony SPC700   — 8-Voice BRR Sequencer & Stereo 8-Tap FIR Echo  (rom/src/spc_driver.asm)
 */

import {
  TEMP_NAMES,
  TEMP_VALUES,
  CHORD_NAMES,
  ARP_NAMES,
  STYLE_INFO,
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
    title: "Single-Bank 1.58-Bit Ternary Dot & Slot-Sliced LM Head",
    blockTag: "CPU 1 · SuperFX GSU-2 (21.47 MHz) · Bank $41",
    lineRange: "ScaledDotRow & SlotSlicedLogits",
    summary:
      "All 20,198 bytes of weights, LUTs, and music tables sit inside one linear ROM bank ($41). Each ROM byte unpacks 4 ternary trits with zero-skips, scales via single-cycle FMULT; ROL, and restricts LM_HEAD strictly to each slot's valid token window [lo..hi], cutting output matvec work by 78% so one bar takes ~0.92 s.",
    lines: [
      [1, "; Bank $41 holds the entire 20.2 KB music_llm.bin (zero bank crossings)"],
      [2, "ScaledDotRow:                ; r14 = ROM weights, r7 = act[64], r6 = mult_q15"],
      [3, "    ibt r12, #16             ; 16 bytes * 4 trits = 64 weights"],
      [4, "    ibt r4, #0               ; r4 = signed 16-bit accumulator"],
      [5, "    move r13, r15            ; cache loop start in GSU 512 B I-Cache"],
      [6, ".byte_lp:"],
      [7, "    getb : inc r14           ; fetch 4 packed 2-bit trits from Bank $41"],
      [8, "    %trit_acc()              ; 00->skip, 01->add (r7), 10->sub (r7)"],
      [9, "    %trit_acc()"],
      [10, "    %trit_acc()"],
      [11, "    %trit_acc()"],
      [12, "    loop : nop"],
      [13, "    from r4 : fmult          ; Q15 fixed-point scale (1 cycle in GSU-2!)"],
      [14, "    rol                      ; val = (acc * mult_q15) >> 15"],
      [15, "    add r1                   ; + bias_i8, then clamp to [-127, +127]"],
      [null, "···"],
      [16, "; Slot-sliced LM_HEAD: only score [lo..hi] from SLOT_BOUNDS[pos]"],
      [17, "    ldb (r8) : inc r8        ; r0 = lo token for current bar slot"],
      [18, "    move r9, r0"],
      [19, "    ldb (r8)                 ; r0 = hi token (cuts 80 rows -> avg 17.8 rows)"],
    ],
  },
  {
    id: "gsu_state",
    num: "02",
    shortTitle: "Persistent State",
    file: "rom/src/gsu_music.asm",
    title: "Zero-Reset Recurrent Memory & 4-Temp Top-8 LFSR Sampler",
    blockTag: "CPU 1 · SuperFX GSU-2 · Cart SRAM $70:0200",
    lineRange: "GenerateBar & Top8Sample",
    summary:
      "The 128-byte MinGRU state h[2][64] is never cleared between bars. Each bar prefills <STYLE> and <PHRASE_POS>, emits 24 chord-first tokens via Top-8 sampling with the chosen temperature EXP_LUT and 16-bit Galois LFSR (0xB400), and commits LEAD_7 back into h so Bar N+1 continues the melody across barlines.",
    lines: [
      [1, "GenerateBar:                 ; h[2][64] persists across infinite bars"],
      [2, "    lms r0, (!V_STYLE_ID)    ; 0..7 (switching live morphs next bar!)"],
      [3, "    iwt r1, #80 : add r1     ; <STYLE_id> prefix token (80..87)"],
      [4, "    %gsu_call(ForwardLayers) ; update h[2][64], skip LM_HEAD"],
      [5, "    lms r0, (!V_BAR_INDEX)"],
      [6, "    ibt r1, #3 : and r1      ; phrase_pos = bar_index & 3 (A/A'/B/FILL)"],
      [7, "    iwt r1, #88 : add r1     ; <POS_p> starts slot 0 (CHORD_H1)"],
      [null, "···"],
      [8, "; 16-bit Galois LFSR + page-aligned EXP_LUTS[temp_idx][diff]"],
      [9, "LfsrStep:"],
      [10, "    lms r0, (!V_RNG)"],
      [11, "    lsr                      ; shift LSB into carry"],
      [12, "    bcc .no_tap"],
      [13, "    iwt r1, #$B400 : xor r1  ; maximal-period polynomial 0xB400"],
      [14, ".no_tap:"],
      [15, "    sms (!V_RNG), r0"],
      [16, "    lob : umult r5           ; thresh = ((rng & 0xFF) * sum_w) >> 8"],
      [17, "    hib                      ; walk cumulative Top-8 weights until > thresh"],
      [null, "···"],
      [18, "; Bar Tail State Commit: feed final LEAD_7 (slot 23) back into h[2][64]"],
      [19, "    %gsu_call(ForwardLayers)"],
    ],
  },
  {
    id: "cpu_ipc",
    num: "03",
    shortTitle: "65C816 IPC",
    file: "rom/src/main.asm",
    title: "Double-Buffered $2140–$2143 APU Bar Streamer & 60 FPS HUD",
    blockTag: "CPU 2 · Ricoh 5A22 65C816 (3.58 MHz) · Bank $00",
    lineRange: "StreamNextBarToApu",
    summary:
      "While the SPC700 plays Bar N, the 65C816 polls SuperFX GSU completion in the main loop and updates the Mode 1 piano-roll HUD at 60 FPS. As soon as Bar N+1 finishes (~0.92 s), the 65C816 streams all 24 tokens plus style metadata across the 4-byte APU I/O ports ($2140–$2143) well ahead of the barline.",
    lines: [
      [1, "; Send newly composed 24-byte bar packet from Cart SRAM $70:0100 to SPC700"],
      [2, "StreamNextBarToApu:          ; 8-bit A, 16-bit X/Y"],
      [3, "    sep #$20"],
      [4, "    lda !BAR_STYLE_NEXT"],
      [5, "    sta $2141                ; APUIO1 = style_id (updates BPM/patches/echo)"],
      [6, "    lda !BAR_SEQ_ID"],
      [7, "    ora #$80                 ; bit 7 = CMD_BEGIN_BAR handshake"],
      [8, "    sta $2140                ; APUIO0 -> SPC700 acknowledges on $2140"],
      [9, ".wait_ack:"],
      [10, "    cmp $2140 : bne .wait_ack"],
      [11, "    ldx #$0000"],
      [12, ".tx_pair:                    ; transfer 2 tokens per handshake (12 rounds)"],
      [13, "    lda $700100,x : sta $2141 ; bar_tokens[2k]"],
      [14, "    lda $700101,x : sta $2142 ; bar_tokens[2k+1]"],
      [15, "    txa : sta $2140          ; strobe byte index on APUIO0"],
      [16, ".wait_byte:"],
      [17, "    cmp $2140 : bne .wait_byte"],
      [18, "    inx : inx : cpx #24 : bcc .tx_pair"],
      [19, "    rts                      ; total transfer < 0.4 ms — zero audio gap!"],
    ],
  },
  {
    id: "spc_sdsp",
    num: "04",
    shortTitle: "SPC700 S-DSP",
    file: "rom/src/spc_driver.asm",
    title: "250 Hz 8-Voice BRR Sequencer & Stereo 8-Tap FIR Echo",
    blockTag: "CPU 3 · Sony SPC700 + S-DSP (32 kHz) · 64 KB ARAM",
    lineRange: "TickEighthNote & ApplyStyleEcho",
    summary:
      "Inside 64 KB Audio RAM, Timer 0 fires at 250 Hz to clock eighth-note steps for Voices 0–7. On each step, the SPC700 decodes chord/arp bitmasks, writes 14-bit VxPITCH values from the 48-note hardware table, keys on voices via $4C (KON), and tunes the S-DSP stereo 8-tap FIR echo (EFB/EDL/EVOL) per style.",
    lines: [
      [1, "; SPC700 Timer 0 = 250 Hz (T0TARGET=32 -> 4.0 ms/tick); count ticks_250hz"],
      [2, "TickEighthNote:"],
      [3, "    mov a, $FD               ; read & clear Timer 0 4-bit counter"],
      [4, "    beq .done"],
      [5, "    dec !STEP_TICKS : bne .done"],
      [6, "    mov !STEP_TICKS, !STYLE_TICKS_250HZ"],
      [7, "    call DecodeLeadVoice0    ; Voice 0 -> VxPITCH from SDSP_PITCH[midi-40]"],
      [8, "    call DecodeBassVoice1    ; Voice 1 -> Bass note / hold / rest"],
      [9, "    call DecodeChordArpV24   ; Voices 2..4 -> ARP_PATTERNS[mode][step]"],
      [10, "    call DecodeDrumsV57      ; Voices 5..7 -> Kick / Snare+Tom / Hat+Crash"],
      [11, "    mov $F2, #$4C            ; S-DSP KON register (key-on bitmask)"],
      [12, "    mov $F3, !PENDING_KON"],
      [null, "···"],
      [13, "; Program S-DSP Stereo 8-Tap FIR Echo for active style"],
      [14, "ApplyStyleEcho:"],
      [15, "    mov $F2, #$0D : mov $F3, !STYLE_EFB  ; Echo Feedback (28..72)"],
      [16, "    mov $F2, #$7D : mov $F3, !STYLE_EDL  ; Echo Delay (2..5 * 16 ms)"],
      [17, "    mov $F2, #$2C : mov $F3, !STYLE_EVOL ; Left Echo Return Volume"],
      [18, "    mov $F2, #$3C : mov $F3, !STYLE_EVOL ; Right Echo Return Volume"],
      [19, "    ret"],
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
          <span class="ct-hw-note">3-CPU Parallel Architecture: SuperFX GSU-2 + 65C816 + Sony SPC700 / S-DSP</span>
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
                          : `<span class="ct-line"><span class="ct-ln">${String(ln).padStart(2, "0")}</span><span class="ct-src">${highlightAsmLine(txt)}</span></span>`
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
                <stop offset="100%" stop-color="#20e8f8" />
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
              <span class="ct-vis-step" id="ct-vis-step">STEP 01 / 04</span>
              <span class="ct-vis-tag" id="ct-vis-tag">${STEPS[0].blockTag}</span>
            </div>
            <h4 class="ct-vis-title" id="ct-vis-title">${STEPS[0].title}</h4>
            <p class="ct-vis-desc" id="ct-vis-desc">${STEPS[0].summary}</p>

            <!-- Pane 0: Slot-Sliced LM_HEAD & 1.58b Ternary Budget -->
            <div class="ct-pane" data-ct-pane="0">
              <div class="ct-canvas-box">
                <canvas id="ct-slot-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">Slot-sliced LM_HEAD evaluates 428 rows/bar instead of 1,920 (78% less output compute)</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">ROM Footprint</div><div class="ct-reg-v gold">20.2 KB</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">MACs / Bar</div><div class="ct-reg-v cyan">1.092M</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">SuperFX Time</div><div class="ct-reg-v emerald">~0.92 s</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Bank Cross</div><div class="ct-reg-v">0 (Bank $41)</div></div>
              </div>
            </div>

            <!-- Pane 1: Interactive 4-Temperature Top-8 Sampler -->
            <div class="ct-pane" data-ct-pane="1" hidden>
              <div class="ct-act-row" id="ct-temp-btns">
                ${TEMP_NAMES.map(
                  (t, idx) => `<button type="button" class="ct-act-btn${idx === 1 ? " active" : ""}" data-ct-temp="${idx}">${t} (T=${TEMP_VALUES[idx]})</button>`
                ).join("")}
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-temp-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">EXP_LUTS[temp][max_logit − logit] shapes Top-8 probabilities without floats or division</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">Memory h</div><div class="ct-reg-v emerald">128 B</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">LFSR Tap</div><div class="ct-reg-v gold">0xB400</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Top-K Cap</div><div class="ct-reg-v cyan">8 cands</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Tail Commit</div><div class="ct-reg-v">LEAD_7</div></div>
              </div>
            </div>

            <!-- Pane 2: Live 24-Byte Bar Packet & $2140-$2143 APU IPC -->
            <div class="ct-pane" data-ct-pane="2" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-ipc-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">Live 24-byte bar packet streamed from Cart SRAM ($70:0100) to SPC700 over APUIO0–APUIO3</div>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg-cell"><div class="ct-reg-k">Packet Size</div><div class="ct-reg-v gold">24 Bytes</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">IPC Ports</div><div class="ct-reg-v cyan">$2140–$43</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">Transfer</div><div class="ct-reg-v emerald">&lt; 0.4 ms</div></div>
                <div class="ct-reg-cell"><div class="ct-reg-k">HUD Rate</div><div class="ct-reg-v">60.0 FPS</div></div>
              </div>
            </div>

            <!-- Pane 3: SPC700 8-Voice S-DSP & Stereo FIR Echo Registers -->
            <div class="ct-pane" data-ct-pane="3" hidden>
              <div class="ct-act-row" id="ct-style-btns">
                ${[0, 1, 2, 3, 4, 7].map(
                  (sid, idx) => `<button type="button" class="ct-act-btn${idx === 0 ? " active" : ""}" data-ct-style="${sid}">${STYLE_INFO[sid].name}</button>`
                ).join("")}
              </div>
              <div class="ct-canvas-box">
                <canvas id="ct-sdsp-canvas" width="380" height="148"></canvas>
                <div class="ct-canvas-cap">Sony S-DSP 8-voice assignment + per-style EFB / EDL / EVOL stereo echo settings</div>
              </div>
              <div class="ct-reg-grid" id="ct-sdsp-regs"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  let activeStep = 0;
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
    if (!activeBlock) return;
    const stRect = stageEl.getBoundingClientRect();
    const bRect = activeBlock.getBoundingClientRect();
    const vRect = visualCard.getBoundingClientRect();
    if (stRect.width < 10 || bRect.height < 4) return;

    const svgRect = bridgeSvg.getBoundingClientRect();
    const yTop = Math.max(8, bRect.top - svgRect.top + 8);
    const yBot = Math.min(svgRect.height - 8, bRect.bottom - svgRect.top - 8);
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
      { label: "CHORD ×2", rows: 16, col: "#34d399" },
      { label: "ARP", rows: 8, col: "#20e8f8" },
      { label: "DYN", rows: 4, col: "#8b80f9" },
      { label: "DRUMS ×4", rows: 8, col: "#fb7185" },
      { label: "BASS ×8", rows: 16, col: "#f2c14e" },
      { label: "LEAD ×8", rows: 28, col: "#38bdf8" },
    ];
    const barW = (w - 28) / groups.length;
    ctx.font = "600 9px ui-monospace, Menlo, monospace";

    groups.forEach((g, idx) => {
      const x = 14 + idx * barW + 4;
      const bw = barW - 8;
      const fullH = 92;
      const activeH = Math.max(8, (g.rows / 80) * fullH);
      const y0 = 18;

      // Full 80-row outline (skipped work)
      ctx.fillStyle = "rgba(255,255,255,0.04)";
      ctx.strokeStyle = "rgba(255,255,255,0.12)";
      ctx.strokeRect(x, y0, bw, fullH);
      ctx.fillRect(x, y0, bw, fullH);

      // Computed slice
      ctx.fillStyle = g.col;
      ctx.fillRect(x + 1, y0 + fullH - activeH, bw - 2, activeH);

      ctx.fillStyle = "#eef1f6";
      ctx.fillText(`${g.rows}/80`, x + 5, y0 + fullH - activeH - 4);
      ctx.fillStyle = "#98a2b3";
      ctx.fillText(g.label, x, y0 + fullH + 16);
    });
  }

  function drawPane1() {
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

  function drawPane2() {
    const c = root.querySelector("#ct-ipc-canvas");
    if (!c) return;
    const ctx = c.getContext("2d");
    const w = c.width;
    const h = c.height;
    ctx.fillStyle = "#090c14";
    ctx.fillRect(0, 0, w, h);

    const tokens = latestBar
      ? latestBar.tokens
      : [0, 4, 17, 26, 29, 30, 29, 32, 46, 36, 41, 36, 43, 36, 43, 36, 67, 52, 71, 74, 72, 71, 67, 52];

    const colors = (pos) =>
      pos < 2 ? "#34d399" : pos === 2 ? "#20e8f8" : pos === 3 ? "#8b80f9" : pos < 8 ? "#fb7185" : pos < 16 ? "#f2c14e" : "#38bdf8";

    ctx.font = "600 9px ui-monospace, Menlo, monospace";
    ctx.fillStyle = "#98a2b3";
    ctx.fillText("Cart SRAM $70:0100 — 24-Byte Encoded Bar Packet", 12, 16);

    const cols = 8;
    const cw = (w - 24) / cols;
    const ch = 32;
    for (let i = 0; i < 24; i++) {
      const r = Math.floor(i / cols);
      const col = i % cols;
      const x = 12 + col * cw + 2;
      const y = 26 + r * (ch + 6);
      const colHex = colors(i);

      ctx.fillStyle = "rgba(255,255,255,0.04)";
      ctx.strokeStyle = colHex;
      ctx.lineWidth = 1;
      ctx.strokeRect(x, y, cw - 4, ch);
      ctx.fillRect(x, y, cw - 4, ch);

      ctx.fillStyle = colHex;
      ctx.font = "700 10px ui-monospace, Menlo, monospace";
      ctx.fillText(`$${tokens[i].toString(16).toUpperCase().padStart(2, "0")}`, x + 6, y + 14);
      ctx.fillStyle = "#98a2b3";
      ctx.font = "500 8px ui-monospace, Menlo, monospace";
      const tag = i === 0 ? "CH1" : i === 1 ? "CH2" : i === 2 ? "ARP" : i === 3 ? "DYN" : i < 8 ? `D${i - 4}` : i < 16 ? `B${i - 8}` : `L${i - 16}`;
      ctx.fillText(tag, x + 6, y + 26);
    }
  }

  function drawPane3() {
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
      { id: "V2", role: "Chd R", col: "#34d399", vol: sp.chordVol },
      { id: "V3", role: "Chd 3", col: "#34d399", vol: sp.chordVol },
      { id: "V4", role: "Chd 5", col: "#34d399", vol: sp.chordVol },
      { id: "V5", role: "Kick", col: "#fb7185", vol: sp.drumVol },
      { id: "V6", role: "Snr/Tm", col: "#fb7185", vol: sp.drumVol },
      { id: "V7", role: "Hat/Cr", col: "#fb7185", vol: sp.drumVol },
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
      ctx.fillStyle = "#98a2b3";
      ctx.fillText(v.role, x + 2, 126);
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
    else drawPane3();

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

  root.querySelector("#ct-temp-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ct-temp]");
    if (!btn) return;
    selTemp = Number(btn.dataset.ctTemp);
    root.querySelectorAll("#ct-temp-btns .ct-act-btn").forEach((b) => b.classList.toggle("active", b === btn));
    drawPane1();
  });

  root.querySelector("#ct-style-btns")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ct-style]");
    if (!btn) return;
    selStyle = Number(btn.dataset.ctStyle);
    root.querySelectorAll("#ct-style-btns .ct-act-btn").forEach((b) => b.classList.toggle("active", b === btn));
    drawPane3();
  });

  root.querySelector("#ct-code-body")?.addEventListener("scroll", () => requestAnimationFrame(updateBridge));
  window.addEventListener("resize", () => requestAnimationFrame(updateBridge));
  selectStep(0);

  return {
    setActiveBar(decBar) {
      latestBar = decBar;
      if (activeStep === 2) drawPane2();
    },
    setVisible(isVis) {
      if (isVis) {
        selectStep(activeStep);
      }
    },
  };
}
