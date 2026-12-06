/**
 * Exact JavaScript port of the 1993 SNES + SuperFX (GSU-2)
 * AI Turtle v3 Conceptual Fusion engine:
 *   - Engine A: 3-layer 1.58-bit MinGRU LLM (4-token prefill: SUBJECT, ELEMENT, FORM, ACCENT;
 *     V=82, M_out=56, 1,280 combos, 384 held-out OOD fusions, max_len=64)
 *   - Engine B: 56-opcode Q10.6 Turtle / Vector VM on 160x128 Mode 3 canvas
 *     (including DIAM_8, DIAM_14, STAR_8, INV_TRI_14, MIRROR_X around x=80, RING_16;
 *     MAX_VM_STEPS=640)
 *
 * Loads ml/out/turtle_llm.bin (46,904 B) directly and mirrors ml/ref_turtle.py &
 * rom/src/gsu_turtle.asm down to every signed shift, clamp, wrap, LFSR step, and pixel.
 */

export const N_LAYERS = 3;
export const D_MODEL = 96;
export const D_FF = 96;
export const M_OUT = 56;

export const N_SUBJECTS = 10;
export const N_ELEMENTS = 8;
export const N_FORMS = 4;
export const N_ACCENTS = 4;
export const N_COMBOS = N_SUBJECTS * N_ELEMENTS * N_FORMS * N_ACCENTS; // 1,280

export const SUBJ_TOK_BASE = M_OUT;                       // 56..65
export const ELEM_TOK_BASE = SUBJ_TOK_BASE + N_SUBJECTS;  // 66..73
export const FORM_TOK_BASE = ELEM_TOK_BASE + N_ELEMENTS;  // 74..77
export const ACC_TOK_BASE = FORM_TOK_BASE + N_FORMS;      // 78..81
export const VOCAB_SIZE = ACC_TOK_BASE + N_ACCENTS;       // 82

export const TOP_K = 8;
export const MIN_LEN = 16;
export const MAX_LEN = 64;

export const CANVAS_W = 160;
export const CANVAS_H = 128;
export const CANVAS_CLEAR_IDX = 7;
export const MAX_VM_STEPS = 640;

export const HOME_X_FP = 80 << 6; // 5120 (Q10.6)
export const HOME_Y_FP = 64 << 6; // 4096 (Q10.6)

export const TOTAL_BYTES = 0xb738; // 46,904 B
const OFF_SIGMOID = 0x0100;
const OFF_TANH = 0x0200;
const OFF_EXP = 0x0300;
const OFF_DX_Q6 = 0x0400;
const OFF_DY_Q6 = 0x0418;
const OFF_PALETTES = 0x0430;      // 256 B: PALETTES[8][16] uint16 LE BGR555
const OFF_OOD_MASK = 0x0530;      // 160 B: 1,280-bit LSB-first OOD bitmap
const OFF_OOD_SHOWCASE = 0x05d0;  // 32 B: 16 x uint16 LE prompt_idx, 0xFFFF-terminated
const OFF_OOD_SEEDS = 0x05f0;     // 16 B: uint8 recommended seed per showcase entry
const OFF_EMB = 0x0600;           // 7,872 B: EMB[82][96] int8
const OFF_LAYERS = 0x2500;        // 36,030 B: 3 x 12,010 B
const OFF_LM_HEAD = 0xb1be;       // 1,402 B: 56 x 96 ternary block

export const OOD_MASK_BYTES = N_COMBOS >> 3; // 160
export const OOD_SHOWCASE_LEN = 16;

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
  // 50..55: v3 high-leverage geometry opcodes
  "DIAM_8", "DIAM_14", "STAR_8", "INV_TRI_14", "MIRROR_X", "RING_16",
]);

// Compact 4-5 char mnemonics matching the real on-SNES BG2 HUD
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
  "DIAM8", "DIA14", "STAR8", "ITR14", "MIRRX", "RNG16",
]);

export const SUBJECT_NAMES = Object.freeze([
  "CAT", "CASTLE", "ROCKET", "TREE", "FLOWER",
  "ROBOT", "SHIP", "OWL", "DRAGON", "CROWN",
]);

export const SUBJECT_LABELS = Object.freeze([
  "Cat", "Castle", "Rocket", "Tree", "Flower",
  "Robot", "Ship", "Owl", "Dragon", "Crown",
]);

