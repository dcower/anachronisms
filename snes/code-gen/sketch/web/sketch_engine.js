/**
 * Pure-Integer 1.58-Bit Residual Sketch Synthesizer & CSG Rasterizer.
 *
 * Loads ml/out/sketch_llm.bin directly in the browser (or Node) and executes
 * the exact integer math of the SuperFX GSU-2 cartridge:
 *   - 576-dim spatial residual feature vector (signed int8 in [-48..+48])
 *   - 5-layer ternary visual encoder + 4-step autoregressive decoder (FMULT; ROL)
 *   - On-chip execution-verified SmartBeam search (division-free uint16 IoU)
 *   - 10-opcode 16x16 CSG drawing rasterizer (additive + subtractive ops)
 */

export const GRID_SIZE = 16;
export const CANVAS_CELLS = 256;
export const D_MODEL = 128;
export const K_IN = 576;
export const N_OPS = 10;
export const MAX_STEPS = 8;
export const N_PRESETS = 12;
export const TOTAL_BYTES = 0xf5b0; // 62,896 B

export const R2_LUT = new Uint8Array([
  0, 1, 2, 4, 5, 8, 10, 13, 17, 20, 25, 29, 34, 40, 49, 64,
]);
export const SQ_LUT = new Uint8Array([
  0, 1, 4, 9, 16, 25, 36, 49, 64, 81, 100, 121, 144, 169, 196, 225,
]);
export const P2_MAX = new Uint8Array([15, 15, 0, 0, 1, 1, 3, 3, 1, 0]);

export const OP_SHORT = [
  "RECT+",
  "RECT-",
  "CIRC+",
  "CIRC-",
  "HLIN+",
  "VLIN+",
  "DGR+",
  "DGL+",
  "TRI+",
  "HALT",
];

export const OP_FULL = [
  "RECT_ADD",
  "RECT_SUB",
  "CIRC_ADD",
  "CIRC_SUB",
  "HLINE_ADD",
  "VLINE_ADD",
  "DIAG_R_ADD",
  "DIAG_L_ADD",
  "TRI_ADD",
  "HALT",
];

export const OP_IS_SUB = [
  false, true, false, true, false, false, false, false, false, false,
];

// Authentic Mode 1 BG Pal 0 colors from rom/tools/gen_hud.py
export const SNES_CANVAS_PAL = {
  backdrop: "#080C18",
  empty: "#10172A",
  grid: "#192440",
  quadGrid: "#293B62",
  sketchFill: "#24D8F8",
  sketchHi: "#C8FFFF",
  sketchSh: "#0E88B0",
  aiFill: "#FFB828",
  aiHi: "#FFF0A8",
  aiSh: "#C07010",
  matchFill: "#48ECFF",
  matchHi: "#FFFFFF",
  matchSh: "#0E88B0",
  missFill: "#24E068",
  missHi: "#B4FFD0",
  missSh: "#10172A",
  overFill: "#FF4058",
  overHi: "#FFB4C0",
  overSh: "#10172A",
};

function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

function reluI8(x) {
  return x > 0 ? x : 0;
}

export function unpackBitmap32(bytes, offset = 0) {
  const grid = new Uint8Array(CANVAS_CELLS);
  for (let y = 0; y < 16; y++) {
    const w = bytes[offset + 2 * y] | (bytes[offset + 2 * y + 1] << 8);
    const base = y * 16;
    for (let x = 0; x < 16; x++) {
      grid[base + x] = (w >> x) & 1;
    }
  }
  return grid;
}

export function packBitmap32(grid) {
  const buf = new Uint8Array(32);
  for (let y = 0; y < 16; y++) {
    let w = 0;
    const base = y * 16;
    for (let x = 0; x < 16; x++) {
      if (grid[base + x]) w |= 1 << x;
    }
    buf[2 * y] = w & 0xff;
    buf[2 * y + 1] = (w >> 8) & 0xff;
  }
  return buf;
}

export function bitmapToHex(buf32) {
  let out = "";
  for (let i = 0; i < buf32.length; i++) {
    out += buf32[i].toString(16).padStart(2, "0");
  }
  return out;
}

