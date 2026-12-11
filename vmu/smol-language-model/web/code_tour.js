/**
 * Interactive Code-to-Visual Assembly Walkthrough for r/VMU.
 *
 * Shows verbatim excerpts from rom/vmu_ssm.asm paired via a dynamic SVG brace &
 * connector with live Sanyo LC8670 visualizations backed by the loaded ROM:
 *   01. 4-Bit Flash Embedding (LDC + EMB_LUT)    — lines 917–958
 *   02. 1.58-Bit Ternary Dot Product (Zero MUL!) — lines 1153–1192
 *   03. MinGRU State Update (h_t in 192 B WRAM)  — lines 1665–1719
 *   04. 4-Bit lm_head & Top-12 Insert            — lines 980–986, 1100–1115, 1973–1978
 *   05. 4×6 Glyph Stamp to Olive XRAM            — lines 2335–2352, 2381–2405
 */

// Exact 4x6 monochrome bitmap font from rom/font_4x6.inc (ASCII 0x20..0x5F, 192 bytes)
const FONT_4X6 = new Uint8Array([
  0x00, 0x00, 0x00, 0x44, 0x40, 0x40, 0xAA, 0x00, 0x00, 0xAE, 0xAE, 0xA0,
  0x6C, 0x46, 0xC0, 0xA2, 0x48, 0xA0, 0x4A, 0x4A, 0x60, 0x44, 0x00, 0x00,
  0x24, 0x44, 0x20, 0x84, 0x44, 0x80, 0xA4, 0xE4, 0xA0, 0x04, 0xE4, 0x00,
  0x00, 0x04, 0x80, 0x00, 0xE0, 0x00, 0x00, 0x00, 0x40, 0x22, 0x48, 0x80,
  0xEA, 0xAA, 0xE0, 0x4C, 0x44, 0xE0, 0xE2, 0xE8, 0xE0, 0xE2, 0xE2, 0xE0,
  0xAA, 0xE2, 0x20, 0xE8, 0xE2, 0xE0, 0xE8, 0xEA, 0xE0, 0xE2, 0x24, 0x40,
  0xEA, 0xEA, 0xE0, 0xEA, 0xE2, 0xE0, 0x04, 0x04, 0x00, 0x04, 0x04, 0x80,
  0x24, 0x84, 0x20, 0x0E, 0x0E, 0x00, 0x84, 0x24, 0x80, 0xE2, 0x60, 0x40,
  0x6A, 0xE8, 0x60, 0x4A, 0xEA, 0xA0, 0xCA, 0xCA, 0xC0, 0x68, 0x88, 0x60,
  0xCA, 0xAA, 0xC0, 0xE8, 0xC8, 0xE0, 0xE8, 0xC8, 0x80, 0x68, 0xAA, 0x60,
  0xAA, 0xEA, 0xA0, 0xE4, 0x44, 0xE0, 0x22, 0x2A, 0x40, 0xAA, 0xCA, 0xA0,
  0x88, 0x88, 0xE0, 0xAE, 0xEA, 0xA0, 0xEA, 0xAA, 0xA0, 0x4A, 0xAA, 0x40,
  0xCA, 0xC8, 0x80, 0x4A, 0xA6, 0x20, 0xCA, 0xCA, 0xA0, 0x68, 0x42, 0xC0,
  0xE4, 0x44, 0x40, 0xAA, 0xAA, 0xE0, 0xAA, 0xAA, 0x40, 0xAA, 0xEE, 0xA0,
  0xAA, 0x4A, 0xA0, 0xAA, 0x44, 0x40, 0xE2, 0x48, 0xE0, 0x64, 0x44, 0x60,
  0x88, 0x42, 0x20, 0xC4, 0x44, 0xC0, 0x4E, 0x44, 0x00, 0x00, 0x00, 0xE0,
]);

const LC8670_OPCODES = new Set([
  "ld", "st", "mov", "ldc", "add", "addc", "sub", "subc", "mul", "div",
  "and", "or", "xor", "ror", "rorc", "rol", "rolc", "inc", "dec", "bp",
  "bn", "bz", "bnz", "be", "bne", "br", "jmpf", "callf", "ret", "reti",
  "set1", "clr1", "not1", "dbnz", "push", "pop", "xch", "nop",
]);

const LC8670_REGS = new Set([
  "ACC", "PSW", "B", "C", "TRL", "TRH", "SP", "XBNK", "B0_R0", "B0_R1",
  "B0_R2", "B1_R0", "B1_R1", "@R0", "@R1", "@R2",
]);

function escHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function toI8(u) {
  return u >= 128 ? u - 256 : u;
}

function fmtSigned(v) {
  return v > 0 ? `+${v}` : `${v}`;
}

function fmtHex2(v) {
  return "$" + ((v & 0xff) >>> 0).toString(16).toUpperCase().padStart(2, "0");
}

function fmtHex4(v) {
  return "$" + ((v & 0xffff) >>> 0).toString(16).toUpperCase().padStart(4, "0");
}

function highlightLc8670Line(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+)|(#\$[0-9A-Fa-f]+|#[0-9]+|@[Rr][0-3])|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[2]) {
      out += `<span class="vct-lbl">${escHtml(tok)}</span>`;
    } else if (m[3]) {
      if (tok.startsWith("@")) {
        out += `<span class="vct-treg">${escHtml(tok)}</span>`;
      } else {
        out += `<span class="vct-imm">${escHtml(tok)}</span>`;
      }
    } else if (m[4]) {
      if (LC8670_OPCODES.has(tok.toLowerCase())) {
        out += `<span class="vct-op">${escHtml(tok)}</span>`;
      } else if (LC8670_REGS.has(tok)) {
        out += `<span class="vct-treg">${escHtml(tok)}</span>`;
      } else if (/^[A-Z0-9_]{3,}$/.test(tok)) {
        out += `<span class="vct-sym">${escHtml(tok)}</span>`;
      } else {
        out += escHtml(tok);
      }
    }
    last = m.index + tok.length;
  }
  if (last < codePart.length) out += escHtml(codePart.slice(last));
  if (commentPart) out += `<span class="vct-cmt">${escHtml(commentPart)}</span>`;
  return out;
}