export const ELEMENT_NAMES = Object.freeze([
  "CLASSIC", "ICE", "FIRE", "CYBER",
  "FLORAL", "ROYAL", "SPOOKY", "COSMIC",
]);

export const ELEMENT_LABELS = Object.freeze([
  "Classic", "Ice", "Fire", "Cyber",
  "Floral", "Royal", "Spooky", "Cosmic",
]);

export const FORM_NAMES = Object.freeze([
  "BALANCED", "CHIBI", "TALL", "WIDE",
]);

export const FORM_HUD_NAMES = Object.freeze([
  "BALNC", "CHIBI", "TALL", "WIDE",
]);

export const FORM_LABELS = Object.freeze([
  "Balanced", "Chibi", "Tall", "Wide",
]);

export const ACCENT_NAMES = Object.freeze([
  "PURE", "HALO", "SHARDS", "CREST",
]);

export const ACCENT_LABELS = Object.freeze([
  "Pure", "Halo", "Shards", "Crest",
]);

// Curated color role labels for the 8 Elemental palettes (COL_0..COL_7)
export const ELEMENT_COLOR_ROLES = Object.freeze([
  // 0: CLASSIC
  ["Ivory white", "Slate stone", "Vermilion", "Golden yellow", "Emerald leaf", "Sky cyan", "Blossom rose", "Warm oak"],
  // 1: ICE
  ["Glacier snow", "Glacier blue", "Crystal cyan", "Frost glint", "Aurora teal", "Periwinkle", "Frost pink", "Fjord cobalt"],
  // 2: FIRE
  ["Ash gold", "Basalt stone", "Molten lava", "Solar gold", "Flame orange", "Ember amber", "Magma scarlet", "Obsidian"],
  // 3: CYBER
  ["Laser white", "Gunmetal", "Neon magenta", "Acid yellow", "Tron cyan", "Matrix green", "Synth orange", "Circuit navy"],
  // 4: FLORAL
  ["Petal ivory", "Sage green", "Rose blossom", "Pollen gold", "Leaf emerald", "Dew sky", "Hibiscus", "Garden bark"],
  // 5: ROYAL
  ["Alabaster", "Velvet purple", "Crown ruby", "24K gold", "Regal emerald", "Sapphire", "Gilded amber", "Bronze"],
  // 6: SPOOKY
  ["Bone ivory", "Gothic plum", "Blood crimson", "Ectoplasm", "Spectral mint", "Amethyst", "Pumpkin glow", "Abyssal dark"],
  // 7: COSMIC
  ["Starlight", "Nebula indigo", "Supernova", "Celestial gold", "Pulsar cyan", "Aurora blue", "Nebula pink", "Void purple"],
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
export const DIAM_RADII = Object.freeze([4, 7]);

export const HALT_ID = 48;
export const NOP_ID = 49;
export const MIRROR_X_ID = 54;

export function encodePromptIdx(subjId, elemId, formId, accId) {
  return (((subjId * N_ELEMENTS + elemId) * N_FORMS + formId) * N_ACCENTS + accId);
}

export function decodePromptIdx(promptIdx) {
  const accId = promptIdx & 3;
  let rem = promptIdx >> 2;
  const formId = rem & 3;
  rem >>= 2;
  const elemId = rem & 7;
  const subjId = rem >> 3;
  return { subjId, elemId, formId, accId };
}

export function isOodPrompt(model, subjId, elemId, formId, accId) {
  if (!model || !model.oodMask) return false;
  const idx = encodePromptIdx(subjId, elemId, formId, accId);
  return Boolean((model.oodMask[idx >> 3] >> (idx & 7)) & 1);
}

export function formatQuadLabel(subjId, elemId, formId, accId) {
  return `${SUBJECT_NAMES[subjId]} + ${ELEMENT_NAMES[elemId]} · ${FORM_NAMES[formId]} · ${ACCENT_NAMES[accId]}`;
}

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
  if (op === 54) return "mirror";   // MIRROR_X
  if (op >= 50 && op <= 55) return "shape"; // DIAM_8, DIAM_14, STAR_8, INV_TRI_14, RING_16
  return "ctrl";                    // HALT, NOP
}

export function isVisibleDrawOp(op) {
  return (
    (op >= 0 && op <= 4) ||
    (op >= 24 && op <= 34) ||
    (op >= 50 && op <= 53) ||
    op === 55
  );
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
// Natural Free-Text Prompt Parser -> (SUBJECT, ELEMENT, FORM, ACCENT)
// =============================================================================

const SUBJECT_KEYWORDS = [
  ["cat", "cats", "kitty", "kitten", "feline", "neko", "tabby", "meow"],
  ["castle", "castles", "fortress", "keep", "citadel", "fort", "tower", "stronghold", "palace"],
  ["rocket", "rockets", "spaceship", "shuttle", "starship", "missile", "craft", "shiprocket"],
  ["tree", "trees", "pine", "oak", "bonsai", "wood", "woods", "sapling", "willow", "evergreen"],
  ["flower", "flowers", "bloom", "daisy", "rose", "lotus", "tulip", "sunflower", "lily", "blossom"],
  ["robot", "robots", "mech", "mecha", "bot", "android", "automaton", "droid", "golem"],
  ["ship", "ships", "boat", "galleon", "sailboat", "vessel", "frigate", "pirate", "yacht", "sail"],
  ["owl", "owls", "bird", "hoot", "avian", "barn", "raptor"],
  ["dragon", "dragons", "wyvern", "drake", "wyrm", "serpent", "beast"],
  ["crown", "crowns", "tiara", "diadem", "coronet", "circlet", "regalia"],
];

const ELEMENT_KEYWORDS = [
  ["classic", "storybook", "original", "vintage", "retro", "traditional", "normal"],
  ["ice", "icy", "frost", "frosty", "frozen", "glacial", "glacier", "snow", "snowy", "winter", "arctic", "cold", "chill", "chilly", "crystal", "crystalline", "subzero"],
  ["fire", "fiery", "flame", "flaming", "volcanic", "volcano", "lava", "magma", "inferno", "blaze", "blazing", "ember", "molten", "burning", "burn", "solar", "pyro", "heat", "hot"],
  ["cyber", "cyberpunk", "neon", "digital", "tech", "techno", "circuit", "synth", "synthwave", "hologram", "laser", "matrix", "glitch", "tron", "electric", "mech", "futuristic", "sci-fi", "scifi"],
  ["floral", "botanical", "garden", "blooming", "leafy", "vine", "vines", "moss", "mossy", "nature", "natural", "spring", "petal", "meadow", "grass", "jungle", "verdant", "overgrown", "living"],
  ["royal", "imperial", "gold", "golden", "regal", "gem", "jeweled", "velvet", "king", "queen", "monarch", "ornate", "luxury", "noble", "majestic", "gilded"],
  ["spooky", "haunted", "gothic", "ghost", "ghostly", "scary", "eerie", "witch", "halloween", "undead", "cursed", "phantom", "dark", "shadow", "pumpkin", "creepy", "spectral", "vampire", "graveyard"],
  ["cosmic", "space", "celestial", "nebula", "star", "starry", "starlight", "astral", "galaxy", "galactic", "lunar", "moon", "void", "astro", "stellar", "universe", "aurora", "comet"],
];

const FORM_KEYWORDS = [
  ["balanced", "standard", "regular", "medium", "classicform"],
  ["chibi", "cute", "tiny", "mini", "small", "smol", "little", "squishy", "plump", "round", "baby", "compact"],
  ["tall", "towering", "high", "lofty", "slender", "slim", "long", "spired", "giant", "stretched", "lanky"],
  ["wide", "broad", "stout", "sprawling", "winged", "grand", "massive", "chunky", "huge", "heavy", "expansive"],
];

const ACCENT_KEYWORDS = [
  ["pure", "clean", "minimal", "simple", "plain", "bare", "noaccent"],
  ["halo", "ring", "rings", "aura", "orbit", "orbital", "glow", "glowing", "nimbus", "radiant"],
  ["shards", "shard", "crystals", "sparks", "sparkle", "sparkles", "gems", "flakes", "spikes", "stars", "splinters", "floating"],
  ["crest", "emblem", "banner", "sigil", "horns", "plume", "insignia", "heraldic"],
];

function matchSlot(words, keywordLists) {
  let bestId = -1;
  let bestScore = 0;
  for (let id = 0; id < keywordLists.length; id++) {
    const kws = keywordLists[id];
    for (const w of words) {
      for (let ki = 0; ki < kws.length; ki++) {
        const kw = kws[ki];
        if (w === kw) {
          // Exact match; primary word gets slight tie-break priority
          const score = ki === 0 ? 100 : 90;
          if (score > bestScore) {
            bestScore = score;
            bestId = id;
          }
        } else if (w.length >= 4 && kw.length >= 4 && (w.startsWith(kw) || kw.startsWith(w))) {
          const score = 60;
          if (score > bestScore) {
            bestScore = score;
            bestId = id;
          }
        }
      }
    }
  }
  return bestId;
}

/**
 * Parse natural free-text prompt (e.g., "icy cat", "volcanic castle",
 * "chibi fire robot", "floral rocket halo") into 4 fusion slots.
 * When a (SUBJECT, ELEMENT) pair matches a curated OOD showcase and the user
 * omitted Form/Accent, automatically adopts that showcase's Form/Accent + seed.
 */
export function parseFreeTextPrompt(rawText, currentQuad, model) {
  const cleaned = String(rawText || "")
    .toLowerCase()
    .replace(/[^a-z0-9\s-]/g, " ")
    .trim();
  const words = cleaned.split(/\s+/).filter(Boolean);
  if (words.length === 0) {
    return { matched: false, ...currentQuad, seed: null };
  }

  // Handle "flower" vs "floral": if "flower" appears alongside another subject, treat as FLORAL element
  let subjId = matchSlot(words, SUBJECT_KEYWORDS);
  let elemId = matchSlot(words, ELEMENT_KEYWORDS);
  const formId = matchSlot(words, FORM_KEYWORDS);
  const accId = matchSlot(words, ACCENT_KEYWORDS);

  // Special disambiguation: "blossom rocket" -> rocket + floral (not flower!)
  if (words.includes("blossom") && words.length > 1) {
    const wordsNoBlossom = words.filter((w) => w !== "blossom");
    const otherSubj = matchSlot(wordsNoBlossom, SUBJECT_KEYWORDS);
    if (otherSubj >= 0) {
      subjId = otherSubj;
      if (elemId < 0) elemId = 4; // FLORAL
    }
  }
  // Special disambiguation: "crowned dragon" -> dragon + crest (not crown!)
  if (words.includes("crowned") && words.length > 1) {
    const wordsNoCrowned = words.filter((w) => w !== "crowned");
    const otherSubj = matchSlot(wordsNoCrowned, SUBJECT_KEYWORDS);
    if (otherSubj >= 0) subjId = otherSubj;
  }

  const matchedAny = subjId >= 0 || elemId >= 0 || formId >= 0 || accId >= 0;
  if (!matchedAny) {
    return { matched: false, ...currentQuad, seed: null };
  }

  const finalSubj = subjId >= 0 ? subjId : currentQuad.subjId;
  const finalElem = elemId >= 0 ? elemId : currentQuad.elemId;

  // Check if this (subj, elem) is in the curated OOD showcase for optimal defaults
  let showcaseMatch = null;
  if (model && model.oodShowcase) {
    for (let i = 0; i < model.oodShowcase.length; i++) {
      const entry = model.oodShowcase[i];
      if (entry.subjId === finalSubj && entry.elemId === finalElem) {
        showcaseMatch = entry;
        break;
      }
    }
  }

  let finalForm;
  if (formId >= 0) finalForm = formId;
  else if (showcaseMatch) finalForm = showcaseMatch.formId;
  else if (subjId >= 0 || elemId >= 0) finalForm = 0; // BALANCED
  else finalForm = currentQuad.formId;

  let finalAcc;
  if (accId >= 0) finalAcc = accId;
  else if (showcaseMatch) finalAcc = showcaseMatch.accId;
  else if (subjId >= 0 || elemId >= 0) finalAcc = 0; // PURE
  else finalAcc = currentQuad.accId;

  const exactShowcase =
    showcaseMatch &&
    showcaseMatch.formId === finalForm &&
    showcaseMatch.accId === finalAcc;

  return {
    matched: true,
    subjId: finalSubj,
    elemId: finalElem,
    formId: finalForm,
    accId: finalAcc,
    seed: exactShowcase ? showcaseMatch.seed : 0,
    matchedSlots: {
      subj: subjId >= 0,
      elem: elemId >= 0,
      form: formId >= 0,
      acc: accId >= 0,
    },
  };
}

// =============================================================================
// Binary Unpacking & Engine A (1.58-Bit MinGRU 4-Slot Conceptual Fusion LLM)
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
    throw new Error(`Unexpected weight size: ${bytes.length} bytes (expected ${TOTAL_BYTES})`);
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
  const version = bytes[4];
  if (magic !== "TRTL" || version !== 3) {
    throw new Error(`Invalid weight header (magic=${magic}, version=${version})`);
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
  for (let e = 0; e < N_ELEMENTS; e++) {
    const pal = new Uint16Array(16);
    const rgb = [];
    const hex = [];
    for (let c = 0; c < 16; c++) {
      const bgr = view.getUint16(OFF_PALETTES + (e * 16 + c) * 2, true);
      pal[c] = bgr;
      rgb.push(bgr555ToRgb(bgr));
      hex.push(bgr555ToHex(bgr));
    }
    palettes.push(pal);
    palettesRgb.push(rgb);
    palettesHex.push(hex);
  }

  const oodMask = new Uint8Array(bytes.slice(OFF_OOD_MASK, OFF_OOD_MASK + OOD_MASK_BYTES));

  const oodShowcaseRaw = new Uint16Array(OOD_SHOWCASE_LEN);
  const oodSeedsRaw = new Uint8Array(bytes.slice(OFF_OOD_SEEDS, OFF_OOD_SEEDS + OOD_SHOWCASE_LEN));
  const oodShowcase = [];
  for (let i = 0; i < OOD_SHOWCASE_LEN; i++) {
    const pidx = view.getUint16(OFF_OOD_SHOWCASE + i * 2, true);
    oodShowcaseRaw[i] = pidx;
    if (pidx !== 0xffff && pidx < N_COMBOS) {
      const quad = decodePromptIdx(pidx);
      oodShowcase.push({
        promptIdx: pidx,
        ...quad,
        seed: oodSeedsRaw[i],
        label: formatQuadLabel(quad.subjId, quad.elemId, quad.formId, quad.accId),
      });
    }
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
    version,
    sigmoidLut,
    tanhLut,
    expLut,
    dxQ6,
    dyQ6,
    palettes,
    palettesRgb,
    palettesHex,
    oodMask,
    oodShowcaseRaw,
    oodSeedsRaw,
    oodShowcase,
    emb,
    layers,
    lmHead: lm.block,
  };
}

/**
 * Run the 3 MinGRU + ReLU FFN layers for a single input token `tok`,
 * mutating `h[0..2][0..95]` in place and returning `x[0..95]`.
 */
export function forwardLayers(model, tok, h) {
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
  return x;
}

export function stepToken(model, tok, h) {
  const x = forwardLayers(model, tok, h);
  const logits = new Int8Array(M_OUT);
  for (let v = 0; v < M_OUT; v++) {
    logits[v] = scaledDotRow(model.lmHead, v, x);
  }
  return logits;
}

/**
 * Create a steppable 4-slot Conceptual Fusion LLM session.
 * Mirrors the exact 3-step prefill (SUBJ -> ELEM -> FORM) + generation from ACCENT
 * in ml/ref_turtle.py & rom/src/gsu_turtle.asm.
 */
export function createLlmSession(model, subjId, elemId, formId, accId, seedU16 = 0) {
  const h = [
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
    new Int8Array(D_MODEL),
  ];
  const promptIdx = encodePromptIdx(subjId, elemId, formId, accId);
  let rng = ((seedU16 & 0xffff) ^ (((promptIdx + 1) * 0x9e37) & 0xffff)) & 0xffff;
  if (rng === 0) rng = 0xace1;

  return {
    model,
    subjId,
    elemId,
    formId,
    accId,
    promptIdx,
    seedU16: seedU16 & 0xffff,
    h,
    rng,
    // prefillPhase: 0=SUBJ, 1=ELEM, 2=FORM, 3=generating (starting from ACCENT)
    prefillPhase: 0,
    tok: SUBJ_TOK_BASE + subjId,
    step: 0,
    prog: [],
    done: false,
    lastTopK: [],
    prefillSnapshots: [],
  };
}

/**
 * Advance the LLM session by ONE hardware GSU step.
 * - During prefillPhase 0, 1, 2: runs forwardLayers on SUBJ / ELEM / FORM, skips LM_HEAD, returns null.
 * - During prefillPhase 3: runs stepToken + Top-8 LFSR sampling and returns the emitted opcode (0..55).
 */
export function stepLlmSession(session) {
  if (session.done) return null;
  const { model, h } = session;

  if (session.prefillPhase === 0) {
    forwardLayers(model, SUBJ_TOK_BASE + session.subjId, h);
    session.prefillPhase = 1;
    session.tok = ELEM_TOK_BASE + session.elemId;
    return null;
  }
  if (session.prefillPhase === 1) {
    forwardLayers(model, ELEM_TOK_BASE + session.elemId, h);
    session.prefillPhase = 2;
    session.tok = FORM_TOK_BASE + session.formId;
    return null;
  }
  if (session.prefillPhase === 2) {
    forwardLayers(model, FORM_TOK_BASE + session.formId, h);
    session.prefillPhase = 3;
    session.tok = ACC_TOK_BASE + session.accId;
    return null;
  }

  if (session.step === MAX_LEN - 1) {
    session.prog.push(HALT_ID);
    session.step += 1;
    session.done = true;
    session.lastTopK = [{ op: HALT_ID, logit: 127, weight: 31, prob: 1, chosen: true }];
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

export function generateProgram(model, subjId, elemId, formId, accId, seedU16 = 0) {
  const session = createLlmSession(model, subjId, elemId, formId, accId, seedU16);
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
    h: session.h,
  };
}

// =============================================================================
// Engine B: Exact 56-Opcode Q10.6 Turtle / Vector VM (with MIRROR_X)
// =============================================================================

function plotRaw(fb, x, y, col) {
  if (x >= 0 && x < CANVAS_W && y >= 0 && y < CANVAS_H) {
    fb[y * CANVAS_W + x] = col;
  }
}

function plotClipped(fb, x, y, col, mirrorX) {
  plotRaw(fb, x, y, col);
  if (mirrorX) {
    plotRaw(fb, CANVAS_W - x, y, col);
  }
}

function hlineRaw(fb, x0, x1, y, col) {
  if (y < 0 || y >= CANVAS_H || x0 > x1 || x1 < 0 || x0 >= CANVAS_W) return;
  const xa = x0 < 0 ? 0 : x0;
  const xb = x1 >= CANVAS_W ? CANVAS_W - 1 : x1;
  const rowOff = y * CANVAS_W;
  fb.fill(col, rowOff + xa, rowOff + xb + 1);
}

function hline(fb, x0, x1, y, col, mirrorX) {
  hlineRaw(fb, x0, x1, y, col);
  if (mirrorX) {
    hlineRaw(fb, CANVAS_W - x1, CANVAS_W - x0, y, col);
  }
}

function drawLine(fb, x0, y0, x1, y1, col, mirrorX) {
  const dx = Math.abs(x1 - x0);
  const sx = x0 < x1 ? 1 : -1;
  const dy = -Math.abs(y1 - y0);
  const sy = y0 < y1 ? 1 : -1;
  let err = dx + dy;
  let x = x0;
  let y = y0;
  for (;;) {
    plotClipped(fb, x, y, col, mirrorX);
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

function drawCirc(fb, cx, cy, r, col, mirrorX) {
  let x = r;
  let y = 0;
  let d = 1 - r;
  while (x >= y) {
    plotClipped(fb, cx + x, cy + y, col, mirrorX);
    plotClipped(fb, cx - x, cy + y, col, mirrorX);
    plotClipped(fb, cx + x, cy - y, col, mirrorX);
    plotClipped(fb, cx - x, cy - y, col, mirrorX);
    plotClipped(fb, cx + y, cy + x, col, mirrorX);
    plotClipped(fb, cx - y, cy + x, col, mirrorX);
    plotClipped(fb, cx + y, cy - x, col, mirrorX);
    plotClipped(fb, cx - y, cy - x, col, mirrorX);
    y += 1;
    if (d < 0) {
      d += (y << 1) + 1;
    } else {
      x -= 1;
      d += ((y - x) << 1) + 1;
    }
  }
}

function drawDisc(fb, cx, cy, r, col, mirrorX) {
  let x = r;
  let y = 0;
  let d = 1 - r;
  while (x >= y) {
    hline(fb, cx - x, cx + x, cy + y, col, mirrorX);
    hline(fb, cx - x, cx + x, cy - y, col, mirrorX);
    hline(fb, cx - y, cx + y, cy + x, col, mirrorX);
    hline(fb, cx - y, cx + y, cy - x, col, mirrorX);
    y += 1;
    if (d < 0) {
      d += (y << 1) + 1;
    } else {
      x -= 1;
      d += ((y - x) << 1) + 1;
    }
  }
}

function drawRect(fb, cx, cy, w, h, col, mirrorX) {
  const x0 = cx - (w >> 1);
  const x1 = x0 + w - 1;
  const y0 = cy - (h >> 1);
  for (let row = 0; row < h; row++) {
    hline(fb, x0, x1, y0 + row, col, mirrorX);
  }
}

function drawTri(fb, cx, cy, h, col, mirrorX) {
  const y0 = cy - (h >> 1);
  for (let row = 0; row < h; row++) {
    hline(fb, cx - row, cx + row, y0 + row, col, mirrorX);
  }
}

function drawInvTri(fb, cx, cy, h, col, mirrorX) {
  const y0 = cy - (h >> 1);
  for (let row = 0; row < h; row++) {
    const span = (h - 1) - row;
    hline(fb, cx - span, cx + span, y0 + row, col, mirrorX);
  }
}

function drawDiam(fb, cx, cy, r, col, mirrorX) {
  for (let dy = -r; dy <= r; dy++) {
    const span = r - Math.abs(dy);
    hline(fb, cx - span, cx + span, cy + dy, col, mirrorX);
  }
}

function drawStar8(fb, cx, cy, col, mirrorX) {
  hline(fb, cx - 4, cx + 4, cy, col, mirrorX);
  for (let d = 1; d <= 4; d++) {
    plotClipped(fb, cx, cy - d, col, mirrorX);
    plotClipped(fb, cx, cy + d, col, mirrorX);
  }
  for (let d = 1; d <= 2; d++) {
    plotClipped(fb, cx - d, cy - d, col, mirrorX);
    plotClipped(fb, cx + d, cy - d, col, mirrorX);
    plotClipped(fb, cx - d, cy + d, col, mirrorX);
    plotClipped(fb, cx + d, cy + d, col, mirrorX);
  }
}

function drawRing16(fb, cx, cy, col, mirrorX) {
  drawCirc(fb, cx, cy, 16, col, mirrorX);
  drawCirc(fb, cx, cy, 15, col, mirrorX);
}

/**
 * Execute 56-opcode Turtle/Vector bytecode up to `maxSteps` (defaults to MAX_VM_STEPS = 640).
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
  let mirrorX = 0;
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
      drawLine(fb, x0, y0, x1, y1, 8 + colIdx, mirrorX);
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
      drawCirc(fb, cx, cy, CIRC_RADII[op - 24], 8 + colIdx, mirrorX);
      drew = true;
    } else if (op <= 29) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawDisc(fb, cx, cy, DISC_RADII[op - 27], 8 + colIdx, mirrorX);
      drew = true;
    } else if (op <= 32) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      const [w, h] = RECT_DIMS[op - 30];
      drawRect(fb, cx, cy, w, h, 8 + colIdx, mirrorX);
      drew = true;
    } else if (op <= 34) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawTri(fb, cx, cy, TRI_HEIGHTS[op - 33], 8 + colIdx, mirrorX);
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
    } else if (op === 49) {
      // NOP
    } else if (op <= 51) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawDiam(fb, cx, cy, DIAM_RADII[op - 50], 8 + colIdx, mirrorX);
      drew = true;
    } else if (op === 52) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawStar8(fb, cx, cy, 8 + colIdx, mirrorX);
      drew = true;
    } else if (op === 53) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawInvTri(fb, cx, cy, 8, 8 + colIdx, mirrorX);
      drew = true;
    } else if (op === 54) {
      mirrorX ^= 1;
    } else if (op === 55) {
      const cx = (xFp + 32) >> 6;
      const cy = (yFp + 32) >> 6;
      drawRing16(fb, cx, cy, 8 + colIdx, mirrorX);
      drew = true;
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
        mirrorX,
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
    finalMirrorX: mirrorX,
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
