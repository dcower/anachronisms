/**
 * Bit-Exact Pure-Integer SuperFX GSU-2 Demoscene Engine (JavaScript Port)
 *
 * Implements the exact integer arithmetic of snes-ai-demoscene/rom/src/gsu_demo.asm
 * and snes-ai-demoscene/ml/ref_demo.py directly on ml/out/demo_llm.bin (60,448 B):
 *   - Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN Code-Gen LLM (L=3, D=96, V=38)
 *   - Engine B: 32-opcode Demoscene Stack-VM (80x64 native -> 2x2 Mode 3 PLOT)
 *   - Mode 3 HUD Composer using the real 4bpp hud_font.bin (208 tiles)
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const VOCAB_SIZE = 38;
export const M_OUT = 32;
export const N_VIBES = 6;
export const TOP_K = 8;
export const MIN_LEN = 8;
export const MAX_LEN = 24;
export const VM_W = 80;
export const VM_H = 64;
export const VM_PIXELS = VM_W * VM_H; // 5,120
export const TOTAL_BYTES = 0xec20;    // 60,448 B

export const OFF_SIN_LUT = 0x0100;
export const OFF_COLOR_MAP = 0x0200;
export const OFF_SIGMOID_LUT = 0x0300;
export const OFF_TANH_LUT = 0x0400;
export const OFF_EXP_LUT = 0x0500;
export const OFF_RAD_LUT = 0x0600;
export const OFF_ANG_LUT = 0x1a00;
export const OFF_RINV_LUT = 0x2e00;
export const OFF_PALETTES = 0x4200;
export const OFF_EMB = 0x4e00;
export const OFF_LAYERS = 0x5c40;
export const OFF_LM_HEAD = 0xe8fe;

export const OP_NAMES = [
  // 0..7 Inputs
  "X", "Y", "T", "CX", "CY", "RAD", "ANG", "RINV",
  // 8..13 Constants
  "K1", "K2", "K3", "K4", "K8", "K16",
  // 14..20 Unary
  "SIN", "COS", "ABS", "NEG", "SHR1", "SHR2", "SHL1",
  // 21..27 Binary
  "ADD", "SUB", "MUL", "XOR", "AND", "OR", "MIX",
  // 28..29 Stack
  "DUP", "SWAP",
  // 30..31 Control
  "HALT", "NOP",
  // 32..37 Vibe prompt tokens
  "<PLASMA>", "<TUNNEL>", "<SPIRAL>", "<WAVES>", "<RIPPLE>", "<CHECKER>",
];

export const VIBE_NAMES = ["PLASMA", "TUNNEL", "SPIRAL", "WAVES", "RIPPLE", "CHECKER"];

export const VIBE_META = [
  { name: "PLASMA",  label: "Plasma",  subtitle: "Neon interference waves", defaultSeed: 0, hwFps: 7.4 },
  { name: "TUNNEL",  label: "Tunnel",  subtitle: "Reciprocal polar warp",   defaultSeed: 0, hwFps: 6.7 },
  { name: "SPIRAL",  label: "Spiral",  subtitle: "Ultraviolet vortex",      defaultSeed: 0, hwFps: 7.2 },
  { name: "WAVES",   label: "Waves",   subtitle: "Bioluminescent ripples",  defaultSeed: 1, hwFps: 8.2 },
  { name: "RIPPLE",  label: "Ripple",  subtitle: "Concentric liquid rings", defaultSeed: 0, hwFps: 6.7 },
  { name: "CHECKER", label: "Checker", subtitle: "Synthwave XOR grid",      defaultSeed: 0, hwFps: 6.9 },
];

export const OP_DESCS = {
  X: "Push pixel X coordinate (0..79)",
  Y: "Push pixel Y coordinate (0..63)",
  T: "Push animation frame counter T",
  CX: "Push centered X coordinate (x − 40)",
  CY: "Push centered Y coordinate (y − 32)",
  RAD: "Push polar radius from center (ROM LUT)",
  ANG: "Push polar angle 0..255 around center (ROM LUT)",
  RINV: "Push perspective inverse radius 1/(r+5) (ROM LUT)",
  K1: "Push constant 1",
  K2: "Push constant 2",
  K3: "Push constant 3",
  K4: "Push constant 4",
  K8: "Push constant 8",
  K16: "Push constant 16",
  SIN: "Signed 8-bit sine lookup SIN_LUT[a & 255]",
  COS: "Signed 8-bit cosine lookup SIN_LUT[(a + 64) & 255]",
  ABS: "16-bit absolute value |a|",
  NEG: "16-bit two's-complement negate (−a)",
  SHR1: "Arithmetic right shift by 1 (GSU ASR)",
  SHR2: "Arithmetic right shift by 2 (GSU ASR; ASR)",
  SHL1: "Left shift by 1 (GSU ADD R0, R0)",
  ADD: "Pop b, a; push 16-bit (a + b)",
  SUB: "Pop b, a; push 16-bit (a − b)",
  MUL: "Pop b, a; push low 16 bits of a × b (GSU LMULT)",
  XOR: "Pop b, a; push bitwise (a ^ b)",
  AND: "Pop b, a; push bitwise (a & b)",
  OR: "Pop b, a; push bitwise (a | b)",
  MIX: "Pop b, a; push average (a + b) >> 1 (GSU ADD; ASR)",
  DUP: "Duplicate top of stack (1-op VmSpill)",
  SWAP: "Swap top two stack slots",
  HALT: "Stop program & map TOS to Mode 3 palette color",
  NOP: "No-op (compiled away to 0 cycles)",
};

const TRIT_DECODE = new Int8Array([0, 1, -1, 0]);

export function toI16(x) {
  return (x << 16) >> 16;
}

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

export function bgr555ToRgb(c) {
  const r5 = c & 31;
  const g5 = (c >> 5) & 31;
  const b5 = (c >> 10) & 31;
  return [
    (r5 << 3) | (r5 >> 2),
    (g5 << 3) | (g5 >> 2),
    (b5 << 3) | (b5 >> 2),
  ];
}

export function bgr555ToRgba32(c) {
  const [r, g, b] = bgr555ToRgb(c);
  // Little-endian ABGR for Uint32Array view over ImageData
  return (0xff000000 | (b << 16) | (g << 8) | r) >>> 0;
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

function readTernaryBlock(bytes, dv, offset, m, k) {
  const rowBytes = k >> 2;
  const wbLen = m * rowBytes;
  const packed = bytes.slice(offset, offset + wbLen);
  const w = new Int8Array(m * k);
  let pIdx = offset;
  let wIdx = 0;
  for (let i = 0; i < wbLen; i++) {
    const b = bytes[pIdx++];
    w[wIdx++] = TRIT_DECODE[b & 3];
    w[wIdx++] = TRIT_DECODE[(b >> 2) & 3];
    w[wIdx++] = TRIT_DECODE[(b >> 4) & 3];
    w[wIdx++] = TRIT_DECODE[(b >> 6) & 3];
  }
  offset += wbLen;

  const bias = new Int8Array(m);
  for (let i = 0; i < m; i++) {
    bias[i] = dv.getInt8(offset++);
  }
  const multQ15 = dv.getUint16(offset, true);
  offset += 2;

  return { block: { m, k, w, packed, bias, multQ15 }, nextOffset: offset };
}

/**
 * Parse the single-bank 60,448-byte SuperFX model binary (ml/out/demo_llm.bin).
 */