const STEPS = [
  {
    id: "emb4",
    num: "01",
    shortTitle: "4-Bit Embedding",
    title: "4-Bit Flash Embedding via LDC + EMB_LUT",
    tag: "load_embedding · Bank 1 x[0..63]",
    lineRange: "L917–958",
    summary:
      "Every token embedding is packed at 4 bits per value in Flash (32 bytes per token). TRH:TRL reads 1 Flash byte via LDC, splits low and high nibbles, looks up each int8 in EMB_LUT[16], and writes x[2*bi] and x[2*bi+1] into Bank 1.",
    lines: [
      [917, ".emb4_loop:"],
      [918, "    ld CUR_PTR_L"],
      [919, "    st TRL"],
      [920, "    ld CUR_PTR_H"],
      [921, "    st TRH"],
      [922, "    ld ROW_IDX"],
      [923, "    ldc"],
      [924, "    st TMP16_H                  ; packed byte [hi_nib : lo_nib]"],
      [926, "    ; Unpack low nibble -> EMB_LUT[lo_nib] -> x[2*bi]"],
      [927, "    ld PTR_EMB_L"],
      [928, "    st TRL"],
      [929, "    ld PTR_EMB_H"],
      [930, "    st TRH"],
      [931, "    ld TMP16_H"],
      [932, "    and #$0F"],
      [933, "    ldc"],
      [938, "    callf write_b1_byte"],
      [941, "    ; Unpack high nibble -> EMB_LUT[hi_nib] -> x[2*bi + 1]"],
      [946, "    ld TMP16_H"],
      [947, "    ror"],
      [948, "    ror"],
      [949, "    ror"],
      [950, "    ror"],
      [951, "    and #$0F"],
      [952, "    ldc"],
      [957, "    callf write_b1_byte"],
    ],
  },
  {
    id: "ternary",
    num: "02",
    shortTitle: "1.58-Bit Ternary Dot",
    title: "Zero-MUL Ternary Dot Product in Bank 1",
    tag: "dot_ternary_row · 4 trits/byte",
    lineRange: "L1153–1192",
    summary:
      "Four weights live in every Flash byte (00=0, 01=+1, 10=−1). If the whole byte is zero, the pointer jumps ahead 4 slots immediately. Otherwise direct bit tests (BP/BN) branch to ADD or SUB, using zero MUL instructions across the ternary layers.",
    lines: [
      [1153, ".byte_loop:"],
      [1154, "    ld DOT_IDX"],
      [1155, "    ldc"],
      [1156, "    bnz .do_trits"],
      [1157, "    ld B1_R0"],
      [1158, "    add #$04"],
      [1159, "    st B1_R0"],
      [1160, "    jmpf .byte_next"],
      [1161, ".do_trits:"],
      [1162, "    st DOT_TRITS"],
      [1164, "    ; Trit 0 (bits 1:0)"],
      [1165, "    bp DOT_TRITS, 0, .t0_b0"],
      [1166, "    bn DOT_TRITS, 1, .t0_end"],
      [1167, "    ld @R0"],
      [1168, "    st DOT_VAL"],
      [1169, "    ld DOT_ACC_L"],
      [1170, "    sub DOT_VAL"],
      [1171, "    st DOT_ACC_L"],
      [null, "···"],
      [1179, ".t0_b0:"],
      [1180, "    bp DOT_TRITS, 1, .t0_end"],
      [1181, "    ld @R0"],
      [1182, "    st DOT_VAL"],
      [1183, "    add DOT_ACC_L"],
      [1184, "    st DOT_ACC_L"],
      [1191, ".t0_end:"],
      [1192, "    inc B1_R0"],
    ],
  },
  {
    id: "mingru",
    num: "03",
    shortTitle: "MinGRU State Blend",
    title: "MinGRU Gate Update into 192-Byte WRAM State",
    tag: "run_mingru_gate · Bank 0/1 WRAM",
    lineRange: "L1669–1719",
    summary:
      "Forget gate z and candidate h̃ come from 256-byte Flash LUTs (SIGMOID_LUT, TANH_LUT). Two unsigned hardware MULs blend ((255 − z)·h + z·h̃ + 128) >> 8 and write h_t straight back into the fixed 192-byte hidden state.",
    lines: [
      [1669, "    ld PRE_Z"],
      [1670, "    xor #$80"],
      [1671, "    ldc"],
      [1672, "    st GATE_Z"],
      [null, "···"],
      [1678, "    ld PRE_H"],
      [1679, "    xor #$80"],
      [1680, "    ldc"],
      [1681, "    st GATE_HT"],
      [1683, "    callf read_cur_h"],
      [1684, "    st GATE_H"],
      [1686, "    mov #$FF, ACC"],
      [1687, "    sub GATE_Z"],
      [1688, "    st B"],
      [1689, "    ld GATE_H"],
      [1690, "    xor #$80"],
      [1691, "    st C"],
      [1692, "    mov #$00, ACC"],
      [1693, "    mul"],
      [null, "···"],
      [1698, "    ld GATE_Z"],
      [1699, "    st B"],
      [1700, "    ld GATE_HT"],
      [1701, "    xor #$80"],
      [1702, "    st C"],
      [1703, "    mov #$00, ACC"],
      [1704, "    mul"],
      [1713, "    ld MUL_LO2"],
      [1714, "    add #$80"],
      [1715, "    ld MUL_HI2"],
      [1716, "    addc #$00"],
      [1717, "    xor #$80"],
      [1719, "    callf write_cur_h"],
    ],
  },
  {
    id: "lmhead",
    num: "04",
    shortTitle: "INT4 lm_head & Top-12",
    title: "Pre-Shifted INT4 Scoring & Streaming Top-12",
    tag: "halve_x_s7 · dot_int4_row · insert_topk",
    lineRange: "L980–986, L1100–1115, L1973–1978",
    summary:
      "To score all 512 words without 512 bytes of logit RAM, x is arithmetic right-shifted to [-64..+63] (guaranteeing 16-bit safety), dotted against sign-magnitude 4-bit weights via MUL, and streamed directly into Bank 0's 12-slot sorted Top-K buffer.",
    lines: [
      [980, "    ld @R0"],
      [981, "    clr1 PSW, 7"],
      [982, "    bn ACC, 7, .hx_pos"],
      [983, "    set1 PSW, 7                 ; sign-extend negative int8!"],
      [984, ".hx_pos:"],
      [985, "    rorc"],
      [986, "    st @R0"],
      [null, "···"],
      [1100, ".i4_one_nib:"],
      [1101, "    st DOT_VAL                  ; bit3 = w_sign, bits2:0 = wmag"],
      [1102, "    and #$07"],
      [1103, "    bz .i4_skip                 ; wmag == 0 -> skip!"],
      [1104, "    st B                        ; B = wmag (1..7)"],
      [1105, "    ld @R0                      ; ACC = x_s7[k] (-64..+63)"],
      [1112, "    st C                        ; C = |x|"],
      [1113, "    mov #$00, ACC"],
      [1114, "    mul                         ; {ACC=hi (0..1), C=lo} = |x| * wmag"],
      [1115, "    bp DOT_VAL, 3, .i4_sub"],
      [null, "···"],
      [1973, "    st CAND_LOG"],
      [1974, "    ld ROW_IDX"],
      [1975, "    st CAND_TOK"],
      [1976, "    ld ROW_IDX_H"],
      [1977, "    st CAND_TOK_H"],
      [1978, "    callf insert_topk"],
    ],
  },
  {
    id: "glyph",
    num: "05",
    shortTitle: "4×6 Glyph to XRAM",
    title: "4×6 Bitmap Font Blit into Olive LCD XRAM",
    tag: "draw_ascii_char · XBNK 0/1",
    lineRange: "L2335–2352, L2381–2405",
    summary:
      "Each character packs 6 rows × 4 pixels into just 3 ROM bytes. The loop extracts each 4-bit row nibble, picks LCD XRAM Bank 0 (top half) or Bank 1 (bottom half) via XBNK, and merges the nibble directly into @R2.",
    lines: [
      [2335, ".row6_loop:"],
      [2340, "    ld GLYPH_ROW"],
      [2341, "    ror"],
      [2342, "    and #$03"],
      [2343, "    ldc"],
      [2344, "    bp GLYPH_ROW, 0, .use_lo_nib"],
      [2345, "    ror"],
      [2346, "    ror"],
      [2347, "    ror"],
      [2348, "    ror"],
      [2349, ".use_lo_nib:"],
      [2350, "    and #$0F"],
      [2351, "    xor HDR_INV"],
      [2352, "    st DRAW_NIB"],
      [null, "···"],
      [2381, "    ld DRAW_XBNK"],
      [2382, "    st XBNK"],
      [2383, "    ld DRAW_XADDR"],
      [2384, "    st B0_R2"],
      [2385, "    ld DRAW_ODD"],
      [2386, "    bnz .write_odd_col"],
      [2395, "    ld @R2"],
      [2396, "    and #$0F"],
      [2397, "    or TMP16_H"],
      [2398, "    st @R2"],
    ],
  },
];

