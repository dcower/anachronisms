/**
 * SNES SuperFX AI Game Mixer — Pure-Integer JS Engine
 *
 * Direct browser port of the 1993 SNES + SuperFX (GSU-2) cartridge engine:
 *   - Parses `ml/out/mixer_llm.bin` (54,920 bytes, single GSU-2 Bank $41)
 *   - Engine A: 3-layer 1.58-bit MinGRU language model (L=3, D=96, D_ff=96,
 *     V=127, M_out=104) with 3-token prompt prefill + Top-8 LFSR sampling
 *   - AI Art Forge: 36 modular 16x16 2bpp pixel-art parts + BGR555 palette
 *     fusion + single-pass auto 1px dark outline + 4bpp SNES OBJ tile packer
 *   - Engine B: 60 FPS deterministic Q8.8 multi-mechanic runtime covering all
 *     1,008 combinations (6 x 6 x 7 x 4) across 6 classic arcade genres and 4 twists
 *   - Crisp 256x224 Mode 1 + OAM canvas renderer & sprite inspector helpers
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const M_OUT = 104;
export const N_GAMES = 6;
export const N_GAME_C = 7; // 0=NONE, 1..6=SPACE..ASTEROID
export const N_TWISTS = 4;
export const N_PROMPTS = N_GAMES * N_GAMES * N_GAME_C * N_TWISTS; // 1,008
export const VOCAB_SIZE = M_OUT + N_GAMES + N_GAMES + N_GAME_C + N_TWISTS; // 127

export const TOP_K = 8;
export const MIN_LEN = 28;
export const MAX_LEN = 56;
export const N_ART_PARTS = 36;

export const TOK_A_BASE = 104;
export const TOK_B_BASE = 110;
export const TOK_C_BASE = 116;
export const TOK_T_BASE = 123;

export const OP_ART_DONE = 60;
export const OP_HALT = 102;
export const OP_NOP = 103;

export const OFF_OOD_MASK = 0x0040;
export const OFF_OOD_SHOWCASE = 0x00c0;
export const OFF_LUTS = 0x0100;
export const OFF_PALS = 0x0500;
export const OFF_ART_PARTS = 0x0600;
export const OFF_EMB = 0x1000;
export const OFF_LAYERS = 0x3fa0;
export const OFF_LM_HEAD = 0xcc5e;
export const TOTAL_BYTES = 0xd688; // 54,920 B

export const SCREEN_W = 256;
export const SCREEN_H = 224;

export const GAME_NAMES = ["SPACE", "FLAPPY", "BRICK", "SNAKE", "FROGGER", "ASTEROID"];
export const GAME_LABELS = ["Space", "Flappy", "Brick", "Snake", "Frogger", "Asteroid"];
export const GAME_C_NAMES = ["NONE", ...GAME_NAMES];
export const GAME_C_LABELS = ["None", ...GAME_LABELS];
export const TWIST_NAMES = ["CLASSIC", "LOW-GRAV", "TURBO", "CHAOS"];
export const TWIST_LABELS = ["Classic", "Low-Grav", "Turbo", "Chaos"];
export const SLOT_NAMES = ["HERO", "ENEMY", "HAZARD", "PICKUP"];
export const BG_NAMES = ["STARS", "SKY", "GRID", "HIGHWAY"];
export const MOVE_NAMES = ["FLAP", "HORIZ", "FREE4", "LANE_HOP", "DRIFT"];

export const OP_NAMES = [
  // 0..5
  "PAL_A_SPACE", "PAL_A_FLAPPY", "PAL_A_BRICK", "PAL_A_SNAKE", "PAL_A_FROG", "PAL_A_ASTRO",
  // 6..11
  "PAL_B_SPACE", "PAL_B_FLAPPY", "PAL_B_BRICK", "PAL_B_SNAKE", "PAL_B_FROG", "PAL_B_ASTRO",
  // 12..15
  "FORGE_HERO", "FORGE_ENEMY", "FORGE_HAZARD", "FORGE_PICKUP",
  // 16..19
  "RAMP_A", "RAMP_B", "RAMP_BLEND", "RAMP_HOT",
  // 20..25 (ART_PARTS 0..5)
  "H_SHIP", "H_BIRD", "H_PADDLE", "H_VIPER", "H_FROG", "H_DELTA",
  // 26..31 (ART_PARTS 6..11)
  "A_WINGS", "A_BEAK", "A_BUMPER", "A_FANGS", "A_LEGS", "A_THRUST",
  // 32..39 (ART_PARTS 12..19)
  "E_ALIEN", "E_PIPE", "E_BRICK", "E_CAR", "E_METEOR", "E_DRONE", "E_TURRET", "E_SPIKES",
  // 40..45 (ART_PARTS 20..25)
  "Z_PIPE", "Z_BRICK", "Z_CAR", "Z_ROCK", "Z_LASER", "Z_NEON",
  // 46..51 (ART_PARTS 26..31)
  "P_APPLE", "P_STAR", "P_RING", "P_GEM", "P_LILY", "P_COIN",
  // 52..55 (ART_PARTS 32..35)
  "P_HALO", "P_SPARK", "Z_SHIELD", "Z_CROWN",
  // 56..59
  "BG_STARS", "BG_SKY", "BG_GRID", "BG_HIGHWAY",
  // 60
  "ART_DONE",
  // 61..65
  "MOVE_FLAP", "MOVE_HORIZ", "MOVE_FREE4", "MOVE_LANE_HOP", "MOVE_DRIFT",
  // 66..68
  "SPD_SLOW", "SPD_MED", "SPD_FAST",
  // 69..73
  "TOOL_LASER_UP", "TOOL_LASER_FWD", "TOOL_BALL", "TOOL_TRAIL", "TOOL_SHIELD",
  // 74..76
  "WORLD_PIPES", "WORLD_BRICKS", "WORLD_TRAFFIC",
  // 77..80
  "ENEMY_NONE", "ENEMY_ALIENS", "ENEMY_METEORS", "ENEMY_DRONES",
  // 81..83
  "EFIRE_NONE", "EFIRE_DOWN", "EFIRE_AIM",
  // 84..86
  "RATE_SLOW", "RATE_MED", "RATE_FAST",
  // 87..89
  "PICKUP_NONE", "PICKUP_DRIFT", "PICKUP_ARENA",
  // 90..93
  "SCORE_KILL", "SCORE_GATE", "SCORE_BRICK", "SCORE_PICKUP",
  // 94..95
  "GOAL_12", "GOAL_20",
  // 96..97
  "HP_3", "HP_5",
  // 98..101
  "TWIST_CLASSIC", "TWIST_LOWGRAV", "TWIST_TURBO", "TWIST_CHAOS",
  // 102..103
  "HALT", "NOP",
];

// SNES Joypad Bitmask ($4218)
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

// Playfield Q8.8 Bounds
export const X_MIN = 8 << 8;
export const X_MAX = 232 << 8;
export const Y_MIN = 24 << 8;
export const Y_MAX = 192 << 8;

// Engine B Lookup Tables (Zero-Mul, Zero-Div)
export const HERO_SPD = [
  [0x01a0, 0x01a0, 0x0240, 0x01e0], // SLOW
  [0x0240, 0x0240, 0x0300, 0x0280], // MED
  [0x02e0, 0x02e0, 0x03c0, 0x0340], // FAST
];
export const FLAP_GRAV = [0x002c, 0x0018, 0x0038, 0x0030];
export const FLAP_VEL = [-0x03e0, -0x02e0, -0x0480, -0x0420];
export const PIPE_SPD = [0x0120, 0x0100, 0x01a0, 0x0160];
export const PIPE_GAP = [64, 72, 60, 58];
export const BALL_SPD = [0x01b0, 0x0140, 0x0250, 0x0200];
export const CAR_SPD = [0x0140, 0x0110, 0x01e0, 0x01a0];
export const CAR_SPD_F = [0x01c0, 0x0170, 0x0280, 0x0240];
export const RATE_INT = [
  [68, 72, 50, 48], // SLOW
  [48, 52, 36, 34], // MED
  [34, 38, 26, 24], // FAST
];
export const SHOT_CD = [10, 10, 8, 8];
export const EFIRE_CD = [72, 76, 56, 44];
export const BRICK_X = [32, 76, 120, 164, 208];
export const BRICK_Y = [34, 56];
export const LANE_Y = [88, 124, 160];

// ---------------------------------------------------------------------------
// Integer & Color Helpers
// ---------------------------------------------------------------------------

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

export function toI16(x) {
  const u = x & 0xffff;
  return u >= 32768 ? u - 65536 : u;
}

export function lfsrStep(rng) {
  const lsb = rng & 1;
  let next = (rng >>> 1) & 0xffff;
  if (lsb) next ^= 0xb400;
  return next & 0xffff;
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

export function promptIndex(gameA, gameB, gameC, twist) {
  return ((gameA * N_GAMES + gameB) * N_GAME_C + gameC) * N_TWISTS + twist;
}

export function formatMashup(gameA, gameB, gameC, twist) {
  let base = `${GAME_NAMES[gameA]}+${GAME_NAMES[gameB]}`;
  if (gameC > 0) base += `+${GAME_C_NAMES[gameC]}`;
  return `${base} [${TWIST_NAMES[twist]}]`;
}

export function formatMashupShort(gameA, gameB, gameC, twist) {
  let base = `${GAME_LABELS[gameA]}+${GAME_LABELS[gameB]}`;
  if (gameC > 0) base += `+${GAME_C_LABELS[gameC]}`;
  return twist > 0 ? `${base} · ${TWIST_LABELS[twist]}` : base;
}

export function isOodPrompt(model, pidx) {
  return Boolean((model.oodMask[pidx >> 3] >> (pidx & 7)) & 1);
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
  );
}

export function blendBgr555(c1, c2) {
  return ((c1 & 0x7bde) >> 1) + ((c2 & 0x7bde) >> 1);
}

export function opCategory(op) {
  if (op <= 11) return "pal";
  if (op <= 19) return "forge";
  if (op <= 55) return "part";
  if (op <= 59) return "bg";
  if (op === OP_ART_DONE || op === OP_HALT) return "ctrl";
  if (op <= 68) return "move";
  if (op <= 73) return "tool";
  if (op <= 76) return "world";
  if (op <= 86) return "enemy";
  if (op <= 89) return "pickup";
  if (op <= 93) return "score";
  return "meta";
}

// ---------------------------------------------------------------------------
// Binary Unpacker (mixer_llm.bin, 54,920 bytes)
// ---------------------------------------------------------------------------

function unpackTernaryBlock(u8, dv, offset, rows, cols) {
  const packedBytesPerRow = cols >> 2;
  const wSize = rows * packedBytesPerRow;
  const packed = u8.slice(offset, offset + wSize);
  const weights = new Int8Array(rows * cols);
  let pOff = 0;
  let wOff = 0;
  for (let r = 0; r < rows; r++) {
    for (let cb = 0; cb < packedBytesPerRow; cb++) {
      const byte = u8[offset + pOff++];
      for (let t = 0; t < 4; t++) {
        const code = (byte >> (t * 2)) & 3;
        weights[wOff++] = code === 1 ? 1 : code === 2 ? -1 : 0;
      }
    }
  }
  offset += wSize;
  const bias = new Int8Array(rows);
  for (let r = 0; r < rows; r++) {
    bias[r] = dv.getInt8(offset + r);
  }
  offset += rows;
  const multQ15 = dv.getUint16(offset, true);
  offset += 2;
  return {
    block: { rows, cols, packed, weights, bias, multQ15 },
    nextOffset: offset,
  };
}

export function parseMixerBinary(arrayBuffer) {
  const u8 = new Uint8Array(arrayBuffer);
  if (u8.length !== TOTAL_BYTES) {
    throw new Error(`Unexpected binary size: ${u8.length} (expected ${TOTAL_BYTES})`);
  }
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  if (magic !== "GMIX") {
    throw new Error(`Invalid binary header: ${magic}`);
  }
  const storedCrc = dv.getUint16(0x20, true);

  const oodMask = u8.slice(OFF_OOD_MASK, OFF_OOD_MASK + 126);
  const oodShowcase = [];
  for (let i = 0; i < 16; i++) {
    const off = OFF_OOD_SHOWCASE + i * 4;
    if (u8[off] === 0xff) break;
    oodShowcase.push({
      gameA: u8[off],
      gameB: u8[off + 1],
      gameC: u8[off + 2],
      twist: u8[off + 3],
    });
  }

  const sigmoidLut = u8.slice(0x0100, 0x0200);
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) tanhLut[i] = dv.getInt8(0x0200 + i);
  const expLut = u8.slice(0x0300, 0x0400);
  const sinLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) sinLut[i] = dv.getInt8(0x0400 + i);

  const bgRamps = [];
  let pos = OFF_PALS;
  for (let g = 0; g < N_GAMES; g++) {
    const row = new Uint16Array(8);
    for (let k = 0; k < 8; k++) {
      row[k] = dv.getUint16(pos, true);
      pos += 2;
    }
    bgRamps.push(row);
  }
  const objRamps = [];
  for (let g = 0; g < N_GAMES; g++) {
    const row = new Uint16Array(4);
    for (let k = 0; k < 4; k++) {
      row[k] = dv.getUint16(pos, true);
      pos += 2;
    }
    objRamps.push(row);
  }

  const artParts = [];
  for (let p = 0; p < N_ART_PARTS; p++) {
    artParts.push(u8.slice(OFF_ART_PARTS + p * 64, OFF_ART_PARTS + (p + 1) * 64));
  }

  const emb = [];
  pos = OFF_EMB;
  for (let v = 0; v < VOCAB_SIZE; v++) {
    const row = new Int8Array(D_MODEL);
    for (let d = 0; d < D_MODEL; d++) {
      row[d] = dv.getInt8(pos + d);
    }
    emb.push(row);
    pos += D_MODEL;
  }

  const layers = [];
  pos = OFF_LAYERS;
  for (let l = 0; l < N_LAYERS; l++) {
    const wz = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL);
    pos = wz.nextOffset;
    const wh = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL);
    pos = wh.nextOffset;
    const wo = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL);
    pos = wo.nextOffset;
    const wup = unpackTernaryBlock(u8, dv, pos, D_FF, D_MODEL);
    pos = wup.nextOffset;
    const wdn = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_FF);
    pos = wdn.nextOffset;
    layers.push({
      wZ: wz.block,
      wH: wh.block,
      wO: wo.block,
      wUp: wup.block,
      wDn: wdn.block,
    });
  }

  const head = unpackTernaryBlock(u8, dv, OFF_LM_HEAD, M_OUT, D_MODEL);
  if (head.nextOffset !== TOTAL_BYTES) {
    throw new Error(`Unexpected end offset: ${head.nextOffset}`);
  }

  return {
    totalBytes: TOTAL_BYTES,
    crc16: storedCrc,
    oodMask,
    oodShowcase,
    sigmoidLut,
    tanhLut,
    expLut,
    sinLut,
    bgRamps,
    objRamps,
    artParts,
    emb,
    layers,
    lmHead: head.block,
  };
}

// ---------------------------------------------------------------------------
// Engine A: Pure-Integer 1.58-Bit MinGRU LLM
// ---------------------------------------------------------------------------

function ternaryMatvec(block, vec, out) {
  const { rows, cols, weights, bias, multQ15 } = block;
  let wOff = 0;
  for (let r = 0; r < rows; r++) {
    let acc = 0;
    for (let k = 0; k < cols; k++) {
      const w = weights[wOff++];
      if (w === 1) acc += vec[k];
      else if (w === -1) acc -= vec[k];
    }
    const val = (acc * multQ15) >> 15;
    out[r] = clampI8(val + bias[r]);
  }
  return out;
}

export function stepLayers(model, tok, h) {
  const x = new Int8Array(model.emb[tok]);
  const zPre = new Int8Array(D_MODEL);
  const hPre = new Int8Array(D_MODEL);
  const oVec = new Int8Array(D_MODEL);
  const upVec = new Int8Array(D_FF);
  const tmp = new Int8Array(D_FF);
  const dnVec = new Int8Array(D_MODEL);

  const sig = model.sigmoidLut;
  const tan = model.tanhLut;

  for (let l = 0; l < N_LAYERS; l++) {
    const lyr = model.layers[l];
    ternaryMatvec(lyr.wZ, x, zPre);
    ternaryMatvec(lyr.wH, x, hPre);
    const hl = h[l];
    for (let i = 0; i < D_MODEL; i++) {
      const zU8 = sig[zPre[i] + 128];
      const htI8 = tan[hPre[i] + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }
    ternaryMatvec(lyr.wO, hl, oVec);
    for (let j = 0; j < D_MODEL; j++) {
      x[j] = clampI8(x[j] + oVec[j]);
    }
    ternaryMatvec(lyr.wUp, x, upVec);
    for (let j = 0; j < D_FF; j++) {
      tmp[j] = upVec[j] > 0 ? upVec[j] : 0;
    }
    ternaryMatvec(lyr.wDn, tmp, dnVec);
    for (let j = 0; j < D_MODEL; j++) {
      x[j] = clampI8(x[j] + dnVec[j]);
    }
  }
  return x;
}

export function stepToken(model, tok, h) {
  const x = stepLayers(model, tok, h);
  const logits = new Int8Array(M_OUT);
  return ternaryMatvec(model.lmHead, x, logits);
}

/**
 * Create a steppable Engine A LLM session for live streaming / animation or
 * instant completion.
 */
