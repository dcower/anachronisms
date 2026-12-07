/**
 * Pure-integer JavaScript implementation of the SNES AI Symphony (v2)
 * dual-engine SuperFX composer & live on-chip BRR synthesizer (`music_llm.bin`,
 * 22,006 B, single Bank $41) plus exact Sony S-DSP integer BRR decoder.
 *
 * Engine A: Persistent-state 2-layer D=64 1.58-bit MinGRU + ReLU FFN driving
 *           a 16-bar macro song arc (Intro -> Verse -> Chorus -> Bridge) with
 *           30 tokens/bar across 5 tracks (Lead, AI Choir, Chords, Bass, Drums).
 * Engine B: Pure-integer 128-sample harmonic vocal formant / FM wave synthesis
 *           encoded live into 72-byte (8-block) click-free looping Sony BRR.
 * BRR Dec : Exact Sony S-DSP 4-filter integer BRR decoder for the 36.8 KB
 *           multi-cycle SNES Soundfont and live Voice 4 AI BRR patches.
 */

export const TOTAL_BYTES = 0x55f6; // 22,006 B
export const N_LAYERS = 2;
export const D_MODEL = 64;
export const D_FF = 64;
export const M_OUT = 96;
export const N_STYLES = 8;
export const N_SECTIONS = 4;
export const N_PHRASE_POS = 4;
export const STYLE_TOK_BASE = 96;   // 96..103
export const SECTION_TOK_BASE = 104; // 104..107
export const POS_TOK_BASE = 108;     // 108..111
export const VOCAB_SIZE = 112;
export const TOKENS_PER_BAR = 30;
export const STEPS_PER_BAR = 8;
export const TOP_K = 8;
export const N_TEMPS = 4;
export const N_AI_TIMBRES = 8;
export const ARC_LEN = 16;

export const MIDI_BASE = 40; // E2
export const N_PITCHES = 48; // MIDI 40..87

// Token layout ranges (inclusive, M_OUT = 96)
export const CHORD_BASE = 0;       // 0..15
export const ARP_BASE = 16;        // 16..23
export const DYN_BASE = 24;        // 24..27
export const TIMBRE_BASE = 28;     // 28..35
export const VOICEROLE_BASE = 36;  // 36..39
export const DRUM_BASE = 40;       // 40..47
export const BASS_HOLD = 48;
export const BASS_REST = 49;
export const BASS_NOTE_BASE = 50;  // 50..63 -> MIDI 40..53 (E2..F3)
export const BASS_MIDI_MIN = 40;
export const LEAD_HOLD = 64;
export const LEAD_REST = 65;
export const LEAD_NOTE_BASE = 66;  // 66..91 -> MIDI 59..84 (B3..C6)
export const LEAD_MIDI_MIN = 59;
export const EXPR_BASE = 92;       // 92..95

// Fixed binary section offsets (22,006 B = 0x55F6)
const OFF_CHORD_NOTES = 0x0040;
const OFF_ARP_PATTERNS = 0x0070;
const OFF_DRUM_BEATS = 0x00b0;
const OFF_SLOT_BOUNDS = 0x00c0;
const OFF_FORMANT_TABLES = 0x0100;
const OFF_BREATH_LFO = 0x0140;
const OFF_SONG_ARC = 0x0148;
const OFF_CHORD_ROOT_PC = 0x0168;
const OFF_SIN128 = 0x0180;
const OFF_SIGMOID = 0x0200;
const OFF_TANH = 0x0300;
const OFF_EXP = 0x0400;
const OFF_STYLE_META = 0x0800;
const OFF_SDSP_PITCH = 0x0880;
const OFF_DYN_VOL = 0x08e0;
const OFF_EMB = 0x0900;
const OFF_LAYERS = 0x2500;
const OFF_LM_HEAD = 0x4f94;

export const TEMP_NAMES = ["Pure", "Balanced", "Creative", "Wild"];
export const TEMP_VALUES = [0.45, 0.70, 0.95, 1.25];

