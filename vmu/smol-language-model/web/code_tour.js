/**
 * Interactive Code-to-Visual Assembly Walkthrough for r/VMU (VSSM v4.0).
 *
 * Shows verbatim excerpts from rom/vmu_ssm.asm paired via a dynamic SVG brace &
 * connector with live Sanyo LC8670 visualizations backed by the loaded ROM:
 *   01. Tied INT4 Emb + k=3 Conv + Pos   — L938–960, L975–990, L1048–1054
 *   02. Lossless Pack & INT4 Dot Loop    — L1388–1407, L1469–1493, L1541–1542
 *   03. L1 Pre-Norm & MinGRU State Blend — L1269–1316, L1320–1336, L1985–2054
 *   04. 4×12 Decode Guard & Top-12       — L2516–2534, L2551–2602, L2620–2653
 *   05. 4×6 Glyph Stamp to Olive XRAM    — L2867–2885, L2889–2913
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

function decodeSignMagNibble(n) {
  const mag = n & 0x07;
  if (mag === 0) return 0;
  return (n & 0x08) ? -mag : mag;
}

function symRshift1(v) {
  return v < 0 ? -((-v) >> 1) : (v >> 1);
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
    shortTitle: "Tied Emb + Conv",
    title: "Weight-Tied INT4 Embedding + k=3 Conv + Pos",
    tag: "load_embedding · run_v4_input_cond",
    lineRange: "L938–960, L975–990, L1048–1054",
    summary:
      "Input embeddings share W_lm's packed 4-bit rows via EMB_LUT[16], reclaiming 14.3 KB of Flash. run_v4_input_cond then adds Flash-fetched k=3 depthwise conv taps (from the 4-token history ring) and CUR_COL/CUR_ROW 2D cursor embeddings straight into Bank 1 x[0..63].",
    lines: [
      [938, "load_embedding:"],
      [943, "    callf calc_emb_ptr          ; tied -> off_lm_head + tok*32"],
      [951, ".emb4_loop:"],
      [952, "    callf read_lut4_pair        ; B = EMB_LUT[lo], C = EMB_LUT[hi]"],
      [959, "    callf write_b1_byte         ; store x[2*bi] in Bank 1"],
      [965, "    callf write_b1_byte         ; store x[2*bi+1] in Bank 1"],
      [null, "···"],
      [975, "run_v4_input_cond:"],
      [976, "    bn CFG_FLAGS2, 1, .v4_shift_hist"],
      [978, "    ld HIST_LEN"],
      [979, "    bz .v4_shift_hist"],
      [980, "    ld HIST_L0                  ; Flash-fetch emb[t-1] (0B conv state!)"],
      [989, "    callf conv_tap_add          ; x += mul_i8_q7(conv_w1, emb[t-1])"],
      [1006, "    callf conv_tap_add          ; x += mul_i8_q7(conv_w2, emb[t-2])"],
      [null, "···"],
      [1049, "    ld PRE_Z                    ; CUR_COL (0..11)"],
      [1050, "    callf add_pos_slot_a        ; x += col_emb[c_idx]"],
      [1051, "    ld PRE_H                    ; CUR_ROW - 1 (0..3)"],
      [1052, "    add #12"],
      [1053, "    callf add_pos_slot_a        ; x += row_emb[r_idx]"],
    ],
  },
  {
    id: "int4dot",
    num: "02",
    shortTitle: "Pack & INT4 Dot",
    title: "Lossless Sign-Mag Packing & 122-Byte INT4 Loop",
    tag: "pack_vec_sm_b1 · dot_int4_row_v4",
    lineRange: "L1388–1407, L1469–1493, L1541–1542",
    summary:
      "Before each ALL-INT4 matrix pass, pack_vec_sm_b1 converts x[k] in-place to (sign<<7)|(|x|>>1) and saves the 64 LSBs in SM_LSB0..7 ($08..$0F) for lossless restore. dot_int4_row_v4 then runs a 122 B short-dbnz loop using not1 sign-XOR, hardware MUL, and xch C — cutting 1.06M cycles/token.",
    lines: [
      [1388, ".pv_inner:"],
      [1390, "    ld @R0"],
      [1391, "    bn ACC, 7, .pv_pos"],
      [1392, "    xor #$FF"],
      [1393, "    inc ACC"],
      [1394, "    mov #$80, DOT_VAL"],
      [1395, ".pv_pos:"],
      [1396, "    clr1 PSW, 7"],
      [1397, "    rorc                        ; ACC = |v|>>1, CY = lsb(|v|)"],
      [1398, "    or DOT_VAL                  ; preserves CY on LC8670!"],
      [1399, "    st @R0                      ; in-place sign-mag"],
      [1401, "    rorc                        ; shift LSB into SM_LSB0..7"],
      [null, "···"],
      [1469, ".i4v4_loop:"],
      [1470, "    ld DOT_IDX"],
      [1471, "    ldc                         ; packed byte [hi_nib : lo_nib]"],
      [1472, "    st DOT_TRITS"],
      [1475, "    and #$07                    ; lo weight magnitude (0..7)"],
      [1476, "    bz .v4lo_skip               ; wmag == 0 -> skip MUL"],
      [1477, "    st B"],
      [1478, "    ld @R0                      ; pre-packed (x_sign<<7)|(|x|>>1)"],
      [1479, "    bn ACC, 7, .v4lo_xpos"],
      [1480, "    not1 DOT_TRITS, 3           ; flip effective sign bit"],
      [1481, "    and #$7F"],
      [1482, ".v4lo_xpos:"],
      [1483, "    st C"],
      [1484, "    xor ACC                     ; 1-cycle zero ACC"],
      [1485, "    mul                         ; {ACC, C} = (|x|>>1) * wmag"],
      [1486, "    bp DOT_TRITS, 3, .v4lo_sub"],
      [1487, "    xch C                       ; fast add path"],
      [1542, "    dbnz DOT_K4, .i4v4_loop     ; 122B short loop!"],
    ],
  },
  {
    id: "mingru",
    num: "03",
    shortTitle: "Pre-Norm & Gate",
    title: "Scale-Folded L1 Pre-Norm & MinGRU State Update",
    tag: "compute_l1_prenorm · fold_prenorm_scale · run_mingru_gate",
    lineRange: "L1269–1316, L1320–1336, L1985–2054",
    summary:
      "compute_l1_prenorm sums |x| and looks up gain g in INV_NORM_LUT[256] (Q2.6). fold_prenorm_scale multiplies g into the matrix scale with zero extra RAM. Inside run_mingru_gate, diagonal feedback (u_z·h, u_h·h) feeds SIGMOID/TANH LUTs and blends h_t into 192 B of WRAM.",
    lines: [
      [1269, ".l1_loop:"],
      [1270, "    ld @R0"],
      [1271, "    bn ACC, 7, .l1_pos"],
      [1272, "    xor #$FF"],
      [1273, "    inc ACC"],
      [1275, "    add DOT_ACC_L               ; sum(|x[0..63]|)"],
      [1315, "    ldc                         ; INV_NORM_LUT[min(255, sum>>5)]"],
      [1316, "    st NORM_G                   ; Q2.6 gain (64 == 1.0x)"],
      [null, "···"],
      [1320, "fold_prenorm_scale:"],
      [1326, "    mul                         ; {ACC, C} = scale_u8 * NORM_G"],
      [1329, "    add #$06                    ; shift + 6, then normalize -> 1..255"],
      [null, "···"],
      [1986, "    callf .mg_diag_mul          ; mul_i8_q7(u_z[i], h[l][i])"],
      [1990, "    callf add_clamp_i7          ; pre_z = clamp(pre_z + u_z*h)"],
      [2007, "    ld PRE_Z"],
      [2008, "    xor #$80"],
      [2009, "    ldc                         ; GATE_Z = SIGMOID_LUT[pre_z^$80]"],
      [2021, "    mov #$FF, ACC"],
      [2022, "    sub GATE_Z                  ; B = 255 - z"],
      [2028, "    mul                         ; (255 - z) * (h ^ $80)"],
      [2039, "    mul                         ; z * (h~ ^ $80)"],
      [2054, "    callf write_cur_h           ; store h_t in 192B state"],
    ],
  },
  {
    id: "decode",
    num: "04",
    shortTitle: "4×12 Guard & Top-K",
    title: "Fast-Reject 4×12 Format Guard & 4-Tok Rep Penalty",
    tag: "filter_and_insert_topk · decode_cfg = $03",
    lineRange: "L2516–2534, L2551–2602, L2620–2653",
    summary:
      "After scoring each per-row-scaled INT4 lm_head token, filter_and_insert_topk rejects ~95% of rows in one comparison (<0.04% cycle overhead). Surviving candidates check 4×12 line fit (CUR_COL + len <= 12) and apply a -24 (1.5 nat) penalty to BPE tokens in the 4-token history ring.",
    lines: [
      [2516, "filter_and_insert_topk:"],
      [2521, "    ld K_MAXM1                  ; compare against TOP_LOG[11] first"],
      [2522, "    add #TOP_LOG0"],
      [2529, "    bp PSW, 7, .fit_pass0       ; fast-reject ~428/448 rows!"],
      [2530, "    ret"],
      [null, "···"],
      [2551, ".dc_chk_nl:                     ; Rule B: 4x12 wrap guard (b0)"],
      [2552, "    ld CUR_COL"],
      [2553, "    bz .dc_reject               ; disallow blank line at col 0"],
      [2554, "    ld CUR_ROW"],
      [2555, "    be #$04, .dc_reject         ; disallow 5th-line spill"],
      [2599, "    ld CUR_COL"],
      [2600, "    add PRE_Z                   ; CUR_COL + len(tok) <= 12"],
      [2601, "    be #13, .dc_reject"],
      [2602, "    bn PSW, 7, .dc_reject"],
      [null, "···"],
      [2620, ".dc_rp_loop:                    ; Rule A: 4-tok rep penalty (b1)"],
      [2621, "    ld @R0                      ; scan HIST_L0..3 ($BB..$BE)"],
      [2622, "    bne CAND_TOK, .dc_rp_next"],
      [2638, "    mov #24, ACC                ; -24 ticks = -1.5 nats (Q4.4)"],
      [2651, "    callf clamp_i16_to_i7"],
      [2653, "    jmpf insert_topk            ; re-check & sort into Bank 0 Top-12"],
    ],
  },
  {
    id: "glyph",
    num: "05",
    shortTitle: "4×6 Glyph to XRAM",
    title: "4×6 Bitmap Font Blit into Olive LCD XRAM",
    tag: "draw_ascii_char · XBNK 0/1",
    lineRange: "L2867–2885, L2889–2913",
    summary:
      "Each character packs 6 rows × 4 pixels into 3 ROM bytes (relocated to the $0050..$01FC vector gap). The loop extracts each 4-bit row nibble, maps scanline Y to XRAM Bank 0 (top half) or Bank 1 (bottom half) via y_to_xram, and merges the nibble into @R2.",
    lines: [
      [2867, ".row6_loop:"],
      [2872, "    ld GLYPH_ROW"],
      [2873, "    ror"],
      [2874, "    and #$03"],
      [2875, "    ldc                         ; fetch font byte from $0050..$01FC"],
      [2876, "    bp GLYPH_ROW, 0, .use_lo_nib"],
      [2877, "    ror"],
      [2878, "    ror"],
      [2879, "    ror"],
      [2880, "    ror"],
      [2881, ".use_lo_nib:"],
      [2882, "    and #$0F"],
      [2883, "    xor HDR_INV"],
      [2884, "    st DRAW_NIB"],
      [null, "···"],
      [2889, "    ld GLYPH_TMP"],
      [2890, "    callf y_to_xram             ; ACC = row base, B = XBNK (0/1)"],
      [2892, "    ld B"],
      [2893, "    st XBNK"],
      [2898, "    st B0_R2"],
      [2899, "    ld DRAW_ODD"],
      [2900, "    bnz .write_odd_col"],
      [2909, "    ld @R2"],
      [2910, "    and #$0F"],
      [2911, "    or TMP16_H"],
      [2912, "    st @R2"],
    ],
  },
];

// Default fallback v4.0 EMB_LUT & packed bytes (overwritten immediately once vmu_ssm.vms loads)
const DEFAULT_EMB_LUT = new Int8Array([
  -4, 14, 31, 50, 69, 90, 127, 127, -4, -23, -41, -58, -77, -96, -127, -127,
]);

const DEFAULT_EMB_BYTES = new Uint8Array([
  0xC3, 0x5A, 0x91, 0xE6, 0x2F, 0x84, 0xB7, 0x1D,
  0x48, 0xA2, 0x6E, 0x39, 0xD0, 0x75, 0xBC, 0x0F,
]);

const INT4_PRESETS = [
  { byte: 0xD5, label: "$D5 · +5, −5", act: [46, -34] },
  { byte: 0x3A, label: "$3A · −2, +3", act: [-52, 28] },
  { byte: 0x06, label: "$06 · +6, skip", act: [38, -44] },
  { byte: 0xE7, label: "$E7 · +7, −6", act: [62, 50] },
];

// Verified v4.0 vocab token IDs for the decode_cfg=0x03 Top-12 simulator (at curCol=7, curRow=1, hist=[52])
const LM_CANDIDATES = [
  { tokId: 160, word: "FRIEND",   logit: 74, len: 6, inHist: false }, // 7+6=13 > 12 -> WRAPPED OUT!
  { tokId: 206, word: "WORK?",    logit: 78, len: 5, inHist: false }, // 7+5=12 <= 12 -> ALLOWED -> Slot #1!
  { tokId: 52,  word: "AITA FOR", logit: 68, len: 8, inHist: true  }, // 7+8=15 > 12 -> WRAPPED OUT!
  { tokId: 204, word: "HELP",     logit: 72, len: 4, inHist: true  }, // in hist -> -24 pen -> 48!
  { tokId: 173, word: "WITH",     logit: 69, len: 4, inHist: false }, // 7+4=11 -> ALLOWED!
  { tokId: 100, word: "YOUR",     logit: 81, len: 4, inHist: false }, // 7+4=11 -> ALLOWED -> Slot #1!
  { tokId: 2,   word: "\\n",      logit: 64, len: 0, inHist: false }, // col>0 & row<3 -> ALLOWED!
  { tokId: 250, word: "WORK",     logit: 58, len: 4, inHist: false }, // 7+4=11 -> ALLOWED!
];

const BASE_TOPK = [
  { tokId: 226, word: "WITH ", logit: 66 },
  { tokId: 153, word: "WANT",  logit: 61 },
  { tokId: 211, word: "SOME",  logit: 54 },
  { tokId: 241, word: "FROM",  logit: 49 },
  { tokId: 166, word: "CALL",  logit: 42 },
  { tokId: 172, word: "REDDIT", logit: 36 },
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
    embTokId: 52,
    embTokLabel: "AITA FOR",
    embByteIdx: 0,
    sigLut: null,
    tanLut: null,
    invNormLut: null,
    vocab: null,

    // Block 2: Lossless pack & INT4 dot
    i4PresetIdx: 0,
    i4NibIdx: 0,

    // Block 3: Pre-Norm & MinGRU blend
    preZ: 18,
    preH: -42,
    oldH: 76,
    layerIdx: 2,
    mingruDir: 1,

    // Block 4: 4x12 Decode Guard & Top-12
    lmStep: 2,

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
          <span class="vct-hw-note">VSSM v4.0 · Sanyo LC8670 · 491/512 B WRAM</span>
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
            <span class="vct-editor-range" id="vmu-ct-range">L938–960, L975–990, L1048–1054</span>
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
          <span class="vct-mobile-link-tag" id="vmu-ct-mobile-tag">L938–960 → Live LC8670 State</span>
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

            <!-- Pane 0: Tied INT4 Embedding + Conv + Pos -->
            <div class="vct-pane" data-vct-pane="0">
              <div class="vct-emb-flow" id="vmu-ct-emb-flow"></div>
              <div class="vct-lut-head">
                <span>EMB_LUT[16] (tied W_lm nibble decode)</span>
                <span class="mono" id="vmu-ct-emb-tok">Token #52</span>
              </div>
              <div class="vct-lut-grid" id="vmu-ct-emb-lut"></div>
              <div class="vct-mini-ctrl">
                <label class="vct-slider-lbl" for="vmu-ct-emb-bi">
                  <span>Tied W_lm Byte ROW_IDX</span>
                  <span class="mono vct-accent" id="vmu-ct-emb-bi-val">byte 0 / 31 → x[0], x[1]</span>
                </label>
                <input type="range" class="vct-range" id="vmu-ct-emb-bi" min="0" max="31" value="0" />
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-0"></div>
            </div>

            <!-- Pane 1: Lossless Sign-Mag Pack & INT4 Dot Loop -->
            <div class="vct-pane" data-vct-pane="1" hidden>
              <div class="vct-chip-row" id="vmu-ct-i4-presets">
                ${INT4_PRESETS.map(
                  (p, i) => `
                  <button type="button" class="vct-mini-chip${i === 0 ? " is-active" : ""}" data-i4-preset="${i}">${p.label}</button>
                `
                ).join("")}
              </div>
              <div class="vct-trit-row" id="vmu-ct-trit-row" style="grid-template-columns:repeat(2,minmax(0,1fr))"></div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="vmu-ct-step-nib">Step Nibble →</button>
                <span class="vct-zero-mul-badge">−21.8% cyc/tok (3.79M)</span>
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-1"></div>
            </div>

            <!-- Pane 2: L1 Pre-Norm & MinGRU State Update -->
            <div class="vct-pane" data-vct-pane="2" hidden>
              <div class="vct-mingru-viz" id="vmu-ct-mingru-viz"></div>
              <div class="vct-sliders-2">
                <div class="vct-mini-ctrl">
                  <label class="vct-slider-lbl" for="vmu-ct-prez">
                    <span>PRE_Z (+ u_z·h)</span>
                    <span class="mono vct-accent" id="vmu-ct-prez-val">+18 → z=160</span>
                  </label>
                  <input type="range" class="vct-range" id="vmu-ct-prez" min="-100" max="100" value="18" />
                </div>
                <div class="vct-mini-ctrl">
                  <label class="vct-slider-lbl" for="vmu-ct-preh">
                    <span>PRE_H (+ u_h·h)</span>
                    <span class="mono vct-teal" id="vmu-ct-preh-val">-42 → h̃=-84</span>
                  </label>
                  <input type="range" class="vct-range" id="vmu-ct-preh" min="-100" max="100" value="-42" />
                </div>
              </div>
              <div class="vct-reg-grid" id="vmu-ct-regs-2"></div>
            </div>

            <!-- Pane 3: 4x12 Decode Guard & Top-12 Insert -->
            <div class="vct-pane" data-vct-pane="3" hidden>
              <div class="vct-lm-score" id="vmu-ct-lm-score"></div>
              <div class="vct-topk-box">
                <div class="vct-lut-head">
                  <span>Bank 0 Top-12 ($40..$57, $A8..$B3) · CUR_COL=7</span>
                  <span class="mono">decode_cfg=$03</span>
                </div>
                <div class="vct-topk-list" id="vmu-ct-topk-list"></div>
              </div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="vmu-ct-next-cand">Check Next Token →</button>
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

    i4Presets: Array.from(container.querySelectorAll("[data-i4-preset]")),
    tritRow: container.querySelector("#vmu-ct-trit-row"),
    btnStepNib: container.querySelector("#vmu-ct-step-nib"),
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
    const x = preZ / 32.0;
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
    let romAddr = 0x1800 + 0xA9BA + st.embTokId * 32 + bi;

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
        <span class="vct-flow-k">Tied W_lm @ ${fmtHex4(romAddr)}</span>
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
      ["Tied Byte", fmtHex2(packed), "accent"],
      ["lo → x[" + k0 + "]", fmtSigned(x0), "accent"],
      ["hi → x[" + k1 + "]", fmtSigned(x1), "teal"],
      ["Flash Saved", "14.3 KB", "teal"],
      ["Conv WRAM", "6 B hist", ""],
    ]);
  }

  function renderStep1() {
    const preset = INT4_PRESETS[st.i4PresetIdx];
    const b = preset.byte;
    const activeN = st.i4NibIdx & 1;

    const nibs = [
      { idx: 0, label: "Lo Nib (b3:0 · k+0)", raw: b & 0x0F, act: preset.act[0] },
      { idx: 1, label: "Hi Nib (b7:4 · k+1)", raw: (b >> 4) & 0x0F, act: preset.act[1] },
    ];

    let acc = 0;
    let curActHalf = 0;
    let curW = 0;
    let curOp = "SKIP";
    let curLsb = 0;

    const cards = nibs.map((nb) => {
      const w = decodeSignMagNibble(nb.raw);
      const xHalf = symRshift1(nb.act);
      const lsb = Math.abs(nb.act) & 1;
      const prod = w * xHalf;
      const op = w === 0 ? "SKIP" : (prod >= 0 ? "MUL + ADD" : "MUL + SUB");
      if (nb.idx <= activeN) acc += prod;
      if (nb.idx === activeN) {
        curActHalf = xHalf;
        curW = w;
        curOp = op;
        curLsb = lsb;
      }

      const opCls = w === 0 ? "is-skip" : (prod >= 0 ? "is-add" : "is-sub");
      return `
        <button type="button" class="vct-trit-card${nb.idx === activeN ? " is-active" : ""}${nb.idx < activeN ? " is-done" : ""}" data-nib-idx="${nb.idx}">
          <span class="vct-trit-lane">${nb.label}</span>
          <strong class="vct-trit-bits">${nb.raw.toString(2).padStart(4, "0")}</strong>
          <span class="vct-trit-badge ${opCls}">w=${fmtSigned(w)} · ${w === 0 ? "SKIP" : "MUL"}</span>
          <span class="vct-trit-act">@R0: |x|>>1=${Math.abs(xHalf)} (lsb=${lsb})</span>
          <span class="vct-trit-delta">${w === 0 ? "±0" : fmtSigned(prod)}</span>
        </button>
      `;
    });

    dom.tritRow.innerHTML = cards.join("");
    dom.tritRow.querySelectorAll("[data-nib-idx]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setPlaying(false);
        st.i4NibIdx = Number(btn.dataset.nibIdx);
        renderStep1();
      });
    });

    const accU16 = acc & 0xffff;
    dom.regs1.innerHTML = regCells([
      ["DOT_TRITS", fmtHex2(b), "accent"],
      ["B · wmag", String(Math.abs(curW)), "blue"],
      ["C · |x|>>1", String(Math.abs(curActHalf)), "teal"],
      ["SM_LSB bit", String(curLsb), ""],
      ["DOT_ACC", fmtHex4(accU16), ""],
      ["Signed Acc", fmtSigned(acc), "teal"],
    ]);
  }

  function renderStep2() {
    const z = sigLookup(st.preZ);
    const ht = tanLookup(st.preH);
    const oldH = st.oldH;
    const keepW = 255 - z;

    const p1 = keepW * ((oldH & 0xff) ^ 0x80);
    const p2 = z * ((ht & 0xff) ^ 0x80);
    const sum = p1 + p2;
    const newH = toI8((((sum + 0x80) >> 8) & 0xff) ^ 0x80);
    const sampleNormG = st.invNormLut ? st.invNormLut[64] : 95;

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
          <code>NORM_G @ B0 $B8 (${(sampleNormG / 64).toFixed(2)}x Q2.6) · State: B1 $10..$8F | B0 $C0..$FF</code>
        </div>
      </div>
    `;

    dom.regs2.innerHTML = regCells([
      ["NORM_G", `${sampleNormG} (${(sampleNormG / 64).toFixed(2)}×)`, "teal"],
      ["GATE_Z (B)", String(z), "accent"],
      ["255 − z", String(keepW), "blue"],
      ["GATE_HT", fmtSigned(ht), "teal"],
      ["MUL Sum", fmtHex4(sum), ""],
      ["New h_t", fmtSigned(newH), "accent"],
    ]);
  }

  function renderStep3() {
    const curCol = 7;
    const slots = BASE_TOPK.map((s) => ({ ...s, isNew: false }));
    const activeCount = Math.max(0, Math.min(LM_CANDIDATES.length, st.lmStep));
    let latest = LM_CANDIDATES[0];
    let latestStatus = "Allowed";
    let latestEffLogit = latest.logit;
    let insertedRank = -1;

    for (let i = 0; i < activeCount; i++) {
      const c = LM_CANDIDATES[i];
      latest = c;
      const word = (st.vocab && st.vocab[c.tokId]) ? (c.tokId === 2 ? "\\n" : st.vocab[c.tokId]) : c.word;
      const overflows = c.tokId !== 2 && (curCol + c.len > 12);
      let effLogit = c.logit;
      if (overflows) {
        if (i === activeCount - 1) {
          latestStatus = `Wrap Mask (${curCol}+${c.len}>12)`;
          latestEffLogit = -128;
          insertedRank = -1;
        }
        continue;
      }
      if (c.inHist) {
        effLogit = Math.max(-127, c.logit - 24);
      }
      const entry = { tokId: c.tokId, word, logit: effLogit, isNew: i === activeCount - 1 };
      let pos = slots.findIndex((s) => entry.logit > s.logit);
      if (pos >= 0) {
        slots.splice(pos, 0, entry);
        if (slots.length > 6) slots.pop();
        if (i === activeCount - 1) {
          insertedRank = pos;
          latestStatus = c.inHist ? "Rep −24 → Insert" : "Pass → Insert";
          latestEffLogit = effLogit;
        }
      } else if (i === activeCount - 1) {
        insertedRank = -1;
        latestStatus = c.inHist ? "Rep −24 → Below K" : "Below Top-12";
        latestEffLogit = effLogit;
      }
    }

    const latestWord = (st.vocab && st.vocab[latest.tokId]) ? (latest.tokId === 2 ? "\\n" : st.vocab[latest.tokId]) : latest.word;

    dom.lmScore.innerHTML = `
      <div class="vct-lm-pill">
        <span>Candidate</span>
        <strong>"${escHtml(latestWord)}" (#${latest.tokId})</strong>
      </div>
      <div class="vct-lm-math">
        <code>raw=${fmtSigned(latest.logit)}</code>
        <span>·</span>
        <code>col ${curCol}+${latest.len}=${curCol + latest.len}/12</code>
        <span>→ <strong>${escHtml(latestStatus)}</strong></span>
      </div>
    `;

    dom.topkList.innerHTML = slots
      .map(
        (s, idx) => `
        <div class="vct-tk-row${s.isNew ? " is-new" : ""}">
          <span class="vct-tk-rank">#${idx + 1}</span>
          <span class="vct-tk-word">${escHtml(s.word)}</span>
          <span class="vct-tk-id">#${s.tokId}</span>
          <div class="vct-tk-bar-wrap">
            <div class="vct-tk-bar" style="width:${Math.max(12, Math.min(100, s.logit))}%"></div>
          </div>
          <strong class="vct-tk-log">${fmtSigned(s.logit)}</strong>
        </div>
      `
      )
      .join("");

    dom.regs3.innerHTML = regCells([
      ["CFG_DECODE", "$03 (b0+b1)", "accent"],
      ["CUR_COL", `${curCol} / 12`, "blue"],
      ["Token Len", `${latest.len} chars`, ""],
      ["4-Tok Hist", latest.inHist ? "HIT (−24)" : "Miss (0)", latest.inHist ? "accent" : "teal"],
      ["Eff Logit", latestEffLogit <= -128 ? "MASKED" : fmtSigned(latestEffLogit), latestEffLogit <= -128 ? "accent" : "teal"],
      ["Top-K Slot", insertedRank >= 0 ? `Slot #${insertedRank + 1}` : "Rejected", insertedRank >= 0 ? "teal" : ""],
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

    const yPx = 14 + activeRow;
    const xbnk = yPx >= 16 ? 1 : 0;
    const yInBank = yPx & 0x0f;
    const xAddr = 0x80 + ((yInBank & 0x0e) << 3) + ((yInBank & 1) ? 6 : 0) + 1;
    const curNib = nibOf(activeRow);
    const mergedByte = st.glyphOdd ? (0x00 | curNib) : (curNib << 4);

    dom.glyphSide.innerHTML = `
      <div class="vct-gbytes">
        <span class="vct-gb-lbl">3 ROM Bytes (FONT_4X6 @ $0050+)</span>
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
      } else if (st.stepIdx === 1 && st.accumMs >= 1050) {
        st.accumMs = 0;
        st.i4NibIdx = (st.i4NibIdx + 1) & 1;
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

  dom.i4Presets.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      st.i4PresetIdx = i;
      st.i4NibIdx = 0;
      dom.i4Presets.forEach((b, bi) => b.classList.toggle("is-active", bi === i));
      renderStep1();
    });
  });
  dom.btnStepNib.addEventListener("click", () => {
    setPlaying(false);
    st.i4NibIdx = (st.i4NibIdx + 1) & 1;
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
      const ver = romBytes[base + 4];
      const V = u16(8);
      const offVocab = u16(10);
      const offLuts = u16(12);
      const offEmb = u16(14);
      const offLmHead = u16(18);
      const tokBytes = romBytes[base + 0x19] || 8;
      const flags = romBytes[base + 0x1B];
      const tiedEmb = ver >= 4 && !!(flags & 0x04);
      const usePreNorm = ver >= 4 && !!(flags & 0x40);

      st.rom = romBytes;
      st.sigLut = romBytes.subarray(base + offLuts, base + offLuts + 256);
      st.tanLut = Int8Array.from(
        romBytes.subarray(base + offLuts + 256, base + offLuts + 512),
        toI8
      );
      st.invNormLut = usePreNorm
        ? romBytes.subarray(base + offLuts + 768, base + offLuts + 1024)
        : null;
      st.embLut = Int8Array.from(
        romBytes.subarray(base + offEmb, base + offEmb + 16),
        toI8
      );
      st.embPackedOff = tiedEmb ? (base + offLmHead) : (base + offEmb + 16);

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
      const aitaId = vocab.indexOf("AITA FOR");
      if (aitaId >= 0) {
        st.embTokId = aitaId;
        st.embTokLabel = vocab[aitaId].trim() || "AITA FOR";
      } else if (vocab[52]) {
        st.embTokId = 52;
        st.embTokLabel = vocab[52].trim() || "AITA FOR";
      }
      renderActiveVisual();
    },
  };
}
