/**
 * Pure-integer JavaScript port of the SNES + SuperFX (GSU-2) AI 3D Mesh Coder.
 *
 * Loads ml/out/mesh3d_llm.bin directly and executes all three cartridge engines:
 *   - Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN code-gen LLM (52 opcodes, 6 prompts)
 *   - Engine B: 52-opcode OpenSCAD-style 3D CSG compiler (up to 160 verts & 160 tris)
 *   - Engine C: Division-free Star-Fox 3D polygon renderer on 160x128 Mode 3
 *               (FMULT camera matrix, object-space Lambertian flat shading,
 *               256-bucket painter sort, biased Q10.6 scanline fill & wireframe)
 */

export const MAGIC = "M3D1";
export const VERSION = 1;

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const M_OUT = 52;
export const N_PROMPTS = 6;
export const VOCAB_SIZE = 58;
export const TOP_K = 8;
export const MIN_LEN = 16;
export const MAX_LEN = 48;

export const CANVAS_W = 160;
export const CANVAS_H = 128;
export const MAX_VM_STEPS = 256;
export const MAX_VERTS = 160;
export const MAX_TRIS = 160;
export const N_PRIMS = 7;

export const DEFAULT_YAW = 24;
export const DEFAULT_PITCH = 18;
export const DEFAULT_CAM_DIST = 20480; // 2.5 in Q3.13
export const MIN_CAM_DIST = 14336;
export const MAX_CAM_DIST = 28672;

// Camera-space directional key light (|L_cam| ~= 127)
export const LC_X = -56;
export const LC_Y = 80;
export const LC_Z = -81;

// Fixed binary section offsets (47,508 B = 0xB994)
export const OFF_SIGMOID = 0x0100;
export const OFF_TANH = 0x0200;
export const OFF_EXP = 0x0300;
export const OFF_SIN_LUT = 0x0400;
export const OFF_INV_Z_LUT = 0x0600;
export const OFF_INV_DY_LUT = 0x0800;
export const OFF_RY_COS = 0x0a00;
export const OFF_RY_SIN = 0x0a18;
export const OFF_PRIMS = 0x0a30;
export const OFF_BG_COLORS = 0x0d00;
export const OFF_MAT_PALS = 0x0d10;
export const OFF_EMB = 0x1200;
export const OFF_LAYERS = 0x27c0;
export const OFF_LM_HEAD = 0xb47e;
export const TOTAL_BYTES = 0xb994;

export const OP_NAMES = [
  // 0..6: 3D Primitives
  "BOX", "PYRAMID", "NOSE", "WING", "FIN", "OCTA", "PRISM",
  // 7..12: Translate X
  "TX_P4", "TX_P12", "TX_P24", "TX_M4", "TX_M12", "TX_M24",
  // 13..18: Translate Y
  "TY_P4", "TY_P12", "TY_P24", "TY_M4", "TY_M12", "TY_M24",
  // 19..24: Translate Z
  "TZ_P4", "TZ_P12", "TZ_P24", "TZ_M4", "TZ_M12", "TZ_M24",
  // 25..33: Scale
  "SC_WIDE", "SC_NARROW", "SC_TALL", "SC_FLAT", "SC_LONG", "SC_SHORT",
  "SC_BIG", "SC_SMALL", "SC_RESET",
  // 34..35: Mirror X symmetry
  "MIRROR_ON", "MIRROR_OFF",
  // 36..38: Orbit-aware Y rotation
  "ROT_Y_45", "ROT_Y_60", "ROT_Y_90",
  // 39..41: Bounded 1-deep loops
  "REP_4", "REP_6", "END_REP",
  // 42..44: Stack & Home
  "PUSH", "POP", "HOME",
  // 45..50: 6 flat-shaded materials (CGRAM 32..127)
  "MAT_0", "MAT_1", "MAT_2", "MAT_3", "MAT_4", "MAT_5",
  // 51: Control
  "HALT",
];

// Compact mnemonics matching main.asm OpMnemTbl
export const OP_HUD_NAMES = [
  "BOX", "PYR", "NOSE", "WING", "FIN", "OCTA", "PRSM",
  "TX+4", "TX+12", "TX+24", "TX-4", "TX-12", "TX-24",
  "TY+4", "TY+12", "TY+24", "TY-4", "TY-12", "TY-24",
  "TZ+4", "TZ+12", "TZ+24", "TZ-4", "TZ-12", "TZ-24",
  "WIDE", "NARR", "TALL", "FLAT", "LONG", "SHRT",
  "BIG", "SMAL", "SCRS",
  "MIR+", "MIR-",
  "ROT45", "ROT60", "ROT90",
  "REP4", "REP6", "ENDR",
  "PUSH", "POP", "HOME",
  "MAT0", "MAT1", "MAT2", "MAT3", "MAT4", "MAT5",
  "HALT",
];

export const OP_ID = Object.fromEntries(OP_NAMES.map((name, i) => [name, i]));
export const HALT_ID = 51;

export const PRIM_NAMES = ["BOX", "PYRAMID", "NOSE", "WING", "FIN", "OCTA", "PRISM"];

export const PRIM_META = [
  { id: 0, name: "BOX", label: "Unit Cube", desc: "8 verts · 12 tris · hull, torso, blocks" },
  { id: 1, name: "PYRAMID", label: "Spire Pyramid", desc: "5 verts · 6 tris · roofs, canopies, peaks" },
  { id: 2, name: "NOSE", label: "Forward Nosecone", desc: "5 verts · 6 tris · fighter nose, thrusters" },
  { id: 3, name: "WING", label: "Swept Delta Wing", desc: "6 verts · 8 tris · Arwing wings, stabilizers" },
  { id: 4, name: "FIN", label: "Vertical Tail Fin", desc: "6 verts · 8 tris · rudders, ramps, crests" },
  { id: 5, name: "OCTA", label: "Octahedron", desc: "6 verts · 8 tris · crystals, beacons, joints" },
  { id: 6, name: "PRISM", label: "Hexagonal Prism", desc: "12 verts · 20 tris · fuselage, towers, stages" },
];