export function parseDsfxBin(arrayBuffer) {
  const bytes = new Uint8Array(arrayBuffer);
  if (bytes.length !== TOTAL_BYTES) {
    throw new Error(`Unexpected binary size: ${bytes.length} (expected ${TOTAL_BYTES})`);
  }
  const dv = new DataView(arrayBuffer, 0, TOTAL_BYTES);
  const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
  if (magic !== "DSFX" || bytes[4] !== 1) {
    throw new Error(`Invalid binary header: ${magic} v${bytes[4]}`);
  }

  const sinLut = new Int8Array(256);
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) {
    sinLut[i] = dv.getInt8(OFF_SIN_LUT + i);
    tanhLut[i] = dv.getInt8(OFF_TANH_LUT + i);
  }
  const colorMap = bytes.slice(OFF_COLOR_MAP, OFF_COLOR_MAP + 256);
  const sigmoidLut = bytes.slice(OFF_SIGMOID_LUT, OFF_SIGMOID_LUT + 256);
  const expLut = bytes.slice(OFF_EXP_LUT, OFF_EXP_LUT + 256);
  const radLut = bytes.slice(OFF_RAD_LUT, OFF_RAD_LUT + VM_PIXELS);
  const angLut = bytes.slice(OFF_ANG_LUT, OFF_ANG_LUT + VM_PIXELS);
  const rinvLut = bytes.slice(OFF_RINV_LUT, OFF_RINV_LUT + VM_PIXELS);

  const palettes555 = [];
  const palettesRgba = [];
  const palettesHex = [];
  for (let v = 0; v < N_VIBES; v++) {
    const p555 = new Uint16Array(256);
    const pRgba = new Uint32Array(256);
    const pHex = new Array(256);
    const base = OFF_PALETTES + v * 512;
    for (let i = 0; i < 256; i++) {
      const c = dv.getUint16(base + i * 2, true);
      p555[i] = c;
      pRgba[i] = bgr555ToRgba32(c);
      pHex[i] = bgr555ToHex(c);
    }
    palettes555.push(p555);
    palettesRgba.push(pRgba);
    palettesHex.push(pHex);
  }

  const emb = [];
  for (let tok = 0; tok < VOCAB_SIZE; tok++) {
    const row = new Int8Array(D_MODEL);
    const base = OFF_EMB + tok * D_MODEL;
    for (let k = 0; k < D_MODEL; k++) {
      row[k] = dv.getInt8(base + k);
    }
    emb.push(row);
  }

  let off = OFF_LAYERS;
  const layers = [];
  for (let l = 0; l < N_LAYERS; l++) {
    let r;
    r = readTernaryBlock(bytes, dv, off, D_MODEL, D_MODEL); const w_z = r.block; off = r.nextOffset;
    r = readTernaryBlock(bytes, dv, off, D_MODEL, D_MODEL); const w_h = r.block; off = r.nextOffset;
    r = readTernaryBlock(bytes, dv, off, D_MODEL, D_MODEL); const w_o = r.block; off = r.nextOffset;
    r = readTernaryBlock(bytes, dv, off, D_FF, D_MODEL);    const w_up = r.block; off = r.nextOffset;
    r = readTernaryBlock(bytes, dv, off, D_MODEL, D_FF);    const w_dn = r.block; off = r.nextOffset;
    layers.push({ w_z, w_h, w_o, w_up, w_dn });
  }
  if (off !== OFF_LM_HEAD) {
    throw new Error(`Layer offset mismatch: ${off} !== ${OFF_LM_HEAD}`);
  }
  const lmRes = readTernaryBlock(bytes, dv, off, M_OUT, D_MODEL);
  if (lmRes.nextOffset !== TOTAL_BYTES) {
    throw new Error(`LM head end mismatch: ${lmRes.nextOffset} !== ${TOTAL_BYTES}`);
  }

  return {
    sinLut,
    colorMap,
    sigmoidLut,
    tanhLut,
    expLut,
    radLut,
    angLut,
    rinvLut,
    palettes555,
    palettesRgba,
    palettesHex,
    emb,
    layers,
    lmHead: lmRes.block,
  };
}