/**
 * Unpack one M x K ternary linear block (4 trits/byte + bias_i8[M] + mult_q15).
 * Stores weights as Int8Array(M * K) in {-1, 0, +1} for fast integer matvec,
 * plus raw packed bytes for assembly visualization.
 */
function unpackTernaryBlock(u8, dv, offset, m, k) {
  const rowBytes = k >> 2;
  const w = new Int8Array(m * k);
  const packedStart = offset;
  let pos = offset;
  for (let r = 0; r < m; r++) {
    const rOff = r * k;
    for (let kb = 0; kb < rowBytes; kb++) {
      const byte = u8[pos++];
      const base = rOff + (kb << 2);
      const c0 = byte & 3;
      const c1 = (byte >> 2) & 3;
      const c2 = (byte >> 4) & 3;
      const c3 = (byte >> 6) & 3;
      w[base] = c0 === 1 ? 1 : c0 === 2 ? -1 : 0;
      w[base + 1] = c1 === 1 ? 1 : c1 === 2 ? -1 : 0;
      w[base + 2] = c2 === 1 ? 1 : c2 === 2 ? -1 : 0;
      w[base + 3] = c3 === 1 ? 1 : c3 === 2 ? -1 : 0;
    }
  }
  const bias = new Int8Array(m);
  for (let r = 0; r < m; r++) {
    bias[r] = dv.getInt8(pos++);
  }
  const multQ15 = dv.getUint16(pos, true);
  pos += 2;
  return {
    block: {
      m,
      k,
      w,
      bias,
      multQ15,
      packed: u8.subarray(packedStart, packedStart + m * rowBytes),
    },
    nextPos: pos,
  };
}

/**
 * Parse sketch_llm.bin ArrayBuffer / Uint8Array into an in-memory model.
 */
export function parseSketchModel(buffer) {
  const u8 = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  if (u8.byteLength !== TOTAL_BYTES) {
    throw new Error(`Unexpected model size: ${u8.byteLength} bytes`);
  }
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);

  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  const version = u8[4];
  if (magic !== "SKTC" || version !== 1) {
    throw new Error(`Unsupported binary header (${magic} v${version})`);
  }

  const offPresets = dv.getUint16(0x0e, true);
  const offEmb = dv.getUint16(0x10, true);
  const offEnc = dv.getUint16(0x12, true);
  const offAr = dv.getUint16(0x14, true);
  const offHeads = dv.getUint16(0x16, true);

  // Embedded 12 OOD presets (32B bitmap + 8B ASCII name each)
  const presets = [];
  for (let i = 0; i < N_PRESETS; i++) {
    const bmpOff = offPresets + i * 32;
    const nmOff = 0x0200 + i * 8;
    let rawName = "";
    for (let c = 0; c < 8; c++) {
      rawName += String.fromCharCode(u8[nmOff + c]);
    }
    presets.push({
      id: i,
      name: rawName.trim(),
      rawName,
      bitmap: u8.slice(bmpOff, bmpOff + 32),
      grid: unpackBitmap32(u8, bmpOff),
    });
  }

  // Embeddings @ offEmb (int8)
  let pos = offEmb;
  function readEmb(rows) {
    const arr = new Array(rows);
    for (let r = 0; r < rows; r++) {
      const row = new Int8Array(D_MODEL);
      for (let j = 0; j < D_MODEL; j++) {
        row[j] = dv.getInt8(pos++);
      }
      arr[r] = row;
    }
    return arr;
  }
  const embOp = readEmb(10);
  const embX = readEmb(16);
  const embY = readEmb(16);
  const embP1 = readEmb(16);
  if (pos !== offEnc) throw new Error("Embedding section alignment mismatch");

  // 5-layer visual encoder
  let t;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, K_IN); const wEnc1 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wEnc2 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wEnc3 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wEnc4 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wEnc5 = t.block; pos = t.nextPos;
  if (pos !== offAr) throw new Error("Encoder section alignment mismatch");

  // 4 AR transition blocks
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wAr0 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wAr1 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wAr2 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); const wAr3 = t.block; pos = t.nextPos;
  if (pos !== offHeads) throw new Error("AR section alignment mismatch");

  // 5 output heads
  t = unpackTernaryBlock(u8, dv, pos, 10, D_MODEL); const wHeadOp = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, 16, D_MODEL); const wHeadX = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, 16, D_MODEL); const wHeadY = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, 16, D_MODEL); const wHeadP1 = t.block; pos = t.nextPos;
  t = unpackTernaryBlock(u8, dv, pos, 16, D_MODEL); const wHeadP2 = t.block; pos = t.nextPos;

  return {
    totalBytes: u8.byteLength,
    presets,
    embOp,
    embX,
    embY,
    embP1,
    wEnc1,
    wEnc2,
    wEnc3,
    wEnc4,
    wEnc5,
    wAr0,
    wAr1,
    wAr2,
    wAr3,
    wHeadOp,
    wHeadX,
    wHeadY,
    wHeadP1,
    wHeadP2,
  };
}

