/**
 * Pure-integer JavaScript implementation of the SNES SuperFX 1.58-bit MinGRU
 * 4-track polyphonic music composer (`music_llm.bin`, 20,198 B, single bank).
 *
 * Loads `ml/out/music_llm.bin` directly and runs the exact integer arithmetic,
 * lookup tables, slot masking, Galois LFSR sampling, and persistent 128-byte
 * hidden state h[2][64] shared by the SuperFX GSU-2 cartridge and reference model.
 */

export const TOTAL_BYTES = 0x4ee6; // 20,198 B
export const N_LAYERS = 2;
export const D_MODEL = 64;
export const D_FF = 64;
export const M_OUT = 80;
export const N_STYLES = 8;
export const N_PHRASE_POS = 4;
export const STYLE_TOK_BASE = 80;
export const POS_TOK_BASE = 88;
export const VOCAB_SIZE = 92;
export const TOKENS_PER_BAR = 24;
export const STEPS_PER_BAR = 8;
export const TOP_K = 8;
export const N_TEMPS = 4;

export const MIDI_BASE = 40; // E2
export const N_PITCHES = 48; // MIDI 40..87

export const CHORD_BASE = 0;
export const ARP_BASE = 16;
export const DYN_BASE = 24;
export const DRUM_BASE = 28;
export const BASS_HOLD = 36;
export const BASS_REST = 37;
export const BASS_NOTE_BASE = 38;
export const BASS_MIDI_MIN = 40;
export const LEAD_HOLD = 52;
export const LEAD_REST = 53;
export const LEAD_NOTE_BASE = 54;
export const LEAD_MIDI_MIN = 59;

// Binary section offsets
const OFF_CHORD_NOTES = 0x0040;
const OFF_ARP_PATTERNS = 0x0070;
const OFF_DRUM_BEATS = 0x00b0;
const OFF_SLOT_BOUNDS = 0x00c0;
const OFF_SIGMOID = 0x0100;
const OFF_TANH = 0x0200;
const OFF_EXP = 0x0300;
const OFF_STYLE_META = 0x0700;
const OFF_SDSP_PITCH = 0x0780;
const OFF_DYN_VOL = 0x07e0;
const OFF_EMB = 0x0800;
const OFF_LAYERS = 0x1f00;
const OFF_LM_HEAD = 0x4994;

export const TEMP_NAMES = ["Pure", "Balanced", "Creative", "Wild"];
export const TEMP_VALUES = [0.45, 0.70, 0.95, 1.25];

export const PHRASE_NAMES = ["A · Theme", "A' · Answer", "B · Bridge", "Fill · Turn"];
export const PHRASE_SHORT = ["A", "A'", "B", "FILL"];

export const CHORD_NAMES = [
  "C", "Dm", "Em", "F", "G", "Am", "Bb", "D",
  "E", "A", "Bm", "Fm", "Ab", "Cm", "Bdim", "Esus4",
];

export const ARP_NAMES = [
  "Pad Hold", "Arp Up", "Wave Arp", "Off-Beat",
  "Gallop", "Sway", "Staccato", "Shimmer",
];

export const ARP_FEELS = [
  "Sustained half-bar strings / pad",
  "Classic JRPG rising harp (R-3-5-8)",
  "Flowing water / starlight wave",
  "Upbeat off-beat chord stabs",
  "Driving boss / cyber power chug",
  "Gentle pastoral root + upper dyad",
  "Crisp rhythmic chord comping",
  "Warm block chord + upper sparkle",
];

export const DYN_NAMES = ["MP", "MF", "F", "FF"];

export const DRUM_NAMES = [
  "Rest", "Kick+Hat", "Snare+Hat", "Double Kick",
  "Snare+Tom", "Tom Roll", "Crash+Kick", "Sync Hat",
];

export const PATCH_NAMES = {
  lead: ["Warm Pulse", "Crunch Saw", "Airy Flute", "Crystal Bell", "Pipe Organ", "Ocarina", "Cyber Synth", "Hero Brass"],
  bass: ["Tri Bass", "Pick Bass", "Sub Sine", "Moog Bass", "Contrabass", "Pizz Bass", "Saw Bass", "Fanfare Tuba"],
  chord: ["Strings", "Power Str", "Wet Pad", "JRPG Harp", "Choir Pad", "Lute Pluck", "Synth Pad", "Brass Swell"],
};

