/**
 * Interactive Code-to-Visual Assembly Walkthrough for CAT512.
 *
 * Shows verbatim excerpts from rom/vmu_cats.asm paired via a glowing animated
 * SVG curly brace & connector with live Sanyo LC8670 visualizations backed by
 * the loaded vmu_cats.vms ROM:
 *   01. 1.58-Bit Ternary Dot & Zero-Skip    — L1163–1202 (dot_ternary_row)
 *   02. 192B MinGRU State Across Bank 0/1   — L1675–1729 (run_mingru_gate)
 *   03. 24-Position Spatial Embeddings      — L878–974  (load_embedding / .pos4_loop)
 *   04. VQ-256 8×8 Tile Blit into XRAM LCD  — L2176–2225 (blit_tile_8x8 / blit_ptr_8x8)
 */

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

const TERNARY_PRESETS = [
  { label: "0x96 Mixed",     byte: 0x96, acts: [28, -14, 42, -19] },
  { label: "0x00 Zero-Skip", byte: 0x00, acts: [28, -14, 42, -19] },
  { label: "0x59 Gate Row",  byte: 0x59, acts: [34, 18, -26, 15] },
  { label: "0xA5 FFN Row",   byte: 0xA5, acts: [19, -27, 35, 12] },
];

const TILE_ZONES = [
  "Edge", "L Ear", "Crown L", "Crown R", "R Ear", "Edge",
  "Edge", "Cheek L", "L Eye", "R Eye", "Cheek R", "Edge",
  "Edge", "Whisk L", "Nose", "Mouth", "Whisk R", "Edge",
  "Edge", "Ruff L", "Chin L", "Chin R", "Ruff R", "Edge",
];

const BLIT_TILES = [
  { id: 57,  label: "L Eye (#57)",   row: 1, col: 2 },
  { id: 49,  label: "R Eye (#49)",   row: 1, col: 3 },
  { id: 27,  label: "Nose (#27)",    row: 2, col: 2 },
  { id: 28,  label: "Ear (#28)",     row: 0, col: 1 },
  { id: 246, label: "Dark Eye (#246)", row: 1, col: 2 },
];

const DEFAULT_POS_LUT = Int8Array.from([-54, -44, -36, -28, -20, -13, -6, 0, 6, 13, 20, 28, 36, 44, 54, 64]);

function escHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function toI8(u) {
  return u >= 128 ? u - 256 : u;
}