export const SECTION_NAMES = ["Intro", "Verse", "Chorus", "Bridge"];
export const SECTION_SHORT = ["INT", "VRS", "CHR", "BRG"];
export const PHRASE_NAMES = ["A · Theme", "A' · Answer", "B · Lift", "Fill · Turn"];
export const PHRASE_SHORT = ["A", "A'", "B", "FILL"];

// Default 16-bar macro song arc (mirrored from binary header tables)
export const DEFAULT_ARC_SECTION = [0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 1, 1, 3, 3, 2, 2];
export const DEFAULT_ARC_POS =     [0, 3, 0, 1, 2, 3, 0, 1, 2, 3, 0, 3, 0, 3, 2, 3];

export const CHORD_NAMES = [
  "Cadd9", "Dm7", "Em7", "Fmaj7", "G", "Am7", "Bb", "D",
  "E", "A", "Bm7", "Fm", "Ab", "Cm", "G/B", "Esus4",
];

export const ARP_NAMES = [
  "Swell Pad", "Harp Sweep", "Wave Shimmer", "Shimmer 16",
  "Gallop", "Waltz Sway", "Counter Pluck", "Hero Comp",
];

export const ARP_FEELS = [
  "Lush sustained half-bar strings & pad",
  "Classic JRPG rising harp sweep",
  "Flowing water / starlight wave arpeggio",
  "Sparkling upper-octave harp shimmer (+8va)",
  "Driving boss / cyber power-5th chug",
  "Gentle waltzing root + upper dyad",
  "Expressive offbeat lute counterpoint pluck",
  "Crisp heroic orchestral comping",
];

export const DYN_NAMES = ["PP", "MP", "MF", "FF"];

export const AI_TIMBRE_NAMES = [
  "Choir Aah", "Choir Ooh", "Choir Eeh", "Choir Ohh",
  "Glass FM", "Warm Brass", "Hollow Flute", "Crystal Arp",
];

export const AI_TIMBRE_SHORT = [
  "CHOIR AAH", "CHOIR OOH", "CHOIR EEH", "CHOIR OHH",
  "GLASS FM", "BRASS SYN", "FLUTE", "CRYSTAL",
];

export const AI_TIMBRE_META = [
  { id: 0, name: "Choir Aah", short: "CHOIR AAH", formant: "F1 ~700 Hz · F2 ~1200 Hz", desc: "Open JRPG soprano chorus vowel with rich 3rd harmonic formant peak." },
  { id: 1, name: "Choir Ooh", short: "CHOIR OOH", formant: "F1 ~320 Hz · F2 ~750 Hz", desc: "Velvety angelic 'Ooh' chorus ideal for aquatic and starlight swells." },
  { id: 2, name: "Choir Eeh", short: "CHOIR EEH", formant: "F1 ~300 Hz · F2 ~2200 Hz", desc: "Crystalline upper-formant vowel with shimmering 7th & 8th overtones." },
  { id: 3, name: "Choir Ohh", short: "CHOIR OHH", formant: "F1 ~450 Hz · F2 ~900 Hz", desc: "Warm cathedral 'Ohh' choir anchored by a strong 2nd harmonic resonance." },
  { id: 4, name: "Glass FM", short: "GLASS FM", formant: "Odd-harmonic FM bell", desc: "Glassy crystal bell spectrum with alternating phase overtones." },
  { id: 5, name: "Warm Brass", short: "BRASS SYN", formant: "Poly-synth brass pad", desc: "Lush analog-style synth brass counter-voice with smooth roll-off." },
  { id: 6, name: "Hollow Flute", short: "FLUTE", formant: "Woody odd-harmonic wind", desc: "Resonant hollow woodwind choir voice emphasizing harmonics 1, 3, and 5." },
  { id: 7, name: "Crystal Arp", short: "CRYSTAL", formant: "Sparkling overtone wave", desc: "Bright multi-harmonic overtone synth patch for soaring chorus layers." },
];