/**
 * Exact 10-opcode 16x16 CSG rasterizer (in-place on Uint8Array(256)).
 */
export function rasterizeInstr(canvas, op, x, y, param) {
  const p1 = (param >> 4) & 0x0f;
  const p2 = param & 0x0f;

  if (op === 0 || op === 1) {
    const val = op === 0 ? 1 : 0;
    const xEnd = x + p1 > 15 ? 15 : x + p1;
    const yEnd = y + p2 > 15 ? 15 : y + p2;
    for (let py = y; py <= yEnd; py++) {
      const row = py << 4;
      for (let px = x; px <= xEnd; px++) {
        canvas[row + px] = val;
      }
    }
  } else if (op === 2 || op === 3) {
    const val = op === 2 ? 1 : 0;
    const r2 = R2_LUT[p1];
    for (let py = 0; py < 16; py++) {
      const dy = py - y;
      const dy2 = SQ_LUT[dy < 0 ? -dy : dy];
      if (dy2 > r2) continue;
      const row = py << 4;
      for (let px = 0; px < 16; px++) {
        const dx = px - x;
        const dx2 = SQ_LUT[dx < 0 ? -dx : dx];
        if (dy2 + dx2 <= r2) {
          canvas[row + px] = val;
        }
      }
    }
  } else if (op === 4) {
    const thick = (p2 & 1) + 1;
    const xEnd = x + p1 > 15 ? 15 : x + p1;
    const yEnd = y + thick - 1 > 15 ? 15 : y + thick - 1;
    for (let py = y; py <= yEnd; py++) {
      const row = py << 4;
      for (let px = x; px <= xEnd; px++) {
        canvas[row + px] = 1;
      }
    }
  } else if (op === 5) {
    const thick = (p2 & 1) + 1;
    const xEnd = x + thick - 1 > 15 ? 15 : x + thick - 1;
    const yEnd = y + p1 > 15 ? 15 : y + p1;
    for (let py = y; py <= yEnd; py++) {
      const row = py << 4;
      for (let px = x; px <= xEnd; px++) {
        canvas[row + px] = 1;
      }
    }
  } else if (op === 6) {
    const thick = (p2 & 3) + 1;
    for (let i = 0; i <= p1; i++) {
      const py = y + i;
      if (py >= 16) break;
      const row = py << 4;
      for (let t = 0; t < thick; t++) {
        const px = x + i + t;
        if (px >= 0 && px < 16) canvas[row + px] = 1;
      }
    }
  } else if (op === 7) {
    const thick = (p2 & 3) + 1;
    for (let i = 0; i <= p1; i++) {
      const py = y + i;
      if (py >= 16) break;
      const row = py << 4;
      for (let t = 0; t < thick; t++) {
        const px = x - i - t;
        if (px >= 0 && px < 16) canvas[row + px] = 1;
      }
    }
  } else if (op === 8) {
    const d = p2 & 1;
    for (let dy = 0; dy <= p1; dy++) {
      const py = d === 0 ? y + dy : y - dy;
      if (py >= 0 && py < 16) {
        let x0 = x - dy;
        if (x0 < 0) x0 = 0;
        let x1 = x + dy;
        if (x1 > 15) x1 = 15;
        const row = py << 4;
        for (let px = x0; px <= x1; px++) {
          canvas[row + px] = 1;
        }
      }
    }
  } else if (op === 9) {
    return;
  }
}