export function createLlmSession(model, gameA, gameB, gameC, twist, seedU16) {
  const h = [
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
  ];
  const pidx = promptIndex(gameA, gameB, gameC, twist);
  let rng = ((seedU16 & 0xffff) ^ (((pidx + 1) * 0x9e37) & 0xffff)) & 0xffff;
  if (rng === 0) rng = 0xace1;

  // 3-token prompt prefill (skip LM_HEAD)
  stepLayers(model, TOK_A_BASE + gameA, h);
  stepLayers(model, TOK_B_BASE + gameB, h);
  stepLayers(model, TOK_C_BASE + gameC, h);

  return {
    model,
    gameA,
    gameB,
    gameC,
    twist,
    seedU16: seedU16 & 0xffff,
    pidx,
    isOod: isOodPrompt(model, pidx),
    h,
    rng,
    tok: TOK_T_BASE + twist,
    step: 0,
    prog: [],
    done: false,
    lastTopK: null,
  };
}

export function stepLlmSession(session) {
  if (session.done) return null;
  const { model, h } = session;
  if (session.step === MAX_LEN - 1) {
    session.prog.push(OP_HALT);
    session.step += 1;
    session.done = true;
    session.lastTopK = { topTok: [OP_HALT], topVal: [127], weights: [31], chosen: OP_HALT };
    return OP_HALT;
  }

  const logits = stepToken(model, session.tok, h);
  logits[OP_NOP] = -128;
  if (session.step < MIN_LEN) {
    logits[OP_HALT] = -128;
  }

  // Top-8 selection (ascending v, strict >, lower token ID wins ties)
  const topTok = new Int16Array(TOP_K).fill(-1);
  const topVal = new Int16Array(TOP_K).fill(-129);
  for (let v = 0; v < M_OUT; v++) {
    const lv = logits[v];
    if (lv > topVal[TOP_K - 1]) {
      let pos = TOP_K - 1;
      while (pos > 0 && lv > topVal[pos - 1]) {
        topVal[pos] = topVal[pos - 1];
        topTok[pos] = topTok[pos - 1];
        pos--;
      }
      topVal[pos] = lv;
      topTok[pos] = v;
    }
  }

  const w = new Uint16Array(TOP_K);
  let sumW = 0;
  for (let i = 0; i < TOP_K; i++) {
    const diff = topVal[0] - topVal[i];
    w[i] = model.expLut[diff > 255 ? 255 : diff];
    sumW += w[i];
  }

  session.rng = lfsrStep(session.rng);
  const thresh = ((session.rng & 0xff) * sumW) >> 8;
  let cum = 0;
  let chosen = topTok[0];
  for (let i = 0; i < TOP_K; i++) {
    cum += w[i];
    if (cum > thresh) {
      chosen = topTok[i];
      break;
    }
  }

  session.prog.push(chosen);
  session.step += 1;
  session.lastTopK = {
    topTok: Array.from(topTok),
    topVal: Array.from(topVal),
    weights: Array.from(w),
    sumW,
    thresh,
    chosen,
  };

  if (chosen === OP_HALT) {
    session.done = true;
  } else {
    session.tok = chosen;
  }
  return chosen;
}

export function generateProgram(model, gameA, gameB, gameC, twist, seedU16) {
  const session = createLlmSession(model, gameA, gameB, gameC, twist, seedU16);
  while (!session.done) {
    stepLlmSession(session);
  }
  return {
    prog: session.prog,
    rngAfter: session.rng,
    promptIdx: session.pidx,
    isOod: session.isOod,
    h: session.h,
  };
}

// ---------------------------------------------------------------------------
// AI Palette Fusion & Art Forge
// ---------------------------------------------------------------------------

export function fusePalettes(palA, palB, bgRamps, objRamps) {
  const pa = ((palA % N_GAMES) + N_GAMES) % N_GAMES;
  const pb = ((palB % N_GAMES) + N_GAMES) % N_GAMES;
  const bgPal = new Uint16Array(16);
  for (let i = 0; i < 8; i++) {
    bgPal[i] = bgRamps[pa][i];
    bgPal[8 + i] = bgRamps[pb][i];
  }
  const ra = objRamps[pa];
  const rb = objRamps[pb];
  const objPal = new Uint16Array([
    0x0000,
    0x0842,
    ra[0], ra[1], ra[2],
    rb[0], rb[1], rb[2],
    blendBgr555(ra[0], rb[0]),
    blendBgr555(ra[1], rb[1]),
    blendBgr555(ra[2], rb[2]),
    ra[3], rb[3], blendBgr555(rb[3], 0x7fff),
    0x5efb,
    0x7fff,
  ]);
  return { bgPal, objPal };
}

export function stampPartOntoCanvas(canvas, partBytes, ramp) {
  const base = 2 + (ramp & 3) * 3;
  for (let y = 0; y < 16; y++) {
    const rowOff = y * 4;
    const y16 = y * 16;
    for (let x = 0; x < 16; x++) {
      const p2 = (partBytes[rowOff + (x >> 2)] >> ((x & 3) << 1)) & 3;
      if (p2 !== 0) {
        canvas[y16 + x] = base + (p2 - 1);
      }
    }
  }
}