export const STYLE_INFO = [
  { id: 0, name: "Overworld", short: "Overworld", key: "C Major", mood: "Bright JRPG field theme", accent: "#48d870", bg: "#102438" },
  { id: 1, name: "Boss", short: "Boss", key: "A Min / Phryg", mood: "High-tempo battle drive", accent: "#f84848", bg: "#280c12" },
  { id: 2, name: "Water", short: "Water", key: "D Dorian", mood: "Dreamy aquatic echo", accent: "#40d8f8", bg: "#0a1c34" },
  { id: 3, name: "Starlight", short: "Starlight", key: "F Lydian", mood: "Celesta & upper-octave harp", accent: "#d088f8", bg: "#140e30" },
  { id: 4, name: "Dungeon", short: "Dungeon", key: "A Harm Min", mood: "Gothic organ & choir", accent: "#c060e0", bg: "#180c20" },
  { id: 5, name: "Forest", short: "Forest", key: "G Major", mood: "Woodwind & plucked lute", accent: "#78e858", bg: "#0e2618" },
  { id: 6, name: "Cyber", short: "Cyber", key: "E Minor", mood: "Neon synthwave arps", accent: "#30f0e0", bg: "#0c1028" },
  { id: 7, name: "Victory", short: "Victory", key: "C Maj Heroic", mood: "Triumphant brass fanfare", accent: "#f8d840", bg: "#24180e" },
];

export const TRANSPOSE_KEYS = [
  { semitones: 0, label: "Orig (C)" },
  { semitones: 2, label: "+2 (D)" },
  { semitones: 4, label: "+4 (E)" },
  { semitones: 5, label: "+5 (F)" },
  { semitones: 7, label: "+7 (G)" },
  { semitones: -3, label: "-3 (A)" },
  { semitones: -2, label: "-2 (Bb)" },
];

export const ECHO_MODES = [
  { id: "off", label: "Off", fbScale: 0, volScale: 0, delayScale: 1.0 },
  { id: "hall", label: "Hall", fbScale: 1.0, volScale: 1.0, delayScale: 1.0 },
  { id: "cathedral", label: "Cathedral", fbScale: 1.32, volScale: 1.48, delayScale: 1.42 },
];

export function clampI8(x) {
  return x < -127 ? -127 : x > 127 ? 127 : x;
}

export function bgr555ToHex(c) {
  const r5 = c & 0x1f;
  const g5 = (c >> 5) & 0x1f;
  const b5 = (c >> 10) & 0x1f;
  const r = (r5 << 3) | (r5 >> 2);
  const g = (g5 << 3) | (g5 >> 2);
  const b = (b5 << 3) | (b5 >> 2);
  return `#${r.toString(16).padStart(2, "0")}${g.toString(16).padStart(2, "0")}${b.toString(16).padStart(2, "0")}`;
}