/* ============================================================================
 * Engine A: Pure-Integer 1.58-Bit MinGRU Code-Gen LLM
 * ============================================================================ */

function scaledDotRow(w, rowOff, vec, k, multQ15, biasI8) {
  let acc = 0;
  for (let i = 0; i < k; i++) {
    const wk = w[rowOff + i];
    if (wk === 1) acc += vec[i];
    else if (wk === -1) acc -= vec[i];
  }
  // Exact GSU-2 FMULT; ROL: arithmetic right shift by 15
  const val = (acc * multQ15) >> 15;
  return clampI8(val + biasI8);
}

/**
 * Run one bit-exact token step, mutating h[0..2] (Int8Array(96) each) in place.
 * Returns Int8Array(32) logits.
 */
export function stepLlmToken(model, tok, h) {
  const x = new Int8Array(model.emb[tok]);
  const tmp = new Int8Array(D_FF);
  const sig = model.sigmoidLut;
  const th = model.tanhLut;

  for (let l = 0; l < N_LAYERS; l++) {
    const lyr = model.layers[l];
    const hl = h[l];
    const wz = lyr.w_z;
    const wh = lyr.w_h;
    const wo = lyr.w_o;
    const wup = lyr.w_up;
    const wdn = lyr.w_dn;

    // 1. MinGRU fused gate + candidate + in-place state update
    for (let i = 0; i < D_MODEL; i++) {
      const rowOff = i * D_MODEL;
      const zPre = scaledDotRow(wz.w, rowOff, x, D_MODEL, wz.multQ15, wz.bias[i]);
      const hPre = scaledDotRow(wh.w, rowOff, x, D_MODEL, wh.multQ15, wh.bias[i]);
      const zU8 = sig[zPre + 128];
      const htI8 = th[hPre + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }

    // 2. Output projection residual in-place on x
    for (let j = 0; j < D_MODEL; j++) {
      const oVal = scaledDotRow(wo.w, j * D_MODEL, hl, D_MODEL, wo.multQ15, wo.bias[j]);
      x[j] = clampI8(x[j] + oVal);
    }

    // 3. ReLU FFN residual
    for (let m = 0; m < D_FF; m++) {
      const u = scaledDotRow(wup.w, m * D_MODEL, x, D_MODEL, wup.multQ15, wup.bias[m]);
      tmp[m] = u > 0 ? u : 0;
    }
    for (let j = 0; j < D_MODEL; j++) {
      const dVal = scaledDotRow(wdn.w, j * D_FF, tmp, D_FF, wdn.multQ15, wdn.bias[j]);
      x[j] = clampI8(x[j] + dVal);
    }
  }

  const lm = model.lmHead;
  const logits = new Int8Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) {
    logits[v] = scaledDotRow(lm.w, v * D_MODEL, x, D_MODEL, lm.multQ15, lm.bias[v]);
  }
  return logits;
}

export function initLfsr(vibeId, seedU16) {
  const rng = ((seedU16 & 0xffff) ^ (((vibeId + 1) * 0x9e37) & 0xffff)) & 0xffff;
  return rng === 0 ? 0xace1 : rng;
}

export function stepLfsr(rng) {
  const lsb = rng & 1;
  rng >>>= 1;
  if (lsb) rng ^= 0xb400;
  return rng & 0xffff;
}