export const PROMPT_NAMES = [
  "STARFIGHTER",
  "MECH",
  "TOWER",
  "SATELLITE",
  "CRYSTAL",
  "ROCKET",
];

export const PROMPT_HUD_NAMES = [
  "STARFTR",
  " MECH  ",
  " TOWER ",
  "SATLITE",
  "CRYSTAL",
  " ROCKET",
];

export const PROMPT_META = [
  {
    id: 0,
    name: "STARFIGHTER",
    short: "Starfighter",
    sub: "Delta wings · nosecone",
    showcaseSeed: 1,
    matLabels: [
      "Titanium Hull",
      "Cobalt Wing",
      "Crimson Trim",
      "Canopy Glass",
      "Gunmetal Cannon",
      "Thruster Glow",
    ],
  },
  {
    id: 1,
    name: "MECH",
    short: "Mech",
    sub: "Biped armor · pauldrons",
    showcaseSeed: 1,
    matLabels: [
      "Ceramic Armor",
      "Command Cobalt",
      "Crimson Pauldron",
      "Steel Frame",
      "Emerald Visor",
      "Reactor Gold",
    ],
  },
  {
    id: 2,
    name: "TOWER",
    short: "Tower",
    sub: "Citadel spire · buttress",
    showcaseSeed: 2,
    matLabels: [
      "Sunlit Stone",
      "Slate Buttress",
      "Crimson Spire",
      "Gilded Crown",
      "Beacon Crystal",
      "Moss Plinth",
    ],
  },
  {
    id: 3,
    name: "SATELLITE",
    short: "Satellite",
    sub: "Solar arrays · dish bus",
    showcaseSeed: 1,
    matLabels: [
      "Kapton Gold",
      "Titanium Bus",
      "Solar Array",
      "Copper Dish",
      "Telemetry Cyan",
      "Beacon Red",
    ],
  },
  {
    id: 4,
    name: "CRYSTAL",
    short: "Crystal",
    sub: "Faceted shard cluster",
    showcaseSeed: 2,
    matLabels: [
      "Electric Quartz",
      "Amethyst Shard",
      "Magenta Core",
      "Glacier Ice",
      "Obsidian Base",
      "Energy Gold",
    ],
  },
  {
    id: 5,
    name: "ROCKET",
    short: "Rocket",
    sub: "Multi-stage · tail fins",
    showcaseSeed: 1,
    matLabels: [
      "Ceramic Hull",
      "Crimson Nose",
      "Brushed Steel",
      "Engine Bell",
      "Porthole Cyan",
      "Plasma Exhaust",
    ],
  },
];

const TX_DELTAS = [4, 12, 24, -4, -12, -24];
const TY_DELTAS = [4, 12, 24, -4, -12, -24];
const TZ_DELTAS = [4, 12, 24, -4, -12, -24];

// =============================================================================
// Integer Arithmetic Helpers (Exact GSU-2 Semantics)
// =============================================================================

export function toI16(x) {
  return (x << 16) >> 16;
}

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

export function clampPos(x) {
  return x < -96 ? -96 : x > 96 ? 96 : x;
}

export function fmult(a, b) {
  return Math.imul((a << 16) >> 16, (b << 16) >> 16) >> 16;
}

export function fmultRol(a, b) {
  return Math.imul((a << 16) >> 16, (b << 16) >> 16) >> 15;
}

export function bgr555ToRgb(c) {
  const r5 = c & 0x1f;
  const g5 = (c >> 5) & 0x1f;
  const b5 = (c >> 10) & 0x1f;
  return [(r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2)];
}

export function bgr555ToHex(c) {
  const [r, g, b] = bgr555ToRgb(c);
  return (
    "#" +
    r.toString(16).padStart(2, "0") +
    g.toString(16).padStart(2, "0") +
    b.toString(16).padStart(2, "0")
  );
}

export function opCategory(op) {
  if (op <= 6) return "prim";
  if (op <= 24) return "move";
  if (op <= 33) return "scale";
  if (op <= 44) return "ctrl";
  if (op <= 50) return "mat";
  return "halt";
}

// =============================================================================
// Binary Unpacker (mesh3d_llm.bin -> M3D1Model)
// =============================================================================