export function midiToName(midi) {
  const names = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
  const m = Math.max(0, Math.min(127, midi));
  return `${names[m % 12]}${Math.floor(m / 12) - 1}`;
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

export function lfsrNext(rng) {
  const lsb = rng & 1;
  let next = rng >>> 1;
  if (lsb) next ^= 0xb400;
  return next & 0xffff;
}

export function initSession(seedU16 = 100) {
  const h = [new Int8Array(D_MODEL), new Int8Array(D_MODEL)];
  let rng = (seedU16 ^ 0x9e37) & 0xffff;
  if (rng === 0) rng = 0xace1;
  return { h, rng, barIndex: 0 };
}

export function cloneHiddenState(h) {
  return [new Int8Array(h[0]), new Int8Array(h[1])];
}

export function stateCrc16(h) {
  const raw = new Uint8Array(N_LAYERS * D_MODEL);
  for (let l = 0; l < N_LAYERS; l++) {
    for (let i = 0; i < D_MODEL; i++) {
      raw[l * D_MODEL + i] = h[l][i] & 0xff;
    }
  }
  return crc16Ccitt(raw);
}

function unpackTernaryBlock(u8, dv, offset, rows, cols) {
  const stride = cols >> 2;
  const weights = new Int8Array(rows * cols);
  let pos = offset;
  for (let r = 0; r < rows; r++) {
    const rowOff = r * cols;
    for (let b = 0; b < stride; b++) {
      const byte = u8[pos++];
      const base = rowOff + (b << 2);
      const c0 = byte & 3;
      const c1 = (byte >> 2) & 3;
      const c2 = (byte >> 4) & 3;
      const c3 = (byte >> 6) & 3;
      weights[base] = c0 === 1 ? 1 : c0 === 2 ? -1 : 0;
      weights[base + 1] = c1 === 1 ? 1 : c1 === 2 ? -1 : 0;
      weights[base + 2] = c2 === 1 ? 1 : c2 === 2 ? -1 : 0;
      weights[base + 3] = c3 === 1 ? 1 : c3 === 2 ? -1 : 0;
    }
  }
  const bias = new Int8Array(rows);
  for (let r = 0; r < rows; r++) {
    bias[r] = dv.getInt8(pos++);
  }
  const multQ15 = dv.getUint16(pos, true);
  pos += 2;
  return { block: { rows, cols, weights, bias, multQ15 }, nextOffset: pos };
}

function scaledDotRow(block, rowIdx, vec) {
  const w = block.weights;
  const cols = block.cols;
  const base = rowIdx * cols;
  let acc = 0;
  for (let k = 0; k < cols; k++) {
    const wk = w[base + k];
    if (wk === 1) acc += vec[k];
    else if (wk === -1) acc -= vec[k];
  }
  const val = (acc * block.multQ15) >> 15;
  return clampI8(val + block.bias[rowIdx]);
}

export function unpackModel(arrayBuffer) {
  const u8 = arrayBuffer instanceof Uint8Array
    ? arrayBuffer
    : new Uint8Array(arrayBuffer);
  if (u8.byteLength !== TOTAL_BYTES) {
    throw new Error(`Expected ${TOTAL_BYTES} bytes, got ${u8.byteLength}`);
  }
  const dv = new DataView(u8.buffer, u8.byteOffset, u8.byteLength);

  // Verify header magic & version
  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  const version = u8[4];
  if (magic !== "SMUS" || version !== 1) {
    throw new Error(`Unsupported binary header: ${magic} v${version}`);
  }

  // Verify CRC-16/CCITT
  const storedCrc = dv.getUint16(0x1c, true);
  const checkBuf = new Uint8Array(u8);
  checkBuf[0x1c] = 0;
  checkBuf[0x1d] = 0;
  const calcCrc = crc16Ccitt(checkBuf);
  if (calcCrc !== storedCrc) {
    throw new Error(`Binary checksum mismatch (expected 0x${storedCrc.toString(16)}, got 0x${calcCrc.toString(16)})`);
  }

  // Music tables
  const chordNotes = [];
  for (let i = 0; i < 16; i++) {
    const o = OFF_CHORD_NOTES + i * 3;
    chordNotes.push([u8[o], u8[o + 1], u8[o + 2]]);
  }

  const arpPatterns = [];
  for (let i = 0; i < 8; i++) {
    const o = OFF_ARP_PATTERNS + i * 8;
    arpPatterns.push(Array.from(u8.subarray(o, o + 8)));
  }

  const drumBeats = [];
  for (let i = 0; i < 8; i++) {
    const o = OFF_DRUM_BEATS + i * 2;
    drumBeats.push([u8[o], u8[o + 1]]);
  }

  const slotBounds = [];
  for (let i = 0; i < TOKENS_PER_BAR; i++) {
    const o = OFF_SLOT_BOUNDS + i * 2;
    slotBounds.push([u8[o], u8[o + 1]]);
  }

  // Lookup tables
  const sigmoidLut = new Uint8Array(u8.subarray(OFF_SIGMOID, OFF_SIGMOID + 256));
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) {
    tanhLut[i] = dv.getInt8(OFF_TANH + i);
  }
  const expLuts = [];
  for (let t = 0; t < N_TEMPS; t++) {
    expLuts.push(new Uint8Array(u8.subarray(OFF_EXP + t * 256, OFF_EXP + (t + 1) * 256)));
  }

  // Style metadata (8 x 16 B)
  const styleMeta = [];
  for (let s = 0; s < N_STYLES; s++) {
    const o = OFF_STYLE_META + s * 16;
    const accentBgr = dv.getUint16(o + 12, true);
    const bgBgr = dv.getUint16(o + 14, true);
    styleMeta.push({
      styleId: s,
      ...STYLE_INFO[s],
      bpm: u8[o + 0],
      ticks250hz: u8[o + 1],
      leadPatch: u8[o + 2],
      bassPatch: u8[o + 3],
      chordPatch: u8[o + 4],
      echoFb: u8[o + 5],
      echoDelay: u8[o + 6],
      echoVol: u8[o + 7],
      leadVol: u8[o + 8],
      bassVol: u8[o + 9],
      chordVol: u8[o + 10],
      drumVol: u8[o + 11],
      accentBgr,
      bgBgr,
      accentHex: bgr555ToHex(accentBgr),
      bgHex: bgr555ToHex(bgBgr),
    });
  }

  // 14-bit S-DSP pitch table (48 x uint16 LE, MIDI 40..87)
  const sdspPitch = new Uint16Array(N_PITCHES);
  for (let i = 0; i < N_PITCHES; i++) {
    sdspPitch[i] = dv.getUint16(OFF_SDSP_PITCH + i * 2, true);
  }

  // Dynamics volume scale
  const dynVolScale = Array.from(u8.subarray(OFF_DYN_VOL, OFF_DYN_VOL + 4));

  // Embeddings [92][64] int8
  const emb = [];
  for (let v = 0; v < VOCAB_SIZE; v++) {
    const row = new Int8Array(D_MODEL);
    const o = OFF_EMB + v * D_MODEL;
    for (let k = 0; k < D_MODEL; k++) {
      row[k] = dv.getInt8(o + k);
    }
    emb.push(row);
  }

  // 2 MinGRU + ReLU FFN layers
  const layers = [];
  let pos = OFF_LAYERS;
  for (let l = 0; l < N_LAYERS; l++) {
    const wz = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); pos = wz.nextOffset;
    const wh = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); pos = wh.nextOffset;
    const wo = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_MODEL); pos = wo.nextOffset;
    const wu = unpackTernaryBlock(u8, dv, pos, D_FF, D_MODEL); pos = wu.nextOffset;
    const wd = unpackTernaryBlock(u8, dv, pos, D_MODEL, D_FF); pos = wd.nextOffset;
    layers.push({
      wZ: wz.block,
      wH: wh.block,
      wO: wo.block,
      wUp: wu.block,
      wDn: wd.block,
    });
  }
  if (pos !== OFF_LM_HEAD) {
    throw new Error(`Unexpected layer end offset: 0x${pos.toString(16)}`);
  }

  const lm = unpackTernaryBlock(u8, dv, pos, M_OUT, D_MODEL);
  if (lm.nextOffset !== TOTAL_BYTES) {
    throw new Error(`Unexpected LM head end offset: 0x${lm.nextOffset.toString(16)}`);
  }

  return {
    totalBytes: u8.byteLength,
    crc16: storedCrc,
    chordNotes,
    arpPatterns,
    drumBeats,
    slotBounds,
    sigmoidLut,
    tanhLut,
    expLuts,
    styleMeta,
    sdspPitch,
    dynVolScale,
    emb,
    layers,
    lmHead: lm.block,
  };
}