function clampI8(v) {
  return v < -127 ? -127 : (v > 127 ? 127 : v);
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
    id: "ternary",
    num: "01",
    shortTitle: "Ternary & Zero-Skip",
    title: "Packing 4 Ternary Weights per Byte with Zero-Skip",
    tag: "dot_ternary_row · Bank 1",
    lineRange: "L1163–1202",
    summary:
      "Every Flash byte holds four 1.58-bit weights (00=0, 01=+1, 10=−1). If the byte is $00, B1_R0 jumps ahead 4 slots in one branch; otherwise BP and BN bit-tests route straight to ADD or SUB with zero MUL instructions.",
    lines: [
      [1163, ".byte_loop:"],
      [1164, "    ld DOT_IDX"],
      [1165, "    ldc"],
      [1166, "    bnz .do_trits"],
      [1167, "    ld B1_R0"],
      [1168, "    add #$04"],
      [1169, "    st B1_R0"],
      [1170, "    jmpf .byte_next"],
      [1171, ".do_trits:"],
      [1172, "    st DOT_TRITS"],
      [1174, "    ; Trit 0 (bits 1:0)"],
      [1175, "    bp DOT_TRITS, 0, .t0_b0"],
      [1176, "    bn DOT_TRITS, 1, .t0_end"],
      [1177, "    ld @R0"],
      [1178, "    st DOT_VAL"],
      [1179, "    ld DOT_ACC_L"],
      [1180, "    sub DOT_VAL"],
      [1181, "    st DOT_ACC_L"],
      [null, "···"],
      [1189, ".t0_b0:"],
      [1190, "    bp DOT_TRITS, 1, .t0_end"],
      [1191, "    ld @R0"],
      [1192, "    st DOT_VAL"],
      [1193, "    add DOT_ACC_L"],
      [1194, "    st DOT_ACC_L"],
      [1201, ".t0_end:"],
      [1202, "    inc B1_R0"],
    ],
  },
  {
    id: "mingru",
    num: "02",
    shortTitle: "192B MinGRU State",
    title: "Updating 192B MinGRU State Across Bank 0 & Bank 1",
    tag: "run_mingru_gate · h[0..2]",
    lineRange: "L1675–1729",
    summary:
      "Layers 0 and 1 live in Bank 1 ($10..$8F) while Layer 2 spills neatly into Bank 0 ($C0..$FF). SIGMOID and TANH Flash LUTs plus two hardware MULs blend ((255 − z)·h + z·h̃ + 128) >> 8 right back into place.",
    lines: [
      [1675, "    ld PTR_SIG_L"],
      [1676, "    st TRL"],
      [1677, "    ld PTR_SIG_H"],
      [1678, "    st TRH"],
      [1679, "    ld PRE_Z"],
      [1680, "    xor #$80"],
      [1681, "    ldc"],
      [1682, "    st GATE_Z"],
      [null, "···"],
      [1688, "    ld PRE_H"],
      [1689, "    xor #$80"],
      [1690, "    ldc"],
      [1691, "    st GATE_HT"],
      [1693, "    callf read_cur_h"],
      [1694, "    st GATE_H"],
      [1696, "    mov #$FF, ACC"],
      [1697, "    sub GATE_Z"],
      [1698, "    st B"],
      [1699, "    ld GATE_H"],
      [1700, "    xor #$80"],
      [1701, "    st C"],
      [1702, "    mov #$00, ACC"],
      [1703, "    mul"],
      [null, "···"],
      [1723, "    ld MUL_LO2"],
      [1724, "    add #$80"],
      [1725, "    ld MUL_HI2"],
      [1726, "    addc #$00"],
      [1727, "    xor #$80"],
      [1729, "    callf write_cur_h"],
    ],
  },
  {
    id: "spatial",
    num: "03",
    shortTitle: "Spatial Pos Embed",
    title: "24-Position Spatial Embeddings (Ears vs. Eyes vs. Paws)",
    tag: "load_embedding · .pos4_loop",
    lineRange: "L878–943",
    summary:
      "At each grid slot p = 0..23, a learned 4-bit spatial vector is unpacked from Flash through POS_LUT[16] and saturating-added straight into x[0..63] in Bank 1—teaching the recurrent state where ears, eyes, and whiskers belong at 0 B extra RAM.",
    lines: [
      [878, "    ld TILE_POS"],
      [879, "    st C"],
      [880, "    ld CFG_D2"],
      [881, "    st B"],
      [882, "    mov #$00, ACC"],
      [883, "    mul                         ; {ACC, C} = p * 32"],
      [884, "    st TMP16_H"],
      [885, "    ld C"],
      [886, "    add #$10                    ; + 16 B for POS_LUT[16]"],
      [null, "···"],
      [903, ".pos4_loop:"],
      [904, "    ld CUR_PTR_L"],
      [905, "    st TRL"],
      [906, "    ld CUR_PTR_H"],
      [907, "    st TRH"],
      [908, "    ld ROW_IDX"],
      [909, "    ldc"],
      [910, "    st PRE_H                    ; packed [hi_nib : lo_nib]"],
      [917, "    ld PRE_H"],
      [918, "    and #$0F"],
      [919, "    ldc"],
      [920, "    st DOT_RES"],
      [921, "    callf add_clamp_x_at_prez"],
      [922, "    inc PRE_Z"],
      [null, "···"],
      [929, "    ld PRE_H"],
      [930, "    ror"],
      [934, "    and #$0F"],
      [935, "    ldc"],
      [937, "    callf add_clamp_x_at_prez"],
    ],
  },
  {
    id: "blit",
    num: "04",
    shortTitle: "VQ-256 Tile Blit",
    title: "Decoding VQ-256 Tiles Directly into XRAM LCD Memory",
    tag: "blit_tile_8x8 · XBNK 0/1",
    lineRange: "L2176–2225",
    summary:
      "Zero runtime dithering. Once the model samples tile ID CUR_TOK (0..255), hardware MUL computes CUR_TOK × 8 into the Flash codebook and copies 8 pre-dithered Bayer rows straight to @R2, stepping +$06 / +$0A over the VMU's 4-byte XRAM gap.",
    lines: [
      [2176, "blit_tile_8x8:"],
      [2177, "    ld CUR_TOK"],
      [2178, "    st C"],
      [2179, "    mov #$08, B"],
      [2180, "    mov #$00, ACC"],
      [2181, "    mul                         ; CUR_TOK * 8"],
      [2182, "    st TMP16_H"],
      [2183, "    ld C"],
      [2184, "    add PTR_CB_L"],
      [2185, "    st TRL"],
      [2190, "blit_ptr_8x8:"],
      [2192, "    mov #$00, XBNK"],
      [2193, "    bn TILE_ROW, 1, .bt_bnk_ok"],
      [2194, "    mov #$01, XBNK              ; bottom 16 LCD rows"],
      [2195, ".bt_bnk_ok:"],
      [2196, "    mov #$80, ACC"],
      [2197, "    bn TILE_ROW, 0, .bt_base_ok"],
      [2198, "    mov #$C0, ACC"],
      [2200, "    add TILE_COL"],
      [2201, "    st B0_R2"],
      [2204, ".bt_loop:"],
      [2205, "    ld ROW_IDX"],
      [2206, "    ldc"],
      [2207, "    st @R2"],
      [2208, "    ld B0_R2"],
      [2209, "    add #$06                    ; even -> odd scanline"],
      [2210, "    st B0_R2"],
      [null, "···"],
      [2216, "    ld B0_R2"],
      [2217, "    add #$0A                    ; odd -> even (+4B gap!)"],
      [2218, "    st B0_R2"],
      [2222, "    bne #$08, .bt_loop"],
    ],
  },
];

