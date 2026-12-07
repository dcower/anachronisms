/**
 * Pure-Integer SuperFX GSU-2 Zero-VM Raw Machine-Code JIT Engine (JavaScript Port)
 *
 * Loads ml/out/jit_llm.bin (62,184 B, single Bank $41 image) directly in the browser:
 *   - Engine A: 3-layer 1.58-bit MinGRU + ReLU FFN code-gen LLM (L=3, D=96, V=46, M_out=40)
 *   - Raw GSU-2 Machine-Code Emitter: writes real 1993 SuperFX GSU-2 opcode bytes into
 *     simulated Cart SRAM ($70:0100..$70:02FF), wrapped by the fixed 48-byte prologue and
 *     87-byte hardware COLOR/PLOT/LOOP/RPIX/STOP epilogue
 *   - Raw GSU-2 Silicon Byte Decoder & Register Tracer: executes emitted bytes per pixel
 *     and captures R0..R14 snapshots at every emitted instruction
 *   - Authentic 256x224 SNES Mode 3 HUD Composer using rom/out/hud_font.bin (256 tiles)
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const VOCAB_SIZE = 46;
export const M_OUT = 40;
export const N_VIBES = 6;
export const TOP_K = 8;
export const MIN_LEN = 10;
export const MAX_LEN = 28;
export const HALT_TOK = 39;

export const VM_W = 80;
export const VM_H = 64;
export const VM_PIXELS = VM_W * VM_H; // 5,120
export const TOTAL_BYTES = 0xf2e8;    // 62,184 B

// Fixed Bank $41 offsets (SPEC.md)
export const OFF_SIN_LUT = 0x0100;
export const OFF_COS_LUT = 0x0200;
export const OFF_COLOR_MAP = 0x0300;
export const OFF_SIGMOID_LUT = 0x0400;
export const OFF_TANH_LUT = 0x0500;
export const OFF_EXP_LUT = 0x0600;
export const OFF_RAD_LUT = 0x0700;
export const OFF_ANG_LUT = 0x1b00;
export const OFF_RINV_LUT = 0x2f00;
export const OFF_EMIT_TBL = 0x4300;
export const OFF_PALETTES = 0x4500;
export const OFF_EMB = 0x5100;
export const OFF_LAYERS = 0x6240;
export const OFF_LM_HEAD = 0xeefe;

// Cart SRAM executable kernel layout ($70:0100..$70:02FF)
export const SRAM_JIT_BASE = 0x0100;
export const SRAM_ROW_LOOP = 0x0120;
export const SRAM_PX_TOP = 0x012b;
export const SRAM_JIT_BODY = 0x0130;

// Exact assembled 48-byte prologue ($70:0100..$70:012F) from snes_ai_jit.sfc
export const JIT_PROLOGUE_BYTES = new Uint8Array([
  0x02, 0xa0, 0x00, 0x3e, 0xdf, 0xa0, 0x41, 0x3f, 0xdf, 0xa0, 0x01, 0x3d,
  0x4e, 0x3d, 0xa3, 0x03, 0xf9, 0x00, 0x01, 0xfa, 0x00, 0x02, 0x60, 0x20,
  0x12, 0x20, 0x1b, 0xf5, 0xe0, 0xff, 0x01, 0x01, 0x60, 0x20, 0x11, 0xf4,
  0xd8, 0xff, 0xfc, 0x50, 0x00, 0x2f, 0x1d, 0x60, 0x20, 0x17, 0x20, 0x18,
]);

// Exact assembled 87-byte epilogue (appended right after AI body) from snes_ai_jit.sfc
export const JIT_EPILOGUE_BYTES = new Uint8Array([
  0x9e, 0xf6, 0x00, 0x03, 0x1e, 0x56, 0xef, 0xf6, 0x00, 0x58, 0x26, 0x5b,
  0x3d, 0x36, 0xdb, 0xd1, 0x3c, 0xd4, 0xb2, 0x52, 0x20, 0x12, 0xf6, 0xb0,
  0x57, 0xbb, 0x56, 0x20, 0x14, 0x60, 0x20, 0x11, 0x24, 0x17, 0xfc, 0x50,
  0x00, 0x2f, 0x1d, 0x3d, 0x47, 0x4e, 0x4c, 0x4c, 0x3c, 0xd7, 0xd2, 0x60,
  0x20, 0x11, 0x24, 0x17, 0xfc, 0x50, 0x00, 0x2f, 0x1d, 0x3d, 0x47, 0x4e,
  0x4c, 0x4c, 0x3c, 0xd7, 0xb2, 0x03, 0xd0, 0x20, 0x12, 0xd5, 0xf6, 0x40,
  0x00, 0xb2, 0x3f, 0x66, 0x09, 0x05, 0x01, 0xff, 0x20, 0x01, 0x01, 0x3d,
  0x4c, 0x00, 0x01,
]);

export const VIBE_NAMES = ["PLASMA", "VORTEX", "TUNNEL", "MOIRE", "WARP", "NEBULA"];

export const VIBE_META = [
  { name: "PLASMA", label: "Plasma", subtitle: "Neon interference waves", defaultSeed: 1, hwFps: 20, llmSec: 2.33 },
  { name: "VORTEX", label: "Vortex", subtitle: "Ultraviolet polar spiral", defaultSeed: 0, hwFps: 15, llmSec: 2.10 },
  { name: "TUNNEL", label: "Tunnel", subtitle: "Reciprocal depth corridor", defaultSeed: 0, hwFps: 15, llmSec: 2.21 },
  { name: "MOIRE",  label: "Moire",  subtitle: "Laser interference lattice", defaultSeed: 0, hwFps: 20, llmSec: 1.86 },
  { name: "WARP",   label: "Warp",   subtitle: "Liquid aurora distortion", defaultSeed: 0, hwFps: 15, llmSec: 2.80 },
  { name: "NEBULA", label: "Nebula", subtitle: "Solar flare plasma rings", defaultSeed: 0, hwFps: 15, llmSec: 2.45 },
];

// 40-token raw SuperFX GSU-2 machine-code vocabulary (0..39)
export const JIT_OPS = [
  // 0..7: Input loads into R0
  { id: 0,  name: "LD_X",    gsuAsm: "MOVE R0, R1",                          hudMnem: "MV0,1",   bytes: [0x21, 0x10],                         cat: "load",  desc: "Load pixel column x (0..79) from R1 into R0" },
  { id: 1,  name: "LD_Y",    gsuAsm: "MOVE R0, R2",                          hudMnem: "MV0,2",   bytes: [0x22, 0x10],                         cat: "load",  desc: "Load pixel row y (0..63) from R2 into R0" },
  { id: 2,  name: "LD_T",    gsuAsm: "MOVE R0, R3",                          hudMnem: "MV0,3",   bytes: [0x23, 0x10],                         cat: "load",  desc: "Load frame animation counter T from R3 into R0" },
  { id: 3,  name: "LD_CX",   gsuAsm: "MOVE R0, R4",                          hudMnem: "MV0,4",   bytes: [0x24, 0x10],                         cat: "load",  desc: "Load centered X (x - 40) from R4 into R0" },
  { id: 4,  name: "LD_CY",   gsuAsm: "MOVE R0, R5",                          hudMnem: "MV0,5",   bytes: [0x25, 0x10],                         cat: "load",  desc: "Load centered Y (y - 32) from R5 into R0" },
  { id: 5,  name: "LD_RAD",  gsuAsm: "IWT R0,#$0700; TO R14; ADD R11; GETB", hudMnem: "GETB RD", bytes: [0xf0, 0x00, 0x07, 0x1e, 0x5b, 0xef], cat: "lut",   desc: "Read polar radius RAD_LUT[px] from Bank $41:$0700" },
  { id: 6,  name: "LD_ANG",  gsuAsm: "IWT R0,#$1B00; TO R14; ADD R11; GETB", hudMnem: "GETB AN", bytes: [0xf0, 0x00, 0x1b, 0x1e, 0x5b, 0xef], cat: "lut",   desc: "Read polar angle ANG_LUT[px] from Bank $41:$1B00" },
  { id: 7,  name: "LD_RINV", gsuAsm: "IWT R0,#$2F00; TO R14; ADD R11; GETB", hudMnem: "GETB RI", bytes: [0xf0, 0x00, 0x2f, 0x1e, 0x5b, 0xef], cat: "lut",   desc: "Read perspective 1/(r+5) RINV_LUT[px] from $41:$2F00" },
  // 8..11: Scratch temp registers A=R7, B=R8
  { id: 8,  name: "ST_A",    gsuAsm: "MOVE R7, R0",                          hudMnem: "MV7,0",   bytes: [0x20, 0x17],                         cat: "temp",  desc: "Save accumulator R0 into temp register R7 (A)" },
  { id: 9,  name: "ST_B",    gsuAsm: "MOVE R8, R0",                          hudMnem: "MV8,0",   bytes: [0x20, 0x18],                         cat: "temp",  desc: "Save accumulator R0 into temp register R8 (B)" },
  { id: 10, name: "LD_A",    gsuAsm: "MOVE R0, R7",                          hudMnem: "MV0,7",   bytes: [0x27, 0x10],                         cat: "temp",  desc: "Reload temp register R7 (A) into accumulator R0" },
  { id: 11, name: "LD_B",    gsuAsm: "MOVE R0, R8",                          hudMnem: "MV0,8",   bytes: [0x28, 0x10],                         cat: "temp",  desc: "Reload temp register R8 (B) into accumulator R0" },
  // 12..18: 1-byte GSU-2 ADD Rn
  { id: 12, name: "ADD_X",   gsuAsm: "ADD R1",                               hudMnem: "ADD R1",  bytes: [0x51],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R1 (x)" },
  { id: 13, name: "ADD_Y",   gsuAsm: "ADD R2",                               hudMnem: "ADD R2",  bytes: [0x52],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R2 (y)" },
  { id: 14, name: "ADD_T",   gsuAsm: "ADD R3",                               hudMnem: "ADD R3",  bytes: [0x53],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R3 (time T)" },
  { id: 15, name: "ADD_CX",  gsuAsm: "ADD R4",                               hudMnem: "ADD R4",  bytes: [0x54],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R4 (cx)" },
  { id: 16, name: "ADD_CY",  gsuAsm: "ADD R5",                               hudMnem: "ADD R5",  bytes: [0x55],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R5 (cy)" },
  { id: 17, name: "ADD_A",   gsuAsm: "ADD R7",                               hudMnem: "ADD R7",  bytes: [0x57],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R7 (Temp A)" },
  { id: 18, name: "ADD_B",   gsuAsm: "ADD R8",                               hudMnem: "ADD R8",  bytes: [0x58],                               cat: "alu",   desc: "1-byte GSU-2 add: R0 = R0 + R8 (Temp B)" },
  // 19..23: 1-byte GSU-2 SUB Rn
  { id: 19, name: "SUB_X",   gsuAsm: "SUB R1",                               hudMnem: "SUB R1",  bytes: [0x61],                               cat: "alu",   desc: "1-byte GSU-2 subtract: R0 = R0 - R1 (x)" },
  { id: 20, name: "SUB_Y",   gsuAsm: "SUB R2",                               hudMnem: "SUB R2",  bytes: [0x62],                               cat: "alu",   desc: "1-byte GSU-2 subtract: R0 = R0 - R2 (y)" },
  { id: 21, name: "SUB_T",   gsuAsm: "SUB R3",                               hudMnem: "SUB R3",  bytes: [0x63],                               cat: "alu",   desc: "1-byte GSU-2 subtract: R0 = R0 - R3 (time T)" },
  { id: 22, name: "SUB_A",   gsuAsm: "SUB R7",                               hudMnem: "SUB R7",  bytes: [0x67],                               cat: "alu",   desc: "1-byte GSU-2 subtract: R0 = R0 - R7 (Temp A)" },
  { id: 23, name: "SUB_B",   gsuAsm: "SUB R8",                               hudMnem: "SUB R8",  bytes: [0x68],                               cat: "alu",   desc: "1-byte GSU-2 subtract: R0 = R0 - R8 (Temp B)" },
  // 24..28: GSU-2 Bitwise XOR / AND
  { id: 24, name: "XOR_A",   gsuAsm: "XOR R7",                               hudMnem: "XOR R7",  bytes: [0x3d, 0xc7],                         cat: "alu",   desc: "Bitwise exclusive-OR: R0 = R0 ^ R7 (Temp A)" },
  { id: 25, name: "XOR_B",   gsuAsm: "XOR R8",                               hudMnem: "XOR R8",  bytes: [0x3d, 0xc8],                         cat: "alu",   desc: "Bitwise exclusive-OR: R0 = R0 ^ R8 (Temp B)" },
  { id: 26, name: "XOR_X",   gsuAsm: "XOR R1",                               hudMnem: "XOR R1",  bytes: [0x3d, 0xc1],                         cat: "alu",   desc: "Bitwise exclusive-OR: R0 = R0 ^ R1 (x)" },
  { id: 27, name: "XOR_Y",   gsuAsm: "XOR R2",                               hudMnem: "XOR R2",  bytes: [0x3d, 0xc2],                         cat: "alu",   desc: "Bitwise exclusive-OR: R0 = R0 ^ R2 (y)" },
  { id: 28, name: "AND_A",   gsuAsm: "AND R7",                               hudMnem: "AND R7",  bytes: [0x77],                               cat: "alu",   desc: "Bitwise AND mask: R0 = R0 & R7 (Temp A)" },
  // 29..34: Shift / High-Byte / Hardware Multiply
  { id: 29, name: "SHL1",    gsuAsm: "ADD R0",                               hudMnem: "ADD R0",  bytes: [0x50],                               cat: "shift", desc: "1-cycle left shift: R0 = R0 + R0 (double frequency)" },
  { id: 30, name: "ASR",     gsuAsm: "ASR",                                  hudMnem: "ASR",     bytes: [0x96],                               cat: "shift", desc: "Signed arithmetic right shift: R0 = R0 >> 1" },
  { id: 31, name: "HIB",     gsuAsm: "HIB",                                  hudMnem: "HIB",     bytes: [0xc0],                               cat: "shift", desc: "Extract unsigned high byte: R0 = (R0 & $FFFF) >> 8" },
  { id: 32, name: "MUL_3",   gsuAsm: "MULT #3",                              hudMnem: "MUL #3",  bytes: [0x3e, 0x83],                         cat: "shift", desc: "Hardware 8-bit signed multiply: R0 = i8(R0) * 3" },
  { id: 33, name: "MUL_A",   gsuAsm: "MULT R7",                              hudMnem: "MUL R7",  bytes: [0x87],                               cat: "shift", desc: "Hardware 8x8 signed multiply: R0 = i8(R0) * i8(R7)" },
  { id: 34, name: "MUL_B",   gsuAsm: "MULT R8",                              hudMnem: "MUL R8",  bytes: [0x88],                               cat: "shift", desc: "Hardware 8x8 signed multiply: R0 = i8(R0) * i8(R8)" },
  // 35..38: ROM-LUT Trig & Averaging Macros
  { id: 35, name: "SIN",     gsuAsm: "LOB; TO R14; ADD R9; GETBS",           hudMnem: "GETBS S", bytes: [0x9e, 0x1e, 0x59, 0x3f, 0xef],       cat: "trig",  desc: "Signed sine lookup via R9=$0100: R0 = SIN_LUT[R0 & $FF]" },
  { id: 36, name: "COS",     gsuAsm: "LOB; TO R14; ADD R10; GETBS",          hudMnem: "GETBS C", bytes: [0x9e, 0x1e, 0x5a, 0x3f, 0xef],       cat: "trig",  desc: "Signed cosine lookup via R10=$0200: R0 = COS_LUT[R0 & $FF]" },
  { id: 37, name: "MIX_A",   gsuAsm: "ADD R7; ASR",                          hudMnem: "MIX R7",  bytes: [0x57, 0x96],                         cat: "alu",   desc: "Smooth 50/50 blend with Temp A: R0 = (R0 + R7) >> 1" },
  { id: 38, name: "MIX_B",   gsuAsm: "ADD R8; ASR",                          hudMnem: "MIX R8",  bytes: [0x58, 0x96],                         cat: "alu",   desc: "Smooth 50/50 blend with Temp B: R0 = (R0 + R8) >> 1" },
  // 39: HALT
  { id: 39, name: "HALT",    gsuAsm: "EPILOGUE (COLOR; PLOT; LOOP; STOP)",   hudMnem: "STOP",    bytes: [],                                   cat: "halt",  desc: "End emitted body & append native hardware PLOT epilogue" },
];

export const OP_NAMES = [
  ...JIT_OPS.map((o) => o.name),
  ...VIBE_NAMES.map((v) => `<${v}>`),
];

const TRIT_DECODE = new Int8Array([0, 1, -1, 0]);

/* ============================================================================
 * Pure-Integer Helpers
 * ============================================================================ */