/**
 * Convert a MIDI note to the exact frequency played by the Sony S-DSP using
 * the 14-bit VxPITCH hardware lookup table (64-sample periodic BRR loop at 32 kHz).
 */
export function midiToSdspFreq(model, midi) {
  const clamped = Math.max(MIDI_BASE, Math.min(MIDI_BASE + N_PITCHES - 1, midi));
  const pitch14 = model.sdspPitch[clamped - MIDI_BASE];
  // S-DSP plays at F_out = (VxPITCH / 4096) * (32000 / 64) = VxPITCH * 500 / 4096 Hz
  return (pitch14 * 500.0) / 4096.0;
}

export function forwardLayers(model, tok, h) {
  const x = new Int8Array(model.emb[tok]);
  const sig = model.sigmoidLut;
  const th = model.tanhLut;
  const tmp = new Int8Array(D_FF);

  for (let l = 0; l < N_LAYERS; l++) {
    const layer = model.layers[l];
    const hl = h[l];

    for (let i = 0; i < D_MODEL; i++) {
      const zPre = scaledDotRow(layer.wZ, i, x);
      const hPre = scaledDotRow(layer.wH, i, x);
      const zU8 = sig[zPre + 128];
      const htI8 = th[hPre + 128];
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
  return x;
}

export function stepToken(model, tok, h, lo = 0, hi = M_OUT - 1) {
  const x = forwardLayers(model, tok, h);
  const logits = new Int8Array(M_OUT);
  logits.fill(-128);
  for (let v = lo; v <= hi; v++) {
    logits[v] = scaledDotRow(model.lmHead, v, x);
  }
  return logits;
}

/**
 * Generate one 24-token 4-track bar, updating persistent hidden state h in place.
 */
export function generateBar(model, styleId, phrasePos, tempIdx, h, rng) {
  const ppos = phrasePos & 3;
  const expLut = model.expLuts[tempIdx & 3];

  // Step 0: Bar conditioning prefix (<STYLE_id>, layers only, no LFSR advance)
  forwardLayers(model, STYLE_TOK_BASE + styleId, h);

  let tok = POS_TOK_BASE + ppos;
  const barTokens = new Array(TOKENS_PER_BAR);
  let curRng = rng & 0xffff;

  const topVals = new Int32Array(TOP_K);
  const topIds = new Int32Array(TOP_K);

  for (let pos = 0; pos < TOKENS_PER_BAR; pos++) {
    const [lo, hi] = model.slotBounds[pos];
    const logits = stepToken(model, tok, h, lo, hi);

    const kLim = Math.min(TOP_K, hi - lo + 1);
    let count = 0;

    for (let v = lo; v <= hi; v++) {
      const val = logits[v];
      let insertAt = -1;
      for (let idx = 0; idx < count; idx++) {
        if (val > topVals[idx]) {
          insertAt = idx;
          break;
        }
      }
      if (insertAt !== -1) {
        const end = Math.min(count, kLim - 1);
        for (let k = end; k > insertAt; k--) {
          topVals[k] = topVals[k - 1];
          topIds[k] = topIds[k - 1];
        }
        topVals[insertAt] = val;
        topIds[insertAt] = v;
        if (count < kLim) count++;
      } else if (count < kLim) {
        topVals[count] = val;
        topIds[count] = v;
        count++;
      }
    }

    const maxV = topVals[0];
    let sumW = 0;
    const weights = new Uint8Array(count);
    for (let i = 0; i < count; i++) {
      const diff = maxV - topVals[i];
      const w = expLut[diff > 255 ? 255 : diff];
      weights[i] = w;
      sumW += w;
    }

    curRng = lfsrNext(curRng);
    const thresh = ((curRng & 0xff) * sumW) >> 8;
    let acc = 0;
    let chosen = topIds[count - 1];
    for (let i = 0; i < count; i++) {
      acc += weights[i];
      if (acc > thresh) {
        chosen = topIds[i];
        break;
      }
    }

    barTokens[pos] = chosen;
    tok = chosen;
  }

  // Step 25: Bar tail state commit (feeds final LEAD_7 into persistent h)
  forwardLayers(model, barTokens[TOKENS_PER_BAR - 1], h);

  return { barTokens, rng: curRng };
}

export function generateStream(model, styles, seedU16 = 0, tempIdx = 1) {
  const sess = initSession(seedU16);
  const bars = [];
  const stateCrcs = [];
  let rng = sess.rng;
  for (let i = 0; i < styles.length; i++) {
    const res = generateBar(model, styles[i], i & 3, tempIdx, sess.h, rng);
    rng = res.rng;
    bars.push(res.barTokens);
    stateCrcs.push(stateCrc16(sess.h));
  }
  return { bars, rng, stateCrcs, h: sess.h };
}

/**
 * Decode a 24-token bar into structured 4-track musical events for the S-DSP
 * synthesizer and live 256x224 SNES Piano-Roll Tracker viewport.
 */
export function decodeBar(model, barTokens, styleId = 0, barIndex = 0) {
  const c1 = barTokens[0] - CHORD_BASE;
  const c2 = barTokens[1] - CHORD_BASE;
  const arpMode = barTokens[2] - ARP_BASE;
  const dyn = barTokens[3] - DYN_BASE;

  const drumSteps = [];
  const drumBeatIds = [];
  for (let b = 0; b < 4; b++) {
    const dId = barTokens[4 + b] - DRUM_BASE;
    drumBeatIds.push(dId);
    drumSteps.push(model.drumBeats[dId][0], model.drumBeats[dId][1]);
  }

  const bassSteps = [];
  for (let s = 0; s < 8; s++) {
    const t = barTokens[8 + s];
    if (t === BASS_HOLD) bassSteps.push({ act: "hold", midi: null });
    else if (t === BASS_REST) bassSteps.push({ act: "rest", midi: null });
    else bassSteps.push({ act: "note", midi: BASS_MIDI_MIN + (t - BASS_NOTE_BASE) });
  }

  const leadSteps = [];
  for (let s = 0; s < 8; s++) {
    const t = barTokens[16 + s];
    if (t === LEAD_HOLD) leadSteps.push({ act: "hold", midi: null });
    else if (t === LEAD_REST) leadSteps.push({ act: "rest", midi: null });
    else leadSteps.push({ act: "note", midi: LEAD_MIDI_MIN + (t - LEAD_NOTE_BASE) });
  }

  const arpEvents = [];
  const pat = model.arpPatterns[arpMode];
  for (let s = 0; s < 8; s++) {
    const ch = s < 4 ? c1 : c2;
    const notes = model.chordNotes[ch];
    let cmd = pat[s];
    if (s === 4 && cmd === 0x10 && c2 !== c1) {
      cmd = 0x07;
    }
    if (cmd === 0x10) {
      arpEvents.push({ cmd: 0x10, voiced: [], hold: true });
    } else if (cmd === 0x00) {
      arpEvents.push({ cmd: 0x00, voiced: [], rest: true });
    } else {
      const voiced = [];
      if (cmd & 0x01) voiced.push(notes[0] + (cmd & 0x08 ? 12 : 0));
      if (cmd & 0x02) voiced.push(notes[1]);
      if (cmd & 0x04) voiced.push(notes[2]);
      arpEvents.push({ cmd, voiced, hold: false });
    }
  }

  return {
    barIndex,
    phrasePos: barIndex & 3,
    phraseName: PHRASE_NAMES[barIndex & 3],
    phraseShort: PHRASE_SHORT[barIndex & 3],
    styleId,
    tokens: barTokens.slice(),
    chordH1: c1,
    chordH2: c2,
    chordH1Name: CHORD_NAMES[c1],
    chordH2Name: CHORD_NAMES[c2],
    chordLabel: c1 === c2 ? CHORD_NAMES[c1] : `${CHORD_NAMES[c1]} → ${CHORD_NAMES[c2]}`,
    arpMode,
    arpName: ARP_NAMES[arpMode],
    dyn,
    dynName: DYN_NAMES[dyn],
    dynScale: model.dynVolScale[dyn] / 127.0,
    drumBeatIds,
    drumSteps,
    bassSteps,
    leadSteps,
    arpEvents,
  };
}

export async function loadMusicModel(url = "./ml/out/music_llm.bin") {
  const resp = await fetch(url);
  if (!resp.ok) {
    throw new Error(`Failed to fetch ${url} (HTTP ${resp.status})`);
  }
  const buf = await resp.arrayBuffer();
  return unpackModel(buf);
}