export function createCatCodeTour(container) {
  if (!container) {
    return { setVisible() {}, attachRom() {} };
  }

  const st = {
    visible: false,
    stepIdx: 0,
    playing: true,

    rom: null,
    meta: null,
    codebook: null,
    sigLut: null,
    tanLut: null,
    posLut: DEFAULT_POS_LUT,
    posPackedOff: 0,
    embLut: DEFAULT_POS_LUT,
    embPackedOff: 0,

    // Step 0: Ternary dot
    ternPresetIdx: 0,
    ternTritIdx: 0,

    // Step 1: MinGRU state
    preZ: 18,
    preH: -42,
    oldH: 72,
    layerIdx: 2, // Bank 0 h[2] by default to highlight the Bank 0/1 split!
    mingruDir: 1,

    // Step 2: Spatial Pos Embedding
    tilePos: 8, // Left Eye
    posByteIdx: 0,

    // Step 3: VQ-256 Tile Blitter
    blitPresetIdx: 0,
    blitRow: 0,

    accumMs: 0,
    lastTs: 0,
    rafId: 0,
  };

  container.innerHTML = `
    <div class="vct-shell">
      <div class="vct-toolbar">
        <div class="vct-file-meta">
          <span class="vct-file-badge">rom/vmu_cats.asm</span>
          <span class="vct-hw-note">Sanyo LC8670 &middot; 8-bit &middot; 466 / 512 B WRAM</span>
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
          <button type="button" class="vct-btn" id="cat-ct-prev" aria-label="Previous assembly block">&larr; Prev</button>
          <button type="button" class="vct-btn vct-btn-play is-active" id="cat-ct-play" aria-pressed="true">&#10074;&#10074; Pause</button>
          <button type="button" class="vct-btn" id="cat-ct-next" aria-label="Next assembly block">Next &rarr;</button>
        </div>
      </div>

      <div class="vct-stage" id="cat-ct-stage">
        <div class="vct-editor">
          <div class="vct-editor-head">
            <span class="vct-dots" aria-hidden="true"><i></i><i></i><i></i></span>
            <span class="vct-editor-file">vmu_cats.asm</span>
            <span class="vct-editor-range" id="cat-ct-range">L1163–1202</span>
          </div>
          <div class="vct-code-body" id="cat-ct-code">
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
          <svg class="vct-bridge-svg" id="cat-ct-bridge-svg" preserveAspectRatio="none">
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
            <path id="cat-ct-brace-path" class="vct-brace-stroke" fill="none" />
            <path id="cat-ct-conn-glow" class="vct-conn-glow" fill="none" />
            <path id="cat-ct-conn-path" class="vct-conn-stroke" fill="none" />
            <path id="cat-ct-conn-pulse" class="vct-conn-pulse" fill="none" />
            <circle id="cat-ct-conn-dot" r="4.5" class="vct-conn-dot" />
          </svg>
        </div>

        <div class="vct-mobile-link" aria-hidden="true">
          <span class="vct-mobile-link-line"></span>
          <span class="vct-mobile-link-tag" id="cat-ct-mobile-tag">L1163–1202 &rarr; Live LC8670 State</span>
          <span class="vct-mobile-link-line"></span>
        </div>

        <div class="vct-visual-col">
          <div class="vct-visual-card" id="cat-ct-visual-card">
            <div class="vct-vis-head">
              <span class="vct-vis-step" id="cat-ct-vis-step">01 / 04</span>
              <span class="vct-vis-tag" id="cat-ct-vis-tag"></span>
            </div>
            <h4 class="vct-vis-title" id="cat-ct-vis-title"></h4>
            <p class="vct-vis-desc" id="cat-ct-vis-desc"></p>

            <!-- Pane 0: 1.58-Bit Ternary Dot Product -->
            <div class="vct-pane" data-vct-pane="0">
              <div class="vct-chip-row" id="cat-ct-tern-presets">
                ${TERNARY_PRESETS.map(
                  (p, i) => `
                  <button type="button" class="vct-mini-chip${i === 0 ? " is-active" : ""}" data-tern-preset="${i}">${p.label}</button>
                `
                ).join("")}
              </div>
              <div class="vct-trit-row" id="cat-ct-trit-row"></div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="cat-ct-step-trit">Step Trit &rarr;</button>
                <span class="vct-zero-mul-badge">0 Hardware MULs</span>
              </div>
              <div class="vct-reg-grid" id="cat-ct-regs-0"></div>
            </div>

            <!-- Pane 1: MinGRU State Update across Bank 0/1 -->
            <div class="vct-pane" data-vct-pane="1" hidden>
              <div class="vct-chip-row" id="cat-ct-layer-btns">
                <button type="button" class="vct-mini-chip" data-mg-layer="0">Layer 0 · Bank 1 $10</button>
                <button type="button" class="vct-mini-chip" data-mg-layer="1">Layer 1 · Bank 1 $50</button>
                <button type="button" class="vct-mini-chip is-active" data-mg-layer="2">Layer 2 · Bank 0 $C0</button>
              </div>
              <div class="vct-mingru-viz" id="cat-ct-mingru-viz"></div>
              <div class="vct-sliders-2">
                <div class="vct-mini-ctrl">
                  <label class="vct-slider-lbl" for="cat-ct-prez">
                    <span>PRE_Z (gate)</span>
                    <span class="mono vct-accent" id="cat-ct-prez-val">+18 &rarr; z=160</span>
                  </label>
                  <input type="range" class="vct-range" id="cat-ct-prez" min="-100" max="100" value="18" />
                </div>
                <div class="vct-mini-ctrl">
                  <label class="vct-slider-lbl" for="cat-ct-preh">
                    <span>PRE_H (candidate)</span>
                    <span class="mono vct-teal" id="cat-ct-preh-val">-42 &rarr; h̃=-84</span>
                  </label>
                  <input type="range" class="vct-range" id="cat-ct-preh" min="-100" max="100" value="-42" />
                </div>
              </div>
              <div class="vct-reg-grid" id="cat-ct-regs-1"></div>
            </div>

            <!-- Pane 2: 24-Position Spatial Embeddings -->
            <div class="vct-pane" data-vct-pane="2" hidden>
              <div class="vct-pos-grid" id="cat-ct-pos-grid"></div>
              <div class="vct-emb-flow" id="cat-ct-pos-flow"></div>
              <div class="vct-mini-ctrl">
                <label class="vct-slider-lbl" for="cat-ct-pos-bi">
                  <span>Packed Byte ROW_IDX (0..31)</span>
                  <span class="mono vct-accent" id="cat-ct-pos-bi-val">byte 0 &rarr; x[0], x[1]</span>
                </label>
                <input type="range" class="vct-range" id="cat-ct-pos-bi" min="0" max="31" value="0" />
              </div>
              <div class="vct-reg-grid" id="cat-ct-regs-2"></div>
            </div>

            <!-- Pane 3: VQ-256 8x8 Tile Blitter to XRAM -->
            <div class="vct-pane" data-vct-pane="3" hidden>
              <div class="vct-chip-row" id="cat-ct-tile-btns">
                ${BLIT_TILES.map(
                  (t, i) => `
                  <button type="button" class="vct-mini-chip${i === 0 ? " is-active" : ""}" data-blit-tile="${i}">${t.label}</button>
                `
                ).join("")}
              </div>
              <div class="vct-glyph-layout">
                <div class="vct-lcd-box">
                  <div class="vct-lcd-cap">8&times;8 Bayer Tile &rarr; XRAM</div>
                  <canvas id="cat-ct-tile-canvas" width="160" height="160"></canvas>
                </div>
                <div class="vct-glyph-side" id="cat-ct-blit-side"></div>
              </div>
              <div class="vct-inline-actions">
                <button type="button" class="vct-act-btn" id="cat-ct-step-row">Copy Scanline &rarr;</button>
                <button type="button" class="vct-act-btn vct-act-ghost" id="cat-ct-toggle-bank">Toggle Top/Bottom Half</button>
              </div>
              <div class="vct-reg-grid" id="cat-ct-regs-3"></div>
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
    pills: Array.from(container.querySelectorAll("[data-vct-step]")),
    blocks: Array.from(container.querySelectorAll("[data-vct-block]")),
    panes: Array.from(container.querySelectorAll("[data-vct-pane]")),

    ternPresets: Array.from(container.querySelectorAll("[data-tern-preset]")),
    tritRow: container.querySelector("#cat-ct-trit-row"),
    btnStepTrit: container.querySelector("#cat-ct-step-trit"),
    regs0: container.querySelector("#cat-ct-regs-0"),

    layerBtns: Array.from(container.querySelectorAll("[data-mg-layer]")),
    mingruViz: container.querySelector("#cat-ct-mingru-viz"),
    preZ: container.querySelector("#cat-ct-prez"),
    preZVal: container.querySelector("#cat-ct-prez-val"),
    preH: container.querySelector("#cat-ct-preh"),
    preHVal: container.querySelector("#cat-ct-preh-val"),
    regs1: container.querySelector("#cat-ct-regs-1"),

    posGrid: container.querySelector("#cat-ct-pos-grid"),
    posFlow: container.querySelector("#cat-ct-pos-flow"),
    posBi: container.querySelector("#cat-ct-pos-bi"),
    posBiVal: container.querySelector("#cat-ct-pos-bi-val"),
    regs2: container.querySelector("#cat-ct-regs-2"),

    tileBtns: Array.from(container.querySelectorAll("[data-blit-tile]")),
    tileCanvas: container.querySelector("#cat-ct-tile-canvas"),
    blitSide: container.querySelector("#cat-ct-blit-side"),
    btnStepRow: container.querySelector("#cat-ct-step-row"),
    btnToggleBank: container.querySelector("#cat-ct-toggle-bank"),
    regs3: container.querySelector("#cat-ct-regs-3"),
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
    return Math.max(0, Math.min(255, Math.round(255 / (1 + Math.exp(-preZ / 32)))));
  }

  function tanLookup(preH) {
    const idx = (preH & 0xff) ^ 0x80;
    if (st.tanLut) return st.tanLut[idx];
    return Math.max(-127, Math.min(127, Math.round(127 * Math.tanh(preH / 32))));
  }

  // Step 0: Ternary Dot & Zero-Skip
  function renderStep0() {
    const preset = TERNARY_PRESETS[st.ternPresetIdx];
    const byte = preset.byte;
    const zeroSkip = byte === 0;
    const decode = [0, 1, -1, 0];

    let acc = 0;
    const cards = [];
    for (let t = 0; t < 4; t++) {
      const bits = (byte >> (t * 2)) & 0x03;
      const w = decode[bits];
      const act = preset.acts[t];
      const active = !zeroSkip && t === st.ternTritIdx;
      const done = zeroSkip || t <= st.ternTritIdx;
      if (done) acc += w * act;
      const op = zeroSkip ? "FAST SKIP" : (w === 1 ? "ADD @R0" : w === -1 ? "SUB @R0" : "SKIP");
      const cls = w === 1 ? "is-pos" : w === -1 ? "is-neg" : "is-zero";
      cards.push(`
        <div class="vct-trit-card ${cls}${active ? " is-active" : ""}">
          <span class="vct-trit-head"><span>Trit ${t}</span><code>${bits.toString(2).padStart(2, "0")}</code></span>
          <strong class="vct-trit-val">${w === 1 ? "+1" : w === -1 ? "−1" : "0"}</strong>
          <span class="vct-trit-op">${op}</span>
          <span class="vct-trit-x">@R0 = ${fmtSigned(act)}</span>
        </div>
      `);
    }
    dom.tritRow.innerHTML = cards.join("");

    const r0Addr = 0x90 + (zeroSkip ? 4 : st.ternTritIdx + 1);
    dom.regs0.innerHTML = regCells([
      ["DOT_TRITS", fmtHex2(byte), zeroSkip ? "teal" : "accent"],
      ["Branch", zeroSkip ? "BNZ → B1_R0+=4" : `Trit ${st.ternTritIdx}`, zeroSkip ? "teal" : ""],
      ["B1_R0 (@R0)", fmtHex2(r0Addr), "blue"],
      ["DOT_ACC", fmtSigned(acc), acc >= 0 ? "teal" : "accent"],
    ]);
  }

  // Step 1: MinGRU State Update across Bank 0/1
  function renderStep1() {
    const z = sigLookup(st.preZ);
    const ht = tanLookup(st.preH);
    const hOld = st.oldH;
    const keepW = 255 - z;
    const term1 = keepW * ((hOld & 0xff) ^ 0x80);
    const term2 = z * ((ht & 0xff) ^ 0x80);
    const hNew = toI8((((term1 + term2 + 128) >> 8) ^ 0x80) & 0xff);

    const keepPct = ((keepW / 255) * 100).toFixed(0);
    const writePct = ((z / 255) * 100).toFixed(0);
    const layerInfo = [
      { bank: "Bank 1", base: "$10..$4F", sym: "h[0]" },
      { bank: "Bank 1", base: "$50..$8F", sym: "h[1]" },
      { bank: "Bank 0", base: "$C0..$FF", sym: "h[2]" },
    ][st.layerIdx];

    dom.preZ.value = String(st.preZ);
    dom.preH.value = String(st.preH);
    dom.preZVal.textContent = `${fmtSigned(st.preZ)} → z=${z}`;
    dom.preHVal.textContent = `${fmtSigned(st.preH)} → h̃=${fmtSigned(ht)}`;

    dom.mingruViz.innerHTML = `
      <div class="vct-mg-row">
        <div class="vct-mg-box">
          <span>Old ${layerInfo.sym}</span>
          <strong>${fmtSigned(hOld)}</strong>
          <small>keep ${keepPct}%</small>
        </div>
        <div class="vct-mg-op">&times; ${keepW} +</div>
        <div class="vct-mg-box is-cand">
          <span>TANH(PRE_H)</span>
          <strong>${fmtSigned(ht)}</strong>
          <small>write ${writePct}%</small>
        </div>
        <div class="vct-mg-op">&rarr;</div>
        <div class="vct-mg-box is-out">
          <span>New ${layerInfo.sym}</span>
          <strong>${fmtSigned(hNew)}</strong>
          <small>${layerInfo.bank} ${layerInfo.base}</small>
        </div>
      </div>
      <div class="vct-mg-bar">
        <span style="width:${keepPct}%;background:#475569">Keep ${keepPct}%</span>
        <span style="width:${writePct}%;background:#E85D22">Write ${writePct}%</span>
      </div>
    `;

    dom.regs1.innerHTML = regCells([
      ["CUR_LAYER", `L${st.layerIdx} (${layerInfo.bank})`, st.layerIdx === 2 ? "accent" : "teal"],
      ["GATE_Z", `${z} (${fmtHex2(z)})`, "accent"],
      ["GATE_HT", fmtSigned(ht), "teal"],
      ["New h[l][i]", fmtSigned(hNew), "blue"],
    ]);
  }

  // Step 2: 24-Position Spatial Embeddings
  function renderStep2() {
    const p = st.tilePos;
    const bi = st.posByteIdx & 31;
    const k0 = bi * 2;
    const k1 = bi * 2 + 1;

    let posByte = ((p * 37 + bi * 13) & 0xff);
    let embByte = ((57 * 19 + bi * 7) & 0xff);
    let romAddr = 0x1800 + 11312 + 16 + p * 32 + bi;

    if (st.rom && st.posPackedOff > 0) {
      const pAddr = st.posPackedOff + p * 32 + bi;
      if (pAddr < st.rom.length) {
        posByte = st.rom[pAddr];
        romAddr = pAddr;
      }
      const eAddr = st.embPackedOff + 57 * 32 + bi;
      if (eAddr < st.rom.length) embByte = st.rom[eAddr];
    }

    const loP = posByte & 0x0f;
    const hiP = (posByte >> 4) & 0x0f;
    const pe0 = st.posLut[loP];
    const pe1 = st.posLut[hiP];
    const e0 = st.embLut[embByte & 0x0f];
    const e1 = st.embLut[(embByte >> 4) & 0x0f];
    const out0 = clampI8(e0 + pe0);
    const out1 = clampI8(e1 + pe1);

    dom.posBi.value = String(bi);
    dom.posBiVal.textContent = `byte ${bi} / 31 → x[${k0}], x[${k1}]`;

    // 6x4 clickable tile position grid
    let html = "";
    for (let i = 0; i < 24; i++) {
      html += `<button type="button" class="vct-pos-btn${i === p ? " is-active" : ""}" data-tour-pos="${i}" title="p=${i}: ${TILE_ZONES[i]}"><span>${i}</span><small>${TILE_ZONES[i]}</small></button>`;
    }
    dom.posGrid.innerHTML = html;
    dom.posGrid.querySelectorAll("[data-tour-pos]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setPlaying(false);
        st.tilePos = Number(btn.dataset.tourPos);
        renderStep2();
      });
    });

    dom.posFlow.innerHTML = `
      <div class="vct-flow-card">
        <span class="vct-flow-k">POS[${p}] @ ${fmtHex4(romAddr)}</span>
        <strong class="vct-flow-byte">${fmtHex2(posByte)}</strong>
        <span class="vct-flow-bits">hi <b>${hiP.toString(2).padStart(4, "0")}</b> &middot; lo <b>${loP.toString(2).padStart(4, "0")}</b></span>
      </div>
      <div class="vct-flow-arrow" aria-hidden="true">&rarr;</div>
      <div class="vct-flow-split">
        <div class="vct-nib-pill is-lo">
          <span>x[${k0}]: ${fmtSigned(e0)} + (${fmtSigned(pe0)})</span>
          <strong>= ${fmtSigned(out0)}</strong>
        </div>
        <div class="vct-nib-pill is-hi">
          <span>x[${k1}]: ${fmtSigned(e1)} + (${fmtSigned(pe1)})</span>
          <strong>= ${fmtSigned(out1)}</strong>
        </div>
      </div>
    `;

    dom.regs2.innerHTML = regCells([
      ["TILE_POS", `${p} (${TILE_ZONES[p]})`, "accent"],
      ["p × 32 + 16", fmtHex4(p * 32 + 16), "blue"],
      ["PRE_Z (B1 x)", fmtHex2(0x90 + k0), "teal"],
      ["Extra WRAM", "0 bytes!", "teal"],
    ]);
  }

  // Step 3: VQ-256 8x8 Tile Blitter into XRAM
  function renderStep3() {
    const preset = BLIT_TILES[st.blitPresetIdx];
    const activeRow = st.blitRow & 7;
    const tileRow = preset.row;
    const tileCol = preset.col;

    let bytes = new Uint8Array([0x00, 0x3C, 0x7E, 0xDB, 0xFF, 0x7E, 0x3C, 0x00]);
    if (st.codebook) {
      const off = (preset.id & 0xff) * 8;
      bytes = st.codebook.subarray(off, off + 8);
    }

    // Draw 8x8 zoomed olive LCD tile with active scanline highlight
    const ctx = dom.tileCanvas.getContext("2d");
    const cw = 160;
    const ch = 160;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (dom.tileCanvas.width !== cw * dpr) {
      dom.tileCanvas.width = cw * dpr;
      dom.tileCanvas.height = ch * dpr;
      dom.tileCanvas.style.width = `${cw}px`;
      dom.tileCanvas.style.height = `${ch}px`;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#9EB393";
    ctx.fillRect(0, 0, cw, ch);

    const pad = 8;
    const cell = (cw - pad * 2) / 8;
    for (let r = 0; r < 8; r++) {
      const stamped = r <= activeRow;
      for (let c = 0; c < 8; c++) {
        const bit = (bytes[r] & (0x80 >> c)) !== 0;
        const x = pad + c * cell;
        const y = pad + r * cell;
        if (stamped && bit) ctx.fillStyle = "#18261C";
        else if (!stamped && bit) ctx.fillStyle = "rgba(24, 38, 28, 0.24)";
        else ctx.fillStyle = "#92A788";
        ctx.fillRect(x + 1.5, y + 1.5, cell - 3, cell - 3);
      }
      if (r === activeRow) {
        ctx.strokeStyle = "#E85D22";
        ctx.lineWidth = 2.2;
        ctx.strokeRect(pad - 2, pad + r * cell, cw - pad * 2 + 4, cell);
      }
    }

    // Exact XRAM Bank & address calculation matching blit_ptr_8x8
    const xbnk = (tileRow & 2) ? 1 : 0;
    let xAddr = ((tileRow & 1) ? 0xC0 : 0x80) + tileCol;
    for (let r = 0; r < activeRow; r++) {
      xAddr += (r & 1) === 0 ? 0x06 : 0x0A;
    }
    const stride = (activeRow & 1) === 0 ? "+$06 (even→odd)" : "+$0A (odd→even, +4B gap!)";
    const rowByte = bytes[activeRow];

    dom.blitSide.innerHTML = `
      <div class="vct-gbytes">
        <span class="vct-gb-lbl">8 Flash Codebook Bytes (Tile #${preset.id})</span>
        <div class="vct-gb-row vct-gb-row-8">
          ${Array.from(bytes)
            .map(
              (bt, bi) => `
              <span class="vct-gb-chip${bi === activeRow ? " is-active" : ""}">
                <small>r${bi}</small>
                <strong>${fmtHex2(bt)}</strong>
              </span>
            `
            )
            .join("")}
        </div>
      </div>
      <div class="vct-gnib-box">
        <span>Row ${activeRow} Pixels (LDC &rarr; @R2)</span>
        <strong>${rowByte.toString(2).padStart(8, "0")} (${fmtHex2(rowByte)})</strong>
      </div>
      <div class="vct-gnib-box">
        <span>Next XRAM Stride</span>
        <strong>${stride}</strong>
      </div>
    `;

    dom.regs3.innerHTML = regCells([
      ["CUR_TOK", `#${preset.id} (×8 = ${fmtHex4(preset.id * 8)})`, "accent"],
      ["XBNK", `Bank ${xbnk} (y=${tileRow * 8 + activeRow})`, xbnk ? "accent" : "teal"],
      ["B0_R2 (@R2)", fmtHex2(xAddr), "blue"],
      ["ROW_IDX", `${activeRow} / 7`, ""],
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
        st.ternTritIdx = (st.ternTritIdx + 1) & 3;
        renderStep0();
      } else if (st.stepIdx === 1 && st.accumMs >= 60) {
        st.accumMs = 0;
        st.preZ += st.mingruDir * 2;
        if (st.preZ >= 84) {
          st.preZ = 84;
          st.mingruDir = -1;
        } else if (st.preZ <= -84) {
          st.preZ = -84;
          st.mingruDir = 1;
        }
        renderStep1();
      } else if (st.stepIdx === 2 && st.accumMs >= 850) {
        st.accumMs = 0;
        st.tilePos = (st.tilePos + 1) % 24;
        renderStep2();
      } else if (st.stepIdx === 3 && st.accumMs >= 650) {
        st.accumMs = 0;
        st.blitRow = (st.blitRow + 1) & 7;
        renderStep3();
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

  dom.ternPresets.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      st.ternPresetIdx = i;
      st.ternTritIdx = 0;
      dom.ternPresets.forEach((b, bi) => b.classList.toggle("is-active", bi === i));
      renderStep0();
    });
  });
  dom.btnStepTrit.addEventListener("click", () => {
    setPlaying(false);
    st.ternTritIdx = (st.ternTritIdx + 1) & 3;
    renderStep0();
  });

  dom.layerBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      st.layerIdx = Number(btn.dataset.mgLayer);
      dom.layerBtns.forEach((b) => b.classList.toggle("is-active", b === btn));
      renderStep1();
    });
  });
  dom.preZ.addEventListener("input", () => {
    setPlaying(false);
    st.preZ = Number(dom.preZ.value);
    renderStep1();
  });
  dom.preH.addEventListener("input", () => {
    setPlaying(false);
    st.preH = Number(dom.preH.value);
    renderStep1();
  });

  dom.posBi.addEventListener("input", () => {
    setPlaying(false);
    st.posByteIdx = Number(dom.posBi.value);
    renderStep2();
  });

  dom.tileBtns.forEach((btn, i) => {
    btn.addEventListener("click", () => {
      st.blitPresetIdx = i;
      st.blitRow = 0;
      dom.tileBtns.forEach((b, bi) => b.classList.toggle("is-active", bi === i));
      renderStep3();
    });
  });
  dom.btnStepRow.addEventListener("click", () => {
    setPlaying(false);
    st.blitRow = (st.blitRow + 1) & 7;
    renderStep3();
  });
  dom.btnToggleBank.addEventListener("click", () => {
    const p = BLIT_TILES[st.blitPresetIdx];
    p.row = (p.row + 2) & 3;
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
    attachRom(romBytes, meta) {
      if (!romBytes || !meta) return;
      const base = 0x1800;
      st.rom = romBytes;
      st.meta = meta;
      st.codebook = romBytes.subarray(base + meta.offCodebook, base + meta.offCodebook + meta.mTiles * 8);
      st.sigLut = romBytes.subarray(base + meta.offLuts, base + meta.offLuts + 256);
      st.tanLut = Int8Array.from(romBytes.subarray(base + meta.offLuts + 256, base + meta.offLuts + 512), toI8);
      st.embLut = Int8Array.from(romBytes.subarray(base + meta.offEmb, base + meta.offEmb + 16), toI8);
      st.embPackedOff = base + meta.offEmb + 16;
      st.posLut = Int8Array.from(romBytes.subarray(base + meta.offPos, base + meta.offPos + 16), toI8);
      st.posPackedOff = base + meta.offPos + 16;
      renderActiveVisual();
    },
  };
}