export function applyAutoOutline(canvas) {
  for (let i = 0; i < 256; i++) {
    if (canvas[i] === 1) canvas[i] = 0;
  }
  for (let y = 0; y < 16; y++) {
    const y16 = y * 16;
    for (let x = 0; x < 16; x++) {
      const idx = y16 + x;
      if (canvas[idx] === 0) {
        let hit = false;
        if (x > 0 && canvas[idx - 1] >= 2) hit = true;
        else if (x < 15 && canvas[idx + 1] >= 2) hit = true;
        else if (y > 0 && canvas[idx - 16] >= 2) hit = true;
        else if (y < 15 && canvas[idx + 16] >= 2) hit = true;
        if (hit) canvas[idx] = 1;
      }
    }
  }
}

export function packCanvasToSnes4bpp(canvas) {
  const out = new Uint8Array(128);
  const tileCoords = [[0, 0], [8, 0], [0, 8], [8, 8]];
  for (let t = 0; t < 4; t++) {
    const [tx, ty] = tileCoords[t];
    const tOff = t * 32;
    for (let ry = 0; ry < 8; ry++) {
      let bp0 = 0;
      let bp1 = 0;
      let bp2 = 0;
      let bp3 = 0;
      const y16 = (ty + ry) * 16;
      for (let rx = 0; rx < 8; rx++) {
        const px = canvas[y16 + tx + rx] & 0x0f;
        const bit = 1 << (7 - rx);
        if (px & 1) bp0 |= bit;
        if (px & 2) bp1 |= bit;
        if (px & 4) bp2 |= bit;
        if (px & 8) bp3 |= bit;
      }
      out[tOff + ry * 2] = bp0;
      out[tOff + ry * 2 + 1] = bp1;
      out[tOff + 16 + ry * 2] = bp2;
      out[tOff + 16 + ry * 2 + 1] = bp3;
    }
  }
  return out;
}

export function compileAndForge(prog, model, { applyDefaults = true } = {}) {
  const cfg = {
    palA: 0,
    palB: 1,
    bg: 0,
    move: 2, // FREE4
    spd: 1, // MED
    tools: 0,
    worldMask: 0,
    enemy: 0,
    efire: 0,
    rate: 1,
    pickup: 0,
    scoreMask: 0,
    goal: 12,
    hpMax: 5,
    twist: 0,
  };

  const canvases = [
    new Uint8Array(256),
    new Uint8Array(256),
    new Uint8Array(256),
    new Uint8Array(256),
  ];
  const slotLayers = [[], [], [], []];
  let curSlot = 0;
  let curRamp = 0;

  for (let i = 0; i < prog.length; i++) {
    const op = prog[i];
    if (op === OP_HALT) break;
    if (op >= 0 && op <= 5) {
      cfg.palA = op;
    } else if (op >= 6 && op <= 11) {
      cfg.palB = op - 6;
    } else if (op >= 12 && op <= 15) {
      curSlot = op - 12;
    } else if (op >= 16 && op <= 19) {
      curRamp = op - 16;
    } else if (op >= 20 && op <= 55) {
      const partId = op - 20;
      stampPartOntoCanvas(canvases[curSlot], model.artParts[partId], curRamp);
      slotLayers[curSlot].push({ op, name: OP_NAMES[op], partId, ramp: curRamp });
    } else if (op >= 56 && op <= 59) {
      cfg.bg = op - 56;
    } else if (op === OP_ART_DONE) {
      // divider
    } else if (op >= 61 && op <= 65) {
      cfg.move = op - 61;
    } else if (op >= 66 && op <= 68) {
      cfg.spd = op - 66;
    } else if (op >= 69 && op <= 73) {
      cfg.tools |= 1 << (op - 69);
    } else if (op >= 74 && op <= 76) {
      cfg.worldMask |= 1 << (op - 74);
    } else if (op >= 77 && op <= 80) {
      cfg.enemy = op - 77;
    } else if (op >= 81 && op <= 83) {
      cfg.efire = op - 81;
    } else if (op >= 84 && op <= 86) {
      cfg.rate = op - 84;
    } else if (op >= 87 && op <= 89) {
      cfg.pickup = op - 87;
    } else if (op >= 90 && op <= 93) {
      cfg.scoreMask |= 1 << (op - 90);
    } else if (op === 94) {
      cfg.goal = 12;
    } else if (op === 95) {
      cfg.goal = 20;
    } else if (op === 96) {
      cfg.hpMax = 3;
    } else if (op === 97) {
      cfg.hpMax = 5;
    } else if (op >= 98 && op <= 101) {
      cfg.twist = op - 98;
    }
  }

  // Safety guards (SPEC.md 3.3)
  if (cfg.worldMask === 0 && cfg.enemy === 0 && cfg.pickup === 0) {
    cfg.enemy = 1;
  }
  if (cfg.tools === 0 && (cfg.enemy !== 0 || (cfg.worldMask & 2) !== 0)) {
    cfg.tools = 1;
  }
  if (cfg.scoreMask === 0) {
    cfg.scoreMask = 0x0f;
  }

  const defaults = [0, 12, 20, 26];
  const tiles4bpp = new Uint8Array(512);
  for (let s = 0; s < 4; s++) {
    if (applyDefaults) {
      let hasAny = false;
      for (let i = 0; i < 256; i++) {
        if (canvases[s][i] !== 0) {
          hasAny = true;
          break;
        }
      }
      if (!hasAny) {
        stampPartOntoCanvas(canvases[s], model.artParts[defaults[s]], s & 3);
      }
    }
    applyAutoOutline(canvases[s]);
    tiles4bpp.set(packCanvasToSnes4bpp(canvases[s]), s * 128);
  }

  const { bgPal, objPal } = fusePalettes(cfg.palA, cfg.palB, model.bgRamps, model.objRamps);
  return { cfg, canvases, slotLayers, tiles4bpp, bgPal, objPal };
}

// ---------------------------------------------------------------------------
// Engine B: Deterministic 60 FPS Multi-Mechanic Runtime
// ---------------------------------------------------------------------------

function randX192(r) {
  let v = r & 0xff;
  if (v >= 192) v -= 192;
  return 24 + v;
}

function randY128(r) {
  return 44 + (r & 0x7f);
}

function octantVel(dx, dy, cardSpd, diagSpd, defVy) {
  const adx = dx < 0 ? -dx : dx;
  const ady = dy < 0 ? -dy : dy;
  if (adx === 0 && ady === 0) return [0, defVy];
  if (adx > (ady << 1)) return [dx >= 0 ? cardSpd : -cardSpd, 0];
  if (ady > (adx << 1)) return [0, dy >= 0 ? cardSpd : -cardSpd];
  return [dx >= 0 ? diagSpd : -diagSpd, dy >= 0 ? diagSpd : -diagSpd];
}

export class MixerSim {
  constructor(cfg, promptIdx, seedU16, sinLut) {
    this.cfg = cfg;
    this.promptIdx = promptIdx;
    this.seedU16 = seedU16 & 0xffff;
    this.sinLut = sinLut;
    this.particles = []; // cosmetic sparks/explosions (never alters stateBytes)
    this.firedOps = new Set(); // tracks triggered rule opcodes for live inspector
    this.ruleTimers = new Map(); // op -> remaining highlight frames
    this.reset();
  }

  _nextRng() {
    this.gameRng = lfsrStep(this.gameRng);
    return this.gameRng;
  }

  _markRule(op) {
    this.lastRuleOp = op;
    this.ruleFlash = 20;
    this.firedOps.add(op);
    this.ruleTimers.set(op, 28);
  }

  _pulseOp(op) {
    this.firedOps.add(op);
    this.ruleTimers.set(op, 14);
  }

  _spawnBurst(x, y, kind = 0) {
    if (this.particles.length >= 24) this.particles.shift();
    this.particles.push({ x, y, ttl: 12, kind });
  }

  reset() {
    const cfg = this.cfg;
    this.gameRng =
      ((this.seedU16 ^ (((this.promptIdx + 1) * 0x5a3d) & 0xffff)) ^ 0xa55a) & 0xffff;
    if (this.gameRng === 0) this.gameRng = 0xbeef;

    this.frame = 0;
    this.score = 0;
    this.hp = cfg.hpMax;
    this.status = 0; // 0=PLAY, 1=WIN, 2=LOSE
    this.invuln = 0;
    this.shotCd = 0;
    this.shieldTimer = 0;
    this.shieldCd = 0;
    this.hopCd = 0;
    this.frogCrossed = 0;
    this.prevPad = 0;
    this.lastRuleOp = 0xff;
    this.ruleFlash = 0;
    this.pVx = 0;
    this.pVy = 0;
    this.particles = [];
    this.firedOps = new Set();
    this.ruleTimers = new Map();

    if (cfg.move === 0) {
      this.pX = 56 << 8;
      this.pY = 104 << 8;
    } else if (cfg.move === 1) {
      this.pX = 120 << 8;
      this.pY = 186 << 8;
    } else if (cfg.move === 2) {
      this.pX = 120 << 8;
      this.pY = 136 << 8;
    } else if (cfg.move === 3) {
      this.pX = 120 << 8;
      this.pY = 184 << 8;
    } else {
      this.pX = 120 << 8;
      this.pY = 128 << 8;
    }

    this.ents = Array.from({ length: 6 }, () => ({
      x: 0, y: 0, vx: 0, vy: 0, age: 0, fireCd: 0, active: 0,
    }));
    this.pbuls = Array.from({ length: 6 }, () => ({
      x: 0, y: 0, vx: 0, vy: 0, active: 0,
    }));
    this.ebuls = Array.from({ length: 8 }, () => ({
      x: 0, y: 0, vx: 0, vy: 0, active: 0,
    }));

    if (cfg.worldMask & 1) {
      this.pipes = [
        { x: 136 << 8, gapY: 96, scored: 0, active: 1 },
        { x: 236 << 8, gapY: 116, scored: 0, active: 1 },
      ];
    } else {
      this.pipes = [
        { x: 0, gapY: 96, scored: 0, active: 0 },
        { x: 0, gapY: 96, scored: 0, active: 0 },
      ];
    }

    this.bricks = new Uint8Array(10);
    if (cfg.worldMask & 2) this.bricks.fill(1);

    if (cfg.worldMask & 4) {
      const sp = CAR_SPD[cfg.twist];
      const spf = CAR_SPD_F[cfg.twist];
      this.cars = [
        { x: 24 << 8, vx: sp, active: 1 },
        { x: 152 << 8, vx: sp, active: 1 },
        { x: 64 << 8, vx: -spf, active: 1 },
        { x: 192 << 8, vx: -spf, active: 1 },
        { x: 100 << 8, vx: sp, active: 1 },
        { x: 220 << 8, vx: sp, active: 1 },
      ];
    } else {
      this.cars = Array.from({ length: 6 }, () => ({ x: 0, vx: 0, active: 0 }));
    }

    if (cfg.tools & 4) {
      const bs = BALL_SPD[cfg.twist];
      this.balls = [
        { x: 120 << 8, y: 104 << 8, vx: bs, vy: bs, active: 1 },
        cfg.twist === 3
          ? { x: 136 << 8, y: 92 << 8, vx: -bs, vy: bs, active: 1 }
          : { x: 0, y: 0, vx: 0, vy: 0, active: 0 },
      ];
    } else {
      this.balls = [
        { x: 0, y: 0, vx: 0, vy: 0, active: 0 },
        { x: 0, y: 0, vx: 0, vy: 0, active: 0 },
      ];
    }

    if (cfg.tools & 8) {
      this.trailLen = 4;
      this.trailCd = 0;
      this.trail = Array.from({ length: 8 }, () => [this.pX, this.pY]);
    } else {
      this.trailLen = 0;
      this.trailCd = 0;
      this.trail = Array.from({ length: 8 }, () => [0, 0]);
    }

    this.spawnTimer = cfg.enemy !== 0 ? 18 : 0xffff;

    this.pickups = [
      { x: 0, y: 0, vx: 0, vy: 0, active: 0 },
      { x: 0, y: 0, vx: 0, vy: 0, active: 0 },
    ];
    if (cfg.pickup === 2) {
      this.pickupTimer = 0xffff;
      for (const pk of this.pickups) {
        const rx = this._nextRng();
        const ry = this._nextRng();
        pk.x = randX192(rx) << 8;
        pk.y = randY128(ry) << 8;
        pk.vx = 0;
        pk.vy = 0;
        pk.active = 1;
      }
    } else if (cfg.pickup === 1) {
      this.pickupTimer = 32;
    } else {
      this.pickupTimer = 0xffff;
    }
  }