export function sampleTop8(logits, expLut, rng, step) {
  const masked = new Int16Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) masked[v] = logits[v];
  masked[31] = -128; // never sample NOP
  if (step < MIN_LEN) {
    masked[30] = -128; // suppress HALT before min_len
  }

  const topIdx = new Int16Array(TOP_K).fill(-1);
  const topVal = new Int16Array(TOP_K).fill(-129);
  for (let v = 0; v < M_OUT; v++) {
    const lv = masked[v];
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
  const weights = new Uint8Array(TOP_K);
  let sumW = 0;
  for (let i = 0; i < TOP_K; i++) {
    let d = maxL - topVal[i];
    if (d > 255) d = 255;
    const w = expLut[d];
    weights[i] = w;
    sumW += w;
  }

  rng = stepLfsr(rng);
  const thresh = ((rng & 0xff) * sumW) >> 8;

  let acc = 0;
  let chosen = topIdx[0];
  for (let i = 0; i < TOP_K; i++) {
    acc += weights[i];
    if (acc > thresh) {
      chosen = topIdx[i];
      break;
    }
  }

  const top8 = [];
  for (let i = 0; i < TOP_K; i++) {
    top8.push({
      tok: topIdx[i],
      name: OP_NAMES[topIdx[i]],
      logit: topVal[i],
      weight: weights[i],
      prob: sumW > 0 ? weights[i] / sumW : 0,
    });
  }
  return { chosen, rng, top8, sumW, thresh };
}

/**
 * Create a stateful step-by-step generator (mirrors SNES V_CMD=0 init + V_CMD=1 per token).
 */
export function createShaderGenerator(model, vibeId, seedU16) {
  const h = [
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
  ];
  let rng = initLfsr(vibeId, seedU16 & 0xffff);
  let tok = 32 + vibeId;
  let step = 0;
  let done = false;
  const prog = [];
  const stepDetails = [];

  return {
    vibeId,
    seed: seedU16 & 0xffff,
    prog,
    stepDetails,
    get step() { return step; },
    get done() { return done; },
    get rng() { return rng; },
    get hiddenState() { return h; },
    nextToken() {
      if (done) return null;
      if (step === MAX_LEN - 1) {
        prog.push(30);
        const detail = { step, inTok: tok, outTok: 30, forcedHalt: true, top8: [], rng, sumW: 0, thresh: 0 };
        stepDetails.push(detail);
        step++;
        done = true;
        return detail;
      }
      const logits = stepLlmToken(model, tok, h);
      const sampled = sampleTop8(logits, model.expLut, rng, step);
      rng = sampled.rng;
      const nextTok = sampled.chosen;
      prog.push(nextTok);
      const detail = {
        step,
        inTok: tok,
        outTok: nextTok,
        forcedHalt: false,
        top8: sampled.top8,
        rng,
        sumW: sampled.sumW,
        thresh: sampled.thresh,
      };
      stepDetails.push(detail);
      step++;
      if (nextTok === 30) {
        done = true;
      } else {
        tok = nextTok;
      }
      return detail;
    },
    finishAll() {
      while (!done) this.nextToken();
      return prog;
    },
  };
}

export function generateShader(model, vibeId, seedU16) {
  const gen = createShaderGenerator(model, vibeId, seedU16);
  gen.finishAll();
  return { prog: gen.prog, stepDetails: gen.stepDetails, rng: gen.rng };
}

/* ============================================================================
 * Engine B: Bit-Exact 32-Opcode Stack-VM + Prefix Execution & Pixel Tracer
 * ============================================================================ */

export function execVmPixel(prog, x, y, t, model, stopAfterIdx = -1, captureTrace = false) {
  const S = new Int16Array(8);
  let sp = 0;
  const t16 = toI16(t);
  const px = y * VM_W + x;
  const radVal = model.radLut[px];
  const angVal = model.angLut[px];
  const rinvVal = model.rinvLut[px];
  const sinLut = model.sinLut;
  const limit = stopAfterIdx >= 0 ? Math.min(prog.length, stopAfterIdx + 1) : prog.length;
  const trace = captureTrace ? [] : null;

  for (let i = 0; i < limit; i++) {
    const op = prog[i];
    if (op === 30) {
      if (trace) {
        trace.push({ i, op, sp, tos: sp > 0 ? S[sp - 1] : 0, stack: Array.from(S.slice(0, sp)) });
      }
      break;
    }

    if (op < 14) {
      let v = 0;
      switch (op) {
        case 0: v = x; break;
        case 1: v = y; break;
        case 2: v = t16; break;
        case 3: v = x - 40; break;
        case 4: v = y - 32; break;
        case 5: v = radVal; break;
        case 6: v = angVal; break;
        case 7: v = rinvVal; break;
        case 8: v = 1; break;
        case 9: v = 2; break;
        case 10: v = 3; break;
        case 11: v = 4; break;
        case 12: v = 8; break;
        case 13: v = 16; break;
      }
      const v16 = (v << 16) >> 16;
      if (sp < 8) S[sp++] = v16;
      else S[7] = v16;
    } else if (op < 21) {
      const a = sp > 0 ? S[--sp] : 0;
      let v = 0;
      switch (op) {
        case 14: v = sinLut[a & 0xff]; break;
        case 15: v = sinLut[(a + 64) & 0xff]; break;
        case 16: v = a < 0 ? ((-a) << 16) >> 16 : a; break;
        case 17: v = ((-a) << 16) >> 16; break;
        case 18: v = a >> 1; break;
        case 19: v = a >> 2; break;
        case 20: v = ((a << 1) << 16) >> 16; break;
      }
      if (sp < 8) S[sp++] = v;
      else S[7] = v;
    } else if (op < 28) {
      const b = sp > 0 ? S[--sp] : 0;
      const a = sp > 0 ? S[--sp] : 0;
      let v = 0;
      switch (op) {
        case 21: v = ((a + b) << 16) >> 16; break;
        case 22: v = ((a - b) << 16) >> 16; break;
        case 23: v = ((Math.imul(a, b)) << 16) >> 16; break;
        case 24: v = ((a ^ b) << 16) >> 16; break;
        case 25: v = ((a & b) << 16) >> 16; break;
        case 26: v = ((a | b) << 16) >> 16; break;
        case 27: v = (((a + b) << 16) >> 16) >> 1; break;
      }
      if (sp < 8) S[sp++] = v;
      else S[7] = v;
    } else if (op === 28) {
      const v = sp > 0 ? S[sp - 1] : 0;
      if (sp < 8) S[sp++] = v;
      else S[7] = v;
    } else if (op === 29) {
      if (sp >= 2) {
        const tmp = S[sp - 1];
        S[sp - 1] = S[sp - 2];
        S[sp - 2] = tmp;
      }
    }

    if (trace) {
      trace.push({ i, op, sp, tos: sp > 0 ? S[sp - 1] : 0, stack: Array.from(S.slice(0, sp)) });
    }
  }

  const tos = sp > 0 ? S[sp - 1] : 0;
  const colorIdx = model.colorMap[tos & 0xff];
  return captureTrace ? { colorIdx, tos, trace } : colorIdx;
}

