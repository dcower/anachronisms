/**
 * Bit-exact JavaScript port of the 1993 SNES + SuperFX (GSU-2)
 * AI Turtle Vector Coder (Engine A: 1.58-bit MinGRU LLM, Engine B: 50-opcode Q10.6 Turtle VM).
 *
 * Loads ml/out/turtle_llm.bin directly and mirrors ml/ref_turtle.py & rom/src/gsu_turtle.asm
 * down to every signed shift, clamp, wrap, LFSR step, and clipped pixel.
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const M_OUT = 50;
export const N_PROMPTS = 6;
export const VOCAB_SIZE = 56;
export const TOP_K = 8;
export const MIN_LEN = 16;
export const MAX_LEN = 48;

export const CANVAS_W = 160;
export const CANVAS_H = 128;
export const CANVAS_CLEAR_IDX = 7;
export const MAX_VM_STEPS = 512;

export const HOME_X_FP = 80 << 6; // 5120 (Q10.6)
export const HOME_Y_FP = 64 << 6; // 4096 (Q10.6)

export const TOTAL_BYTES = 0xaba2; // 43,938 B
const OFF_SIGMOID = 0x0100;
const OFF_TANH = 0x0200;
const OFF_EXP = 0x0300;
const OFF_DX_Q6 = 0x0400;
const OFF_DY_Q6 = 0x0418;
const OFF_PALETTES = 0x0430;
const OFF_EMB = 0x0500;
const OFF_LAYERS = 0x1a00;
const OFF_LM_HEAD = 0xa6be;

export const OP_NAMES = Object.freeze([
  // 0..4: FWD
  "FWD_4", "FWD_8", "FWD_16", "FWD_24", "FWD_32",
  // 5..8: JMP
  "JMP_4", "JMP_8", "JMP_16", "JMP_24",
  // 9..14: Turn right
  "TR_15", "TR_30", "TR_45", "TR_60", "TR_90", "TR_120",
  // 15..20: Turn left
  "TL_15", "TL_30", "TL_45", "TL_60", "TL_90", "TL_120",
  // 21..23: Nav & stack
  "HOME", "PUSH", "POP",
  // 24..26: Circle outline
  "CIRC_6", "CIRC_12", "CIRC_20",
  // 27..29: Filled disc
  "DISC_4", "DISC_8", "DISC_14",
  // 30..32: Filled rect
  "RECT_12", "RECT_20", "RECT_32",
  // 33..34: Filled upright 45-deg triangle
  "TRI_14", "TRI_24",
  // 35..39: Bounded 1-deep loops
  "REP_4", "REP_6", "REP_8", "REP_12", "END_REP",
  // 40..47: Colors
  "COL_0", "COL_1", "COL_2", "COL_3", "COL_4", "COL_5", "COL_6", "COL_7",
  // 48..49: Control
  "HALT", "NOP",
]);

// Compact 4-char mnemonics matching the on-SNES BG2 HUD
export const OP_HUD_NAMES = Object.freeze([
  "FWD4", "FWD8", "FW16", "FW24", "FW32",
  "JMP4", "JMP8", "JM16", "JM24",
  "TR15", "TR30", "TR45", "TR60", "TR90", "T120",
  "TL15", "TL30", "TL45", "TL60", "TL90", "L120",
  "HOME", "PUSH", "POP",
  "CIR6", "CI12", "CI20",
  "DSC4", "DSC8", "DS14",
  "RC12", "RC20", "RC32",
  "TR14", "TR24",
  "REP4", "REP6", "REP8", "RP12", "ENDR",
  "COL0", "COL1", "COL2", "COL3", "COL4", "COL5", "COL6", "COL7",
  "HALT", "NOP",
]);

export const PROMPT_NAMES = Object.freeze([
  "CASTLE",
  "TREE",
  "ROCKET",
  "FLOWER",
  "CAT",
  "MANDALA",
]);

export const PROMPT_META = Object.freeze([
  { id: 0, name: "CASTLE", label: "Castle", subtitle: "Towers & banners", defaultSeed: 0 },
  { id: 1, name: "TREE", label: "Tree", subtitle: "Layered canopy", defaultSeed: 2 },
  { id: 2, name: "ROCKET", label: "Rocket", subtitle: "Orbital launch", defaultSeed: 0 },
  { id: 3, name: "FLOWER", label: "Flower", subtitle: "Looped petals", defaultSeed: 0 },
  { id: 4, name: "CAT", label: "Cat", subtitle: "Ears & whiskers", defaultSeed: 0 },
  { id: 5, name: "MANDALA", label: "Mandala", subtitle: "8-fold radial", defaultSeed: 0 },
]);

export const COLOR_ROLE_LABELS = Object.freeze([
  // CASTLE
  ["Limestone", "Slate stone", "Crimson roof", "Window gold", "Oak gate", "Meadow grass", "Moonlight", "Azure moat"],
  // TREE
  ["Bark brown", "Deep forest", "Emerald leaf", "Sunlit lime", "Blossom pink", "Golden sun", "Cloud white", "Dark bark"],
  // ROCKET
  ["Hull white", "Steel trim", "Crimson nose", "Exhaust flame", "Plasma core", "Porthole cyan", "Nebula violet", "Thruster steel"],
  // FLOWER
  ["Stem green", "Leaf emerald", "Coral petal", "Magenta ring", "Marigold sun", "Cream daisy", "Violet bloom", "Tangerine"],
  // CAT
  ["Ginger fur", "Cream belly", "Charcoal", "Rosy ears", "Emerald eyes", "Gold bell", "Whiskers", "Crimson collar"],
  // MANDALA
  ["Electric cyan", "Neon magenta", "Luminous gold", "Royal violet", "Teal emerald", "Coral flame", "Pearl white", "Sapphire glow"],
]);

export const FWD_DISTS = Object.freeze([4, 8, 16, 24, 32]);
export const JMP_DISTS = Object.freeze([4, 8, 16, 24]);
export const TR_DELTAS = Object.freeze([1, 2, 3, 4, 6, 8]);
export const TL_DELTAS = Object.freeze([23, 22, 21, 20, 18, 16]);
export const CIRC_RADII = Object.freeze([6, 12, 20]);
export const DISC_RADII = Object.freeze([4, 8, 14]);
export const RECT_DIMS = Object.freeze([[12, 12], [20, 20], [32, 24]]);
export const TRI_HEIGHTS = Object.freeze([8, 13]);
export const REP_COUNTS = Object.freeze([4, 6, 8, 12]);

export const HALT_ID = 48;
export const NOP_ID = 49;

export function toI16(x) {
  return (x << 16) >> 16;
}

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

export function opCategory(op) {
  if (op <= 4) return "draw";       // FWD_*
  if (op <= 8) return "move";       // JMP_*
  if (op <= 20) return "turn";      // TR_*, TL_*
  if (op === 21) return "move";     // HOME
  if (op === 22 || op === 23) return "stack"; // PUSH, POP
  if (op <= 34) return "shape";     // CIRC, DISC, RECT, TRI
  if (op <= 39) return "loop";      // REP_*, END_REP
  if (op <= 47) return "color";     // COL_*
  return "ctrl";                    // HALT, NOP
}

export function isVisibleDrawOp(op) {
  return (op >= 0 && op <= 4) || (op >= 24 && op <= 34);
}

export function bgr555ToRgb(c) {
  const r5 = c & 0x1f;
  const g5 = (c >> 5) & 0x1f;
  const b5 = (c >> 10) & 0x1f;
  return [
    (r5 << 3) | (r5 >> 2),
    (g5 << 3) | (g5 >> 2),
    (b5 << 3) | (b5 >> 2),
  ];
}

export function bgr555ToHex(c) {
  const [r, g, b] = bgr555ToRgb(c);
  return (
    "#" +
    r.toString(16).padStart(2, "0") +
    g.toString(16).padStart(2, "0") +
    b.toString(16).padStart(2, "0")
  ).toUpperCase();
}

export function crc16Ccitt(bytes) {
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

// =============================================================================
// Binary Unpacking & Engine A (1.58-Bit MinGRU LLM)
// =============================================================================

function unpackTernaryBlock(bytes, view, offset, rows, cols) {
  const stride = cols >> 2;
  const weights = new Int8Array(rows * cols);
  let pos = offset;
  let dst = 0;
  for (let r = 0; r < rows; r++) {
    for (let s = 0; s < stride; s++) {
      const byte = bytes[pos++];
      for (let k = 0; k < 4; k++) {
        const code = (byte >> (2 * k)) & 0x3;
        weights[dst++] = code === 1 ? 1 : code === 2 ? -1 : 0;
      }
    }
  }
  const bias = new Int8Array(rows);
  for (let r = 0; r < rows; r++) {
    bias[r] = view.getInt8(pos + r);
  }
  pos += rows;
  const multQ15 = view.getUint16(pos, true);
  pos += 2;
  return {
    block: { rows, cols, weights, bias, multQ15 },
    nextOffset: pos,
  };
}

function scaledDotRow(block, row, vec) {
  const cols = block.cols;
  const w = block.weights;
  let off = row * cols;
  let acc = 0;
  for (let k = 0; k < cols; k++) {
    const t = w[off++];
    if (t === 1) acc += vec[k];
    else if (t === -1) acc -= vec[k];
  }
  const val = (acc * block.multQ15) >> 15;
  return clampI8(val + block.bias[row]);
}

export function unpackModel(arrayBuffer) {
  const bytes = new Uint8Array(arrayBuffer);
  if (bytes.length !== TOTAL_BYTES) {
    throw new Error(`Unexpected weight size: ${bytes.length} bytes`);
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic =
    String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
  if (magic !== "TRTL" || bytes[4] !== 1) {
    throw new Error("Invalid turtle weight file header");
  }

  const sigmoidLut = new Uint8Array(bytes.slice(OFF_SIGMOID, OFF_SIGMOID + 256));
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) tanhLut[i] = view.getInt8(OFF_TANH + i);
  const expLut = new Uint8Array(bytes.slice(OFF_EXP, OFF_EXP + 256));
  const dxQ6 = new Int8Array(24);
  const dyQ6 = new Int8Array(24);
  for (let i = 0; i < 24; i++) {
    dxQ6[i] = view.getInt8(OFF_DX_Q6 + i);
    dyQ6[i] = view.getInt8(OFF_DY_Q6 + i);
  }

  const palettes = [];
  const palettesRgb = [];
  const palettesHex = [];
  for (let p = 0; p < N_PROMPTS; p++) {
    const pal = new Uint16Array(16);
    const rgb = [];
    const hex = [];
    for (let c = 0; c < 16; c++) {
      const bgr = view.getUint16(OFF_PALETTES + (p * 16 + c) * 2, true);
      pal[c] = bgr;
      rgb.push(bgr555ToRgb(bgr));
      hex.push(bgr555ToHex(bgr));
    }
    palettes.push(pal);
    palettesRgb.push(rgb);
    palettesHex.push(hex);
  }

  const emb = new Int8Array(VOCAB_SIZE * D_MODEL);
  for (let i = 0; i < emb.length; i++) {
    emb[i] = view.getInt8(OFF_EMB + i);
  }

  const layers = [];
  let pos = OFF_LAYERS;
  for (let l = 0; l < N_LAYERS; l++) {
    const wz = unpackTernaryBlock(bytes, view, pos, D_MODEL, D_MODEL);
    const wh = unpackTernaryBlock(bytes, view, wz.nextOffset, D_MODEL, D_MODEL);
    const wo = unpackTernaryBlock(bytes, view, wh.nextOffset, D_MODEL, D_MODEL);
    const wup = unpackTernaryBlock(bytes, view, wo.nextOffset, D_FF, D_MODEL);
    const wdn = unpackTernaryBlock(bytes, view, wup.nextOffset, D_MODEL, D_FF);
    pos = wdn.nextOffset;
    layers.push({
      wZ: wz.block,
      wH: wh.block,
      wO: wo.block,
      wUp: wup.block,
      wDn: wdn.block,
    });
  }
  if (pos !== OFF_LM_HEAD) {
    throw new Error(`Layer section offset mismatch: ${pos}`);
  }
  const lm = unpackTernaryBlock(bytes, view, pos, M_OUT, D_MODEL);
  if (lm.nextOffset !== TOTAL_BYTES) {
    throw new Error(`LM head end mismatch: ${lm.nextOffset}`);
  }

  return {
    sigmoidLut,
    tanhLut,
    expLut,
    dxQ6,
    dyQ6,
    palettes,
    palettesRgb,
    palettesHex,
    emb,
    layers,
    lmHead: lm.block,
  };
}

export function stepToken(model, tok, h) {
  const x = new Int8Array(D_MODEL);
  const embOff = tok * D_MODEL;
  for (let k = 0; k < D_MODEL; k++) {
    x[k] = model.emb[embOff + k];
  }
  const tmp = new Int8Array(D_FF);
  const sig = model.sigmoidLut;
  const tanh = model.tanhLut;

  for (let l = 0; l < N_LAYERS; l++) {
    const layer = model.layers[l];
    const hl = h[l];
    for (let i = 0; i < D_MODEL; i++) {
      const zPre = scaledDotRow(layer.wZ, i, x);
      const hPre = scaledDotRow(layer.wH, i, x);
      const zU8 = sig[zPre + 128];
      const htI8 = tanh[hPre + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }
    for (let j = 0; j < D_MODEL; j++) {
      x[j] = clampI8(x[j] + scaledDotRow(layer.wO, j, hl));
    }
    for (let m = 0; m < D_FF; m++) {
      const v = scaledDotRow(layer.wUp, m, x);
      tmp[m] = v > 0 ? v : 0;
    }
    for (let j = 0; j < D_MODEL; j++) {
      x[j] = clampI8(x[j] + scaledDotRow(layer.wDn, j, tmp));
    }
  }

  const logits = new Int8Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) {
    logits[v] = scaledDotRow(model.lmHead, v, x);
  }
  return logits;
}

export function createLlmSession(model, promptId, seedU16) {
  const h = [
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
  ];
  let rng = ((seedU16 & 0xffff) ^ (((promptId + 1) * 0x9e37) & 0xffff)) & 0xffff;
  if (rng === 0) rng = 0xace1;

  return {
    model,
    promptId,
    seedU16: seedU16 & 0xffff,
    h,
    rng,
    tok: M_OUT + promptId,
    step: 0,
    prog: [],
    done: false,
    lastTopK: [],
  };
}

export function stepLlmSession(session) {
  if (session.done) return null;
  const { model, h } = session;

  if (session.step === MAX_LEN - 1) {
    session.prog.push(HALT_ID);
    session.step += 1;
    session.done = true;
    session.lastTopK = [{ op: HALT_ID, logit: 127, weight: 31, chosen: true }];
    return HALT_ID;
  }

  const logits = stepToken(model, session.tok, h);
  logits[NOP_ID] = -128;
  if (session.step < MIN_LEN) {
    logits[HALT_ID] = -128;
  }

  const topIdx = new Int16Array(TOP_K).fill(-1);
  const topVal = new Int16Array(TOP_K).fill(-129);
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
  const w = new Uint8Array(TOP_K);
  let sumW = 0;
  for (let i = 0; i < TOP_K; i++) {
    const diff = maxL - topVal[i];
    const wi = model.expLut[diff > 255 ? 255 : diff];
    w[i] = wi;
    sumW += wi;
  }

  // Advance 16-bit Galois LFSR once (poly 0xB400)
  const lsb = session.rng & 1;
  session.rng >>>= 1;
  if (lsb) session.rng ^= 0xb400;

  const thresh = ((session.rng & 0xff) * sumW) >> 8;
  let acc = 0;
  let nextTok = topIdx[TOP_K - 1];
  for (let i = 0; i < TOP_K; i++) {
    acc += w[i];
    if (acc > thresh) {
      nextTok = topIdx[i];
      break;
    }
  }

  session.lastTopK = [];
  for (let i = 0; i < TOP_K; i++) {
    session.lastTopK.push({
      op: topIdx[i],
      logit: topVal[i],
      weight: w[i],
      prob: sumW > 0 ? w[i] / sumW : 0,
      chosen: topIdx[i] === nextTok,
    });
  }

  session.prog.push(nextTok);
  session.step += 1;
  if (nextTok === HALT_ID) {
    session.done = true;
  } else {
    session.tok = nextTok;
  }
  return nextTok;
}

export function generateProgram(model, promptId, seedU16) {
  const session = createLlmSession(model, promptId, seedU16);
  while (!session.done) {
    stepLlmSession(session);
  }
  const stateBytes = new Uint8Array(N_LAYERS * D_MODEL);
  for (let l = 0; l < N_LAYERS; l++) {
    for (let i = 0; i < D_MODEL; i++) {
      stateBytes[l * D_MODEL + i] = session.h[l][i] & 0xff;
    }
  }
  return {
    prog: session.prog,
    rngAfter: session.rng,
    stateCrc16: crc16Ccitt(stateBytes),
  };
}

// =============================================================================
// Engine B: Bit-Exact 50-Opcode Q10.6 Turtle / Vector VM
// =============================================================================

function plotClipped(fb, x, y, col) {
  if (x >= 0 && x < CANVAS_W && y >= 0 && y < CANVAS_H) {
    fb[y * CANVAS_W + x] = col;
  }
}

function hline(fb, x0, x1, y, col) {
  if (y < 0 || y >= CANVAS_H || x0 > x1 || x1 < 0 || x0 >= CANVAS_W) return;
  const xa = x0 < 0 ? 0 : x0;
  const xb = x1 >= CANVAS_W ? CANVAS_W - 1 : x1;
  const rowOff = y * CANVAS_W;
  fb.fill(col, rowOff + xa, rowOff + xb + 1);
}

function drawLine(fb, x0, y0, x1, y1, col) {
  const dx = Math.abs(x1 - x0);
  const sx = x0 < x1 ? 1 : -1;
  const dy = -Math.abs(y1 - y0);
  const sy = y0 < y1 ? 1 : -1;
  let err = dx + dy;
  let x = x0;
  let y = y0;
  for (;;) {
    plotClipped(fb, x, y, col);
    if (x === x1 && y === y1) break;
    const e2 = err << 1;
    if (e2 >= dy) {
      err += dy;
      x += sx;
    }
    if (e2 <= dx) {
      err += dx;
      y += sy;
    }
  }
}

function drawCirc(fb, cx, cy, r, col) {
  let x = r;
  let y = 0;
  let d = 1 - r;
  while (x >= y) {
    plotClipped(fb, cx + x, cy + y, col);
    plotClipped(fb, cx - x, cy + y, col);
    plotClipped(fb, cx + x, cy - y, col);
    plotClipped(fb, cx - x, cy - y, col);
    plotClipped(fb, cx + y, cy + x, col);
    plotClipped(fb, cx - y, cy + x, col);
    plotClipped(fb, cx + y, cy - x, col);
    plotClipped(fb, cx - y, cy - x, col);
    y += 1;
    if (d < 0) {
      d += (y << 1) + 1;
    } else {
      x -= 1;
      d += ((y - x) << 1) + 1;
    }
  }
}

function drawDisc(fb, cx, cy, r, col) {
  let x = r;
  let y = 0;
  let d = 1 - r;
  while (x >= y) {
    hline(fb, cx - x, cx + x, cy + y, col);
    hline(fb, cx - x, cx + x, cy - y, col);
    hline(fb, cx - y, cx + y, cy + x, col);
    hline(fb, cx - y, cx + y, cy - x, col);
    y += 1;
    if (d < 0) {
      d += (y << 1) + 1;
    } else {
      x -= 1;
      d += ((y - x) << 1) + 1;
    }
  }
}

function drawRect(fb, cx, cy, w, h, col) {
  const x0 = cx - (w >> 1);
  const x1 = x0 + w - 1;
  const y0 = cy - (h >> 1);
  for (let row = 0; row < h; row++) {
    hline(fb, x0, x1, y0 + row, col);
  }
}

function drawTri(fb, cx, cy, h, col) {
  const y0 = cy - (h >> 1);
  for (let row = 0; row < h; row++) {
    hline(fb, cx - row, cx + row, y0 + row, col);
  }
}

/**
 * Execute Turtle/Vector bytecode up to `maxSteps` (defaults to MAX_VM_STEPS).
 * Optionally records per-step trace snapshots when `recordTrace` is true.
 */