// Default fallback EMB_LUT & packed bytes (overwritten immediately once vmu_ssm.vms loads)
const DEFAULT_EMB_LUT = new Int8Array([
  -96, -78, -62, -48, -35, -23, -12, -4, 4, 12, 23, 35, 48, 62, 78, 96,
]);

const DEFAULT_EMB_BYTES = new Uint8Array([
  0xC3, 0x5A, 0x91, 0xE6, 0x2F, 0x84, 0xB7, 0x1D,
  0x48, 0xA2, 0x6E, 0x39, 0xD0, 0x75, 0xBC, 0x0F,
]);

const TERNARY_PRESETS = [
  { byte: 0x96, label: "$96 · mixed",   act: [28, -14, 42, -19] },
  { byte: 0x59, label: "$59 · dense",   act: [34, 18, -26, 15] },
  { byte: 0x00, label: "$00 · fast skip", act: [28, -14, 42, -19] },
  { byte: 0xA4, label: "$A4 · sparse",  act: [-31, 22, 16, -24] },
];

const LM_CANDIDATES = [
  { tokId: 118, word: "BEING",    xS7: 34, wMag: 5, wSign: 0, logit: 72 },
  { tokId: 241, word: "TELLING",  xS7: -28, wMag: 4, wSign: 1, logit: 65 },
  { tokId: 89,  word: "MY",       xS7: 26, wMag: 6, wSign: 0, logit: 58 },
  { tokId: 312, word: "UPSET",    xS7: 41, wMag: 5, wSign: 0, logit: 84 },
  { tokId: 155, word: "NOT",      xS7: -19, wMag: 3, wSign: 1, logit: 49 },
  { tokId: 402, word: "ASKING",   xS7: 32, wMag: 4, wSign: 0, logit: 61 },
  { tokId: 174, word: "PARTY?",   xS7: 29, wMag: 6, wSign: 0, logit: 78 },
  { tokId: 63,  word: "SISTER",   xS7: -22, wMag: 2, wSign: 0, logit: 36 },
];

const BASE_TOPK = [
  { tokId: 94,  word: "GETTING", logit: 70 },
  { tokId: 205, word: "GOING",   logit: 62 },
  { tokId: 131, word: "HAVING",  logit: 55 },
  { tokId: 44,  word: "SAYING",  logit: 46 },
  { tokId: 308, word: "LEAVING", logit: 41 },
  { tokId: 19,  word: "TAKING",  logit: 32 },
];

const GLYPH_CHARS = ["R", "A", "V", "M", "U", "?", "^"];