export function replayProgram(prog, nSteps = null) {
  const canvas = new Uint8Array(CANVAS_CELLS);
  const limit = nSteps == null ? prog.length : Math.min(prog.length, nSteps);
  for (let i = 0; i < limit; i++) {
    const [op, x, y, param] = prog[i];
    if (op === 9) break;
    rasterizeInstr(canvas, op, x, y, param);
  }
  return canvas;
}

export function computeInterUnion(rendered, target) {
  let inter = 0;
  let union = 0;
  let missing = 0;
  let overdrawn = 0;
  for (let i = 0; i < 256; i++) {
    const r = rendered[i];
    const t = target[i];
    if (r & t) inter++;
    if (r | t) union++;
    if (t && !r) missing++;
    else if (r && !t) overdrawn++;
  }
  const iouPct = union > 0 ? Math.floor((inter * 100) / union) : 0;
  return { inter, union, missing, overdrawn, iouPct };
}

export function formatInstr(cmd) {
  const [op, x, y, param] = cmd;
  const p1 = (param >> 4) & 0x0f;
  const p2 = param & 0x0f;
  const hx = x.toString(16).toUpperCase();
  const hy = y.toString(16).toUpperCase();
  switch (op) {
    case 0: return `RECT+ ${hx},${hy} ${p1 + 1}x${p2 + 1}`;
    case 1: return `RECT- ${hx},${hy} ${p1 + 1}x${p2 + 1}`;
    case 2: return `CIRC+ ${hx},${hy} r${p1}`;
    case 3: return `CIRC- ${hx},${hy} r${p1}`;
    case 4: return `HLIN+ ${hx},${hy} L${p1 + 1}t${(p2 & 1) + 1}`;
    case 5: return `VLIN+ ${hx},${hy} L${p1 + 1}t${(p2 & 1) + 1}`;
    case 6: return `DGR+  ${hx},${hy} L${p1 + 1}t${(p2 & 3) + 1}`;
    case 7: return `DGL+  ${hx},${hy} L${p1 + 1}t${(p2 & 3) + 1}`;
    case 8: return `TRI+  ${hx},${hy} H${p1 + 1}${(p2 & 1) === 0 ? "U" : "D"}`;
    default: return "HALT";
  }
}

export function describeInstr(cmd) {
  const [op, x, y, param] = cmd;
  const p1 = (param >> 4) & 0x0f;
  const p2 = param & 0x0f;
  switch (op) {
    case 0: return `Add ${p1 + 1}×${p2 + 1} rectangle at (${x}, ${y})`;
    case 1: return `Carve ${p1 + 1}×${p2 + 1} rectangle at (${x}, ${y})`;
    case 2: return `Add disc at (${x}, ${y}) with radius² = ${R2_LUT[p1]}`;
    case 3: return `Carve disc at (${x}, ${y}) with radius² = ${R2_LUT[p1]}`;
    case 4: return `Add horizontal bar (${p1 + 1}px, thick ${(p2 & 1) + 1}) at (${x}, ${y})`;
    case 5: return `Add vertical bar (${p1 + 1}px, thick ${(p2 & 1) + 1}) at (${x}, ${y})`;
    case 6: return `Add \\ diagonal (len ${p1 + 1}, thick ${(p2 & 3) + 1}) from (${x}, ${y})`;
    case 7: return `Add / diagonal (len ${p1 + 1}, thick ${(p2 & 3) + 1}) from (${x}, ${y})`;
    case 8: return `Add ${(p2 & 1) === 0 ? "upright" : "inverted"} triangle (h=${p1 + 1}) at apex (${x}, ${y})`;
    default: return "Halt synthesis (no candidate improves IoU)";
  }
}

