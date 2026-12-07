/**
 * SNES SuperFX AI Arcade — Pure-Integer JS Micro-Game Engine (Engine A + Engine B)
 *
 * Loads `ml/out/arcade_llm.bin` (48,080 B) directly and runs:
 *   - Engine A: 3-layer 1.58-bit MinGRU game-rule bytecode synthesizer (6 genres)
 *   - Engine B: 60 FPS Q8.8 fixed-point Mode 1 + OAM sprite micro-game runtime
 *   - Smart-Bot playtester & crisp 256×224 retro Mode 1 + 16×16 4bpp sprite renderer
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const M_OUT = 80;
export const N_GENRES = 6;
export const VOCAB_SIZE = 86;
export const TOP_K = 8;
export const MIN_LEN = 24;
export const MAX_LEN = 40;
export const MAX_ENT = 16;
export const MAX_PBUL = 8;
export const MAX_EBUL = 12;

export const TOTAL_BYTES = 0xbbd0; // 48,080 B
export const HALT_ID = 78;
export const NOP_ID = 79;

export const GENRE_NAMES = ["SHMUP", "DODGER", "CATCHER", "ARENA", "BREAKER", "RUNNER"];

export const GENRE_META = [
  { id: 0, name: "SHMUP", label: "Shmup", defaultSeed: 0, desc: "Wave shooter with enemy fire and shot-kill scoring" },
  { id: 1, name: "DODGER", label: "Dodger", defaultSeed: 0, desc: "High-speed hazard evasion with dash, shield & bonus gems" },
  { id: 2, name: "CATCHER", label: "Catcher", defaultSeed: 8, desc: "Horizontal gem catcher with miss penalties and hazards" },
  { id: 3, name: "ARENA", label: "Arena", defaultSeed: 49, desc: "4-way or orbit survival against edge-spawning chasers" },
  { id: 4, name: "BREAKER", label: "Breaker", defaultSeed: 49, desc: "Paddle & bouncing energy orb shattering grid bricks" },
  { id: 5, name: "RUNNER", label: "Runner", defaultSeed: 16, desc: "Side-scrolling jump runner leaping spikes and grabbing gems" },
];

export const OP_NAMES = [
  // 0..5 BG
  "BG_STARS", "BG_GRID", "BG_SUNSET", "BG_MATRIX", "BG_CAVE", "BG_OCEAN",
  // 6..11 PAL
  "PAL_NEON", "PAL_FIRE", "PAL_MINT", "PAL_GOLD", "PAL_CYBER", "PAL_ROYAL",
  // 12..15 GRAV
  "GRAV_NONE", "GRAV_LOW", "GRAV_MED", "GRAV_HIGH",
  // 16..17 BOUNDS
  "BOUNDS_CLAMP", "BOUNDS_WRAP",
  // 18..21 CTRL
  "CTRL_FREE4", "CTRL_HORIZ", "CTRL_JUMP", "CTRL_ORBIT",
  // 22..24 SPD
  "SPD_SLOW", "SPD_MED", "SPD_FAST",
  // 25..30 ACT
  "ACT_SHOOT_UP", "ACT_SHOOT_RIGHT", "ACT_SHOOT_AIM", "ACT_DASH", "ACT_SHIELD", "ACT_NONE",
  // 31..34 PLAYER
  "PLAYER_SHIP", "PLAYER_BOT", "PLAYER_PADDLE", "PLAYER_RUNNER",
  // 35..36 ENT selector
  "ENT_A", "ENT_B",
  // 37..43 SPR
  "SPR_ALIEN", "SPR_METEOR", "SPR_ORB", "SPR_DRONE", "SPR_GEM", "SPR_BLOCK", "SPR_SPIKE",
  // 44..48 SPAWN
  "SPAWN_TOP", "SPAWN_RIGHT", "SPAWN_EDGE", "SPAWN_GRID", "SPAWN_RAIN",
  // 49..51 RATE
  "RATE_SLOW", "RATE_MED", "RATE_FAST",
  // 52..58 AI
  "AI_FALL", "AI_SINE", "AI_CHASE", "AI_BOUNCE", "AI_SWOOP", "AI_SCROLL_L", "AI_STATIC",
  // 59..63 FIRE
  "FIRE_NONE", "FIRE_DOWN", "FIRE_AIM", "FIRE_RING", "FIRE_SPREAD",
  // 64..77 RULES, GOAL, HP
  "ON_SHOT_KILL", "ON_SHOT_BOUNCE",
  "ON_TOUCH_SCORE", "ON_TOUCH_HURT", "ON_TOUCH_BOUNCE",
  "ON_MISS_HURT",
  "GOAL_SCORE_10", "GOAL_SCORE_20", "GOAL_SURVIVE_15S", "GOAL_CLEAR_ALL",
  "HP_1", "HP_3", "HP_5",
  "ON_MISS_SCORE",
  // 78..79 CONTROL
  "HALT", "NOP",
];

export const BG_LABELS = ["Stars", "Grid", "Sunset", "Matrix", "Cave", "Ocean"];
export const PAL_LABELS = ["Neon", "Fire", "Mint", "Gold", "Cyber", "Royal"];
export const CTRL_LABELS = ["Free 4-Way", "Horizontal", "Jump Runner", "Orbit"];
export const SPD_LABELS = ["Slow", "Medium", "Fast"];
export const ACT_LABELS = ["Shoot Up", "Shoot Right", "Auto-Aim", "Dash", "Energy Shield", "Passive"];
export const GOAL_LABELS = ["Score 10", "Score 20", "Survive 15s", "Clear All"];
export const PLAYER_SPR_NAMES = ["PLAYER_SHIP", "PLAYER_BOT", "PLAYER_PADDLE", "PLAYER_RUNNER"];
export const ENT_SPR_NAMES = ["SPR_ALIEN", "SPR_METEOR", "SPR_ORB", "SPR_DRONE", "SPR_GEM", "SPR_BLOCK", "SPR_SPIKE"];

// Arena Q8.8 bounds
export const X_MIN = 8 << 8;
export const X_MAX = 232 << 8;
export const Y_MIN = 24 << 8;
export const Y_MAX = 192 << 8;

// SNES Joypad bitmask ($4218)
export const BTN_R = 0x0010;
export const BTN_L = 0x0020;
export const BTN_X = 0x0040;
export const BTN_A = 0x0080;
export const BTN_RIGHT = 0x0100;
export const BTN_LEFT = 0x0200;
export const BTN_DOWN = 0x0400;
export const BTN_UP = 0x0800;
export const BTN_START = 0x1000;
export const BTN_SELECT = 0x2000;
export const BTN_Y = 0x4000;
export const BTN_B = 0x8000;

const PLAYER_SPD = [0x0180, 0x0240, 0x0320];
const GRAV_ACC = [0x0000, 0x0028, 0x0048, 0x0070];
const JUMP_VEL = [-0x0520, -0x0420, -0x0520, -0x0640];
const RATE_INT = [68, 44, 28];

// ---------------------------------------------------------------------------
// Integer Helpers & CRC-16 (for automated verification harness)
// ---------------------------------------------------------------------------

export function toU16(x) {
  return x & 0xffff;
}

export function toI16(x) {
  const u = x & 0xffff;
  return u >= 0x8000 ? u - 0x10000 : u;
}

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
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

export function bgr555ToRgb(c) {
  const r5 = c & 0x1f;
  const g5 = (c >> 5) & 0x1f;
  const b5 = (c >> 10) & 0x1f;
  return [(r5 << 3) | (r5 >> 2), (g5 << 3) | (g5 >> 2), (b5 << 3) | (b5 >> 2)];
}

export function bgr555ToHex(c) {
  const [r, g, b] = bgr555ToRgb(c);
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${b.toString(16).padStart(2, "0")}`;
}

export function opCategory(op) {
  if (op <= 5) return "bg";
  if (op <= 11) return "palette";
  if (op <= 21) return "move";
  if (op <= 24) return "speed";
  if (op <= 30) return "move";
  if (op <= 34) return "move";
  if (op === 35 || op === 36) return "entity";
  if (op <= 63) return "hazard";
  if (op <= 69 || op === 77) return "scoring";
  if (op <= 76) return "goal";
  return "ctrl";
}

export function opRoleLabel(op) {
  if (op <= 5) return "ARENA";
  if (op <= 11) return "PALETTE";
  if (op <= 21 || (op >= 25 && op <= 34)) return "MOVE";
  if (op <= 24) return "SPEED";
  if (op === 35 || op === 36) return "ENTITY";
  if (op <= 63) return "HAZARD";
  if (op <= 69 || op === 77) return "SCORING";
  if (op <= 76) return "GOAL";
  return "END";
}

// ---------------------------------------------------------------------------
// Binary Unpacker (`arcade_llm.bin`, 48,080 B)
// ---------------------------------------------------------------------------

function unpackTernaryBlock(bytes, dv, offset, rows, cols) {
  const rowBytes = cols >> 2;
  const weights = new Int8Array(rows * cols);
  let p = offset;
  let wi = 0;
  for (let r = 0; r < rows; r++) {
    for (let c = 0; c < rowBytes; c++) {
      const b = bytes[p++];
      for (let j = 0; j < 4; j++) {
        const code = (b >> (j * 2)) & 0x3;
        weights[wi++] = code === 1 ? 1 : code === 2 ? -1 : 0;
      }
    }
  }
  const bias = new Int8Array(rows);
  for (let r = 0; r < rows; r++) {
    bias[r] = dv.getInt8(p++);
  }
  const multQ15 = dv.getUint16(p, true);
  p += 2;
  return {
    block: { rows, cols, weights, bias, multQ15 },
    nextOffset: p,
  };
}

export function parseArcadeBinary(buffer) {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  if (bytes.byteLength !== TOTAL_BYTES) {
    throw new Error(`Unexpected model size: ${bytes.byteLength} bytes`);
  }
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
  const version = bytes[4];
  if (magic !== "ARCD" || version !== 1) {
    throw new Error("Invalid arcade model header");
  }

  const offLuts = dv.getUint16(0x10, true);
  const offPalettes = dv.getUint16(0x12, true);
  const offEmb = dv.getUint16(0x14, true);
  const offLayers = dv.getUint16(0x16, true);
  const offLmHead = dv.getUint16(0x18, true);

  const sigmoidLut = new Uint8Array(bytes.slice(offLuts, offLuts + 256));
  const tanhLut = new Int8Array(256);
  const expLut = new Uint8Array(bytes.slice(offLuts + 0x200, offLuts + 0x300));
  const sinLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) {
    tanhLut[i] = dv.getInt8(offLuts + 0x100 + i);
    sinLut[i] = dv.getInt8(offLuts + 0x300 + i);
  }

  const palettes = [];
  let p = offPalettes;
  for (let g = 0; g < N_GENRES; g++) {
    const pal = new Uint16Array(32);
    for (let i = 0; i < 32; i++) {
      pal[i] = dv.getUint16(p, true);
      p += 2;
    }
    palettes.push(pal);
  }

  const emb = new Int8Array(VOCAB_SIZE * D_MODEL);
  for (let i = 0; i < VOCAB_SIZE * D_MODEL; i++) {
    emb[i] = dv.getInt8(offEmb + i);
  }

  const layers = [];
  p = offLayers;
  for (let l = 0; l < N_LAYERS; l++) {
    const rZ = unpackTernaryBlock(bytes, dv, p, D_MODEL, D_MODEL);
    p = rZ.nextOffset;
    const rH = unpackTernaryBlock(bytes, dv, p, D_MODEL, D_MODEL);
    p = rH.nextOffset;
    const rO = unpackTernaryBlock(bytes, dv, p, D_MODEL, D_MODEL);
    p = rO.nextOffset;
    const rUp = unpackTernaryBlock(bytes, dv, p, D_FF, D_MODEL);
    p = rUp.nextOffset;
    const rDn = unpackTernaryBlock(bytes, dv, p, D_MODEL, D_FF);
    p = rDn.nextOffset;
    layers.push({
      wZ: rZ.block,
      wH: rH.block,
      wO: rO.block,
      wUp: rUp.block,
      wDn: rDn.block,
    });
  }
  if (p !== offLmHead) {
    throw new Error(`Layer offset mismatch: ${p} !== ${offLmHead}`);
  }
  const rLm = unpackTernaryBlock(bytes, dv, p, M_OUT, D_MODEL);

  return {
    totalBytes: bytes.byteLength,
    sigmoidLut,
    tanhLut,
    expLut,
    sinLut,
    palettes,
    emb,
    layers,
    lmHead: rLm.block,
  };
}

// ---------------------------------------------------------------------------
// Engine A: 3-Layer 1.58-Bit MinGRU Game-Bytecode Synthesizer
// ---------------------------------------------------------------------------

function scaledDotRow(weights, rowOffset, cols, vec, multQ15, biasI8) {
  let acc = 0;
  for (let k = 0; k < cols; k++) {
    const w = weights[rowOffset + k];
    if (w === 1) acc += vec[k];
    else if (w === -1) acc -= vec[k];
  }
  // Arithmetic right shift >> 15 matches Python floor div & GSU-2 FMULT; ROL
  const val = (acc * multQ15) >> 15;
  return clampI8(val + biasI8);
}

export function stepToken(model, tok, h) {
  const x = new Int8Array(D_MODEL);
  const embOff = tok * D_MODEL;
  for (let k = 0; k < D_MODEL; k++) {
    x[k] = model.emb[embOff + k];
  }

  const sig = model.sigmoidLut;
  const tanh = model.tanhLut;
  const tmp = new Int8Array(D_FF);

  for (let l = 0; l < N_LAYERS; l++) {
    const lyr = model.layers[l];
    const hl = h[l];
    const wzW = lyr.wZ.weights;
    const wzB = lyr.wZ.bias;
    const wzM = lyr.wZ.multQ15;
    const whW = lyr.wH.weights;
    const whB = lyr.wH.bias;
    const whM = lyr.wH.multQ15;

    for (let i = 0; i < D_MODEL; i++) {
      const rOff = i * D_MODEL;
      const zPre = scaledDotRow(wzW, rOff, D_MODEL, x, wzM, wzB[i]);
      const hPre = scaledDotRow(whW, rOff, D_MODEL, x, whM, whB[i]);
      const zU8 = sig[zPre + 128];
      const htI8 = tanh[hPre + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }

    const woW = lyr.wO.weights;
    const woB = lyr.wO.bias;
    const woM = lyr.wO.multQ15;
    for (let j = 0; j < D_MODEL; j++) {
      const d = scaledDotRow(woW, j * D_MODEL, D_MODEL, hl, woM, woB[j]);
      x[j] = clampI8(x[j] + d);
    }

    const wuW = lyr.wUp.weights;
    const wuB = lyr.wUp.bias;
    const wuM = lyr.wUp.multQ15;
    for (let m = 0; m < D_FF; m++) {
      const v = scaledDotRow(wuW, m * D_MODEL, D_MODEL, x, wuM, wuB[m]);
      tmp[m] = v > 0 ? v : 0;
    }

    const wdW = lyr.wDn.weights;
    const wdB = lyr.wDn.bias;
    const wdM = lyr.wDn.multQ15;
    for (let j = 0; j < D_MODEL; j++) {
      const d = scaledDotRow(wdW, j * D_FF, D_FF, tmp, wdM, wdB[j]);
      x[j] = clampI8(x[j] + d);
    }
  }

  const lmW = model.lmHead.weights;
  const lmB = model.lmHead.bias;
  const lmM = model.lmHead.multQ15;
  const logits = new Int8Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) {
    logits[v] = scaledDotRow(lmW, v * D_MODEL, D_MODEL, x, lmM, lmB[v]);
  }
  return logits;
}

export function stateCrc16(h) {
  const raw = new Uint8Array(N_LAYERS * D_MODEL);
  let idx = 0;
  for (let l = 0; l < N_LAYERS; l++) {
    for (let i = 0; i < D_MODEL; i++) {
      raw[idx++] = h[l][i] & 0xff;
    }
  }
  return crc16Ccitt(raw);
}

export function createLlmSession(model, genreId, seedU16) {
  const g = genreId % N_GENRES;
  const s = seedU16 & 0xffff;
  let rng = (s ^ (((g + 1) * 0x9e37) & 0xffff)) & 0xffff;
  if (rng === 0) rng = 0xace1;
  return {
    model,
    genreId: g,
    seed: s,
    h: [new Int8Array(D_MODEL), new Int8Array(D_MODEL), new Int8Array(D_MODEL)],
    rng,
    tok: M_OUT + g,
    step: 0,
    prog: [],
    done: false,
    trace: [],
  };
}

export function stepLlmSession(sess, captureTrace = false) {
  if (sess.done) return null;

  const step = sess.step;
  if (step === MAX_LEN - 1) {
    sess.prog.push(HALT_ID);
    sess.step = MAX_LEN;
    sess.done = true;
    const rec = {
      step,
      forcedHalt: true,
      outTok: HALT_ID,
      rngAfter: sess.rng,
      top8Idx: [HALT_ID],
      top8Val: [127],
      weights: [31],
      sumW: 31,
      hSnap: captureTrace ? sess.h.map((a) => new Int8Array(a)) : null,
    };
    if (captureTrace) sess.trace.push(rec);
    return rec;
  }

  const inTok = sess.tok;
  const logits = stepToken(sess.model, inTok, sess.h);
  logits[NOP_ID] = -128;
  if (step < MIN_LEN) {
    logits[HALT_ID] = -128;
  }

  // Top-8 descending (strict >, lower token ID wins ties)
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
  const ws = new Uint8Array(TOP_K);
  let sumW = 0;
  for (let i = 0; i < TOP_K; i++) {
    const d = Math.min(255, maxL - topVal[i]);
    const w = sess.model.expLut[d];
    ws[i] = w;
    sumW += w;
  }

  const lsb = sess.rng & 1;
  sess.rng >>= 1;
  if (lsb) sess.rng ^= 0xb400;

  const thresh = ((sess.rng & 0xff) * sumW) >> 8;
  let acc = 0;
  let nextTok = topIdx[TOP_K - 1];
  for (let i = 0; i < TOP_K; i++) {
    acc += ws[i];
    if (acc > thresh) {
      nextTok = topIdx[i];
      break;
    }
  }

  sess.prog.push(nextTok);
  sess.step = step + 1;

  const rec = {
    step,
    inTok,
    outTok: nextTok,
    top8Idx: Array.from(topIdx),
    top8Val: Array.from(topVal),
    weights: Array.from(ws),
    sumW,
    thresh,
    rngAfter: sess.rng,
    stateCrc16: captureTrace ? stateCrc16(sess.h) : 0,
    hSnap: captureTrace ? sess.h.map((a) => new Int8Array(a)) : null,
  };
  if (captureTrace) sess.trace.push(rec);

  if (nextTok === HALT_ID) {
    sess.done = true;
  } else {
    sess.tok = nextTok;
  }
  return rec;
}

export function generateProgram(model, genreId, seedU16, captureTrace = false) {
  const sess = createLlmSession(model, genreId, seedU16);
  while (!sess.done) {
    stepLlmSession(sess, captureTrace);
  }
  return {
    prog: sess.prog,
    rngAfter: sess.rng,
    stateCrc16: stateCrc16(sess.h),
    hFinal: sess.h,
    trace: sess.trace,
  };
}

// ---------------------------------------------------------------------------
// Engine B: Bytecode Compiler & 60 FPS Deterministic Micro-Game Simulator
// ---------------------------------------------------------------------------

export function compileGame(prog) {
  const cfg = {
    bg: 0,
    pal: 0,
    grav: 0,
    bounds: 0,
    ctrl: 0,
    spd: 1,
    act: 0,
    playerSpr: 0,
    goal: 0,
    hpMax: 3,
    ent: [
      { enabled: 0, spr: 0, spawn: 0, rate: 1, ai: 0, fire: 0, onShot: 0, onTouch: 2, onMiss: 0 },
      { enabled: 0, spr: 4, spawn: 0, rate: 0, ai: 0, fire: 0, onShot: 0, onTouch: 1, onMiss: 0 },
    ],
  };

  let curCls = 0;
  for (let i = 0; i < prog.length; i++) {
    const op = prog[i];
    if (op === HALT_ID) break;
    if (op >= 0 && op <= 5) cfg.bg = op;
    else if (op <= 11) cfg.pal = op - 6;
    else if (op <= 15) cfg.grav = op - 12;
    else if (op <= 17) cfg.bounds = op - 16;
    else if (op <= 21) cfg.ctrl = op - 18;
    else if (op <= 24) cfg.spd = op - 22;
    else if (op <= 30) cfg.act = op - 25;
    else if (op <= 34) cfg.playerSpr = op - 31;
    else if (op === 35) {
      curCls = 0;
      cfg.ent[0].enabled = 1;
      cfg.ent[0].onShot = 0;
      cfg.ent[0].onTouch = 0;
      cfg.ent[0].onMiss = 0;
    } else if (op === 36) {
      curCls = 1;
      cfg.ent[1].enabled = 1;
      cfg.ent[1].onShot = 0;
      cfg.ent[1].onTouch = 0;
      cfg.ent[1].onMiss = 0;
    } else if (op <= 43) cfg.ent[curCls].spr = op - 37;
    else if (op <= 48) cfg.ent[curCls].spawn = op - 44;
    else if (op <= 51) cfg.ent[curCls].rate = op - 49;
    else if (op <= 58) cfg.ent[curCls].ai = op - 52;
    else if (op <= 63) cfg.ent[curCls].fire = op - 59;
    else if (op === 64) cfg.ent[curCls].onShot = 1;
    else if (op === 65) cfg.ent[curCls].onShot = 2;
    else if (op === 66) cfg.ent[curCls].onTouch = 1;
    else if (op === 67) cfg.ent[curCls].onTouch = 2;
    else if (op === 68) cfg.ent[curCls].onTouch = 3;
    else if (op === 69) cfg.ent[curCls].onMiss = 1;
    else if (op <= 73) cfg.goal = op - 70;
    else if (op <= 76) cfg.hpMax = [1, 3, 5][op - 74];
    else if (op === 77) cfg.ent[curCls].onMiss = 2;
  }

  if (cfg.ent[0].enabled === 0) cfg.ent[0].enabled = 1;
  return cfg;
}

function randX208(r) {
  let v = r & 0xff;
  if (v >= 208) v -= 208;
  return 16 + v;
}

function randY160(r) {
  let v = r & 0xff;
  if (v >= 160) v -= 160;
  return 32 + v;
}

export function octantVel(dx, dy, cardSpd, diagSpd, defVy) {
  const adx = dx < 0 ? -dx : dx;
  const ady = dy < 0 ? -dy : dy;
  if (adx === 0 && ady === 0) return [0, defVy];
  if (adx > (ady << 1)) return [dx >= 0 ? cardSpd : -cardSpd, 0];
  if (ady > (adx << 1)) return [0, dy >= 0 ? cardSpd : -cardSpd];
  return [dx >= 0 ? diagSpd : -diagSpd, dy >= 0 ? diagSpd : -diagSpd];
}

export function orbitPos(pAng, sinLut) {
  const sx = sinLut[pAng & 0xff];
  const cy = sinLut[(pAng + 64) & 0xff];
  const ox = (sx + (sx << 1)) >> 3;
  const oy = (cy + (cy << 1)) >> 3;
  return [(120 + ox) << 8, (108 - oy) << 8];
}

export class ArcadeSim {
  constructor(cfg, genreId, seedU16, sinLut) {
    this.cfg = cfg;
    this.genreId = genreId;
    this.seedU16 = seedU16 & 0xffff;
    this.sinLut = sinLut;
    this.ents = Array.from({ length: MAX_ENT }, () => ({
      active: 0, cls: 0, x: 0, y: 0, vx: 0, vy: 0, age: 0, fireCd: 0,
    }));
    this.pbuls = Array.from({ length: MAX_PBUL }, () => ({
      active: 0, x: 0, y: 0, vx: 0, vy: 0,
    }));
    this.ebuls = Array.from({ length: MAX_EBUL }, () => ({
      active: 0, x: 0, y: 0, vx: 0, vy: 0,
    }));
    // Cosmetic VFX particles (never touch gameRng!)
    this.particles = Array.from({ length: 16 }, () => ({
      ttl: 0, x: 0, y: 0, vy: -1, kind: 0,
    }));
    this.spawnTimer = [0xffff, 0xffff];
    this.ruleSeen = new Uint8Array(M_OUT);
    this.reset();
  }

  nextRng() {
    const lsb = this.gameRng & 1;
    this.gameRng >>= 1;
    if (lsb) this.gameRng ^= 0xb400;
    return this.gameRng;
  }

  _spawnVfx(px, py, kind) {
    for (let i = 0; i < this.particles.length; i++) {
      if (this.particles[i].ttl === 0) {
        this.particles[i].ttl = 12;
        this.particles[i].x = px;
        this.particles[i].y = py;
        this.particles[i].vy = -1;
        this.particles[i].kind = kind;
        return;
      }
    }
  }

  _recordRule(op) {
    this.lastRuleOp = op;
    this.ruleFlash = 20;
    if (op >= 0 && op < M_OUT) this.ruleSeen[op] = 1;
  }

  reset() {
    this.gameRng = ((this.seedU16 ^ (((this.genreId + 1) * 0x5a3d) & 0xffff)) ^ 0xa55a) & 0xffff;
    if (this.gameRng === 0) this.gameRng = 0xbeef;
    this.frame = 0;
    this.score = 0;
    this.hp = this.cfg.hpMax;
    this.status = 0; // 0=PLAYING, 1=WIN, 2=LOSE
    this.invuln = 0;
    this.actCd = 0;
    this.dashTimer = 0;
    this.shieldTimer = 0;
    this.prevPad = 0;
    this.lastRuleOp = 0xff;
    this.ruleFlash = 0;
    this.pVx = 0;
    this.pVy = 0;
    this.pAng = 0;
    this.onGround = 0;
    this.ruleSeen.fill(0);

    if (this.cfg.ctrl === 0) {
      this.pX = 120 << 8;
      this.pY = 148 << 8;
    } else if (this.cfg.ctrl === 1) {
      this.pX = 120 << 8;
      this.pY = 188 << 8;
    } else if (this.cfg.ctrl === 2) {
      this.pX = 40 << 8;
      this.pY = 192 << 8;
      this.onGround = 1;
    } else {
      this.pAng = 0;
      [this.pX, this.pY] = orbitPos(0, this.sinLut);
    }

    for (let i = 0; i < MAX_ENT; i++) {
      const e = this.ents[i];
      e.active = 0; e.cls = 0; e.x = 0; e.y = 0; e.vx = 0; e.vy = 0; e.age = 0; e.fireCd = 0;
    }
    for (let i = 0; i < MAX_PBUL; i++) {
      const b = this.pbuls[i];
      b.active = 0; b.x = 0; b.y = 0; b.vx = 0; b.vy = 0;
    }
    for (let i = 0; i < MAX_EBUL; i++) {
      const b = this.ebuls[i];
      b.active = 0; b.x = 0; b.y = 0; b.vx = 0; b.vy = 0;
    }
    for (let i = 0; i < this.particles.length; i++) {
      this.particles[i].ttl = 0;
    }

    for (let c = 0; c < 2; c++) {
      const ec = this.cfg.ent[c];
      if (ec.enabled === 0) {
        this.spawnTimer[c] = 0xffff;
      } else if (ec.spawn === 3) {
        for (let row = 0; row < 2; row++) {
          for (let col = 0; col < 6; col++) {
            const slot = this._allocEnt();
            if (slot >= 0) {
              const e = this.ents[slot];
              e.active = 1;
              e.cls = c;
              e.x = (28 + col * 36) << 8;
              e.y = (38 + row * 24) << 8;
              e.vx = 0;
              e.vy = 0;
              e.age = 0;
              e.fireCd = 40 + ((row * 6 + col) << 2);
            }
          }
        }
        this.spawnTimer[c] = 0xffff;
      } else {
        this.spawnTimer[c] = c === 0 ? 15 : 35;
      }
    }
  }

  _allocEnt() {
    for (let i = 0; i < MAX_ENT; i++) {
      if (this.ents[i].active === 0) return i;
    }
    return -1;
  }

  _spawnPbul(x, y, vx, vy) {
    for (let i = 0; i < MAX_PBUL; i++) {
      const b = this.pbuls[i];
      if (b.active === 0) {
        b.active = 1;
        b.x = x & 0xffff;
        b.y = y & 0xffff;
        b.vx = toI16(vx);
        b.vy = toI16(vy);
        return;
      }
    }
  }

  _spawnEbul(x, y, vx, vy) {
    for (let i = 0; i < MAX_EBUL; i++) {
      const b = this.ebuls[i];
      if (b.active === 0) {
        b.active = 1;
        b.x = x & 0xffff;
        b.y = y & 0xffff;
        b.vx = toI16(vx);
        b.vy = toI16(vy);
        return;
      }
    }
  }

  stepFrame(padIn) {
    const pad = padIn & 0xffff;
    if (this.status !== 0) {
      this.prevPad = pad;
      return;
    }

    // 1. Frame & Timers
    this.frame += 1;
    const pressed = pad & (~this.prevPad & 0xffff);
    this.prevPad = pad;
    if (this.invuln > 0) this.invuln -= 1;
    if (this.actCd > 0) this.actCd -= 1;
    if (this.dashTimer > 0) this.dashTimer -= 1;
    if (this.shieldTimer > 0) this.shieldTimer -= 1;
    if (this.ruleFlash > 0) this.ruleFlash -= 1;

    for (let i = 0; i < this.particles.length; i++) {
      if (this.particles[i].ttl > 0) {
        this.particles[i].ttl -= 1;
        this.particles[i].y += this.particles[i].vy;
      }
    }

    // 2. Player Movement & Bounds
    const cfg = this.cfg;
    let spd = PLAYER_SPD[cfg.spd];
    if (this.dashTimer > 0) spd <<= 1;

    if (cfg.ctrl === 0) {
      const dx = (pad & BTN_RIGHT ? spd : 0) - (pad & BTN_LEFT ? spd : 0);
      const dy = (pad & BTN_DOWN ? spd : 0) - (pad & BTN_UP ? spd : 0);
      this.pX = (this.pX + dx) & 0xffff;
      if (cfg.grav === 0) {
        this.pY = (this.pY + dy) & 0xffff;
      } else {
        let vy = this.pVy + GRAV_ACC[cfg.grav] + (dy >> 2);
        if (vy < -0x0400) vy = -0x0400;
        else if (vy > 0x0400) vy = 0x0400;
        this.pVy = vy;
        this.pY = (this.pY + this.pVy) & 0xffff;
      }
    } else if (cfg.ctrl === 1) {
      const dx = (pad & BTN_RIGHT ? spd : 0) - (pad & BTN_LEFT ? spd : 0);
      this.pX = (this.pX + dx) & 0xffff;
      this.pY = 188 << 8;
    } else if (cfg.ctrl === 2) {
      const hspd = spd >> 1;
      const dx = (pad & BTN_RIGHT ? hspd : 0) - (pad & BTN_LEFT ? hspd : 0);
      let nx = (this.pX + dx) & 0xffff;
      if (nx < (16 << 8)) nx = 16 << 8;
      else if (nx > (224 << 8)) nx = 224 << 8;
      this.pX = nx;
      const gAcc = cfg.grav > 0 ? GRAV_ACC[cfg.grav] : 0x0048;
      const jVel = JUMP_VEL[cfg.grav];
      if ((pressed & (BTN_UP | BTN_B | BTN_Y)) !== 0 && this.onGround === 1) {
        this.pVy = jVel;
        this.onGround = 0;
      }
      this.pVy = Math.min(0x0500, this.pVy + gAcc);
      this.pY = (this.pY + this.pVy) & 0xffff;
      if (this.pY >= Y_MAX) {
        this.pY = Y_MAX;
        this.pVy = 0;
        this.onGround = 1;
      } else if (this.pY < Y_MIN) {
        this.pY = Y_MIN;
        this.pVy = 0;
      }
    } else {
      let angStep = 2 + cfg.spd;
      if (this.dashTimer > 0) angStep <<= 1;
      if (pad & (BTN_RIGHT | BTN_DOWN)) this.pAng = (this.pAng + angStep) & 0xff;
      if (pad & (BTN_LEFT | BTN_UP)) this.pAng = (this.pAng - angStep) & 0xff;
      [this.pX, this.pY] = orbitPos(this.pAng, this.sinLut);
    }

    if (cfg.ctrl === 0 || cfg.ctrl === 1) {
      if (cfg.bounds === 0) {
        if (this.pX < X_MIN) this.pX = X_MIN;
        else if (this.pX > X_MAX) this.pX = X_MAX;
        if (this.pY < Y_MIN) this.pY = Y_MIN;
        else if (this.pY > Y_MAX) this.pY = Y_MAX;
        if (cfg.grav !== 0 && (this.pY === Y_MIN || this.pY === Y_MAX)) {
          this.pVy = 0;
        }
      } else {
        if (this.pX < X_MIN) this.pX = X_MAX;
        else if (this.pX > X_MAX) this.pX = X_MIN;
        if (this.pY < Y_MIN) this.pY = Y_MAX;
        else if (this.pY > Y_MAX) this.pY = Y_MIN;
      }
    }

    // 3. Player Action
    const actHeld = (pad & (BTN_B | BTN_Y)) !== 0;
    const actEdge = (pressed & (BTN_B | BTN_Y)) !== 0;
    if (this.actCd === 0) {
      if (cfg.act === 0 && actHeld) {
        this._spawnPbul(this.pX + 0x0400, this.pY - 0x0400, 0, -0x0480);
        this.actCd = 10;
      } else if (cfg.act === 1 && actHeld) {
        this._spawnPbul(this.pX + 0x0c00, this.pY + 0x0400, 0x0480, 0);
        this.actCd = 10;
      } else if (cfg.act === 2 && actHeld) {
        const px = this.pX >> 8;
        const py = this.pY >> 8;
        let bestD = 9999;
        let bestDx = 0;
        let bestDy = -1;
        let found = false;
        for (let i = 0; i < MAX_ENT; i++) {
          const e = this.ents[i];
          if (e.active) {
            const edx = (e.x >> 8) - px;
            const edy = (e.y >> 8) - py;
            const d = Math.abs(edx) + Math.abs(edy);
            if (d < bestD) {
              bestD = d;
              bestDx = edx;
              bestDy = edy;
              found = true;
            }
          }
        }
        const [vx, vy] = found
          ? octantVel(bestDx, bestDy, 0x0400, 0x02d0, -0x0400)
          : [0, -0x0400];
        this._spawnPbul(this.pX + 0x0400, this.pY + 0x0400, vx, vy);
        this.actCd = 11;
      } else if (cfg.act === 3 && actEdge) {
        this.dashTimer = 10;
        this.actCd = 32;
      } else if (cfg.act === 4 && actEdge) {
        this.shieldTimer = 24;
        this.actCd = 75;
      }
    }

    // 4. Entity Spawners (c = 0, then c = 1)
    for (let c = 0; c < 2; c++) {
      const ec = cfg.ent[c];
      if (ec.enabled === 0 || ec.spawn === 3) continue;
      this.spawnTimer[c] -= 1;
      if (this.spawnTimer[c] === 0) {
        this.spawnTimer[c] = RATE_INT[ec.rate];
        const cap = ec.ai === 3 && ec.onTouch === 3 ? (ec.rate === 2 ? 2 : 1) : 7;
        let cnt = 0;
        for (let i = 0; i < MAX_ENT; i++) {
          if (this.ents[i].active && this.ents[i].cls === c) cnt++;
        }
        if (cnt < cap) {
          const slot = this._allocEnt();
          if (slot >= 0) {
            const r = this.nextRng();
            const e = this.ents[slot];
            if (ec.ai === 3 && ec.onTouch === 3) {
              e.x = (96 + (r & 0x3f)) << 8;
              e.y = 92 << 8;
              e.vx = (r & 0x0100) === 0 ? 0x0180 : -0x0180;
              e.vy = 0x01c0;
            } else {
              if (ec.spawn === 0 || ec.spawn === 4) {
                e.x = randX208(r) << 8;
                e.y = 24 << 8;
              } else if (ec.spawn === 1) {
                e.x = 232 << 8;
                if (cfg.ctrl === 2 && ec.ai === 5) {
                  e.y = (r & 3) !== 0 ? 192 << 8 : 156 << 8;
                } else {
                  e.y = randY160(r) << 8;
                }
              } else {
                const side = (r >> 8) & 3;
                if (side === 0) {
                  e.x = randX208(r) << 8;
                  e.y = 24 << 8;
                } else if (side === 1) {
                  e.x = randX208(r) << 8;
                  e.y = 192 << 8;
                } else if (side === 2) {
                  e.x = 8 << 8;
                  e.y = randY160(r) << 8;
                } else {
                  e.x = 232 << 8;
                  e.y = randY160(r) << 8;
                }
              }

              if (ec.ai === 0) {
                e.vx = 0;
                e.vy = ec.spawn === 4 ? 0x01e0 : 0x0150;
              } else if (ec.ai === 1) {
                if (ec.spawn === 1) {
                  e.vx = -0x0150;
                  e.vy = 0;
                } else {
                  e.vx = 0;
                  e.vy = 0x0100;
                }
              } else if (ec.ai === 2) {
                e.vx = 0;
                e.vy = 0;
              } else if (ec.ai === 3) {
                e.vx = (r & 0x0100) === 0 ? 0x0180 : -0x0180;
                e.vy = (r & 0x0200) === 0 ? 0x0180 : -0x0180;
              } else if (ec.ai === 4) {
                e.vx = 0;
                e.vy = 0x0180;
              } else if (ec.ai === 5) {
                e.vx = -0x0240;
                e.vy = 0;
              } else {
                e.vx = 0;
                e.vy = 0;
              }
            }
            e.active = 1;
            e.cls = c;
            e.age = 0;
            e.fireCd = 40 + ((r >> 8) & 0x1f);
          }
        }
      }
    }

    // 5. Update Player Bullets
    for (let i = 0; i < MAX_PBUL; i++) {
      const b = this.pbuls[i];
      if (!b.active) continue;
      b.x = (b.x + b.vx) & 0xffff;
      b.y = (b.y + b.vy) & 0xffff;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      if (bx < 6 || bx > 242 || by < 20 || by > 204) b.active = 0;
    }

    // 6. Update Enemy Bullets
    for (let i = 0; i < MAX_EBUL; i++) {
      const b = this.ebuls[i];
      if (!b.active) continue;
      b.x = (b.x + b.vx) & 0xffff;
      b.y = (b.y + b.vy) & 0xffff;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      if (bx < 6 || bx > 242 || by < 20 || by > 204) b.active = 0;
    }

    // 7. Update Entities
    for (let i = 0; i < MAX_ENT; i++) {
      const e = this.ents[i];
      if (!e.active) continue;
      const ec = cfg.ent[e.cls];
      e.age = (e.age + 1) & 0xffff;

      if (ec.ai === 0) {
        e.y = (e.y + e.vy) & 0xffff;
      } else if (ec.ai === 1) {
        const wave = this.sinLut[(e.age << 2) & 0xff];
        if (ec.spawn === 1) {
          e.x = (e.x + e.vx) & 0xffff;
          let ny = (e.y + (wave << 1)) & 0xffff;
          if (ny < Y_MIN) ny = Y_MIN;
          else if (ny > Y_MAX) ny = Y_MAX;
          e.y = ny;
        } else {
          let nx = (e.x + (wave << 1)) & 0xffff;
          if (nx < X_MIN) nx = X_MIN;
          else if (nx > X_MAX) nx = X_MAX;
          e.x = nx;
          e.y = (e.y + e.vy) & 0xffff;
        }
      } else if (ec.ai === 2) {
        const [vx, vy] = octantVel(
          (this.pX >> 8) - (e.x >> 8),
          (this.pY >> 8) - (e.y >> 8),
          0x0110, 0x00c0, 0x0110,
        );
        e.vx = vx;
        e.vy = vy;
        e.x = (e.x + vx) & 0xffff;
        e.y = (e.y + vy) & 0xffff;
      } else if (ec.ai === 3) {
        e.x = (e.x + e.vx) & 0xffff;
        e.y = (e.y + e.vy) & 0xffff;
        if (e.x < X_MIN) {
          e.x = X_MIN;
          if (e.vx < 0) e.vx = -e.vx;
        } else if (e.x > X_MAX) {
          e.x = X_MAX;
          if (e.vx > 0) e.vx = -e.vx;
        }
        if (e.y < Y_MIN) {
          e.y = Y_MIN;
          if (e.vy < 0) e.vy = -e.vy;
        }
        if (ec.onTouch !== 3 && e.y > Y_MAX) {
          e.y = Y_MAX;
          if (e.vy > 0) e.vy = -e.vy;
        }
      } else if (ec.ai === 4) {
        if (e.age === 36) {
          e.vx = (this.pX >> 8) >= (e.x >> 8) ? 0x0200 : -0x0200;
          e.vy = 0x00c0;
        }
        e.x = (e.x + e.vx) & 0xffff;
        e.y = (e.y + e.vy) & 0xffff;
      } else if (ec.ai === 5) {
        e.x = (e.x + e.vx) & 0xffff;
      }

      // Off-screen / Miss check
      if (ec.ai !== 6) {
        const ex = e.x >> 8;
        const ey = e.y >> 8;
        if (ex < 6 || ex > 240 || ey < 18 || ey > 200) {
          e.active = 0;
          if (ec.onMiss === 1) {
            if (this.hp > 0) this.hp -= 1;
            this._recordRule(69);
          } else if (ec.onMiss === 2) {
            this.score += 1;
            this._recordRule(77);
          }
          continue;
        }
      }

      // Entity Firing
      if (ec.fire !== 0) {
        if (e.fireCd > 0) e.fireCd -= 1;
        if (e.fireCd === 0) {
          e.fireCd = ec.rate === 2 ? 54 : 72;
          const bx0 = (e.x + 0x0400) & 0xffff;
          const by0 = (e.y + 0x0400) & 0xffff;
          if (ec.fire === 1) {
            this._spawnEbul(bx0, by0, 0, 0x0240);
          } else if (ec.fire === 2) {
            const [vx, vy] = octantVel(
              (this.pX >> 8) - (e.x >> 8),
              (this.pY >> 8) - (e.y >> 8),
              0x0220, 0x0180, 0x0220,
            );
            this._spawnEbul(bx0, by0, vx, vy);
          } else if (ec.fire === 3) {
            if ((e.age & 1) === 0) {
              this._spawnEbul(bx0, by0, 0x0200, 0);
              this._spawnEbul(bx0, by0, -0x0200, 0);
              this._spawnEbul(bx0, by0, 0, 0x0200);
              this._spawnEbul(bx0, by0, 0, -0x0200);
            } else {
              this._spawnEbul(bx0, by0, 0x0170, 0x0170);
              this._spawnEbul(bx0, by0, -0x0170, 0x0170);
              this._spawnEbul(bx0, by0, 0x0170, -0x0170);
              this._spawnEbul(bx0, by0, -0x0170, -0x0170);
            }
          } else if (ec.fire === 4) {
            this._spawnEbul(bx0, by0, -0x0100, 0x0200);
            this._spawnEbul(bx0, by0, 0, 0x0240);
            this._spawnEbul(bx0, by0, 0x0100, 0x0200);
          }
        }
      }
    }

    // 8a. Player Bullets vs Entities
    for (let bi = 0; bi < MAX_PBUL; bi++) {
      const b = this.pbuls[bi];
      if (!b.active) continue;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      for (let ei = 0; ei < MAX_ENT; ei++) {
        const e = this.ents[ei];
        if (!e.active) continue;
        const ex = e.x >> 8;
        const ey = e.y >> 8;
        if (bx >= ex - 6 && bx <= ex + 14 && by >= ey - 6 && by <= ey + 14) {
          const ec = cfg.ent[e.cls];
          if (ec.onShot === 1) {
            b.active = 0;
            e.active = 0;
            this.score += 1;
            this._recordRule(64);
            this._spawnVfx(ex, ey, 0);
            break;
          } else if (ec.onShot === 2) {
            b.active = 0;
            e.vy = -0x0240;
            this.score += 1;
            this._recordRule(65);
            this._spawnVfx(ex, ey, 1);
            break;
          }
        }
      }
    }

    // 8b. AI_BOUNCE vs AI_STATIC
    for (let i = 0; i < MAX_ENT; i++) {
      const ei = this.ents[i];
      if (!ei.active || cfg.ent[ei.cls].ai !== 3) continue;
      const ex = ei.x >> 8;
      const ey = ei.y >> 8;
      for (let j = 0; j < MAX_ENT; j++) {
        if (j === i) continue;
        const ej = this.ents[j];
        if (!ej.active || cfg.ent[ej.cls].ai !== 6) continue;
        const jx = ej.x >> 8;
        const jy = ej.y >> 8;
        if (Math.abs(ex - jx) < 14 && Math.abs(ey - jy) < 14) {
          ej.active = 0;
          ei.vy = -ei.vy;
          this.score += 1;
          this._recordRule(68);
          this._spawnVfx(jx, jy, 0);
          break;
        }
      }
    }

    // 8c. Player vs Entities
    const px = this.pX >> 8;
    const py = this.pY >> 8;
    const hasStaticCls =
      (cfg.ent[0].enabled && cfg.ent[0].ai === 6) ||
      (cfg.ent[1].enabled && cfg.ent[1].ai === 6);
    for (let i = 0; i < MAX_ENT; i++) {
      const e = this.ents[i];
      if (!e.active) continue;
      const ex = e.x >> 8;
      const ey = e.y >> 8;
      if (Math.abs(px - ex) < 13 && Math.abs(py - ey) < 13) {
        const ec = cfg.ent[e.cls];
        if (ec.onTouch === 1) {
          e.active = 0;
          this.score += 1;
          this._recordRule(66);
          this._spawnVfx(ex, ey, 1);
        } else if (ec.onTouch === 3) {
          const av = e.vy < 0 ? -e.vy : e.vy;
          e.vy = -(av >= 0x0200 ? av : 0x0200);
          let nvx = (ex - px) << 4;
          if (nvx < -0x0280) nvx = -0x0280;
          else if (nvx > 0x0280) nvx = 0x0280;
          e.vx = nvx;
          e.y = Math.max(Y_MIN, this.pY - (14 << 8));
          this._recordRule(68);
          if (!hasStaticCls) this.score += 1;
        } else if (ec.onTouch === 2) {
          if (this.shieldTimer > 0) {
            e.active = 0;
            this.score += 1;
            this._recordRule(29);
            this._spawnVfx(ex, ey, 1);
          } else if (this.invuln === 0 && this.dashTimer === 0) {
            if (this.hp > 0) this.hp -= 1;
            this.invuln = 45;
            this._recordRule(67);
            this._spawnVfx(px, py, 2);
            if (ec.ai !== 6) e.active = 0;
          }
        }
      }
    }

    // 8d. Player vs Enemy Bullets
    for (let i = 0; i < MAX_EBUL; i++) {
      const b = this.ebuls[i];
      if (!b.active) continue;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      if (bx >= px - 5 && bx <= px + 13 && by >= py - 5 && by <= py + 13) {
        b.active = 0;
        if (this.shieldTimer === 0 && this.invuln === 0 && this.dashTimer === 0) {
          if (this.hp > 0) this.hp -= 1;
          this.invuln = 45;
          this._recordRule(67);
          this._spawnVfx(px, py, 2);
        }
      }
    }

    // 9. Win / Lose Goal Check
    if (this.hp === 0) {
      this.status = 2;
    } else if (cfg.goal === 0) {
      if (this.score >= 10) this.status = 1;
    } else if (cfg.goal === 1) {
      if (this.score >= 20) this.status = 1;
    } else if (cfg.goal === 2) {
      if (this.frame >= 900) this.status = 1;
    } else if (cfg.goal === 3) {
      const hasGrid =
        (cfg.ent[0].enabled && cfg.ent[0].spawn === 3) ||
        (cfg.ent[1].enabled && cfg.ent[1].spawn === 3);
      if (hasGrid) {
        let rem = 0;
        for (let i = 0; i < MAX_ENT; i++) {
          if (this.ents[i].active && cfg.ent[this.ents[i].cls].spawn === 3) rem++;
        }
        if (rem === 0) this.status = 1;
      } else if (this.score >= 10) {
        this.status = 1;
      }
    }
  }

  snapshotBytes() {
    const buf = new Uint8Array(412);
    const dv = new DataView(buf.buffer);
    let o = 0;
    dv.setUint16(o, this.frame & 0xffff, true); o += 2;
    dv.setUint16(o, this.score & 0xffff, true); o += 2;
    dv.setUint16(o, this.pX & 0xffff, true); o += 2;
    dv.setUint16(o, this.pY & 0xffff, true); o += 2;
    dv.setUint16(o, this.gameRng & 0xffff, true); o += 2;
    buf[o++] = this.hp & 0xff;
    buf[o++] = this.status & 0xff;
    buf[o++] = this.invuln & 0xff;
    buf[o++] = this.actCd & 0xff;
    buf[o++] = this.dashTimer & 0xff;
    buf[o++] = this.shieldTimer & 0xff;
    buf[o++] = this.pAng & 0xff;
    buf[o++] = this.onGround & 0xff;
    dv.setInt16(o, toI16(this.pVy), true); o += 2;
    dv.setUint16(o, this.spawnTimer[0] & 0xffff, true); o += 2;
    dv.setUint16(o, this.spawnTimer[1] & 0xffff, true); o += 2;

    for (let i = 0; i < MAX_ENT; i++) {
      const e = this.ents[i];
      buf[o++] = e.active & 0xff;
      buf[o++] = e.cls & 0xff;
      dv.setUint16(o, e.x & 0xffff, true); o += 2;
      dv.setUint16(o, e.y & 0xffff, true); o += 2;
      dv.setInt16(o, toI16(e.vx), true); o += 2;
      dv.setInt16(o, toI16(e.vy), true); o += 2;
      dv.setUint16(o, e.age & 0xffff, true); o += 2;
      buf[o++] = e.fireCd & 0xff;
    }
    for (let i = 0; i < MAX_PBUL; i++) {
      const b = this.pbuls[i];
      buf[o++] = b.active & 0xff;
      dv.setUint16(o, b.x & 0xffff, true); o += 2;
      dv.setUint16(o, b.y & 0xffff, true); o += 2;
      dv.setInt16(o, toI16(b.vx), true); o += 2;
      dv.setInt16(o, toI16(b.vy), true); o += 2;
    }
    for (let i = 0; i < MAX_EBUL; i++) {
      const b = this.ebuls[i];
      buf[o++] = b.active & 0xff;
      dv.setUint16(o, b.x & 0xffff, true); o += 2;
      dv.setUint16(o, b.y & 0xffff, true); o += 2;
      dv.setInt16(o, toI16(b.vx), true); o += 2;
      dv.setInt16(o, toI16(b.vy), true); o += 2;
    }
    return buf;
  }

  stateCrc16() {
    return crc16Ccitt(this.snapshotBytes());
  }
}

export function scriptedPadForFrame(genreId, frameIdx) {
  const phase = Math.floor(frameIdx / 15) % 8;
  let pad = 0;
  if (genreId === 5) {
    const m = frameIdx % 28;
    if (m === 0 || m === 1 || m === 2) pad |= BTN_UP;
    if (frameIdx % 12 < 6) pad |= BTN_B;
    if (phase === 2 || phase === 3) pad |= BTN_RIGHT;
    else if (phase === 6 || phase === 7) pad |= BTN_LEFT;
    return pad;
  }
  if (phase === 0 || phase === 1 || phase === 4) pad |= BTN_RIGHT;
  else if (phase === 2 || phase === 3 || phase === 5) pad |= BTN_LEFT;
  if (phase === 1 || phase === 5) pad |= BTN_UP;
  else if (phase === 3 || phase === 7) pad |= BTN_DOWN;
  if (frameIdx % 10 < 6) pad |= BTN_B;
  return pad;
}

export function smartBotPad(sim) {
  const cfg = sim.cfg;
  const px = sim.pX >> 8;
  const py = sim.pY >> 8;
  let pad = 0;

  const targetsCatch = [];
  const targetsShoot = [];
  const threats = [];

  for (let i = 0; i < MAX_ENT; i++) {
    const e = sim.ents[i];
    if (!e.active) continue;
    const ec = cfg.ent[e.cls];
    const ex = e.x >> 8;
    const ey = e.y >> 8;
    const d = Math.abs(ex - px) + Math.abs(ey - py);
    if (ec.onTouch === 3) {
      const prio = d - (e.vy > 0 ? 120 : 0);
      targetsCatch.push([prio, ex, ey]);
    } else if (ec.onTouch === 1) {
      targetsCatch.push([d, ex, ey]);
    }
    if (ec.onShot === 1 || ec.onShot === 2) targetsShoot.push([d, ex, ey]);
    if (ec.onTouch === 2) threats.push([d, ex, ey]);
  }

  for (let i = 0; i < MAX_EBUL; i++) {
    const b = sim.ebuls[i];
    if (!b.active) continue;
    const bx = b.x >> 8;
    const by = b.y >> 8;
    threats.push([Math.abs(bx - px) + Math.abs(by - py), bx, by]);
  }

  const cmp = (a, b) => a[0] - b[0];
  threats.sort(cmp);
  targetsCatch.sort(cmp);
  targetsShoot.sort(cmp);

  if (cfg.ctrl === 2) {
    for (let i = 0; i < threats.length; i++) {
      const [, tx, ty] = threats[i];
      if (tx - px > 0 && tx - px < 42 && ty >= 176) {
        if (sim.onGround && (sim.prevPad & BTN_UP) === 0) pad |= BTN_UP;
        break;
      }
    }
    if ((cfg.act === 0 || cfg.act === 1 || cfg.act === 2) && targetsShoot.length) {
      pad |= BTN_B;
    } else if (cfg.act === 4 && threats.length && threats[0][0] < 24 && (sim.prevPad & BTN_B) === 0) {
      pad |= BTN_B;
    }
    return pad;
  }

  if (cfg.ctrl === 3) {
    if (threats.length && threats[0][0] < 48) pad |= BTN_RIGHT;
    else if (Math.floor(sim.frame / 25) % 2 === 0) pad |= BTN_RIGHT;
    else pad |= BTN_LEFT;
    if (cfg.act === 0 || cfg.act === 1 || cfg.act === 2) pad |= BTN_B;
    else if ((cfg.act === 3 || cfg.act === 4) && threats.length && threats[0][0] < 36 && (sim.prevPad & BTN_B) === 0) {
      pad |= BTN_B;
    }
    return pad;
  }

  const danger = threats.length && threats[0][0] < 42 ? threats[0] : null;
  if (danger && !(targetsCatch.length && cfg.ent[0].spawn === 3)) {
    const [, tx, ty] = danger;
    if (tx >= px) pad |= px > 24 ? BTN_LEFT : BTN_RIGHT;
    else pad |= px < 216 ? BTN_RIGHT : BTN_LEFT;
    if (cfg.ctrl === 0) {
      if (ty >= py) pad |= py > 40 ? BTN_UP : BTN_DOWN;
      else pad |= py < 176 ? BTN_DOWN : BTN_UP;
    }
    if ((cfg.act === 3 || cfg.act === 4) && danger[0] < 28 && (sim.prevPad & BTN_B) === 0) {
      pad |= BTN_B;
    }
  } else if (targetsCatch.length) {
    const [, gx, gy] = targetsCatch[0];
    const targetX = cfg.ent[0].spawn === 3
      ? gx + (((Math.floor(sim.frame / 45) & 1) === 0) ? 7 : -7)
      : gx;
    if (targetX > px + 3) pad |= BTN_RIGHT;
    else if (targetX < px - 3) pad |= BTN_LEFT;
    if (cfg.ctrl === 0) {
      if (gy > py + 4) pad |= BTN_DOWN;
      else if (gy < py - 4) pad |= BTN_UP;
    }
  } else if (targetsShoot.length) {
    const [, sx, sy] = targetsShoot[0];
    if (cfg.act === 0) {
      if (sx > px + 5) pad |= BTN_RIGHT;
      else if (sx < px - 5) pad |= BTN_LEFT;
      if (cfg.ctrl === 0 && py < 148) pad |= BTN_DOWN;
    } else if (cfg.act === 1) {
      if (cfg.ctrl === 0) {
        if (sy > py + 5) pad |= BTN_DOWN;
        else if (sy < py - 5) pad |= BTN_UP;
        if (px > 64) pad |= BTN_LEFT;
      }
    } else {
      pad |= Math.floor(sim.frame / 30) % 2 === 0 ? BTN_RIGHT : BTN_LEFT;
    }
  } else {
    pad |= Math.floor(sim.frame / 40) % 2 === 0 ? BTN_RIGHT : BTN_LEFT;
  }

  if (cfg.act === 0 || cfg.act === 1 || cfg.act === 2) pad |= BTN_B;
  return pad;
}

// ---------------------------------------------------------------------------
// Authentic 16-bit SNES 4bpp Pixel-Art Sprites & Mode 1 CGRAM Palettes
// (Matching rom/tools/gen_sprites.py & rom/src/render_hud.asm)
// ---------------------------------------------------------------------------

const HERO_CYAN = [
  null, "#0C1020", "#184888", "#2880D8", "#48C8FF", "#A8ECFF", "#FFFFFF",
  "#205880", "#48F8E8", "#C0FFFF", "#F85020", "#F8D838", "#FFFFC8", "#485870", "#88A0B8", "#D8E8F8",
];
const HERO_GOLD = [
  null, "#181008", "#884810", "#D08018", "#F8C030", "#FFF090", "#FFFFFF",
  "#186890", "#48E0FF", "#C0F8FF", "#F84018", "#F8C830", "#FFFFC0", "#585048", "#989088", "#E0DCD0",
];
const ENT_CRIMSON = [
  null, "#1C0810", "#781428", "#C82040", "#F84868", "#FF98A8", "#FFFFFF",
  "#286820", "#78F848", "#D0FFA8", "#F86818", "#F8D838", "#FFFFB8", "#583848", "#987080", "#D8B8C8",
];
const ENT_LIME = [
  null, "#0C1810", "#206828", "#38B040", "#68F058", "#B8FFA8", "#FFFFFF",
  "#782068", "#F848C8", "#FFB0E8", "#F87820", "#F8E038", "#FFFFC0", "#405848", "#789880", "#C0E0C8",
];
const ENT_VIOLET = [
  null, "#140820", "#582088", "#9038D8", "#C868FF", "#E8B8FF", "#FFFFFF",
  "#207080", "#48F0F8", "#C0FFFF", "#F85028", "#F8D038", "#FFFFB8", "#484060", "#8878A8", "#D0C8E8",
];
const ENT_AMBER = [
  null, "#200C08", "#883010", "#D85818", "#F89828", "#FFD878", "#FFFFFF",
  "#185888", "#48C8FF", "#B8F0FF", "#F83030", "#F8B828", "#FFFFC0", "#604838", "#A08068", "#E0C8B0",
];
const OBJ_GEM = [
  null, "#101818", "#187040", "#28B860", "#58F088", "#A8FFC0", "#FFFFFF",
  "#186888", "#48D8F8", "#B0F8FF", "#E86018", "#F8D840", "#FFFFC0", "#405060", "#8098A8", "#D0E0E8",
];
const OBJ_HAZ = [
  null, "#141018", "#483848", "#786078", "#A890A8", "#D8C8D8", "#FFFFFF",
  "#682890", "#B848F8", "#E8A8FF", "#E83818", "#F89820", "#FFF078", "#484858", "#888898", "#C8C8D8",
];
const OBJ_PBUL = [
  null, "#081828", "#105088", "#2098E0", "#50E0FF", "#B0F8FF", "#FFFFFF",
  "#1860A8", "#48D8FF", "#C0F8FF", "#F87820", "#F8E048", "#FFFFFF", "#406080", "#80A8C8", "#D0ECFF",
];
const OBJ_EBUL = [
  null, "#280814", "#881038", "#D82060", "#FF5890", "#FFB0D0", "#FFFFFF",
  "#982068", "#F848A8", "#FFC0E8", "#F84018", "#F8B828", "#FFFFFF", "#683048", "#A86078", "#E8A8C0",
];
const OBJ_FIRE = [
  null, "#280808", "#901810", "#D83818", "#F87820", "#F8C838", "#FFFFFF",
  "#A82818", "#F88828", "#FFF090", "#F83818", "#F8D030", "#FFFFFF", "#684030", "#A87050", "#F0C898",
];

export const THEME_CGRAM = [
  // 0: PAL_NEON
  {
    bg: [
      "#080A1C", "#121638", "#222058", "#383088", "#6848C8",
      "#A82890", "#F048C8", "#48E8FF", "#203058", "#3860A0", "#68D8FF",
      "#181C40", "#283068", "#485898", "#8098D0", "#D8E8FF",
    ],
    hero: HERO_CYAN, entA: ENT_CRIMSON, entB: ENT_LIME,
  },
  // 1: PAL_FIRE
  {
    bg: [
      "#14080C", "#281014", "#481C18", "#782C1C", "#B04820",
      "#D86820", "#F8B030", "#FFE878", "#482018", "#783820", "#E87828",
      "#301414", "#502018", "#883820", "#C86830", "#F8C868",
    ],
    hero: HERO_CYAN, entA: ENT_AMBER, entB: ENT_VIOLET,
  },
  // 2: PAL_MINT
  {
    bg: [
      "#061412", "#0C2420", "#143C32", "#1C5C48", "#288868",
      "#30B880", "#58F0A8", "#B8FFE0", "#14382C", "#246850", "#50D898",
      "#0C201C", "#143830", "#246050", "#40A080", "#98F0C8",
    ],
    hero: HERO_GOLD, entA: ENT_CRIMSON, entB: ENT_VIOLET,
  },
  // 3: PAL_GOLD
  {
    bg: [
      "#141008", "#241C0E", "#3C2E14", "#5C461C", "#886828",
      "#B88C30", "#E8C048", "#FFF098", "#382A14", "#685024", "#C89838",
      "#282010", "#48381C", "#785C28", "#B89040", "#F0D880",
    ],
    hero: HERO_CYAN, entA: ENT_CRIMSON, entB: ENT_LIME,
  },
  // 4: PAL_CYBER
  {
    bg: [
      "#060C18", "#0C1830", "#142A50", "#1E4278", "#2C64A8",
      "#3890D8", "#58C8F8", "#B8F0FF", "#142C4C", "#245488", "#48B8F0",
      "#0C1C34", "#18345C", "#285890", "#4890C8", "#A0D8F8",
    ],
    hero: HERO_GOLD, entA: ENT_CRIMSON, entB: ENT_LIME,
  },
  // 5: PAL_ROYAL
  {
    bg: [
      "#10081C", "#1E1034", "#341C58", "#502884", "#743CB4",
      "#9850D8", "#C878F8", "#F0C0FF", "#2C1848", "#542C84", "#9858E0",
      "#201034", "#38205C", "#603890", "#9860C8", "#D8A8F8",
    ],
    hero: HERO_CYAN, entA: ENT_AMBER, entB: ENT_LIME,
  },
];

export const SPRITE_16X16 = {
  PLAYER_SHIP_0: [
    ".......11.......", "......1561......", "......1451......", ".....148941.....",
    ".....138831.....", "....14377341....", "...1544334451...", "..154443344451..",
    ".14433444433441.", "1543114444113451", "1431.134431.1341", "121..1d55d1..121",
    ".1....1aa1....1.", "......1bb1......", ".......ab.......", ".......a........",
  ],
  PLAYER_SHIP_1: [
    ".......11.......", "......1561......", "......1451......", ".....148941.....",
    ".....138831.....", "....14377341....", "...1544334451...", "..154443344451..",
    ".14433444433441.", "1543114444113451", "1431.134431.1341", "121..1d55d1..121",
    ".1...1abca1...1.", ".....1bccb1.....", "......abba......", ".......b........",
  ],
  PLAYER_BOT_0: [
    "......1881......", ".......11.......", "....11144111....", "...1554444331...",
    "..154111111431..", "..141889988131..", "..141788887131..", "..133111111321..",
    "...1344444421...", "..1e34455443e1..", ".1fe34444443ef1.", ".1de13333331ed1.",
    "..11.1d33d1.11..", ".....1a11a1.....", "......b..b......", "................",
  ],
  PLAYER_BOT_1: [
    "......1991......", ".......11.......", "....11144111....", "...1554444331...",
    "..154111111431..", "..141899998131..", "..141788887131..", "..133111111321..",
    "...1344444421...", "..1e34455443e1..", ".1fe34444443ef1.", ".1de13333331ed1.",
    "..11.1d33d1.11..", ".....1b11b1.....", ".....ab..ba.....", "......a..a......",
  ],
  PLAYER_PADDLE_0: [
    "................", "................", "................", "................",
    "..111111111111..", ".1a5666666665a1.", "1ab4558899554ba1", "1ab3448998443ba1",
    "1da2337887332ad1", ".1d2222222222d1.", "..111111111111..", ".....189981.....",
    "................", "................", "................", "................",
  ],
  PLAYER_PADDLE_1: [
    "................", "................", "................", "................",
    "..111111111111..", ".1b5666666665b1.", "1bc4559999554cb1", "1bc3448998443cb1",
    "1ea2337887332ae1", ".1d2222222222d1.", "..111111111111..", "....18999981....",
    "................", "................", "................", "................",
  ],
  PLAYER_RUNNER_0: [
    ".....11111......", "....1554441.....", "...154488991....", "...144478881....",
    "....1344431.....", "..1a1144411.....", ".1ab15444451....", ".1a154454441....",
    "..1.1344431.....", "....1333331.....", "...13411431.....", "..1341..1431....",
    ".1341....1431...", ".1ef1....1fe1...", "..11......11....", "................",
  ],
  PLAYER_RUNNER_1: [
    "................", ".....11111......", "....1554441.....", "...154488991....",
    "...144478881....", ".1ab1144411.....", "1abb1544441.....", ".1a1.1445441....",
    ".....134431.....", "....1333331.....", "....1341431.....", "....1341431.....",
    "...1341..141....", "...1ef1..1fe1...", "....11....11....", "................",
  ],
  SPR_ALIEN_0: [
    "...11......11...", "....151..151....", "...1144444411...", "..154445544451..",
    ".15441688614451.", ".14418988981441.", "1444411441144441", "1434444444444341",
    "1314334444334131", "1211322332231121", ".1..131..131..1.", "...141....141...",
    "..151......151..", "...1........1...", "................", "................",
  ],
  SPR_ALIEN_1: [
    "..11........11..", "...151....151...", "...1144444411...", "..154445544451..",
    ".15441899814451.", ".14416888861441.", "1444411441144441", "1434444444444341",
    ".13433444433431.", "..113223322311..", "..141.1331.141..", ".151..1221..151.",
    ".11....11....11.", "................", "................", "................",
  ],
  SPR_METEOR_0: [
    "....1111111.....", "..11554443311...", ".1554432244321..", ".1543221234431..",
    "154432223454321.", "1443344444a4321.", "143234333ab3321.", "14322322ab32221.",
    "13322223a321221.", "132233222222211.", ".1323432222321..", ".1222322233221..",
    "..12222222221...", "...112222211....", ".....11111......", "................",
  ],
  SPR_METEOR_1: [
    ".....11111......", "...115544311....", "..15544333221...", ".1543223443221..",
    ".14432345a4321..", "15433344ab43221.", "1442233ab332221.", "1432222a3221221.",
    "133233222222221.", "132234322232211.", "12222322234321..", ".1222222223221..",
    "..11222222211...", "....1122211.....", "......111.......", "................",
  ],
  SPR_ORB_0: [
    "....11111111....", "..114555554411..", ".14556665544331.", ".15566558894321.",
    "1456658899984321", "1556589966984321", "1555589666983321", "1555489669883221",
    "1444478998873221", "1443377888733221", ".13333777733221.", ".13322333322211.",
    "..112222222211..", "....11111111....", "................", "................",
  ],
  SPR_ORB_1: [
    "....11111111....", "..115566554411..", ".15566555544331.", ".15665899854321.",
    "1565899669844321", "1555896666983321", "1554896669883221", "1444889998873221",
    "1443778888733221", "1333377777332221", ".13322333322221.", ".12222222222111.",
    "..11222222111...", "....11111111....", "................", "................",
  ],
  SPR_DRONE_0: [
    ".......11.......", "......1561......", ".....145541.....", "....13444431....",
    "...1e341143e1...", "..1fe31ab13ef1..", ".1dfe31bc13efd1.", "11d2341ab1432d11",
    ".1d2344114432d1.", "..123344443321..", "...1223333221...", "..1e11222211e1..",
    ".1fe1..11..1ef1.", "..11........11..", "................", "................",
  ],
  SPR_DRONE_1: [
    ".......11.......", "......1651......", ".....155441.....", "....13444431....",
    "...1f341143f1...", "..1ef31bc13fe1..", ".1def31cc13fed1.", "11d2341bc1432d11",
    ".1d2344114432d1.", "..123344443321..", "...1223333221...", "..1f11222211f1..",
    ".1ef1..11..1fe1.", "..11........11..", "................", "................",
  ],
  SPR_GEM_0: [
    ".......11.......", "......1651......", ".....165541.....", "....16544431....",
    "...1655654431...", "..165566554321..", ".15555554443221.", ".14554444332221.",
    "..144443332221..", "...1343332221...", "....13332221....", ".....123221.....",
    "......1221......", ".......11.......", "................", "................",
  ],
  SPR_GEM_1: [
    ".......6........", "......6116......", ".....166541.....", "....16655431....",
    "...1566654431...", "..155566554321..", ".15555555443221.", ".14554444332221.",
    "..144443332221..", "...1343332221...", "....13332221....", ".....122221.....",
    "......1221......", ".......11.......", "................", "................",
  ],
  SPR_BLOCK_0: [
    "1111111111111111", "1665555555555541", "1654444444444331", "1544333333334321",
    "1543388888833221", "1543899998883221", "1543896699873221", "1543896698873221",
    "1543888888773221", "1543377777733221", "1544333333332221", "1433333333322221",
    "1432222222222221", "1322222222222221", "1111111111111111", "................",
  ],
  SPR_BLOCK_1: [
    "1111111111111111", "1665555555555541", "1654444444444331", "1544333333334321",
    "1543399999933221", "1543966669993221", "1543966666983221", "1543966669983221",
    "1543899999883221", "1543388888833221", "1544333333332221", "1433333333322221",
    "1432222222222221", "1322222222222221", "1111111111111111", "................",
  ],
  SPR_SPIKE_0: [
    ".......11.......", "......1651......", "......1541......", "..11..1431..11..",
    "..151133321151..", "...1433aa3341...", "11..13abba31..11", "165113bccb311561",
    "154333bccb333451", "11..13abba31..11", "...1433aa3341...", "..151132221151..",
    "..11..1321..11..", "......1321......", "......1221......", ".......11.......",
  ],
  SPR_SPIKE_1: [
    ".......11.......", "......1661......", "......1551......", ".11...1441...11.",
    ".16511333211561.", "..15433bb33451..", "11.133bccb331.11", "165113cccc311561",
    "154333cccc333451", "11.133bccb331.11", "..15433bb33451..", ".16511322211561.",
    ".11...1321...11.", "......1321......", "......1221......", ".......11.......",
  ],
  SPR_SHIELD_0: [
    "....56666665....", "..5688....8865..", ".58..........85.", ".68..........86.",
    "58............85", "6..............6", "6..............6", "6..............6",
    "6..............6", "6..............6", "6..............6", "58............85",
    ".68..........86.", ".58..........85.", "..5688....8865..", "....56666665....",
  ],
  SPR_SHIELD_1: [
    "....85566558....", "..85........58..", ".86..........68.", ".5............5.",
    "8..............8", "5..............5", "6..............6", "6..............6",
    "6..............6", "6..............6", "5..............5", "8..............8",
    ".5............5.", ".86..........68.", "..85........58..", "....85566558....",
  ],
  EXPLODE_BIG_0: [
    "......ab........", "...a..bcb..a....", "..aba.bcb.aba...", "...abbbccbba....",
    ".aabbbccccbbaa..", "..abcc6666ccba..", "aabbc666666cbbaa", ".bbcc666666ccbb.",
    ".bbcc666666ccbb.", "aabbc666666cbbaa", "..abcc6666ccba..", ".aabbbccccbbaa..",
    "...abbbccbba....", "..aba.bcb.aba...", "...a..bcb..a....", "......ab........",
  ],
  EXPLODE_BIG_1: [
    "..a........a....", ".a...a..a...a...", "....ab..ba......", ".a.ab....ba.a...",
    "..ab..bb..ba....", "...b.b..b.b.....", ".a..b....b..a...", "..b........b....",
    "..b........b....", ".a..b....b..a...", "...b.b..b.b.....", "..ab..bb..ba....",
    ".a.ab....ba.a...", "....ab..ba......", ".a...a..a...a...", "..a........a....",
  ],
};

const SPRITE_8X8 = {
  PBUL_UP: ["...66...", "..5665..", "..5665..", "..4554..", "..4554..", "..3443..", "...33...", "........"],
  PBUL_RIGHT: ["........", "........", "..34556.", ".3456666", ".3456666", "..34556.", "........", "........"],
  PBUL_ORB: ["..4554..", ".456654.", "45666654", "56666665", "56666665", "45666654", ".456654.", "..4554.."],
  EBUL_0: ["..1111..", ".1aabb1.", "1ab66ba1", "1ab66ba1", "1ab66ba1", "1aabbba1", ".1aaaa1.", "..1111.."],
  EBUL_1: ["..1111..", ".1bbbb1.", "1b6666b1", "1b6666b1", "1b6666b1", "1b6666b1", ".1bbbb1.", "..1111.."],
  PART_EXP0: ["...bb...", "..b66b..", ".b6666b.", "b666666b", "b666666b", ".b6666b.", "..b66b..", "...bb..."],
  PART_EXP1: ["..a..a..", ".abbbba.", "ab6666ba", ".b6666b.", ".b6666b.", "ab6666ba", ".abbbba.", "..a..a.."],
  PART_EXP2: [".a....a.", "..a..a..", ".a.bb.a.", "..b..b..", "..b..b..", ".a.bb.a.", "..a..a..", ".a....a."],
  PART_SPARK: ["...6....", "...5....", "..565...", "6566656.", "..565...", "...5....", "...6....", "........"],
  PART_STAR: ["........", "...b....", "..b6b...", ".b666b..", "..b6b...", "...b....", "........", "........"],
};

// Glossy 7x7 HUD micro-icons
const ICON_HEART_FULL = [
  ".22.22.",
  "2452442",
  "2564432",
  "2444432",
  ".24432.",
  "..232..",
  "...2...",
];
const ICON_HEART_EMPTY = [
  ".11.11.",
  "1001001",
  "1000001",
  "1000001",
  ".10001.",
  "..101..",
  "...1...",
];
const ICON_COIN = [
  "..1331.",
  ".134331",
  "1342231",
  "1342231",
  ".133331",
  "..1111.",
];
const ICON_STAR = [
  "...3...",
  "..343..",
  "3344433",
  ".34343.",
  "..333..",
  ".3...3.",
];

const HEX_VAL = {
  "0": 0, "1": 1, "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7,
  "8": 8, "9": 9, a: 10, b: 11, c: 12, d: 13, e: 14, f: 15,
};

function drawBitmapSprite(ctx, rows, x, y, palette, scale = 1) {
  for (let r = 0; r < rows.length; r++) {
    const row = rows[r];
    for (let c = 0; c < row.length; c++) {
      const ch = row[c];
      if (ch === ".") continue;
      const col = palette[HEX_VAL[ch]];
      if (!col) continue;
      ctx.fillStyle = col;
      ctx.fillRect(x + c * scale, y + r * scale, scale, scale);
    }
  }
}

export function drawEntitySpritePreview(ctx, sprName, palIdx, cls, onTouch, x, y, scale = 2) {
  const theme = THEME_CGRAM[palIdx % 6];
  let pal;
  if (sprName.startsWith("PLAYER_")) {
    pal = theme.hero;
  } else if (sprName === "SPR_GEM" || onTouch === 1) {
    pal = OBJ_GEM;
  } else if (sprName === "SPR_METEOR" || sprName === "SPR_BLOCK" || sprName === "SPR_SPIKE") {
    pal = OBJ_HAZ;
  } else {
    pal = cls === 0 ? theme.entA : theme.entB;
  }
  const rows = SPRITE_16X16[`${sprName}_0`];
  if (rows) drawBitmapSprite(ctx, rows, x, y, pal, scale);
}

function drawMicroIcon(ctx, rows, x, y, colors) {
  for (let r = 0; r < rows.length; r++) {
    const row = rows[r];
    for (let c = 0; c < row.length; c++) {
      const ch = row[c];
      if (ch === "." || ch === "0") continue;
      const col = colors[ch];
      if (!col) continue;
      ctx.fillStyle = col;
      ctx.fillRect(x + c, y + r, 1, 1);
    }
  }
}

function drawArenaBackground(ctx, cfg, theme, frame, sinLut) {
  const bg = theme.bg;
  ctx.fillStyle = bg[0];
  ctx.fillRect(0, 18, 256, 190);

  const bgId = cfg.bg;
  const f = frame;

  if (bgId === 0) {
    // BG_STARS: scrolling twinkling deep-space starfield
    for (let s = 0; s < 52; s++) {
      const speed = (s & 1) ? 0.5 : 0.25;
      const sx = cfg.ctrl === 2
        ? ((s * 53 - Math.floor(f * (speed + 0.5))) % 248 + 248) % 248 + 4
        : (s * 53) % 248 + 4;
      const sy = cfg.ctrl === 2
        ? 22 + ((s * 37) % 182)
        : 22 + ((s * 37 + Math.floor(f * speed)) % 182);
      const col = s % 7 === 0 ? bg[7] : s % 3 === 0 ? bg[10] : s % 2 === 0 ? bg[4] : bg[2];
      ctx.fillStyle = col;
      ctx.fillRect(sx, sy, 1, 1);
      if (s % 9 === 0 && ((f + s) & 15) < 10) {
        ctx.fillStyle = bg[3];
        ctx.fillRect(sx - 1, sy, 1, 1);
        ctx.fillRect(sx + 1, sy, 1, 1);
        ctx.fillRect(sx, sy - 1, 1, 1);
        ctx.fillRect(sx, sy + 1, 1, 1);
      }
    }
  } else if (bgId === 1) {
    // BG_GRID: scrolling synthwave neon circuit grid
    const offY = cfg.ctrl === 2 ? 0 : (f >> 1) & 15;
    const offX = cfg.ctrl === 2 ? (-(f >> 1) & 15) : 0;
    ctx.fillStyle = bg[2];
    for (let gx = (offX % 16); gx < 256; gx += 16) {
      ctx.fillRect(gx, 18, 1, 190);
    }
    ctx.fillStyle = bg[3];
    for (let gy = 18 + offY; gy < 208; gy += 16) {
      ctx.fillRect(0, gy, 256, 1);
    }
    ctx.fillStyle = bg[6];
    for (let gx = (offX % 16); gx < 256; gx += 32) {
      for (let gy = 18 + offY; gy < 208; gy += 32) {
        ctx.fillRect(gx - 1, gy - 1, 3, 3);
      }
    }
  } else if (bgId === 2) {
    // BG_SUNSET: vaporwave horizon bands & scanline sun
    const bands = [bg[0], bg[1], bg[2], bg[3], bg[4], bg[5], bg[2], bg[1]];
    for (let b = 0; b < 8; b++) {
      ctx.fillStyle = bands[b];
      ctx.fillRect(0, 18 + b * 24, 256, 24);
    }
    // Retro sliced sun
    ctx.fillStyle = bg[6];
    ctx.beginPath();
    ctx.arc(128, 92, 30, 0, Math.PI * 2);
    ctx.fill();
    ctx.fillStyle = bg[7];
    ctx.beginPath();
    ctx.arc(128, 86, 20, 0, Math.PI * 2);
    ctx.fill();
    // Horizontal scanline slices across lower sun
    ctx.fillStyle = bg[3];
    for (let sy = 96; sy <= 122; sy += 5) {
      ctx.fillRect(94, sy, 68, 2);
    }
    // Scrolling horizon grid
    const off = (f >> 1) & 15;
    ctx.fillStyle = bg[4];
    for (let gy = 132 + (off >> 1); gy < 208; gy += 10) {
      ctx.fillRect(0, gy, 256, 1);
    }
  } else if (bgId === 3) {
    // BG_MATRIX: cascading digital rain columns
    for (let col = 8; col < 252; col += 16) {
      const hy = 20 + ((col * 11 + f * 2) % 180);
      for (let k = 0; k < 6; k++) {
        const yy = 20 + (((hy - 20 - k * 9) % 180) + 180) % 180;
        ctx.fillStyle = k === 0 ? bg[7] : k <= 2 ? bg[6] : bg[3];
        ctx.fillRect(col, yy, 3, 5);
      }
    }
  } else if (bgId === 4) {
    // BG_CAVE: scrolling stalactite & cavern rock bands
    const scroll = (f >> 1) & 15;
    for (let i = -1; i < 18; i++) {
      const x = i * 16 - scroll;
      const idx = (i + (f >> 5)) & 15;
      const hTop = 10 + ((idx * 5 + 3) % 14);
      const hBot = 8 + ((idx * 7 + 5) % 12);
      ctx.fillStyle = bg[2];
      ctx.fillRect(x, 18, 16, hTop);
      ctx.fillStyle = bg[3];
      ctx.fillRect(x + 2, 18, 12, hTop - 3);
      ctx.fillStyle = bg[2];
      ctx.fillRect(x, 208 - hBot, 16, hBot);
      ctx.fillStyle = bg[4];
      ctx.fillRect(x + 2, 208 - hBot + 2, 10, 2);
    }
  } else {
    // BG_OCEAN: undulating neon ocean wave lines
    for (let wy = 34; wy < 204; wy += 24) {
      ctx.fillStyle = wy % 48 === 34 ? bg[9] : bg[4];
      for (let wx = 0; wx < 256; wx += 4) {
        const dy = sinLut[(wx * 2 + f * 2 + wy) & 0xff] >> 5;
        ctx.fillRect(wx, wy + dy, 4, 1);
      }
    }
  }

  // Runner floor track if CTRL_JUMP
  if (cfg.ctrl === 2) {
    ctx.fillStyle = bg[8];
    ctx.fillRect(0, 204, 256, 4);
    ctx.fillStyle = bg[10];
    ctx.fillRect(0, 204, 256, 1);
    const stepOff = (f * 2) & 15;
    ctx.fillStyle = bg[9];
    for (let fx = -stepOff; fx < 256; fx += 16) {
      ctx.fillRect(fx, 205, 8, 2);
    }
  }

  // Subtle orbit guide ring when CTRL_ORBIT
  if (cfg.ctrl === 3) {
    ctx.strokeStyle = "rgba(104, 216, 255, 0.22)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(128, 116, 48, 0, Math.PI * 2);
    ctx.stroke();
  }
}

function drawBeveledModal(ctx, title, subtitle, prog, highlightMode, lastRuleOp, ruleSeen, progLen, maxLen) {
  // Semi-dark vignette over playfield
  ctx.fillStyle = "rgba(4, 7, 14, 0.72)";
  ctx.fillRect(0, 18, 256, 190);

  // RPG Beveled Frame (x=10..246, y=26..202)
  const mx = 10, my = 26, mw = 236, mh = 176;
  ctx.fillStyle = "#0b1224";
  ctx.fillRect(mx, my, mw, mh);

  // Outer silver-cyan bevel border + inner inset border
  ctx.strokeStyle = "#88b8e8";
  ctx.lineWidth = 2;
  ctx.strokeRect(mx + 1, my + 1, mw - 2, mh - 2);
  ctx.strokeStyle = "#2e4470";
  ctx.lineWidth = 1;
  ctx.strokeRect(mx + 3.5, my + 3.5, mw - 7, mh - 7);

  // Gold corner rivets
  ctx.fillStyle = "#f8d848";
  ctx.fillRect(mx + 2, my + 2, 2, 2);
  ctx.fillRect(mx + mw - 4, my + 2, 2, 2);
  ctx.fillRect(mx + 2, my + mh - 4, 2, 2);
  ctx.fillRect(mx + mw - 4, my + mh - 4, 2, 2);

  // Header bar fill
  ctx.fillStyle = "#14203c";
  ctx.fillRect(mx + 4, my + 4, mw - 8, 24);
  ctx.fillStyle = "#2e4470";
  ctx.fillRect(mx + 4, my + 28, mw - 8, 1);

  ctx.font = "bold 8px ui-monospace, Menlo, monospace";
  ctx.textBaseline = "top";
  ctx.fillStyle = "#f8d848";
  ctx.fillText(title, mx + 10, my + 7);

  ctx.font = "7px ui-monospace, Menlo, monospace";
  ctx.fillStyle = "#48e8f8";
  ctx.fillText(subtitle, mx + 10, my + 18);

  if (highlightMode === "coding") {
    // Progress bar on right side of header
    const bx = mx + 142, by = my + 17, bw = 84, bh = 7;
    ctx.fillStyle = "#080d1a";
    ctx.fillRect(bx, by, bw, bh);
    ctx.strokeStyle = "#48e8f8";
    ctx.strokeRect(bx + 0.5, by + 0.5, bw - 1, bh - 1);
    const fillW = Math.round(((bw - 4) * Math.min(progLen, maxLen)) / maxLen);
    ctx.fillStyle = "#48f878";
    ctx.fillRect(bx + 2, by + 2, fillW, bh - 4);
  }

  // Two-column opcode listing (up to 32 ops)
  const start = prog.length > 32 ? prog.length - 32 : 0;
  ctx.font = "7px ui-monospace, Menlo, monospace";
  for (let i = 0; i < Math.min(32, prog.length - start); i++) {
    const idx = start + i;
    const op = prog[idx];
    const col = i < 16 ? 0 : 1;
    const row = i < 16 ? i : i - 16;
    const tx = mx + 9 + col * 112;
    const ty = my + 33 + row * 8.6;

    let prefix = " ";
    let color = "#eef2f8";
    if (highlightMode === "coding") {
      if (idx === prog.length - 1) {
        prefix = "▶";
        color = "#48f878";
      } else {
        color = "#b8c7de";
      }
    } else {
      if (op === lastRuleOp) {
        prefix = "▶";
        color = "#48f878";
      } else if (ruleSeen && ruleSeen[op]) {
        prefix = "★";
        color = "#48f878";
      } else if (op === 35 || op === 36 || (op >= 64 && op <= 77)) {
        color = "#f8d848";
      } else if ((op >= 18 && op <= 30) || (op >= 52 && op <= 63)) {
        color = "#48e8f8";
      }
    }
    ctx.fillStyle = color;
    ctx.fillText(`${prefix}${OP_NAMES[op] || ""}`, tx, ty);
  }
}

export function renderArcadeFrame(ctx, opts) {
  const {
    sim,
    genreId,
    seed,
    prog,
    coding,
    paused,
    autoBot,
    sinLut,
  } = opts;

  const cfg = sim.cfg;
  const theme = THEME_CGRAM[cfg.pal % 6];
  const f = sim.frame;
  const anim = (f & 8) ? 1 : 0;

  ctx.imageSmoothingEnabled = false;

  // 1. Arena Background (BG1)
  drawArenaBackground(ctx, cfg, theme, f, sinLut);

  // 2. OAM Hardware Sprites (when not in Live Coding overlay)
  if (!coding) {
    // Entities (16x16, 2-frame animated)
    for (let i = 0; i < MAX_ENT; i++) {
      const e = sim.ents[i];
      if (!e.active) continue;
      const ec = cfg.ent[e.cls];
      const sprBase = ENT_SPR_NAMES[ec.spr];
      const eAnim = ((f + i * 2) & 8) ? 1 : 0;
      const rows = SPRITE_16X16[`${sprBase}_${eAnim}`];
      let pal;
      if (ec.spr === 4 || ec.onTouch === 1) pal = OBJ_GEM;
      else if (ec.spr === 1 || ec.spr === 5 || ec.spr === 6) pal = OBJ_HAZ;
      else pal = e.cls === 0 ? theme.entA : theme.entB;
      drawBitmapSprite(ctx, rows, e.x >> 8, e.y >> 8, pal, 1);
    }

    // Player (16x16, blink during invuln)
    const px = sim.pX >> 8;
    const py = sim.pY >> 8;
    if ((sim.invuln & 4) === 0) {
      const pBase = PLAYER_SPR_NAMES[cfg.playerSpr];
      drawBitmapSprite(ctx, SPRITE_16X16[`${pBase}_${anim}`], px, py, theme.hero, 1);
      if (sim.shieldTimer > 0) {
        const sAnim = (f & 4) ? 1 : 0;
        drawBitmapSprite(ctx, SPRITE_16X16[`SPR_SHIELD_${sAnim}`], px, py, OBJ_PBUL, 1);
      }
      if (sim.dashTimer > 0) {
        ctx.strokeStyle = "rgba(72, 232, 248, 0.7)";
        ctx.strokeRect(px - 1.5, py - 1.5, 19, 19);
      }
    }

    // Player Bullets (8x8)
    for (let i = 0; i < MAX_PBUL; i++) {
      const b = sim.pbuls[i];
      if (!b.active) continue;
      const key = b.vx === 0 ? "PBUL_UP" : b.vy === 0 ? "PBUL_RIGHT" : "PBUL_ORB";
      drawBitmapSprite(ctx, SPRITE_8X8[key], b.x >> 8, b.y >> 8, OBJ_PBUL, 1);
    }

    // Enemy Bullets (8x8)
    const ebKey = (f & 4) ? "EBUL_1" : "EBUL_0";
    for (let i = 0; i < MAX_EBUL; i++) {
      const b = sim.ebuls[i];
      if (!b.active) continue;
      drawBitmapSprite(ctx, SPRITE_8X8[ebKey], b.x >> 8, b.y >> 8, OBJ_EBUL, 1);
    }

    // Cosmetic Explosions & Score Sparkles
    for (let i = 0; i < sim.particles.length; i++) {
      const pt = sim.particles[i];
      if (pt.ttl <= 0) continue;
      if (pt.kind === 2) {
        const key = pt.ttl >= 6 ? "EXPLODE_BIG_0" : "EXPLODE_BIG_1";
        drawBitmapSprite(ctx, SPRITE_16X16[key], pt.x, pt.y, OBJ_FIRE, 1);
      } else if (pt.kind === 1) {
        const key = pt.ttl >= 6 ? "PART_SPARK" : "PART_STAR";
        drawBitmapSprite(ctx, SPRITE_8X8[key], pt.x, pt.y, OBJ_GEM, 1);
      } else {
        const key = pt.ttl >= 8 ? "PART_EXP0" : pt.ttl >= 4 ? "PART_EXP1" : "PART_EXP2";
        drawBitmapSprite(ctx, SPRITE_8X8[key], pt.x, pt.y, OBJ_FIRE, 1);
      }
    }
  }

  // 3. Top HUD Bar (BG2: y=0..18) with glossy hearts, coin, star, timer
  ctx.fillStyle = "#0a1020";
  ctx.fillRect(0, 0, 256, 17);
  // Metallic beveled top HUD rail
  ctx.fillStyle = "#88b8e8";
  ctx.fillRect(0, 17, 256, 1);
  ctx.fillStyle = "#2e4470";
  ctx.fillRect(0, 18, 256, 1);

  ctx.textBaseline = "top";
  ctx.font = "bold 7px ui-monospace, Menlo, monospace";

  // Row 0: Genre, #Seed, Coin + Score, Glossy Hearts
  ctx.fillStyle = "#48e8f8";
  ctx.fillText(GENRE_NAMES[genreId], 5, 1.5);

  ctx.fillStyle = "#8898b4";
  ctx.fillText(`#${String(seed).padStart(2, "0")}`, 54, 1.5);

  // Gold Coin icon + Score
  drawMicroIcon(ctx, ICON_COIN, 80, 1.5, { "1": "#784808", "2": "#b87818", "3": "#f8c830", "4": "#fff8b0" });
  ctx.fillStyle = "#f8d848";
  ctx.fillText(`SCR:${String(sim.score).padStart(2, "0")}`, 89, 1.5);

  // Glossy Crimson Hearts
  const heartColors = { "2": "#580818", "3": "#c81838", "4": "#f83858", "5": "#ff8898", "6": "#ffffff" };
  const emptyColors = { "1": "#3a4560" };
  const hpStart = 250 - cfg.hpMax * 9;
  for (let i = 0; i < cfg.hpMax; i++) {
    if (i < sim.hp) {
      drawMicroIcon(ctx, ICON_HEART_FULL, hpStart + i * 9, 1.5, heartColors);
    } else {
      drawMicroIcon(ctx, ICON_HEART_EMPTY, hpStart + i * 9, 1.5, emptyColors);
    }
  }

  // Row 1: Goal star + Timer + 60FPS / BOT badge (or WIN/LOSE banner)
  if (sim.status === 1) {
    ctx.fillStyle = "#48f878";
    ctx.fillText("★ YOU WIN!  A:NEW GAME  START:RETRY", 14, 9.5);
  } else if (sim.status === 2) {
    ctx.fillStyle = "#f85068";
    ctx.fillText("! GAME OVER !  A:NEW  START:RETRY", 18, 9.5);
  } else if (coding) {
    ctx.fillStyle = "#f8d848";
    ctx.fillText("✦ SUPERFX 1.58B AI CODING BYTECODE...", 5, 9.5);
  } else {
    drawMicroIcon(ctx, ICON_STAR, 4, 9.5, { "3": "#f8c030", "4": "#fff8b0" });
    ctx.fillStyle = "#eef2f8";
    ctx.fillText(`GOAL:${GOAL_LABELS[cfg.goal].toUpperCase()}`, 14, 9.5);

    const secs = Math.floor(f / 60);
    ctx.fillStyle = "#8898b4";
    ctx.fillText(`${String(secs).padStart(2, "0")}S`, 176, 9.5);

    ctx.fillStyle = autoBot ? "#48e8f8" : "#48f878";
    ctx.fillText(autoBot ? "BOT 60FPS" : "60FPS", autoBot ? 202 : 222, 9.5);
  }

  // 4. Bottom Rule-Flash Bar (y=208..224)
  ctx.fillStyle = "#2e4470";
  ctx.fillRect(0, 208, 256, 1);
  ctx.fillStyle = "#0a1020";
  ctx.fillRect(0, 209, 256, 15);

  if (coding) {
    ctx.fillStyle = "#f8d848";
    ctx.fillText(`✦ STREAMING OPCODE ${prog.length}/${MAX_LEN} FROM BANK $41`, 6, 212);
  } else if (sim.ruleFlash > 0 && sim.lastRuleOp < M_OUT) {
    ctx.fillStyle = "#48f878";
    ctx.fillText(`▶ RULE FIRED: ${OP_NAMES[sim.lastRuleOp]}`, 6, 212);
    ctx.fillStyle = "#8898b4";
    ctx.fillText(`CTRL:${CTRL_LABELS[cfg.ctrl].toUpperCase()}`, 164, 212);
  } else {
    ctx.fillStyle = "#8898b4";
    ctx.fillText("A:NEW  L/R:GENRE  X:RULES  B:ACT  ST:RST", 6, 212);
  }

  // 5. Optional Modal Overlays (Live Coding or X-Pause RPG Rules Inspector)
  if (coding) {
    drawBeveledModal(
      ctx,
      `✦ AI CODING: ${GENRE_NAMES[genreId]}`,
      `BYTECODE ${String(prog.length).padStart(2, "0")}/${MAX_LEN}`,
      prog,
      "coding",
      0xff,
      null,
      prog.length,
      MAX_LEN,
    );
  } else if (paused) {
    drawBeveledModal(
      ctx,
      `✦ AI GAME RULES (${prog.length}B)`,
      "▶ GREEN: FIRED   GOLD: RULES   X: RESUME",
      prog,
      "inspect",
      sim.lastRuleOp,
      sim.ruleSeen,
      prog.length,
      MAX_LEN,
    );
  }
}