function unpackTernaryBlock(bytes, view, offset, rows, cols) {
  const stride = cols >> 2;
  const weights = new Int8Array(rows * cols);
  let pos = offset;
  let wi = 0;
  for (let r = 0; r < rows; r++) {
    for (let s = 0; s < stride; s++) {
      const b = bytes[pos++];
      for (let j = 0; j < 4; j++) {
        const code = (b >> (j * 2)) & 0x03;
        weights[wi++] = code === 1 ? 1 : code === 2 ? -1 : 0;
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

export function unpackModel(arrayBuffer) {
  const bytes = new Uint8Array(arrayBuffer);
  if (bytes.length !== TOTAL_BYTES) {
    throw new Error(`Unexpected binary size: got ${bytes.length}, expected ${TOTAL_BYTES}`);
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
  if (magic !== MAGIC || bytes[4] !== VERSION) {
    throw new Error(`Invalid model header: ${magic} v${bytes[4]}`);
  }

  const sigmoidLut = new Uint8Array(bytes.slice(OFF_SIGMOID, OFF_SIGMOID + 256));
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) tanhLut[i] = view.getInt8(OFF_TANH + i);
  const expLut = new Uint8Array(bytes.slice(OFF_EXP, OFF_EXP + 256));

  const sinLut = new Int16Array(256);
  const invZLut = new Int16Array(256);
  const invDyLut = new Int16Array(256);
  for (let i = 0; i < 256; i++) {
    sinLut[i] = view.getInt16(OFF_SIN_LUT + i * 2, true);
    invZLut[i] = view.getInt16(OFF_INV_Z_LUT + i * 2, true);
    invDyLut[i] = view.getInt16(OFF_INV_DY_LUT + i * 2, true);
  }

  const ryCos = new Int8Array(24);
  const rySin = new Int8Array(24);
  for (let i = 0; i < 24; i++) {
    ryCos[i] = view.getInt8(OFF_RY_COS + i);
    rySin[i] = view.getInt8(OFF_RY_SIN + i);
  }

  // Unpack 7 table-driven primitive templates directly from binary
  const primitives = [];
  for (let p = 0; p < N_PRIMS; p++) {
    let ptr = view.getUint16(OFF_PRIMS + p * 2, true);
    const nv = bytes[ptr++];
    const nt = bytes[ptr++];
    const verts = new Int8Array(nv * 3);
    for (let k = 0; k < nv * 3; k++) {
      verts[k] = view.getInt8(ptr++);
    }
    const tris = [];
    for (let j = 0; j < nt; j++) {
      const i0 = bytes[ptr++];
      const i1 = bytes[ptr++];
      const i2 = bytes[ptr++];
      const tnx = view.getInt8(ptr++);
      const tny = view.getInt8(ptr++);
      const tnz = view.getInt8(ptr++);
      tris.push([i0, i1, i2, tnx, tny, tnz]);
    }
    primitives.push({
      id: p,
      name: PRIM_NAMES[p],
      nv,
      nt,
      verts,
      tris,
    });
  }

  // Unpack 6 backdrop colors + 6 x 96-entry Lambertian material ramps
  const bgColors = new Uint16Array(N_PROMPTS);
  for (let p = 0; p < N_PROMPTS; p++) {
    bgColors[p] = view.getUint16(OFF_BG_COLORS + p * 2, true);
  }
  const palettes = [];
  const rgbLuts = [];
  for (let p = 0; p < N_PROMPTS; p++) {
    const pal = new Uint16Array(96);
    const base = OFF_MAT_PALS + p * 192;
    for (let i = 0; i < 96; i++) {
      pal[i] = view.getUint16(base + i * 2, true);
    }
    palettes.push(pal);

    // Precompute 256-entry RGBA lookup table for fast canvas blit
    const rgba = new Uint32Array(256);
    const [br, bg, bb] = bgr555ToRgb(bgColors[p]);
    rgba[0] = (255 << 24) | (bb << 16) | (bg << 8) | br;
    for (let i = 0; i < 96; i++) {
      const [r, g, b] = bgr555ToRgb(pal[i]);
      rgba[32 + i] = (255 << 24) | (b << 16) | (g << 8) | r;
    }
    rgbLuts.push(rgba);
  }

  // Unpack 58 x 96 int8 embeddings
  const emb = [];
  for (let v = 0; v < VOCAB_SIZE; v++) {
    const row = new Int8Array(D_MODEL);
    const base = OFF_EMB + v * D_MODEL;
    for (let k = 0; k < D_MODEL; k++) {
      row[k] = view.getInt8(base + k);
    }
    emb.push(row);
  }

  // Unpack 3 MinGRU + ReLU FFN layers
  const layers = [];
  let pos = OFF_LAYERS;
  for (let l = 0; l < N_LAYERS; l++) {
    let res;
    res = unpackTernaryBlock(bytes, view, pos, D_MODEL, D_MODEL);
    const wZ = res.block;
    pos = res.nextOffset;
    res = unpackTernaryBlock(bytes, view, pos, D_MODEL, D_MODEL);
    const wH = res.block;
    pos = res.nextOffset;
    res = unpackTernaryBlock(bytes, view, pos, D_MODEL, D_MODEL);
    const wO = res.block;
    pos = res.nextOffset;
    res = unpackTernaryBlock(bytes, view, pos, D_FF, D_MODEL);
    const wUp = res.block;
    pos = res.nextOffset;
    res = unpackTernaryBlock(bytes, view, pos, D_MODEL, D_FF);
    const wDn = res.block;
    pos = res.nextOffset;
    layers.push({ wZ, wH, wO, wUp, wDn });
  }

  const lmRes = unpackTernaryBlock(bytes, view, OFF_LM_HEAD, M_OUT, D_MODEL);
  const lmHead = lmRes.block;

  return {
    sigmoidLut,
    tanhLut,
    expLut,
    sinLut,
    invZLut,
    invDyLut,
    ryCos,
    rySin,
    primitives,
    bgColors,
    palettes,
    rgbLuts,
    emb,
    layers,
    lmHead,
  };
}

// =============================================================================
// Engine A: Pure-Integer 1.58-Bit MinGRU Code-Gen LLM
// =============================================================================

function scaledDotBlock(block, vec, outBuf) {
  const { rows, cols, weights, bias, multQ15 } = block;
  let wi = 0;
  for (let r = 0; r < rows; r++) {
    let acc = 0;
    for (let k = 0; k < cols; k++) {
      const w = weights[wi++];
      if (w === 1) acc += vec[k];
      else if (w === -1) acc -= vec[k];
    }
    const val = Math.imul(acc, multQ15) >> 15;
    outBuf[r] = clampI8(val + bias[r]);
  }
}

export function initRng(promptId, seedU16) {
  const s = seedU16 & 0xffff;
  const rng = (s ^ (Math.imul(promptId + 1, 0x9e37) & 0xffff)) & 0xffff;
  return rng === 0 ? 0xace1 : rng;
}

export function lfsrNext(rng) {
  const lsb = rng & 1;
  let next = rng >>> 1;
  if (lsb) next ^= 0xb400;
  return next & 0xffff;
}

export function stepToken(model, tok, h, scratch) {
  const x = scratch ? scratch.x : new Int8Array(D_MODEL);
  const zPre = scratch ? scratch.zPre : new Int8Array(D_MODEL);
  const hPre = scratch ? scratch.hPre : new Int8Array(D_MODEL);
  const tmp = scratch ? scratch.tmp : new Int8Array(D_MODEL);
  const logits = scratch ? scratch.logits : new Int8Array(M_OUT);

  x.set(model.emb[tok]);
  const sig = model.sigmoidLut;
  const tan = model.tanhLut;

  for (let l = 0; l < N_LAYERS; l++) {
    const lyr = model.layers[l];
    scaledDotBlock(lyr.wZ, x, zPre);
    scaledDotBlock(lyr.wH, x, hPre);
    const hl = h[l];
    for (let i = 0; i < D_MODEL; i++) {
      const zU8 = sig[zPre[i] + 128];
      const htI8 = tan[hPre[i] + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }
    scaledDotBlock(lyr.wO, hl, tmp);
    for (let j = 0; j < D_MODEL; j++) {
      x[j] = clampI8(x[j] + tmp[j]);
    }
    scaledDotBlock(lyr.wUp, x, tmp);
    for (let m = 0; m < D_FF; m++) {
      if (tmp[m] < 0) tmp[m] = 0;
    }
    scaledDotBlock(lyr.wDn, tmp, zPre);
    for (let j = 0; j < D_MODEL; j++) {
      x[j] = clampI8(x[j] + zPre[j]);
    }
  }

  scaledDotBlock(model.lmHead, x, logits);
  return logits;
}

export function createLlmSession(model, promptId, seedU16) {
  return {
    model,
    promptId,
    seed: seedU16 & 0xffff,
    h: [new Int8Array(D_MODEL), new Int8Array(D_MODEL), new Int8Array(D_MODEL)],
    rng: initRng(promptId, seedU16),
    tok: M_OUT + promptId,
    step: 0,
    prog: [],
    done: false,
    lastTopK: [],
    scratch: {
      x: new Int8Array(D_MODEL),
      zPre: new Int8Array(D_MODEL),
      hPre: new Int8Array(D_MODEL),
      tmp: new Int8Array(D_MODEL),
      logits: new Int8Array(M_OUT),
    },
  };
}

export function stepLlmSession(session) {
  if (session.done) return null;

  if (session.step === MAX_LEN - 1) {
    session.prog.push(HALT_ID);
    session.step += 1;
    session.done = true;
    session.lastTopK = [{ id: HALT_ID, val: 127, weight: 31, prob: 1 }];
    return {
      tok: HALT_ID,
      done: true,
      logits: null,
      topK: session.lastTopK,
    };
  }

  const logits = stepToken(session.model, session.tok, session.h, session.scratch);
  const masked = new Int8Array(logits);
  if (session.step < MIN_LEN) {
    masked[HALT_ID] = -128;
  }

  // Top-8 selection (ascending v = 0..51, strict >, lower ID wins ties)
  const topIds = new Int16Array(TOP_K).fill(-1);
  const topVals = new Int16Array(TOP_K).fill(-129);
  for (let v = 0; v < M_OUT; v++) {
    const lv = masked[v];
    if (lv > topVals[TOP_K - 1]) {
      let pos = TOP_K - 1;
      while (pos > 0 && lv > topVals[pos - 1]) {
        topVals[pos] = topVals[pos - 1];
        topIds[pos] = topIds[pos - 1];
        pos--;
      }
      topVals[pos] = lv;
      topIds[pos] = v;
    }
  }

  const expLut = session.model.expLut;
  const w = new Int16Array(TOP_K);
  let sumW = 0;
  for (let i = 0; i < TOP_K; i++) {
    let diff = topVals[0] - topVals[i];
    if (diff > 255) diff = 255;
    const wi = expLut[diff];
    w[i] = wi;
    sumW += wi;
  }

  session.rng = lfsrNext(session.rng);
  const thresh = ((session.rng & 0xff) * sumW) >> 8;
  let cum = 0;
  let chosen = topIds[TOP_K - 1];
  for (let i = 0; i < TOP_K; i++) {
    cum += w[i];
    if (cum > thresh) {
      chosen = topIds[i];
      break;
    }
  }

  const topK = [];
  for (let i = 0; i < TOP_K; i++) {
    topK.push({
      id: topIds[i],
      val: topVals[i],
      weight: w[i],
      prob: sumW > 0 ? w[i] / sumW : 0,
      chosen: topIds[i] === chosen,
    });
  }
  session.lastTopK = topK;

  session.prog.push(chosen);
  session.step += 1;
  if (chosen === HALT_ID) {
    session.done = true;
  } else {
    session.tok = chosen;
  }

  return {
    tok: chosen,
    done: session.done,
    logits: masked,
    topK,
  };
}

export function generateProgram(model, promptId, seedU16) {
  const session = createLlmSession(model, promptId, seedU16);
  let step0Logits = null;
  while (!session.done) {
    const res = stepLlmSession(session);
    if (step0Logits === null && res && res.logits) {
      step0Logits = Array.from(res.logits);
    }
  }
  return {
    prog: session.prog,
    endRng: session.rng,
    step0Logits,
  };
}

// =============================================================================
// Engine B: 52-Opcode 3D Procedural Mesh Compiler (Bytecode -> Verts & Tris)
// =============================================================================

export function compileMesh(prog, model, options = {}) {
  const maxSteps =
    options.maxSteps !== undefined ? Math.min(options.maxSteps, MAX_VM_STEPS) : MAX_VM_STEPS;
  const recordTrace = Boolean(options.recordTrace);

  let px = 0;
  let py = 0;
  let pz = 0;
  let sx = 12;
  let sy = 12;
  let sz = 12;
  let rotY = 0;
  let mirrorX = 0;
  let matId = 0;

  const stack = [];
  let loopActive = 0;
  let loopStartPc = 0;
  let loopRem = 0;

  // Packed mesh buffers matching SRAM layout
  const vertX = new Int16Array(MAX_VERTS);
  const vertY = new Int16Array(MAX_VERTS);
  const vertZ = new Int16Array(MAX_VERTS);
  let nVerts = 0;

  const triV0 = new Uint8Array(MAX_TRIS);
  const triV1 = new Uint8Array(MAX_TRIS);
  const triV2 = new Uint8Array(MAX_TRIS);
  const triMat = new Uint8Array(MAX_TRIS);
  const triNx = new Int8Array(MAX_TRIS);
  const triNy = new Int8Array(MAX_TRIS);
  const triNz = new Int8Array(MAX_TRIS);
  let nTris = 0;

  let primsEmitted = 0;
  let primsSkipped = 0;

  const ryCos = model.ryCos;
  const rySin = model.rySin;
  const primitives = model.primitives;

  function emitCopy(primId, mirrored) {
    const prim = primitives[primId];
    const nv = prim.nv;
    const nt = prim.nt;
    if (nVerts + nv > MAX_VERTS || nTris + nt > MAX_TRIS) {
      primsSkipped++;
      return false;
    }
    const baseV = nVerts;
    const rc = ryCos[rotY];
    const rs = rySin[rotY];
    const pVerts = prim.verts;

    for (let k = 0; k < nv; k++) {
      const lx = pVerts[k * 3];
      const ly = pVerts[k * 3 + 1];
      const lz = pVerts[k * 3 + 2];
      const dx = clampI8((lx * sx) >> 4);
      const dy = clampI8((ly * sy) >> 4);
      const dz = clampI8((lz * sz) >> 4);
      const rx = (dx * rc + dz * rs) >> 6;
      const rz = (-dx * rs + dz * rc) >> 6;
      let wx = clampI8(px + rx);
      const wy = clampI8(py + dy);
      const wz = clampI8(pz + rz);
      if (mirrored) wx = -wx;
      vertX[nVerts] = wx << 7;
      vertY[nVerts] = wy << 7;
      vertZ[nVerts] = wz << 7;
      nVerts++;
    }

    const pTris = prim.tris;
    for (let j = 0; j < nt; j++) {
      const [i0, i1, i2, tnx, tny, tnz] = pTris[j];
      let nx = clampI8((tnx * rc + tnz * rs) >> 6);
      const ny = tny;
      const nz = clampI8((-tnx * rs + tnz * rc) >> 6);
      triV0[nTris] = baseV + i0;
      if (mirrored) {
        nx = -nx;
        triV1[nTris] = baseV + i2;
        triV2[nTris] = baseV + i1;
      } else {
        triV1[nTris] = baseV + i1;
        triV2[nTris] = baseV + i2;
      }
      triMat[nTris] = matId;
      triNx[nTris] = nx;
      triNy[nTris] = ny;
      triNz[nTris] = nz;
      nTris++;
    }
    primsEmitted++;
    return true;
  }

  const trace = recordTrace ? [] : null;
  let pc = 0;
  let vmSteps = 0;
  const progLen = prog.length;

  while (pc < progLen && vmSteps < maxSteps) {
    const curPc = pc;
    const op = prog[pc];
    vmSteps++;
    const prevTris = nTris;
    const prevVerts = nVerts;
    const inLoop = loopActive === 1;

    if (op <= 6) {
      emitCopy(op, 0);
      if (mirrorX) emitCopy(op, 1);
      pc++;
    } else if (op <= 12) {
      px = clampPos(px + TX_DELTAS[op - 7]);
      pc++;
    } else if (op <= 18) {
      py = clampPos(py + TY_DELTAS[op - 13]);
      pc++;
    } else if (op <= 24) {
      pz = clampPos(pz + TZ_DELTAS[op - 19]);
      pc++;
    } else if (op === 25) {
      sx = Math.min(48, sx + 8);
      pc++;
    } else if (op === 26) {
      sx = Math.max(2, sx >> 1);
      pc++;
    } else if (op === 27) {
      sy = Math.min(48, sy + 8);
      pc++;
    } else if (op === 28) {
      sy = Math.max(2, sy >> 1);
      pc++;
    } else if (op === 29) {
      sz = Math.min(48, sz + 8);
      pc++;
    } else if (op === 30) {
      sz = Math.max(2, sz >> 1);
      pc++;
    } else if (op === 31) {
      sx = Math.min(48, sx + 6);
      sy = Math.min(48, sy + 6);
      sz = Math.min(48, sz + 6);
      pc++;
    } else if (op === 32) {
      sx = Math.max(2, sx - 4);
      sy = Math.max(2, sy - 4);
      sz = Math.max(2, sz - 4);
      pc++;
    } else if (op === 33) {
      sx = 12;
      sy = 12;
      sz = 12;
      pc++;
    } else if (op === 34) {
      mirrorX = 1;
      pc++;
    } else if (op === 35) {
      mirrorX = 0;
      pc++;
    } else if (op === 36) {
      const npx = clampPos((px * 45 + pz * 45 + 32) >> 6);
      const npz = clampPos((-px * 45 + pz * 45 + 32) >> 6);
      px = npx;
      pz = npz;
      rotY = (rotY + 3) % 24;
      pc++;
    } else if (op === 37) {
      const npx = clampPos((px * 32 + pz * 55 + 32) >> 6);
      const npz = clampPos((-px * 55 + pz * 32 + 32) >> 6);
      px = npx;
      pz = npz;
      rotY = (rotY + 4) % 24;
      pc++;
    } else if (op === 38) {
      const oldPx = px;
      px = pz;
      pz = -oldPx;
      rotY = (rotY + 6) % 24;
      pc++;
    } else if (op === 39) {
      if (loopActive === 0) {
        loopActive = 1;
        loopStartPc = pc + 1;
        loopRem = 4;
      }
      pc++;
    } else if (op === 40) {
      if (loopActive === 0) {
        loopActive = 1;
        loopStartPc = pc + 1;
        loopRem = 6;
      }
      pc++;
    } else if (op === 41) {
      if (loopActive === 1) {
        loopRem--;
        if (loopRem > 0) {
          pc = loopStartPc;
        } else {
          loopActive = 0;
          pc++;
        }
      } else {
        pc++;
      }
    } else if (op === 42) {
      if (stack.length < 4) {
        stack.push({ px, py, pz, sx, sy, sz, rotY, mirrorX, matId });
      }
      pc++;
    } else if (op === 43) {
      if (stack.length > 0) {
        const s = stack.pop();
        px = s.px;
        py = s.py;
        pz = s.pz;
        sx = s.sx;
        sy = s.sy;
        sz = s.sz;
        rotY = s.rotY;
        mirrorX = s.mirrorX;
        matId = s.matId;
      }
      pc++;
    } else if (op === 44) {
      px = 0;
      py = 0;
      pz = 0;
      sx = 12;
      sy = 12;
      sz = 12;
      rotY = 0;
      mirrorX = 0;
      pc++;
    } else if (op >= 45 && op <= 50) {
      matId = op - 45;
      pc++;
    } else if (op === HALT_ID) {
      if (recordTrace) {
        trace.push({
          step: vmSteps,
          pc: curPc,
          op,
          px,
          py,
          pz,
          sx,
          sy,
          sz,
          rotY,
          mirrorX,
          matId,
          sp: stack.length,
          stackSnap: stack.map((s) => ({ ...s })),
          loopActive,
          loopRem,
          inLoop,
          nVerts,
          nTris,
          addedVerts: nVerts - prevVerts,
          addedTris: nTris - prevTris,
        });
      }
      break;
    } else {
      pc++;
    }

    if (recordTrace) {
      trace.push({
        step: vmSteps,
        pc: curPc,
        op,
        px,
        py,
        pz,
        sx,
        sy,
        sz,
        rotY,
        mirrorX,
        matId,
        sp: stack.length,
        stackSnap: stack.map((s) => ({ ...s })),
        loopActive,
        loopRem,
        inLoop,
        nVerts,
        nTris,
        addedVerts: nVerts - prevVerts,
        addedTris: nTris - prevTris,
      });
    }
  }

  return {
    vertX,
    vertY,
    vertZ,
    nVerts,
    triV0,
    triV1,
    triV2,
    triMat,
    triNx,
    triNy,
    triNz,
    nTris,
    vmSteps,
    primsEmitted,
    primsSkipped,
    state: {
      px,
      py,
      pz,
      sx,
      sy,
      sz,
      rotY,
      mirrorX,
      matId,
      sp: stack.length,
      stack: stack.map((s) => ({ ...s })),
      loopActive,
      loopRem,
    },
    trace,
  };
}

/**
 * Serialize compiled mesh buffers into the exact binary format hashed by ref_mesh3d.py.
 */
export function serializeMeshBytes(mesh) {
  const len = 4 + mesh.nVerts * 6 + mesh.nTris * 8;
  const buf = new ArrayBuffer(len);
  const view = new DataView(buf);
  view.setUint16(0, mesh.nVerts, true);
  view.setUint16(2, mesh.nTris, true);
  let off = 4;
  for (let v = 0; v < mesh.nVerts; v++) {
    view.setInt16(off, mesh.vertX[v], true);
    view.setInt16(off + 2, mesh.vertY[v], true);
    view.setInt16(off + 4, mesh.vertZ[v], true);
    off += 6;
  }
  for (let t = 0; t < mesh.nTris; t++) {
    view.setUint8(off, mesh.triV0[t]);
    view.setUint8(off + 1, mesh.triV1[t]);
    view.setUint8(off + 2, mesh.triV2[t]);
    view.setUint8(off + 3, mesh.triMat[t]);
    view.setInt8(off + 4, mesh.triNx[t]);
    view.setInt8(off + 5, mesh.triNy[t]);
    view.setInt8(off + 6, mesh.triNz[t]);
    view.setUint8(off + 7, 0);
    off += 8;
  }
  return new Uint8Array(buf);
}

// =============================================================================
// Engine C: Division-Free Star-Fox 3D Polygon Rasterizer (160x128 Mode 3)
// =============================================================================

function drawHline(fb, x0, x1, y, col) {
  if (y < 0 || y >= CANVAS_H || x1 < 0 || x0 >= CANVAS_W || x0 > x1) return 0;
  const xa = x0 < 0 ? 0 : x0;
  const xb = x1 >= CANVAS_W ? CANVAS_W - 1 : x1;
  const rowOff = y * CANVAS_W;
  for (let x = xa; x <= xb; x++) {
    fb[rowOff + x] = col;
  }
  return xb - xa + 1;
}

function drawLine(fb, x0, y0, x1, y1, col) {
  const dx = Math.abs(x1 - x0);
  const sx = x0 < x1 ? 1 : -1;
  const dy = -Math.abs(y1 - y0);
  const sy = y0 < y1 ? 1 : -1;
  let err = dx + dy;
  let x = x0;
  let y = y0;
  let drawn = 0;
  while (true) {
    if (x >= 0 && x < CANVAS_W && y >= 0 && y < CANVAS_H) {
      fb[y * CANVAS_W + x] = col;
      drawn++;
    }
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
  return drawn;
}

// Reusable render scratch buffers to avoid per-frame allocations
const _bucketHead = new Int16Array(256);
const _projX = new Int16Array(MAX_VERTS);
const _projY = new Int16Array(MAX_VERTS);
const _projZ = new Int16Array(MAX_VERTS);
const _triCol = new Uint8Array(MAX_TRIS);
const _triNext = new Int16Array(MAX_TRIS);

export function renderMesh(
  mesh,
  model,
  {
    yawIdx = DEFAULT_YAW,
    pitchIdx = DEFAULT_PITCH,
    camDist = DEFAULT_CAM_DIST,
    wireframe = false,
    outFb = null,
    returnDetails = false,
  } = {}
) {
  const fb = outFb || new Uint8Array(CANVAS_W * CANVAS_H);
  fb.fill(0);
  _bucketHead.fill(-1);

  const sinLut = model.sinLut;
  const invZLut = model.invZLut;
  const invDyLut = model.invDyLut;

  // 1. Camera Rotation Matrix R(yaw_idx, pitch_idx)
  const sy = sinLut[yawIdx & 255];
  const cy = sinLut[(yawIdx + 64) & 255];
  const sp = sinLut[pitchIdx & 255];
  const cp = sinLut[(pitchIdx + 64) & 255];

  const r00 = cy;
  const r02 = sy;
  const r10 = fmultRol(sp, sy);
  const r11 = cp;
  const r12 = fmultRol(-sp, cy);
  const r20 = fmultRol(-cp, sy);
  const r21 = sp;
  const r22 = fmultRol(cp, cy);

  // 2. Object-Space Key Light L_model = R^T @ L_cam
  const lx = clampI8(fmultRol(LC_X, r00) + fmultRol(LC_Y, r10) + fmultRol(LC_Z, r20));
  const ly = clampI8(fmultRol(LC_Y, r11) + fmultRol(LC_Z, r21));
  const lz = clampI8(fmultRol(LC_X, r02) + fmultRol(LC_Y, r12) + fmultRol(LC_Z, r22));

  // 3. Transform & Project all vertices
  const nVerts = mesh.nVerts;
  const vertX = mesh.vertX;
  const vertY = mesh.vertY;
  const vertZ = mesh.vertZ;

  for (let v = 0; v < nVerts; v++) {
    const x = vertX[v];
    const y = vertY[v];
    const z = vertZ[v];
    const vz = fmult(x, r20) + fmult(y, r21) + fmult(z, r22) + camDist;
    if (vz < 8192) {
      _projZ[v] = -1;
      continue;
    }
    const zIdx = (vz - 8192) >> 7;
    if (zIdx > 255) {
      _projZ[v] = -1;
      continue;
    }
    const invZ = invZLut[zIdx];
    const vx = fmult(x, r00) + fmult(z, r02);
    const vy = fmult(x, r10) + fmult(y, r11) + fmult(z, r12);
    _projX[v] = 80 + fmult(vx, invZ);
    _projY[v] = 64 - fmult(vy, invZ);
    _projZ[v] = zIdx;
  }

  // 4. Triangle cull, Lambertian shade & 256-bucket LIFO sort
  const nTris = mesh.nTris;
  const triV0 = mesh.triV0;
  const triV1 = mesh.triV1;
  const triV2 = mesh.triV2;
  const triMat = mesh.triMat;
  const triNx = mesh.triNx;
  const triNy = mesh.triNy;
  const triNz = mesh.triNz;

  let visibleTris = 0;
  let culledBackface = 0;

  for (let t = 0; t < nTris; t++) {
    const i0 = triV0[t];
    const i1 = triV1[t];
    const i2 = triV2[t];
    const z0 = _projZ[i0];
    const z1 = _projZ[i1];
    const z2 = _projZ[i2];
    if (z0 < 0 || z1 < 0 || z2 < 0) continue;

    const sx0 = _projX[i0];
    const sy0 = _projY[i0];
    const sx1 = _projX[i1];
    const sy1 = _projY[i1];
    const sx2 = _projX[i2];
    const sy2 = _projY[i2];

    // Guard bounds for overflow-free biased Q10.6 rasterizer
    if (
      sx0 < -40 || sx0 > 199 || sx1 < -40 || sx1 > 199 || sx2 < -40 || sx2 > 199 ||
      sy0 < -32 || sy0 > 160 || sy1 < -32 || sy1 > 160 || sy2 < -32 || sy2 > 160
    ) {
      continue;
    }

    // Viewport AABB cull
    if (
      (sx0 < 0 && sx1 < 0 && sx2 < 0) ||
      (sx0 >= CANVAS_W && sx1 >= CANVAS_W && sx2 >= CANVAS_W) ||
      (sy0 < 0 && sy1 < 0 && sy2 < 0) ||
      (sy0 >= CANVAS_H && sy1 >= CANVAS_H && sy2 >= CANVAS_H)
    ) {
      continue;
    }

    // Backface cull (exact 32-bit signed area; CCW front-facing has area2 < 0)
    const area2 = (sx1 - sx0) * (sy2 - sy0) - (sy1 - sy0) * (sx2 - sx0);
    if (area2 >= 0) {
      culledBackface++;
      continue;
    }

    // Lambertian flat shading -> shade in 0..15 -> CGRAM 32..127
    let dot = (triNx[t] * lx + triNy[t] * ly + triNz[t] * lz) >> 7;
    if (dot < -128) dot = -128;
    else if (dot > 127) dot = 127;
    const shade = (dot + 128) >> 4;
    _triCol[t] = 32 + (triMat[t] << 4) + shade;

    let triZ = (z0 + z1 + z2) >> 1;
    if (triZ > 255) triZ = 255;
    _triNext[t] = _bucketHead[triZ];
    _bucketHead[triZ] = t;
    visibleTris++;
  }

  // 5. Back-to-front painter traversal & division-free Q10.6 scanline fill
  let pixelsDrawn = 0;
  for (let b = 255; b >= 0; b--) {
    let t = _bucketHead[b];
    while (t !== -1) {
      const i0 = triV0[t];
      const i1 = triV1[t];
      const i2 = triV2[t];
      let x0 = _projX[i0];
      let y0 = _projY[i0];
      let x1 = _projX[i1];
      let y1 = _projY[i1];
      let x2 = _projX[i2];
      let y2 = _projY[i2];
      const col = _triCol[t];

      if (wireframe) {
        const wcol = 47; // 32 + 15 bright highlight
        pixelsDrawn += drawLine(fb, x0, y0, x1, y1, wcol);
        pixelsDrawn += drawLine(fb, x1, y1, x2, y2, wcol);
        pixelsDrawn += drawLine(fb, x2, y2, x0, y0, wcol);
        t = _triNext[t];
        continue;
      }

      // Exact 3-step sort by y ascending
      if (y0 > y1) {
        let tmp = x0; x0 = x1; x1 = tmp;
        tmp = y0; y0 = y1; y1 = tmp;
      }
      if (y1 > y2) {
        let tmp = x1; x1 = x2; x2 = tmp;
        tmp = y1; y1 = y2; y2 = tmp;
      }
      if (y0 > y1) {
        let tmp = x0; x0 = x1; x1 = tmp;
        tmp = y0; y0 = y1; y1 = tmp;
      }

      if (y0 < y2) {
        let xaQ6 = ((x0 + 48) << 6) + 32;
        const daQ6 = fmultRol((x2 - x0) << 7, invDyLut[y2 - y0]);

        if (y0 < y1) {
          let xbQ6 = ((x0 + 48) << 6) + 32;
          const dbQ6 = fmultRol((x1 - x0) << 7, invDyLut[y1 - y0]);
          for (let y = y0; y < y1; y++) {
            if (y >= 0 && y < CANVAS_H) {
              let lxPx = (xaQ6 >> 6) - 48;
              let rxPx = (xbQ6 >> 6) - 48;
              if (lxPx > rxPx) {
                const tmp = lxPx; lxPx = rxPx; rxPx = tmp;
              }
              pixelsDrawn += drawHline(fb, lxPx, rxPx, y, col);
            }
            xaQ6 = toI16(xaQ6 + daQ6);
            xbQ6 = toI16(xbQ6 + dbQ6);
          }
        }

        if (y1 < y2) {
          let xbQ6 = ((x1 + 48) << 6) + 32;
          const dbQ6 = fmultRol((x2 - x1) << 7, invDyLut[y2 - y1]);
          for (let y = y1; y < y2; y++) {
            if (y >= 0 && y < CANVAS_H) {
              let lxPx = (xaQ6 >> 6) - 48;
              let rxPx = (xbQ6 >> 6) - 48;
              if (lxPx > rxPx) {
                const tmp = lxPx; lxPx = rxPx; rxPx = tmp;
              }
              pixelsDrawn += drawHline(fb, lxPx, rxPx, y, col);
            }
            xaQ6 = toI16(xaQ6 + daQ6);
            xbQ6 = toI16(xbQ6 + dbQ6);
          }
        }
      }

      t = _triNext[t];
    }
  }

  const result = {
    fb,
    visibleTris,
    culledBackface,
    pixelsDrawn,
  };

  if (returnDetails) {
    result.lightModel = [lx, ly, lz];
    result.matrix = [r00, 0, r02, r10, r11, r12, r20, r21, r22];
    result.projX = _projX.slice(0, nVerts);
    result.projY = _projY.slice(0, nVerts);
    result.projZ = _projZ.slice(0, nVerts);
  }
  return result;
}

/**
 * Blit a 160x128 Mode 3 palette-index framebuffer into an RGBA ImageData buffer.
 */
export function blitFbToImageData(fb, model, promptId, imageData) {
  const rgbaLut = model.rgbLuts[promptId];
  const dst32 = new Uint32Array(
    imageData.data.buffer,
    imageData.data.byteOffset,
    CANVAS_W * CANVAS_H
  );
  for (let i = 0; i < CANVAS_W * CANVAS_H; i++) {
    dst32[i] = rgbaLut[fb[i]];
  }
}
