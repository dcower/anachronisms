/**
 * Interactive Visual Pipeline & Ordered Bayer vs. Atkinson Seam Lab for CAT512.
 *
 * Three focused, zero-dependency interactive labs backed by the loaded vmu_cats.vms ROM:
 *   01. End-to-End 24-Tile Persian Cat Pipeline (Coat + Spatial Pos -> 3-Layer MinGRU -> VQ-256 -> 48x32 LCD)
 *   02. Ordered 4x4 Bayer vs. Atkinson Seam Lab (proving why Bayer phase-locks cleanly to 8x8 tiles)
 *   03. 1.58-Bit Ternary Byte Unpacker & 512-Byte WRAM Budget Map
 */

const TDEC = [0, 1, -1, 0];

const BAYER_4X4 = [
  [0, 8, 2, 10],
  [12, 4, 14, 6],
  [3, 11, 1, 9],
  [15, 7, 13, 5],
];

// Authentic generated 24-tile portraits from vmu_cats.vms across coats
const PIPELINE_CATS = [
  {
    id: 'white',
    label: 'White',
    coatTag: 'WHT',
    startTok: 257,
    seed: '0x4C3C',
    temp: 'CLM',
    tiles: [0, 28, 5, 5, 28, 1, 0, 18, 57, 49, 22, 1, 0, 28, 27, 46, 18, 3, 0, 18, 18, 18, 28, 3],
  },
  {
    id: 'ginger',
    label: 'Ginger',
    coatTag: 'GNG',
    startTok: 258,
    seed: '0x1998',
    temp: 'BAL',
    tiles: [4, 114, 114, 123, 125, 3, 8, 161, 196, 150, 70, 3, 11, 165, 147, 79, 60, 3, 8, 127, 149, 114, 39, 3],
  },
  {
    id: 'silver',
    label: 'Silver',
    coatTag: 'SLV',
    startTok: 259,
    seed: '0x1998',
    temp: 'BAL',
    tiles: [4, 113, 108, 123, 109, 3, 8, 70, 230, 214, 60, 3, 8, 165, 147, 120, 127, 3, 4, 127, 109, 114, 60, 3],
  },
  {
    id: 'black',
    label: 'Black',
    coatTag: 'BLK',
    startTok: 260,
    seed: '0x1998',
    temp: 'BAL',
    tiles: [4, 238, 204, 232, 235, 3, 8, 229, 246, 249, 235, 10, 11, 223, 219, 248, 233, 10, 11, 226, 240, 249, 186, 10],
  },
  {
    id: 'calico',
    label: 'Calico',
    coatTag: 'CAL',
    startTok: 261,
    seed: '0x1998',
    temp: 'BAL',
    tiles: [4, 114, 114, 114, 94, 3, 8, 114, 118, 118, 70, 10, 8, 94, 106, 87, 94, 10, 8, 114, 114, 114, 94, 10],
  },
];

// Human-readable anatomical zone for each of the 24 tile positions (6 cols x 4 rows)
const TILE_ZONES = [
  'Left Edge', 'Left Ear', 'Forehead L', 'Forehead R', 'Right Ear', 'Right Edge',
  'Left Edge', 'Left Cheek', 'Left Eye', 'Right Eye', 'Right Cheek', 'Right Edge',
  'Left Edge', 'Whiskers L', 'Button Nose', 'Mouth / Nose', 'Whiskers R', 'Right Edge',
  'Left Edge', 'Ruff / Neck', 'Chin Fur L', 'Chin Fur R', 'Ruff / Neck', 'Right Edge',
];

const TERNARY_SAMPLES = [
  { byte: 0x96, label: 'Mixed Row (0x96)', act: [28, -14, 42, -19] },
  { byte: 0x00, label: 'Zero-Skip (0x00)', act: [28, -14, 42, -19] },
  { byte: 0x59, label: 'MinGRU Gate (0x59)', act: [34, 18, -26, 15] },
  { byte: 0xA5, label: 'FFN Tile (0xA5)', act: [19, -27, 35, 12] },
];

const SEAM_COATS = {
  white:  { label: 'White Coat',  furBase: 0.78, earDark: 0.42, eyeDark: 0.10, bgVal: 0.94 },
  ginger: { label: 'Ginger Coat', furBase: 0.56, earDark: 0.30, eyeDark: 0.12, bgVal: 0.90 },
  black:  { label: 'Black Coat',  furBase: 0.24, earDark: 0.14, eyeDark: 0.08, bgVal: 0.92 },
};

function toI8(u) {
  return u >= 128 ? u - 256 : u;
}

function clampI8(v) {
  return v < -127 ? -127 : (v > 127 ? 127 : v);
}

function hex2(b) {
  return `0x${(b & 0xFF).toString(16).toUpperCase().padStart(2, '0')}`;
}

function fmtSigned(v) {
  return v > 0 ? `+${v}` : `${v}`;
}

/**
 * Synthesize a clean, continuous-tone 48×32 grayscale Persian cat portrait (values 0=black .. 1=white)
 * for the interactive Bayer vs. Atkinson Seam Lab.
 */
function buildGrayscaleCat(coatKey = 'white') {
  const cfg = SEAM_COATS[coatKey] || SEAM_COATS.white;
  const img = new Float32Array(48 * 32);

  for (let y = 0; y < 32; y++) {
    for (let x = 0; x < 48; x++) {
      // Normalized face coordinates centered at (23.5, 16.5)
      const dx = (x - 23.5) / 16.5;
      const dy = (y - 17.0) / 13.5;
      const rHead = Math.sqrt(dx * dx + dy * dy);

      let v = cfg.bgVal;

      // Fluffy oval Persian head + slight fur ruffle around rim
      const wave = 0.04 * Math.sin(Math.atan2(dy, dx) * 10);
      if (rHead < 1.0 + wave) {
        // Gentle radial shading: brighter center, softer edges
        const shade = Math.max(0, 1 - rHead * rHead * 0.38);
        v = cfg.furBase * (0.76 + 0.30 * shade);

        // Soft cheek puffs (lighter)
        const cL = Math.hypot((x - 16.5) / 5.5, (y - 21.5) / 4.2);
        const cR = Math.hypot((x - 30.5) / 5.5, (y - 21.5) / 4.2);
        if (cL < 1) v = Math.min(0.95, v + (1 - cL) * 0.14);
        if (cR < 1) v = Math.min(0.95, v + (1 - cR) * 0.14);

        // Forehead tabby/shadow contour
        if (coatKey === 'ginger' && y < 12 && Math.abs(x - 23.5) < 9) {
          const stripe = Math.sin((x - 23.5) * 1.1) * 0.08;
          v = Math.max(0.12, v - Math.max(0, stripe));
        }
      }

      // Left & right triangular Persian ears
      const inLeftEar = y >= 1 && y <= 11 && x >= 8 && x <= 18 &&
        (x - 8) >= (11 - y) * 0.45 && (18 - x) >= (11 - y) * 0.55;
      const inRightEar = y >= 1 && y <= 11 && x >= 29 && x <= 39 &&
        (x - 29) >= (11 - y) * 0.55 && (39 - x) >= (11 - y) * 0.45;
      if (inLeftEar || inRightEar) {
        const innerL = inLeftEar && y >= 4 && x >= 11 && x <= 15;
        const innerR = inRightEar && y >= 4 && x >= 32 && x <= 36;
        v = innerL || innerR ? cfg.earDark : cfg.furBase * 0.86;
      }

      // Expressive round Persian eyes
      const eL = Math.hypot((x - 17.5) / 3.1, (y - 14.5) / 2.5);
      const eR = Math.hypot((x - 29.5) / 3.1, (y - 14.5) / 2.5);
      if (eL < 1.05 || eR < 1.05) {
        const d = Math.min(eL, eR);
        v = cfg.eyeDark + d * 0.12;
        // Tiny specular glint in upper-left of each eye
        if ((Math.hypot(x - 16.5, y - 13.7) < 0.9) || (Math.hypot(x - 28.5, y - 13.7) < 0.9)) {
          v = 0.88;
        }
      }

      // Cute flat Persian button nose + tiny 'w' mouth
      const nose = Math.hypot((x - 23.5) / 2.1, (y - 18.8) / 1.3);
      if (nose < 1.0) {
        v = cfg.eyeDark + 0.08;
      }
      if (y === 21 && (Math.abs(x - 21.5) < 1.4 || Math.abs(x - 25.5) < 1.4)) {
        v = Math.min(v, 0.24);
      }
      if (y === 20 && Math.abs(x - 23.5) < 0.8) {
        v = Math.min(v, 0.24);
      }

      img[y * 48 + x] = Math.max(0, Math.min(1, v));
    }
  }
  return img;
}