/**
 * Exact 576-dim int8 residual feature vector in [-48..+48].
 */
export function buildFeaturesInt(target, rendered) {
  const v = new Int8Array(K_IN);
  for (let y = 0; y < 16; y++) {
    const row = y << 4;
    for (let x = 0; x < 16; x++) {
      const idx = row + x;
      const t = target[idx];
      const r = rendered[idx];
      const d = t - r;
      v[idx] = d * 48;
      v[256 + idx] = t ? 48 : -48;
      if (d > 0) {
        v[512 + y] += 3;
        v[528 + x] += 3;
      } else if (d < 0) {
        v[544 + y] += 3;
        v[560 + x] += 3;
      }
    }
  }
  return v;
}

/**
 * Uniform 1.58-bit ternary matrix-vector product (GSU-2 FMULT; ROL).
 * Arithmetic right shift >> 15 in JS matches exact floor division by 32768.
 */
function ternaryMatVec(block, vec, maxRows = block.m, mode = 0, out = null) {
  const n = maxRows;
  const k = block.k;
  const w = block.w;
  const bias = block.bias;
  const mult = block.multQ15;
  const dst = out || new Int8Array(n);

  for (let r = 0; r < n; r++) {
    const rOff = r * k;
    let acc = 0;
    for (let i = 0; i < k; i++) {
      const t = w[rOff + i];
      if (t === 1) acc += vec[i];
      else if (t === -1) acc -= vec[i];
    }
    const val = (acc * mult) >> 15;
    let c = clampI8(val + bias[r]);
    if (mode === 2) {
      c = reluI8(c);
    } else if (mode === 1) {
      c = clampI8(dst[r] + c);
    }
    dst[r] = c;
  }
  return dst;
}

export function encodeInt(model, vIn) {
  const h = ternaryMatVec(model.wEnc1, vIn, D_MODEL, 2);
  const tmp1 = ternaryMatVec(model.wEnc2, h, D_MODEL, 2);
  ternaryMatVec(model.wEnc3, tmp1, D_MODEL, 1, h);
  const tmp2 = ternaryMatVec(model.wEnc4, h, D_MODEL, 2);
  ternaryMatVec(model.wEnc5, tmp2, D_MODEL, 1, h);
  return h;
}

function arStepInt(sIn, embRow, wAr) {
  const tmp = new Int8Array(D_MODEL);
  const sOut = new Int8Array(D_MODEL);
  for (let i = 0; i < D_MODEL; i++) {
    sOut[i] = sIn[i];
    tmp[i] = reluI8(clampI8(sIn[i] + embRow[i]));
  }
  ternaryMatVec(wAr, tmp, D_MODEL, 1, sOut);
  return sOut;
}

/**
 * Deterministic top-K selection (lower ID wins ties).
 */
export function topkInt(logits, k, limit = logits.length) {
  const topIdx = new Int16Array(k);
  const topVal = new Int16Array(k);
  for (let i = 0; i < k; i++) {
    topIdx[i] = -1;
    topVal[i] = -129;
  }
  for (let v = 0; v < limit; v++) {
    const lv = logits[v];
    for (let p = 0; p < k; p++) {
      if (lv > topVal[p]) {
        for (let q = k - 1; q > p; q--) {
          topIdx[q] = topIdx[q - 1];
          topVal[q] = topVal[q - 1];
        }
        topIdx[p] = v;
        topVal[p] = lv;
        break;
      }
    }
  }
  return topIdx;
}

/**
 * Execute one closed-loop residual SmartBeam step.
 * Mutates `rendered` in-place if an improving primitive is found.
 */