  _spawnPbul(x, y, vx, vy) {
    for (const b of this.pbuls) {
      if (b.active === 0) {
        b.x = x & 0xffff;
        b.y = y & 0xffff;
        b.vx = vx;
        b.vy = vy;
        b.active = 1;
        return;
      }
    }
  }

  _spawnEbul(x, y, vx, vy) {
    for (const b of this.ebuls) {
      if (b.active === 0) {
        b.x = x & 0xffff;
        b.y = y & 0xffff;
        b.vx = vx;
        b.vy = vy;
        b.active = 1;
        return;
      }
    }
  }

  _hurtHero() {
    if (this.shieldTimer === 0 && this.invuln === 0) {
      this.hp = Math.max(0, this.hp - 1);
      this.invuln = 45;
      this._spawnBurst((this.pX >> 8) + 8, (this.pY >> 8) + 8, 2);
    }
  }

  stepFrame(pad) {
    // Update cosmetic particles & rule highlight timers even after win/lose
    for (let i = this.particles.length - 1; i >= 0; i--) {
      this.particles[i].ttl--;
      if (this.particles[i].ttl <= 0) this.particles.splice(i, 1);
    }
    for (const [op, rem] of this.ruleTimers.entries()) {
      if (rem <= 1) this.ruleTimers.delete(op);
      else this.ruleTimers.set(op, rem - 1);
    }

    pad &= 0xffff;
    if (this.status !== 0) {
      this.prevPad = pad;
      return;
    }

    const cfg = this.cfg;
    const tw = cfg.twist;
    const pressed = pad & (~this.prevPad & 0xffff);
    this.prevPad = pad;

    // 1. Frame & Timers
    this.frame = (this.frame + 1) & 0xffff;
    if (this.invuln > 0) this.invuln--;
    if (this.shotCd > 0) this.shotCd--;
    if (this.shieldTimer > 0) this.shieldTimer--;
    if (this.shieldCd > 0) this.shieldCd--;
    if (this.hopCd > 0) this.hopCd--;
    if (this.ruleFlash > 0) this.ruleFlash--;

    // 2. Hero Movement
    let spd = HERO_SPD[cfg.spd][tw];
    if (this.shieldTimer > 0) spd += 0x00c0;

    if (cfg.move === 0) {
      // MOVE_FLAP
      const dx = (pad & BTN_RIGHT ? spd >> 1 : 0) - (pad & BTN_LEFT ? spd >> 1 : 0);
      this.pX = Math.max(16 << 8, Math.min(224 << 8, (this.pX + dx) & 0xffff));
      if ((pressed & (BTN_UP | BTN_B)) !== 0) {
        this.pVy = FLAP_VEL[tw];
        this._pulseOp(61);
      }
      this.pVy = Math.min(0x0480, this.pVy + FLAP_GRAV[tw]);
      this.pY = (this.pY + this.pVy) & 0xffff;
      if (this.pY < Y_MIN || this.pY >= 0xe000) {
        this.pY = Y_MIN;
        this.pVy = 0;
      } else if (this.pY > Y_MAX) {
        this.pY = Y_MAX;
        this.pVy = 0;
      }
    } else if (cfg.move === 1) {
      // MOVE_HORIZ
      const dx = (pad & BTN_RIGHT ? spd : 0) - (pad & BTN_LEFT ? spd : 0);
      const dy = (pad & BTN_DOWN ? spd >> 1 : 0) - (pad & BTN_UP ? spd >> 1 : 0);
      if (dx !== 0 || dy !== 0) this._pulseOp(62);
      this.pX = Math.max(X_MIN, Math.min(X_MAX, (this.pX + dx) & 0xffff));
      this.pY = Math.max(168 << 8, Math.min(Y_MAX, (this.pY + dy) & 0xffff));
    } else if (cfg.move === 2) {
      // MOVE_FREE4
      const dx = (pad & BTN_RIGHT ? spd : 0) - (pad & BTN_LEFT ? spd : 0);
      const dy = (pad & BTN_DOWN ? spd : 0) - (pad & BTN_UP ? spd : 0);
      if (dx !== 0 || dy !== 0) this._pulseOp(63);
      this.pX = Math.max(X_MIN, Math.min(X_MAX, (this.pX + dx) & 0xffff));
      this.pY = Math.max(Y_MIN, Math.min(Y_MAX, (this.pY + dy) & 0xffff));
    } else if (cfg.move === 3) {
      // MOVE_LANE_HOP
      const dx = (pad & BTN_RIGHT ? spd : 0) - (pad & BTN_LEFT ? spd : 0);
      this.pX = Math.max(X_MIN, Math.min(X_MAX, (this.pX + dx) & 0xffff));
      if (this.hopCd === 0) {
        if (pad & BTN_UP) {
          this.pY = Math.max(Y_MIN, this.pY - (24 << 8));
          this.hopCd = 10;
          this._pulseOp(64);
        } else if (pad & BTN_DOWN) {
          this.pY = Math.min(Y_MAX, this.pY + (24 << 8));
          this.hopCd = 10;
          this._pulseOp(64);
        }
      }
      if ((cfg.worldMask & 4) !== 0) {
        if (this.pY <= (40 << 8) && this.frogCrossed === 0) {
          this.frogCrossed = 1;
          this.score += 2;
          this._markRule(91);
          this._spawnBurst((this.pX >> 8) + 8, (this.pY >> 8) + 8, 1);
        } else if (this.pY >= (168 << 8)) {
          this.frogCrossed = 0;
        }
      }
    } else {
      // MOVE_DRIFT
      const acc = tw === 2 ? 0x0058 : 0x0040;
      if (pad & BTN_RIGHT) { this.pVx += acc; this._pulseOp(65); }
      if (pad & BTN_LEFT) { this.pVx -= acc; this._pulseOp(65); }
      if (pad & BTN_DOWN) { this.pVy += acc; this._pulseOp(65); }
      if (pad & BTN_UP) { this.pVy -= acc; this._pulseOp(65); }
      const sh = tw === 1 ? 5 : 4;
      this.pVx -= this.pVx >> sh;
      this.pVy -= this.pVy >> sh;
      this.pVx = Math.max(-spd, Math.min(spd, this.pVx));
      this.pVy = Math.max(-spd, Math.min(spd, this.pVy));
      this.pX = (this.pX + this.pVx) & 0xffff;
      this.pY = (this.pY + this.pVy) & 0xffff;
      if (this.pX < X_MIN || this.pX >= 0xf800) this.pX = X_MAX;
      else if (this.pX > X_MAX) this.pX = X_MIN;
      if (this.pY < Y_MIN || this.pY >= 0xe800) this.pY = Y_MAX;
      else if (this.pY > Y_MAX) this.pY = Y_MIN;
    }

    // 3. Hero Active Tools
    const fireHeld = (pad & BTN_Y) !== 0 || (cfg.move !== 0 && (pad & BTN_B) !== 0);
    const fireEdge = (pressed & BTN_Y) !== 0 || (cfg.move !== 0 && (pressed & BTN_B) !== 0);

    if ((cfg.tools & 3) !== 0 && fireHeld && this.shotCd === 0) {
      if (cfg.tools & 1) {
        this._spawnPbul(this.pX + 0x0400, this.pY - 0x0400, 0, -0x0480);
        this._pulseOp(69);
      }
      if (cfg.tools & 2) {
        this._pulseOp(70);
        if (cfg.move === 0) {
          this._spawnPbul(this.pX + 0x0c00, this.pY + 0x0400, 0x0480, 0);
        } else {
          const px = this.pX >> 8;
          const py = this.pY >> 8;
          let bestD = 9999;
          let bestE = null;
          for (const e of this.ents) {
            if (e.active) {
              const d = Math.abs((e.x >> 8) - px) + Math.abs((e.y >> 8) - py);
              if (d < bestD) {
                bestD = d;
                bestE = e;
              }
            }
          }
          let vx = 0;
          let vy = -0x0440;
          if (bestE !== null) {
            [vx, vy] = octantVel((bestE.x >> 8) - px, (bestE.y >> 8) - py, 0x0440, 0x0300, -0x0440);
          }
          this._spawnPbul(this.pX + 0x0400, this.pY + 0x0400, vx, vy);
        }
      }
      this.shotCd = SHOT_CD[tw];
    }

    if ((cfg.tools & 16) !== 0 && fireEdge && this.shieldCd === 0) {
      this.shieldTimer = 24;
      this.shieldCd = 64;
      this._pulseOp(73);
    }

    if ((cfg.tools & 8) !== 0) {
      if (cfg.move === 0) {
        const ps = PIPE_SPD[tw];
        for (let k = 0; k < this.trailLen; k++) {
          const nx = this.trail[k][0] - ps;
          this.trail[k][0] = nx < X_MIN ? X_MIN : nx;
        }
      }
      if (this.trailCd > 0) this.trailCd--;
      if (this.trailCd === 0) {
        const dMan =
          Math.abs((this.pX >> 8) - (this.trail[0][0] >> 8)) +
          Math.abs((this.pY >> 8) - (this.trail[0][1] >> 8));
        if (dMan >= 5 || cfg.move === 0) {
          for (let k = 7; k >= 1; k--) {
            this.trail[k][0] = this.trail[k - 1][0];
            this.trail[k][1] = this.trail[k - 1][1];
          }
          this.trail[0][0] = this.pX;
          this.trail[0][1] = this.pY;
          this.trailCd = 4;
        }
      }
    }

    // 4. World Obstacles
    if (cfg.worldMask & 1) {
      const ps = PIPE_SPD[tw];
      for (const pipe of this.pipes) {
        pipe.x = (pipe.x - ps) & 0xffff;
        if (pipe.x < 0x0400 || pipe.x >= 0xf000) {
          pipe.x = 238 << 8;
          pipe.gapY = 64 + (this._nextRng() & 0x3f);
          pipe.scored = 0;
        }
        if (pipe.scored === 0 && (pipe.x >> 8) + 16 < (this.pX >> 8)) {
          pipe.scored = 1;
          this.score += 1;
          this._markRule(91);
          this._pulseOp(74);
        }
      }
    }

    if (cfg.worldMask & 4) {
      for (const car of this.cars) {
        car.x = (car.x + car.vx) & 0xffff;
        if (car.vx > 0 && car.x > (240 << 8)) {
          car.x = 8 << 8;
        } else if (car.vx < 0 && (car.x < (8 << 8) || car.x >= 0xf000)) {
          car.x = 240 << 8;
        }
      }
    }

    // 5. Bouncing Energy Balls
    if (cfg.tools & 4) {
      const px = this.pX >> 8;
      const py = this.pY >> 8;
      const bs = BALL_SPD[tw];
      for (const ball of this.balls) {
        if (ball.active === 0) continue;
        ball.x = (ball.x + ball.vx) & 0xffff;
        ball.y = (ball.y + ball.vy) & 0xffff;
        if (ball.x < X_MIN || ball.x >= 0xf800) {
          ball.x = X_MIN;
          ball.vx = Math.abs(ball.vx);
        } else if (ball.x > X_MAX) {
          ball.x = X_MAX;
          ball.vx = -Math.abs(ball.vx);
        }
        if (ball.y < Y_MIN || ball.y >= 0xe800) {
          ball.y = Y_MIN;
          ball.vy = Math.abs(ball.vy);
        }
        if (ball.y > Y_MAX) {
          ball.y = Y_MAX;
          ball.vy = -Math.abs(ball.vy);
        }
        const bx = ball.x >> 8;
        const by = ball.y >> 8;
        if (Math.abs(bx - px) < 16 && Math.abs(by - py) < 14 && ball.vy > 0) {
          ball.vy = -bs;
          let nvx = Math.max(-0x0280, Math.min(0x0280, (bx - px) << 4));
          if (nvx === 0) nvx = (this.frame & 1) === 0 ? bs : -bs;
          ball.vx = nvx;
          ball.y = Math.max(Y_MIN, this.pY - (12 << 8));
          this._pulseOp(71);
          if ((cfg.worldMask & 2) === 0 && cfg.enemy === 0) {
            this.score += 1;
            this._markRule(92);
          }
        }
      }
    }

    // 6. Enemy & Pickup Spawners
    if (cfg.enemy !== 0) {
      this.spawnTimer--;
      if (this.spawnTimer === 0) {
        this.spawnTimer = RATE_INT[cfg.rate][tw];
        let nAct = 0;
        for (const e of this.ents) if (e.active) nAct++;
        if (nAct < 5) {
          for (const e of this.ents) {
            if (e.active === 0) {
              const r = this._nextRng();
              if (cfg.enemy === 1) {
                if (cfg.move === 0) {
                  e.x = 232 << 8;
                  e.y = randY128(r) << 8;
                  e.vx = -PIPE_SPD[tw];
                  e.vy = 0;
                } else {
                  e.x = randX192(r) << 8;
                  e.y = 26 << 8;
                  e.vx = 0;
                  e.vy = tw >= 2 ? 0x0180 : 0x0120;
                }
              } else if (cfg.enemy === 2) {
                const side = (r >> 8) & 3;
                if (side === 0) { e.x = randX192(r) << 8; e.y = 26 << 8; }
                else if (side === 1) { e.x = randX192(r) << 8; e.y = 190 << 8; }
                else if (side === 2) { e.x = 10 << 8; e.y = randY128(r) << 8; }
                else { e.x = 230 << 8; e.y = randY128(r) << 8; }
                const ms = tw >= 2 ? 0x01a0 : 0x0130;
                e.vx = (r & 0x0400) === 0 ? ms : -ms;
                e.vy = (r & 0x0800) === 0 ? ms : -ms;
              } else {
                if (cfg.move === 0) {
                  e.x = 232 << 8;
                  e.y = randY128(r) << 8;
                } else {
                  e.x = randX192(r) << 8;
                  e.y = 26 << 8;
                }
                e.vx = 0;
                e.vy = 0;
              }
              e.active = 1;
              e.age = 0;
              e.fireCd = 36 + ((r >> 8) & 0x1f);
              this._pulseOp(77 + cfg.enemy);
              break;
            }
          }
        }
      }
    }

    if (cfg.pickup === 1) {
      this.pickupTimer--;
      if (this.pickupTimer === 0) {
        this.pickupTimer = 76;
        for (const pk of this.pickups) {
          if (pk.active === 0) {
            const r = this._nextRng();
            if (cfg.move === 0) {
              pk.x = 232 << 8;
              pk.y = randY128(r) << 8;
              pk.vx = -PIPE_SPD[tw];
              pk.vy = 0;
            } else {
              pk.x = randX192(r) << 8;
              pk.y = 26 << 8;
              pk.vx = 0;
              pk.vy = 0x0100;
            }
            pk.active = 1;
            break;
          }
        }
      }
    }

    // 7. Update Bullets, Pickups & Enemies
    for (const b of this.pbuls) {
      if (b.active) {
        b.x = (b.x + b.vx) & 0xffff;
        b.y = (b.y + b.vy) & 0xffff;
        const bx = b.x >> 8;
        const by = b.y >> 8;
        if (bx < 6 || bx > 242 || by < 20 || by > 204) b.active = 0;
      }
    }

    for (const b of this.ebuls) {
      if (b.active) {
        b.x = (b.x + b.vx) & 0xffff;
        b.y = (b.y + b.vy) & 0xffff;
        const bx = b.x >> 8;
        const by = b.y >> 8;
        if (bx < 6 || bx > 242 || by < 20 || by > 204) b.active = 0;
      }
    }

    if (cfg.pickup === 1) {
      for (const pk of this.pickups) {
        if (pk.active) {
          pk.x = (pk.x + pk.vx) & 0xffff;
          pk.y = (pk.y + pk.vy) & 0xffff;
          const pkx = pk.x >> 8;
          const pky = pk.y >> 8;
          if (pkx < 6 || pkx > 242 || pky < 20 || pky > 204) pk.active = 0;
        }
      }
    }

    const effEfire = cfg.efire !== 0 ? cfg.efire : tw === 3 ? 1 : 0;
    for (const e of this.ents) {
      if (e.active === 0) continue;
      e.age = (e.age + 1) & 0xffff;
      if (cfg.enemy === 1) {
        const wave = this.sinLut[(e.age << 2) & 0xff];
        if (cfg.move === 0) {
          e.x = (e.x + e.vx) & 0xffff;
          e.y = Math.max(Y_MIN, Math.min(Y_MAX, (e.y + (wave << 1)) & 0xffff));
        } else {
          e.x = Math.max(X_MIN, Math.min(X_MAX, (e.x + (wave << 1)) & 0xffff));
          e.y = (e.y + e.vy) & 0xffff;
        }
      } else if (cfg.enemy === 2) {
        e.x = (e.x + e.vx) & 0xffff;
        e.y = (e.y + e.vy) & 0xffff;
        if (e.x < X_MIN || e.x >= 0xf800) { e.x = X_MIN; e.vx = Math.abs(e.vx); }
        else if (e.x > X_MAX) { e.x = X_MAX; e.vx = -Math.abs(e.vx); }
        if (e.y < Y_MIN || e.y >= 0xe800) { e.y = Y_MIN; e.vy = Math.abs(e.vy); }
        else if (e.y > Y_MAX) { e.y = Y_MAX; e.vy = -Math.abs(e.vy); }
      } else {
        const ds = tw >= 2 ? 0x0130 : 0x00f0;
        const dd = tw >= 2 ? 0x00d8 : 0x00a8;
        const [vx, vy] = octantVel((this.pX >> 8) - (e.x >> 8), (this.pY >> 8) - (e.y >> 8), ds, dd, ds);
        e.vx = vx;
        e.vy = vy;
        e.x = (e.x + vx) & 0xffff;
        e.y = (e.y + vy) & 0xffff;
      }

      const ex = e.x >> 8;
      const ey = e.y >> 8;
      if (cfg.enemy !== 2 && (ex < 6 || ex > 240 || ey < 18 || ey > 200)) {
        e.active = 0;
        continue;
      }

      if (effEfire !== 0) {
        if (e.fireCd > 0) e.fireCd--;
        if (e.fireCd === 0) {
          e.fireCd = EFIRE_CD[tw];
          const bx0 = (e.x + 0x0400) & 0xffff;
          const by0 = (e.y + 0x0400) & 0xffff;
          if (effEfire === 1) {
            if (cfg.move === 0) this._spawnEbul(bx0, by0, -0x0220, 0);
            else this._spawnEbul(bx0, by0, 0, 0x0220);
          } else {
            const [vx, vy] = octantVel((this.pX >> 8) - ex, (this.pY >> 8) - ey, 0x0220, 0x0180, 0x0220);
            this._spawnEbul(bx0, by0, vx, vy);
          }
          if (cfg.efire > 0) this._pulseOp(81 + cfg.efire);
        }
      }
    }

    // 8. Collisions (Exact Sequential Order)
    // 8a. Player bullets vs bricks, ents, cars
    for (const b of this.pbuls) {
      if (b.active === 0) continue;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      let hit = false;
      if (cfg.worldMask & 2) {
        for (let bi = 0; bi < 10; bi++) {
          if (this.bricks[bi]) {
            const brx = BRICK_X[bi % 5];
            const bry = BRICK_Y[(bi / 5) | 0];
            if (Math.abs(bx - brx) < 12 && Math.abs(by - bry) < 12) {
              this.bricks[bi] = 0;
              b.active = 0;
              this.score += 1;
              this._markRule(92);
              this._pulseOp(75);
              this._spawnBurst(brx + 8, bry + 8, 0);
              hit = true;
              break;
            }
          }
        }
      }
      if (hit) continue;
      for (const e of this.ents) {
        if (e.active) {
          const ex = e.x >> 8;
          const ey = e.y >> 8;
          if (bx >= ex - 6 && bx <= ex + 14 && by >= ey - 6 && by <= ey + 14) {
            e.active = 0;
            b.active = 0;
            this.score += 1;
            this._markRule(90);
            this._spawnBurst(ex + 8, ey + 8, 0);
            hit = true;
            break;
          }
        }
      }
      if (hit) continue;
      if (cfg.worldMask & 4) {
        for (let ci = 0; ci < 6; ci++) {
          const car = this.cars[ci];
          const cx = car.x >> 8;
          const cy = LANE_Y[ci >> 1];
          if (bx >= cx - 6 && bx <= cx + 14 && by >= cy - 6 && by <= cy + 14) {
            this._spawnBurst(cx + 8, cy + 8, 0);
            car.x = car.vx > 0 ? 8 << 8 : 240 << 8;
            b.active = 0;
            this.score += 1;
            this._markRule(90);
            this._pulseOp(76);
            break;
          }
        }
      }
    }

    // 8b. Balls vs bricks, ents, cars
    if (cfg.tools & 4) {
      for (const ball of this.balls) {
        if (ball.active === 0) continue;
        const bx = ball.x >> 8;
        const by = ball.y >> 8;
        if (cfg.worldMask & 2) {
          for (let bi = 0; bi < 10; bi++) {
            if (this.bricks[bi]) {
              const brx = BRICK_X[bi % 5];
              const bry = BRICK_Y[(bi / 5) | 0];
              if (Math.abs(bx - brx) < 14 && Math.abs(by - bry) < 14) {
                this.bricks[bi] = 0;
                ball.vy = -ball.vy;
                this.score += 1;
                this._markRule(92);
                this._pulseOp(71);
                this._pulseOp(75);
                this._spawnBurst(brx + 8, bry + 8, 0);
                break;
              }
            }
          }
        }
        for (const e of this.ents) {
          if (e.active) {
            const ex = e.x >> 8;
            const ey = e.y >> 8;
            if (Math.abs(bx - ex) < 14 && Math.abs(by - ey) < 14) {
              e.active = 0;
              ball.vy = -ball.vy;
              this.score += 1;
              this._markRule(90);
              this._pulseOp(71);
              this._spawnBurst(ex + 8, ey + 8, 0);
              break;
            }
          }
        }
        if (cfg.worldMask & 4) {
          for (let ci = 0; ci < 6; ci++) {
            const car = this.cars[ci];
            const cx = car.x >> 8;
            const cy = LANE_Y[ci >> 1];
            if (Math.abs(bx - cx) < 14 && Math.abs(by - cy) < 14) {
              this._spawnBurst(cx + 8, cy + 8, 0);
              car.x = car.vx > 0 ? 8 << 8 : 240 << 8;
              ball.vy = -ball.vy;
              this.score += 1;
              this._markRule(90);
              this._pulseOp(71);
              break;
            }
          }
        }
      }
    }

    // 8c. Neon Trail vs ents & bricks
    if (cfg.tools & 8) {
      for (let k = 1; k < this.trailLen; k++) {
        const tx = this.trail[k][0] >> 8;
        const ty = this.trail[k][1] >> 8;
        for (const e of this.ents) {
          if (e.active && Math.abs(tx - (e.x >> 8)) < 12 && Math.abs(ty - (e.y >> 8)) < 12) {
            this._spawnBurst((e.x >> 8) + 8, (e.y >> 8) + 8, 0);
            e.active = 0;
            this.score += 1;
            this._markRule(90);
            this._pulseOp(72);
          }
        }
        if (cfg.worldMask & 2) {
          for (let bi = 0; bi < 10; bi++) {
            const brx = BRICK_X[bi % 5];
            const bry = BRICK_Y[(bi / 5) | 0];
            if (this.bricks[bi] && Math.abs(tx - brx) < 12 && Math.abs(ty - bry) < 12) {
              this.bricks[bi] = 0;
              this.score += 1;
              this._markRule(92);
              this._pulseOp(72);
              this._spawnBurst(brx + 8, bry + 8, 0);
            }
          }
        }
      }
    }

    // 8d. Brick Wave Clear Respawn
    if ((cfg.worldMask & 2) !== 0) {
      let anyBrick = false;
      for (let bi = 0; bi < 10; bi++) {
        if (this.bricks[bi]) { anyBrick = true; break; }
      }
      if (!anyBrick) {
        this.bricks.fill(1);
        this.score += 3;
        this._markRule(92);
      }
    }

    // 8e. Hero vs Pickups
    const px = this.pX >> 8;
    const py = this.pY >> 8;
    for (const pk of this.pickups) {
      if (pk.active && Math.abs(px - (pk.x >> 8)) < 14 && Math.abs(py - (pk.y >> 8)) < 14) {
        this._spawnBurst((pk.x >> 8) + 8, (pk.y >> 8) + 8, 1);
        this.score += 1;
        this._markRule(93);
        if (cfg.pickup > 0) this._pulseOp(87 + cfg.pickup);
        if ((cfg.tools & 8) !== 0 && this.trailLen < 8) {
          this.trailLen += 1;
          this._pulseOp(72);
        }
        if (cfg.pickup === 2) {
          pk.x = randX192(this._nextRng()) << 8;
          pk.y = randY128(this._nextRng()) << 8;
        } else {
          pk.active = 0;
        }
      }
    }

    // 8f. Hero vs Hazards
    if (cfg.worldMask & 1) {
      const halfG = PIPE_GAP[tw] >> 1;
      for (const pipe of this.pipes) {
        const ppx = pipe.x >> 8;
        if (
          Math.abs(px - ppx) < 13 &&
          (py < pipe.gapY - halfG + 4 || py + 14 > pipe.gapY + halfG - 4)
        ) {
          this._hurtHero();
        }
      }
    }

    if (cfg.worldMask & 4) {
      for (let ci = 0; ci < 6; ci++) {
        const car = this.cars[ci];
        if (Math.abs(px - (car.x >> 8)) < 13 && Math.abs(py - LANE_Y[ci >> 1]) < 12) {
          if (this.shieldTimer > 0) {
            this._spawnBurst((car.x >> 8) + 8, LANE_Y[ci >> 1] + 8, 0);
            car.x = car.vx > 0 ? 8 << 8 : 240 << 8;
            this.score += 1;
            this._markRule(90);
          } else {
            this._hurtHero();
          }
        }
      }
    }

    for (const e of this.ents) {
      if (e.active && Math.abs(px - (e.x >> 8)) < 13 && Math.abs(py - (e.y >> 8)) < 13) {
        if (this.shieldTimer > 0) {
          this._spawnBurst((e.x >> 8) + 8, (e.y >> 8) + 8, 0);
          e.active = 0;
          this.score += 1;
          this._markRule(90);
        } else if (this.invuln === 0) {
          this._hurtHero();
          e.active = 0;
        }
      }
    }

    for (const b of this.ebuls) {
      if (b.active) {
        const bx = b.x >> 8;
        const by = b.y >> 8;
        if (bx >= px - 5 && bx <= px + 13 && by >= py - 5 && by <= py + 13) {
          b.active = 0;
          this._hurtHero();
        }
      }
    }

    // 9. Win / Lose Check
    if (this.hp === 0) {
      this.status = 2;
    } else if (this.score >= cfg.goal) {
      this.status = 1;
    }
  }

