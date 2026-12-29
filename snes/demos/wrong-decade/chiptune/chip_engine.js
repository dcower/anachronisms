/**
 * Bit-exact pure-integer JS engine for the WRONG DECADE CHIP v1 1.58-bit ternary MinGRU
 * (chiptune_weights.bin, 17,202 B) + vocab_tables.bin (1,024 B) + seed_table.bin (32 B)
 * + Sony S-DSP BRR decoder + InfiniteChipSession persistent-state streamer.
 *
 * Matches snes/demos/wrong-decade/ml/ref_chiptune.py and ml/SPEC.md v1.1 bit-for-bit.
 */

// =============================================================================
// Constants (ml/SPEC.md v1.1)
// =============================================================================

export const MAGIC = "CHIP";
export const VERSION = 1;

export const N_LAYERS = 2;
export const D_MODEL = 64;
export const D_FF = 32;
export const VOCAB_SIZE = 112;
export const M_OUT = 96;
export const TOP_K = 8;
export const N_TEMPS = 4;
export const DEFAULT_TEMP = 1;
export const TEMPERATURES = [0.50, 0.72, 0.90, 1.15];
export const TEMP_NAMES = ["Tight", "Balanced", "Lively", "Wild"];

export const N_CHORDS = 12;
export const N_ARP_STYLES = 3;
export const N_BASS_WORDS = 16;
export const N_DRUM_GROOVE = 16;
export const N_DRUM_FILL = 8;
export const N_DRUM_WORDS = N_DRUM_GROOVE + N_DRUM_FILL; // 24
export const N_MEL_PITCHES = 24;
export const N_MEL_DUR_FX = 16;

// Output token bases (0..95)
export const CHORD_BASE = 0;
export const ARP_STYLE_BASE = 12;
export const BASS_WORD_BASE = 16;
export const DRUM_GROOVE_BASE = 32;
export const DRUM_FILL_BASE = 48;
export const MEL_PITCH_BASE = 56;
export const MEL_REST_TOK = 56;
export const MEL_DUR_BASE = 80;

// Conditioning prefix tokens (96..111)
export const ROLE_CHORDS_A = 96;
export const ROLE_CHORDS_B = 97;
export const ROLE_ARP = 98;
export const ROLE_BASS_A = 99;
export const ROLE_BASS_B = 100;
export const ROLE_DRUMS_A = 101;
export const ROLE_DRUMS_B = 102;
export const ROLE_DRUM_FILL = 103;
export const ROLE_LEAD_A = 104;
export const ROLE_LEAD_B = 105;
export const ROLE_LEAD_AP = 106;
export const ROLE_COUNTER = 107;
export const ROLE_OUTRO = 108;
export const TOK_BOS = 109;

// chiptune_weights.bin offsets (17,202 B = 0x4332)
export const OFF_SIGMOID = 0x0100;
export const OFF_TANH = 0x0200;
export const OFF_EXP = 0x0300;
export const OFF_EMB = 0x0700;
export const OFF_LAYERS = 0x2300;
export const LAYER_STRIDE = 3304;
export const OFF_LM_HEAD = 0x3CD0;
export const TOTAL_WEIGHT_BYTES = 0x4332; // 17,202 B

// vocab_tables.bin offsets (1,024 B = 0x0400)
export const VOCAB_OFF_CHORDS = 0x0000;
export const VOCAB_OFF_PITCH = 0x0024;
export const VOCAB_OFF_DUR_FX = 0x003C;
export const VOCAB_OFF_BLIP = 0x005C;
export const VOCAB_OFF_BASS_WORDS = 0x0080;
export const VOCAB_OFF_DRUM_WORDS = 0x00C0;
export const VOCAB_OFF_BAR_ORDER = 0x0120;
export const VOCAB_OFF_CRC = 0x03FE;
export const TOTAL_VOCAB_BYTES = 0x0400;

// Drum bitmask (SPC_ABI.md §5.1)
export const DRUM_K = 0x01;
export const DRUM_S = 0x02;
export const DRUM_CH = 0x04;
export const DRUM_OH = 0x08;
export const DRUM_CR = 0x10;
export const DRUM_TH = 0x20;
export const DRUM_TM = 0x40;
export const DRUM_TL = 0x80;

export const CHORD_NAMES = [
  "Am", "F", "C", "G", "Dm", "Em", "E", "Esus4",
  "Am_oct", "G_oct", "Asus4", "C_oct",
];

export const ARP_STYLE_NAMES = ["16th Gate", "8th Gate", "Sustain"];

export const SYNTH_BANKS = [
  { id: "auto", label: "Auto (Arc)" },
  { id: "pwm1975", label: "1975 PWM" },
  { id: "arcade1994", label: "1994 Arcade" },
  { id: "saw2029", label: "2029 Saw" },
  { id: "lsd", label: "LSD Acid" },
  { id: "velvet", label: "Velvet Tri" },
];

export const NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];

export function midiToName(midi) {
  if (midi === 0x00) return "...";
  if (midi === 0x01) return "---";
  return `${NOTE_NAMES[midi % 12]}${Math.floor(midi / 12) - 1}`;
}

export function keyNameForTranspose(semitones) {
  // Base key is A minor (pitch class 9)
  const pc = ((9 + semitones) % 12 + 12) % 12;
  return `${NOTE_NAMES[pc]}m`;
}

// =============================================================================
// Integer Math & CRC-16/CCITT
// =============================================================================

export function clampI8(x) {
  if (x < -127) return -127;
  if (x > 127) return 127;
  return x;
}