export function synthesizeStepInt(model, target, rendered, stepIdx, captureCandidates = false) {
  const cur = computeInterUnion(rendered, target);
  if (cur.union === 0 || cur.inter === cur.union || stepIdx >= MAX_STEPS) {
    return {
      step: stepIdx,
      cmd: [9, 0, 0, 0],
      asm: "HALT",
      improved: false,
      done: true,
      inter: cur.inter,
      union: cur.union,
      missing: cur.missing,
      overdrawn: cur.overdrawn,
      iouPct: cur.union > 0 ? 100 : 0,
      prevIouPct: cur.iouPct,
      nCands: 0,
      logitsOp: null,
      candidates: [],
    };
  }

  const vIn = buildFeaturesInt(target, rendered);
  const h = encodeInt(model, vIn);
  const logitsOp = ternaryMatVec(model.wHeadOp, h, 10, 0);
  const topOps = topkInt(logitsOp, 3, 9); // Exclude HALT (9)

  let bestInter = cur.inter;
  let bestUnion = cur.union;
  let bestCmd = [9, 0, 0, 0];
  let bestCanv = null;
  let found = false;
  let nCands = 0;
  const candidates = captureCandidates ? [] : null;
  const candBuf = new Uint8Array(CANVAS_CELLS);

  for (let oi = 0; oi < 3; oi++) {
    const op = topOps[oi];
    const s1 = arStepInt(h, model.embOp[op], model.wAr0);
    const logitsX = ternaryMatVec(model.wHeadX, s1, 16, 0);
    const kx = oi < 2 ? 2 : 1;
    const topXs = topkInt(logitsX, kx, 16);

    for (let xi = 0; xi < kx; xi++) {
      const x = topXs[xi];
      const s2 = arStepInt(s1, model.embX[x], model.wAr1);
      const logitsY = ternaryMatVec(model.wHeadY, s2, 16, 0);
      const ky = oi === 0 ? 2 : 1;
      const topYs = topkInt(logitsY, ky, 16);

      for (let yi = 0; yi < ky; yi++) {
        const y = topYs[yi];
        const s3 = arStepInt(s2, model.embY[y], model.wAr2);
        const logitsP1 = ternaryMatVec(model.wHeadP1, s3, 16, 0);
        const kp1 = oi === 0 && xi === 0 && yi === 0 ? 2 : 1;
        const topP1s = topkInt(logitsP1, kp1, 16);

        for (let pi = 0; pi < kp1; pi++) {
          const p1 = topP1s[pi];
          let topP2s;
          let kp2;
          if (P2_MAX[op] === 0) {
            topP2s = [0];
            kp2 = 1;
          } else {
            const s4 = arStepInt(s3, model.embP1[p1], model.wAr3);
            const nP2 = P2_MAX[op] + 1;
            const logitsP2 = ternaryMatVec(model.wHeadP2, s4, nP2, 0);
            topP2s = topkInt(logitsP2, 2, nP2);
            kp2 = 2;
          }

          for (let p2i = 0; p2i < kp2; p2i++) {
            const p2 = topP2s[p2i];
            const param = (p1 << 4) | p2;
            candBuf.set(rendered);
            rasterizeInstr(candBuf, op, x, y, param);
            const m = computeInterUnion(candBuf, target);
            nCands++;

            const lhs = m.inter * bestUnion;
            const rhs = bestInter * m.union;
            const beats =
              m.union > 0 &&
              bestInter < bestUnion &&
              (m.inter === m.union || lhs > rhs);

            if (captureCandidates) {
              candidates.push({
                cmd: [op, x, y, param],
                asm: formatInstr([op, x, y, param]),
                inter: m.inter,
                union: m.union,
                iouPct: m.iouPct,
                lhs,
                rhs,
                wonAtEval: beats,
              });
            }

            if (beats) {
              bestInter = m.inter;
              bestUnion = m.union;
              bestCmd = [op, x, y, param];
              if (!bestCanv) bestCanv = new Uint8Array(CANVAS_CELLS);
              bestCanv.set(candBuf);
              found = true;
            }
          }
        }
      }
    }
  }

  if (found && bestCanv) {
    rendered.set(bestCanv);
    const fin = computeInterUnion(rendered, target);
    const done = stepIdx + 1 >= MAX_STEPS || fin.inter === fin.union;
    return {
      step: stepIdx,
      cmd: bestCmd,
      asm: formatInstr(bestCmd),
      improved: true,
      done,
      inter: fin.inter,
      union: fin.union,
      missing: fin.missing,
      overdrawn: fin.overdrawn,
      iouPct: fin.iouPct,
      prevIouPct: cur.iouPct,
      nCands,
      logitsOp: Array.from(logitsOp),
      topOps: Array.from(topOps),
      candidates: candidates || [],
      vIn,
    };
  }

  return {
    step: stepIdx,
    cmd: [9, 0, 0, 0],
    asm: "HALT",
    improved: false,
    done: true,
    inter: cur.inter,
    union: cur.union,
    missing: cur.missing,
    overdrawn: cur.overdrawn,
    iouPct: cur.iouPct,
    prevIouPct: cur.iouPct,
    nCands,
    logitsOp: Array.from(logitsOp),
    topOps: Array.from(topOps),
    candidates: candidates || [],
    vIn,
  };
}