  /**
   * Canonical 342-byte Engine B state serialization for Node verification.
   */
  stateBytes() {
    const buf = new ArrayBuffer(342);
    const dv = new DataView(buf);
    const u8 = new Uint8Array(buf);
    let o = 0;
    const wU16 = (v) => { dv.setUint16(o, v & 0xffff, true); o += 2; };
    const wI16 = (v) => { dv.setInt16(o, toI16(v), true); o += 2; };
    const wU8 = (v) => { dv.setUint8(o, v & 0xff); o += 1; };

    wU16(this.frame);
    wU16(this.gameRng);
    wU16(this.score);
    wU8(this.hp);
    wU8(this.status);
    wU16(this.pX);
    wU16(this.pY);
    wI16(this.pVx);
    wI16(this.pVy);
    wU8(this.invuln);
    wU8(this.shotCd);
    wU8(this.shieldTimer);
    wU8(this.shieldCd);
    wU8(this.hopCd);
    wU8(this.frogCrossed);
    wU8(this.lastRuleOp);
    wU8(this.ruleFlash);
    wU8(this.trailLen);
    wU8(this.trailCd);

    for (const p of this.pipes) {
      wU16(p.x); wU8(p.gapY); wU8(p.scored); wU8(p.active);
    }
    for (let bi = 0; bi < 10; bi++) wU8(this.bricks[bi]);
    for (const c of this.cars) {
      wU16(c.x); wI16(c.vx); wU8(c.active);
    }
    for (const bl of this.balls) {
      wU16(bl.x); wU16(bl.y); wI16(bl.vx); wI16(bl.vy); wU8(bl.active);
    }
    for (const t of this.trail) {
      wU16(t[0]); wU16(t[1]);
    }
    for (const e of this.ents) {
      wU16(e.x); wU16(e.y); wI16(e.vx); wI16(e.vy); wU16(e.age); wU8(e.fireCd); wU8(e.active);
    }
    for (const pk of this.pickups) {
      wU16(pk.x); wU16(pk.y); wI16(pk.vx); wI16(pk.vy); wU8(pk.active);
    }
    for (const b of this.pbuls) {
      wU16(b.x); wU16(b.y); wI16(b.vx); wI16(b.vy); wU8(b.active);
    }
    for (const b of this.ebuls) {
      wU16(b.x); wU16(b.y); wI16(b.vx); wI16(b.vy); wU8(b.active);
    }
    return u8;
  }