export function crc16Ccitt(u8, start = 0, end = u8.length) {
  let crc = 0x0000;
  for (let i = start; i < end; i++) {
    crc ^= u8[i] << 8;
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

function toI8(b) {
  return b >= 128 ? b - 256 : b;
}

// =============================================================================
// Binary Parsers
// =============================================================================

function unpackTernaryBlock(u8, offset, rows, cols) {
  const stride = cols >> 2;
  const weights = new Int8Array(rows * cols);
  let pos = offset;
  let wIdx = 0;

  for (let r = 0; r < rows; r++) {
    for (let s = 0; s < stride; s++) {
      const byte = u8[pos++];
      for (let k = 0; k < 4; k++) {
        const code = (byte >> (2 * k)) & 0x3;
        weights[wIdx++] = code === 1 ? 1 : code === 2 ? -1 : 0;
      }
    }
  }

  const bias = new Int8Array(rows);
  for (let r = 0; r < rows; r++) {
    bias[r] = toI8(u8[pos++]);
  }

  const multQ15 = u8[pos] | (u8[pos + 1] << 8);
  pos += 2;

  return {
    block: { rows, cols, weights, bias, multQ15 },
    nextOffset: pos,
  };
}

export function parseWeights(arrayBuffer) {
  const u8 = arrayBuffer instanceof Uint8Array ? arrayBuffer : new Uint8Array(arrayBuffer);
  if (u8.byteLength !== TOTAL_WEIGHT_BYTES) {
    throw new Error(`Expected chiptune_weights.bin size ${TOTAL_WEIGHT_BYTES} B, got ${u8.byteLength} B`);
  }

  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  const version = u8[4];
  const nLayers = u8[5];
  const dModel = u8[6];
  const dFf = u8[7];
  const vocabSize = u8[8];
  const mOut = u8[9];
  const topK = u8[10];
  const nTemps = u8[11];

  if (magic !== MAGIC || version !== VERSION) {
    throw new Error(`Invalid weights header: ${magic} v${version}`);
  }
  if (
    nLayers !== N_LAYERS ||
    dModel !== D_MODEL ||
    dFf !== D_FF ||
    vocabSize !== VOCAB_SIZE ||
    mOut !== M_OUT ||
    topK !== TOP_K ||
    nTemps !== N_TEMPS
  ) {
    throw new Error("Unexpected CHIP v1 architecture dimensions");
  }

  const view = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const crcStored = view.getUint16(0x1c, true);
  const totalBytes = view.getUint16(0x1e, true);
  if (totalBytes !== TOTAL_WEIGHT_BYTES) {
    throw new Error(`Header totalBytes mismatch: ${totalBytes} != ${TOTAL_WEIGHT_BYTES}`);
  }

  const copy = new Uint8Array(u8);
  copy[0x1c] = 0;
  copy[0x1d] = 0;
  const crcCalc = crc16Ccitt(copy);
  if (crcCalc !== crcStored) {
    throw new Error(
      `chiptune_weights.bin CRC mismatch: ${crcCalc.toString(16)} != ${crcStored.toString(16)}`
    );
  }

  const sigmoidLut = new Uint8Array(u8.slice(OFF_SIGMOID, OFF_SIGMOID + 256));
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) tanhLut[i] = toI8(u8[OFF_TANH + i]);

  const expLuts = [];
  for (let t = 0; t < N_TEMPS; t++) {
    expLuts.push(new Uint8Array(u8.slice(OFF_EXP + t * 256, OFF_EXP + (t + 1) * 256)));
  }

  const emb = new Int8Array(VOCAB_SIZE * D_MODEL);
  for (let i = 0; i < emb.length; i++) emb[i] = toI8(u8[OFF_EMB + i]);

  const layers = [];
  let pos = OFF_LAYERS;
  for (let l = 0; l < N_LAYERS; l++) {
    const start = pos;
    let r;
    r = unpackTernaryBlock(u8, pos, D_MODEL, D_MODEL);
    const wZ = r.block;
    pos = r.nextOffset;

    r = unpackTernaryBlock(u8, pos, D_MODEL, D_MODEL);
    const wH = r.block;
    pos = r.nextOffset;

    r = unpackTernaryBlock(u8, pos, D_FF, D_MODEL);
    const wUp = r.block;
    pos = r.nextOffset;

    r = unpackTernaryBlock(u8, pos, D_MODEL, D_FF);
    const wDn = r.block;
    pos = r.nextOffset;

    if (pos - start !== LAYER_STRIDE) {
      throw new Error(`Layer ${l} stride mismatch: ${pos - start} != ${LAYER_STRIDE}`);
    }
    layers.push({ wZ, wH, wUp, wDn });
  }

  if (pos !== OFF_LM_HEAD) {
    throw new Error(`LM_HEAD offset mismatch: ${pos} != ${OFF_LM_HEAD}`);
  }
  const lmRes = unpackTernaryBlock(u8, pos, M_OUT, D_MODEL);
  if (lmRes.nextOffset !== TOTAL_WEIGHT_BYTES) {
    throw new Error(`End offset mismatch: ${lmRes.nextOffset} != ${TOTAL_WEIGHT_BYTES}`);
  }

  return {
    crc16: crcStored,
    totalBytes,
    sigmoidLut,
    tanhLut,
    expLuts,
    emb,
    layers,
    lmHead: lmRes.block,
  };
}

export function parseVocabTables(arrayBuffer) {
  const u8 = arrayBuffer instanceof Uint8Array ? arrayBuffer : new Uint8Array(arrayBuffer);
  if (u8.byteLength !== TOTAL_VOCAB_BYTES) {
    throw new Error(`Expected vocab_tables.bin size ${TOTAL_VOCAB_BYTES} B, got ${u8.byteLength} B`);
  }

  const view = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const crcStored = view.getUint16(VOCAB_OFF_CRC, true);
  const crcCalc = crc16Ccitt(u8, 0, VOCAB_OFF_CRC);
  if (crcCalc !== crcStored) {
    throw new Error(
      `vocab_tables.bin CRC mismatch: ${crcCalc.toString(16)} != ${crcStored.toString(16)}`
    );
  }

  const chordTable = [];
  for (let i = 0; i < N_CHORDS; i++) {
    const o = VOCAB_OFF_CHORDS + i * 3;
    chordTable.push({
      arpRoot: u8[o],
      arpXy: u8[o + 1],
      bassRoot: u8[o + 2],
    });
  }

  const pitchTable = new Uint8Array(u8.slice(VOCAB_OFF_PITCH, VOCAB_OFF_PITCH + N_MEL_PITCHES));

  const durFxTable = [];
  for (let i = 0; i < N_MEL_DUR_FX; i++) {
    const o = VOCAB_OFF_DUR_FX + i * 2;
    durFxTable.push({ dur: u8[o], fx: u8[o + 1] });
  }

  const blipScaleLut = new Uint8Array(u8.slice(VOCAB_OFF_BLIP, VOCAB_OFF_BLIP + 16));

  const bassWords = [];
  for (let i = 0; i < N_BASS_WORDS; i++) {
    const o = VOCAB_OFF_BASS_WORDS + i * 4;
    bassWords.push(new Uint8Array(u8.slice(o, o + 4)));
  }

  const drumWords = [];
  for (let i = 0; i < N_DRUM_WORDS; i++) {
    const o = VOCAB_OFF_DRUM_WORDS + i * 4;
    drumWords.push(new Uint8Array(u8.slice(o, o + 4)));
  }

  const barOrder = [];
  for (let i = 0; i < 38; i++) {
    const o = VOCAB_OFF_BAR_ORDER + i * 8;
    barOrder.push(new Uint8Array(u8.slice(o, o + 8)));
  }

  return {
    crc16: crcStored,
    chordTable,
    pitchTable,
    durFxTable,
    blipScaleLut,
    bassWords,
    drumWords,
    barOrder,
  };
}

export function parseSeedTable(arrayBuffer) {
  const u8 = arrayBuffer instanceof Uint8Array ? arrayBuffer : new Uint8Array(arrayBuffer);
  const view = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);
  const count = Math.floor(u8.byteLength / 2);
  const seeds = [];
  for (let i = 0; i < count; i++) {
    seeds.push(view.getUint16(i * 2, true));
  }
  return seeds;
}