/**
 * Run complete closed-loop synthesis (up to 8 steps) and return full per-step
 * snapshots so the UI scrubber can scrub instantaneously through every stroke.
 */
export function synthesizeFullInt(model, target, captureCandidates = false) {
  const rendered = new Uint8Array(CANVAS_CELLS);
  const init = computeInterUnion(rendered, target);

  if (init.union === 0) {
    return {
      prog: [],
      asm: [],
      rendered,
      inter: 0,
      union: 0,
      missing: 0,
      overdrawn: 0,
      iouPct: 0,
      trace: [],
      snapshots: [new Uint8Array(CANVAS_CELLS)],
    };
  }

  const prog = [];
  const asm = [];
  const trace = [];
  const snapshots = [new Uint8Array(CANVAS_CELLS)];

  for (let k = 0; k < MAX_STEPS; k++) {
    const res = synthesizeStepInt(model, target, rendered, k, captureCandidates);
    prog.push(res.cmd);
    asm.push(res.asm);
    snapshots.push(new Uint8Array(rendered));
    trace.push(res);
    if (res.done) break;
  }

  const fin = computeInterUnion(rendered, target);
  return {
    prog,
    asm,
    rendered,
    inter: fin.inter,
    union: fin.union,
    missing: fin.missing,
    overdrawn: fin.overdrawn,
    iouPct: fin.iouPct,
    trace,
    snapshots,
  };
}

/**
 * Draw a single 16x16 beveled canvas using the exact SNES GSU-2 6x6 cell bevel
 * recipe (gsu_sketch.asm Block 1: Row 0 hi*4+mid+grid, Rows 1..3 hi+mid*3+sh+grid,
 * Row 4 mid+sh*4+grid, Row 5 grid*6).
 */