export const AI_VOICE_ROLE_NAMES = ["Off", "Harm", "Counter", "Swell"];
export const AI_VOICE_ROLE_FULL = [
  "Off (3-Voice Chords)",
  "Sustained Harmony",
  "Soaring Counter-Melody",
  "Cathedral Choir Swell",
];

export const EXPR_NAMES = ["Straight", "Vibrato", "Grace Run", "Slide Swell"];
export const EXPR_SHORT = ["STR", "VIB", "RUN", "SLD"];

export const DRUM_NAMES = [
  "Rest", "Shaker+Rim", "Kick+Hat", "Snare+Hat",
  "Double Kick", "Snare+Tom", "Tom Roll", "Crash+Kick",
];

export const PATCH_NAMES = {
  lead: ["Warm Pulse", "Crunch Saw", "Airy Flute", "Crystal Bell", "Pipe Organ", "Ocarina", "Cyber Synth", "Hero Brass"],
  bass: ["Tri Bass", "Pick Bass", "Sub Sine", "Moog Bass", "Contrabass", "Pizz Bass", "Saw Bass", "Fanfare Tuba"],
  chord: ["Strings", "Power Str", "Wet Pad", "JRPG Harp", "Choir Pad", "Lute Pluck", "Synth Pad", "Fanfare"],
};