/**
 * Render an 80x64 Mode 3 palette-index buffer for `prog` (optionally stopping after `stopAfterIdx`).
 */
export function renderVmFrame(prog, t, model, outFb = new Uint8Array(VM_PIXELS), stopAfterIdx = -1) {
  const sinLut = model.sinLut;
  const colorMap = model.colorMap;
  const radLut = model.radLut;
  const angLut = model.angLut;
  const rinvLut = model.rinvLut;
  const t16 = toI16(t);
  const limit = stopAfterIdx >= 0 ? Math.min(prog.length, stopAfterIdx + 1) : prog.length;
  const S = new Int16Array(8);

  let px = 0;
  for (let y = 0; y < VM_H; y++) {
    const cy = y - 32;
    for (let x = 0; x < VM_W; x++) {
      const cx = x - 40;
      let sp = 0;
      for (let i = 0; i < limit; i++) {
        const op = prog[i];
        if (op === 30) break;
        if (op < 14) {
          let v = 0;
          switch (op) {
            case 0: v = x; break;
            case 1: v = y; break;
            case 2: v = t16; break;
            case 3: v = cx; break;
            case 4: v = cy; break;
            case 5: v = radLut[px]; break;
            case 6: v = angLut[px]; break;
            case 7: v = rinvLut[px]; break;
            case 8: v = 1; break;
            case 9: v = 2; break;
            case 10: v = 3; break;
            case 11: v = 4; break;
            case 12: v = 8; break;
            case 13: v = 16; break;
          }
          if (sp < 8) S[sp++] = v;
          else S[7] = v;
        } else if (op < 21) {
          const a = sp > 0 ? S[--sp] : 0;
          let v = 0;
          switch (op) {
            case 14: v = sinLut[a & 0xff]; break;
            case 15: v = sinLut[(a + 64) & 0xff]; break;
            case 16: v = a < 0 ? ((-a) << 16) >> 16 : a; break;
            case 17: v = ((-a) << 16) >> 16; break;
            case 18: v = a >> 1; break;
            case 19: v = a >> 2; break;
            case 20: v = (a << 17) >> 16; break;
          }
          if (sp < 8) S[sp++] = v;
          else S[7] = v;
        } else if (op < 28) {
          const b = sp > 0 ? S[--sp] : 0;
          const a = sp > 0 ? S[--sp] : 0;
          let v = 0;
          switch (op) {
            case 21: v = ((a + b) << 16) >> 16; break;
            case 22: v = ((a - b) << 16) >> 16; break;
            case 23: v = (Math.imul(a, b) << 16) >> 16; break;
            case 24: v = a ^ b; break;
            case 25: v = a & b; break;
            case 26: v = a | b; break;
            case 27: v = (((a + b) << 16) >> 16) >> 1; break;
          }
          if (sp < 8) S[sp++] = v;
          else S[7] = v;
        } else if (op === 28) {
          const v = sp > 0 ? S[sp - 1] : 0;
          if (sp < 8) S[sp++] = v;
          else S[7] = v;
        } else if (op === 29) {
          if (sp >= 2) {
            const tmp = S[sp - 1];
            S[sp - 1] = S[sp - 2];
            S[sp - 2] = tmp;
          }
        }
      }
      const tos = sp > 0 ? S[sp - 1] : 0;
      outFb[px++] = colorMap[tos & 0xff];
    }
  }
  return outFb;
}

/* ============================================================================
 * Compile-Time Stack Analyzer & Expression Tree Builder (mirrors GsuBlock5)
 * ============================================================================ */

export function opCategory(op) {
  if (op < 8) return "input";
  if (op < 14) return "const";
  if (op < 21) return "unary";
  if (op < 28) return "binary";
  if (op < 30) return "stack";
  return "control";
}