export async function loadChipAssets(basePath = "..") {
  const [wResp, vResp, sResp] = await Promise.all([
    fetch(`${basePath}/ml/out/chiptune_weights.bin`),
    fetch(`${basePath}/ml/out/vocab_tables.bin`),
    fetch(`${basePath}/ml/out/seed_table.bin`),
  ]);
  if (!wResp.ok) throw new Error(`Failed to fetch chiptune_weights.bin (HTTP ${wResp.status})`);
  if (!vResp.ok) throw new Error(`Failed to fetch vocab_tables.bin (HTTP ${vResp.status})`);
  if (!sResp.ok) throw new Error(`Failed to fetch seed_table.bin (HTTP ${sResp.status})`);

  const [wBuf, vBuf, sBuf] = await Promise.all([
    wResp.arrayBuffer(),
    vResp.arrayBuffer(),
    sResp.arrayBuffer(),
  ]);

  return {
    model: parseWeights(wBuf),
    vocab: parseVocabTables(vBuf),
    seeds: parseSeedTable(sBuf),
  };
}

// =============================================================================
// Bit-Exact Integer Forward Pass & Top-8 Galois-LFSR Sampler
// =============================================================================

function scaledDotRow(block, row, vec) {
  const cols = block.cols;
  const w = block.weights;
  const off = row * cols;
  let acc = 0;
  for (let k = 0; k < cols; k++) {
    const wk = w[off + k];
    if (wk === 1) acc += vec[k];
    else if (wk === -1) acc -= vec[k];
  }
  const val = (acc * block.multQ15) >> 15;
  return clampI8(val + block.bias[row]);
}

// Scratch buffers to keep generation allocation-free
const _x = new Int8Array(D_MODEL);
const _tmp = new Int8Array(D_FF);
const _logits = new Int8Array(M_OUT);

export function forwardLayers(model, tok, h0, h1) {
  const emb = model.emb;
  const eOff = tok * D_MODEL;
  for (let i = 0; i < D_MODEL; i++) {
    _x[i] = emb[eOff + i];
  }

  const sig = model.sigmoidLut;
  const th = model.tanhLut;

  for (let l = 0; l < N_LAYERS; l++) {
    const layer = model.layers[l];
    const hl = l === 0 ? h0 : h1;
    const wZ = layer.wZ;
    const wH = layer.wH;

    for (let i = 0; i < D_MODEL; i++) {
      const zPre = scaledDotRow(wZ, i, _x);
      const hPre = scaledDotRow(wH, i, _x);
      const zU8 = sig[zPre + 128];
      const htI8 = th[hPre + 128];
      const num = (255 - zU8) * (hl[i] + 128) + zU8 * (htI8 + 128) + 128;
      hl[i] = clampI8((num >> 8) - 128);
    }

    // Direct MinGRU residual: x = clamp_i8(x + h[l])
    for (let i = 0; i < D_MODEL; i++) {
      _x[i] = clampI8(_x[i] + hl[i]);
    }

    // ReLU FFN: 64 -> 32 -> 64
    const wUp = layer.wUp;
    for (let m = 0; m < D_FF; m++) {
      const v = scaledDotRow(wUp, m, _x);
      _tmp[m] = v > 0 ? v : 0;
    }

    const wDn = layer.wDn;
    for (let j = 0; j < D_MODEL; j++) {
      _x[j] = clampI8(_x[j] + scaledDotRow(wDn, j, _tmp));
    }
  }

  return _x;
}

export function stepLogits(model, tok, h0, h1, lo, hi) {
  const x = forwardLayers(model, tok, h0, h1);
  _logits.fill(-128);
  const lm = model.lmHead;
  for (let v = lo; v <= hi; v++) {
    _logits[v] = scaledDotRow(lm, v, x);
  }
  return _logits;
}

export function initSession(seedU16) {
  const h0 = new Int8Array(D_MODEL);
  const h1 = new Int8Array(D_MODEL);
  let rng = ((seedU16 & 0xffff) ^ 0x9e37) & 0xffff;
  if (rng === 0) rng = 0xace1;
  return { h0, h1, rng };
}

export function lfsrNext(rng) {
  let r = rng & 0xffff;
  const lsb = r & 1;
  r >>>= 1;
  if (lsb) r ^= 0xb400;
  return r & 0xffff;
}

export function stateCrc16(h0, h1) {
  const raw = new Uint8Array(128);
  for (let i = 0; i < 64; i++) raw[i] = h0[i] & 0xff;
  for (let i = 0; i < 64; i++) raw[64 + i] = h1[i] & 0xff;
  return crc16Ccitt(raw);
}

export function sampleTopK(logits, lo, hi, expLut, rng) {
  const kLim = Math.min(TOP_K, hi - lo + 1);
  const topVals = [];
  const topIds = [];

  for (let v = lo; v <= hi; v++) {
    const val = logits[v];
    let inserted = false;
    for (let idx = 0; idx < topVals.length; idx++) {
      if (val > topVals[idx]) {
        topVals.splice(idx, 0, val);
        topIds.splice(idx, 0, v);
        inserted = true;
        break;
      }
    }
    if (!inserted && topVals.length < kLim) {
      topVals.push(val);
      topIds.push(v);
    }
    if (topVals.length > kLim) {
      topVals.pop();
      topIds.pop();
    }
  }

  const maxV = topVals[0];
  let sumW = 0;
  const weights = new Array(topVals.length);
  for (let i = 0; i < topVals.length; i++) {
    const d = Math.min(255, maxV - topVals[i]);
    const w = expLut[d];
    weights[i] = w;
    sumW += w;
  }

  const nextRng = lfsrNext(rng);
  const thresh = ((nextRng & 0xff) * sumW) >> 8;
  let acc = 0;
  let chosen = topIds[topIds.length - 1];
  for (let i = 0; i < weights.length; i++) {
    acc += weights[i];
    if (acc > thresh) {
      chosen = topIds[i];
      break;
    }
  }
  return { chosen, rng: nextRng };
}

export function tokenToBlipMidi(tok, vocab) {
  if (tok > MEL_PITCH_BASE && tok < MEL_PITCH_BASE + N_MEL_PITCHES) {
    return vocab.pitchTable[tok - MEL_PITCH_BASE];
  }
  return vocab.blipScaleLut[tok & 15];
}

// =============================================================================
// ARAM Detokenizers (exact match to ml/ref_chiptune.py & SPC_ABI.md §5)
// =============================================================================

export function decodeChordsAram(chordToks, vocab) {
  const out = new Uint8Array(16);
  let pos = 0;
  for (let i = 0; i < 4; i++) {
    const ch = vocab.chordTable[chordToks[i] - CHORD_BASE];
    out[pos++] = ch.arpRoot;
    out[pos++] = ch.arpXy;
    out[pos++] = ch.arpRoot;
    out[pos++] = ch.arpXy;
  }
  return out;
}