export const STYLE_INFO = [
  { id: 0, name: "Overworld", short: "Overworld", key: "C Major", mood: "Bright JRPG field symphony", accent: "#48e078", bg: "#0e2236" },
  { id: 1, name: "Boss", short: "Boss", key: "A Min / Phryg", mood: "High-tempo battle overdrive", accent: "#f84c4c", bg: "#280c12" },
  { id: 2, name: "Water", short: "Water", key: "D Dorian", mood: "Dreamy aquatic choir & echo", accent: "#40daf8", bg: "#0a1a34" },
  { id: 3, name: "Starlight", short: "Starlight", key: "F Lydian", mood: "Celesta, harp & crystal bells", accent: "#d48cf8", bg: "#140e30" },
  { id: 4, name: "Dungeon", short: "Dungeon", key: "A Harm Min", mood: "Gothic organ & cathedral choir", accent: "#c464e4", bg: "#180c22" },
  { id: 5, name: "Forest", short: "Forest", key: "G Major", mood: "Woodwind ocarina & plucked lute", accent: "#7cea5c", bg: "#0e2618" },
  { id: 6, name: "Cyber", short: "Cyber", key: "E Minor", mood: "Neon synthwave & resonant arps", accent: "#30f0e0", bg: "#0c1028" },
  { id: 7, name: "Victory", short: "Victory", key: "C Maj Heroic", mood: "Triumphant brass & choir fanfare", accent: "#f8da40", bg: "#24180e" },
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
  { id: "cathedral", label: "Cathedral", fbScale: 1.24, volScale: 1.38, delayScale: 1.35 },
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

export function toChoirMidi(midi) {
  if (midi < 60) return midi + 12;
  if (midi > 79) return midi - 12;
  return midi;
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

// =============================================================================
// Exact Sony S-DSP Integer BRR Decoder (Filters 0, 1, 2, 3)
// Matches rom/tools/gen_brr.py & ml/ref_music.py
// =============================================================================

function sdspFilterPred(flt, p1, p2) {
  if (flt === 0) return 0;
  if (flt === 1) return p1 + ((-p1) >> 4);
  if (flt === 2) return (p1 << 1) + ((-p1 * 3) >> 5) - p2 + (p2 >> 4);
  return (p1 << 1) + ((-p1 * 13) >> 6) - p2 + ((p2 * 3) >> 4);
}

function sdspClamp15(s) {
  if (s > 32767) s = 32767;
  else if (s < -32768) s = -32768;
  s &= 0x7fff;
  if (s >= 0x4000) s -= 0x8000;
  return s;
}

/**
 * Decode Sony S-DSP 9-byte BRR blocks into signed 15-bit PCM (Int16Array).
 * Supports all 4 S-DSP ADPCM filters (0..3) and arbitrary multi-cycle samples.
 */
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

// =============================================================================
// Engine B: Pure-Integer On-Chip SuperFX Formant/FM BRR Synthesizer (72 Bytes)
// =============================================================================

export function getAiHarmonicWeights(model, timbreId, barIdx = 0) {
  const tid = timbreId & 7;
  const baseW = model.aiFormantHarm[tid];
  const lfo = model.breathLfo;
  const w = new Int8Array(8);
  w[0] = baseW[0];
  for (let j = 1; j < 8; j++) {
    const bw = baseW[j];
    w[j] = bw !== 0 ? clampI8(bw + lfo[(barIdx + j) & 7]) : 0;
  }
  return w;
}

export function synthAiPcm128(model, timbreId, barIdx = 0) {
  const w = getAiHarmonicWeights(model, timbreId, barIdx);
  const sin128 = model.sin128;
  const pcm = new Int16Array(128);
  for (let i = 0; i < 128; i++) {
    let acc = 0;
    for (let j = 0; j < 8; j++) {
      acc += w[j] * sin128[((j + 1) * i) & 127];
    }
    let s = acc >> 1;
    if (s < -14336) s = -14336;
    else if (s > 14336) s = 14336;
    pcm[i] = s;
  }
  return pcm;
}

export function encodeBrr128(pcm) {
  const out = new Uint8Array(72);
  let prevOld1 = 0;
  const nibs = new Int8Array(16);
  const bestNibs = new Int8Array(16);

  for (let b = 0; b < 8; b++) {
    const base = b * 16;
    const dst = b * 9;

    if (b === 0) {
      let peak = 0;
      for (let m = 0; m < 16; m++) {
        const a = Math.abs(pcm[base + m]);
        if (a > peak) peak = a;
      }
      let shift = 0;
      while (shift < 12 && ((7 << shift) >> 1) < peak) {
        shift++;
      }

      let old1 = 0;
      const half = shift >= 2 ? 1 << (shift - 2) : 0;
      const rsh = shift - 1;
      for (let m = 0; m < 16; m++) {
        const x = pcm[base + m];
        let q;
        if (shift === 0) q = x << 1;
        else if (shift === 1) q = x;
        else q = (x + half) >> rsh;
        if (q < -8) q = -8;
        else if (q > 7) q = 7;
        old1 = (q << shift) >> 1;
        nibs[m] = q & 0x0f;
      }

      out[dst] = (shift << 4) | 0x02; // filter=0, loop=1, end=0
      for (let k = 0; k < 8; k++) {
        out[dst + 1 + k] = ((nibs[2 * k] & 0x0f) << 4) | (nibs[2 * k + 1] & 0x0f);
      }
      prevOld1 = old1;
    } else {
      let bestErr = 0x7fff;
      let bestShift = 12;
      let bestOld1 = prevOld1;
      bestNibs.fill(0);

      for (let shift = 4; shift <= 12; shift++) {
        let curOld1 = prevOld1;
        let err = 0;
        let ok = true;
        const half = 1 << (shift - 2);
        const rsh = shift - 1;

        for (let m = 0; m < 16; m++) {
          const x = pcm[base + m];
          const pred = curOld1 + ((-curOld1) >> 4);
          const diff = x - pred;
          let q = (diff + half) >> rsh;
          if (q < -8) q = -8;
          else if (q > 7) q = 7;
          const dec = pred + ((q << shift) >> 1);
          if (dec < -16384 || dec > 16383) {
            ok = false;
            break;
          }
          err += Math.abs(x - dec) >> 2;
          if (err > 0x7fff) err = 0x7fff;
          nibs[m] = q & 0x0f;
          curOld1 = dec;
        }

        if (ok && err < bestErr) {
          bestErr = err;
          bestShift = shift;
          bestOld1 = curOld1;
          bestNibs.set(nibs);
        }
      }

      out[dst] = (bestShift << 4) | 0x06 | (b === 7 ? 0x01 : 0x00); // filter=1, loop=1, end=(b==7)
      for (let k = 0; k < 8; k++) {
        out[dst + 1 + k] = ((bestNibs[2 * k] & 0x0f) << 4) | (bestNibs[2 * k + 1] & 0x0f);
      }
      prevOld1 = bestOld1;
    }
  }

  return out;
}

export function synthAiBrrPatch(model, timbreId, barIdx = 0) {
  const pcm = synthAiPcm128(model, timbreId, barIdx);
  return encodeBrr128(pcm);
}

// =============================================================================
// Engine A: Ternary 1.58-Bit MinGRU Model Unpack & Inference
// =============================================================================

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

  const magic = String.fromCharCode(u8[0], u8[1], u8[2], u8[3]);
  const version = u8[4];
  if (magic !== "SMUS" || version !== 2) {
    throw new Error(`Unsupported binary header: ${magic} v${version}`);
  }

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

  // Engine B Formant / Breath / Arc / Sin128 tables
  const aiFormantHarm = [];
  for (let t = 0; t < N_AI_TIMBRES; t++) {
    const row = new Int8Array(8);
    const o = OFF_FORMANT_TABLES + t * 8;
    for (let j = 0; j < 8; j++) row[j] = dv.getInt8(o + j);
    aiFormantHarm.push(row);
  }

  const breathLfo = new Int8Array(8);
  for (let i = 0; i < 8; i++) breathLfo[i] = dv.getInt8(OFF_BREATH_LFO + i);

  const songArcSection = Array.from(u8.subarray(OFF_SONG_ARC, OFF_SONG_ARC + ARC_LEN));
  const songArcPos = Array.from(u8.subarray(OFF_SONG_ARC + ARC_LEN, OFF_SONG_ARC + ARC_LEN * 2));
  const chordRootPc = Array.from(u8.subarray(OFF_CHORD_ROOT_PC, OFF_CHORD_ROOT_PC + 16));

  const sin128 = new Int8Array(128);
  for (let i = 0; i < 128; i++) sin128[i] = dv.getInt8(OFF_SIN128 + i);

  // Lookup tables
  const sigmoidLut = new Uint8Array(u8.subarray(OFF_SIGMOID, OFF_SIGMOID + 256));
  const tanhLut = new Int8Array(256);
  for (let i = 0; i < 256; i++) tanhLut[i] = dv.getInt8(OFF_TANH + i);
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

  const dynVolScale = Array.from(u8.subarray(OFF_DYN_VOL, OFF_DYN_VOL + 4));

  // Embeddings [112][64] int8
  const emb = [];
  for (let v = 0; v < VOCAB_SIZE; v++) {
    const row = new Int8Array(D_MODEL);
    const o = OFF_EMB + v * D_MODEL;
    for (let k = 0; k < D_MODEL; k++) row[k] = dv.getInt8(o + k);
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
    aiFormantHarm,
    breathLfo,
    songArcSection,
    songArcPos,
    chordRootPc,
    sin128,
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
 * Exact Sony S-DSP 14-bit VxPITCH playback rate ratio (VxPITCH / 4096) for
 * 64-sample native period instruments (F_native = 500 Hz).
 */
export function midiToSdspRate(model, midi) {
  const clamped = Math.max(MIDI_BASE, Math.min(MIDI_BASE + N_PITCHES - 1, midi));
  return model.sdspPitch[clamped - MIDI_BASE] / 4096.0;
}

/**
 * Exact Sony S-DSP playback rate ratio for 128-sample Live AI BRR Voice 4
 * (F_native = 250 Hz -> VxPITCH = SDSP_PITCH[clamp(midi, 52..79) - 40] << 1).
 */
export function midiToAiBrrRate(model, midi) {
  const clamped = Math.max(52, Math.min(79, midi));
  return ((model.sdspPitch[clamped - MIDI_BASE] << 1) & 0x3fff) / 4096.0;
}

export function midiToSdspFreq(model, midi) {
  return midiToSdspRate(model, midi) * 500.0;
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
 * Generate one 30-token 5-track bar, updating persistent hidden state h in place.
 */
export function generateBar(model, styleId, sectionId, phrasePos, tempIdx, h, rng) {
  const sid = styleId & 7;
  const sec = sectionId & 3;
  const ppos = phrasePos & 3;
  const expLut = model.expLuts[tempIdx & 3];

  // Bar Conditioning Prefix Steps 0 & 1 (layers only, no LFSR advance)
  forwardLayers(model, STYLE_TOK_BASE + sid, h);
  forwardLayers(model, SECTION_TOK_BASE + sec, h);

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

  // Bar Tail State Commit: feed final LEAD_EXPR_B3 (slot 29) back into persistent h
  forwardLayers(model, barTokens[TOKENS_PER_BAR - 1], h);

  return { barTokens, rng: curRng };
}

export function generateStream(model, styles, seedU16 = 0, tempIdx = 1, startArcIdx = 0) {
  const sess = initSession(seedU16);
  const bars = [];
  const stateCrcs = [];
  const sections = [];
  const phrasePositions = [];
  const brrPatches = [];
  let rng = sess.rng;
  for (let i = 0; i < styles.length; i++) {
    const arcIdx = (startArcIdx + i) & 15;
    const sec = model.songArcSection[arcIdx];
    const ppos = model.songArcPos[arcIdx];
    const res = generateBar(model, styles[i], sec, ppos, tempIdx, sess.h, rng);
    rng = res.rng;
    bars.push(res.barTokens);
    sections.push(sec);
    phrasePositions.push(ppos);
    stateCrcs.push(stateCrc16(sess.h));
    brrPatches.push(synthAiBrrPatch(model, res.barTokens[4] - TIMBRE_BASE, i));
  }
  return { bars, rng, stateCrcs, sections, phrasePositions, brrPatches, h: sess.h };
}

/**
 * Compute the exact 8-step AI Choir Voice 4 melody/harmony events for a bar.
 * Matches SPEC.md §3.6 and rom/src/spc_driver.asm ComputeAiChoirNote.
 */
export function decodeAiChoirSteps(model, c1, c2, aiVoiceRole) {
  const n1 = model.chordNotes[c1];
  const n2 = model.chordNotes[c2];
  const steps = new Array(8);
  for (let s = 0; s < 8; s++) {
    if (aiVoiceRole === 0) {
      steps[s] = { act: "off", midi: null };
    } else if (aiVoiceRole === 1) {
      // SUSTAINED_HARMONY
      if (s === 0) steps[s] = { act: "note", midi: toChoirMidi(n1[2]) };
      else if (s === 4 && c2 !== c1) steps[s] = { act: "note", midi: toChoirMidi(n2[2]) };
      else steps[s] = { act: "hold", midi: null };
    } else if (aiVoiceRole === 2) {
      // SOARING_COUNTER
      if (s === 0) steps[s] = { act: "note", midi: toChoirMidi(n1[1]) };
      else if (s === 2) steps[s] = { act: "note", midi: toChoirMidi(n1[2]) };
      else if (s === 4) steps[s] = { act: "note", midi: toChoirMidi(n2[0] + 12) };
      else if (s === 6) steps[s] = { act: "note", midi: toChoirMidi(n2[1]) };
      else steps[s] = { act: "hold", midi: null };
    } else {
      // CHOIR_SWELL
      if (s === 0) steps[s] = { act: "note", midi: toChoirMidi(n1[2]), swell: true };
      else if (s === 4) steps[s] = { act: "note", midi: toChoirMidi(n2[1]), swell: true };
      else steps[s] = { act: "hold", midi: null };
    }
  }
  return steps;
}

/**
 * Decode a 30-token v2 bar into structured 5-track musical events + live Engine B BRR patch.
 */
export function decodeBar(model, barTokens, styleId = 0, barIndex = 0, arcIdx = barIndex & 15) {
  const aIdx = arcIdx & 15;
  const sectionId = model.songArcSection[aIdx];
  const phrasePos = model.songArcPos[aIdx];

  const c1 = (barTokens[0] - CHORD_BASE) & 15;
  const c2 = (barTokens[1] - CHORD_BASE) & 15;
  const arpMode = (barTokens[2] - ARP_BASE) & 7;
  const dyn = (barTokens[3] - DYN_BASE) & 3;
  const aiTimbreId = (barTokens[4] - TIMBRE_BASE) & 7;
  const aiVoiceRole = (barTokens[5] - VOICEROLE_BASE) & 3;

  const drumSteps = [];
  const drumBeatIds = [];
  for (let b = 0; b < 4; b++) {
    const dId = (barTokens[6 + b] - DRUM_BASE) & 7;
    drumBeatIds.push(dId);
    drumSteps.push(model.drumBeats[dId][0], model.drumBeats[dId][1]);
  }

  const bassSteps = [];
  for (let s = 0; s < 8; s++) {
    const t = barTokens[10 + s];
    if (t === BASS_HOLD) bassSteps.push({ act: "hold", midi: null });
    else if (t === BASS_REST) bassSteps.push({ act: "rest", midi: null });
    else bassSteps.push({ act: "note", midi: BASS_MIDI_MIN + (t - BASS_NOTE_BASE) });
  }

  const leadSteps = [];
  for (let s = 0; s < 8; s++) {
    const t = barTokens[18 + s];
    if (t === LEAD_HOLD) leadSteps.push({ act: "hold", midi: null });
    else if (t === LEAD_REST) leadSteps.push({ act: "rest", midi: null });
    else leadSteps.push({ act: "note", midi: LEAD_MIDI_MIN + (t - LEAD_NOTE_BASE) });
  }

  const leadExpr = [];
  for (let b = 0; b < 4; b++) {
    leadExpr.push((barTokens[26 + b] - EXPR_BASE) & 3);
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
      const oct = cmd & 0x08 ? 12 : 0;
      const voiced = [];
      if (cmd & 0x01) voiced.push(notes[0] + oct);
      if (cmd & 0x02) voiced.push(notes[1] + oct);
      if (cmd & 0x04) voiced.push(notes[2] + oct);
      arpEvents.push({ cmd, voiced, hold: false });
    }
  }

  const choirSteps = decodeAiChoirSteps(model, c1, c2, aiVoiceRole);

  // Engine B: forge the live 72-byte Sony BRR vocal/timbre patch & decode its 128-sample waveform!
  const aiHarmonics = getAiHarmonicWeights(model, aiTimbreId, barIndex);
  const aiBrrBytes = synthAiBrrPatch(model, aiTimbreId, barIndex);
  const aiPcm128 = decodeBrr(aiBrrBytes);

  return {
    barIndex,
    arcIdx: aIdx,
    sectionId,
    sectionName: SECTION_NAMES[sectionId],
    sectionShort: SECTION_SHORT[sectionId],
    phrasePos,
    phraseName: PHRASE_NAMES[phrasePos],
    phraseShort: PHRASE_SHORT[phrasePos],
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
    aiTimbreId,
    aiTimbreName: AI_TIMBRE_NAMES[aiTimbreId],
    aiTimbreShort: AI_TIMBRE_SHORT[aiTimbreId],
    aiVoiceRole,
    aiVoiceRoleName: AI_VOICE_ROLE_NAMES[aiVoiceRole],
    aiVoiceRoleFull: AI_VOICE_ROLE_FULL[aiVoiceRole],
    aiHarmonics,
    aiBrrBytes,
    aiPcm128,
    choirSteps,
    drumBeatIds,
    drumSteps,
    bassSteps,
    leadSteps,
    leadExpr,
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