  snapshot() {
    const sb = this.stateBytes();
    let nAct = 0;
    for (const e of this.ents) if (e.active) nAct++;
    let nBricks = 0;
    for (let bi = 0; bi < 10; bi++) nBricks += this.bricks[bi];
    return {
      frame: this.frame,
      score: this.score,
      hp: this.hp,
      status: this.status,
      p_x: this.pX,
      p_y: this.pY,
      game_rng: this.gameRng,
      n_active_ent: nAct,
      n_bricks: nBricks,
      state_crc16: crc16Ccitt(sb),
    };
  }
}

export function deterministicTestPad(frame, move) {
  let pad = BTN_Y | BTN_B;
  if (move === 0) {
    pad = BTN_Y;
    if (frame % 18 === 0) pad |= BTN_B;
    if (((frame / 40) | 0) % 2 === 0) pad |= BTN_RIGHT;
    else pad |= BTN_LEFT;
  } else if (move === 3) {
    if (frame % 16 === 0) pad |= BTN_UP;
    if (((frame / 24) | 0) % 2 === 0) pad |= BTN_RIGHT;
    else pad |= BTN_LEFT;
  } else {
    if (((frame / 30) | 0) % 2 === 0) pad |= BTN_RIGHT;
    else pad |= BTN_LEFT;
    if (move === 2 || move === 4) {
      if (((frame / 20) | 0) % 2 === 0) pad |= BTN_UP;
      else pad |= BTN_DOWN;
    }
  }
  return pad;
}