function wrapIfNeeded(node, parens) {
  return parens && node.isBin ? `(${node.text})` : node.text;
}

/**
 * Analyze a generated shader program:
 *   - Exact compile-time stack depth spBefore / spAfter (matching GsuBlock5)
 *   - Sub-expression tree & token index spans [spanStart..spanEnd] for each opcode
 *   - Exact Direct-Threaded Code handlers emitted by GsuBlock5
 */
export function analyzeProgram(prog) {
  const stack = [];
  const items = [];
  const dtcStream = [];
  let sp = 0;

  const CONST_VALS = { 8: "1", 9: "2", 10: "3", 11: "4", 12: "8", 13: "16" };
  const INPUT_TEXT = { 0: "x", 1: "y", 2: "t", 3: "cx", 4: "cy", 5: "rad", 6: "ang", 7: "rinv" };
  const BIN_SYM = { 21: "+", 22: "−", 23: "×", 24: "^", 25: "&", 26: "|" };

  for (let i = 0; i < prog.length; i++) {
    const op = prog[i];
    const name = OP_NAMES[op] || "?";
    const cat = opCategory(op);
    const spBefore = sp;
    const emitted = [];
    let exprNode;

    if (op === 31) {
      // NOP: compiled away
      exprNode = stack.length > 0 ? stack[stack.length - 1] : { text: "0", start: i, end: i, isBin: false };
      emitted.push({ handler: "(compiled away)", note: "0 cycles", fused: false });
    } else if (op === 30) {
      if (sp === 0) emitted.push({ handler: "VmOpZero", note: "empty fallback", fused: false });
      emitted.push({ handler: "VmOp30_Halt", note: "COLOR_MAP[R0] → PLOT", fused: false });
      exprNode = stack.length > 0
        ? { text: stack[stack.length - 1].text, start: 0, end: i, isBin: false }
        : { text: "0", start: i, end: i, isBin: false };
    } else if (op < 14) {
      const txt = op < 8 ? INPUT_TEXT[op] : CONST_VALS[op];
      exprNode = { text: txt, start: i, end: i, isBin: false };
      if (sp === 0) {
        sp = 1;
        emitted.push({ handler: `VmOp${String(op).padStart(2, "0")}_${name}`, note: "direct → R0", fused: false });
      } else if (sp < 8) {
        sp++;
        emitted.push({ handler: `VmOp${String(op).padStart(2, "0")}_${name}_S`, note: "fused Spill+Push", fused: true });
      } else {
        emitted.push({ handler: `VmOp${String(op).padStart(2, "0")}_${name}`, note: "overwrite TOS", fused: false });
      }
      if (stack.length < 8) stack.push(exprNode);
      else stack[7] = exprNode;
    } else if (op < 21) {
      if (sp === 0) {
        sp = 1;
        emitted.push({ handler: "VmOpZero", note: "underflow 0", fused: false });
      }
      emitted.push({ handler: `VmOp${op}_${name}`, note: "in-place R0 (0 SRAM)", fused: false });
      const a = stack.length > 0 ? stack.pop() : { text: "0", start: i, end: i, isBin: false };
      let text = "";
      switch (op) {
        case 14: text = `sin(${a.text})`; break;
        case 15: text = `cos(${a.text})`; break;
        case 16: text = `abs(${a.text})`; break;
        case 17: text = `−${wrapIfNeeded(a, true)}`; break;
        case 18: text = `${wrapIfNeeded(a, true)} >> 1`; break;
        case 19: text = `${wrapIfNeeded(a, true)} >> 2`; break;
        case 20: text = `${wrapIfNeeded(a, true)} << 1`; break;
      }
      exprNode = { text, start: a.start, end: i, isBin: op >= 18 };
      stack.push(exprNode);
    } else if (op < 28) {
      if (sp < 2) {
        if (sp === 0) {
          emitted.push({ handler: "VmOpZero", note: "underflow 0", fused: false });
          sp = 1;
        }
        emitted.push({ handler: "VmPushZeroUnder", note: "pad underflow", fused: false });
      } else {
        sp--;
      }
      emitted.push({ handler: `VmOp${op}_${name}`, note: "1 SRAM read, 0 writes", fused: false });
      const b = stack.length > 0 ? stack.pop() : { text: "0", start: i, end: i, isBin: false };
      const a = stack.length > 0 ? stack.pop() : { text: "0", start: i, end: i, isBin: false };
      let text = "";
      if (op === 27) {
        text = `mix(${a.text}, ${b.text})`;
      } else {
        const needParen = op === 23 || op === 24 || op === 25 || op === 26;
        text = `${wrapIfNeeded(a, needParen)} ${BIN_SYM[op]} ${wrapIfNeeded(b, needParen)}`;
      }
      exprNode = { text, start: Math.min(a.start, b.start), end: i, isBin: op !== 27 };
      stack.push(exprNode);
    } else if (op === 28) {
      if (sp === 0) {
        sp = 1;
        emitted.push({ handler: "VmOpZero", note: "empty DUP → 0", fused: false });
        exprNode = { text: "0", start: i, end: i, isBin: false };
        stack.push(exprNode);
      } else if (sp < 8) {
        sp++;
        emitted.push({ handler: "VmSpill", note: "spill R0 → SRAM (1 op)", fused: true });
        exprNode = { ...stack[stack.length - 1], end: i };
        stack.push(exprNode);
      } else {
        emitted.push({ handler: "(full stack)", note: "0 cycles", fused: false });
        exprNode = stack[stack.length - 1];
      }
    } else if (op === 29) {
      if (sp >= 2) {
        emitted.push({ handler: "VmOp29_SWAP", note: "swap R0 ↔ S[sp−2]", fused: false });
        const top = stack[stack.length - 1];
        stack[stack.length - 1] = stack[stack.length - 2];
        stack[stack.length - 2] = top;
      } else {
        emitted.push({ handler: "(no-op)", note: "sp < 2", fused: false });
      }
      exprNode = stack.length > 0 ? stack[stack.length - 1] : { text: "0", start: i, end: i, isBin: false };
    }

    for (const e of emitted) {
      dtcStream.push({ progIdx: i, opName: name, ...e });
    }

    items.push({
      idx: i,
      op,
      name,
      category: cat,
      desc: OP_DESCS[name] || "",
      spBefore,
      spAfter: sp,
      expr: exprNode.text,
      spanStart: exprNode.start,
      spanEnd: exprNode.end,
      emitted,
      stackExprs: stack.map((n) => n.text),
    });

    if (op === 30) break;
  }

  return {
    items,
    dtcStream,
    finalExpr: items.length > 0 ? items[items.length - 1].expr : "0",
  };
}