export function createVmuCodeTour(container) {
  if (!container) {
    return {
      setVisible() {},
      attachRom() {},
    };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,

    // Real ROM slices (populated by attachRom)
    rom: null,
    embLut: DEFAULT_EMB_LUT,
    embPackedOff: 0,
    embTokId: 75,
    embTokLabel: "AITA FOR",
    embByteIdx: 0,
    sigLut: null,
    tanLut: null,
    vocab: null,

    // Block 2: Ternary dot
    ternPresetIdx: 0,
    ternTritIdx: 0,

    // Block 3: MinGRU blend
    preZ: 18,
    preH: -42,
    oldH: 76,
    layerIdx: 2,
    mingruDir: 1,

    // Block 4: INT4 lm_head & Top-12
    lmStep: 3,

    // Block 5: 4x6 Glyph stamp
    glyphChar: "R",
    glyphRow: 3,
    glyphOdd: 0,

    accumMs: 0,
    lastTs: 0,
    rafId: 0,
  };

  container.innerHTML = `
    <div class="vct-shell">
      <div class="vct-toolbar">
        <div class="vct-file-meta">
          <span class="vct-file-badge">rom/vmu_ssm.asm</span>
          <span class="vct-hw-note">Sanyo LC8670 · 8-bit · 512 B WRAM</span>
        </div>

        <div class="vct-step-pills" role="tablist" aria-label="VMU assembly walkthrough steps">
          ${STEPS.map(
            (s, i) => `
            <button type="button" class="vct-pill${i === 0 ? " is-active" : ""}" data-vct-step="${i}" role="tab" aria-selected="${i === 0}">
              <span class="vct-pill-num">${s.num}</span>
              <span class="vct-pill-lbl">${s.shortTitle}</span>
            </button>
          `
          ).join("")}
        </div>

        <div class="vct-controls">
          <button type="button" class="vct-btn" id="vmu-ct-prev" aria-label="Previous assembly block">← Prev</button>
          <button type="button" class="vct-btn vct-btn-play is-active" id="vmu-ct-play" aria-pressed="true">❚❚ Pause</button>
          <button type="button" class="vct-btn" id="vmu-ct-next" aria-label="Next assembly block">Next →</button>
        </div>
      </div>

      <div class="vct-stage" id="vmu-ct-stage">
        <div class="vct-editor">
          <div class="vct-editor-head">
            <span class="vct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="vct-editor-file">vmu_ssm.asm</span>
            <span class="vct-editor-range" id="vmu-ct-range">L917–958</span>
          </div>
          <div class="vct-code-body" id="vmu-ct-code">
            ${STEPS.map(
              (s, idx) => `
              ${idx > 0 ? `<div class="vct-fold" aria-hidden="true"><span>···</span></div>` : ""}
              <div class="vct-block${idx === 0 ? " is-active" : ""}" data-vct-block="${idx}" tabindex="0" role="button" aria-label="Inspect step ${s.num}: ${s.title}">
                <div class="vct-block-banner">
                  <span class="vct-block-num">${s.num}</span>
                  <span class="vct-block-name">${s.shortTitle}</span>
                  <span class="vct-block-tag">${s.tag}</span>
                </div>
                <div class="vct-code-scroll">
                  <pre class="vct-pre">${s.lines
                    .map(([ln, text]) =>
                      ln === null
                        ? `<span class="vct-line vct-ellipsis"><span class="vct-ln"></span><span class="vct-src">${escHtml(text)}</span></span>`
                        : `<span class="vct-line"><span class="vct-ln">${ln}</span><span class="vct-src">${highlightLc8670Line(text)}</span></span>`
                    )
                    .join("")}</pre>
                </div>
              </div>
            `
            ).join("")}
          </div>
        </div>

        <div class="vct-bridge" aria-hidden="true">
          <svg class="vct-bridge-svg" id="vmu-ct-bridge-svg" preserveAspectRatio="none">
            <defs>
              <linearGradient id="vmu-brace-grad" x1="0" y1="0" x2="1" y2="0">
                <stop offset="0%" stop-color="#E85D22" stop-opacity="0.95" />
                <stop offset="100%" stop-color="#0D9488" stop-opacity="0.95" />
              </linearGradient>
              <filter id="vmu-brace-glow" x="-30%" y="-10%" width="160%" height="120%">
                <feGaussianBlur stdDeviation="2" result="blur" />
                <feMerge>
                  <feMergeNode in="blur" />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>
            <path id="vmu-ct-brace-path" class="vct-brace-stroke" fill="none" />
            <path id="vmu-ct-conn-glow" class="vct-conn-glow" fill="none" />
            <path id="vmu-ct-conn-path" class="vct-conn-stroke" fill="none" />
            <path id="vmu-ct-conn-pulse" class="vct-conn-pulse" fill="none" />
            <circle id="vmu-ct-conn-dot" r="4.5" class="vct-conn-dot" />
          </svg>
        </div>

        <div class="vct-mobile-link" aria-hidden="true">
          <span class="vct-mobile-link-line"></span>
          <span class="vct-mobile-link-tag" id="vmu-ct-mobile-tag">L917–958 → Live LC8670 State</span>
          <span class="vct-mobile-link-line"></span>
        </div>

        <div class="vct-visual-col">
          <div class="vct-visual-card" id="vmu-ct-visual-card">
            <div class="vct-vis-head">
              <span class="vct-vis-step" id="vmu-ct-vis-step">01 / 05</span>
              <span class="vct-vis-tag" id="vmu-ct-vis-tag"></span>
            </div>
            <h4 class="vct-vis-title" id="vmu-ct-vis-title"></h4>
            <p class="vct-vis-desc" id="vmu-ct-vis-desc"></p>

            <!-- Pane 0: 4-Bit Flash Embedding -->
            <div class="vct-pane" data-vct-pane="0">
              <div class="vct-emb-flow" id="vmu-ct-emb-flow"></div>
              <div class="vct-lut-head">
                <span>EMB_LUT[16] (ROM int8 table)</span>
                <span class="mono" id="vmu-ct-emb-tok">Token #75</span>
              </div>
              <div class="vct-lut-grid" id="vmu-ct-emb-lut"></div>
              <div class="vct-mini-ctrl">
                <label class="vct-slider-lbl" for="vmu-ct-emb-bi">
                  <span>Packed Flash Byte ROW_IDX</span>
                  <span class="mono vct-accent" id="vmu-ct-emb-bi-val">byte 0 / 31 → x[0], x[1]</span>
                </label>
                <input type="range" class="vct-range" id="vmu-ct-emb-bi" min="0" max="31" value="0" />
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-0"></div>
            </div>

            <!-- Pane 1: 1.58-Bit Ternary Dot Product -->
            <div class="vct-pane" data-vct-pane="1" hidden>
              <div class="vct-chip-row" id="vmu-ct-tern-presets">
                ${TERNARY_PRESETS.map(
                  (p, i) => `
                  <button type="button" class="vct-mini-chip${i === 0 ? " is-active" : ""}" data-tern-preset="${i}">${p.label}</button>
                `
                ).join("")}
              </div>
              <div class="vct-trit-row" id="vmu-ct-trit-row"></div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="vmu-ct-step-trit">Step Trit →</button>
                <span class="vct-zero-mul-badge">0 Hardware MULs</span>
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-1"></div>
            </div>

            <!-- Pane 2: MinGRU State Update -->
            <div class="vct-pane" data-vct-pane="2" hidden>
              <div class="vct-mingru-viz" id="vmu-ct-mingru-viz"></div>
              <div class="vct-sliders-2">
                <div class="vct-mini-ctrl">
                  <label class="vct-slider-lbl" for="vmu-ct-prez">
                    <span>PRE_Z (gate)</span>
                    <span class="mono vct-accent" id="vmu-ct-prez-val">+18 → z=160</span>
                  </label>
                  <input type="range" class="vct-range" id="vmu-ct-prez" min="-100" max="100" value="18" />
                </div>
                <div class="vct-mini-ctrl">
                  <label class="vct-slider-lbl" for="vmu-ct-preh">
                    <span>PRE_H (candidate)</span>
                    <span class="mono vct-teal" id="vmu-ct-preh-val">-42 → h̃=-84</span>
                  </label>
                  <input type="range" class="vct-range" id="vmu-ct-preh" min="-100" max="100" value="-42" />
                </div>
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-2"></div>
            </div>

            <!-- Pane 3: INT4 lm_head & Top-12 Insert -->
            <div class="vct-pane" data-vct-pane="3" hidden>
              <div class="vct-lm-score" id="vmu-ct-lm-score"></div>
              <div class="vct-topk-box">
                <div class="vct-lut-head">
                  <span>Bank 0 Top-12 Buffer ($40..$57, $A8..$B3)</span>
                  <span class="mono">sorted desc</span>
                </div>
                <div class="vct-topk-list" id="vmu-ct-topk-list"></div>
              </div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="vmu-ct-next-cand">Score Next Word →</button>
                <button type="button" class="vct-act-btn vct-act-ghost" id="vmu-ct-reset-cand">Reset Slots</button>
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-3"></div>
            </div>

            <!-- Pane 4: 4x6 Glyph Stamp to Olive XRAM -->
            <div class="vct-pane" data-vct-pane="4" hidden>
              <div class="vct-chip-row" id="vmu-ct-glyph-chars">
                ${GLYPH_CHARS.map(
                  (ch) => `
                  <button type="button" class="vct-mini-chip${ch === "R" ? " is-active" : ""}" data-glyph-ch="${escHtml(ch)}">'${escHtml(ch)}'</button>
                `
                ).join("")}
              </div>
              <div class="vct-glyph-layout">
                <div class="vct-lcd-box">
                  <div class="vct-lcd-cap">Olive XRAM · 4×6 Glyph</div>
                  <canvas id="vmu-ct-glyph-canvas" width="160" height="192"></canvas>
                </div>
                <div class="vct-glyph-side" id="vmu-ct-glyph-side"></div>
              </div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="vmu-ct-step-row">Stamp Row →</button>
                <button type="button" class="vct-act-btn vct-act-ghost" id="vmu-ct-toggle-col">Toggle Odd/Even Col</button>
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-4"></div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  const dom = {
    stage: container.querySelector("#vmu-ct-stage"),
    codeBody: container.querySelector("#vmu-ct-code"),
    range: container.querySelector("#vmu-ct-range"),
    mobileTag: container.querySelector("#vmu-ct-mobile-tag"),
    visualCard: container.querySelector("#vmu-ct-visual-card"),
    visStep: container.querySelector("#vmu-ct-vis-step"),
    visTag: container.querySelector("#vmu-ct-vis-tag"),
    visTitle: container.querySelector("#vmu-ct-vis-title"),
    visDesc: container.querySelector("#vmu-ct-vis-desc"),
    bridgeSvg: container.querySelector("#vmu-ct-bridge-svg"),
    bracePath: container.querySelector("#vmu-ct-brace-path"),
    connGlow: container.querySelector("#vmu-ct-conn-glow"),
    connPath: container.querySelector("#vmu-ct-conn-path"),
    connPulse: container.querySelector("#vmu-ct-conn-pulse"),
    connDot: container.querySelector("#vmu-ct-conn-dot"),
    btnPrev: container.querySelector("#vmu-ct-prev"),
    btnPlay: container.querySelector("#vmu-ct-play"),
    btnNext: container.querySelector("#vmu-ct-next"),
    pills: Array.from(container.querySelectorAll("[data-vct-step]")),
    blocks: Array.from(container.querySelectorAll("[data-vct-block]")),
    panes: Array.from(container.querySelectorAll("[data-vct-pane]")),

    embFlow: container.querySelector("#vmu-ct-emb-flow"),
    embTok: container.querySelector("#vmu-ct-emb-tok"),
    embLut: container.querySelector("#vmu-ct-emb-lut"),
    embBi: container.querySelector("#vmu-ct-emb-bi"),
    embBiVal: container.querySelector("#vmu-ct-emb-bi-val"),
    regs0: container.querySelector("#vmu-ct-regs-0"),

    ternPresets: Array.from(container.querySelectorAll("[data-tern-preset]")),
    tritRow: container.querySelector("#vmu-ct-trit-row"),
    btnStepTrit: container.querySelector("#vmu-ct-step-trit"),
    regs1: container.querySelector("#vmu-ct-regs-1"),

    mingruViz: container.querySelector("#vmu-ct-mingru-viz"),
    preZ: container.querySelector("#vmu-ct-prez"),
    preZVal: container.querySelector("#vmu-ct-prez-val"),
    preH: container.querySelector("#vmu-ct-preh"),
    preHVal: container.querySelector("#vmu-ct-preh-val"),
    regs2: container.querySelector("#vmu-ct-regs-2"),

    lmScore: container.querySelector("#vmu-ct-lm-score"),
    topkList: container.querySelector("#vmu-ct-topk-list"),
    btnNextCand: container.querySelector("#vmu-ct-next-cand"),
    btnResetCand: container.querySelector("#vmu-ct-reset-cand"),
    regs3: container.querySelector("#vmu-ct-regs-3"),

    glyphBtns: Array.from(container.querySelectorAll("[data-glyph-ch]")),
    glyphCanvas: container.querySelector("#vmu-ct-glyph-canvas"),
    glyphSide: container.querySelector("#vmu-ct-glyph-side"),
    btnStepRow: container.querySelector("#vmu-ct-step-row"),
    btnToggleCol: container.querySelector("#vmu-ct-toggle-col"),
    regs4: container.querySelector("#vmu-ct-regs-4"),
  };

  function regCells(items) {
    return items
      .map(
        ([k, v, cls]) => `
        <div class="vct-reg">
          <span class="vct-reg-k">${k}</span>
          <strong class="vct-reg-v${cls ? " " + cls : ""}">${v}</strong>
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

    const targetY = Math.max(28, Math.min(h - 28, visRect.top - bRect.top + Math.min(112, visRect.height * 0.32)));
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

  function sigLookup(preZ) {
    const idx = (preZ & 0xff) ^ 0x80;
    if (st.sigLut) return st.sigLut[idx];
    const x = preZ / 24.0;
    return Math.max(0, Math.min(255, Math.round(255 / (1 + Math.exp(-x)))));
  }

  function tanLookup(preH) {
    const idx = (preH & 0xff) ^ 0x80;
    if (st.tanLut) return st.tanLut[idx];
    return Math.max(-127, Math.min(127, Math.round(127 * Math.tanh(preH / 32.0))));
  }

  function renderStep0() {
    const bi = st.embByteIdx & 31;
    let packed = DEFAULT_EMB_BYTES[bi % DEFAULT_EMB_BYTES.length];
    let romAddr = 0x1800 + 0x1000 + st.embTokId * 32 + bi;

    if (st.rom && st.embPackedOff > 0) {
      const addr = st.embPackedOff + st.embTokId * 32 + bi;
      if (addr < st.rom.length) {
        packed = st.rom[addr];
        romAddr = addr;
      }
    }

    const loNib = packed & 0x0f;
    const hiNib = (packed >> 4) & 0x0f;
    const x0 = st.embLut[loNib];
    const x1 = st.embLut[hiNib];
    const k0 = bi * 2;
    const k1 = bi * 2 + 1;

    dom.embBi.value = String(bi);
    dom.embBiVal.textContent = `byte ${bi} / 31 → x[${k0}], x[${k1}]`;
    dom.embTok.textContent = `"${st.embTokLabel}" (#${st.embTokId})`;

    dom.embFlow.innerHTML = `
      <div class="vct-flow-card">
        <span class="vct-flow-k">Flash LDC @ ${fmtHex4(romAddr)}</span>
        <strong class="vct-flow-byte">${fmtHex2(packed)}</strong>
        <span class="vct-flow-bits">hi <b>${hiNib.toString(2).padStart(4, "0")}</b> · lo <b>${loNib.toString(2).padStart(4, "0")}</b></span>
      </div>
      <div class="vct-flow-arrow" aria-hidden="true">→</div>
      <div class="vct-flow-split">
        <div class="vct-nib-pill is-lo">
          <span>lo = ${loNib}</span>
          <strong>x[${k0}] = ${fmtSigned(x0)}</strong>
          <small>B1 ${fmtHex2(0x90 + k0)}</small>
        </div>
        <div class="vct-nib-pill is-hi">
          <span>hi = ${hiNib}</span>
          <strong>x[${k1}] = ${fmtSigned(x1)}</strong>
          <small>B1 ${fmtHex2(0x90 + k1)}</small>
        </div>
      </div>
    `;

    dom.embLut.innerHTML = Array.from(st.embLut)
      .map((val, idx) => {
        const isLo = idx === loNib;
        const isHi = idx === hiNib;
        const cls = isLo && isHi ? " is-both" : isLo ? " is-lo" : isHi ? " is-hi" : "";
        return `
          <div class="vct-lut-cell${cls}">
            <span class="vct-lut-idx">${idx.toString(16).toUpperCase()}</span>
            <strong>${fmtSigned(val)}</strong>
          </div>
        `;
      })
      .join("");

    dom.regs0.innerHTML = regCells([
      ["TRH:TRL", fmtHex4(romAddr), "blue"],
      ["TMP16_H", fmtHex2(packed), "accent"],
      ["lo → x[" + k0 + "]", fmtSigned(x0), "accent"],
      ["hi → x[" + k1 + "]", fmtSigned(x1), "teal"],
      ["ROW_IDX", `${bi} / 31`, ""],
      ["Compression", "2× vs INT8", "teal"],
    ]);
  }

  function renderStep1() {
    const preset = TERNARY_PRESETS[st.ternPresetIdx];
    const b = preset.byte;
    const TDEC = [0, 1, -1, 0];
    const activeT = st.ternTritIdx & 3;

    let acc = 0;
    let curVal = 0;
    let curOp = "SKIP";

    const cards = [];
    for (let t = 0; t < 4; t++) {
      const bits = (b >> (t * 2)) & 3;
      const w = TDEC[bits];
      const act = preset.act[t];
      const op = w === 1 ? "ADD" : w === -1 ? "SUB" : "SKIP";
      const delta = w * act;
      if (t <= activeT) acc += delta;
      if (t === activeT) {
        curVal = act;
        curOp = op;
      }

      const bitsStr = bits.toString(2).padStart(2, "0");
      const opCls = w === 1 ? "is-add" : w === -1 ? "is-sub" : "is-skip";
      cards.push(`
        <button type="button" class="vct-trit-card${t === activeT ? " is-active" : ""}${t < activeT ? " is-done" : ""}" data-trit-idx="${t}">
          <span class="vct-trit-lane">Trit ${t} (b${t * 2 + 1}:${t * 2})</span>
          <strong class="vct-trit-bits">${bitsStr}</strong>
          <span class="vct-trit-badge ${opCls}">${op}</span>
          <span class="vct-trit-act">@R0 = ${fmtSigned(act)}</span>
          <span class="vct-trit-delta">${w === 0 ? "±0" : fmtSigned(delta)}</span>
        </button>
      `);
    }

    dom.tritRow.innerHTML = cards.join("");
    dom.tritRow.querySelectorAll("[data-trit-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setPlaying(false);
        st.ternTritIdx = Number(btn.dataset.tritIdx);
        renderStep1();
      });
    });

    const accU16 = acc & 0xffff;
    const accH = (accU16 >> 8) & 0xff;
    const accL = accU16 & 0xff;

    dom.regs1.innerHTML = regCells([
      ["DOT_TRITS", fmtHex2(b), "accent"],
      ["@R0 (x[k])", fmtSigned(curVal), "blue"],
      ["Branch Op", curOp, curOp === "ADD" ? "teal" : curOp === "SUB" ? "accent" : ""],
      ["DOT_ACC_H", fmtHex2(accH), ""],
      ["DOT_ACC_L", fmtHex2(accL), ""],
      ["Signed Acc", fmtSigned(acc), "teal"],
    ]);
  }

  function renderStep2() {
    const z = sigLookup(st.preZ);
    const ht = tanLookup(st.preH);
    const oldH = st.oldH;
    const keepW = 255 - z;

    // Exact LC8670 assembly arithmetic from lines 1686–1718
    const p1 = keepW * ((oldH & 0xff) ^ 0x80);
    const p2 = z * ((ht & 0xff) ^ 0x80);
    const sum = p1 + p2;
    const newH = toI8((((sum + 0x80) >> 8) & 0xff) ^ 0x80);

    dom.preZ.value = String(st.preZ);
    dom.preH.value = String(st.preH);
    dom.preZVal.textContent = `${fmtSigned(st.preZ)} → z = ${z}/255`;
    dom.preHVal.textContent = `${fmtSigned(st.preH)} → h̃ = ${fmtSigned(ht)}`;

    const pctKeep = Math.round((keepW / 255) * 100);
    const pctNew = 100 - pctKeep;
    const barPos = (v) => `${Math.round(((v + 128) / 255) * 100)}%`;

    dom.mingruViz.innerHTML = `
      <div class="vct-gate-split">
        <div class="vct-gate-bar">
          <div class="vct-gb-keep" style="width:${pctKeep}%">keep ${pctKeep}%</div>
          <div class="vct-gb-new" style="width:${pctNew}%">new ${pctNew}%</div>
        </div>
        <div class="vct-state-track">
          <div class="vct-st-row">
            <span>Old h<sub>t−1</sub></span>
            <div class="vct-st-rail"><span class="vct-st-mid"></span><i class="vct-st-pin is-old" style="left:${barPos(oldH)}"></i></div>
            <strong>${fmtSigned(oldH)}</strong>
          </div>
          <div class="vct-st-row">
            <span>Cand h̃</span>
            <div class="vct-st-rail"><span class="vct-st-mid"></span><i class="vct-st-pin is-cand" style="left:${barPos(ht)}"></i></div>
            <strong>${fmtSigned(ht)}</strong>
          </div>
          <div class="vct-st-row is-out">
            <span>New h<sub>t</sub></span>
            <div class="vct-st-rail"><span class="vct-st-mid"></span><i class="vct-st-pin is-new" style="left:${barPos(newH)}"></i></div>
            <strong>${fmtSigned(newH)}</strong>
          </div>
        </div>
        <div class="vct-wram-dest">
          <code>write_cur_h → Bank 0 $C0..$FF (Layer 2) · Bank 1 $10..$8F (Layers 0–1)</code>
        </div>
      </div>
    `;

    dom.regs2.innerHTML = regCells([
      ["GATE_Z (B)", String(z), "accent"],
      ["255 − z", String(keepW), "blue"],
      ["GATE_HT", fmtSigned(ht), "teal"],
      ["GATE_H", fmtSigned(oldH), ""],
      ["MUL Sum", fmtHex4(sum), ""],
      ["New h_t", fmtSigned(newH), "accent"],
    ]);
  }

  function renderStep3() {
    const slots = BASE_TOPK.map((s) => ({ ...s, isNew: false }));
    const activeCount = Math.max(0, Math.min(LM_CANDIDATES.length, st.lmStep));
    let latest = LM_CANDIDATES[0];
    let insertedRank = -1;

    for (let i = 0; i < activeCount; i++) {
      const c = LM_CANDIDATES[i];
      latest = c;
      const word = (st.vocab && st.vocab[c.tokId]) ? st.vocab[c.tokId].trim() || c.word : c.word;
      const entry = { tokId: c.tokId, word, logit: c.logit, isNew: i === activeCount - 1 };
      let pos = slots.findIndex((s) => entry.logit > s.logit);
      if (pos >= 0) {
        slots.splice(pos, 0, entry);
        if (slots.length > 6) slots.pop();
        if (i === activeCount - 1) insertedRank = pos;
      } else if (i === activeCount - 1) {
        insertedRank = -1;
      }
    }

    const latestWord = (st.vocab && st.vocab[latest.tokId]) ? st.vocab[latest.tokId].trim() || latest.word : latest.word;
    const prod = Math.abs(latest.xS7) * latest.wMag;
    const resSign = (latest.xS7 < 0 ? 1 : 0) ^ latest.wSign;
    const signedProd = resSign ? -prod : prod;

    dom.lmScore.innerHTML = `
      <div class="vct-lm-pill">
        <span>Candidate</span>
        <strong>"${escHtml(latestWord)}" (#${latest.tokId})</strong>
      </div>
      <div class="vct-lm-math">
        <code>x&gt;&gt;1 = ${fmtSigned(latest.xS7)}</code>
        <span>×</span>
        <code>w = ${latest.wSign ? "−" : "+"}${latest.wMag}</code>
        <span>→ MUL = <strong>${fmtSigned(signedProd)}</strong></span>
        <span>→ logit <strong>${fmtSigned(latest.logit)}</strong></span>
      </div>
    `;

    dom.topkList.innerHTML = slots
      .map(
        (s, idx) => `
        <div class="vct-tk-row${s.isNew ? " is-new" : ""}">
          <span class="vct-tk-rank">#${idx + 1}</span>
          <span class="vct-tk-word">${escHtml(s.word)}</span>
          <span class="vct-tk-id">${fmtHex2(s.tokId & 0xff)}</span>
          <div class="vct-tk-bar-wrap">
            <div class="vct-tk-bar" style="width:${Math.max(12, Math.min(100, s.logit))}%"></div>
          </div>
          <strong class="vct-tk-log">${fmtSigned(s.logit)}</strong>
        </div>
      `
      )
      .join("");

    dom.regs3.innerHTML = regCells([
      ["B · wmag", String(latest.wMag), "accent"],
      ["C · |x>>1|", String(Math.abs(latest.xS7)), "blue"],
      ["MUL {A,C}", String(prod), "teal"],
      ["CAND_LOG", fmtSigned(latest.logit), "accent"],
      ["CAND_TOK", `#${latest.tokId}`, ""],
      ["Insert Rank", insertedRank >= 0 ? `Slot #${insertedRank + 1}` : "Below Top-K", insertedRank >= 0 ? "teal" : ""],
    ]);
  }

  function renderStep4() {
    const chCode = st.glyphChar.charCodeAt(0);
    const glyphIdx = Math.max(0, Math.min(63, chCode - 0x20));
    const b0 = FONT_4X6[glyphIdx * 3];
    const b1 = FONT_4X6[glyphIdx * 3 + 1];
    const b2 = FONT_4X6[glyphIdx * 3 + 2];
    const romBytes = [b0, b1, b2];

    const activeRow = st.glyphRow % 6;
    const nibOf = (r) => {
      const byte = romBytes[r >> 1];
      return (r & 1) === 0 ? (byte >> 4) & 0x0f : byte & 0x0f;
    };

    const ctx = dom.glyphCanvas.getContext("2d");
    const cw = dom.glyphCanvas.width;
    const ch = dom.glyphCanvas.height;
    ctx.fillStyle = "#9EB393";
    ctx.fillRect(0, 0, cw, ch);

    const pad = 12;
    const cellW = (cw - pad * 2) / 4;
    const cellH = (ch - pad * 2) / 6;

    for (let r = 0; r < 6; r++) {
      const nib = nibOf(r);
      const stamped = r <= activeRow;
      for (let c = 0; c < 4; c++) {
        const bit = (nib >> (3 - c)) & 1;
        const x = pad + c * cellW;
        const y = pad + r * cellH;
        if (stamped && bit) {
          ctx.fillStyle = "#18261C";
        } else if (!stamped && bit) {
          ctx.fillStyle = "rgba(24, 38, 28, 0.22)";
        } else {
          ctx.fillStyle = "#92A788";
        }
        ctx.fillRect(x + 2, y + 2, cellW - 4, cellH - 4);
      }
      if (r === activeRow) {
        ctx.strokeStyle = "#E85D22";
        ctx.lineWidth = 2.4;
        ctx.strokeRect(pad - 2, pad + r * cellH, cw - pad * 2 + 4, cellH);
      }
    }

    // Authentic XRAM mapping for Row 2 (y starts at 14 -> crosses XBNK 0 -> XBNK 1 at y=16!)
    const yPx = 14 + activeRow;
    const xbnk = yPx >= 16 ? 1 : 0;
    const yInBank = yPx & 0x0f;
    const xAddr = 0x80 + ((yInBank & 0x0e) << 3) + ((yInBank & 1) ? 6 : 0) + 1;
    const curNib = nibOf(activeRow);
    const mergedByte = st.glyphOdd ? (0x00 | curNib) : (curNib << 4);

    dom.glyphSide.innerHTML = `
      <div class="vct-gbytes">
        <span class="vct-gb-lbl">3 ROM Bytes (FONT_4X6)</span>
        <div class="vct-gb-row">
          ${romBytes
            .map(
              (bt, bi) => `
              <span class="vct-gb-chip${(activeRow >> 1) === bi ? " is-active" : ""}">
                <small>B${bi}</small>
                <strong>${fmtHex2(bt)}</strong>
              </span>
            `
            )
            .join("")}
        </div>
      </div>
      <div class="vct-gnib-box">
        <span>Row ${activeRow} Nibble (DRAW_NIB)</span>
        <strong>${curNib.toString(2).padStart(4, "0")} (${fmtHex2(curNib)})</strong>
      </div>
      <div class="vct-gnib-box">
        <span>XRAM Write (${st.glyphOdd ? "odd col · lo nib" : "even col · hi nib"})</span>
        <strong>XBNK=${xbnk} · @R2(${fmtHex2(xAddr)}) ← ${fmtHex2(mergedByte)}</strong>
      </div>
    `;

    dom.regs4.innerHTML = regCells([
      ["GLYPH_ROW", `${activeRow} / 5`, "accent"],
      ["Pixel Y", String(yPx), ""],
      ["XBNK", `Bank ${xbnk}`, xbnk === 1 ? "accent" : "teal"],
      ["B0_R2 (@R2)", fmtHex2(xAddr), "blue"],
      ["DRAW_NIB", curNib.toString(2).padStart(4, "0"), "teal"],
      ["DRAW_ODD", st.glyphOdd ? "1 (lo)" : "0 (hi)", ""],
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
    dom.visTag.textContent = step.tag;
    dom.visTitle.textContent = step.title;
    dom.visDesc.textContent = step.summary;

    dom.pills.forEach((p, i) => {
      const on = i === st.stepIdx;
      p.classList.toggle("is-active", on);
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
    dom.btnPlay.classList.toggle("is-active", st.playing);
    dom.btnPlay.setAttribute("aria-pressed", String(st.playing));
    dom.btnPlay.textContent = st.playing ? "❚❚ Pause" : "▶ Play";
  }

  function tick(ts) {
    st.rafId = 0;
    if (!st.visible) return;
    const dt = st.lastTs ? Math.min(100, ts - st.lastTs) : 16;
    st.lastTs = ts;

    if (st.playing) {
      st.accumMs += dt;
      if (st.stepIdx === 0 && st.accumMs >= 900) {
        st.accumMs = 0;
        st.embByteIdx = (st.embByteIdx + 1) & 31;
        renderStep0();
      } else if (st.stepIdx === 1 && st.accumMs >= 950) {
        st.accumMs = 0;
        st.ternTritIdx = (st.ternTritIdx + 1) & 3;
        renderStep1();
      } else if (st.stepIdx === 2 && st.accumMs >= 60) {
        st.accumMs = 0;
        st.preZ += st.mingruDir * 2;
        if (st.preZ >= 84) {
          st.preZ = 84;
          st.mingruDir = -1;
        } else if (st.preZ <= -84) {
          st.preZ = -84;
          st.mingruDir = 1;
        }
        renderStep2();
      } else if (st.stepIdx === 3 && st.accumMs >= 1150) {
        st.accumMs = 0;
        st.lmStep = st.lmStep >= LM_CANDIDATES.length ? 1 : st.lmStep + 1;
        renderStep3();
      } else if (st.stepIdx === 4 && st.accumMs >= 650) {
        st.accumMs = 0;
        st.glyphRow = (st.glyphRow + 1) % 6;
        renderStep4();
      }
    }

    st.rafId = requestAnimationFrame(tick);
  }

  // Event bindings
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

  dom.embBi.addEventListener("input", () => {
    setPlaying(false);
    st.embByteIdx = Number(dom.embBi.value);
    renderStep0();
  });

  dom.ternPresets.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      st.ternPresetIdx = i;
      st.ternTritIdx = 0;
      dom.ternPresets.forEach((b, bi) => b.classList.toggle("is-active", bi === i));
      renderStep1();
    });
  });
  dom.btnStepTrit.addEventListener("click", () => {
    setPlaying(false);
    st.ternTritIdx = (st.ternTritIdx + 1) & 3;
    renderStep1();
  });

  dom.preZ.addEventListener("input", () => {
    setPlaying(false);
    st.preZ = Number(dom.preZ.value);
    renderStep2();
  });
  dom.preH.addEventListener("input", () => {
    setPlaying(false);
    st.preH = Number(dom.preH.value);
    renderStep2();
  });

  dom.btnNextCand.addEventListener("click", () => {
    setPlaying(false);
    st.lmStep = st.lmStep >= LM_CANDIDATES.length ? 1 : st.lmStep + 1;
    renderStep3();
  });
  dom.btnResetCand.addEventListener("click", () => {
    setPlaying(false);
    st.lmStep = 0;
    renderStep3();
  });

  dom.glyphBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      st.glyphChar = btn.dataset.glyphCh || "R";
      st.glyphRow = 0;
      dom.glyphBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
      renderStep4();
    });
  });
  dom.btnStepRow.addEventListener("click", () => {
    setPlaying(false);
    st.glyphRow = (st.glyphRow + 1) % 6;
    renderStep4();
  });
  dom.btnToggleCol.addEventListener("click", () => {
    st.glyphOdd ^= 1;
    renderStep4();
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
        st.accumMs = 0;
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
    attachRom(romBytes) {
      if (!romBytes || romBytes.length < 0x1820) return;
      const base = 0x1800;
      if (
        romBytes[base] !== 0x56 ||
        romBytes[base + 1] !== 0x53 ||
        romBytes[base + 2] !== 0x53 ||
        romBytes[base + 3] !== 0x4d
      ) {
        return;
      }
      const u16 = (off) => romBytes[base + off] | (romBytes[base + off + 1] << 8);
      const V = u16(8);
      const offVocab = u16(10);
      const offLuts = u16(12);
      const offEmb = u16(14);
      const tokBytes = romBytes[base + 0x19] || 8;

      st.rom = romBytes;
      st.sigLut = romBytes.subarray(base + offLuts, base + offLuts + 256);
      st.tanLut = Int8Array.from(
        romBytes.subarray(base + offLuts + 256, base + offLuts + 512),
        toI8
      );
      st.embLut = Int8Array.from(
        romBytes.subarray(base + offEmb, base + offEmb + 16),
        toI8
      );
      st.embPackedOff = base + offEmb + 16;

      const vocab = new Array(V);
      for (let v = 0; v < V; v++) {
        const start = base + offVocab + v * tokBytes;
        let s = "";
        for (let i = 0; i < tokBytes; i++) {
          const c = romBytes[start + i];
          if (c === 0) break;
          s += String.fromCharCode(c);
        }
        vocab[v] = s;
      }
      st.vocab = vocab;
      if (vocab[75]) {
        st.embTokId = 75;
        st.embTokLabel = vocab[75].trim() || "AITA FOR";
      }
      renderActiveVisual();
    },
  };
}