export function toI16(x) {
  return (x << 16) >> 16;
}

export function toI8(x) {
  return (x << 24) >> 24;
}

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

export function crc16Ccitt(bytes) {
  let crc = 0x0000;
  for (let i = 0; i < bytes.length; i++) {
    crc ^= bytes[i] << 8;
    for (let b = 0; b < 8; b++) {
      if (crc & 0x8000) crc = ((crc << 1) ^ 0x1021) & 0xffff;
      else crc = (crc << 1) & 0xffff;
    }
  }
  return crc;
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

export function fmtHex2(v) {
  return (v & 0xff).toString(16).toUpperCase().padStart(2, "0");
}

export function fmtHex4(v) {
  return (v & 0xffff).toString(16).toUpperCase().padStart(4, "0");
}

/* ============================================================================
 * SJIT v1 Binary Parser (62,184 B, Single GSU-2 Bank $41)
 * ============================================================================ */

function unpackTernaryBlock(bytes, dv, offset, m, k) {
  const rowBytes = k >> 2;
  const wbLen = m * rowBytes;
  const w = new Int8Array(m * k);
  let src = offset;
  let dst = 0;
  for (let r = 0; r < m; r++) {
    for (let rb = 0; rb < rowBytes; rb++) {
      const b = bytes[src++];
      w[dst++] = TRIT_DECODE[b & 3];
      w[dst++] = TRIT_DECODE[(b >> 2) & 3];
      w[dst++] = TRIT_DECODE[(b >> 4) & 3];
      w[dst++] = TRIT_DECODE[(b >> 6) & 3];
    }
  }
  const packedW = bytes.slice(offset, offset + wbLen);
  offset += wbLen;
  const bias = new Int8Array(m);
  for (let r = 0; r < m; r++) {
    bias[r] = dv.getInt8(offset + r);
  }
  offset += m;
  const multQ15 = dv.getUint16(offset, true);
  offset += 2;
  return { block: { m, k, w, packedW, bias, multQ15 }, nextOffset: offset };
}

export function parseSjitBin(arrayBuffer) {
  const bytes = new Uint8Array(arrayBuffer);
  if (bytes.length !== TOTAL_BYTES) {
    throw new Error(`Invalid jit_llm.bin size: expected ${TOTAL_BYTES}, got ${bytes.length}`);
  }
  const dv = new DataView(arrayBuffer);
  const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
  const version = bytes[4];
  if (magic !== "SJIT" || version !== 1) {
    throw new Error(`Unexpected binary header: ${magic} v${version}`);
  }

  const crcStored = dv.getUint16(0x1e, true);
  const chk = bytes.slice();
  chk[0x1e] = 0;
  chk[0x1f] = 0;
  const crcCalc = crc16Ccitt(chk);
  if (crcCalc !== crcStored) {
    throw new Error(`Binary checksum mismatch: 0x${fmtHex4(crcCalc)} != 0x${fmtHex4(crcStored)}`);
  }

  const sinLut = new Int8Array(256);
  const cosLut = new Int8Array(256);
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) {
    sinLut[i] = dv.getInt8(OFF_SIN_LUT + i);
    cosLut[i] = dv.getInt8(OFF_COS_LUT + i);
    tanhLut[i] = dv.getInt8(OFF_TANH_LUT + i);
  }
  const colorMap = bytes.slice(OFF_COLOR_MAP, OFF_COLOR_MAP + 256);
  const sigmoidLut = bytes.slice(OFF_SIGMOID_LUT, OFF_SIGMOID_LUT + 256);
  const expLut = bytes.slice(OFF_EXP_LUT, OFF_EXP_LUT + 256);
  const radLut = bytes.slice(OFF_RAD_LUT, OFF_RAD_LUT + VM_PIXELS);
  const angLut = bytes.slice(OFF_ANG_LUT, OFF_ANG_LUT + VM_PIXELS);
  const rinvLut = bytes.slice(OFF_RINV_LUT, OFF_RINV_LUT + VM_PIXELS);
  const emitTbl = bytes.slice(OFF_EMIT_TBL, OFF_EMIT_TBL + M_OUT * 8);
  const romBank41 = bytes.slice(0, OFF_EMIT_TBL);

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
    for (let d = 0; d < D_MODEL; d++) row[d] = dv.getInt8(base + d);
    emb.push(row);
  }

  let off = OFF_LAYERS;
  const layers = [];
  for (let l = 0; l < N_LAYERS; l++) {
    let r;
    r = unpackTernaryBlock(bytes, dv, off, D_MODEL, D_MODEL); const wz = r.block; off = r.nextOffset;
    r = unpackTernaryBlock(bytes, dv, off, D_MODEL, D_MODEL); const wh = r.block; off = r.nextOffset;
    r = unpackTernaryBlock(bytes, dv, off, D_MODEL, D_MODEL); const wo = r.block; off = r.nextOffset;
    r = unpackTernaryBlock(bytes, dv, off, D_FF, D_MODEL);    const wup = r.block; off = r.nextOffset;
    r = unpackTernaryBlock(bytes, dv, off, D_MODEL, D_FF);    const wdn = r.block; off = r.nextOffset;
    layers.push({ wz, wh, wo, wup, wdn });
  }
  if (off !== OFF_LM_HEAD) {
    throw new Error(`Layer offset mismatch: ${off} != ${OFF_LM_HEAD}`);
  }
  const lmRes = unpackTernaryBlock(bytes, dv, off, M_OUT, D_MODEL);
  if (lmRes.nextOffset !== TOTAL_BYTES) {
    throw new Error(`LM head end mismatch: ${lmRes.nextOffset} != ${TOTAL_BYTES}`);
  }

  return {
    crc16: crcStored,
    sinLut,
    cosLut,
    colorMap,
    sigmoidLut,
    tanhLut,
    expLut,
    radLut,
    angLut,
    rinvLut,
    emitTbl,
    romBank41,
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

function scaledDotRow(block, rowIdx, vec) {
  const k = block.k;
  const w = block.w;
  const base = rowIdx * k;
  let acc = 0;
  for (let i = 0; i < k; i++) {
    const wk = w[base + i];
    if (wk === 1) acc += vec[i];
    else if (wk === -1) acc -= vec[i];
  }
  const val = (acc * block.multQ15) >> 15;
  return clampI8(val + block.bias[rowIdx]);
}

export function stepLlmToken(model, tok, h) {
  const x = new Int8Array(model.emb[tok]);
  const sig = model.sigmoidLut;
  const th = model.tanhLut;
  const tmp = new Int8Array(D_FF);

  for (let l = 0; l < N_LAYERS; l++) {
    const lyr = model.layers[l];
    const hl = h[l];

    for (let i = 0; i < D_MODEL; i++) {
      const zPre = scaledDotRow(lyr.wz, i, x);
      const hPre = scaledDotRow(lyr.wh, i, x);
      const zU8 = sig[zPre + 128];
      const htI8 = th[hPre + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }

    for (let j = 0; j < D_MODEL; j++) {
      const oVal = scaledDotRow(lyr.wo, j, hl);
      x[j] = clampI8(x[j] + oVal);
    }

    for (let m = 0; m < D_FF; m++) {
      const u = scaledDotRow(lyr.wup, m, x);
      tmp[m] = u > 0 ? u : 0;
    }

    for (let j = 0; j < D_MODEL; j++) {
      const dVal = scaledDotRow(lyr.wdn, j, tmp);
      x[j] = clampI8(x[j] + dVal);
    }
  }

  const logits = new Int8Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) {
    logits[v] = scaledDotRow(model.lmHead, v, x);
  }
  return logits;
}

export function initLfsr(vibeId, seedU16) {
  const rng = ((seedU16 & 0xffff) ^ (((vibeId + 1) * 0x9e37) & 0xffff)) & 0xffff;
  return rng === 0 ? 0xace1 : rng;
}

export function stepLfsr(rng) {
  const lsb = rng & 1;
  let next = rng >>> 1;
  if (lsb) next ^= 0xb400;
  return next & 0xffff;
}

export function stateCrc16(h) {
  const raw = new Uint8Array(N_LAYERS * D_MODEL);
  let p = 0;
  for (let l = 0; l < N_LAYERS; l++) {
    for (let i = 0; i < D_MODEL; i++) raw[p++] = h[l][i] & 0xff;
  }
  return crc16Ccitt(raw);
}

export function sampleTop8(logits, expLut, rng, step) {
  const masked = new Int16Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) masked[v] = logits[v];
  if (step < MIN_LEN) masked[HALT_TOK] = -128;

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
  const weights = new Int32Array(TOP_K);
  let sumW = 0;
  for (let i = 0; i < TOP_K; i++) {
    let d = maxL - topVal[i];
    if (d > 255) d = 255;
    const w = expLut[d];
    weights[i] = w;
    sumW += w;
  }

  const nextRng = stepLfsr(rng);
  const thresh = ((nextRng & 0xff) * sumW) >> 8;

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
      name: OP_NAMES[topIdx[i]] || "?",
      hudMnem: JIT_OPS[topIdx[i]]?.hudMnem || "?",
      logit: topVal[i],
      weight: weights[i],
      prob: sumW > 0 ? weights[i] / sumW : 0,
    });
  }

  return { chosen, rng: nextRng, top8, thresh, sumW };
}