export function decodeBassAram(bassToks, chordToks, vocab) {
  const out = new Uint8Array(64);
  let pos = 0;
  for (let b = 0; b < 4; b++) {
    const chIdx = chordToks[b] - CHORD_BASE;
    const ch = vocab.chordTable[chIdx];
    const third = ch.arpXy === 0x0c ? (chIdx === 8 ? 3 : 4) : (ch.arpXy >> 4) & 0x0f;
    for (let bt = 0; bt < 4; bt++) {
      const word = vocab.bassWords[bassToks[bt] - BASS_WORD_BASE];
      for (let s = 0; s < 4; s++) {
        const code = word[s];
        const acc = code & 0x80;
        const v = code & 0x7f;
        if (v === 0) out[pos++] = 0x00;
        else if (v === 1) out[pos++] = 0x01;
        else if (v === 26) out[pos++] = ((ch.bassRoot + third) & 0x7f) | acc;
        else out[pos++] = ((ch.bassRoot + (v - 2)) & 0x7f) | acc;
      }
    }
  }
  return out;
}

export function decodeDrums1Bar(beatToks, vocab) {
  const out = new Uint8Array(16);
  let pos = 0;
  for (let i = 0; i < 4; i++) {
    const word = vocab.drumWords[beatToks[i] - DRUM_GROOVE_BASE];
    for (let s = 0; s < 4; s++) out[pos++] = word[s];
  }
  return out;
}

export function decodeDrums4Bar(groove1Bar, fill1Bar) {
  const out = new Uint8Array(64);
  for (let i = 0; i < 16; i++) out[i] = groove1Bar[i];
  out[0] |= DRUM_CR;
  for (let i = 0; i < 16; i++) out[16 + i] = groove1Bar[i];
  for (let i = 0; i < 16; i++) out[32 + i] = groove1Bar[i];
  for (let i = 0; i < 8; i++) out[48 + i] = groove1Bar[i];
  for (let i = 0; i < 8; i++) out[56 + i] = fill1Bar[8 + i];
  return out;
}

export function decodeMelodyBar(events, maxEvents, vocab) {
  const out = new Uint8Array(32);
  let row = 0;
  for (let evIdx = 0; evIdx < events.length; evIdx++) {
    if (row >= 16) break;
    const [pt, dt] = events[evIdx];
    const { dur, fx } = vocab.durFxTable[dt - MEL_DUR_BASE];
    let eff;
    if (evIdx === maxEvents - 1) {
      eff = 16 - row;
    } else {
      eff = Math.min(16 - row, dur);
    }
    if (evIdx === events.length - 1 && row + eff < 16) {
      eff = 16 - row;
    }
    const noteByte = vocab.pitchTable[pt - MEL_PITCH_BASE];
    const fxByte = pt === MEL_REST_TOK ? 0x00 : fx;
    out[2 * row] = noteByte;
    out[2 * row + 1] = fxByte;
    row += eff;
  }
  return out;
}

function concatU8(arrays) {
  let len = 0;
  for (const a of arrays) len += a.length;
  const out = new Uint8Array(len);
  let off = 0;
  for (const a of arrays) {
    out.set(a, off);
    off += a.length;
  }
  return out;
}

// =============================================================================
// Exact 4-Window WRONG DECADE Song Composer (bit-exact with golden_vectors.json)
// =============================================================================

export function composeFullSong(model, vocab, seedU16, tempIdx = DEFAULT_TEMP, recordTrace = false) {
  const state = initSession(seedU16);
  const { h0, h1 } = state;
  let rng = state.rng;
  const expLut = model.expLuts[tempIdx & 3];
  const trace = recordTrace ? [] : null;

  let stepCnt = 0;
  let curTok = null;
  let curWin = 0;
  const winEmitted = [0, 0, 0, 0];
  const winSteps = [0, 0, 0, 0];
  const decrunchBlips = [];

  function feedPrefix(tok) {
    forwardLayers(model, tok, h0, h1);
    stepCnt++;
    winSteps[curWin]++;
    if (trace) {
      trace.push({
        step: stepCnt,
        window: curWin + 1,
        cmd: 1,
        in_tok: tok,
        lo: 0,
        hi: 0,
        out_tok: null,
        rng_after: rng,
        state_crc16: stateCrc16(h0, h1),
      });
    }
  }

  function stepSample(tok, lo, hi) {
    const logits = stepLogits(model, tok, h0, h1, lo, hi);
    const res = sampleTopK(logits, lo, hi, expLut, rng);
    rng = res.rng;
    const chosen = res.chosen;
    stepCnt++;
    winSteps[curWin]++;
    winEmitted[curWin]++;
    if (curWin === 0) decrunchBlips.push(tokenToBlipMidi(chosen, vocab));
    if (trace) {
      trace.push({
        step: stepCnt,
        window: curWin + 1,
        cmd: 2,
        in_tok: tok,
        lo,
        hi,
        out_tok: chosen,
        rng_after: rng,
        state_crc16: stateCrc16(h0, h1),
      });
    }
    return chosen;
  }

  function pushCond(condTok) {
    if (curTok !== null) feedPrefix(curTok);
    curTok = condTok;
  }

  function emitFixed(roleTok, count, lo, hi) {
    pushCond(roleTok);
    const out = [];
    for (let i = 0; i < count; i++) {
      const nxt = stepSample(curTok, lo, hi);
      out.push(nxt);
      curTok = nxt;
    }
    return out;
  }

  function emitMelodyBar(chordTok, maxEvents, roleTok = null) {
    if (roleTok !== null) pushCond(roleTok);
    pushCond(chordTok);
    const events = [];
    let row = 0;
    let ev = 0;
    while (row < 16 && ev < maxEvents) {
      const pt = stepSample(curTok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1);
      curTok = pt;
      const dHi = pt === MEL_REST_TOK ? MEL_DUR_BASE + 5 : MEL_DUR_BASE + N_MEL_DUR_FX - 1;
      const dt = stepSample(curTok, MEL_DUR_BASE, dHi);
      curTok = dt;
      events.push([pt, dt]);
      const dRows = vocab.durFxTable[dt - MEL_DUR_BASE].dur;
      const eff = ev === maxEvents - 1 ? 16 - row : Math.min(dRows, 16 - row);
      row += eff;
      ev++;
    }
    return events;
  }

  // W1: Bar 1 DECRUNCH
  curWin = 0;
  const chordsAToks = emitFixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1);
  const chordsBToks = emitFixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1);
  const arpToks = emitFixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1);
  const bassAToks = emitFixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1);
  const drumsAToks = emitFixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1);
  const drumsFillToks = emitFixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1);
  const leadAB0 = emitMelodyBar(chordsAToks[0], 7, ROLE_LEAD_A);
  const leadAB1 = emitMelodyBar(chordsAToks[1], 7);

  // W2: Bar 2 FISSION
  curWin = 1;
  const leadAB2 = emitMelodyBar(chordsAToks[2], 7);
  const leadAB3 = emitMelodyBar(chordsAToks[3], 7);
  const leadABars = [leadAB0, leadAB1, leadAB2, leadAB3];

  // W3: Bar 11 FREEZE #1
  curWin = 2;
  const bassBToks = emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1);
  const drumsBToks = emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1);
  const leadBBars = [
    emitMelodyBar(chordsBToks[0], 6, ROLE_LEAD_B),
    emitMelodyBar(chordsBToks[1], 6),
    emitMelodyBar(chordsBToks[2], 6),
    emitMelodyBar(chordsBToks[3], 6),
  ];

  // W4: Bar 23 FREEZE #2
  curWin = 3;
  const leadApB3 = emitMelodyBar(chordsAToks[3], 5, ROLE_LEAD_AP);
  const counterBars = [
    emitMelodyBar(chordsAToks[2], 3, ROLE_COUNTER),
    emitMelodyBar(chordsAToks[3], 3),
  ];
  const outroBars = [
    emitMelodyBar(chordsAToks[0], 4, ROLE_OUTRO),
    emitMelodyBar(chordsAToks[1], 4),
    emitMelodyBar(chordsAToks[2], 4),
    emitMelodyBar(chordsAToks[3], 5),
  ];
  feedPrefix(curTok);

  const chordsA = decodeChordsAram(chordsAToks, vocab);
  const chordsB = decodeChordsAram(chordsBToks, vocab);
  const arpCfg = new Uint8Array([arpToks[0] - ARP_STYLE_BASE, arpToks[1] - ARP_STYLE_BASE, 0]);
  const bassA = decodeBassAram(bassAToks, chordsAToks, vocab);
  const bassB = decodeBassAram(bassBToks, chordsBToks, vocab);
  const drumsFill = decodeDrums1Bar(drumsFillToks, vocab);
  const drumsA = decodeDrums4Bar(decodeDrums1Bar(drumsAToks, vocab), drumsFill);
  const drumsB = decodeDrums4Bar(decodeDrums1Bar(drumsBToks, vocab), drumsFill);

  const leadA = concatU8(leadABars.map((b) => decodeMelodyBar(b, 7, vocab)));
  const leadB = concatU8(leadBBars.map((b) => decodeMelodyBar(b, 6, vocab)));
  const leadAp = concatU8([leadA.subarray(0, 96), decodeMelodyBar(leadApB3, 5, vocab)]);
  const counter = concatU8([
    decodeMelodyBar(counterBars[0], 3, vocab),
    decodeMelodyBar(counterBars[1], 3, vocab),
  ]);
  const outroCaps = [4, 4, 4, 5];
  const outro = concatU8(outroBars.map((b, i) => decodeMelodyBar(b, outroCaps[i], vocab)));

  return {
    seedU16,
    tempIdx,
    chordsAToks,
    chordsBToks,
    arpToks,
    windowEmitted: winEmitted,
    windowSteps: winSteps,
    totalEmitted: winEmitted.reduce((a, b) => a + b, 0),
    totalSteps: winSteps.reduce((a, b) => a + b, 0),
    decrunchBlips,
    rngAfter: rng,
    finalStateCrc16: stateCrc16(h0, h1),
    h0Snapshot: new Int8Array(h0),
    h1Snapshot: new Int8Array(h1),
    aramUnits: {
      CHORDS_A: chordsA,
      CHORDS_B: chordsB,
      ARP_CFG: arpCfg,
      BASS_A: bassA,
      BASS_B: bassB,
      DRUMS_A: drumsA,
      DRUMS_B: drumsB,
      DRUMS_FILL: drumsFill,
      LEAD_A: leadA,
      LEAD_B: leadB,
      LEAD_AP: leadAp,
      COUNTER: counter,
      OUTRO: outro,
    },
    trace,
  };
}