export function smartBotPad(sim) {
  const cfg = sim.cfg;
  const px = sim.pX >> 8;
  const py = sim.pY >> 8;
  let pad = 0;

  if ((cfg.tools & 3) !== 0) {
    pad |= BTN_Y;
    if (cfg.move !== 0) pad |= BTN_B;
  }
  if ((cfg.tools & 16) !== 0 && sim.shieldCd === 0 && sim.frame % 35 === 0) {
    pad |= BTN_Y;
  }

  if (cfg.move === 0) {
    let targetY = 104;
    if (cfg.worldMask & 1) {
      let bestX = 999999;
      for (const p of sim.pipes) {
        if ((p.x >> 8) + 14 >= px && p.x < bestX) {
          bestX = p.x;
          targetY = p.gapY;
        }
      }
    } else if (cfg.pickup !== 0) {
      for (const pk of sim.pickups) {
        if (pk.active) { targetY = pk.y >> 8; break; }
      }
    }
    if (py > targetY + 4 && sim.pVy >= -0x0080 && (sim.frame & 3) === 0) {
      pad |= BTN_B;
    }
    if (px < 64) pad |= BTN_RIGHT;
    else if (px > 96) pad |= BTN_LEFT;
    return pad;
  }

  let dangerDx = 0;
  let dangerDy = 0;
  for (const b of sim.ebuls) {
    if (b.active) {
      const dx = px - (b.x >> 8);
      const dy = py - (b.y >> 8);
      if (Math.abs(dx) < 20 && Math.abs(dy) < 24) {
        dangerDx += dx >= 0 ? 1 : -1;
        dangerDy += dy >= 0 ? 1 : -1;
      }
    }
  }
  if (cfg.worldMask & 4) {
    for (let ci = 0; ci < 6; ci++) {
      const car = sim.cars[ci];
      const cy = LANE_Y[ci >> 1];
      const cx = car.x >> 8;
      if (Math.abs(py - cy) < 16 && Math.abs(px - cx) < 28) {
        dangerDy += py <= cy ? -1 : 1;
        dangerDx += car.vx > 0 ? -1 : 1;
      }
    }
  }
  if (dangerDx !== 0 || dangerDy !== 0) {
    if (dangerDx > 0) pad |= BTN_RIGHT;
    else if (dangerDx < 0) pad |= BTN_LEFT;
    if (cfg.move === 2 || cfg.move === 3 || cfg.move === 4) {
      if (dangerDy < 0) pad |= BTN_UP;
      else if (dangerDy > 0) pad |= BTN_DOWN;
    }
    return pad;
  }

  let targetX = null;
  let targetY = null;

  if ((cfg.tools & 4) !== 0 && cfg.move === 1) {
    let lowestY = -1;
    for (const bl of sim.balls) {
      if (bl.active && bl.vy > 0 && bl.y > lowestY) {
        lowestY = bl.y;
        targetX = (bl.x >> 8) + ((((sim.frame / 40) | 0) & 1) === 0 ? 6 : -6);
      }
    }
  }
  if (targetX === null && cfg.pickup !== 0) {
    let bestD = 9999;
    for (const pk of sim.pickups) {
      if (pk.active) {
        const d = Math.abs((pk.x >> 8) - px) + Math.abs((pk.y >> 8) - py);
        if (d < bestD) {
          bestD = d;
          targetX = pk.x >> 8;
          targetY = pk.y >> 8;
        }
      }
    }
  }
  if (targetX === null && (cfg.tools & 1) !== 0) {
    let bestD = 9999;
    for (const e of sim.ents) {
      if (e.active) {
        const d = Math.abs((e.x >> 8) - px);
        if (d < bestD) { bestD = d; targetX = e.x >> 8; }
      }
    }
    if (targetX === null && (cfg.worldMask & 2) !== 0) {
      for (let bi = 0; bi < 10; bi++) {
        if (sim.bricks[bi]) { targetX = BRICK_X[bi % 5]; break; }
      }
    }
  }
  if (targetX === null && cfg.move === 3 && (cfg.worldMask & 4) !== 0) {
    targetY = sim.frogCrossed === 0 ? 32 : 184;
    targetX = 120 + ((((sim.frame / 50) | 0) & 1) === 0 ? 40 : -40);
  }
  if (targetX === null) {
    targetX = (((sim.frame / 45) | 0) & 1) === 0 ? 180 : 60;
    targetY = (((sim.frame / 60) | 0) & 1) === 0 ? 140 : 80;
  }

  if (targetX > px + 4) pad |= BTN_RIGHT;
  else if (targetX < px - 4) pad |= BTN_LEFT;
  if ((cfg.move === 2 || cfg.move === 3 || cfg.move === 4) && targetY !== null) {
    if (targetY < py - 6) pad |= BTN_UP;
    else if (targetY > py + 6) pad |= BTN_DOWN;
  }
  return pad;
}

// ---------------------------------------------------------------------------
// Crisp 256x224 Mode 1 + OAM Canvas Renderer
// ---------------------------------------------------------------------------

export function renderSpriteToCanvas(canvas16, objPal, targetCanvas) {
  const ctx = targetCanvas.getContext("2d");
  const w = targetCanvas.width;
  const h = targetCanvas.height;
  ctx.clearRect(0, 0, w, h);
  const scaleX = w / 16;
  const scaleY = h / 16;
  const hexPal = Array.from(objPal, (c) => bgr555ToHex(c));
  for (let y = 0; y < 16; y++) {
    const y16 = y * 16;
    for (let x = 0; x < 16; x++) {
      const ci = canvas16[y16 + x] & 0x0f;
      if (ci === 0) continue;
      ctx.fillStyle = hexPal[ci];
      ctx.fillRect(Math.floor(x * scaleX), Math.floor(y * scaleY), Math.ceil(scaleX), Math.ceil(scaleY));
    }
  }
}

export function buildSpriteOffscreens(canvases, objPal) {
  if (typeof document === "undefined") return null;
  const out = [];
  for (let s = 0; s < 4; s++) {
    const c = document.createElement("canvas");
    c.width = 16;
    c.height = 16;
    renderSpriteToCanvas(canvases[s], objPal, c);
    out.push(c);
  }
  return out;
}

/**
 * Render one 256x224 Mode 1 SNES frame to a 2D canvas context.
 */