/**
 * Ordered 4x4 Bayer dithering -> 1 = dark pixel ON, 0 = olive pixel OFF.
 */
function ditherBayer(gray) {
  const out = new Uint8Array(48 * 32);
  for (let y = 0; y < 32; y++) {
    for (let x = 0; x < 48; x++) {
      const thresh = (BAYER_4X4[y & 3][x & 3] + 0.5) / 16.0;
      out[y * 48 + x] = gray[y * 48 + x] < thresh ? 1 : 0;
    }
  }
  return out;
}

/**
 * Atkinson error-diffusion dithering.
 * When `tiledSeamSim` is true, simulates what happens when a 256-tile codebook
 * stitches independently quantized 8×8 error-diffused tiles together: each tile
 * resets/shifts its incoming diffusion residual independently, causing visible
 * seams along every 8-pixel boundary!
 */
function ditherAtkinson(gray, tiledSeamSim = true) {
  const buf = new Float32Array(gray);
  const out = new Uint8Array(48 * 32);

  if (!tiledSeamSim) {
    for (let y = 0; y < 32; y++) {
      for (let x = 0; x < 48; x++) {
        const idx = y * 48 + x;
        const old = buf[idx];
        const nv = old < 0.5 ? 0.0 : 1.0;
        out[idx] = nv === 0.0 ? 1 : 0;
        const err = (old - nv) / 8.0;
        if (x + 1 < 48) buf[idx + 1] += err;
        if (x + 2 < 48) buf[idx + 2] += err;
        if (y + 1 < 32) {
          if (x > 0) buf[idx + 47] += err;
          buf[idx + 48] += err;
          if (x + 1 < 48) buf[idx + 49] += err;
        }
        if (y + 2 < 32) buf[idx + 96] += err;
      }
    }
    return out;
  }

  // Independent per-8x8-tile Atkinson with VQ-256 boundary phase mismatch
  for (let tr = 0; tr < 4; tr++) {
    for (let tc = 0; tc < 6; tc++) {
      // Each tile in a codebook was dithered in a slightly different neighbor context
      const phaseBias = (((tr * 7 + tc * 13) % 5) - 2) * 0.055;
      const tile = new Float32Array(64);
      for (let r = 0; r < 8; r++) {
        for (let c = 0; c < 8; c++) {
          const val = gray[(tr * 8 + r) * 48 + (tc * 8 + c)];
          // Slight residual mismatch on top/left tile edge (where diffusion error was cut off)
          const edgeBump = (r === 0 || c === 0) ? phaseBias * 1.9 : phaseBias * 0.45;
          tile[r * 8 + c] = Math.max(0, Math.min(1, val + edgeBump));
        }
      }
      for (let r = 0; r < 8; r++) {
        for (let c = 0; c < 8; c++) {
          const i = r * 8 + c;
          const old = tile[i];
          const nv = old < 0.5 ? 0.0 : 1.0;
          out[(tr * 8 + r) * 48 + (tc * 8 + c)] = nv === 0.0 ? 1 : 0;
          const err = (old - nv) / 8.0;
          if (c + 1 < 8) tile[i + 1] += err;
          if (c + 2 < 8) tile[i + 2] += err;
          if (r + 1 < 8) {
            if (c > 0) tile[i + 7] += err;
            tile[i + 8] += err;
            if (c + 1 < 8) tile[i + 9] += err;
          }
          if (r + 2 < 8) tile[i + 16] += err;
        }
      }
    }
  }
  return out;
}