/**
 * Convert a composed WRONG DECADE 37.5-bar song into an array of Phrase objects
 * so the exact same player/visualizer/WAV exporter plays both modes cleanly.
 */
export function fullSongToPhrases(song, vocab) {
  const u = song.aramUnits;
  const phrases = [];
  const sections = [
    { startBar: 0, nBars: 2, name: "BOOT DECRUNCH", bank: "pwm1975", color: "#38bdf8", isIntro: true },
    { startBar: 2, nBars: 4, name: "GROOVE A", bank: "pwm1975", color: "#f2c14e" },
    { startBar: 6, nBars: 4, name: "HOOK A", bank: "pwm1975", color: "#f2c14e" },
    { startBar: 10, nBars: 1, name: "FREEZE #1", bank: "pwm1975", color: "#f97316" },
    { startBar: 11, nBars: 4, name: "SECTION B", bank: "arcade1994", color: "#34d399" },
    { startBar: 15, nBars: 4, name: "HOOK A RETURN", bank: "arcade1994", color: "#f2c14e" },
    { startBar: 19, nBars: 3, name: "BREAKDOWN", bank: "velvet", color: "#a78bfa" },
    { startBar: 22, nBars: 1, name: "FREEZE #2", bank: "velvet", color: "#f97316" },
    { startBar: 23, nBars: 4, name: "BIG BANG +2", bank: "saw2029", color: "#f43f5e" },
    { startBar: 27, nBars: 4, name: "CLIMAX +2", bank: "lsd", color: "#e879f9" },
    { startBar: 31, nBars: 4, name: "OUTRO +2", bank: "arcade1994", color: "#38bdf8" },
    { startBar: 35, nBars: 3, name: "FINALE STAB", bank: "saw2029", color: "#f43f5e" },
  ];

  const leadUnits = { 0: u.LEAD_A, 1: u.LEAD_B, 2: u.LEAD_AP, 3: u.COUNTER, 4: u.OUTRO };
  const bassUnits = { 0: u.BASS_A, 1: u.BASS_B };
  const drumUnits = { 0: u.DRUMS_A, 1: u.DRUMS_B, 2: u.DRUMS_FILL };
  const chordUnits = { 0: u.CHORDS_A, 1: u.CHORDS_B };

  for (let pIdx = 0; pIdx < sections.length; pIdx++) {
    const sec = sections[pIdx];
    const bars = [];
    for (let i = 0; i < sec.nBars; i++) {
      const bIdx = sec.startBar + i;
      const ord = vocab.barOrder[bIdx];
      const f0 = ord[0];
      const f1 = ord[1];
      const chU = (ord[2] >> 4) & 0xf;
      const chB = ord[2] & 0xf;
      const bsU = (ord[3] >> 4) & 0xf;
      const bsB = ord[3] & 0xf;
      const drU = (ord[4] >> 4) & 0xf;
      const drB = ord[4] & 0xf;
      const ldU = (ord[5] >> 4) & 0xf;
      const ldB = ord[5] & 0xf;
      const trans = ord[6] >= 128 ? ord[6] - 256 : ord[6];
      const fxByte = ord[7];

      const chSrc = chordUnits[chU] || u.CHORDS_A;
      const hb = (chB * 2) % 8;
      const chordTok = chU === 0 ? song.chordsAToks[chB % 4] : song.chordsBToks[chB % 4];
      const chordInfo = {
        arpRoot: chSrc[hb * 2],
        arpXy: chSrc[hb * 2 + 1],
        name: CHORD_NAMES[chordTok] || "Am",
      };

      const ldSrc = leadUnits[ldU] || u.LEAD_A;
      const ldOff = (ldB * 32) % ldSrc.length;
      const bsSrc = bassUnits[bsU] || u.BASS_A;
      const bsOff = (bsB * 16) % bsSrc.length;
      const drSrc = drumUnits[drU] || u.DRUMS_A;
      const drOff = (drB * 16) % drSrc.length;

      const leadRows = new Uint8Array(ldSrc.slice(ldOff, ldOff + 32));
      const bassRows = new Uint8Array(bsSrc.slice(bsOff, bsOff + 16));
      const drumRows = new Uint8Array(drSrc.slice(drOff, drOff + 16));

      bars.push({
        globalBarIndex: bIdx,
        nRows: bIdx === 37 ? 8 : 16,
        chord: chordInfo,
        chordTok,
        arpStyle: u.ARP_CFG[chU === 0 ? 0 : 1] || 0,
        leadRows,
        counterRows: null,
        bassRows,
        drumRows,
        leadEn: Boolean(f0 & 0x01),
        echoEn: Boolean(f0 & 0x02),
        arpEn: Boolean(f0 & 0x04),
        bassEn: Boolean(f0 & 0x08),
        drumsEn: Boolean(f0 & 0x10),
        octDbl: Boolean(f0 & 0x20),
        halfTime: Boolean(f0 & 0x40),
        dblHats: Boolean(f0 & 0x80),
        crashR0: Boolean(f1 & 0x01),
        stabR0: Boolean(f1 & 0x02),
        riserEn: Boolean(f1 & 0x04),
        restR15: Boolean(f1 & 0x08),
        stutterFill: Boolean(f1 & 0x10),
        fissionRoll: Boolean(f1 & 0x20),
        dropB4: Boolean(f1 & 0x40),
        finalStab: Boolean(f1 & 0x80),
        subSine: bsU === 2,
        lowpass: (fxByte & 0x07) === 1,
        arpOct: (fxByte & 0x80) ? 12 : 0,
        trans,
      });
    }

    phrases.push({
      phraseIndex: pIdx,
      sectionName: sec.name,
      bank: sec.bank,
      accentColor: sec.color,
      trans: bars[0].trans,
      bars,
      chordNames: bars.map((b) => b.chord.name),
      arpStyle: bars[0].arpStyle,
      tokensEmitted: pIdx === 0 ? song.totalEmitted : 0,
      genMs: 0,
      h0Snapshot: new Int8Array(song.h0Snapshot),
      h1Snapshot: new Int8Array(song.h1Snapshot),
      stateCrc: song.finalStateCrc16,
    });
  }

  return phrases;
}