export function renderMixerFrame(ctx, state) {
  const {
    sim,
    sprites,
    bgPal,
    objPal,
    gameA,
    gameB,
    gameC,
    twist,
    isOod,
    forging,
    forgeProgress,
    forgeTotal,
    lastTokName,
    paused,
    autoBot,
    showHud = true,
  } = state;

  const cfg = sim.cfg;
  const bgHex = Array.from(bgPal, (c) => bgr555ToHex(c));
  const objHex = Array.from(objPal, (c) => bgr555ToHex(c));

  ctx.imageSmoothingEnabled = false;
  ctx.fillStyle = bgHex[0];
  ctx.fillRect(0, 0, SCREEN_W, SCREEN_H);

  // --- Arena Background (BG1) ---
  if (cfg.bg === 0) {
    // STARS: deep parallax cosmic starfield
    for (let i = 0; i < 48; i++) {
      const speed = 1 + (i & 1);
      const sx = (((i * 67 + sim.frame * speed) % 240) + 240) % 240 + 8;
      const sy = ((i * 43 + 19) % 180) + 26;
      ctx.fillStyle = (i & 1) === 0 ? bgHex[5 + (i % 3)] : bgHex[13 + (i % 3)];
      ctx.fillRect(sx, sy, (i % 5 === 0) ? 2 : 1, 1);
    }
  } else if (cfg.bg === 1) {
    // SKY: 6 twilight gradient bands + drifting pixel clouds
    for (let band = 0; band < 6; band++) {
      const y0 = 24 + band * 31;
      ctx.fillStyle = bgHex[Math.min(7, band)];
      ctx.fillRect(0, y0, SCREEN_W, 31);
    }
    for (let c = 0; c < 4; c++) {
      const cx = ((((c * 72 - (sim.frame >> 1)) % 272) + 272) % 272) - 16;
      const cy = 42 + (c & 1) * 28;
      ctx.fillStyle = bgHex[13];
      ctx.fillRect(cx + 4, cy, 24, 8);
      ctx.fillRect(cx, cy + 3, 32, 6);
      ctx.fillStyle = bgHex[15];
      ctx.fillRect(cx + 6, cy + 1, 16, 2);
    }
  } else if (cfg.bg === 2) {
    // GRID: neon synthwave grid with subtle scroll
    const ox = (sim.frame >> 1) % 24;
    ctx.fillStyle = bgHex[1];
    ctx.fillRect(0, 24, SCREEN_W, 184);
    ctx.fillStyle = bgHex[2];
    for (let gx = 8; gx < 248; gx += 24) {
      ctx.fillRect(gx, 24, 1, 184);
    }
    ctx.fillStyle = bgHex[10];
    for (let gy = 24 + (ox % 24); gy < 208; gy += 24) {
      ctx.fillRect(8, gy, 240, 1);
    }
  } else {
    // HIGHWAY: 3 asphalt lanes + scrolling road dashes
    for (let li = 0; li < 3; li++) {
      const ly = LANE_Y[li];
      ctx.fillStyle = bgHex[2];
      ctx.fillRect(0, ly - 4, SCREEN_W, 24);
      ctx.fillStyle = bgHex[4];
      ctx.fillRect(0, ly - 4, SCREEN_W, 1);
      ctx.fillRect(0, ly + 19, SCREEN_W, 1);
      ctx.fillStyle = bgHex[14];
      const dir = li === 1 ? -1 : 1;
      for (let dx = 0; dx < 264; dx += 24) {
        const x0 = (((dx + sim.frame * dir) % 264) + 264) % 264 - 8;
        ctx.fillRect(x0, ly + 7, 10, 2);
      }
    }
  }

  // Subtle side rails
  ctx.fillStyle = bgHex[3];
  ctx.fillRect(0, 24, 6, 184);
  ctx.fillRect(250, 24, 6, 184);

  // --- Forging Live Preview Modal (Matches real SNES Art Forge phase!) ---
  if (forging) {
    ctx.fillStyle = "rgba(8, 12, 24, 0.86)";
    ctx.fillRect(14, 34, 228, 162);
    ctx.strokeStyle = "#48a8f8";
    ctx.lineWidth = 1;
    ctx.strokeRect(14.5, 34.5, 227, 161);

    ctx.fillStyle = "#f8d850";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText("SUPERFX AI ART FORGE", 24, 49);
    if (isOod) {
      ctx.fillStyle = "#20e8f8";
      ctx.fillRect(188, 40, 44, 11);
      ctx.fillStyle = "#090b10";
      ctx.fillText("[OOD]", 197, 48);
    }

    // 4 Live Forged Sprite Pedestals (2x zoomed)
    for (let s = 0; s < 4; s++) {
      const bx = 24 + s * 54;
      const by = 60;
      ctx.fillStyle = "#101628";
      ctx.fillRect(bx, by, 44, 44);
      ctx.strokeStyle = s === 0 ? "#f8d850" : "#3a4d78";
      ctx.strokeRect(bx + 0.5, by + 0.5, 43, 43);
      if (sprites && sprites[s]) {
        ctx.drawImage(sprites[s], bx + 6, by + 6, 32, 32);
      }
      ctx.fillStyle = "#98a8c8";
      ctx.font = "7px ui-monospace, monospace";
      ctx.fillText(SLOT_NAMES[s], bx + 5, by + 54);
    }

    // Progress bar + streaming token readout
    const pct = Math.max(0.04, Math.min(1, forgeProgress / Math.max(1, forgeTotal)));
    ctx.fillStyle = "#162038";
    ctx.fillRect(24, 130, 208, 10);
    ctx.fillStyle = "#34d399";
    ctx.fillRect(25, 131, Math.round(206 * pct), 8);

    ctx.fillStyle = "#e2e8f0";
    ctx.font = "8px ui-monospace, monospace";
    ctx.fillText(`BYTE ${String(forgeProgress).padStart(2, "0")}  OP: ${lastTokName || "..."}`, 24, 155);
    ctx.fillStyle = "#94a3b8";
    ctx.font = "7px ui-monospace, monospace";
    ctx.fillText("FORGING 4x 16x16 4BPP OAM + FUSED PALETTE", 24, 172);
    ctx.fillStyle = "#f2c14e";
    ctx.fillText(formatMashup(gameA, gameB, gameC, twist), 24, 185);
  } else {
    // --- Live Gameplay Layer (OAM Sprites + World) ---
    // 1. Pipes (worldMask & 1)
    if (cfg.worldMask & 1) {
      const halfG = PIPE_GAP[cfg.twist] >> 1;
      for (const p of sim.pipes) {
        const px = p.x >> 8;
        if (px >= -16 && px <= 256) {
          const gapTop = p.gapY - halfG;
          const gapBot = p.gapY + halfG;
          // Top shaft + rim
          for (let py = gapTop - 16; py >= 16; py -= 16) {
            if (py === gapTop - 16 && sprites) {
              ctx.drawImage(sprites[2], px, py);
            } else {
              ctx.fillStyle = bgHex[4];
              ctx.fillRect(px + 1, py, 14, 16);
              ctx.fillStyle = bgHex[6];
              ctx.fillRect(px + 3, py, 3, 16);
              ctx.fillStyle = "#08101c";
              ctx.fillRect(px, py, 1, 16);
              ctx.fillRect(px + 15, py, 1, 16);
            }
          }
          // Bottom rim + shaft
          for (let py = gapBot; py < 208; py += 16) {
            if (py === gapBot && sprites) {
              ctx.drawImage(sprites[2], px, py);
            } else {
              ctx.fillStyle = bgHex[4];
              ctx.fillRect(px + 1, py, 14, 16);
              ctx.fillStyle = bgHex[6];
              ctx.fillRect(px + 3, py, 3, 16);
              ctx.fillStyle = "#08101c";
              ctx.fillRect(px, py, 1, 16);
              ctx.fillRect(px + 15, py, 1, 16);
            }
          }
        }
      }
    }

    // 2. Bricks (worldMask & 2)
    if (cfg.worldMask & 2 && sprites) {
      const bSpr = (cfg.worldMask & 1) ? sprites[1] : sprites[2];
      for (let bi = 0; bi < 10; bi++) {
        if (sim.bricks[bi]) {
          ctx.drawImage(bSpr, BRICK_X[bi % 5], BRICK_Y[(bi / 5) | 0]);
        }
      }
    }

    // 3. Traffic Cars (worldMask & 4)
    if (cfg.worldMask & 4 && sprites) {
      const cSpr = (cfg.worldMask & 3) ? sprites[1] : sprites[2];
      for (let ci = 0; ci < 6; ci++) {
        const car = sim.cars[ci];
        if (!car.active) continue;
        const cx = car.x >> 8;
        const cy = LANE_Y[ci >> 1];
        if (car.vx < 0) {
          ctx.save();
          ctx.translate(cx + 16, cy);
          ctx.scale(-1, 1);
          ctx.drawImage(cSpr, 0, 0);
          ctx.restore();
        } else {
          ctx.drawImage(cSpr, cx, cy);
        }
      }
    }

    // 4. Neon Trail (tools & 8)
    if (cfg.tools & 8) {
      for (let k = sim.trailLen - 1; k >= 1; k--) {
        const tx = sim.trail[k][0] >> 8;
        const ty = sim.trail[k][1] >> 8;
        ctx.fillStyle = objHex[1];
        ctx.fillRect(tx + 3, ty + 2, 10, 12);
        ctx.fillRect(tx + 2, ty + 3, 12, 10);
        ctx.fillStyle = (k & 1) === 0 ? objHex[8] : objHex[5];
        ctx.fillRect(tx + 3, ty + 3, 10, 10);
        ctx.fillStyle = (k & 1) === 0 ? objHex[10] : objHex[14];
        ctx.fillRect(tx + 5, ty + 5, 6, 6);
      }
    }

    // 5. Pickups (Slot 3)
    if (sprites) {
      const bob = ((sim.frame >> 3) & 1) ? -1 : 0;
      for (const pk of sim.pickups) {
        if (pk.active) {
          ctx.drawImage(sprites[3], pk.x >> 8, (pk.y >> 8) + bob);
        }
      }
    }

    // 6. Dynamic Enemies (Slot 1)
    if (sprites) {
      for (const e of sim.ents) {
        if (e.active) {
          ctx.drawImage(sprites[1], e.x >> 8, e.y >> 8);
        }
      }
    }

    // 7. Bouncing Energy Balls (tools & 4)
    if (cfg.tools & 4) {
      for (const bl of sim.balls) {
        if (!bl.active) continue;
        const bx = bl.x >> 8;
        const by = bl.y >> 8;
        ctx.fillStyle = objHex[1];
        ctx.fillRect(bx + 3, by + 2, 10, 12);
        ctx.fillRect(bx + 2, by + 3, 12, 10);
        ctx.fillStyle = objHex[12];
        ctx.fillRect(bx + 3, by + 3, 10, 10);
        ctx.fillStyle = objHex[15];
        ctx.fillRect(bx + 5, by + 4, 4, 4);
      }
    }

    // 8. Bullets
    for (const b of sim.pbuls) {
      if (!b.active) continue;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      ctx.fillStyle = objHex[11];
      ctx.fillRect(bx + 1, by, 6, 8);
      ctx.fillStyle = objHex[15];
      ctx.fillRect(bx + 2, by + 1, 4, 6);
    }
    for (const b of sim.ebuls) {
      if (!b.active) continue;
      const bx = b.x >> 8;
      const by = b.y >> 8;
      ctx.fillStyle = objHex[15];
      ctx.fillRect(bx + 1, by + 1, 6, 6);
      ctx.fillStyle = objHex[12];
      ctx.fillRect(bx + 2, by + 2, 4, 4);
    }

    // 9. Cosmetic Particles
    for (const pt of sim.particles) {
      const r = 13 - pt.ttl;
      ctx.fillStyle = pt.kind === 1 ? "#34d399" : pt.kind === 2 ? "#fb7185" : "#f8d850";
      ctx.fillRect(pt.x - r, pt.y - 1, 2, 2);
      ctx.fillRect(pt.x + r, pt.y - 1, 2, 2);
      ctx.fillRect(pt.x - 1, pt.y - r, 2, 2);
      ctx.fillRect(pt.x - 1, pt.y + r, 2, 2);
    }

    // 10. Hero (Slot 0) with invulnerability blink & shield halo
    const hx = sim.pX >> 8;
    const hy = sim.pY >> 8;
    if (sim.shieldTimer > 0) {
      ctx.strokeStyle = (sim.frame & 2) ? "#ffffff" : "#20e8f8";
      ctx.lineWidth = 1;
      ctx.strokeRect(hx - 2.5, hy - 2.5, 21, 21);
    }
    if (sprites && (sim.invuln === 0 || (sim.frame & 2) === 0)) {
      ctx.drawImage(sprites[0], hx, hy);
    }

    // Win / Lose / Pause Overlays
    if (sim.status !== 0) {
      ctx.fillStyle = "rgba(9, 12, 24, 0.84)";
      ctx.fillRect(36, 76, 184, 72);
      ctx.strokeStyle = sim.status === 1 ? "#34d399" : "#fb7185";
      ctx.lineWidth = 1.5;
      ctx.strokeRect(36.5, 76.5, 183, 71);
      ctx.textAlign = "center";
      ctx.fillStyle = sim.status === 1 ? "#34d399" : "#fb7185";
      ctx.font = "bold 12px ui-monospace, monospace";
      ctx.fillText(sim.status === 1 ? "MASHUP CLEARED!" : "GAME OVER", 128, 100);
      ctx.fillStyle = "#eef1f6";
      ctx.font = "8px ui-monospace, monospace";
      ctx.fillText(`SCORE ${sim.score}/${cfg.goal}  ·  HP ${sim.hp}/${cfg.hpMax}`, 128, 118);
      ctx.fillStyle = "#f2c14e";
      ctx.fillText("START/R RETRY  ·  A REMIX SEED", 128, 134);
      ctx.textAlign = "left";
    } else if (paused) {
      ctx.fillStyle = "rgba(9, 12, 24, 0.72)";
      ctx.fillRect(54, 88, 148, 48);
      ctx.strokeStyle = "#f2c14e";
      ctx.strokeRect(54.5, 88.5, 147, 47);
      ctx.textAlign = "center";
      ctx.fillStyle = "#f2c14e";
      ctx.font = "bold 10px ui-monospace, monospace";
      ctx.fillText("PAUSED · INSPECTOR", 128, 109);
      ctx.fillStyle = "#cbd5e1";
      ctx.font = "7.5px ui-monospace, monospace";
      ctx.fillText("PRESS X TO RESUME", 128, 124);
      ctx.textAlign = "left";
    }
  }

  // --- SNES Mode 1 BG2 Top & Bottom HUD Bars ---
  if (showHud) {
    // Top bar (y=0..23)
    ctx.fillStyle = "#0c1020";
    ctx.fillRect(0, 0, SCREEN_W, 24);
    ctx.fillStyle = "#3a6ea8";
    ctx.fillRect(0, 23, SCREEN_W, 1);

    const title = formatMashup(gameA, gameB, gameC, twist);
    ctx.fillStyle = "#f8d850";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText(title.slice(0, 28), 5, 10);

    if (isOod) {
      ctx.fillStyle = "#18b8d8";
      ctx.fillRect(216, 2, 36, 10);
      ctx.fillStyle = "#080c18";
      ctx.font = "bold 7.5px ui-monospace, monospace";
      ctx.fillText("OOD", 225, 10);
    }

    ctx.fillStyle = "#dce8f8";
    ctx.font = "7.5px ui-monospace, monospace";
    ctx.fillText(`SC:${String(sim.score).padStart(2, "0")}/${String(cfg.goal).padStart(2, "0")}`, 5, 20);

    // HP hearts
    for (let i = 0; i < cfg.hpMax; i++) {
      const hx = 68 + i * 9;
      ctx.fillStyle = i < sim.hp ? "#fb7185" : "#2c354c";
      ctx.fillRect(hx + 1, 14, 2, 2);
      ctx.fillRect(hx + 4, 14, 2, 2);
      ctx.fillRect(hx, 15, 7, 3);
      ctx.fillRect(hx + 1, 18, 5, 1);
      ctx.fillRect(hx + 2, 19, 3, 1);
      ctx.fillRect(hx + 3, 20, 1, 1);
    }

    ctx.fillStyle = autoBot ? "#34d399" : "#94a3b8";
    ctx.textAlign = "right";
    ctx.fillText(autoBot ? "AUTO-BOT" : `MOVE:${MOVE_NAMES[cfg.move]}`, 251, 20);
    ctx.textAlign = "left";

    // Bottom bar (y=208..223)
    ctx.fillStyle = "#0c1020";
    ctx.fillRect(0, 208, SCREEN_W, 16);
    ctx.fillStyle = "#3a6ea8";
    ctx.fillRect(0, 208, SCREEN_W, 1);

    const ruleTxt = sim.lastRuleOp < M_OUT ? OP_NAMES[sim.lastRuleOp] : "READY";
    ctx.fillStyle = sim.ruleFlash > 0 ? "#34d399" : "#94a3b8";
    ctx.font = "bold 7.5px ui-monospace, monospace";
    ctx.fillText(`▶ ${ruleTxt}`, 5, 219);

    ctx.fillStyle = "#64748b";
    ctx.textAlign = "right";
    ctx.font = "7px ui-monospace, monospace";
    ctx.fillText("B/Y:ACT  A:SEED  X:INSP", 251, 219);
    ctx.textAlign = "left";
  }
}
