/**
 * Pure-integer JavaScript port of the SNES SuperFX GSU-2 Mini-ARC Program Synthesizer.
 *
 * Directly loads ml/out/arc_llm.bin (57,600 bytes) and executes:
 *   - Engine B: 28-opcode 6x6 4-color Grid-DSL Bytecode VM
 *   - Engine A: 352-dim spatial/relational feature extractor, shared 1.58-bit
 *               encoder, 3-layer 1.58-bit MinGRU decoder with REPL re-encoding,
 *               and Best-of-12 execution-verified test-time search.
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const D_ENC = 128;
export const F_IN = 352;
export const VOCAB_SIZE = 29;
export const M_OUT = 28;
export const TOP_K = 8;
export const MAX_OPS = 4;
export const MAX_LEN = 5;
export const N_TRIES = 12;
export const N_PUZZLES = 12;
export const GRID_DIM = 6;
export const GRID_CELLS = 36;

export const OP_HALT = 27;
export const TOK_BOS = 28;

export const TOTAL_BYTES = 0xe100; // 57,600 B
export const PUZZLE_RECORD_BYTES = 192;

export const OP_NAMES = [
  "ROT90",       // 0
  "ROT180",      // 1
  "ROT270",      // 2
  "FLIP_H",      // 3
  "FLIP_V",      // 4
  "TRANSPOSE",   // 5
  "GRAV_D",      // 6
  "GRAV_U",      // 7
  "GRAV_L",      // 8
  "GRAV_R",      // 9
  "SHIFT_R",     // 10
  "SHIFT_D",     // 11
  "MIRROR_L2R",  // 12
  "MIRROR_T2B",  // 13
  "FILL_BBOX",   // 14
  "OUTLINE",     // 15
  "HOLLOW_INNER",// 16
  "TILE_2X2",    // 17
  "SWAP_1_2",    // 18
  "SWAP_2_3",    // 19
  "SWAP_1_3",    // 20
  "C1_TO_C2",    // 21
  "C2_TO_C3",    // 22
  "C3_TO_C1",    // 23
  "DEL_C1",      // 24
  "DEL_C2",      // 25
  "INVERT_BG",   // 26
  "HALT",        // 27
];

export const OP_META = [
  { id: 0,  name: "ROT90",        cat: "geom",  block: "Block 9",  short: "90° CW",      desc: "Rotate 6×6 grid 90° clockwise: dst[x, 5-y] = src[y, x]" },
  { id: 1,  name: "ROT180",       cat: "geom",  block: "Block 9",  short: "180°",        desc: "Rotate 6×6 grid 180°: dst[5-y, 5-x] = src[y, x]" },
  { id: 2,  name: "ROT270",       cat: "geom",  block: "Block 9",  short: "90° CCW",     desc: "Rotate 6×6 grid 90° counter-clockwise: dst[5-x, y] = src[y, x]" },
  { id: 3,  name: "FLIP_H",       cat: "geom",  block: "Block 9",  short: "Flip L↔R",    desc: "Horizontal reflection: dst[y, 5-x] = src[y, x]" },
  { id: 4,  name: "FLIP_V",       cat: "geom",  block: "Block 9",  short: "Flip T↔B",    desc: "Vertical reflection: dst[5-y, x] = src[y, x]" },
  { id: 5,  name: "TRANSPOSE",    cat: "geom",  block: "Block 9",  short: "Transpose",   desc: "Swap rows and columns across main diagonal: dst[x, y] = src[y, x]" },
  { id: 6,  name: "GRAV_D",       cat: "grav",  block: "Block 10", short: "Gravity ↓",   desc: "Compact non-zero cells downward within each column" },
  { id: 7,  name: "GRAV_U",       cat: "grav",  block: "Block 10", short: "Gravity ↑",   desc: "Compact non-zero cells upward within each column" },
  { id: 8,  name: "GRAV_L",       cat: "grav",  block: "Block 10", short: "Gravity ←",   desc: "Compact non-zero cells leftward within each row" },
  { id: 9,  name: "GRAV_R",       cat: "grav",  block: "Block 10", short: "Gravity →",   desc: "Compact non-zero cells rightward within each row" },
  { id: 10, name: "SHIFT_R",      cat: "grav",  block: "Block 9",  short: "Shift →1",    desc: "Zero-fill shift right by 1 column (col 0 becomes empty)" },
  { id: 11, name: "SHIFT_D",      cat: "grav",  block: "Block 9",  short: "Shift ↓1",    desc: "Zero-fill shift down by 1 row (row 0 becomes empty)" },
  { id: 12, name: "MIRROR_L2R",   cat: "topo",  block: "Block 11", short: "Mirror L→R",  desc: "Copy left 3 columns onto right 3 columns symmetrically" },
  { id: 13, name: "MIRROR_T2B",   cat: "topo",  block: "Block 11", short: "Mirror T→B",  desc: "Copy top 3 rows onto bottom 3 rows symmetrically" },
  { id: 14, name: "FILL_BBOX",    cat: "topo",  block: "Block 11", short: "Fill BBox",   desc: "Fill empty cells inside active bounding box with majority color" },
  { id: 15, name: "OUTLINE",      cat: "topo",  block: "Block 12", short: "1px Halo",    desc: "Add 4-connected 1px outline in next cyclic color (1→2→3→1)" },
  { id: 16, name: "HOLLOW_INNER", cat: "topo",  block: "Block 12", short: "Hollow",      desc: "Clear interior cells surrounded on all 4 sides by non-zero cells" },
  { id: 17, name: "TILE_2X2",     cat: "topo",  block: "Block 11", short: "Tile 2×2",    desc: "Repeat the top-left 3×3 quadrant across all four quadrants" },
  { id: 18, name: "SWAP_1_2",     cat: "color", block: "Block 12", short: "Cyan↔Gold",   desc: "Color LUT [0, 2, 1, 3] — swap Cyan (1) and Gold (2)" },
  { id: 19, name: "SWAP_2_3",     cat: "color", block: "Block 12", short: "Gold↔Coral",  desc: "Color LUT [0, 1, 3, 2] — swap Gold (2) and Coral (3)" },
  { id: 20, name: "SWAP_1_3",     cat: "color", block: "Block 12", short: "Cyan↔Coral",  desc: "Color LUT [0, 3, 2, 1] — swap Cyan (1) and Coral (3)" },
  { id: 21, name: "C1_TO_C2",     cat: "color", block: "Block 12", short: "Cyan→Gold",   desc: "Color LUT [0, 2, 2, 3] — recolor Cyan (1) to Gold (2)" },
  { id: 22, name: "C2_TO_C3",     cat: "color", block: "Block 12", short: "Gold→Coral",  desc: "Color LUT [0, 1, 3, 3] — recolor Gold (2) to Coral (3)" },
  { id: 23, name: "C3_TO_C1",     cat: "color", block: "Block 12", short: "Coral→Cyan",  desc: "Color LUT [0, 1, 2, 1] — recolor Coral (3) to Cyan (1)" },
  { id: 24, name: "DEL_C1",       cat: "color", block: "Block 12", short: "Del Cyan",    desc: "Color LUT [0, 0, 2, 3] — erase all Cyan (1) cells" },
  { id: 25, name: "DEL_C2",       cat: "color", block: "Block 12", short: "Del Gold",    desc: "Color LUT [0, 1, 0, 3] — erase all Gold (2) cells" },
  { id: 26, name: "INVERT_BG",    cat: "color", block: "Block 12", short: "Invert BG",   desc: "Color LUT [1, 0, 0, 0] — turn empty cells Cyan, clear non-zero" },
  { id: 27, name: "HALT",         cat: "ctrl",  block: "Block 4",  short: "Halt",        desc: "Terminate Grid-DSL bytecode execution" },
];

export const ARC_PALETTE = [
  { id: 0, name: "Empty", hex: "#0b1122", hi: "#1c2a4a", lo: "#060914", text: "#889ec0" },
  { id: 1, name: "Cyan",  hex: "#28dcff", hi: "#b0f8ff", lo: "#1088bc", text: "#041624" },
  { id: 2, name: "Gold",  hex: "#f8cc28", hi: "#fff8a8", lo: "#c07c10", text: "#241604" },
  { id: 3, name: "Coral", hex: "#f8486c", hi: "#ffb0c4", lo: "#b8183c", text: "#ffffff" },
];

const COLOR_LUTS = {
  18: [0, 2, 1, 3],
  19: [0, 1, 3, 2],
  20: [0, 3, 2, 1],
  21: [0, 2, 2, 3],
  22: [0, 1, 3, 3],
  23: [0, 1, 2, 1],
  24: [0, 0, 2, 3],
  25: [0, 1, 0, 3],
  26: [1, 0, 0, 0],
};

const MOD3 = [0, 1, 2, 0, 1, 2];
const TRIT_LUT = new Int8Array([0, 1, -1, 0]);

export function clampI8(x) {
  if (x < -127) return -127;
  if (x > 127) return 127;
  return x;
}

function crc16Ccitt(bytes) {
  let crc = 0x0000;
  for (let i = 0; i < bytes.length; i++) {
    crc ^= bytes[i] << 8;
    for (let b = 0; b < 8; b++) {
      if (crc & 0x8000) {
        crc = ((crc << 1) ^ 0x1021) & 0xffff;
      } else {
        crc = (crc << 1) & 0xffff;
      }
    }
  }
  return crc;
}

// ---------------------------------------------------------------------------
// Engine B: 28-Opcode 6x6 Grid-DSL Bytecode VM
// ---------------------------------------------------------------------------
export function applyOp(op, src) {
  if (op === OP_HALT) {
    return Uint8Array.from(src);
  }
  const dst = new Uint8Array(GRID_CELLS);

  if (op === 0) {
    // ROT90 (CW)
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        dst[x * 6 + (5 - y)] = src[row + x];
      }
    }
  } else if (op === 1) {
    // ROT180
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      const drow = (5 - y) * 6;
      for (let x = 0; x < 6; x++) {
        dst[drow + (5 - x)] = src[row + x];
      }
    }
  } else if (op === 2) {
    // ROT270 (CCW)
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        dst[(5 - x) * 6 + y] = src[row + x];
      }
    }
  } else if (op === 3) {
    // FLIP_H
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        dst[row + (5 - x)] = src[row + x];
      }
    }
  } else if (op === 4) {
    // FLIP_V
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      const drow = (5 - y) * 6;
      for (let x = 0; x < 6; x++) {
        dst[drow + x] = src[row + x];
      }
    }
  } else if (op === 5) {
    // TRANSPOSE
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        dst[x * 6 + y] = src[row + x];
      }
    }
  } else if (op === 6) {
    // GRAV_D
    for (let x = 0; x < 6; x++) {
      let wy = 5;
      for (let y = 5; y >= 0; y--) {
        const v = src[y * 6 + x];
        if (v !== 0) {
          dst[wy * 6 + x] = v;
          wy--;
        }
      }
    }
  } else if (op === 7) {
    // GRAV_U
    for (let x = 0; x < 6; x++) {
      let wy = 0;
      for (let y = 0; y < 6; y++) {
        const v = src[y * 6 + x];
        if (v !== 0) {
          dst[wy * 6 + x] = v;
          wy++;
        }
      }
    }
  } else if (op === 8) {
    // GRAV_L
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      let wx = 0;
      for (let x = 0; x < 6; x++) {
        const v = src[row + x];
        if (v !== 0) {
          dst[row + wx] = v;
          wx++;
        }
      }
    }
  } else if (op === 9) {
    // GRAV_R
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      let wx = 5;
      for (let x = 5; x >= 0; x--) {
        const v = src[row + x];
        if (v !== 0) {
          dst[row + wx] = v;
          wx--;
        }
      }
    }
  } else if (op === 10) {
    // SHIFT_R
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      dst[row] = 0;
      for (let x = 1; x < 6; x++) {
        dst[row + x] = src[row + x - 1];
      }
    }
  } else if (op === 11) {
    // SHIFT_D
    for (let x = 0; x < 6; x++) dst[x] = 0;
    for (let y = 1; y < 6; y++) {
      const row = y * 6;
      const prow = (y - 1) * 6;
      for (let x = 0; x < 6; x++) {
        dst[row + x] = src[prow + x];
      }
    }
  } else if (op === 12) {
    // MIRROR_L2R
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 3; x++) {
        const v = src[row + x];
        dst[row + x] = v;
        dst[row + (5 - x)] = v;
      }
    }
  } else if (op === 13) {
    // MIRROR_T2B
    for (let y = 0; y < 3; y++) {
      const row = y * 6;
      const drow = (5 - y) * 6;
      for (let x = 0; x < 6; x++) {
        const v = src[row + x];
        dst[row + x] = v;
        dst[drow + x] = v;
      }
    }
  } else if (op === 14) {
    // FILL_BBOX
    let minX = 6, maxX = -1, minY = 6, maxY = -1;
    let cnt1 = 0, cnt2 = 0, cnt3 = 0;
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        const v = src[row + x];
        if (v !== 0) {
          if (x < minX) minX = x;
          if (x > maxX) maxX = x;
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
          if (v === 1) cnt1++;
          else if (v === 2) cnt2++;
          else cnt3++;
        }
      }
    }
    if (maxX >= 0) {
      let cFill = 1;
      let best = cnt1;
      if (cnt2 > best) { cFill = 2; best = cnt2; }
      if (cnt3 > best) { cFill = 3; }
      for (let y = 0; y < 6; y++) {
        const row = y * 6;
        const inY = y >= minY && y <= maxY;
        for (let x = 0; x < 6; x++) {
          const v = src[row + x];
          if (v !== 0) dst[row + x] = v;
          else if (inY && x >= minX && x <= maxX) dst[row + x] = cFill;
        }
      }
    }
  } else if (op === 15) {
    // OUTLINE
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        const v = src[row + x];
        if (v !== 0) {
          dst[row + x] = v;
        } else {
          let m = 0;
          if (y > 0) { const nb = src[row - 6 + x]; if (nb > m) m = nb; }
          if (y < 5) { const nb = src[row + 6 + x]; if (nb > m) m = nb; }
          if (x > 0) { const nb = src[row + x - 1]; if (nb > m) m = nb; }
          if (x < 5) { const nb = src[row + x + 1]; if (nb > m) m = nb; }
          if (m !== 0) dst[row + x] = m === 3 ? 1 : m + 1;
        }
      }
    }
  } else if (op === 16) {
    // HOLLOW_INNER
    for (let y = 0; y < 6; y++) {
      const row = y * 6;
      for (let x = 0; x < 6; x++) {
        const v = src[row + x];
        if (
          v !== 0 &&
          x >= 1 && x <= 4 &&
          y >= 1 && y <= 4 &&
          src[row - 6 + x] !== 0 &&
          src[row + 6 + x] !== 0 &&
          src[row + x - 1] !== 0 &&
          src[row + x + 1] !== 0
        ) {
          dst[row + x] = 0;
        } else {
          dst[row + x] = v;
        }
      }
    }
  } else if (op === 17) {
    // TILE_2X2
    for (let y = 0; y < 6; y++) {
      const srow = MOD3[y] * 6;
      const drow = y * 6;
      for (let x = 0; x < 6; x++) {
        dst[drow + x] = src[srow + MOD3[x]];
      }
    }
  } else if (op >= 18 && op <= 26) {
    const lut = COLOR_LUTS[op];
    for (let i = 0; i < 36; i++) {
      dst[i] = lut[src[i]];
    }
  } else {
    throw new Error(`Invalid Grid-DSL opcode: ${op}`);
  }

  return dst;
}

export function runVm(gridIn, prog, progLen = null) {
  let cur = Uint8Array.from(gridIn);
  const limit = progLen === null ? prog.length : Math.min(progLen, prog.length);
  for (let i = 0; i < limit; i++) {
    const op = prog[i];
    if (op === OP_HALT) break;
    cur = applyOp(op, cur);
  }
  return cur;
}

export function runVmSteps(gridIn, prog) {
  const frames = [{ op: -1, name: "INPUT", grid: Uint8Array.from(gridIn) }];
  let cur = Uint8Array.from(gridIn);
  for (let i = 0; i < prog.length; i++) {
    const op = prog[i];
    if (op === OP_HALT) break;
    cur = applyOp(op, cur);
    frames.push({ op, name: OP_NAMES[op], grid: cur });
  }
  return frames;
}

export function gridMatchScore(a, b) {
  let s = 0;
  for (let i = 0; i < 36; i++) {
    if (a[i] === b[i]) s++;
  }
  return s;
}

export function disassemble(prog) {
  return Array.from(prog, (op) => OP_NAMES[op] ?? `OP_${op}`).join(" -> ");
}

// ---------------------------------------------------------------------------
// Engine A: Spatial & Relational Feature Extractor (352 int8 dims)
// ---------------------------------------------------------------------------
export function extractFeatures(cur, out) {
  const feat = new Int8Array(F_IN);

  const curCnt = [0, 0, 0, 0];
  const outCnt = [0, 0, 0, 0];
  const conf = new Int32Array(16);

  let cMinX = 6, cMaxX = -1, cMinY = 6, cMaxY = -1;
  let oMinX = 6, oMaxX = -1, oMinY = 6, oMaxY = -1;

  const curRowNz = [0, 0, 0, 0, 0, 0];
  const curColNz = [0, 0, 0, 0, 0, 0];
  const outRowNz = [0, 0, 0, 0, 0, 0];
  const outColNz = [0, 0, 0, 0, 0, 0];

  let sameAll = 0;
  let sameNz = 0;

  for (let y = 0; y < 6; y++) {
    const row = y * 6;
    for (let x = 0; x < 6; x++) {
      const i = row + x;
      const cv = cur[i];
      const ov = out[i];

      feat[i * 4 + cv] = 64;
      feat[144 + i * 4 + ov] = 64;

      curCnt[cv]++;
      outCnt[ov]++;
      conf[cv * 4 + ov]++;

      if (cv !== 0) {
        curRowNz[y]++;
        curColNz[x]++;
        if (x < cMinX) cMinX = x;
        if (x > cMaxX) cMaxX = x;
        if (y < cMinY) cMinY = y;
        if (y > cMaxY) cMaxY = y;
      }

      if (ov !== 0) {
        outRowNz[y]++;
        outColNz[x]++;
        if (x < oMinX) oMinX = x;
        if (x > oMaxX) oMaxX = x;
        if (y < oMinY) oMinY = y;
        if (y > oMaxY) oMaxY = y;
      }

      if (cv === ov) sameAll++;
      if (cv !== 0 && ov !== 0) sameNz++;
    }
  }

  // 288..299: color counts & deltas
  for (let c = 0; c < 4; c++) {
    feat[288 + c] = curCnt[c] * 3;
    feat[292 + c] = outCnt[c] * 3;
    feat[296 + c] = clampI8((outCnt[c] - curCnt[c]) * 3);
  }

  // 300..315: confusion matrix C[a][b] * 3
  for (let j = 0; j < 16; j++) {
    feat[300 + j] = conf[j] * 3;
  }

  // 316..323: bounding boxes
  if (cMaxX < 0) {
    feat[316] = feat[317] = feat[318] = feat[319] = -20;
  } else {
    feat[316] = cMinX * 20;
    feat[317] = cMaxX * 20;
    feat[318] = cMinY * 20;
    feat[319] = cMaxY * 20;
  }

  if (oMaxX < 0) {
    feat[320] = feat[321] = feat[322] = feat[323] = -20;
  } else {
    feat[320] = oMinX * 20;
    feat[321] = oMaxX * 20;
    feat[322] = oMinY * 20;
    feat[323] = oMaxY * 20;
  }

  // 324..347: row & col non-zero projections
  for (let k = 0; k < 6; k++) {
    feat[324 + k] = curRowNz[k] * 20;
    feat[330 + k] = curColNz[k] * 20;
    feat[336 + k] = outRowNz[k] * 20;
    feat[342 + k] = outColNz[k] * 20;
  }

  // 348..351: diff & symmetry summary
  let outLrSym = 0;
  for (let y = 0; y < 6; y++) {
    const row = y * 6;
    for (let x = 0; x < 3; x++) {
      if (out[row + x] === out[row + (5 - x)]) outLrSym++;
    }
  }

  let outTbSym = 0;
  for (let y = 0; y < 3; y++) {
    const row = y * 6;
    const mrow = (5 - y) * 6;
    for (let x = 0; x < 6; x++) {
      if (out[row + x] === out[mrow + x]) outTbSym++;
    }
  }

  feat[348] = sameAll * 3;
  feat[349] = sameNz * 3;
  feat[350] = outLrSym * 6;
  feat[351] = outTbSym * 6;
  return feat;
}

// ---------------------------------------------------------------------------
// Engine A: Ternary Block & Binary ARCS Model Loader
// ---------------------------------------------------------------------------
class TernaryBlock {
  constructor(m, k, wFlat, packedBytes, bias, multQ15) {
    this.m = m;
    this.k = k;
    this.w = wFlat;          // Int8Array(m * k)
    this.packed = packedBytes; // Uint8Array(m * (k/4)) for assembly visualizer
    this.bias = bias;        // Int8Array(m)
    this.multQ15 = multQ15;  // uint16
  }

  static unpack(bytes, dv, offset, m, k) {
    const kBytes = k >> 2;
    const nPack = m * kBytes;
    const packed = bytes.slice(offset, offset + nPack);
    const w = new Int8Array(m * k);
    let pos = offset;
    let wi = 0;
    for (let r = 0; r < m; r++) {
      for (let cb = 0; cb < kBytes; cb++) {
        const b = bytes[pos++];
        w[wi++] = TRIT_LUT[b & 3];
        w[wi++] = TRIT_LUT[(b >> 2) & 3];
        w[wi++] = TRIT_LUT[(b >> 4) & 3];
        w[wi++] = TRIT_LUT[(b >> 6) & 3];
      }
    }
    const bias = new Int8Array(m);
    for (let i = 0; i < m; i++) {
      bias[i] = dv.getInt8(pos + i);
    }
    pos += m;
    const multQ15 = dv.getUint16(pos, true);
    pos += 2;
    return [new TernaryBlock(m, k, w, packed, bias, multQ15), pos];
  }

  matvec(vec, outBuf = null) {
    const m = this.m;
    const k = this.k;
    const w = this.w;
    const bias = this.bias;
    const mult = this.multQ15;
    const out = outBuf ?? new Int8Array(m);

    for (let r = 0; r < m; r++) {
      const base = r * k;
      let acc = 0;
      for (let c = 0; c < k; c++) {
        const wr = w[base + c];
        if (wr === 1) acc += vec[c];
        else if (wr === -1) acc -= vec[c];
      }
      // Exact GSU-2 FMULT; ROL: signed int16 * uint15 >> 15
      // |acc| <= 16256, mult <= 32767 -> |acc * mult| <= 532,670,000 < 2^31
      const val = (acc * mult) >> 15;
      out[r] = clampI8(val + bias[r]);
    }
    return out;
  }
}

export class ArcModel {
  constructor(fields) {
    this.sigmoidLut = fields.sigmoidLut; // Uint8Array(256)
    this.tanhLut = fields.tanhLut;       // Int8Array(256)
    this.expLut = fields.expLut;         // Uint8Array(256)
    this.wEnc1 = fields.wEnc1;
    this.wEnc2 = fields.wEnc2;
    this.emb = fields.emb;               // Array<Int8Array(96)> length 29
    this.layers = fields.layers;         // Array<{ wZ, wH, wO, wUp, wDn }> length 3
    this.lmHead = fields.lmHead;
    this.puzzles = fields.puzzles;       // Array<PuzzleRecord> length 12
    this.byteLength = fields.byteLength;
  }

  static fromArrayBuffer(arrayBuffer) {
    const bytes = new Uint8Array(arrayBuffer);
    if (bytes.length !== TOTAL_BYTES) {
      throw new Error(`Unexpected arc_llm.bin length: ${bytes.length} (expected ${TOTAL_BYTES})`);
    }
    const dv = new DataView(arrayBuffer, bytes.byteOffset, bytes.byteLength);

    const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
    const version = bytes[4];
    if (magic !== "ARCS" || version !== 1) {
      throw new Error(`Invalid binary header: ${magic} v${version}`);
    }

    const offLuts = dv.getUint16(0x12, true);
    const offEnc = dv.getUint16(0x14, true);
    const offEmb = dv.getUint16(0x16, true);
    const offLayers = dv.getUint16(0x18, true);
    const offLmHead = dv.getUint16(0x1a, true);
    const offPuzzles = dv.getUint16(0x1c, true);
    const crcStored = dv.getUint16(0x20, true);

    // Verify integrity
    const copy = bytes.slice();
    copy[0x20] = 0;
    copy[0x21] = 0;
    const crcCalc = crc16Ccitt(copy);
    if (crcCalc !== crcStored) {
      throw new Error(`Binary checksum mismatch (${crcCalc} != ${crcStored})`);
    }

    const sigmoidLut = bytes.slice(offLuts, offLuts + 256);
    const tanhLut = new Int8Array(256);
    for (let i = 0; i < 256; i++) tanhLut[i] = dv.getInt8(offLuts + 256 + i);
    const expLut = bytes.slice(offLuts + 512, offLuts + 768);

    let pos = offEnc;
    let wEnc1, wEnc2;
    [wEnc1, pos] = TernaryBlock.unpack(bytes, dv, pos, D_ENC, F_IN);
    [wEnc2, pos] = TernaryBlock.unpack(bytes, dv, pos, D_MODEL, D_ENC);
    if (pos !== offEmb) throw new Error(`Encoder end mismatch: ${pos} != ${offEmb}`);

    const emb = [];
    for (let v = 0; v < VOCAB_SIZE; v++) {
      const row = new Int8Array(D_MODEL);
      for (let k = 0; k < D_MODEL; k++) row[k] = dv.getInt8(pos + k);
      emb.push(row);
      pos += D_MODEL;
    }
    if (pos !== offLayers) throw new Error(`Embedding end mismatch: ${pos} != ${offLayers}`);

    const layers = [];
    for (let l = 0; l < N_LAYERS; l++) {
      let wZ, wH, wO, wUp, wDn;
      [wZ, pos] = TernaryBlock.unpack(bytes, dv, pos, D_MODEL, D_MODEL);
      [wH, pos] = TernaryBlock.unpack(bytes, dv, pos, D_MODEL, D_MODEL);
      [wO, pos] = TernaryBlock.unpack(bytes, dv, pos, D_MODEL, D_MODEL);
      [wUp, pos] = TernaryBlock.unpack(bytes, dv, pos, D_FF, D_MODEL);
      [wDn, pos] = TernaryBlock.unpack(bytes, dv, pos, D_MODEL, D_FF);
      layers.push({ wZ, wH, wO, wUp, wDn });
    }
    if (pos !== offLmHead) throw new Error(`Layers end mismatch: ${pos} != ${offLmHead}`);

    let lmHead;
    [lmHead, pos] = TernaryBlock.unpack(bytes, dv, pos, M_OUT, D_MODEL);

    const puzzles = [];
    pos = offPuzzles;
    for (let idx = 0; idx < N_PUZZLES; idx++) {
      const ex1In = bytes.slice(pos, pos + 36);
      const ex1Out = bytes.slice(pos + 36, pos + 72);
      const ex2In = bytes.slice(pos + 72, pos + 108);
      const ex2Out = bytes.slice(pos + 108, pos + 144);
      const testIn = bytes.slice(pos + 144, pos + 180);
      let name = "";
      for (let c = 0; c < 10; c++) name += String.fromCharCode(bytes[pos + 180 + c]);
      name = name.trimEnd();
      const seedU16 = dv.getUint16(pos + 190, true);
      puzzles.push({
        idx,
        name,
        ex1In,
        ex1Out,
        ex2In,
        ex2Out,
        testIn,
        seedU16,
      });
      pos += PUZZLE_RECORD_BYTES;
    }

    return new ArcModel({
      sigmoidLut,
      tanhLut,
      expLut,
      wEnc1,
      wEnc2,
      emb,
      layers,
      lmHead,
      puzzles,
      byteLength: bytes.length,
    });
  }

  encodeSingle(cur, out) {
    const feat = extractFeatures(cur, out);
    const h = this.wEnc1.matvec(feat);
    for (let i = 0; i < D_ENC; i++) {
      if (h[i] < 0) h[i] = 0;
    }
    return this.wEnc2.matvec(h);
  }

  encodePair(cur1, out1, cur2, out2) {
    const e1 = this.encodeSingle(cur1, out1);
    const e2 = this.encodeSingle(cur2, out2);
    const ctx = new Int8Array(D_MODEL);
    for (let k = 0; k < D_MODEL; k++) {
      ctx[k] = clampI8((e1[k] + e2[k]) >> 1);
    }
    return ctx;
  }

  stepDecoder(prevTok, ctx, h) {
    const embRow = this.emb[prevTok];
    const x = new Int8Array(D_MODEL);
    for (let k = 0; k < D_MODEL; k++) {
      x[k] = clampI8(embRow[k] + ctx[k]);
    }

    const sig = this.sigmoidLut;
    const th = this.tanhLut;
    const tmp = new Int8Array(D_FF);

    for (let l = 0; l < N_LAYERS; l++) {
      const layer = this.layers[l];
      const hl = h[l];

      const zPre = layer.wZ.matvec(x);
      const hPre = layer.wH.matvec(x);
      for (let i = 0; i < D_MODEL; i++) {
        const zU8 = sig[zPre[i] + 128];
        const htI8 = th[hPre[i] + 128];
        const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
        hl[i] = clampI8((num >> 8) - 128);
      }

      const oOut = layer.wO.matvec(hl);
      for (let j = 0; j < D_MODEL; j++) {
        x[j] = clampI8(x[j] + oOut[j]);
      }

      layer.wUp.matvec(x, tmp);
      for (let m = 0; m < D_FF; m++) {
        if (tmp[m] < 0) tmp[m] = 0;
      }
      const dnOut = layer.wDn.matvec(tmp);
      for (let j = 0; j < D_MODEL; j++) {
        x[j] = clampI8(x[j] + dnOut[j]);
      }
    }

    return this.lmHead.matvec(x);
  }

  initRng(seedU16) {
    const rng = seedU16 & 0xffff;
    return rng === 0 ? 0xace1 : rng;
  }

  selectToken(logits, tryIdx, rng) {
    // Always compute Top-8 for visualization
    const topIdx = new Int32Array(TOP_K).fill(-1);
    const topVal = new Int32Array(TOP_K).fill(-129);
    for (let v = 0; v < M_OUT; v++) {
      const lv = logits[v];
      for (let p = 0; p < TOP_K; p++) {
        if (lv > topVal[p]) {
          for (let q = TOP_K - 1; q > p; q--) {
            topIdx[q] = topIdx[q - 1];
            topVal[q] = topVal[q - 1];
          }
          topIdx[p] = v;
          topVal[p] = lv;
          break;
        }
      }
    }

    const maxL = topVal[0];
    const w = new Int32Array(TOP_K);
    let sumW = 0;
    for (let i = 0; i < TOP_K; i++) {
      let diff = maxL - topVal[i];
      if (diff > 255) diff = 255;
      const wi = this.expLut[diff];
      w[i] = wi;
      sumW += wi;
    }

    const topK = [];
    for (let i = 0; i < TOP_K; i++) {
      topK.push({
        op: topIdx[i],
        name: OP_NAMES[topIdx[i]],
        logit: topVal[i],
        weight: w[i],
        prob: sumW > 0 ? w[i] / sumW : 0,
      });
    }

    if (tryIdx === 0) {
      return {
        nextTok: topIdx[0],
        rng,
        rngBefore: rng,
        thresh: 0,
        sumW,
        topK,
      };
    }

    const rngBefore = rng;
    // 16-bit Galois LFSR (poly 0xB400)
    const lsb = rng & 1;
    rng >>>= 1;
    if (lsb) rng ^= 0xb400;

    const thresh = ((rng & 0xff) * sumW) >> 8;
    let acc = 0;
    let chosen = topIdx[TOP_K - 1];
    for (let i = 0; i < TOP_K; i++) {
      acc += w[i];
      if (acc > thresh) {
        chosen = topIdx[i];
        break;
      }
    }

    return {
      nextTok: chosen,
      rng,
      rngBefore,
      thresh,
      sumW,
      topK,
    };
  }

  tryOne(ex1In, ex1Out, ex2In, ex2Out, ctx0, tryIdx, rng) {
    const h = [
      new Int8Array(D_MODEL),
      new Int8Array(D_MODEL),
      new Int8Array(D_MODEL),
    ];
    let cur1 = Uint8Array.from(ex1In);
    let cur2 = Uint8Array.from(ex2In);
    let prevTok = TOK_BOS;
    const prog = [];
    const stepLog = [];

    for (let step = 0; step < MAX_LEN; step++) {
      if (step === MAX_OPS) {
        prog.push(OP_HALT);
        break;
      }

      const ctx = step === 0 ? ctx0 : this.encodePair(cur1, ex1Out, cur2, ex2Out);
      const logits = this.stepDecoder(prevTok, ctx, h);
      if (step === 0) {
        logits[OP_HALT] = -128;
      }

      const sel = this.selectToken(logits, tryIdx, rng);
      const nextTok = sel.nextTok;
      rng = sel.rng;
      prog.push(nextTok);

      if (nextTok === OP_HALT) {
        stepLog.push({
          step,
          tok: nextTok,
          name: OP_NAMES[nextTok],
          topK: sel.topK,
          rngBefore: sel.rngBefore,
          rngAfter: rng,
          thresh: sel.thresh,
          sumW: sel.sumW,
          earlyStop: false,
        });
        break;
      }

      cur1 = applyOp(nextTok, cur1);
      cur2 = applyOp(nextTok, cur2);
      const s1 = gridMatchScore(cur1, ex1Out);
      const s2 = gridMatchScore(cur2, ex2Out);
      const earlyStop = s1 === 36 && s2 === 36;

      stepLog.push({
        step,
        tok: nextTok,
        name: OP_NAMES[nextTok],
        ex1Score: s1,
        ex2Score: s2,
        topK: sel.topK,
        rngBefore: sel.rngBefore,
        rngAfter: rng,
        thresh: sel.thresh,
        sumW: sel.sumW,
        earlyStop,
      });

      if (earlyStop) {
        prog.push(OP_HALT);
        break;
      }
      prevTok = nextTok;
    }

    const ex1Score = gridMatchScore(cur1, ex1Out);
    const ex2Score = gridMatchScore(cur2, ex2Out);
    return {
      tryIdx,
      prog,
      progLen: prog.length,
      disasm: disassemble(prog),
      ex1Score,
      ex2Score,
      totalScore: ex1Score + ex2Score,
      cur1,
      cur2,
      rngEnd: rng,
      steps: stepLog,
    };
  }

  createSearchSession(puzzle, seedU16 = puzzle.seedU16, nTries = N_TRIES) {
    const ctx0 = this.encodePair(puzzle.ex1In, puzzle.ex1Out, puzzle.ex2In, puzzle.ex2Out);
    let rng = this.initRng(seedU16);
    let tryIdx = 0;
    let bestScore = -1;
    let bestProg = [OP_HALT];
    let bestTry = 0;
    let solved = false;
    let done = false;
    const traces = [];

    return {
      ctx0,
      seedU16: seedU16 & 0xffff,
      nTries,
      get traces() { return traces; },
      get solved() { return solved; },
      get done() { return done; },
      get bestScore() { return bestScore; },
      get bestProg() { return bestProg; },
      get bestTry() { return bestTry; },
      step: () => {
        if (done) return null;
        const tr = this.tryOne(
          puzzle.ex1In,
          puzzle.ex1Out,
          puzzle.ex2In,
          puzzle.ex2Out,
          ctx0,
          tryIdx,
          rng
        );
        rng = tr.rngEnd;
        tr.testOut = runVm(puzzle.testIn, tr.prog);
        traces.push(tr);

        if (tr.totalScore > bestScore) {
          bestScore = tr.totalScore;
          bestProg = tr.prog.slice();
          bestTry = tryIdx;
        }
        tryIdx++;
        if (tr.totalScore === 72) {
          solved = true;
          done = true;
        } else if (tryIdx >= nTries) {
          done = true;
        }
        return tr;
      },
      result: () => ({
        seedU16: seedU16 & 0xffff,
        ctx0,
        solved,
        triesUsed: traces.length,
        bestTry,
        bestScore,
        bestProg,
        bestDisasm: disassemble(bestProg),
        testOut: runVm(puzzle.testIn, bestProg),
        traces,
      }),
    };
  }

  solvePuzzle(puzzle, seedU16 = puzzle.seedU16, nTries = N_TRIES) {
    const session = this.createSearchSession(puzzle, seedU16, nTries);
    while (!session.done) {
      session.step();
    }
    return session.result();
  }
}

export async function loadArcModel(url = "./ml/out/arc_llm.bin") {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Failed to fetch ${url} (${resp.status})`);
  }
  const buf = await resp.arrayBuffer();
  return ArcModel.fromArrayBuffer(buf);
}

// Curated starter templates for the live custom puzzle editor
export const CUSTOM_TEMPLATES = [
  {
    name: "Custom · Gravity + Swap",
    hint: "Try painting your own grids or click Solve (A)",
    ops: [6, 18],
    ex1In: Uint8Array.from([
      0, 1, 0, 2, 0, 0,
      0, 0, 0, 1, 0, 0,
      0, 2, 0, 0, 3, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 1, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
    ]),
    ex2In: Uint8Array.from([
      2, 0, 0, 0, 1, 0,
      1, 0, 3, 0, 0, 0,
      0, 0, 0, 0, 2, 0,
      0, 0, 1, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
    ]),
    testIn: Uint8Array.from([
      0, 2, 0, 1, 0, 3,
      0, 1, 0, 0, 0, 0,
      0, 0, 2, 0, 1, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
    ]),
  },
  {
    name: "Custom · Mirror + Outline",
    hint: "Left half mirrors right, then adds a 1px contrasting halo",
    ops: [12, 15],
    ex1In: Uint8Array.from([
      0, 0, 0, 0, 0, 0,
      0, 1, 0, 0, 0, 0,
      0, 1, 1, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
    ]),
    ex2In: Uint8Array.from([
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 2, 0, 0, 0, 0,
      0, 2, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
    ]),
    testIn: Uint8Array.from([
      0, 0, 0, 0, 0, 0,
      0, 0, 3, 0, 0, 0,
      0, 3, 3, 0, 0, 0,
      0, 0, 3, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
      0, 0, 0, 0, 0, 0,
    ]),
  },
];

export function buildTemplatePuzzle(tmpl) {
  return {
    idx: -1,
    name: tmpl.name,
    ex1In: Uint8Array.from(tmpl.ex1In),
    ex1Out: runVm(tmpl.ex1In, tmpl.ops),
    ex2In: Uint8Array.from(tmpl.ex2In),
    ex2Out: runVm(tmpl.ex2In, tmpl.ops),
    testIn: Uint8Array.from(tmpl.testIn),
    seedU16: 0x1993,
    isCustom: true,
  };
}