export function drawBeveled16x16(ctx, x0, y0, cellPx, target, rendered, mode, hoverCell = null, cursorCell = null) {
  const P = SNES_CANVAS_PAL;
  const total = cellPx * 16;
  ctx.fillStyle = P.backdrop;
  ctx.fillRect(x0, y0, total, total);

  const unit = Math.max(1, Math.floor(cellPx / 6));
  const gridW = Math.max(1, Math.round(cellPx / 6));
  const body = cellPx - gridW;
  const bevel = Math.max(1, Math.floor(body / 5));

  for (let cy = 0; cy < 16; cy++) {
    const py = y0 + cy * cellPx;
    const isQuadRow = cy !== 15 && (cy & 3) === 3;
    const rowGridCol = isQuadRow ? P.quadGrid : P.grid;

    for (let cx = 0; cx < 16; cx++) {
      const px = x0 + cx * cellPx;
      const idx = (cy << 4) + cx;
      const isQuadCol = cx !== 15 && (cx & 3) === 3;
      const colGridCol = isQuadCol ? P.quadGrid : P.grid;

      const t = target ? target[idx] : 0;
      const r = rendered ? rendered[idx] : 0;

      let hi = P.empty;
      let mid = P.empty;
      let sh = P.empty;
      let filled = false;

      if (mode === "sketch") {
        if (t) {
          hi = P.sketchHi; mid = P.sketchFill; sh = P.sketchSh; filled = true;
        }
      } else if (mode === "ai") {
        if (r) {
          hi = P.aiHi; mid = P.aiFill; sh = P.aiSh; filled = true;
        }
      } else if (mode === "diff") {
        if (t && r) {
          hi = P.matchHi; mid = P.matchFill; sh = P.matchSh; filled = true;
        } else if (t && !r) {
          hi = P.missHi; mid = P.missFill; sh = P.missSh; filled = true;
        } else if (!t && r) {
          hi = P.overHi; mid = P.overFill; sh = P.overSh; filled = true;
        }
      }

      // Cell body
      if (!filled) {
        ctx.fillStyle = P.empty;
        ctx.fillRect(px, py, body, body);
      } else if (cellPx === 6) {
        // Exact 6x6 SNES GSU-2 hardware PLOT bevel
        ctx.fillStyle = hi;
        ctx.fillRect(px, py, 4, 1);
        ctx.fillRect(px, py + 1, 1, 3);
        ctx.fillStyle = mid;
        ctx.fillRect(px + 4, py, 1, 1);
        ctx.fillRect(px + 1, py + 1, 3, 3);
        ctx.fillRect(px, py + 4, 1, 1);
        ctx.fillStyle = sh;
        ctx.fillRect(px + 4, py + 1, 1, 3);
        ctx.fillRect(px + 1, py + 4, 4, 1);
      } else {
        ctx.fillStyle = mid;
        ctx.fillRect(px, py, body, body);
        ctx.fillStyle = hi;
        ctx.fillRect(px, py, body - bevel, bevel);
        ctx.fillRect(px, py + bevel, bevel, body - bevel * 2);
        ctx.fillStyle = sh;
        ctx.fillRect(px + body - bevel, py + bevel, bevel, body - bevel);
        ctx.fillRect(px + bevel, py + body - bevel, body - bevel, bevel);
      }

      // Right & bottom CAD gridlines
      ctx.fillStyle = colGridCol;
      ctx.fillRect(px + body, py, gridW, body);
      ctx.fillStyle = rowGridCol;
      ctx.fillRect(px, py + body, cellPx, gridW);
    }
  }

  // Subtle hover preview on interactive sketchpad
  if (hoverCell && hoverCell.x >= 0 && hoverCell.x < 16 && hoverCell.y >= 0 && hoverCell.y < 16) {
    const hx = x0 + hoverCell.x * cellPx;
    const hy = y0 + hoverCell.y * cellPx;
    ctx.strokeStyle = "rgba(255, 255, 255, 0.42)";
    ctx.lineWidth = Math.max(1, unit);
    ctx.strokeRect(hx + 0.5, hy + 0.5, body - 1, body - 1);
  }

  // Glowing hollow bracket cursor (matches OBJ Tile 0/1/2 on hardware)
  if (cursorCell && cursorCell.x >= 0 && cursorCell.x < 16 && cursorCell.y >= 0 && cursorCell.y < 16) {
    const cx = x0 + cursorCell.x * cellPx;
    const cy = y0 + cursorCell.y * cellPx;
    const arm = Math.max(2, Math.floor(cellPx * 0.34));
    const lw = Math.max(1, Math.round(cellPx / 6));
    ctx.fillStyle = cursorCell.erase ? "#FF5C70" : "#F8CE48";
    // Top-left
    ctx.fillRect(cx - lw, cy - lw, arm + lw, lw);
    ctx.fillRect(cx - lw, cy - lw, lw, arm + lw);
    // Top-right
    ctx.fillRect(cx + body - arm, cy - lw, arm + lw, lw);
    ctx.fillRect(cx + body, cy - lw, lw, arm + lw);
    // Bottom-left
    ctx.fillRect(cx - lw, cy + body, arm + lw, lw);
    ctx.fillRect(cx - lw, cy + body - arm, lw, arm + lw);
    // Bottom-right
    ctx.fillRect(cx + body - arm, cy + body, arm + lw, lw);
    ctx.fillRect(cx + body, cy + body - arm, lw, arm + lw);
  }
}