/* ============================================================================
 * Authentic 4bpp SNES HUD Font Parser & 256x224 Mode 3 Screen Composer
 * ============================================================================ */

/** Decode SNES 4bpp hud_font.bin (208 tiles × 32 B = 6,656 B) into 8x8 index grids. */
export function parseHudFont(arrayBuffer) {
  const bytes = new Uint8Array(arrayBuffer);
  const numTiles = (bytes.length / 32) | 0;
  const tiles = new Array(numTiles);
  for (let t = 0; t < numTiles; t++) {
    const base = t * 32;
    const px = new Uint8Array(64);
    for (let y = 0; y < 8; y++) {
      const p0 = bytes[base + y * 2];
      const p1 = bytes[base + y * 2 + 1];
      const p2 = bytes[base + 16 + y * 2];
      const p3 = bytes[base + 16 + y * 2 + 1];
      const rowOff = y * 8;
      for (let x = 0; x < 8; x++) {
        const bit = 7 - x;
        px[rowOff + x] =
          ((p0 >> bit) & 1) |
          (((p1 >> bit) & 1) << 1) |
          (((p2 >> bit) & 1) << 2) |
          (((p3 >> bit) & 1) << 3);
      }
    }
    tiles[t] = px;
  }
  return tiles;
}

/** Blit 80x64 VM framebuffer scaled 2x2 into 160x128 RGBA32 buffer. */
export function blitVmRaw160(fb80, paletteRgba, rgba160) {
  let src = 0;
  for (let y = 0; y < VM_H; y++) {
    const r0 = (y * 2) * 160;
    const r1 = r0 + 160;
    for (let x = 0; x < VM_W; x++) {
      const c = paletteRgba[fb80[src++]];
      const dx = x * 2;
      rgba160[r0 + dx] = c;
      rgba160[r0 + dx + 1] = c;
      rgba160[r1 + dx] = c;
      rgba160[r1 + dx + 1] = c;
    }
  }
}

/** Blit 80x64 VM framebuffer directly into an 80x64 RGBA32 buffer. */
export function blitVm80(fb80, paletteRgba, rgba80) {
  for (let i = 0; i < VM_PIXELS; i++) {
    rgba80[i] = paletteRgba[fb80[i]];
  }
}

/**
 * Compose full authentic 256x224 SNES Mode 3 screen matching rom/src/main.asm:
 *   - Backdrop fill (palette[0])
 *   - BG1 8bpp 160x128 shader viewport (2x2 hardware PLOT) at (48, 32) [cols 6..25, rows 4..19]
 *   - BG2 4bpp HUD overlay using real hud_font.bin (208 tiles)
 */