// =============================================================================
// InfiniteChipSession — Persistent-State Infinite 8-Phrase Keygen Generator
// =============================================================================

const ARC_PHRASES = [
  { name: "HOOK A",    bank: "pwm1975",    color: "#f2c14e", trans: 0, echo: true,  octDbl: false, halfTime: false, dblHats: false, lowpass: false, subSine: false, arpOct: 0,  stabR0: false, riserLast: false },
  { name: "HOOK A'",   bank: "arcade1994", color: "#fbbf24", trans: 0, echo: true,  octDbl: false, halfTime: false, dblHats: false, lowpass: false, subSine: false, arpOct: 0,  stabR0: false, riserLast: false },
  { name: "SECTION B", bank: "arcade1994", color: "#34d399", trans: 0, echo: true,  octDbl: false, halfTime: false, dblHats: false, lowpass: false, subSine: false, arpOct: 0,  stabR0: false, riserLast: false },
  { name: "DRIVE B'",  bank: "saw2029",    color: "#f97316", trans: 0, echo: true,  octDbl: false, halfTime: false, dblHats: true,  lowpass: false, subSine: false, arpOct: 0,  stabR0: false, riserLast: true  },
  { name: "BREAKDOWN", bank: "velvet",     color: "#a78bfa", trans: 0, echo: true,  octDbl: false, halfTime: true,  dblHats: false, lowpass: true,  subSine: true,  arpOct: 0,  stabR0: false, riserLast: true  },
  { name: "LSD MORPH", bank: "lsd",        color: "#e879f9", trans: 0, echo: true,  octDbl: false, halfTime: false, dblHats: false, lowpass: false, subSine: false, arpOct: 0,  stabR0: false, riserLast: false },
  { name: "DROP +2",   bank: "arcade1994", color: "#f43f5e", trans: 2, echo: true,  octDbl: true,  halfTime: false, dblHats: true,  lowpass: false, subSine: false, arpOct: 0,  stabR0: true,  riserLast: false },
  { name: "CLIMAX +2", bank: "saw2029",    color: "#38bdf8", trans: 2, echo: true,  octDbl: true,  halfTime: false, dblHats: true,  lowpass: false, subSine: false, arpOct: 12, stabR0: false, riserLast: true  },
];

export { ARC_PHRASES };

export class InfiniteChipSession {
  constructor(model, vocab, seedU16 = 0x9e4e, tempIdx = DEFAULT_TEMP) {
    this.model = model;
    this.vocab = vocab;
    this.tempIdx = tempIdx;
    this.reset(seedU16);
  }

  reset(seedU16) {
    this.seedU16 = seedU16 & 0xffff;
    const state = initSession(this.seedU16);
    this.h0 = state.h0;
    this.h1 = state.h1;
    this.rng = state.rng;
    this.curTok = null;
    this.phraseIndex = 0;
    this.globalBarIndex = 0;
    this.totalTokens = 0;
    this.totalSteps = 0;

    // Saved Hook A context & hidden state for coherent callbacks + LSD LERP
    this.h0SnapA = null;
    this.h1SnapA = null;
    this.chordsAToks = null;
    this.chordsBToks = null;
    this.arpStyleA = 0;
    this.arpStyleB = 0;
    this.bassAToks = null;
    this.bassBToks = null;
    this.drumsAToks = null;
    this.drumsBToks = null;
    this.drumsFillToks = null;
  }

  setTemp(tempIdx) {
    this.tempIdx = Math.max(0, Math.min(N_TEMPS - 1, tempIdx | 0));
  }

  _feedPrefix(tok) {
    forwardLayers(this.model, tok, this.h0, this.h1);
    this.totalSteps++;
  }

  _stepSample(tok, lo, hi, expLut) {
    const logits = stepLogits(this.model, tok, this.h0, this.h1, lo, hi);
    const res = sampleTopK(logits, lo, hi, expLut, this.rng);
    this.rng = res.rng;
    this.totalSteps++;
    this.totalTokens++;
    return res.chosen;
  }

  _pushCond(condTok) {
    if (this.curTok !== null) this._feedPrefix(this.curTok);
    this.curTok = condTok;
  }

  _emitFixed(roleTok, count, lo, hi, expLut) {
    this._pushCond(roleTok);
    const out = [];
    for (let i = 0; i < count; i++) {
      const nxt = this._stepSample(this.curTok, lo, hi, expLut);
      out.push(nxt);
      this.curTok = nxt;
    }
    return out;
  }