function drawOlive48x32(canvas, pixels, opts = {}) {
  const ctx = canvas.getContext('2d');
  const scale = opts.scale || 5;
  const w = 48 * scale;
  const h = 32 * scale;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  if (canvas.width !== w * dpr || canvas.height !== h * dpr) {
    canvas.width = w * dpr;
    canvas.height = h * dpr;
    canvas.style.width = `${w}px`;
    canvas.style.height = `${h}px`;
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  ctx.fillStyle = '#9EB393';
  ctx.fillRect(0, 0, w, h);

  const cell = Math.max(1, scale - 1);
  ctx.fillStyle = '#92A788';
  for (let y = 0; y < 32; y++) {
    for (let x = 0; x < 48; x++) {
      if (!pixels[y * 48 + x]) {
        ctx.fillRect(x * scale, y * scale, cell, cell);
      }
    }
  }

  ctx.fillStyle = '#18261C';
  for (let y = 0; y < 32; y++) {
    for (let x = 0; x < 48; x++) {
      if (pixels[y * 48 + x]) {
        ctx.fillRect(x * scale, y * scale, cell, cell);
      }
    }
  }

  if (opts.showGrid) {
    ctx.strokeStyle = opts.gridColor || 'rgba(232, 93, 34, 0.55)';
    ctx.lineWidth = 1;
    for (let c = 1; c < 6; c++) {
      const gx = c * 8 * scale - 0.5;
      ctx.beginPath();
      ctx.moveTo(gx, 0);
      ctx.lineTo(gx, h);
      ctx.stroke();
    }
    for (let r = 1; r < 4; r++) {
      const gy = r * 8 * scale - 0.5;
      ctx.beginPath();
      ctx.moveTo(0, gy);
      ctx.lineTo(w, gy);
      ctx.stroke();
    }
  }

  if (typeof opts.activeTile === 'number' && opts.activeTile >= 0 && opts.activeTile < 24) {
    const tr = Math.floor(opts.activeTile / 6);
    const tc = opts.activeTile % 6;
    ctx.strokeStyle = '#E85D22';
    ctx.lineWidth = 2;
    ctx.strokeRect(tc * 8 * scale + 1, tr * 8 * scale + 1, 8 * scale - 2, 8 * scale - 2);
  }
}

export function initVisualExplainer(rootEl, opts = {}) {
  if (!rootEl) return { attachRom() {} };

  const st = {
    rom: null,
    meta: null,
    codebook: null,
    embLut: null,
    posLut: null,
    embPackedOff: 0,
    posPackedOff: 0,

    // Lab 01: End-to-End Cat Pipeline
    catIdx: 0,
    tilePos: 8, // Starts on Left Eye so users immediately see an expressive tile!
    playing: false,
    timerId: 0,

    // Lab 02: Bayer vs Atkinson Seam Lab
    seamCoat: 'white',
    showSeamGrid: true,
    seamSim: true,

    // Lab 03: Ternary Byte Unpacker
    ternByte: 0x96,
    ternAct: [28, -14, 42, -19],
  };

  rootEl.innerHTML = `
    <!-- Lab 01: End-to-End 24-Tile Persian Cat Pipeline -->
    <article class="vexp-card">
      <div class="vexp-head">
        <div>
          <span class="vexp-num">01 / Interactive Pipeline</span>
          <h3>From coat prompt to 48&times;32 Persian cat in 24 tile steps</h3>
          <p class="vexp-desc">
            Instead of painting 1,536 pixels with a CNN, the VMU treats the screen as a 6&times;4 grid of
            8&times;8 tiles. At each step <code>p = 0..23</code>, a 3-layer 1.58-bit MinGRU updates its
            192-byte memory, picks one of 256 codebook tiles, and copies 8 bytes straight to the LCD.
          </p>
        </div>
        <div class="cat-pipe-controls">
          <div class="segmented" role="group" aria-label="Pipeline coat preset">
            ${PIPELINE_CATS.map((c, i) => `
              <button type="button" class="seg-btn${i === 0 ? ' is-active' : ''}" data-pipe-cat="${i}">${c.label}</button>
            `).join('')}
          </div>
          <button type="button" class="vct-act-btn" id="pipe-play-btn">&#9654; Animate 24 Tiles</button>
        </div>
      </div>

      <div class="cat-pipe-grid">
        <!-- Stage 1: Coat + Spatial Position -->
        <div class="cat-pipe-stage">
          <div class="cat-stage-head">
            <span class="cat-stage-num">1</span>
            <strong>Coat + Spatial Grid</strong>
          </div>
          <p class="cat-stage-sub">Tap any cell in the 6&times;4 grid to inspect position <code>p</code>:</p>
          <div class="cat-pos-grid" id="pipe-pos-grid"></div>
          <div class="cat-stage-meta" id="pipe-pos-meta"></div>
        </div>

        <!-- Stage 2: 3-Layer MinGRU + Reused FFN -->
        <div class="cat-pipe-stage">
          <div class="cat-stage-head">
            <span class="cat-stage-num">2</span>
            <strong>3-Layer MinGRU (192 B State)</strong>
          </div>
          <p class="cat-stage-sub">Fixed-size recurrent state remembers the ears &amp; eyes already drawn:</p>
          <div class="cat-mingru-stack" id="pipe-mingru-stack">
            <div class="cat-layer-row">
              <span class="cat-layer-tag is-b1">L0 · B1</span>
              <span class="cat-layer-desc">h[0] (64 B) + 3&times;48 FFN</span>
              <span class="cat-layer-bar"><i style="width:76%"></i></span>
            </div>
            <div class="cat-layer-row">
              <span class="cat-layer-tag is-b1">L1 · B1</span>
              <span class="cat-layer-desc">h[1] (64 B) + 3&times;48 FFN</span>
              <span class="cat-layer-bar"><i style="width:84%"></i></span>
            </div>
            <div class="cat-layer-row">
              <span class="cat-layer-tag is-b0">L2 · B0</span>
              <span class="cat-layer-desc">h[2] (64 B) + 3&times;48 FFN</span>
              <span class="cat-layer-bar"><i style="width:92%"></i></span>
            </div>
          </div>
          <div class="cat-ffn-note">
            All 3 sequential 48-wide ReLU FFN passes reuse the exact same 48 B <code>tmp</code> scratch buffer in Bank 1.
          </div>
        </div>

        <!-- Stage 3: Winning VQ-256 Tile -->
        <div class="cat-pipe-stage">
          <div class="cat-stage-head">
            <span class="cat-stage-num">3</span>
            <strong>256-Tile Codebook Blit</strong>
          </div>
          <p class="cat-stage-sub">Winning 8&times;8 tile copied straight from Flash into XRAM:</p>
          <div class="cat-tile-zoom-wrap">
            <canvas id="pipe-tile-canvas" width="96" height="96" aria-label="Zoomed 8x8 tile"></canvas>
            <div class="cat-tile-bytes" id="pipe-tile-bytes"></div>
          </div>
        </div>

        <!-- Stage 4: Live 48x32 Cat Reveal -->
        <div class="cat-pipe-stage cat-pipe-lcd-stage">
          <div class="cat-stage-head">
            <span class="cat-stage-num">4</span>
            <strong>48&times;32 Olive LCD</strong>
          </div>
          <div class="cat-lcd-frame">
            <canvas id="pipe-lcd-canvas" width="240" height="160" aria-label="48 by 32 Persian cat progress"></canvas>
          </div>
          <div class="cat-slider-row">
            <label for="pipe-step-slider" class="mono">Tile <strong id="pipe-step-lbl">9 / 24</strong></label>
            <input type="range" id="pipe-step-slider" class="vct-range" min="0" max="23" value="8" />
          </div>
        </div>
      </div>
    </article>

    <!-- Lab 02: Interactive Ordered 4x4 Bayer vs. Atkinson Seam Lab -->
    <article class="vexp-card">
      <div class="vexp-head">
        <div>
          <span class="vexp-num">02 / Why Ordered Bayer?</span>
          <h3>Ordered 4&times;4 Bayer vs. Atkinson Error Diffusion</h3>
          <p class="vexp-desc">
            Error-diffusion dithering (like classic Mac Atkinson) bleeds rounding error across neighboring
            pixels. Once you slice a cat into reusable 8&times;8 tiles, that cross-tile error breaks at every
            edge and leaves blocky seams. Ordered 4&times;4 Bayer repeats cleanly twice per 8-pixel tile,
            phase-locking to the grid with <strong>zero tile seams</strong>.
          </p>
        </div>
        <div class="cat-pipe-controls">
          <div class="segmented" role="group" aria-label="Coat tone">
            <button type="button" class="seg-btn is-active" data-seam-coat="white">White</button>
            <button type="button" class="seg-btn" data-seam-coat="ginger">Ginger</button>
            <button type="button" class="seg-btn" data-seam-coat="black">Black</button>
          </div>
          <button type="button" class="vct-act-btn is-active" id="seam-grid-btn" aria-pressed="true">8&times;8 Grid: ON</button>
        </div>
      </div>

      <div class="seam-lab-grid">
        <div class="seam-card is-winner">
          <div class="seam-card-head">
            <strong>Ordered 4&times;4 Bayer</strong>
            <span class="seam-badge is-good">Zero tile seams &middot; Shipped</span>
          </div>
          <div class="cat-lcd-frame">
            <canvas id="seam-bayer-canvas" width="240" height="160" aria-label="Ordered 4x4 Bayer dithered cat"></canvas>
          </div>
          <p class="seam-caption">
            Every pixel compares only against <code>BAYER[y &amp; 3][x &amp; 3]</code>. Because 4 divides 8,
            adjacent tiles meet in perfect lockstep—even when stitched from different cats.
          </p>
        </div>

        <div class="seam-card">
          <div class="seam-card-head">
            <strong>Atkinson Error Diffusion</strong>
            <span class="seam-badge is-bad">Boundary seams on tiles</span>
          </div>
          <div class="cat-lcd-frame">
            <canvas id="seam-atkinson-canvas" width="240" height="160" aria-label="Atkinson dithered cat showing 8x8 seams"></canvas>
          </div>
          <p class="seam-caption">
            Each pixel pushes 1/8 error right and down. Cutting the image into a 256-tile codebook snaps
            those error trails at every 8-pixel boundary, leaving visible grid lines across fur.
          </p>
        </div>

        <div class="seam-matrix-card">
          <div class="seam-card-head">
            <strong>4&times;4 Phase Lock</strong>
            <span class="mono" style="font-size:0.72rem;color:var(--ink-muted)">8 = 2 &times; 4</span>
          </div>
          <div class="bayer-matrix-grid" id="bayer-matrix-grid" aria-label="4 by 4 Bayer threshold matrix"></div>
          <p class="seam-caption">
            Two 4&times;4 blocks fit horizontally and vertically inside one 8&times;8 VMU tile, so the
            dither pattern always resets to cell <code>0</code> at every tile edge.
          </p>
        </div>
      </div>
    </article>

    <!-- Lab 03: 1.58-Bit Ternary Byte Unpacker & 512-Byte RAM Budget -->
    <article class="vexp-card">
      <div class="vexp-head">
        <div>
          <span class="vexp-num">03 / Weights &amp; Memory</span>
          <h3>Four 1.58-bit weights per byte, 466 bytes of RAM total</h3>
          <p class="vexp-desc">
            Packing four ternary weights (<code>-1, 0, +1</code>) into every Flash byte replaces slow
            multiplies with pure <code>ADD</code>, <code>SUB</code>, and a fast zero-skip—leaving room for the
            entire 3-layer model inside 512 bytes of RAM.
          </p>
        </div>
      </div>

      <div class="cat-bottom-split">
        <!-- Left: Interactive Ternary Byte Unpacker -->
        <div class="cat-subpanel">
          <div class="cat-subpanel-head">
            <strong>1.58-Bit Ternary Byte Unpacker</strong>
            <span class="vct-zero-mul-badge">0 Hardware MULs</span>
          </div>
          <div class="vct-chip-row" id="tern-preset-row">
            ${TERNARY_SAMPLES.map((s, i) => `
              <button type="button" class="vct-mini-chip${i === 0 ? ' is-active' : ''}" data-tern-idx="${i}">${s.label}</button>
            `).join('')}
          </div>
          <div class="tern-bits-bar" id="tern-bits-bar"></div>
          <div class="tern-trits-grid" id="tern-trits-grid"></div>
          <div class="tern-sum-bar" id="tern-sum-bar"></div>
        </div>

        <!-- Right: 512-Byte WRAM Budget Comparison -->
        <div class="cat-subpanel">
          <div class="cat-subpanel-head">
            <strong>Why Not a CNN? The 512-Byte Wall</strong>
            <span class="mono" style="font-size:0.74rem;color:var(--accent)">466 / 512 B active</span>
          </div>

          <div class="ram-compare-list">
            <div class="ram-cmp-item">
              <div class="ram-cmp-top">
                <span>Single 8&times;8&times;16 CNN feature map</span>
                <strong class="is-over">1,024 B (2&times; OOM)</strong>
              </div>
              <div class="ram-cmp-track">
                <div class="ram-cmp-bar is-over" style="width:100%"></div>
                <span class="ram-limit-tick" style="left:50%" title="512 B VMU hardware limit">512 B limit</span>
              </div>
            </div>

            <div class="ram-cmp-item">
              <div class="ram-cmp-top">
                <span>3-layer Transformer KV cache (24 tiles)</span>
                <strong class="is-over">9,216 B (18&times; OOM)</strong>
              </div>
              <div class="ram-cmp-track">
                <div class="ram-cmp-bar is-over" style="width:100%"></div>
                <span class="ram-limit-tick" style="left:50%">512 B limit</span>
              </div>
            </div>

            <div class="ram-cmp-item">
              <div class="ram-cmp-top">
                <span><strong>CAT512</strong> 3-layer MinGRU (all 24 tiles)</span>
                <strong class="is-fit">466 / 512 B (46 B spare)</strong>
              </div>
              <div class="ram-stacked-bar" aria-label="466 of 512 bytes WRAM breakdown">
                <span style="width:37.5%;background:#E85D22" title="Hidden state h[0..2]: 192 B">192B</span>
                <span style="width:12.5%;background:#2B6CB0" title="Activation x: 64 B">64</span>
                <span style="width:9.4%;background:#0D9488" title="Reused FFN tmp: 48 B">48</span>
                <span style="width:4.7%;background:#B45309" title="Top-12 tiles: 24 B"></span>
                <span style="width:6.2%;background:#7C3AED" title="Stack: 32 B"></span>
                <span style="width:20.7%;background:#475569" title="Control, pointers, HUD cache: 106 B">106</span>
                <span style="width:9.0%;background:var(--free-bar-bg);color:var(--ink-2)" title="Free headroom: 46 B"></span>
              </div>
            </div>
          </div>

          <div class="ram-flash-row">
            <span><strong>Flash ROM:</strong> 51,712 B (101 VMU blocks)</span>
            <span><strong>Codebook:</strong> 256 tiles &middot; 2 KB</span>
            <span><strong>Weights:</strong> 45.2 KB</span>
          </div>
        </div>
      </div>
    </article>

    <!-- Lab 04: 256-Token Lossless 4x2 Tile Codebook Explorer -->
    <article class="vexp-card cb42-card" id="codebook-4x2-explorer" aria-label="Interactive 256-token 4 by 2 tile codebook explorer">
      <div class="vexp-head">
        <div>
          <span class="vexp-num">04 / Lossless 4&times;2 Codebook</span>
          <h3>Every possible 1-bit 4&times;2 LCD tile (0x00&ndash;0xFF)</h3>
          <p class="vexp-desc">
            A 1-bit <code>4&times;2</code> patch has exactly 8 pixels, so all <code>2<sup>8</sup> = 256</code>
            possible bitmaps form a complete lossless dictionary. Hover or click any tile in the 16&times;16
            codebook—or any of the 12&times;16 cells on the live Persian cat—to trace every matching cell.
          </p>
        </div>
      </div>

      <div class="cb42-layout">
        <div class="cb42-left">
          <div class="cb42-panel-head">
            <strong>16&times;16 Tile Codebook (256 patterns)</strong>
            <span class="mono cb42-used-pill" id="cb42-used-pill">— / 256 active in cat</span>
          </div>
          <div class="cb42-canvas-frame">
            <canvas id="cb42-grid-canvas" width="384" height="256"
                    aria-label="16 by 16 grid of all 256 4 by 2 1-bit pixel patterns"></canvas>
          </div>
          <div class="cb42-legend">
            <span><i class="cb42-swatch is-present"></i>Used in current cat</span>
            <span><i class="cb42-swatch is-selected"></i>Selected / hovered token</span>
          </div>
        </div>

        <div class="cb42-right">
          <div class="cb42-panel-head">
            <strong>Live 48&times;32 Cat (12&times;16 cells)</strong>
            <span class="mono cb42-cell-meta" id="cb42-cell-meta">Hover a cell or token</span>
          </div>
          <div class="cb42-canvas-frame cb42-cat-frame">
            <canvas id="cb42-cat-canvas" width="288" height="192"
                    aria-label="Live 48 by 32 Persian cat decomposed into 12 by 16 4 by 2 cells"></canvas>
          </div>

          <div class="cb42-inspector" id="cb42-inspector">
            <canvas id="cb42-zoom-canvas" width="96" height="56" aria-label="Magnified 4 by 2 tile bitmap"></canvas>
            <div class="cb42-meta-grid">
              <div class="cb42-meta-row">
                <span class="cb42-k">Token ID</span>
                <strong class="mono" id="cb42-id">0x00 (#0)</strong>
              </div>
              <div class="cb42-meta-row">
                <span class="cb42-k">Bits (Row 0 / 1)</span>
                <strong class="mono" id="cb42-bits">0000 / 0000</strong>
              </div>
              <div class="cb42-meta-row">
                <span class="cb42-k">Ink Density</span>
                <strong class="mono" id="cb42-pop">0 / 8 px</strong>
              </div>
              <div class="cb42-meta-row">
                <span class="cb42-k">Cat Usage</span>
                <strong class="mono" id="cb42-count">0 / 192 cells (0.0%)</strong>
              </div>
            </div>
          </div>
        </div>
      </div>
    </article>
  `;

  const dom = {
    catBtns: Array.from(rootEl.querySelectorAll('[data-pipe-cat]')),
    playBtn: rootEl.querySelector('#pipe-play-btn'),
    posGrid: rootEl.querySelector('#pipe-pos-grid'),
    posMeta: rootEl.querySelector('#pipe-pos-meta'),
    tileCanvas: rootEl.querySelector('#pipe-tile-canvas'),
    tileBytes: rootEl.querySelector('#pipe-tile-bytes'),
    lcdCanvas: rootEl.querySelector('#pipe-lcd-canvas'),
    stepSlider: rootEl.querySelector('#pipe-step-slider'),
    stepLbl: rootEl.querySelector('#pipe-step-lbl'),

    seamCoatBtns: Array.from(rootEl.querySelectorAll('[data-seam-coat]')),
    seamGridBtn: rootEl.querySelector('#seam-grid-btn'),
    bayerCanvas: rootEl.querySelector('#seam-bayer-canvas'),
    atkinsonCanvas: rootEl.querySelector('#seam-atkinson-canvas'),
    bayerMatrix: rootEl.querySelector('#bayer-matrix-grid'),

    ternPresetBtns: Array.from(rootEl.querySelectorAll('[data-tern-idx]')),
    ternBitsBar: rootEl.querySelector('#tern-bits-bar'),
    ternTritsGrid: rootEl.querySelector('#tern-trits-grid'),
    ternSumBar: rootEl.querySelector('#tern-sum-bar'),
  };

  function getCodebookTile(tileId) {
    if (st.codebook) {
      const off = (tileId & 0xFF) * 8;
      return st.codebook.subarray(off, off + 8);
    }
    // Fallback pattern before ROM finishes fetching
    const fb = new Uint8Array(8);
    for (let r = 0; r < 8; r++) fb[r] = ((tileId + r * 17) & 0xFF);
    return fb;
  }

  function renderPipeline() {
    const cat = PIPELINE_CATS[st.catIdx];
    const p = st.tilePos;
    const row = Math.floor(p / 6);
    const col = p % 6;
    const tileId = cat.tiles[p];
    const prevTok = p === 0 ? cat.startTok : cat.tiles[p - 1];
    const prevLabel = p === 0 ? `<${cat.coatTag}>` : `Tile #${prevTok}`;

    dom.stepSlider.value = String(p);
    dom.stepLbl.textContent = `${p + 1} / 24`;

    // 6x4 spatial position grid
    let gridHtml = '';
    for (let i = 0; i < 24; i++) {
      const cls = i === p ? 'is-active' : (i < p ? 'is-done' : '');
      gridHtml += `<button type="button" class="cat-pos-cell ${cls}" data-pos-cell="${i}" title="p=${i}: ${TILE_ZONES[i]}">${i}</button>`;
    }
    dom.posGrid.innerHTML = gridHtml;
    dom.posGrid.querySelectorAll('[data-pos-cell]').forEach((btn) => {
      btn.addEventListener('click', () => {
        stopPlay();
        st.tilePos = Number(btn.dataset.posCell);
        renderPipeline();
      });
    });

    // Real EMB + POS sample from loaded ROM
    let embSample = '+18', posSample = '-12', sumSample = '+6';
    if (st.rom && st.embLut && st.posLut) {
      const eByte = st.rom[st.embPackedOff + prevTok * 32];
      const pByte = st.rom[st.posPackedOff + p * 32];
      const ev = st.embLut[eByte & 0x0F];
      const pv = st.posLut[pByte & 0x0F];
      embSample = fmtSigned(ev);
      posSample = fmtSigned(pv);
      sumSample = fmtSigned(clampI8(ev + pv));
    }

    dom.posMeta.innerHTML = `
      <div><span>Zone:</span> <strong>${TILE_ZONES[p]}</strong> <code>(${col}, ${row})</code></div>
      <div><span>Input:</span> <code>${prevLabel}</code> + <code>POS[${p}]</code></div>
      <div class="mono" style="font-size:0.74rem;color:var(--ink-2)">x[0] = clamp(${embSample} + ${posSample}) = <strong>${sumSample}</strong></div>
    `;

    // Zoomed 8x8 winning tile
    const tBytes = getCodebookTile(tileId);
    const tCtx = dom.tileCanvas.getContext('2d');
    const tScale = 12;
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (dom.tileCanvas.width !== 96 * dpr) {
      dom.tileCanvas.width = 96 * dpr;
      dom.tileCanvas.height = 96 * dpr;
      dom.tileCanvas.style.width = '96px';
      dom.tileCanvas.style.height = '96px';
    }
    tCtx.setTransform(dpr, 0, 0, dpr, 0, 0);
    tCtx.fillStyle = '#9EB393';
    tCtx.fillRect(0, 0, 96, 96);
    for (let r = 0; r < 8; r++) {
      for (let c = 0; c < 8; c++) {
        const on = (tBytes[r] & (0x80 >> c)) !== 0;
        tCtx.fillStyle = on ? '#18261C' : '#92A788';
        tCtx.fillRect(c * tScale + 1, r * tScale + 1, tScale - 2, tScale - 2);
      }
    }

    dom.tileBytes.innerHTML = `
      <div class="cat-tile-id">Tile <strong>#${tileId}</strong> <span class="mono">(${cat.coatTag} &middot; ${cat.seed})</span></div>
      <div class="cat-bytes-grid">
        ${Array.from(tBytes).map((b, r) => `<span>r${r}: <b>${hex2(b)}</b></span>`).join('')}
      </div>
    `;

    // Build 48x32 pixel buffer up to tile p
    const px = new Uint8Array(48 * 32);
    for (let i = 0; i <= p; i++) {
      const tr = Math.floor(i / 6);
      const tc = i % 6;
      const tb = getCodebookTile(cat.tiles[i]);
      for (let r = 0; r < 8; r++) {
        const byte = tb[r];
        const dstY = (tr * 8 + r) * 48 + tc * 8;
        for (let c = 0; c < 8; c++) {
          px[dstY + c] = (byte & (0x80 >> c)) ? 1 : 0;
        }
      }
    }
    drawOlive48x32(dom.lcdCanvas, px, { scale: 5, showGrid: true, gridColor: 'rgba(24,38,28,0.16)', activeTile: p });
  }

  function stopPlay() {
    st.playing = false;
    if (st.timerId) {
      clearInterval(st.timerId);
      st.timerId = 0;
    }
    dom.playBtn.textContent = '▶ Animate 24 Tiles';
    dom.playBtn.classList.remove('is-active');
  }

  function togglePlay() {
    if (st.playing) {
      stopPlay();
      return;
    }
    st.playing = true;
    if (st.tilePos >= 23) st.tilePos = 0;
    dom.playBtn.textContent = '❚❚ Pause';
    dom.playBtn.classList.add('is-active');
    renderPipeline();
    st.timerId = setInterval(() => {
      if (st.tilePos >= 23) {
        stopPlay();
        return;
      }
      st.tilePos++;
      renderPipeline();
    }, 180);
  }

  function renderSeamLab() {
    const gray = buildGrayscaleCat(st.seamCoat);
    const bayerPx = ditherBayer(gray);
    const atkPx = ditherAtkinson(gray, st.seamSim);

    drawOlive48x32(dom.bayerCanvas, bayerPx, {
      scale: 5,
      showGrid: st.showSeamGrid,
      gridColor: 'rgba(13, 148, 136, 0.55)',
    });
    drawOlive48x32(dom.atkinsonCanvas, atkPx, {
      scale: 5,
      showGrid: st.showSeamGrid,
      gridColor: 'rgba(232, 93, 34, 0.65)',
    });

    // Render 4x4 Bayer threshold matrix cells
    dom.bayerMatrix.innerHTML = BAYER_4X4.flat()
      .map((val) => {
        const shade = Math.round(245 - (val / 15) * 110);
        const ink = val >= 10 ? '#FFFFFF' : '#181A1D';
        return `<span class="bayer-cell" style="background:rgb(${shade},${shade - 3},${shade - 8});color:${ink}">${val}</span>`;
      })
      .join('');
  }

  function renderTernary() {
    const byte = st.ternByte & 0xFF;
    const isZeroSkip = byte === 0;
    const trits = [0, 1, 2, 3].map((k) => {
      const bits = (byte >> (k * 2)) & 0x03;
      const w = TDEC[bits];
      const act = st.ternAct[k];
      return { k, bits, w, act, contrib: w * act };
    });

    const binStr = byte.toString(2).padStart(8, '0');
    dom.ternBitsBar.innerHTML = `
      <span class="mono">Flash Byte <strong>${hex2(byte)}</strong></span>
      <span class="mono tern-bin">${binStr.slice(0, 2)} ${binStr.slice(2, 4)} ${binStr.slice(4, 6)} ${binStr.slice(6, 8)}</span>
      <span class="tern-skip-pill${isZeroSkip ? ' is-hit' : ''}">
        ${isZeroSkip ? 'ZERO-SKIP HIT! B1_R0 += 4 (1 branch)' : 'Click any trit below to cycle 0 / +1 / −1'}
      </span>
    `;

    dom.ternTritsGrid.innerHTML = trits.map((t) => {
      const bitStr = t.bits.toString(2).padStart(2, '0');
      const op = t.w === 1 ? `ADD (${fmtSigned(t.act)})` : t.w === -1 ? `SUB (${fmtSigned(-t.act)})` : 'SKIP (0)';
      const cls = t.w === 1 ? 'is-pos' : (t.w === -1 ? 'is-neg' : 'is-zero');
      return `
        <button type="button" class="tern-trit-card ${cls}" data-cycle-trit="${t.k}">
          <span class="tern-trit-top"><span>Trit ${t.k}</span><code>${bitStr}</code></span>
          <strong class="tern-trit-w">${t.w === 1 ? '+1' : t.w === -1 ? '−1' : '0'}</strong>
          <span class="tern-trit-act">x[${t.k}] = ${fmtSigned(t.act)}</span>
          <span class="tern-trit-op">${op}</span>
        </button>
      `;
    }).join('');

    dom.ternTritsGrid.querySelectorAll('[data-cycle-trit]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const k = Number(btn.dataset.cycleTrit);
        const curBits = (st.ternByte >> (k * 2)) & 0x03;
        // Cycle 00 (0) -> 01 (+1) -> 10 (-1) -> 00 (0)
        const nextBits = curBits === 0 ? 1 : (curBits === 1 ? 2 : 0);
        st.ternByte = (st.ternByte & ~(0x03 << (k * 2))) | (nextBits << (k * 2));
        dom.ternPresetBtns.forEach((b) => b.classList.remove('is-active'));
        renderTernary();
      });
    });

    const total = trits.reduce((acc, t) => acc + t.contrib, 0);
    dom.ternSumBar.innerHTML = `
      <span>16-bit Accumulator Delta:</span>
      <strong class="mono">${trits.map((t) => fmtSigned(t.contrib)).join(' + ')} = ${fmtSigned(total)}</strong>
    `;
  }

  // Event listeners
  dom.catBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      stopPlay();
      st.catIdx = Number(btn.dataset.pipeCat);
      dom.catBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
      renderPipeline();
    });
  });

  dom.stepSlider.addEventListener('input', () => {
    stopPlay();
    st.tilePos = Number(dom.stepSlider.value);
    renderPipeline();
  });

  dom.playBtn.addEventListener('click', togglePlay);

  dom.seamCoatBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      st.seamCoat = btn.dataset.seamCoat;
      dom.seamCoatBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
      renderSeamLab();
    });
  });

  dom.seamGridBtn.addEventListener('click', () => {
    st.showSeamGrid = !st.showSeamGrid;
    dom.seamGridBtn.classList.toggle('is-active', st.showSeamGrid);
    dom.seamGridBtn.setAttribute('aria-pressed', String(st.showSeamGrid));
    dom.seamGridBtn.textContent = st.showSeamGrid ? '8×8 Grid: ON' : '8×8 Grid: OFF';
    renderSeamLab();
  });

  dom.ternPresetBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      const idx = Number(btn.dataset.ternIdx);
      const sample = TERNARY_SAMPLES[idx];
      if (!sample) return;
      st.ternByte = sample.byte;
      st.ternAct = sample.act.slice();
      dom.ternPresetBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
      renderTernary();
    });
  });

  renderPipeline();
  renderSeamLab();
  renderTernary();

  // ── Lab 04: 256-Token 1-Bit 4×2 Tile Codebook Explorer ──────────────────
  const cbGridCanvas = rootEl.querySelector('#cb42-grid-canvas');
  const cbCatCanvas = rootEl.querySelector('#cb42-cat-canvas');
  const cbZoomCanvas = rootEl.querySelector('#cb42-zoom-canvas');
  const cbUsedPill = rootEl.querySelector('#cb42-used-pill');
  const cbCellMeta = rootEl.querySelector('#cb42-cell-meta');
  const cbIdEl = rootEl.querySelector('#cb42-id');
  const cbBitsEl = rootEl.querySelector('#cb42-bits');
  const cbPopEl = rootEl.querySelector('#cb42-pop');
  const cbCountEl = rootEl.querySelector('#cb42-count');

  const cbState = {
    pixels: new Uint8Array(48 * 32),
    cellTokens: new Uint8Array(12 * 16), // 192 cells
    counts: new Uint16Array(256),
    uniqueUsed: 0,
    selectedTok: 0xAA,
    hoverTok: -1,
    hoverCell: -1,
    lastSig: -1,
    hasLivePixels: false,
  };

  function recomputeCat4x2() {
    cbState.counts.fill(0);
    let unique = 0;
    const px = cbState.pixels;
    for (let ty = 0; ty < 16; ty++) {
      for (let tx = 0; tx < 12; tx++) {
        let tok = 0;
        for (let dy = 0; dy < 2; dy++) {
          const rowOff = (ty * 2 + dy) * 48 + tx * 4;
          for (let dx = 0; dx < 4; dx++) {
            tok = (tok << 1) | (px[rowOff + dx] ? 1 : 0);
          }
        }
        cbState.cellTokens[ty * 12 + tx] = tok;
        if (cbState.counts[tok] === 0) unique++;
        cbState.counts[tok]++;
      }
    }
    cbState.uniqueUsed = unique;
    if (cbUsedPill) cbUsedPill.textContent = `${unique} / 256 active in cat`;
    // If current selectedTok isn't used and we haven't interacted yet, pick the most informative non-zero token
    if (cbState.counts[cbState.selectedTok] === 0 && unique > 1) {
      let best = 0;
      let bestCnt = -1;
      for (let t = 1; t < 255; t++) {
        if (cbState.counts[t] > bestCnt) {
          bestCnt = cbState.counts[t];
          best = t;
        }
      }
      if (bestCnt > 0) cbState.selectedTok = best;
    }
  }

  function seedFallbackCatPixels() {
    if (cbState.hasLivePixels) return;
    // Render active pipeline cat into 48×32 pixels using codebook so the explorer is populated immediately
    const cat = PIPELINE_CATS[st.catIdx] || PIPELINE_CATS[0];
    const px = cbState.pixels;
    px.fill(0);
    for (let p = 0; p < 24; p++) {
      const bytes = getCodebookTile(cat.tiles[p]);
      const gx = (p % 6) * 8;
      const gy = Math.floor(p / 6) * 8;
      for (let r = 0; r < 8; r++) {
        const b = bytes[r];
        for (let c = 0; c < 8; c++) {
          px[(gy + r) * 48 + (gx + c)] = (b & (0x80 >> c)) ? 1 : 0;
        }
      }
    }
    recomputeCat4x2();
  }

  function getActiveTok() {
    return cbState.hoverTok >= 0 ? cbState.hoverTok : cbState.selectedTok;
  }

  function renderCodebook4x2() {
    if (!cbGridCanvas || !cbCatCanvas || !cbZoomCanvas) return;
    const isDark = document.documentElement.dataset.theme === 'dark';
    const accent = isDark ? '#E5A952' : '#1D4ED8';
    const activeTok = getActiveTok();

    // 1. Render 16×16 Codebook Grid (384×256 -> each cell 24×16)
    const gctx = cbGridCanvas.getContext('2d');
    const cellW = 24;
    const cellH = 16;
    gctx.fillStyle = isDark ? '#161614' : '#F2F0EB';
    gctx.fillRect(0, 0, 384, 256);

    for (let tok = 0; tok < 256; tok++) {
      const col = tok & 15;
      const row = tok >> 4;
      const ox = col * cellW;
      const oy = row * cellH;
      const used = cbState.counts[tok] > 0;
      const isAct = tok === activeTok;

      // Cell backdrop
      gctx.fillStyle = isAct
        ? (isDark ? 'rgba(229,169,82,0.28)' : 'rgba(29,78,216,0.18)')
        : used
          ? (isDark ? '#262C22' : '#DDE6D5')
          : (isDark ? '#1B1B19' : '#FAF9F6');
      gctx.fillRect(ox + 1, oy + 1, cellW - 2, cellH - 2);

      // 4×2 1-bit pattern centered inside cell (each pixel 4×4 -> 16×8)
      const px0 = ox + 4;
      const py0 = oy + 4;
      for (let dy = 0; dy < 2; dy++) {
        for (let dx = 0; dx < 4; dx++) {
          const bit = (tok >> (7 - (dy * 4 + dx))) & 1;
          gctx.fillStyle = bit
            ? (isAct ? accent : (used ? (isDark ? '#ECEAE4' : '#18261C') : (isDark ? '#6B6860' : '#8A867C')))
            : (used ? (isDark ? '#1A2018' : '#C6D4BC') : (isDark ? '#242421' : '#ECEAE4'));
          gctx.fillRect(px0 + dx * 4, py0 + dy * 4, 3, 3);
        }
      }

      if (isAct) {
        gctx.strokeStyle = accent;
        gctx.lineWidth = 2;
        gctx.strokeRect(ox + 1, oy + 1, cellW - 2, cellH - 2);
      }
    }

    // 2. Render Live 48×32 Cat Tile-Map (288×192 -> 6× pixel scale, 24×12 per 4×2 cell)
    const cctx = cbCatCanvas.getContext('2d');
    const s = 6;
    cctx.fillStyle = '#9EB393';
    cctx.fillRect(0, 0, 288, 192);

    const px = cbState.pixels;
    for (let y = 0; y < 32; y++) {
      for (let x = 0; x < 48; x++) {
        cctx.fillStyle = px[y * 48 + x] ? '#18261C' : '#94A98A';
        cctx.fillRect(x * s, y * s, s - 1, s - 1);
      }
    }

    // Subtle 4×2 grid lines + strong highlight on every matching cell
    cctx.strokeStyle = 'rgba(24, 38, 28, 0.14)';
    cctx.lineWidth = 1;
    for (let tx = 1; tx < 12; tx++) {
      cctx.beginPath();
      cctx.moveTo(tx * 24 + 0.5, 0);
      cctx.lineTo(tx * 24 + 0.5, 192);
      cctx.stroke();
    }
    for (let ty = 1; ty < 16; ty++) {
      cctx.beginPath();
      cctx.moveTo(0, ty * 12 + 0.5);
      cctx.lineTo(288, ty * 12 + 0.5);
      cctx.stroke();
    }

    for (let i = 0; i < 192; i++) {
      if (cbState.cellTokens[i] === activeTok) {
        const tx = i % 12;
        const ty = Math.floor(i / 12);
        cctx.fillStyle = isDark ? 'rgba(229, 169, 82, 0.34)' : 'rgba(29, 78, 216, 0.28)';
        cctx.fillRect(tx * 24, ty * 12, 24, 12);
        cctx.strokeStyle = accent;
        cctx.lineWidth = i === cbState.hoverCell ? 2.5 : 1.5;
        cctx.strokeRect(tx * 24 + 1, ty * 12 + 1, 22, 10);
      }
    }

    // 3. Render Magnified 4×2 Bitmap (96×56)
    const zctx = cbZoomCanvas.getContext('2d');
    zctx.fillStyle = '#9EB393';
    zctx.fillRect(0, 0, 96, 56);
    let pop = 0;
    for (let dy = 0; dy < 2; dy++) {
      for (let dx = 0; dx < 4; dx++) {
        const bit = (activeTok >> (7 - (dy * 4 + dx))) & 1;
        if (bit) pop++;
        zctx.fillStyle = bit ? '#18261C' : '#90A686';
        zctx.fillRect(6 + dx * 22, 6 + dy * 22, 19, 19);
      }
    }

    // 4. Update Inspector Metadata
    const bin = activeTok.toString(2).padStart(8, '0');
    const cnt = cbState.counts[activeTok];
    const pct = ((cnt / 192) * 100).toFixed(1);
    if (cbIdEl) cbIdEl.textContent = `${hex2(activeTok)} (#${activeTok})`;
    if (cbBitsEl) cbBitsEl.textContent = `${bin.slice(0, 4)} / ${bin.slice(4)}`;
    if (cbPopEl) cbPopEl.textContent = `${pop} / 8 px`;
    if (cbCountEl) cbCountEl.textContent = `${cnt} / 192 cells (${pct}%)`;
    if (cbCellMeta) {
      if (cbState.hoverCell >= 0) {
        const cx = cbState.hoverCell % 12;
        const cy = Math.floor(cbState.hoverCell / 12);
        cbCellMeta.textContent = `Cell (${cx}, ${cy}) → ${hex2(activeTok)}`;
      } else {
        cbCellMeta.textContent = `${cnt} matching cell${cnt === 1 ? '' : 's'} highlighted`;
      }
    }
  }

  function gridEventToTok(e) {
    const rect = cbGridCanvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * 384;
    const y = ((e.clientY - rect.top) / rect.height) * 256;
    const col = Math.max(0, Math.min(15, Math.floor(x / 24)));
    const row = Math.max(0, Math.min(15, Math.floor(y / 16)));
    return (row << 4) | col;
  }

  function catEventToCell(e) {
    const rect = cbCatCanvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * 288;
    const y = ((e.clientY - rect.top) / rect.height) * 192;
    const tx = Math.max(0, Math.min(11, Math.floor(x / 24)));
    const ty = Math.max(0, Math.min(15, Math.floor(y / 12)));
    return ty * 12 + tx;
  }

  cbGridCanvas?.addEventListener('pointermove', (e) => {
    const tok = gridEventToTok(e);
    if (tok !== cbState.hoverTok) {
      cbState.hoverTok = tok;
      cbState.hoverCell = -1;
      renderCodebook4x2();
    }
  });
  cbGridCanvas?.addEventListener('pointerleave', () => {
    cbState.hoverTok = -1;
    renderCodebook4x2();
  });
  cbGridCanvas?.addEventListener('click', (e) => {
    opts.onInspectCodebook?.();
    cbState.selectedTok = gridEventToTok(e);
    cbState.hoverTok = cbState.selectedTok;
    cbState.hoverCell = -1;
    renderCodebook4x2();
  });

  cbCatCanvas?.addEventListener('pointermove', (e) => {
    const cell = catEventToCell(e);
    if (cell !== cbState.hoverCell) {
      cbState.hoverCell = cell;
      cbState.hoverTok = cbState.cellTokens[cell];
      renderCodebook4x2();
    }
  });
  cbCatCanvas?.addEventListener('pointerleave', () => {
    cbState.hoverCell = -1;
    cbState.hoverTok = -1;
    renderCodebook4x2();
  });
  cbCatCanvas?.addEventListener('click', (e) => {
    opts.onInspectCodebook?.();
    const cell = catEventToCell(e);
    cbState.hoverCell = cell;
    cbState.selectedTok = cbState.cellTokens[cell];
    cbState.hoverTok = cbState.selectedTok;
    renderCodebook4x2();
  });

  // Re-render on theme toggle so canvas colors stay crisp
  const cbThemeObs = new MutationObserver(() => renderCodebook4x2());
  cbThemeObs.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  seedFallbackCatPixels();
  renderCodebook4x2();

  return {
    attachRom(romBytes, meta) {
      if (!romBytes || !meta) return;
      const base = 0x1800;
      st.rom = romBytes;
      st.meta = meta;
      st.codebook = romBytes.subarray(base + meta.offCodebook, base + meta.offCodebook + meta.mTiles * 8);
      st.embLut = Int8Array.from(romBytes.subarray(base + meta.offEmb, base + meta.offEmb + 16), toI8);
      st.embPackedOff = base + meta.offEmb + 16;
      st.posLut = Int8Array.from(romBytes.subarray(base + meta.offPos, base + meta.offPos + 16), toI8);
      st.posPackedOff = base + meta.offPos + 16;
      renderPipeline();
      seedFallbackCatPixels();
      renderCodebook4x2();
    },
    updateLiveCatPixels(lcdPixels) {
      if (!lcdPixels || lcdPixels.length < 48 * 32) return;
      let sig = 0;
      for (let i = 0; i < 48 * 32; i++) {
        sig = ((sig * 31) + (lcdPixels[i] ? 1 : 0)) | 0;
      }
      if (sig === cbState.lastSig) return;
      cbState.lastSig = sig;
      cbState.hasLivePixels = true;
      cbState.pixels.set(lcdPixels.subarray(0, 48 * 32));
      recomputeCat4x2();
      renderCodebook4x2();
    },
  };
}