export function executeTurtle(
  prog,
  dxLut,
  dyLut,
  maxSteps = MAX_VM_STEPS,
  recordTrace = false
) {
  const fb = new Uint8Array(CANVAS_W * CANVAS_H);
  fb.fill(CANVAS_CLEAR_IDX);

  let xFp = HOME_X_FP;
  let yFp = HOME_Y_FP;
  let ang = 0;
  let colIdx = 0;
  const stack = [];
  let loopActive = 0;
  let loopStartPc = 0;
  let loopRem = 0;
  let loopTotal = 0;
  let pc = 0;
  const progLen = prog.length;
  let vmSteps = 0;
  let lastPc = -1;
  let lastOp = NOP_ID;
  let halted = false;

  const trace = recordTrace ? [] : null;
  const limit = Math.min(maxSteps, MAX_VM_STEPS);

  while (pc < progLen && vmSteps < limit) {
    const op = prog[pc];
    const curPc = pc;
    vmSteps += 1;
    lastPc = curPc;
    lastOp = op;
    let nextPc = pc + 1;
    let drew = false;

    if (op <= 4) {
      const dist = FWD_DISTS[op];
      const x0 = (xFp + 32) >> 6;
      const y0 = (yFp + 32) >> 6;
      xFp = toI16(xFp + dist * dxLut[ang]);
      yFp = toI16(yFp + dist * dyLut[ang]);
      const x1 = (xFp + 32) >> 6;
      const y1 = (yFp + 32) >> 6;
      drawLine(fb, x0, y0, x1, y1, 8 + colIdx);
      drew = true;
    } else if (op <= 8) {
      const dist = JMP_DISTS[op - 5];
      xFp = toI16(xFp + dist * dxLut[ang]);
      yFp = toI16(yFp + dist * dyLut[ang]);
    } else if (op <= 14) {
      ang = (ang + TR_DELTAS[op - 9]) % 24;
    } else if (op <= 20) {
      ang = (ang + TL_DELTAS[op - 15]) % 24;
    } else if (op === 21) {
      xFp = HOME_X_FP;
      yFp = HOME_Y_FP;
      ang = 0;
    } else if (op === 22) {
      if (stack.length < 4) {
        stack.push({ xFp, yFp, ang, colIdx });
      }
    } else if (op === 23) {
      if (stack.length > 0) {
        const frame = stack.pop();
        xFp = frame.xFp;
        yFp = frame.yFp;
        ang = frame.ang;
        colIdx = frame.colIdx;
      }
    } else if (op <= 26) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawCirc(fb, cx, cy, CIRC_RADII[op - 24], 8 + colIdx);
      drew = true;
    } else if (op <= 29) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawDisc(fb, cx, cy, DISC_RADII[op - 27], 8 + colIdx);
      drew = true;
    } else if (op <= 32) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      const [w, h] = RECT_DIMS[op - 30];
      drawRect(fb, cx, cy, w, h, 8 + colIdx);
      drew = true;
    } else if (op <= 34) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawTri(fb, cx, cy, TRI_HEIGHTS[op - 33], 8 + colIdx);
      drew = true;
    } else if (op <= 38) {
      if (loopActive === 0) {
        loopActive = 1;
        loopStartPc = pc + 1;
        loopTotal = REP_COUNTS[op - 35];
        loopRem = loopTotal;
      }
    } else if (op === 39) {
      if (loopActive === 1) {
        loopRem -= 1;
        if (loopRem > 0) {
          nextPc = loopStartPc;
        } else {
          loopActive = 0;
          loopTotal = 0;
        }
      }
    } else if (op <= 47) {
      colIdx = op - 40;
    } else if (op === 48) {
      halted = true;
    }

    if (recordTrace) {
      trace.push({
        step: vmSteps,
        pc: curPc,
        op,
        xFp,
        yFp,
        px: (xFp + 32) >> 6,
        py: (yFp + 32) >> 6,
        ang,
        colIdx,
        stack: stack.map((f) => ({ ...f })),
        loopActive,
        loopStartPc,
        loopRem,
        loopTotal,
        drew,
      });
    }

    if (halted) break;
    pc = nextPc;
  }

  let drawnPixels = 0;
  for (let i = 0; i < fb.length; i++) {
    if (fb[i] !== CANVAS_CLEAR_IDX) drawnPixels++;
  }

  return {
    fb,
    vmSteps,
    finalXFp: xFp,
    finalYFp: yFp,
    px: (xFp + 32) >> 6,
    py: (yFp + 32) >> 6,
    finalAng: ang,
    finalCol: colIdx,
    finalSp: stack.length,
    stack: stack.map((f) => ({ ...f })),
    loopActive,
    loopStartPc,
    loopRem,
    loopTotal,
    lastPc,
    lastOp,
    done: halted || pc >= progLen || vmSteps >= MAX_VM_STEPS,
    drawnPixels,
    trace,
  };
}

export function renderFbToImageData(fb, paletteRgb, imageData) {
  const dst = imageData.data;
  for (let i = 0; i < fb.length; i++) {
    const rgb = paletteRgb[fb[i]];
    const o = i << 2;
    dst[o] = rgb[0];
    dst[o + 1] = rgb[1];
    dst[o + 2] = rgb[2];
    dst[o + 3] = 255;
  }
}

export function buildDirLuts() {
  const dx = new Int8Array(24);
  const dy = new Int8Array(24);
  for (let a = 0; a < 24; a++) {
    dx[a] = Math.round(64.0 * Math.sin((2.0 * Math.PI * a) / 24.0));
    dy[a] = Math.round(-64.0 * Math.cos((2.0 * Math.PI * a) / 24.0));
  }
  return { dx, dy };
}