  _emitMelodyBar(chordTok, maxEvents, expLut, roleTok = null) {
    if (roleTok !== null) this._pushCond(roleTok);
    this._pushCond(chordTok);
    const events = [];
    let row = 0;
    let ev = 0;
    while (row < 16 && ev < maxEvents) {
      const pt = this._stepSample(this.curTok, MEL_PITCH_BASE, MEL_PITCH_BASE + N_MEL_PITCHES - 1, expLut);
      this.curTok = pt;
      const dHi = pt === MEL_REST_TOK ? MEL_DUR_BASE + 5 : MEL_DUR_BASE + N_MEL_DUR_FX - 1;
      const dt = this._stepSample(this.curTok, MEL_DUR_BASE, dHi, expLut);
      this.curTok = dt;
      events.push([pt, dt]);
      const dRows = this.vocab.durFxTable[dt - MEL_DUR_BASE].dur;
      const eff = ev === maxEvents - 1 ? 16 - row : Math.min(dRows, 16 - row);
      row += eff;
      ev++;
    }
    return events;
  }

  generateNextPhrase() {
    const t0 = typeof performance !== "undefined" ? performance.now() : Date.now();
    const arcIdx = this.phraseIndex % ARC_PHRASES.length;
    const spec = ARC_PHRASES[arcIdx];
    const startTokens = this.totalTokens;

    // LSD MORPH uses bit-exact integer LERP with Hook A snapshot + elevated temperature
    const useTemp = arcIdx === 5 ? Math.min(3, this.tempIdx + 1) : this.tempIdx;
    const expLut = this.model.expLuts[useTemp];

    let chordToks;
    let arpStyle;
    let bassToks;
    let drumToks;
    let fillToks;
    let leadBars;
    let counterBars = null;
    let leadCaps = [7, 7, 7, 7];

    const v = this.vocab;

    if (arcIdx === 0) {
      // HOOK A: fresh chord progression, arp, bass, drums, fill, and lead
      this.chordsAToks = this._emitFixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, expLut);
      const arpToks = this._emitFixed(ROLE_ARP, 2, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, expLut);
      this.arpStyleA = arpToks[0] - ARP_STYLE_BASE;
      this.arpStyleB = arpToks[1] - ARP_STYLE_BASE;
      this.bassAToks = this._emitFixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, expLut);
      this.drumsAToks = this._emitFixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, expLut);
      this.drumsFillToks = this._emitFixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1, expLut);
      leadBars = [
        this._emitMelodyBar(this.chordsAToks[0], 7, expLut, ROLE_LEAD_A),
        this._emitMelodyBar(this.chordsAToks[1], 7, expLut),
        this._emitMelodyBar(this.chordsAToks[2], 7, expLut),
        this._emitMelodyBar(this.chordsAToks[3], 7, expLut),
      ];
      this.h0SnapA = new Int8Array(this.h0);
      this.h1SnapA = new Int8Array(this.h1);

      chordToks = this.chordsAToks;
      arpStyle = this.arpStyleA;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 1) {
      // HOOK A': keep Chords A & groove, evolve Lead A + add 2-bar Counter melody
      chordToks = this.chordsAToks;
      arpStyle = this.arpStyleA;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
      leadBars = [
        this._emitMelodyBar(chordToks[0], 7, expLut, ROLE_LEAD_A),
        this._emitMelodyBar(chordToks[1], 7, expLut),
        this._emitMelodyBar(chordToks[2], 7, expLut),
        this._emitMelodyBar(chordToks[3], 7, expLut),
      ];
      counterBars = [
        null,
        null,
        this._emitMelodyBar(chordToks[2], 3, expLut, ROLE_COUNTER),
        this._emitMelodyBar(chordToks[3], 3, expLut),
      ];
    } else if (arcIdx === 2) {
      // SECTION B: new chords B, arp, bass B, drums B, lead B
      this.chordsBToks = this._emitFixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, expLut);
      const arpToks = this._emitFixed(ROLE_ARP, 1, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, expLut);
      this.arpStyleB = arpToks[0] - ARP_STYLE_BASE;
      this.bassBToks = this._emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, expLut);
      this.drumsBToks = this._emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, expLut);
      leadCaps = [6, 6, 6, 6];
      leadBars = [
        this._emitMelodyBar(this.chordsBToks[0], 6, expLut, ROLE_LEAD_B),
        this._emitMelodyBar(this.chordsBToks[1], 6, expLut),
        this._emitMelodyBar(this.chordsBToks[2], 6, expLut),
        this._emitMelodyBar(this.chordsBToks[3], 6, expLut),
      ];
      chordToks = this.chordsBToks;
      arpStyle = this.arpStyleB;
      bassToks = this.bassBToks;
      drumToks = this.drumsBToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 3) {
      // DRIVE B': keep chords B, emit fresh bass B, drums B, lead B + double hats + riser
      this.bassBToks = this._emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, expLut);
      this.drumsBToks = this._emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, expLut);
      leadCaps = [6, 6, 6, 6];
      leadBars = [
        this._emitMelodyBar(this.chordsBToks[0], 6, expLut, ROLE_LEAD_B),
        this._emitMelodyBar(this.chordsBToks[1], 6, expLut),
        this._emitMelodyBar(this.chordsBToks[2], 6, expLut),
        this._emitMelodyBar(this.chordsBToks[3], 6, expLut),
      ];
      chordToks = this.chordsBToks;
      arpStyle = this.arpStyleB;
      bassToks = this.bassBToks;
      drumToks = this.drumsBToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 4) {
      // BREAKDOWN: dreamy half-time lowpass over chords A
      chordToks = this.chordsAToks;
      arpStyle = 1; // gentle 8th arp
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
      leadCaps = [5, 5, 5, 5];
      leadBars = [
        this._emitMelodyBar(chordToks[0], 5, expLut, ROLE_LEAD_A),
        this._emitMelodyBar(chordToks[1], 5, expLut),
        this._emitMelodyBar(chordToks[2], 5, expLut),
        this._emitMelodyBar(chordToks[3], 5, expLut),
      ];
    } else if (arcIdx === 5) {
      // LSD MORPH: bit-exact 128-D integer hidden-state LERP h = (h + h_A) >> 1
      if (this.h0SnapA && this.h1SnapA) {
        for (let i = 0; i < D_MODEL; i++) {
          this.h0[i] = clampI8((this.h0[i] + this.h0SnapA[i]) >> 1);
          this.h1[i] = clampI8((this.h1[i] + this.h1SnapA[i]) >> 1);
        }
      }
      this.chordsBToks = this._emitFixed(ROLE_CHORDS_B, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, expLut);
      this.bassBToks = this._emitFixed(ROLE_BASS_B, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, expLut);
      this.drumsBToks = this._emitFixed(ROLE_DRUMS_B, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, expLut);
      leadCaps = [6, 6, 6, 6];
      leadBars = [
        this._emitMelodyBar(this.chordsBToks[0], 6, expLut, ROLE_LEAD_B),
        this._emitMelodyBar(this.chordsBToks[1], 6, expLut),
        this._emitMelodyBar(this.chordsBToks[2], 6, expLut),
        this._emitMelodyBar(this.chordsBToks[3], 6, expLut),
      ];
      chordToks = this.chordsBToks;
      arpStyle = 0; // fast 16th shimmering arp
      bassToks = this.bassBToks;
      drumToks = this.drumsBToks;
      fillToks = this.drumsFillToks;
    } else if (arcIdx === 6) {
      // DROP +2: key-change lift, fresh Hook A in Bm (+2) with octave double & chord stab!
      this.chordsAToks = this._emitFixed(ROLE_CHORDS_A, 4, CHORD_BASE, CHORD_BASE + N_CHORDS - 1, expLut);
      const arpToks = this._emitFixed(ROLE_ARP, 1, ARP_STYLE_BASE, ARP_STYLE_BASE + N_ARP_STYLES - 1, expLut);
      this.arpStyleA = arpToks[0] - ARP_STYLE_BASE;
      this.bassAToks = this._emitFixed(ROLE_BASS_A, 4, BASS_WORD_BASE, BASS_WORD_BASE + N_BASS_WORDS - 1, expLut);
      this.drumsAToks = this._emitFixed(ROLE_DRUMS_A, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_GROOVE - 1, expLut);
      this.drumsFillToks = this._emitFixed(ROLE_DRUM_FILL, 4, DRUM_GROOVE_BASE, DRUM_GROOVE_BASE + N_DRUM_WORDS - 1, expLut);
      leadBars = [
        this._emitMelodyBar(this.chordsAToks[0], 7, expLut, ROLE_LEAD_A),
        this._emitMelodyBar(this.chordsAToks[1], 7, expLut),
        this._emitMelodyBar(this.chordsAToks[2], 7, expLut),
        this._emitMelodyBar(this.chordsAToks[3], 7, expLut),
      ];
      chordToks = this.chordsAToks;
      arpStyle = this.arpStyleA;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
    } else {
      // CLIMAX +2: soaring outro/finale over Chords A + countermelody + riser back into next cycle!
      chordToks = this.chordsAToks;
      arpStyle = 0;
      bassToks = this.bassAToks;
      drumToks = this.drumsAToks;
      fillToks = this.drumsFillToks;
      leadCaps = [4, 4, 4, 5];
      leadBars = [
        this._emitMelodyBar(chordToks[0], 4, expLut, ROLE_OUTRO),
        this._emitMelodyBar(chordToks[1], 4, expLut),
        this._emitMelodyBar(chordToks[2], 4, expLut),
        this._emitMelodyBar(chordToks[3], 5, expLut),
      ];
      counterBars = [
        null,
        null,
        this._emitMelodyBar(chordToks[2], 3, expLut, ROLE_COUNTER),
        this._emitMelodyBar(chordToks[3], 3, expLut),
      ];
    }

    const bassBuf = decodeBassAram(bassToks, chordToks, v);
    const fillBuf = decodeDrums1Bar(fillToks, v);
    const drumsBuf = decodeDrums4Bar(decodeDrums1Bar(drumToks, v), fillBuf);

    const bars = [];
    for (let i = 0; i < 4; i++) {
      const chTok = chordToks[i];
      const chInfo = v.chordTable[chTok - CHORD_BASE];
      const leadRows = decodeMelodyBar(leadBars[i], leadCaps[i], v);
      const counterRows =
        counterBars && counterBars[i] ? decodeMelodyBar(counterBars[i], 3, v) : null;

      bars.push({
        globalBarIndex: this.globalBarIndex++,
        nRows: 16,
        chord: {
          arpRoot: chInfo.arpRoot,
          arpXy: chInfo.arpXy,
          name: CHORD_NAMES[chTok - CHORD_BASE],
        },
        chordTok: chTok,
        arpStyle,
        leadRows,
        counterRows,
        bassRows: new Uint8Array(bassBuf.slice(i * 16, (i + 1) * 16)),
        drumRows: new Uint8Array(drumsBuf.slice(i * 16, (i + 1) * 16)),
        leadEn: true,
        echoEn: spec.echo,
        arpEn: true,
        bassEn: true,
        drumsEn: !spec.halfTime,
        octDbl: spec.octDbl,
        halfTime: spec.halfTime,
        dblHats: spec.dblHats,
        crashR0: i === 0 && !spec.halfTime,
        stabR0: spec.stabR0 && i === 0,
        riserEn: spec.riserLast && i === 3,
        restR15: spec.riserLast && i === 3,
        stutterFill: false,
        fissionRoll: false,
        dropB4: false,
        finalStab: false,
        subSine: spec.subSine,
        lowpass: spec.lowpass,
        arpOct: spec.arpOct,
        trans: spec.trans,
      });
    }

    const genMs = (typeof performance !== "undefined" ? performance.now() : Date.now()) - t0;

    const phrase = {
      phraseIndex: this.phraseIndex,
      arcIdx,
      sectionName: spec.name,
      bank: spec.bank,
      accentColor: spec.color,
      trans: spec.trans,
      bars,
      chordNames: chordToks.map((t) => CHORD_NAMES[t - CHORD_BASE]),
      arpStyle,
      tokensEmitted: this.totalTokens - startTokens,
      genMs,
      h0Snapshot: new Int8Array(this.h0),
      h1Snapshot: new Int8Array(this.h1),
      stateCrc: stateCrc16(this.h0, this.h1),
    };

    this.phraseIndex++;
    return phrase;
  }
}