export function composeDemosceneScreen(fb80, paletteRgba, hudState, hudTiles, rgba256) {
  const bg = paletteRgba[0];
  rgba256.fill(bg);

  // Blit BG1 160x128 (80x64 doubled 2x2) at (48, 32)
  if (fb80) {
    let src = 0;
    for (let y = 0; y < VM_H; y++) {
      const dst0 = (32 + y * 2) * 256 + 48;
      const dst1 = dst0 + 256;
      for (let x = 0; x < VM_W; x++) {
        const c = paletteRgba[fb80[src++]];
        const dx = x * 2;
        rgba256[dst0 + dx] = c;
        rgba256[dst0 + dx + 1] = c;
        rgba256[dst1 + dx] = c;
        rgba256[dst1 + dx + 1] = c;
      }
    }
  }

  if (!hudTiles || hudTiles.length < 208) return;

  const drawTile = (tileIdx, col, row) => {
    const tile = hudTiles[tileIdx];
    if (!tile) return;
    const x0 = col * 8;
    const y0 = row * 8;
    for (let ty = 0; ty < 8; ty++) {
      const dstRow = (y0 + ty) * 256 + x0;
      const tRow = ty * 8;
      for (let tx = 0; tx < 8; tx++) {
        const c = tile[tRow + tx];
        if (c !== 0) rgba256[dstRow + tx] = paletteRgba[c];
      }
    }
  };

  // colorMode: 0 = white, 1 = gold, 2 = slate
  const drawStr = (str, col, row, colorMode = 0) => {
    const base = colorMode === 1 ? 64 : colorMode === 2 ? 128 : 0;
    for (let i = 0; i < str.length; i++) {
      const code = str.charCodeAt(i);
      if (code >= 32 && code <= 95 && col + i < 32) {
        drawTile(base + (code - 32), col + i, row);
      }
    }
  };

  // Row 0: "* SUPER FX2 // AI DEMOSCENE *"
  drawTile(207, 1, 0);
  drawStr(" SUPER FX2 // AI DEMOSCENE  ", 2, 0, 1);
  drawTile(207, 30, 0);

  // Row 1: "1.58B LLM -> LIVE BYTECODE VM"
  drawStr("1.58B LLM -> LIVE BYTECODE VM", 1, 1, 2);

  // Row 2: "VIBE:PLASMA   SD:0000   07 FPS" or "GEN.."
  const vibeName = (VIBE_NAMES[hudState.vibeId] || "PLASMA").padEnd(7, " ");
  const seedStr = String((hudState.seed ?? 0) % 10000).padStart(4, "0");
  drawStr("VIBE:", 1, 2, 2);
  drawStr(vibeName, 6, 2, 1);
  drawStr("SD:", 14, 2, 2);
  drawStr(seedStr, 17, 2, 0);
  if (hudState.generating) {
    drawStr("GEN..", 23, 2, 1);
  } else {
    const fpsStr = String(Math.max(0, Math.min(99, Math.round(hudState.fps ?? 7)))).padStart(2, "0");
    drawStr(fpsStr, 24, 2, 0);
    drawStr("FPS", 27, 2, 1);
  }

  // Viewport chrome frame (rows 3 & 20, cols 5..26; rails rows 4..19)
  drawTile(196, 5, 3);
  for (let c = 6; c <= 25; c++) drawTile(192, c, 3);
  drawTile(197, 26, 3);

  drawTile(198, 5, 20);
  for (let c = 6; c <= 25; c++) drawTile(193, c, 20);
  drawTile(199, 26, 20);

  for (let r = 4; r <= 19; r++) {
    drawTile(194, 5, r);
    drawTile(195, 26, r);
  }

  // Side hardware badges (exact main.asm positions)
  drawStr("GSU2", 1, 6, 1);
  drawStr("21MH", 1, 9, 2);
  drawStr("1.58", 1, 12, 2);
  drawStr("8064", 1, 15, 2);

  drawStr("MGRU", 27, 6, 1);
  drawStr("32OP", 27, 9, 2);
  drawStr("256C", 27, 12, 2);
  drawStr("1993", 27, 15, 2);

  // Rows 21..23: Live disassembled bytecode listing ("ASM> ...")
  if (hudState.showAsm !== false) {
    drawStr("ASM>", 1, 21, 1);
    let curRow = 0;
    let curCol = 6;
    const prog = hudState.prog || [];
    for (let i = 0; i < prog.length; i++) {
      const op = prog[i] & 31;
      const mnem = OP_NAMES[op] || "?";
      if (curCol + mnem.length > 31) {
        curRow++;
        if (curRow >= 3) break;
        curCol = 1;
      }
      const isGold = op < 8 || op === 30;
      drawStr(mnem, curCol, 21 + curRow, isGold ? 1 : 0);
      curCol += mnem.length + 1;
    }
    if (hudState.generating && curRow < 3 && curCol <= 30) {
      drawTile(203, curCol, 21 + curRow);
    }
  }

  // Row 24: "LLM:2.21S  OP:19  T:0022 [RUN]"
  const llmSec = Math.min(9.99, Math.max(0, hudState.llmSec ?? 2.21));
  const llmStr = llmSec.toFixed(2);
  const opStr = String(Math.min(99, (hudState.prog || []).length)).padStart(2, "0");
  const tStr = String(Math.abs(hudState.time ?? 0) % 10000).padStart(4, "0");

  drawStr("LLM:", 1, 24, 2);
  drawStr(llmStr, 5, 24, 0);
  drawStr("S", 9, 24, 1);
  drawStr("OP:", 12, 24, 2);
  drawStr(opStr, 15, 24, 0);
  drawStr("T:", 18, 24, 2);
  drawStr(tStr, 20, 24, 0);

  if (hudState.generating) {
    drawStr("[AI!]", 26, 24, 1);
  } else if (hudState.paused) {
    drawStr("[PAU]", 26, 24, 2);
  } else {
    drawStr("[RUN]", 26, 24, 1);
  }

  // Row 25: Controls bar
  drawStr("A:GEN L/R:VIBE <>:SD X:ASM ST", 1, 25, 2);
}