/**
 * Create a step-by-step generator that mirrors GsuLlmInit + GsuLlmStep + GsuJitEmitLastTok.
 */
export function createJitGenerator(model, vibeId, seedU16) {
  const h = Array.from({ length: N_LAYERS }, () => new Int8Array(D_MODEL));
  let rng = initLfsr(vibeId, seedU16);
  let tok = M_OUT + vibeId;
  let step = 0;
  let done = false;
  const prog = [];
  const stepDetails = [];
  const emittedBytes = [];

  return {
    get done() { return done; },
    get prog() { return prog; },
    get stepDetails() { return stepDetails; },
    get rng() { return rng; },
    get emittedBytes() { return emittedBytes; },
    get stateCrc16() { return stateCrc16(h); },
    nextToken() {
      if (done) return null;

      if (step === MAX_LEN - 1) {
        prog.push(HALT_TOK);
        const detail = {
          step,
          inTok: tok,
          outTok: HALT_TOK,
          forcedHalt: true,
          top8: [],
          thresh: 0,
          rngAfter: rng,
          sramAddr: SRAM_JIT_BODY + emittedBytes.length,
          emitted: [],
        };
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

      const sramAddr = SRAM_JIT_BODY + emittedBytes.length;
      const emitted = [];
      if (nextTok !== HALT_TOK) {
        const off = nextTok * 8;
        const n = model.emitTbl[off];
        for (let k = 0; k < n; k++) {
          const b = model.emitTbl[off + 1 + k];
          emitted.push(b);
          emittedBytes.push(b);
        }
      }

      const detail = {
        step,
        inTok: tok,
        outTok: nextTok,
        forcedHalt: false,
        top8: sampled.top8,
        thresh: sampled.thresh,
        rngAfter: rng,
        sramAddr,
        emitted,
      };
      stepDetails.push(detail);
      step++;
      if (nextTok === HALT_TOK) {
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

export function generateJitProgram(model, vibeId, seedU16) {
  const gen = createJitGenerator(model, vibeId, seedU16);
  gen.finishAll();
  return {
    prog: gen.prog,
    stepDetails: gen.stepDetails,
    rng: gen.rng,
    stateCrc16: gen.stateCrc16,
    codeBytes: new Uint8Array(gen.emittedBytes),
  };
}

/* ============================================================================
 * Raw SuperFX GSU-2 Machine-Code Emitter, Cart SRAM Builder & Disassembler
 * ============================================================================ */

export function emitGsu2Bytes(prog, emitTbl = null) {
  const out = [];
  for (let i = 0; i < prog.length; i++) {
    const tok = prog[i];
    if (tok === HALT_TOK) break;
    if (emitTbl) {
      const off = tok * 8;
      const n = emitTbl[off];
      for (let k = 0; k < n; k++) out.push(emitTbl[off + 1 + k]);
    } else {
      const raw = JIT_OPS[tok]?.bytes || [];
      for (let k = 0; k < raw.length; k++) out.push(raw[k]);
    }
  }
  return new Uint8Array(out);
}

/**
 * Assemble the complete 512-byte Cart SRAM I-cache block ($70:0100..$70:02FF):
 *   $70:0100..$70:012F : Fixed 48 B frame prologue (CACHE, ROMB=$41, row/px loop setup)
 *   $70:0130..         : AI-emitted raw GSU-2 machine code body (up to 162 B)
 *   right after body   : Fixed 87 B hardware COLOR/PLOT/LOOP/RPIX/STOP epilogue
 */
export function buildSramKernel(prog, emitTbl = null, appendEpilogue = true) {
  const body = emitGsu2Bytes(prog, emitTbl);
  const sram = new Uint8Array(512);
  sram.set(JIT_PROLOGUE_BYTES, 0);
  sram.set(body, JIT_PROLOGUE_BYTES.length);
  const epiStart = JIT_PROLOGUE_BYTES.length + body.length;
  if (appendEpilogue) {
    sram.set(JIT_EPILOGUE_BYTES, epiStart);
  }
  const totalBytes = appendEpilogue ? epiStart + JIT_EPILOGUE_BYTES.length : epiStart;
  return {
    sram,
    prologueBytes: JIT_PROLOGUE_BYTES,
    bodyBytes: body,
    epilogueBytes: appendEpilogue ? JIT_EPILOGUE_BYTES : new Uint8Array(0),
    bodyStartAddr: SRAM_JIT_BODY,
    epilogueStartAddr: SRAM_JIT_BASE + epiStart,
    totalBytes,
  };
}

/**
 * Disassemble emitted raw GSU-2 bytes at Cart SRAM $70:0130.. into structured lines.
 */
export function disassembleSramBody(prog, emitTbl = null) {
  const items = [];
  let offset = 0;
  for (let i = 0; i < prog.length; i++) {
    const tok = prog[i];
    const meta = JIT_OPS[tok] || JIT_OPS[HALT_TOK];
    if (tok === HALT_TOK) {
      items.push({
        idx: i,
        tok,
        name: meta.name,
        hudMnem: meta.hudMnem,
        gsuAsm: meta.gsuAsm,
        cat: meta.cat,
        desc: meta.desc,
        addr: SRAM_JIT_BODY + offset,
        offset,
        bytes: [],
        hexStr: "9E F6 00 03 … 00 01",
        isEpilogue: true,
        safetyTag: "FIXED EPILOGUE",
      });
      break;
    }

    const raw = [];
    if (emitTbl) {
      const off = tok * 8;
      const n = emitTbl[off];
      for (let k = 0; k < n; k++) raw.push(emitTbl[off + 1 + k]);
    } else {
      for (let k = 0; k < meta.bytes.length; k++) raw.push(meta.bytes[k]);
    }

    const safetyTag =
      meta.cat === "lut" || meta.cat === "trig"
        ? "ROM LUT (RO)"
        : meta.cat === "temp" || meta.cat === "load"
          ? "REG MOVE"
          : "REG ALU";

    items.push({
      idx: i,
      tok,
      name: meta.name,
      hudMnem: meta.hudMnem,
      gsuAsm: meta.gsuAsm,
      cat: meta.cat,
      desc: meta.desc,
      addr: SRAM_JIT_BODY + offset,
      offset,
      bytes: raw,
      hexStr: raw.map(fmtHex2).join(" "),
      isEpilogue: false,
      safetyTag,
    });
    offset += raw.length;
  }

  return {
    items,
    bodyBytesLen: offset,
    totalKernelBytes: JIT_PROLOGUE_BYTES.length + offset + JIT_EPILOGUE_BYTES.length,
  };
}

/* ============================================================================
 * Raw SuperFX GSU-2 Machine-Code Byte Decoder & Register Tracer
 * ============================================================================ */

/**
 * Execute ACTUAL emitted SuperFX GSU-2 opcode bytes for pixel (x, y, t).
 * Mirrors ref_jit.py exec_gsu2_bytes_pixel instruction for instruction.
 */
export function execGsu2BytesPixel(codeBytes, x, y, t, px, romBank41, colorMap) {
  const R = new Int16Array(16);
  R[0] = 0;
  R[1] = toI16(x);
  R[2] = toI16(y);
  R[3] = toI16(t);
  R[4] = toI16(x - 40);
  R[5] = toI16(y - 32);
  R[7] = 0;
  R[8] = 0;
  R[9] = OFF_SIN_LUT;
  R[10] = OFF_COS_LUT;
  R[11] = toI16(px);
  R[12] = toI16(VM_W - x);
  R[13] = SRAM_PX_TOP;
  R[14] = 0;

  let romBuf = 0;
  let sreg = 0;
  let dreg = 0;
  let alt1 = false;
  let alt2 = false;
  let bFlag = false;

  const resetPrefix = () => {
    sreg = 0;
    dreg = 0;
    alt1 = false;
    alt2 = false;
    bFlag = false;
  };

  const writeReg = (idx, val) => {
    R[idx] = toI16(val);
    if (idx === 14) {
      const addr = R[14] & 0xffff;
      romBuf = addr < romBank41.length ? romBank41[addr] : 0;
    }
  };

  let pc = 0;
  const n = codeBytes.length;
  while (pc < n) {
    const op = codeBytes[pc++];

    if (op >= 0x10 && op <= 0x1f) {
      const rn = op & 0x0f;
      if (bFlag) {
        writeReg(rn, R[sreg]);
        resetPrefix();
      } else {
        dreg = rn;
      }
    } else if (op >= 0x20 && op <= 0x2f) {
      const rn = op & 0x0f;
      sreg = rn;
      dreg = rn;
      bFlag = true;
    } else if (op === 0x3d) {
      alt1 = true;
    } else if (op === 0x3e) {
      alt2 = true;
    } else if (op === 0x3f) {
      alt1 = true;
      alt2 = true;
    } else if (op >= 0xb0 && op <= 0xbf) {
      const rn = op & 0x0f;
      if (bFlag) {
        writeReg(dreg, R[rn]);
        resetPrefix();
      } else {
        sreg = rn;
      }
    } else if (op >= 0x50 && op <= 0x5f) {
      const rn = op & 0x0f;
      if (!alt1 && !alt2) writeReg(dreg, R[sreg] + R[rn]);
      else if (!alt1 && alt2) writeReg(dreg, R[sreg] + rn);
      else throw new Error(`Unsupported ADD op 0x${fmtHex2(op)}`);
      resetPrefix();
    } else if (op >= 0x60 && op <= 0x6f) {
      const rn = op & 0x0f;
      if (!alt1 && !alt2) writeReg(dreg, R[sreg] - R[rn]);
      else if (!alt1 && alt2) writeReg(dreg, R[sreg] - rn);
      else throw new Error(`Unsupported SUB op 0x${fmtHex2(op)}`);
      resetPrefix();
    } else if (op >= 0x71 && op <= 0x7f) {
      const rn = op & 0x0f;
      if (!alt1 && !alt2) writeReg(dreg, R[sreg] & R[rn]);
      else if (!alt1 && alt2) writeReg(dreg, R[sreg] & rn);
      else throw new Error(`Unsupported AND op 0x${fmtHex2(op)}`);
      resetPrefix();
    } else if (op >= 0x80 && op <= 0x8f) {
      const rn = op & 0x0f;
      if (!alt1 && !alt2) writeReg(dreg, toI8(R[sreg]) * toI8(R[rn]));
      else if (alt1 && !alt2) writeReg(dreg, (R[sreg] & 0xff) * (R[rn] & 0xff));
      else if (!alt1 && alt2) writeReg(dreg, toI8(R[sreg]) * rn);
      else writeReg(dreg, (R[sreg] & 0xff) * rn);
      resetPrefix();
    } else if (op === 0x96) {
      writeReg(dreg, R[sreg] >> 1);
      resetPrefix();
    } else if (op === 0x9e) {
      writeReg(dreg, R[sreg] & 0xff);
      resetPrefix();
    } else if (op === 0xc0) {
      writeReg(dreg, (R[sreg] & 0xffff) >>> 8);
      resetPrefix();
    } else if (op >= 0xc1 && op <= 0xcf) {
      const rn = op & 0x0f;
      if (!alt1 && !alt2) writeReg(dreg, R[sreg] | R[rn]);
      else if (alt1 && !alt2) writeReg(dreg, R[sreg] ^ R[rn]);
      else if (!alt1 && alt2) writeReg(dreg, R[sreg] | rn);
      else writeReg(dreg, R[sreg] ^ rn);
      resetPrefix();
    } else if (op === 0xef) {
      if (!alt1 && !alt2) writeReg(dreg, romBuf & 0xff);
      else if (alt1 && alt2) writeReg(dreg, toI8(romBuf));
      else throw new Error(`Unsupported GETB variant`);
      resetPrefix();
    } else if (op >= 0xf0 && op <= 0xff) {
      const rn = op & 0x0f;
      const lo = codeBytes[pc++];
      const hi = codeBytes[pc++];
      writeReg(rn, lo | (hi << 8));
      resetPrefix();
    } else {
      throw new Error(`Unexpected GSU-2 opcode byte 0x${fmtHex2(op)} at pc=${pc - 1}`);
    }
  }

  return colorMap[R[0] & 0xff];
}

/**
 * Trace per-token execution of the real emitted GSU-2 bytes for pixel (x, y, t),
 * capturing full R0..R14 register snapshots after every step for the Register Stepper.
 */
export function traceGsu2Pixel(prog, x, y, t, model) {
  const px = y * VM_W + x;
  const romBank41 = model.romBank41;
  const disasm = disassembleSramBody(prog, model.emitTbl);

  const R = new Int16Array(16);
  R[0] = 0;
  R[1] = toI16(x);
  R[2] = toI16(y);
  R[3] = toI16(t);
  R[4] = toI16(x - 40);
  R[5] = toI16(y - 32);
  R[6] = 0;
  R[7] = 0;
  R[8] = 0;
  R[9] = OFF_SIN_LUT;
  R[10] = OFF_COS_LUT;
  R[11] = toI16(px);
  R[12] = toI16(VM_W - x);
  R[13] = SRAM_PX_TOP;
  R[14] = 0;
  R[15] = SRAM_JIT_BODY;

  let romBuf = 0;
  const steps = [];

  for (let idx = 0; idx < disasm.items.length; idx++) {
    const item = disasm.items[idx];
    const prevR = Array.from(R);

    if (item.isEpilogue) {
      const low = R[0] & 0xff;
      R[6] = OFF_COLOR_MAP;
      R[14] = (OFF_COLOR_MAP + low) & 0xffff;
      romBuf = romBank41[R[14]] || 0;
      R[0] = model.colorMap[low];
      R[15] = item.addr + JIT_EPILOGUE_BYTES.length;
      const changed = [];
      for (let r = 0; r <= 14; r++) {
        if (R[r] !== prevR[r]) changed.push(r);
      }
      steps.push({
        idx,
        item,
        pcBefore: item.addr,
        pcAfter: R[15] & 0xffff,
        regsBefore: prevR,
        regsAfter: Array.from(R),
        changed,
        romFetchAddr: R[14] & 0xffff,
        romFetchVal: romBuf,
        colorIdx: R[0] & 0xff,
      });
      break;
    }

    // Execute the exact bytes of this single emitted instruction sequence
    let sreg = 0;
    let dreg = 0;
    let alt1 = false;
    let alt2 = false;
    let bFlag = false;
    let romFetchAddr = -1;
    let romFetchVal = 0;

    const resetPrefix = () => {
      sreg = 0; dreg = 0; alt1 = false; alt2 = false; bFlag = false;
    };
    const writeReg = (regIdx, val) => {
      R[regIdx] = toI16(val);
      if (regIdx === 14) {
        const addr = R[14] & 0xffff;
        romBuf = addr < romBank41.length ? romBank41[addr] : 0;
        romFetchAddr = addr;
        romFetchVal = romBuf;
      }
    };

    const bytes = item.bytes;
    let pc = 0;
    while (pc < bytes.length) {
      const op = bytes[pc++];
      if (op >= 0x10 && op <= 0x1f) {
        const rn = op & 0x0f;
        if (bFlag) { writeReg(rn, R[sreg]); resetPrefix(); } else { dreg = rn; }
      } else if (op >= 0x20 && op <= 0x2f) {
        const rn = op & 0x0f; sreg = rn; dreg = rn; bFlag = true;
      } else if (op === 0x3d) {
        alt1 = true;
      } else if (op === 0x3e) {
        alt2 = true;
      } else if (op === 0x3f) {
        alt1 = true; alt2 = true;
      } else if (op >= 0xb0 && op <= 0xbf) {
        const rn = op & 0x0f;
        if (bFlag) { writeReg(dreg, R[rn]); resetPrefix(); } else { sreg = rn; }
      } else if (op >= 0x50 && op <= 0x5f) {
        const rn = op & 0x0f;
        writeReg(dreg, !alt2 ? R[sreg] + R[rn] : R[sreg] + rn);
        resetPrefix();
      } else if (op >= 0x60 && op <= 0x6f) {
        const rn = op & 0x0f;
        writeReg(dreg, !alt2 ? R[sreg] - R[rn] : R[sreg] - rn);
        resetPrefix();
      } else if (op >= 0x71 && op <= 0x7f) {
        const rn = op & 0x0f;
        writeReg(dreg, !alt2 ? R[sreg] & R[rn] : R[sreg] & rn);
        resetPrefix();
      } else if (op >= 0x80 && op <= 0x8f) {
        const rn = op & 0x0f;
        if (!alt1 && !alt2) writeReg(dreg, toI8(R[sreg]) * toI8(R[rn]));
        else if (alt1 && !alt2) writeReg(dreg, (R[sreg] & 0xff) * (R[rn] & 0xff));
        else if (!alt1 && alt2) writeReg(dreg, toI8(R[sreg]) * rn);
        else writeReg(dreg, (R[sreg] & 0xff) * rn);
        resetPrefix();
      } else if (op === 0x96) {
        writeReg(dreg, R[sreg] >> 1); resetPrefix();
      } else if (op === 0x9e) {
        writeReg(dreg, R[sreg] & 0xff); resetPrefix();
      } else if (op === 0xc0) {
        writeReg(dreg, (R[sreg] & 0xffff) >>> 8); resetPrefix();
      } else if (op >= 0xc1 && op <= 0xcf) {
        const rn = op & 0x0f;
        if (!alt1 && !alt2) writeReg(dreg, R[sreg] | R[rn]);
        else if (alt1 && !alt2) writeReg(dreg, R[sreg] ^ R[rn]);
        else if (!alt1 && alt2) writeReg(dreg, R[sreg] | rn);
        else writeReg(dreg, R[sreg] ^ rn);
        resetPrefix();
      } else if (op === 0xef) {
        writeReg(dreg, alt1 && alt2 ? toI8(romBuf) : (romBuf & 0xff));
        resetPrefix();
      } else if (op >= 0xf0 && op <= 0xff) {
        const rn = op & 0x0f;
        const lo = bytes[pc++];
        const hi = bytes[pc++];
        writeReg(rn, lo | (hi << 8));
        resetPrefix();
      }
    }

    R[15] = item.addr + bytes.length;
    const changed = [];
    for (let r = 0; r <= 14; r++) {
      if (R[r] !== prevR[r]) changed.push(r);
    }

    steps.push({
      idx,
      item,
      pcBefore: item.addr,
      pcAfter: R[15] & 0xffff,
      regsBefore: prevR,
      regsAfter: Array.from(R),
      changed,
      romFetchAddr,
      romFetchVal,
      colorIdx: model.colorMap[R[0] & 0xff],
    });
  }

  return {
    x,
    y,
    t: toI16(t),
    px,
    steps,
    finalColorIdx: steps.length > 0 ? steps[steps.length - 1].colorIdx : model.colorMap[0],
  };
}

/**
 * Fast exact 80x64 JIT frame renderer (matches execGsu2BytesPixel for every pixel).
 * Optional stopAfterIdx renders intermediate visual state after instruction `stopAfterIdx`.
 */
export function renderJitFrame(prog, t, model, outFb = new Uint8Array(VM_PIXELS), stopAfterIdx = -1) {
  const sinLut = model.sinLut;
  const cosLut = model.cosLut;
  const colorMap = model.colorMap;
  const radLut = model.radLut;
  const angLut = model.angLut;
  const rinvLut = model.rinvLut;
  const t16 = toI16(t);
  const limit = stopAfterIdx >= 0 ? Math.min(prog.length, stopAfterIdx + 1) : prog.length;

  let px = 0;
  for (let y = 0; y < VM_H; y++) {
    const cy = y - 32;
    for (let x = 0; x < VM_W; x++) {
      const cx = x - 40;
      let r0 = 0;
      let r7 = 0;
      let r8 = 0;

      for (let i = 0; i < limit; i++) {
        const op = prog[i];
        switch (op) {
          case 0: r0 = x; break;
          case 1: r0 = y; break;
          case 2: r0 = t16; break;
          case 3: r0 = cx; break;
          case 4: r0 = cy; break;
          case 5: r0 = radLut[px]; break;
          case 6: r0 = angLut[px]; break;
          case 7: r0 = rinvLut[px]; break;
          case 8: r7 = r0; break;
          case 9: r8 = r0; break;
          case 10: r0 = r7; break;
          case 11: r0 = r8; break;
          case 12: r0 = ((r0 + x) << 16) >> 16; break;
          case 13: r0 = ((r0 + y) << 16) >> 16; break;
          case 14: r0 = ((r0 + t16) << 16) >> 16; break;
          case 15: r0 = ((r0 + cx) << 16) >> 16; break;
          case 16: r0 = ((r0 + cy) << 16) >> 16; break;
          case 17: r0 = ((r0 + r7) << 16) >> 16; break;
          case 18: r0 = ((r0 + r8) << 16) >> 16; break;
          case 19: r0 = ((r0 - x) << 16) >> 16; break;
          case 20: r0 = ((r0 - y) << 16) >> 16; break;
          case 21: r0 = ((r0 - t16) << 16) >> 16; break;
          case 22: r0 = ((r0 - r7) << 16) >> 16; break;
          case 23: r0 = ((r0 - r8) << 16) >> 16; break;
          case 24: r0 = ((r0 ^ r7) << 16) >> 16; break;
          case 25: r0 = ((r0 ^ r8) << 16) >> 16; break;
          case 26: r0 = ((r0 ^ x) << 16) >> 16; break;
          case 27: r0 = ((r0 ^ y) << 16) >> 16; break;
          case 28: r0 = ((r0 & r7) << 16) >> 16; break;
          case 29: r0 = ((r0 + r0) << 16) >> 16; break;
          case 30: r0 = r0 >> 1; break;
          case 31: r0 = (r0 & 0xffff) >>> 8; break;
          case 32: r0 = ((((r0 << 24) >> 24) * 3) << 16) >> 16; break;
          case 33: r0 = ((((r0 << 24) >> 24) * ((r7 << 24) >> 24)) << 16) >> 16; break;
          case 34: r0 = ((((r0 << 24) >> 24) * ((r8 << 24) >> 24)) << 16) >> 16; break;
          case 35: r0 = sinLut[r0 & 0xff]; break;
          case 36: r0 = cosLut[r0 & 0xff]; break;
          case 37: r0 = (((r0 + r7) << 16) >> 16) >> 1; break;
          case 38: r0 = (((r0 + r8) << 16) >> 16) >> 1; break;
          case 39: i = limit; break;
        }
      }
      outFb[px++] = colorMap[r0 & 0xff];
    }
  }
  return outFb;
}

/**
 * Scalar frame render executing the actual emitted GSU-2 opcode bytes from Cart SRAM.
 */
export function renderJitFrameFromBytes(codeBytes, t, model, outFb = new Uint8Array(VM_PIXELS)) {
  const romBank41 = model.romBank41;
  const colorMap = model.colorMap;
  let px = 0;
  for (let y = 0; y < VM_H; y++) {
    for (let x = 0; x < VM_W; x++) {
      outFb[px] = execGsu2BytesPixel(codeBytes, x, y, t, px, romBank41, colorMap);
      px++;
    }
  }
  return outFb;
}

/* ============================================================================
 * Authentic 4bpp SNES HUD Font Parser & 256x224 Mode 3 Screen Composer
 * Matches snes-ai-jit/rom/src/main.asm & rom/out/hud_font.bin (256 tiles)
 * ============================================================================ */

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

export function blitRaw160(fb80, paletteRgba, rgba160) {
  let src = 0;
  for (let y = 0; y < VM_H; y++) {
    const r0 = y * 2 * 160;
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

export function blitRaw80(fb80, paletteRgba, rgba80) {
  for (let i = 0; i < VM_PIXELS; i++) rgba80[i] = paletteRgba[fb80[i]];
}

/**
 * Compose full 256x224 SNES Mode 3 screen matching snes-ai-jit/rom/src/main.asm:
 *   - BG1 8bpp 160x128 (80x64 doubled 2x2) at (48, 24) [cols 6..25, rows 3..18]
 *   - BG2 4bpp beveled 1993 SuperFX HUD with H/V-flipped clasps, side FPS/JIT LED gauges,
 *     live Cart SRAM $70:0130 hex dump + real GSU-2 disassembly terminal (or SNES controls dock)
 */
export function composeJitScreen(fb80, paletteRgba, hudState, hudTiles, rgba256) {
  const bg = paletteRgba[0];
  rgba256.fill(bg);

  // Blit BG1 160x128 at (48, 24) -> cols 6..25, rows 3..18
  if (fb80) {
    let src = 0;
    for (let y = 0; y < VM_H; y++) {
      const dst0 = (24 + y * 2) * 256 + 48;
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

  if (!hudTiles || hudTiles.length < 256) return;

  const drawTile = (tileIdx, col, row, hFlip = false, vFlip = false) => {
    const tile = hudTiles[tileIdx & 0xff];
    if (!tile || col < 0 || col >= 32 || row < 0 || row >= 28) return;
    const x0 = col * 8;
    const y0 = row * 8;
    for (let ty = 0; ty < 8; ty++) {
      const sy = vFlip ? 7 - ty : ty;
      const dstRow = (y0 + ty) * 256 + x0;
      const tRow = sy * 8;
      for (let tx = 0; tx < 8; tx++) {
        const sx = hFlip ? 7 - tx : tx;
        const c = tile[tRow + sx];
        if (c !== 0) rgba256[dstRow + tx] = paletteRgba[c];
      }
    }
  };

  // colorMode: 0 = white ($00..$3F), 1 = gold ($40..$7F), 2 = slate ($80..$BF)
  const drawStr = (str, col, row, colorMode = 0) => {
    const base = colorMode === 1 ? 64 : colorMode === 2 ? 128 : 0;
    for (let i = 0; i < str.length; i++) {
      const code = str.charCodeAt(i);
      if (code >= 32 && code <= 95 && col + i < 32) {
        drawTile(base + (code - 32), col + i, row);
      }
    }
  };

  // ---- Row 0: Title Bar ----
  drawTile(0xc9, 1, 0);
  drawStr("RAW GSU-2 JIT", 3, 0, 0);
  drawTile(0xd0, 18, 0);
  drawStr("ZERO-VM GSU", 20, 0, 2);

  // ---- Row 1: Vibe Pill + Seed + [GEN] Bar or FPS ----
  const vibeName = VIBE_NAMES[hudState.vibeId] || "PLASMA";
  drawTile(0xca, 1, 1);
  drawStr(vibeName, 2, 1, 1);
  drawTile(0xca, 2 + vibeName.length, 1, true, false);

  const seedStr = String((hudState.seed ?? 0) % 10000).padStart(4, "0");
  drawStr("SD:", 11, 1, 2);
  drawStr(seedStr, 14, 1, 0);

  const prog = hudState.prog || [];
  if (hudState.generating) {
    drawStr("GEN", 20, 1, 1);
    let filled = 0;
    if (prog.length > 0) {
      filled = Math.min(7, (prog.length >> 2) + 1);
    }
    for (let k = 0; k < 7; k++) {
      let tid;
      let hf = false;
      if (k === 0) {
        tid = filled > 0 ? 0xd8 : 0xd7;
      } else if (k === 6) {
        tid = filled >= 7 ? 0xd8 : 0xd7;
        hf = true;
      } else if (k >= filled) {
        tid = 0xd4;
      } else if (k + 1 === filled) {
        tid = 0xd6;
      } else {
        tid = 0xd5;
      }
      drawTile(tid, 24 + k, 1, hf, false);
    }
  } else {
    drawTile(hudState.paused ? 0xcd : 0xcc, 23, 1);
    const fpsStr = String(Math.max(0, Math.min(99, Math.round(hudState.fps ?? 20)))).padStart(2, "0");
    drawStr(fpsStr, 25, 1, 0);
    drawStr("FPS", 28, 1, 1);
  }

  // ---- Row 2: Top Beveled CRT Bezel (cols 5..26) ----
  drawTile(0xc4, 5, 2);
  drawTile(0xc5, 6, 2);
  for (let c = 7; c <= 13; c++) drawTile(0xc0, c, 2);
  for (let c = 14; c <= 17; c++) drawTile(0xc1, c, 2);
  for (let c = 18; c <= 24; c++) drawTile(0xc0, c, 2);
  drawTile(0xc5, 25, 2, true, false);
  drawTile(0xc4, 26, 2, true, false);

  // ---- Rows 3..18: Left & Right Beveled CRT Rails ----
  for (let ty = 0; ty < 16; ty++) {
    const r = 3 + ty;
    let tid = 0xc2;
    let vf = false;
    if (ty === 0) tid = 0xc6;
    else if (ty === 15) { tid = 0xc6; vf = true; }
    else if (ty === 7 || ty === 8) tid = 0xc3;
    drawTile(tid, 5, r, false, vf);
    drawTile(tid, 26, r, true, vf);
  }

  // ---- Row 19: Bottom Beveled CRT Bezel ----
  drawTile(0xc4, 5, 19, false, true);
  drawTile(0xc5, 6, 19, false, true);
  for (let c = 7; c <= 13; c++) drawTile(0xc0, c, 19, false, true);
  for (let c = 14; c <= 17; c++) drawTile(0xc1, c, 19, false, true);
  for (let c = 18; c <= 24; c++) drawTile(0xc0, c, 19, false, true);
  drawTile(0xc5, 25, 19, true, true);
  drawTile(0xc4, 26, 19, true, true);

  // ---- Side Vertical LED Gauges (FPS on col 2, JIT on col 29) ----
  drawStr("FPS", 1, 5, 2);
  drawTile(0xdc, 2, 6);
  drawTile(0xdc, 2, 15, false, true);

  drawStr("JIT", 28, 5, 2);
  drawTile(0xdc, 29, 6);
  drawTile(0xdc, 29, 15, false, true);

  const drawVerticalGauge = (col, litCount) => {
    for (let i = 0; i < 8; i++) {
      const h = 8 - i; // 8 (top) down to 1 (bottom)
      let tid = 0xdd;
      if (h === litCount) tid = 0xdf;
      else if (h < litCount) tid = 0xde;
      drawTile(tid, col, 7 + i);
    }
  };

  const fpsLit = hudState.generating
    ? 0
    : Math.max(1, Math.min(8, ((Math.round(hudState.fps ?? 20) * 3) >> 3)));
  const jitLit = prog.length === 0 ? 0 : Math.max(1, Math.min(8, Math.floor(prog.length / 3)));
  drawVerticalGauge(2, fpsLit);
  drawVerticalGauge(29, jitLit);

  // ---- Rows 20..22: Cyberdeck Terminal Brackets ----
  drawTile(0xe4, 0, 20);
  drawTile(0xe4, 31, 20, true, false);
  drawTile(0xe5, 0, 21);
  drawTile(0xe5, 31, 21, true, false);
  drawTile(0xe4, 0, 22, false, true);
  drawTile(0xe4, 31, 22, true, true);

  if (hudState.showAsm !== false) {
    // Row 20: "$70:0130: XX XX XX XX XX XX XX"
    drawStr("$70:0130", 1, 20, 1);
    drawStr(":", 9, 20, 2);
    const bodyBytes = hudState.bodyBytes || [];
    const nHex = Math.min(7, bodyBytes.length);
    for (let i = 0; i < nHex; i++) {
      drawStr(fmtHex2(bodyBytes[i]), 11 + i * 3, 20, 0);
    }

    // Rows 21..22: Real GSU-2 Disassembly
    drawStr("GSU", 1, 21, 1);
    drawTile(0xcf, 4, 21);
    let curRow = 0;
    let curCol = 6;
    for (let i = 0; i < prog.length; i++) {
      const tok = Math.min(HALT_TOK, Math.max(0, prog[i] | 0));
      const mnem = JIT_OPS[tok]?.hudMnem || "STOP";
      if (curCol + mnem.length > 30) {
        curRow++;
        if (curRow >= 2) break;
        curCol = 1;
      }
      const isGold = (tok >= 5 && tok <= 7) || tok === 35 || tok === 36 || tok === 39;
      drawStr(mnem, curCol, 21 + curRow, isGold ? 1 : 0);
      curCol += mnem.length + 1;
    }
    if (hudState.generating && curRow < 2) {
      if (curCol >= 31) {
        curRow++;
        curCol = 1;
      }
      if (curRow < 2) drawTile(0xce, curCol, 21 + curRow);
    }
  } else {
    // Toggled via X: Framed Iconified SNES Controls Panel
    drawStr("SNES CONTROLS", 9, 20, 1);
    let c = 1;
    drawTile(0xea, c++, 21); drawStr("JIT ", c, 21, 2); c += 4;
    drawTile(0xec, c++, 21); drawTile(0xed, c++, 21); drawStr("VIBE ", c, 21, 2); c += 5;
    drawTile(0xee, c++, 21); drawStr("SEED ", c, 21, 2); c += 5;
    drawTile(0xeb, c++, 21); drawStr("ASM ", c, 21, 2); c += 4;
    drawTile(0xef, c++, 21); drawTile(0xf0, c++, 21); drawStr("PAUSE", c, 21, 2);
    drawStr("PRESS X FOR LIVE GSU-2 HEX", 2, 22, 2);
  }

  // ---- Row 23: Telemetry Bar ----
  const llmSec = Math.min(9.99, Math.max(0, hudState.llmSec ?? 2.33));
  const bodyLen = Math.min(999, (hudState.bodyBytes || []).length);
  const tStr = String(Math.abs(hudState.time ?? 0) % 10000).padStart(4, "0");

  drawStr("LLM:", 1, 23, 2);
  drawStr(llmSec.toFixed(2), 5, 23, 0);
  drawStr("S", 9, 23, 1);

  drawStr(String(bodyLen).padStart(3, "0"), 11, 23, 0);
  drawStr("B", 14, 23, 1);

  drawStr("T:", 16, 23, 2);
  drawStr(tStr, 18, 23, 0);

  if (hudState.generating) {
    drawTile(0xca, 25, 23);
    drawTile(0xce, 26, 23);
    drawStr("GEN", 27, 23, 1);
    drawTile(0xca, 30, 23, true, false);
  } else if (hudState.paused) {
    drawTile(0xcb, 25, 23);
    drawTile(0xcd, 26, 23);
    drawStr("PAU", 27, 23, 2);
    drawTile(0xcb, 30, 23, true, false);
  } else {
    drawTile(0xca, 25, 23);
    drawTile(0xcc, 26, 23);
    drawStr("JIT", 27, 23, 1);
    drawTile(0xca, 30, 23, true, false);
  }
}