// =============================================================================
// Sony S-DSP BRR Decoder (9-byte blocks -> 16 signed 15-bit PCM samples)
// =============================================================================

function sdspClamp15(val) {
  if (val > 16383) return 16383;
  if (val < -16384) return -16384;
  return val;
}

function sdspFilterPred(flt, p1, p2) {
  if (flt === 0) return 0;
  if (flt === 1) return p1 + ((-p1) >> 4);
  if (flt === 2) return (p1 << 1) + ((-((p1 << 1) + p1)) >> 5) - p2 + (p2 >> 4);
  return (p1 << 1) + ((-(p1 + (p1 << 2) + (p1 << 3))) >> 6) - p2 + ((p2 + (p2 << 1)) >> 4);
}

export function decodeBrr(bytes, startOff = 0, endOff = bytes.length) {
  const byteLen = endOff - startOff;
  const nBlocks = Math.floor(byteLen / 9);
  const out = new Int16Array(nBlocks * 16);
  let p1 = 0;
  let p2 = 0;
  let outIdx = 0;

  for (let b = 0; b < nBlocks; b++) {
    const off = startOff + b * 9;
    const hdr = bytes[off];
    const shift = (hdr >> 4) & 0x0f;
    const flt = (hdr >> 2) & 0x03;

    for (let bi = 0; bi < 8; bi++) {
      const byte = bytes[off + 1 + bi];
      const hi = (byte >> 4) & 0x0f;
      const lo = byte & 0x0f;

      for (let t = 0; t < 2; t++) {
        const nib = t === 0 ? hi : lo;
        const sn = nib >= 8 ? nib - 16 : nib;
        const delta = shift <= 12 ? (sn << shift) >> 1 : sn < 0 ? -2048 : 0;
        const pred = sdspFilterPred(flt, p1, p2);
        const s = sdspClamp15(pred + delta);
        out[outIdx++] = s;
        p2 = p1;
        p1 = s;
      }
    }
  }
  return out;
}
