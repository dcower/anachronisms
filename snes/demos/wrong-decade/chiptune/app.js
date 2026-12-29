/**
 * Interactive UI controller & HiDPI CRT visualizer for the WRONG DECADE
 * Infinite Chiptune Generator (CHIP v1 1.58-bit MinGRU + Sony S-DSP BRR Soundfont).
 */

import {
  loadChipAssets,
  InfiniteChipSession,
  composeFullSong,
  fullSongToPhrases,
  ARC_PHRASES,
  DEFAULT_TEMP,
  TEMPERATURES,
  TEMP_NAMES,
  ARP_STYLE_NAMES,
  SYNTH_BANKS,
  DRUM_K,
  DRUM_S,
  DRUM_CH,
  DRUM_OH,
  DRUM_CR,
  DRUM_TH,
  DRUM_TM,
  DRUM_TL,
  keyNameForTranspose,
} from "./chip_engine.js";

import {
  loadChipSoundfont,
  ChipSynth,
  ECHO_PRESETS,
} from "./chip_synth.js";

import {
  loadHqModel,
  HqInfiniteChipSession,
  composeFullSongHq,
} from "./hq_engine.js";

import {
  loadChq2Model,
  Chq2InfiniteSession,
  composeFullSongChq2,
  CHQ2_ARP_NAMES,
} from "./chq2_engine.js";

// =============================================================================
// App State
// =============================================================================

const LOGICAL_W = 640;
const LOGICAL_H = 340;
const LOOKAHEAD_FG_SEC = 0.25;
const LOOKAHEAD_BG_SEC = 2.5;
const SCHED_INTERVAL_MS = 50;

const TEMP_SLUGS = ["tight", "balanced", "lively", "wild"];
const VALID_BANKS = new Set(SYNTH_BANKS.map((b) => b.id));
const VALID_TRACKS = ["lead", "echo", "arp", "bass", "drums"];
const CHQ2_VARIANTS = {
  "chq2-s": { url: "./chiptune_chq2_s.bin", short: "CHQ2-S", sizeLbl: "0.8 MB", label: "CHQ2-S 806K Poly" },
  "chq2-m": { url: "./chiptune_chq2_m.bin", short: "CHQ2-M", sizeLbl: "1.9 MB", label: "CHQ2-M 2.0M Poly" },
  "chq2-l": { url: "./chiptune_chq2_l.bin", short: "CHQ2-L", sizeLbl: "3.5 MB", label: "CHQ2-L 3.6M Poly" },
};
const isChq2Model = (id) => Object.prototype.hasOwnProperty.call(CHQ2_VARIANTS, id);
let urlSyncTimer = null;

function parseUrlParams(searchStr) {
  const params = new URLSearchParams(searchStr || "");
  const cfg = {};

  const rawSeed = params.get("seed");
  if (rawSeed != null) {
    const cleaned = rawSeed.trim().replace(/^0x/i, "");
    if (/^[0-9a-fA-F]{1,8}$/.test(cleaned)) {
      const parsed = parseInt(cleaned, 16) & 0xffff;
      if (parsed > 0) cfg.seed = parsed;
    }
  }

  const rawModel = (params.get("model") || "").trim().toLowerCase();
  if (rawModel === "hq" || rawModel === "snes" || isChq2Model(rawModel)) {
    cfg.model = rawModel;
  } else if (rawModel === "chq2") {
    const rawSize = (params.get("size") || "").trim().toLowerCase();
    const mapped = `chq2-${rawSize}`;
    cfg.model = isChq2Model(mapped) ? mapped : "chq2-m";
  }

  const rawStyle = (params.get("style") || "").trim().toLowerCase();
  if (rawStyle === "auto" || rawStyle === "keygen" || rawStyle === "nes" || rawStyle === "demo") {
    cfg.chq2Style = rawStyle;
  }

  const rawScale = (params.get("scale") || "").trim().toLowerCase();
  if (rawScale === "auto" || rawScale === "minor" || rawScale === "major") {
    cfg.chq2Scale = rawScale;
  }

  const rawMode = (params.get("mode") || "").trim().toLowerCase();
  if (rawMode === "song" || rawMode === "infinite") {
    cfg.mode = rawMode;
  }

  const rawTemp = (params.get("temp") || "").trim().toLowerCase();
  if (rawTemp !== "") {
    const slugIdx = TEMP_SLUGS.indexOf(rawTemp);
    if (slugIdx >= 0) {
      cfg.tempIdx = slugIdx;
    } else if (/^[0-3]$/.test(rawTemp)) {
      cfg.tempIdx = Number(rawTemp);
    }
  }

  const rawBank = (params.get("bank") || "").trim().toLowerCase();
  if (VALID_BANKS.has(rawBank)) {
    cfg.bank = rawBank;
  }

  const rawEcho = (params.get("echo") || "").trim().toLowerCase();
  if (rawEcho && Object.prototype.hasOwnProperty.call(ECHO_PRESETS, rawEcho)) {
    cfg.echo = rawEcho;
  }

  const rawBpm = params.get("bpm");
  if (rawBpm != null && /^-?\d+$/.test(rawBpm.trim())) {
    const bpm = Number(rawBpm.trim());
    if (Number.isFinite(bpm)) {
      cfg.bpm = Math.max(110, Math.min(180, Math.round(bpm)));
    }
  }

  const rawKey = params.get("key");
  if (rawKey != null && /^[+-]?\d+$/.test(rawKey.trim())) {
    const key = Number(rawKey.trim());
    if (Number.isFinite(key)) {
      cfg.transpose = Math.max(-5, Math.min(7, Math.round(key)));
    }
  }

  const parseTrackList = (raw) => {
    if (!raw) return null;
    const valid = [];
    for (const part of raw.split(",")) {
      const t = part.trim().toLowerCase();
      if (VALID_TRACKS.includes(t) && !valid.includes(t)) valid.push(t);
    }
    return valid.length > 0 ? valid : null;
  };
  const muted = parseTrackList(params.get("mute"));
  if (muted) cfg.muted = muted;
  const solo = parseTrackList(params.get("solo"));
  if (solo) cfg.solo = solo;

  return cfg;
}

function buildUrlSearch() {
  const params = new URLSearchParams();
  params.set("seed", (state.seedU16 & 0xffff).toString(16).toUpperCase().padStart(4, "0"));

  if (state.modelId !== "snes") params.set("model", state.modelId);
  if (isChq2Model(state.modelId)) {
    if (state.chq2Style && state.chq2Style !== "auto") params.set("style", state.chq2Style);
    if (state.chq2Scale && state.chq2Scale !== "auto") params.set("scale", state.chq2Scale);
  }
  if (state.mode === "song") params.set("mode", "song");
  if (state.tempIdx !== DEFAULT_TEMP) {
    params.set("temp", TEMP_SLUGS[state.tempIdx] || String(state.tempIdx));
  }
  if (state.synthBank && state.synthBank !== "auto") {
    params.set("bank", state.synthBank);
  }
  if (state.echoMode && state.echoMode !== "slapback") {
    params.set("echo", state.echoMode);
  }
  if (state.bpm !== 150) params.set("bpm", String(state.bpm));
  if (state.transpose !== 0) params.set("key", String(state.transpose));

  if (state.synth) {
    const muted = VALID_TRACKS.filter((t) => state.synth.muted && state.synth.muted[t]);
    const solo = VALID_TRACKS.filter((t) => state.synth.solo && state.synth.solo[t]);
    if (muted.length > 0) params.set("mute", muted.join(","));
    if (solo.length > 0) params.set("solo", solo.join(","));
  }
  return params;
}

function applyUrlUpdateNow() {
  if (!state.ready) return;
  try {
    const qs = buildUrlSearch().toString();
    const nextUrl = `${window.location.pathname}?${qs}${window.location.hash}`;
    const curUrl = `${window.location.pathname}${window.location.search}${window.location.hash}`;
    if (nextUrl !== curUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  } catch (_) {
    // Ignore history API restrictions (e.g., sandboxed iframe or rate limit)
  }
}

function syncUrlParams(debounced = false) {
  if (!state.ready) return;
  if (urlSyncTimer) {
    window.clearTimeout(urlSyncTimer);
    urlSyncTimer = null;
  }
  if (debounced) {
    urlSyncTimer = window.setTimeout(() => {
      urlSyncTimer = null;
      applyUrlUpdateNow();
    }, 150);
  } else {
    applyUrlUpdateNow();
  }
}

const state = {
  ready: false,
  model: null,
  hqModel: null,
  hqLoading: false,
  chq2Models: {},
  chq2Metas: {},
  chq2Loading: false,
  chq2Worker: null,
  chq2WorkerReady: false,
  chq2ReqId: 0,
  chq2Pending: new Map(),
  chq2Prefetching: false,
  chq2TotalTokens: 0,
  chq2Style: "auto",
  chq2Scale: "auto",
  modelId: "snes", // "snes" | "hq" | "chq2-s" | "chq2-m" | "chq2-l"
  vocab: null,
  seeds: [],
  soundfont: null,
  synth: null,
  session: null,

  mode: "infinite", // "infinite" | "song"
  seedU16: 0x9e4e,
  tempIdx: DEFAULT_TEMP,
  synthBank: "auto",
  echoMode: "slapback",
  bpm: 150,
  transpose: 0,

  playing: false,
  nextRowTime: 0,
  schedTimer: null,
  schedWorker: null,
  schedWorkerUrl: null,
  keepaliveAudio: null,
  keepaliveUrl: null,
  mediaHandlersReady: false,
  rafId: null,
  lastRafTime: 0,

  // Phrase & playback cursors
  phrases: [],           // Generated phrases retained for playback/history/WAV export
  curPhraseIdx: 0,       // Index in `phrases` for scheduler
  curBarInPhrase: 0,
  curRowInBar: 0,
  totalBarsPlayed: 0,

  // Visual event queue synced to audio clock
  visualQueue: [],
  visPhrase: null,
  visBarInPhrase: 0,
  visRowInBar: 0,
  visLeadMidi: 0,
  waveBuf: new Float32Array(256),
};

// =============================================================================
// DOM Elements
// =============================================================================

const $ = (id) => document.getElementById(id);

const els = {
  canvas: $("tracker-canvas"),
  loadingOverlay: $("loading-overlay"),
  btnPlay: $("btn-play"),
  playIcon: $("play-icon"),
  playLabel: $("play-label"),
  btnNewSeed: $("btn-new-seed"),
  btnNextSection: $("btn-next-section"),
  btnExportWav: $("btn-export-wav"),
  seedSelect: $("seed-select"),
  arcStrip: $("arc-strip"),
  modeGroup: $("mode-group"),
  modelGroup: $("model-group"),
  modelBadge: $("model-badge"),
  modelVal: $("model-val"),
  chq2Opts: $("chq2-opts"),
  styleGroup: $("style-group"),
  styleVal: $("style-val"),
  scaleGroup: $("scale-group"),
  scaleVal: $("scale-val"),
  tempGroup: $("temp-group"),
  tempVal: $("temp-val"),
  bankGroup: $("bank-group"),
  bankVal: $("bank-val"),
  echoGroup: $("echo-group"),
  echoVal: $("echo-val"),
  tempoSlider: $("tempo-slider"),
  tempoVal: $("tempo-val"),
  btnTempoReset: $("btn-tempo-reset"),
  keySelect: $("key-select"),
  keyVal: $("key-val"),
  statSection: $("stat-section"),
  statTokens: $("stat-tokens"),
  statGenMs: $("stat-gen-ms"),
  statCrc: $("stat-crc"),
  exportCount: $("export-count"),
  mixerList: $("mixer-list"),
  chordProgressionNote: $("chord-progression-note"),
};

// =============================================================================
// Canvas Setup (HiDPI)
// =============================================================================

const ctx = els.canvas.getContext("2d");

function resizeCanvas() {
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  els.canvas.width = LOGICAL_W * dpr;
  els.canvas.height = LOGICAL_H * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}

// =============================================================================
// Sequence Management
// =============================================================================

function buildArcStrip() {
  els.arcStrip.innerHTML = "";
  ARC_PHRASES.forEach((p, idx) => {
    const chip = document.createElement("div");
    chip.className = "arc-chip";
    chip.dataset.arcIdx = String(idx);
    chip.style.setProperty("--chip-color", p.color);
    chip.textContent = p.name;
    els.arcStrip.appendChild(chip);
  });
}

function updateArcStrip(phrase) {
  const activeIdx = state.mode === "infinite" && phrase ? phrase.arcIdx : -1;
  els.arcStrip.querySelectorAll(".arc-chip").forEach((el) => {
    const idx = Number(el.dataset.arcIdx);
    el.classList.toggle("is-active", idx === activeIdx);
  });
}

function populateSeeds(seeds) {
  els.seedSelect.innerHTML = "";
  seeds.forEach((sd, idx) => {
    const opt = document.createElement("option");
    opt.value = String(sd);
    const hex = `0x${sd.toString(16).toUpperCase().padStart(4, "0")}`;
    opt.textContent = idx === 0 ? `${hex} · WRONG DECADE Anthem` : `${hex} · Seed #${idx + 1}`;
    els.seedSelect.appendChild(opt);
  });
}

function populateKeys() {
  els.keySelect.innerHTML = "";
  for (let s = -5; s <= 7; s++) {
    const opt = document.createElement("option");
    opt.value = String(s);
    const sign = s > 0 ? `+${s}` : `${s}`;
    opt.textContent = `${keyNameForTranspose(s)} (${sign})`;
    if (s === 0) opt.selected = true;
    els.keySelect.appendChild(opt);
  }
}

function ensureSeedOption(seedU16) {
  const val = String(seedU16);
  let found = false;
  for (const opt of els.seedSelect.options) {
    if (opt.value === val) {
      found = true;
      break;
    }
  }
  if (!found) {
    const opt = document.createElement("option");
    opt.value = val;
    const hex = `0x${seedU16.toString(16).toUpperCase().padStart(4, "0")}`;
    opt.textContent = `${hex} · Random`;
    opt.dataset.custom = "1";
    // Remove previous custom random option so dropdown stays tidy
    const prev = els.seedSelect.querySelector('option[data-custom="1"]');
    if (prev) prev.remove();
    els.seedSelect.appendChild(opt);
  }
  els.seedSelect.value = val;
}

function createChq2WorkerClient() {
  if (typeof Worker !== "function") return null;
  try {
    const w = new Worker("./chq2_worker.js", { type: "module" });
    w.onmessage = (e) => {
      const { id, ok, error, ...rest } = e.data || {};
      const pending = state.chq2Pending.get(id);
      if (!pending) return;
      state.chq2Pending.delete(id);
      if (ok) pending.resolve(rest);
      else pending.reject(new Error(error || "CHQ2 worker error"));
    };
    w.onerror = (err) => {
      console.warn("CHQ2 worker failed, falling back to main thread:", err.message || err);
      state.chq2WorkerReady = false;
      for (const [, p] of state.chq2Pending) p.reject(new Error("CHQ2 worker terminated"));
      state.chq2Pending.clear();
    };
    return w;
  } catch (_) {
    return null;
  }
}

function callChq2Worker(cmd, payload = {}) {
  return new Promise((resolve, reject) => {
    if (!state.chq2Worker) {
      reject(new Error("No CHQ2 worker"));
      return;
    }
    const id = ++state.chq2ReqId;
    state.chq2Pending.set(id, { resolve, reject });
    state.chq2Worker.postMessage({ id, cmd, ...payload });
  });
}

async function ensureChq2Loaded(variantId) {
  const v = CHQ2_VARIANTS[variantId];
  if (!v) return null;
  if (state.chq2Metas[variantId] && (state.chq2WorkerReady || state.chq2Models[variantId])) {
    return state.chq2Metas[variantId];
  }
  if (state.chq2Loading) return null;
  state.chq2Loading = true;
  if (els.modelVal) els.modelVal.textContent = `Loading ${v.sizeLbl}…`;

  try {
    if (!state.chq2Worker) {
      state.chq2Worker = createChq2WorkerClient();
    }
    if (state.chq2Worker) {
      try {
        const res = await callChq2Worker("load", { key: variantId, url: v.url });
        state.chq2Metas[variantId] = res.meta;
        state.chq2WorkerReady = true;
        return state.chq2Metas[variantId];
      } catch (err) {
        console.warn(`CHQ2 worker load failed (${variantId}), using main thread:`, err);
        state.chq2WorkerReady = false;
      }
    }
    const m = await loadChq2Model(v.url);
    state.chq2Models[variantId] = m;
    state.chq2Metas[variantId] = {
      bytes: m.bytes,
      nParams: m.nParams,
      nLayers: m.nLayers,
      dModel: m.dModel,
      nHeads: m.nHeads,
      dFf: m.dFf,
      maxSeqLen: m.maxSeqLen,
      crc32: m.crc32,
    };
    return state.chq2Metas[variantId];
  } finally {
    state.chq2Loading = false;
  }
}

function updateModelBadgeUI() {
  const isChq2 = isChq2Model(state.modelId);
  if (els.chq2Opts) els.chq2Opts.hidden = !isChq2;
  const meta = isChq2 ? state.chq2Metas[state.modelId] : null;
  if (isChq2 && meta) {
    const v = CHQ2_VARIANTS[state.modelId];
    const mb = (meta.bytes / (1024 * 1024)).toFixed(2);
    const kLbl = meta.nParams >= 1e6
      ? `${(meta.nParams / 1e6).toFixed(2)}M`
      : `${Math.round(meta.nParams / 1e3)}K`;
    els.modelBadge.textContent = `${v.short} · ${kLbl}`;
    els.modelVal.textContent = `Poly · ${mb} MB`;
  } else if (state.modelId === "hq" && state.hqModel) {
    const mb = (state.hqModel.bytes / (1024 * 1024)).toFixed(2);
    const mParams = (state.hqModel.nParams / 1e6).toFixed(2);
    els.modelBadge.textContent = `CHQ1 · ${mParams}M`;
    els.modelVal.textContent = `HQ · ${mb} MB`;
  } else {
    els.modelBadge.textContent = "CHIP v1 · 38K";
    els.modelVal.textContent = "SNES · 17 KB";
  }
}

function prefetchChq2IfNeeded() {
  if (!isChq2Model(state.modelId) || !state.chq2WorkerReady || state.chq2Prefetching) return;
  if (state.mode === "song") {
    if (state.phrases.length >= 8) return;
  } else if (state.phrases.length - state.curPhraseIdx >= 3) {
    return;
  }
  const myModel = state.modelId;
  const mySeed = state.seedU16;
  const myMode = state.mode;
  const myStyle = state.chq2Style;
  const myScale = state.chq2Scale;
  state.chq2Prefetching = true;
  callChq2Worker("next").then((res) => {
    state.chq2Prefetching = false;
    if (state.modelId !== myModel || state.seedU16 !== mySeed || state.mode !== myMode || state.chq2Style !== myStyle || state.chq2Scale !== myScale) {
      return;
    }
    state.phrases.push(res.phrase);
    state.chq2TotalTokens = res.totalTokens || state.chq2TotalTokens;
    if (state.mode === "infinite" && state.phrases.length > 16) {
      state.phrases.shift();
      state.curPhraseIdx = Math.max(0, state.curPhraseIdx - 1);
    }
    if (state.mode === "song" && state.phrases.length < 8) {
      prefetchChq2IfNeeded();
    }
  }).catch(() => {
    state.chq2Prefetching = false;
  });
}

function initSequence(seedU16, resetPlayhead = true) {
  state.seedU16 = seedU16 & 0xffff;
  ensureSeedOption(state.seedU16);
  if (state.synth) state.synth.resetSequenceState();
  state.visualQueue = [];

  const activeChq2Main = isChq2Model(state.modelId) ? state.chq2Models[state.modelId] : null;
  if (isChq2Model(state.modelId) && ((state.chq2WorkerReady && state.chq2Metas[state.modelId]) || activeChq2Main)) {
    const opts = { style: state.chq2Style, scale: state.chq2Scale };
    if (state.chq2WorkerReady && state.chq2Metas[state.modelId]) {
      // Async init in worker; keep current phrases until first arrives if already playing,
      // or show loading badge briefly on cold switch.
      state.session = null;
      state.chq2TotalTokens = 0;
      const myModel = state.modelId;
      const mySeed = state.seedU16;
      const myMode = state.mode;
      const myStyle = state.chq2Style;
      const myScale = state.chq2Scale;
      state.chq2Prefetching = true;
      (async () => {
        try {
          await callChq2Worker("init", { key: myModel, seedU16: mySeed, tempIdx: state.tempIdx, opts });
          const p1 = await callChq2Worker("next");
          const p2 = await callChq2Worker("next");
          if (state.modelId !== myModel || state.seedU16 !== mySeed || state.mode !== myMode || state.chq2Style !== myStyle || state.chq2Scale !== myScale) {
            state.chq2Prefetching = false;
            return;
          }
          state.phrases = [p1.phrase, p2.phrase];
          state.chq2TotalTokens = p2.totalTokens || 0;
          if (resetPlayhead) {
            state.curPhraseIdx = 0;
            state.curBarInPhrase = 0;
            state.curRowInBar = 0;
            state.totalBarsPlayed = 0;
            state.visPhrase = state.phrases[0];
            state.visBarInPhrase = 0;
            state.visRowInBar = 0;
          }
          if (state.playing && state.synth && state.synth.ctx) {
            state.nextRowTime = state.synth.ctx.currentTime + 0.04;
          }
          state.chq2Prefetching = false;
          updateStatsUI();
          updateMediaSession();
          prefetchChq2IfNeeded();
        } catch (err) {
          console.error("CHQ2 worker init failed:", err);
          state.chq2Prefetching = false;
        }
      })();
      syncUrlParams();
      return;
    } else if (activeChq2Main) {
      if (state.mode === "infinite") {
        state.session = new Chq2InfiniteSession(activeChq2Main, state.seedU16, state.tempIdx, opts);
        state.phrases = [state.session.generateNextPhrase(), state.session.generateNextPhrase()];
      } else {
        state.phrases = composeFullSongChq2(activeChq2Main, state.seedU16, state.tempIdx, opts);
        state.session = null;
      }
    }
  } else if (state.mode === "infinite") {
    if (state.modelId === "hq" && state.hqModel) {
      state.session = new HqInfiniteChipSession(state.hqModel, state.vocab, state.seedU16, state.tempIdx);
    } else {
      state.session = new InfiniteChipSession(state.model, state.vocab, state.seedU16, state.tempIdx);
    }
    const first = state.session.generateNextPhrase();
    const second = state.session.generateNextPhrase();
    state.phrases = [first, second];
  } else {
    const song = (state.modelId === "hq" && state.hqModel)
      ? composeFullSongHq(state.hqModel, state.vocab, state.seedU16, state.tempIdx)
      : composeFullSong(state.model, state.vocab, state.seedU16, state.tempIdx, false);
    state.phrases = fullSongToPhrases(song, state.vocab);
    state.session = null;
  }

  if (resetPlayhead) {
    state.curPhraseIdx = 0;
    state.curBarInPhrase = 0;
    state.curRowInBar = 0;
    state.totalBarsPlayed = 0;
    state.visPhrase = state.phrases[0];
    state.visBarInPhrase = 0;
    state.visRowInBar = 0;
  }

  updateStatsUI();
  updateMediaSession();
  syncUrlParams();
}

function getCurrentPhraseForSched() {
  if (isChq2Model(state.modelId) && state.chq2WorkerReady) {
    prefetchChq2IfNeeded();
    if (state.curPhraseIdx >= state.phrases.length) {
      state.curPhraseIdx = state.mode === "song" ? 0 : Math.max(0, state.phrases.length - 1);
    }
    return state.phrases[state.curPhraseIdx];
  }
  if (state.mode === "infinite") {
    while (state.curPhraseIdx >= state.phrases.length - 1) {
      state.session.setTemp(state.tempIdx);
      const nxt = state.session.generateNextPhrase();
      state.phrases.push(nxt);
      // Keep last 12 phrases so history/export stays bounded without unbounded memory growth
      if (state.phrases.length > 16) {
        state.phrases.shift();
        state.curPhraseIdx--;
      }
    }
  } else if (state.curPhraseIdx >= state.phrases.length) {
    state.curPhraseIdx = 0;
  }
  return state.phrases[state.curPhraseIdx];
}

function updateStatsUI() {
  const p = state.visPhrase || state.phrases[0];
  if (!p) return;

  els.statSection.textContent = p.sectionName;
  const toks = isChq2Model(state.modelId) && state.chq2WorkerReady
    ? state.chq2TotalTokens
    : (state.mode === "infinite" && state.session ? state.session.totalTokens : p.tokensEmitted);
  els.statTokens.textContent = String(toks);
  els.statGenMs.textContent = p.genMs > 0 ? `${p.genMs.toFixed(1)} ms` : "precomputed";
  els.statCrc.textContent = `0x${p.stateCrc.toString(16).toUpperCase().padStart(4, "0")}`;

  const exportPhrases = Math.min(8, state.phrases.length);
  const bars = state.phrases.slice(-exportPhrases).reduce((s, ph) => s + ph.bars.length, 0);
  els.exportCount.textContent = String(bars);

  const arpLbl = isChq2Model(state.modelId)
    ? (CHQ2_ARP_NAMES[p.arpStyle] || "OFF")
    : (ARP_STYLE_NAMES[p.arpStyle] || "16th");
  els.chordProgressionNote.textContent = `${p.chordNames.join(" – ")} · ${arpLbl}`;
  updateArcStrip(p);
}

// =============================================================================
// Background Playback Keepalive (Silent WAV + Media Session + Worker Timer)
// =============================================================================

function setIosPlaybackSession() {
  try {
    if (navigator.audioSession && navigator.audioSession.type !== "playback") {
      navigator.audioSession.type = "playback";
    }
  } catch (_) {
    // Not supported on older iOS / non-WebKit browsers
  }
}

function createSilentWavDataUri(durationSec = 2.0) {
  const sr = 44100;
  const numSamples = Math.floor(sr * durationSec);
  const dataBytes = numSamples * 2;
  const ab = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(ab);
  const writeStr = (off, str) => {
    for (let i = 0; i < str.length; i++) view.setUint8(off + i, str.charCodeAt(i));
  };
  writeStr(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeStr(8, "WAVE");
  writeStr(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sr, true);
  view.setUint32(28, sr * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, "data");
  view.setUint32(40, dataBytes, true);
  // Single +/-1 LSB pair at sample 0..1 (zero periodic click, still non-zero PCM for CoreAudio)
  view.setInt16(44, 1, true);
  view.setInt16(46, -1, true);
  const bytes = new Uint8Array(ab);
  let binary = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    binary += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return `data:audio/wav;base64,${btoa(binary)}`;
}

function ensureKeepaliveAudio() {
  if (state.keepaliveAudio) return state.keepaliveAudio;
  try {
    state.keepaliveUrl = createSilentWavDataUri(2.0);
    const audio = document.createElement("audio");
    audio.src = state.keepaliveUrl;
    audio.loop = true;
    audio.playsInline = true;
    audio.setAttribute("playsinline", "");
    audio.setAttribute("webkit-playsinline", "");
    audio.preload = "auto";
    audio.muted = false;
    audio.volume = 0.01;
    audio.style.display = "none";
    document.body.appendChild(audio);
    audio.load();
    state.keepaliveAudio = audio;
    return audio;
  } catch (_) {
    return null;
  }
}

function updateMediaSession() {
  if (!("mediaSession" in navigator)) return;
  const p = state.visPhrase || state.phrases[0];
  const sectionName = p ? p.sectionName : "Infinite Stream";
  const hex = state.seedU16.toString(16).toUpperCase().padStart(4, "0");

  try {
    if (typeof window.MediaMetadata === "function") {
      const modelLabel = isChq2Model(state.modelId)
        ? CHQ2_VARIANTS[state.modelId].label
        : (state.modelId === "hq" ? "HQ 1.3M Transformer" : "SNES 38K MinGRU");
      navigator.mediaSession.metadata = new window.MediaMetadata({
        title: `Infinite Chiptune · ${sectionName}`,
        artist: `${modelLabel} · Seed 0x${hex}`,
        album: "WRONG DECADE Chiptune",
      });
    }
    navigator.mediaSession.playbackState = state.playing ? "playing" : "paused";
  } catch (_) {
    // Ignore unsupported metadata fields
  }

  if (!state.mediaHandlersReady) {
    state.mediaHandlersReady = true;
    const bind = (action, fn) => {
      try {
        navigator.mediaSession.setActionHandler(action, fn);
      } catch (_) {}
    };
    bind("play", startPlayback);
    bind("pause", stopPlayback);
    bind("nexttrack", jumpToNextSection);
    bind("previoustrack", rollNewSeed);
  }
}

function startSchedulerLoop() {
  stopSchedulerLoop();
  if (typeof window.Worker === "function" && typeof window.Blob === "function") {
    try {
      const code = `const id = setInterval(() => postMessage("tick"), ${SCHED_INTERVAL_MS});`;
      const url = URL.createObjectURL(new Blob([code], { type: "application/javascript" }));
      const worker = new Worker(url);
      worker.onmessage = () => scheduleTick();
      worker.onerror = () => {
        stopSchedulerLoop();
        if (state.playing) {
          state.schedTimer = window.setInterval(scheduleTick, SCHED_INTERVAL_MS);
        }
      };
      state.schedWorker = worker;
      state.schedWorkerUrl = url;
      return;
    } catch (_) {
      // Fallback below
    }
  }
  state.schedTimer = window.setInterval(scheduleTick, SCHED_INTERVAL_MS);
}

function stopSchedulerLoop() {
  if (state.schedWorker) {
    try {
      state.schedWorker.terminate();
    } catch (_) {}
    state.schedWorker = null;
  }
  if (state.schedWorkerUrl) {
    URL.revokeObjectURL(state.schedWorkerUrl);
    state.schedWorkerUrl = null;
  }
  if (state.schedTimer !== null) {
    window.clearInterval(state.schedTimer);
    state.schedTimer = null;
  }
}

function resumeIfSuspended() {
  if (!state.playing || !state.synth || !state.synth.ctx) return;
  if (state.synth.ctx.state !== "running") {
    state.synth.ctx.resume().then(() => {
      scheduleTick();
    }).catch(() => {});
  } else {
    scheduleTick();
  }
}

// =============================================================================
// Audio Scheduler & Transport
// =============================================================================

function rowDurSec() {
  return 60.0 / state.bpm / 4.0;
}

function scheduleTick() {
  if (!state.playing || !state.synth) return;
  const audioCtx = state.synth.ctx;
  if (!audioCtx) return;

  const rDur = rowDurSec();
  if (state.nextRowTime < audioCtx.currentTime - 0.1) {
    state.nextRowTime = audioCtx.currentTime + 0.04;
  }

  const isHidden = typeof document !== "undefined" && document.hidden;
  const lookahead = isHidden ? LOOKAHEAD_BG_SEC : LOOKAHEAD_FG_SEC;

  while (state.nextRowTime < audioCtx.currentTime + lookahead) {
    const phrase = getCurrentPhraseForSched();
    if (!phrase || !phrase.bars || !phrase.bars.length) return;
    const bar = phrase.bars[state.curBarInPhrase];
    const hits = state.synth.scheduleRow(
      phrase,
      state.curBarInPhrase,
      state.curRowInBar,
      state.nextRowTime,
      rDur
    );

    if (isHidden) {
      // Keep UI state loosely synced without piling up visual events in background
      if (state.visPhrase !== phrase) {
        state.visPhrase = phrase;
        updateMediaSession();
      }
    } else {
      state.visualQueue.push({
        time: state.nextRowTime,
        phrase,
        barInPhrase: state.curBarInPhrase,
        rowInBar: state.curRowInBar,
        hits,
      });
      if (state.visualQueue.length > 96) {
        state.visualQueue.splice(0, state.visualQueue.length - 96);
      }
    }

    state.nextRowTime += rDur;
    state.curRowInBar++;

    if (state.curRowInBar >= bar.nRows) {
      state.curRowInBar = 0;
      state.curBarInPhrase++;
      state.totalBarsPlayed++;

      if (state.curBarInPhrase >= phrase.bars.length) {
        state.curBarInPhrase = 0;
        state.curPhraseIdx++;
        if (state.mode === "song" && state.curPhraseIdx >= state.phrases.length) {
          state.curPhraseIdx = 0;
          state.synth.resetSequenceState();
        }
      }
    }
  }
}

function startPlayback() {
  if (!state.ready || state.playing) return;

  // Set iOS playback audio session (ignores hardware silent switch on iOS 17+)
  // and kick the preloaded keepalive <audio> synchronously inside the user gesture.
  setIosPlaybackSession();
  const keepalive = ensureKeepaliveAudio();
  if (keepalive) {
    keepalive.play().catch(() => {});
  }

  const audioCtx = state.synth.ensureContext();
  if (!audioCtx) return;

  if (!audioCtx.onstatechange) {
    audioCtx.onstatechange = () => {
      if (state.playing && audioCtx.state !== "running") {
        audioCtx.resume().catch(() => {});
      }
    };
  }

  state.playing = true;
  state.nextRowTime = audioCtx.currentTime + 0.05;
  scheduleTick();
  startSchedulerLoop();
  updatePlayButton();
  updateMediaSession();

  // If iOS WebKit finishes transitioning suspended -> running asynchronously,
  // resync nextRowTime and immediately feed rows at the live clock.
  if (audioCtx.state !== "running") {
    audioCtx.resume().then(() => {
      if (!state.playing) return;
      if (state.nextRowTime < audioCtx.currentTime) {
        state.nextRowTime = audioCtx.currentTime + 0.04;
      }
      scheduleTick();
    }).catch(() => {});
  }
}

function stopPlayback() {
  state.playing = false;
  stopSchedulerLoop();
  if (state.keepaliveAudio) {
    state.keepaliveAudio.pause();
  }
  updatePlayButton();
  updateMediaSession();
}

function togglePlayback() {
  if (state.playing) stopPlayback();
  else startPlayback();
}

function updatePlayButton() {
  els.btnPlay.classList.toggle("is-playing", state.playing);
  els.btnPlay.setAttribute("aria-pressed", String(state.playing));
  els.playIcon.textContent = state.playing ? "❚❚" : "▶";
  els.playLabel.textContent = state.playing ? "Pause" : "Play Infinite Chiptune";
}

function jumpToNextSection() {
  if (!state.ready) return;
  state.curPhraseIdx++;
  state.curBarInPhrase = 0;
  state.curRowInBar = 0;
  const phrase = getCurrentPhraseForSched();
  state.visPhrase = phrase;
  state.visBarInPhrase = 0;
  state.visRowInBar = 0;
  state.visualQueue = [];
  if (state.playing && state.synth && state.synth.ctx) {
    state.nextRowTime = state.synth.ctx.currentTime + 0.04;
  }
  updateStatsUI();
  updateMediaSession();
  syncUrlParams();
}

function rollNewSeed() {
  if (!state.ready) return;
  const newSeed = Math.floor(Math.random() * 0xffff) || 1;
  initSequence(newSeed, true);
  if (state.playing && state.synth && state.synth.ctx) {
    state.nextRowTime = state.synth.ctx.currentTime + 0.04;
  }
}

// =============================================================================
// HiDPI Tracker Canvas Renderer
// =============================================================================

function drawTrackerFrame() {
  // Background
  ctx.fillStyle = "#080b12";
  ctx.fillRect(0, 0, LOGICAL_W, LOGICAL_H);

  const phrase = state.visPhrase || state.phrases[0];
  if (!phrase) return;

  const barIdx = Math.min(state.visBarInPhrase, phrase.bars.length - 1);
  const bar = phrase.bars[barIdx];
  const rowIdx = Math.min(state.visRowInBar, bar.nRows - 1);
  const accent = phrase.accentColor || "#f2c14e";

  // 1. Top HUD Bar (y: 0..34)
  ctx.fillStyle = "#101521";
  ctx.fillRect(0, 0, LOGICAL_W, 34);
  ctx.fillStyle = accent;
  ctx.fillRect(0, 33, LOGICAL_W, 1);

  // Section Badge
  ctx.fillStyle = accent;
  roundRect(ctx, 12, 7, 108, 20, 4);
  ctx.fill();
  ctx.fillStyle = "#0a0d14";
  ctx.font = "600 10.5px 'IBM Plex Mono', monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(phrase.sectionName, 66, 17.5);

  ctx.textAlign = "left";
  ctx.fillStyle = "#dce3ef";
  ctx.font = "500 11px 'IBM Plex Mono', monospace";
  const barNum = String(bar.globalBarIndex + 1).padStart(3, "0");
  const rowNum = String(rowIdx + 1).padStart(2, "0");
  ctx.fillText(`BAR ${barNum} · R${rowNum}`, 132, 17.5);

  ctx.fillStyle = accent;
  ctx.fillText(`CHORD ${bar.chord.name}`, 256, 17.5);

  ctx.fillStyle = "#8f9bb0";
  const keyStr = keyNameForTranspose(state.transpose + (bar.trans || 0));
  ctx.fillText(`KEY ${keyStr} · ${state.bpm} BPM`, 368, 17.5);

  ctx.textAlign = "right";
  ctx.fillStyle = "#6e7a90";
  const seedHex = state.seedU16.toString(16).toUpperCase().padStart(4, "0");
  ctx.fillText(`SEED 0x${seedHex}`, LOGICAL_W - 12, 17.5);
  ctx.textAlign = "left";

  // 2. Main 4-Bar Piano Roll (y: 42..226)
  const rollX = 56;
  const rollY = 44;
  const rollW = LOGICAL_W - rollX - 12; // 572
  const rollH = 180;

  // Left lane labels
  const lanes = [
    { label: "LEAD",  y: rollY,       h: 72, color: "#f2c14e" },
    { label: "ECHO",  y: rollY + 72,  h: 24, color: "#e879f9" },
    { label: "ARP",   y: rollY + 96,  h: 22, color: "#38bdf8" },
    { label: "BASS",  y: rollY + 118, h: 32, color: "#34d399" },
    { label: "DRUMS", y: rollY + 150, h: 30, color: "#fb7185" },
  ];

  for (let i = 0; i < lanes.length; i++) {
    const ln = lanes[i];
    ctx.fillStyle = i % 2 === 0 ? "#0c1019" : "#0a0e16";
    ctx.fillRect(rollX, ln.y, rollW, ln.h);
    ctx.fillStyle = "#192030";
    ctx.fillRect(rollX, ln.y + ln.h - 1, rollW, 1);

    ctx.fillStyle = ln.color;
    ctx.font = "600 9.5px 'IBM Plex Mono', monospace";
    ctx.fillText(ln.label, 12, ln.y + ln.h * 0.5 + 1);
  }

  // Draw bars across the roll (up to 4 bars)
  const nBars = phrase.bars.length;
  const totalCols = nBars * 16;
  const colW = rollW / totalCols;

  // Vertical beat & bar gridlines
  for (let b = 0; b < nBars; b++) {
    const bx = rollX + b * 16 * colW;
    for (let beat = 1; beat < 4; beat++) {
      ctx.fillStyle = "#131926";
      ctx.fillRect(bx + beat * 4 * colW, rollY, 1, rollH);
    }
    ctx.fillStyle = "#222b40";
    ctx.fillRect(bx, rollY, 1, rollH);

    // Subtle bar chord label at top of lane
    ctx.fillStyle = b === barIdx ? accent : "#4c566a";
    ctx.font = "500 9px 'IBM Plex Mono', monospace";
    ctx.fillText(phrase.bars[b].chord.name, bx + 4, rollY + 9);
  }

  // Note blocks per bar
  for (let b = 0; b < nBars; b++) {
    const br = phrase.bars[b];
    const bStart = b * 16;

    // LEAD (MIDI 58..90)
    if (br.leadEn) {
      let r = 0;
      while (r < br.nRows) {
        const n = br.leadRows[r * 2];
        const fx = br.leadRows[r * 2 + 1];
        if (n >= 0x20) {
          let d = 1;
          while (r + d < br.nRows && br.leadRows[(r + d) * 2] === 0x00) d++;
          const norm = Math.max(0, Math.min(1, (n - 58) / 32));
          const ny = lanes[0].y + 12 + (1 - norm) * (lanes[0].h - 20);
          const x = rollX + (bStart + r) * colW + 0.5;
          const w = Math.max(3, d * colW - 1.5);
          const isNow = b === barIdx && rowIdx >= r && rowIdx < r + d;
          ctx.fillStyle = isNow ? "#fff1b8" : fx ? "#fbbf24" : "#f2c14e";
          roundRect(ctx, x, ny, w, 6, 1.5);
          ctx.fill();
          r += d;
        } else {
          r++;
        }
      }
    }

    // ECHO / OCT / COUNTER
    if (br.counterRows) {
      let r = 0;
      while (r < br.nRows) {
        const n = br.counterRows[r * 2];
        if (n >= 0x20) {
          let d = 1;
          while (r + d < br.nRows && br.counterRows[(r + d) * 2] === 0x00) d++;
          const norm = Math.max(0, Math.min(1, (n - 58) / 32));
          const ny = lanes[1].y + 3 + (1 - norm) * (lanes[1].h - 9);
          ctx.fillStyle = "#e879f9";
          roundRect(ctx, rollX + (bStart + r) * colW + 0.5, ny, Math.max(3, d * colW - 1.5), 4.5, 1);
          ctx.fill();
          r += d;
        } else r++;
      }
    } else if (br.echoEn || br.octDbl) {
      for (let r = 0; r < br.nRows; r++) {
        const n = br.leadRows[r * 2];
        if (n >= 0x20) {
          const offsetR = br.octDbl ? 0 : 3;
          const gx = bStart + r + offsetR;
          if (gx < totalCols) {
            const norm = Math.max(0, Math.min(1, (n - 58) / 32));
            const ny = lanes[1].y + 4 + (1 - norm) * (lanes[1].h - 10);
            ctx.fillStyle = br.octDbl ? "rgba(232,121,249,0.9)" : "rgba(232,121,249,0.48)";
            ctx.fillRect(rollX + gx * colW + 0.5, ny, Math.max(2.5, colW - 1), 4);
          }
        }
      }
    }

    // ARP chord steps
    if (br.arpEn) {
      const rootNorm = Math.max(0, Math.min(1, (br.chord.arpRoot - 48) / 18));
      const ay = lanes[2].y + 4 + (1 - rootNorm) * (lanes[2].h - 11);
      for (let r = 0; r < br.nRows; r++) {
        if (br.arpStyle === 1 && r % 2 === 1) continue;
        ctx.fillStyle = r % 4 === 0 ? "#38bdf8" : "rgba(56,189,248,0.5)";
        ctx.fillRect(rollX + (bStart + r) * colW + 0.5, ay, Math.max(2, colW - 1.5), 5);
      }
    }

    // BASS (MIDI 34..60)
    if (br.bassEn) {
      if (br.subSine) {
        ctx.fillStyle = "rgba(52,211,153,0.65)";
        roundRect(ctx, rollX + bStart * colW + 1, lanes[3].y + 13, 16 * colW - 2, 7, 2);
        ctx.fill();
      } else {
        for (let r = 0; r < br.nRows; r++) {
          const n = br.bassRows[r] & 0x7f;
          const acc = Boolean(br.bassRows[r] & 0x80);
          if (n >= 0x20) {
            const norm = Math.max(0, Math.min(1, (n - 34) / 26));
            const by = lanes[3].y + 3 + (1 - norm) * (lanes[3].h - 10);
            ctx.fillStyle = acc ? "#6ee7b7" : "#34d399";
            ctx.fillRect(rollX + (bStart + r) * colW + 0.5, by, Math.max(2.5, colW - 1.2), 5);
          }
        }
      }
    }

    // DRUMS (4 mini sub-rows: CR/TOM, HAT, SNARE, KICK)
    if (br.drumsEn) {
      for (let r = 0; r < br.nRows; r++) {
        const dm = br.drumRows[r] | (br.dblHats && !(br.drumRows[r] & DRUM_S) ? DRUM_CH : 0);
        const x = rollX + (bStart + r) * colW + 0.5;
        const w = Math.max(2.2, colW - 1.4);
        if (dm & (DRUM_CR | DRUM_TH | DRUM_TM | DRUM_TL)) {
          ctx.fillStyle = "#fde047";
          ctx.fillRect(x, lanes[4].y + 3, w, 4);
        }
        if (dm & (DRUM_CH | DRUM_OH)) {
          ctx.fillStyle = (dm & DRUM_OH) ? "#38bdf8" : "rgba(148,163,184,0.65)";
          ctx.fillRect(x, lanes[4].y + 9, w, 4);
        }
        if (dm & DRUM_S) {
          ctx.fillStyle = "#fb923c";
          ctx.fillRect(x, lanes[4].y + 15, w, 5);
        }
        if (dm & DRUM_K) {
          ctx.fillStyle = "#fb7185";
          ctx.fillRect(x, lanes[4].y + 22, w, 5);
        }
      }
    }
  }

  // Playhead cursor
  const phCol = barIdx * 16 + rowIdx;
  const phX = rollX + phCol * colW;
  ctx.fillStyle = "rgba(255, 255, 255, 0.08)";
  ctx.fillRect(phX, rollY, Math.max(3, colW), rollH);
  ctx.fillStyle = accent;
  ctx.fillRect(phX, rollY, 2, rollH);

  // 3. Bottom Strip (y: 236..328)
  const botY = 236;
  const botH = 92;

  // Left: S-DSP Stereo Oscilloscope
  const oscX = 12;
  const oscW = 248;
  ctx.fillStyle = "#0c1019";
  ctx.fillRect(oscX, botY, oscW, botH);
  ctx.strokeStyle = "#1d2433";
  ctx.strokeRect(oscX + 0.5, botY + 0.5, oscW - 1, botH - 1);

  ctx.fillStyle = "#6e7a90";
  ctx.font = "500 9px 'IBM Plex Mono', monospace";
  ctx.fillText("S-DSP OUTPUT SCOPE", oscX + 8, botY + 12);

  // Zero line
  ctx.fillStyle = "#1a2232";
  ctx.fillRect(oscX + 1, botY + botH * 0.55, oscW - 2, 1);

  if (state.synth) state.synth.getWaveform(state.waveBuf);
  ctx.strokeStyle = accent;
  ctx.lineWidth = 1.6;
  ctx.beginPath();
  for (let i = 0; i < state.waveBuf.length; i++) {
    const px = oscX + 6 + (i / (state.waveBuf.length - 1)) * (oscW - 12);
    const py = botY + botH * 0.55 - state.waveBuf[i] * 30;
    if (i === 0) ctx.moveTo(px, py);
    else ctx.lineTo(px, py);
  }
  ctx.stroke();

  // Middle: 128-D MinGRU Hidden State "Writing Bars" Heatmap (h[2][64])
  const hmX = 270;
  const hmW = 222;
  ctx.fillStyle = "#0c1019";
  ctx.fillRect(hmX, botY, hmW, botH);
  ctx.strokeStyle = "#1d2433";
  ctx.strokeRect(hmX + 0.5, botY + 0.5, hmW - 1, botH - 1);

  ctx.fillStyle = "#6e7a90";
  const chq2Meta = isChq2Model(state.modelId) ? state.chq2Metas[state.modelId] : null;
  const hmTitle = chq2Meta
    ? `CHQ2 L${chq2Meta.nLayers} STATE`
    : (state.modelId === "hq" ? "TRANSFORMER L6 STATE" : "MINGRU h[2][64] STATE");
  ctx.fillText(hmTitle, hmX + 8, botY + 12);

  const cellW = (hmW - 16) / 64;
  const h0 = phrase.h0Snapshot;
  const h1 = phrase.h1Snapshot;
  if (h0 && h1) {
    for (let i = 0; i < 64; i++) {
      ctx.fillStyle = stateColor(h0[i]);
      ctx.fillRect(hmX + 8 + i * cellW, botY + 22, Math.max(1.5, cellW - 0.5), 28);
      ctx.fillStyle = stateColor(h1[i]);
      ctx.fillRect(hmX + 8 + i * cellW, botY + 54, Math.max(1.5, cellW - 0.5), 28);
    }
  }
  ctx.fillStyle = "#4b5568";
  ctx.font = "500 8px 'IBM Plex Mono', monospace";
  const lMid = chq2Meta ? `L${Math.max(1, chq2Meta.nLayers >> 1)}` : (state.modelId === "hq" ? "L3" : "L0");
  const lTop = chq2Meta ? `L${chq2Meta.nLayers}` : (state.modelId === "hq" ? "L6" : "L1");
  ctx.fillText(lMid, hmX + 10, botY + 47);
  ctx.fillText(lTop, hmX + 10, botY + 79);

  // Right: 8-Voice S-DSP VU Meters
  const vuX = 502;
  const vuW = LOGICAL_W - vuX - 12;
  ctx.fillStyle = "#0c1019";
  ctx.fillRect(vuX, botY, vuW, botH);
  ctx.strokeStyle = "#1d2433";
  ctx.strokeRect(vuX + 0.5, botY + 0.5, vuW - 1, botH - 1);

  ctx.fillStyle = "#6e7a90";
  ctx.font = "500 9px 'IBM Plex Mono', monospace";
  ctx.fillText("8-VOICE S-DSP", vuX + 8, botY + 12);

  const vColors = ["#f2c14e", "#e879f9", "#38bdf8", "#34d399", "#fb7185", "#fb923c", "#94a3b8", "#fde047"];
  const vLabels = ["V0", "V1", "V2", "V3", "V4", "V5", "V6", "V7"];
  const barSlot = (vuW - 14) / 8;
  const maxBarH = 52;
  const vuArr = state.synth ? state.synth.voiceVu : null;

  for (let i = 0; i < 8; i++) {
    const val = vuArr ? vuArr[i] : 0;
    const bx = vuX + 8 + i * barSlot;
    const bh = Math.round(val * maxBarH);
    ctx.fillStyle = "#151b28";
    ctx.fillRect(bx, botY + 22, barSlot - 3, maxBarH);
    if (bh > 0) {
      ctx.fillStyle = vColors[i];
      ctx.fillRect(bx, botY + 22 + (maxBarH - bh), barSlot - 3, bh);
    }
    ctx.fillStyle = "#64748b";
    ctx.font = "500 7.5px 'IBM Plex Mono', monospace";
    ctx.textAlign = "center";
    ctx.fillText(vLabels[i], bx + (barSlot - 3) * 0.5, botY + 83);
  }
  ctx.textAlign = "left";
}

function stateColor(v) {
  const n = Math.max(-1, Math.min(1, v / 127));
  if (n >= 0) {
    const r = Math.round(22 + n * 220);
    const g = Math.round(28 + n * 165);
    const b = Math.round(44 + n * 34);
    return `rgb(${r},${g},${b})`;
  } else {
    const a = -n;
    const r = Math.round(22 + a * 34);
    const g = Math.round(28 + a * 160);
    const b = Math.round(44 + a * 204);
    return `rgb(${r},${g},${b})`;
  }
}

function roundRect(c, x, y, w, h, r) {
  const rr = Math.min(r, w * 0.5, h * 0.5);
  c.beginPath();
  c.moveTo(x + rr, y);
  c.arcTo(x + w, y, x + w, y + h, rr);
  c.arcTo(x + w, y + h, x, y + h, rr);
  c.arcTo(x, y + h, x, y, rr);
  c.arcTo(x, y, x + w, y, rr);
  c.closePath();
}

function updateMixerVus() {
  if (!state.synth) return;
  for (const k of ["lead", "echo", "arp", "bass", "drums"]) {
    const fill = document.getElementById(`vu-${k}`);
    if (fill) {
      fill.style.width = `${Math.round(state.synth.trackVu[k] * 100)}%`;
    }
  }
}

function rafLoop(ts) {
  const dt = state.lastRafTime ? Math.min(0.05, (ts - state.lastRafTime) / 1000) : 0.016;
  state.lastRafTime = ts;

  if (typeof document !== "undefined" && document.hidden) {
    state.rafId = window.requestAnimationFrame(rafLoop);
    return;
  }

  if (state.synth) {
    const now = state.synth.ctx ? state.synth.ctx.currentTime : 0;
    let phraseChanged = false;

    while (state.visualQueue.length > 0 && state.visualQueue[0].time <= now) {
      const ev = state.visualQueue.shift();
      if (state.visPhrase !== ev.phrase) {
        state.visPhrase = ev.phrase;
        phraseChanged = true;
      }
      state.visBarInPhrase = ev.barInPhrase;
      state.visRowInBar = ev.rowInBar;
      state.synth.pushVisualHits(ev.hits);
    }

    if (phraseChanged) {
      updateStatsUI();
      updateMediaSession();
    }
    state.synth.tickVisuals(dt);
    updateMixerVus();
  }

  drawTrackerFrame();
  state.rafId = window.requestAnimationFrame(rafLoop);
}

// =============================================================================
// Control Wiring
// =============================================================================

function setActiveSeg(container, attr, value) {
  container.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.classList.toggle("is-active", btn.getAttribute(attr) === String(value));
  });
}

function wireControls() {
  els.btnPlay.addEventListener("click", togglePlayback);

  els.btnNewSeed.addEventListener("click", rollNewSeed);

  els.btnNextSection.addEventListener("click", jumpToNextSection);

  els.seedSelect.addEventListener("change", () => {
    if (!state.ready) return;
    const sd = Number(els.seedSelect.value) & 0xffff;
    initSequence(sd, true);
    if (state.playing && state.synth && state.synth.ctx) {
      state.nextRowTime = state.synth.ctx.currentTime + 0.04;
    }
  });

  // Model toggle (SNES 38K MinGRU <-> HQ 1.3M CHQ1 <-> CHQ2 Polyphonic)
  if (els.modelGroup) {
    els.modelGroup.addEventListener("click", async (e) => {
      const btn = e.target.closest(".seg-btn");
      if (!btn || !state.ready || state.hqLoading || state.chq2Loading) return;
      const targetModel = btn.dataset.model;
      if (targetModel === state.modelId) return;

      if (targetModel === "hq" && !state.hqModel) {
        state.hqLoading = true;
        els.modelVal.textContent = "Loading 1.3 MB…";
        try {
          state.hqModel = await loadHqModel("./chiptune_hq.bin");
        } catch (err) {
          console.error("Failed to load HQ model:", err);
          els.modelVal.textContent = "Load failed";
          state.hqLoading = false;
          return;
        }
        state.hqLoading = false;
      } else if (isChq2Model(targetModel)) {
        try {
          const meta = await ensureChq2Loaded(targetModel);
          if (!meta) return;
        } catch (err) {
          console.error(`Failed to load ${targetModel}:`, err);
          els.modelVal.textContent = "Load failed";
          window.setTimeout(updateModelBadgeUI, 1500);
          return;
        }
      }

      state.modelId = targetModel;
      setActiveSeg(els.modelGroup, "data-model", targetModel);
      updateModelBadgeUI();

      initSequence(state.seedU16, true);
      if (state.playing && state.synth && state.synth.ctx) {
        state.nextRowTime = state.synth.ctx.currentTime + 0.04;
      }
    });
  }

  // CHQ2 Style & Scale selectors
  if (els.styleGroup) {
    els.styleGroup.addEventListener("click", (e) => {
      const btn = e.target.closest(".seg-btn");
      if (!btn || !state.ready) return;
      const val = btn.dataset.style;
      if (val === state.chq2Style) return;
      state.chq2Style = val;
      setActiveSeg(els.styleGroup, "data-style", val);
      els.styleVal.textContent = val.charAt(0).toUpperCase() + val.slice(1);
      if (isChq2Model(state.modelId)) initSequence(state.seedU16, true);
      else syncUrlParams();
    });
  }
  if (els.scaleGroup) {
    els.scaleGroup.addEventListener("click", (e) => {
      const btn = e.target.closest(".seg-btn");
      if (!btn || !state.ready) return;
      const val = btn.dataset.scale;
      if (val === state.chq2Scale) return;
      state.chq2Scale = val;
      setActiveSeg(els.scaleGroup, "data-scale", val);
      els.scaleVal.textContent = val.charAt(0).toUpperCase() + val.slice(1);
      if (isChq2Model(state.modelId)) initSequence(state.seedU16, true);
      else syncUrlParams();
    });
  }

  // Mode toggle
  els.modeGroup.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn || !state.ready) return;
    const mode = btn.dataset.mode;
    if (mode === state.mode) return;
    state.mode = mode;
    setActiveSeg(els.modeGroup, "data-mode", mode);
    initSequence(state.seedU16, true);
    if (state.playing && state.synth && state.synth.ctx) {
      state.nextRowTime = state.synth.ctx.currentTime + 0.04;
    }
  });

  // Temperature selector
  els.tempGroup.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    const tIdx = Number(btn.dataset.temp);
    setTemp(tIdx);
  });

  // Synth Bank selector
  els.bankGroup.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    const bank = btn.dataset.bank;
    state.synthBank = bank;
    if (state.synth) state.synth.setSynthBank(bank);
    setActiveSeg(els.bankGroup, "data-bank", bank);
    const meta = SYNTH_BANKS.find((b) => b.id === bank);
    els.bankVal.textContent = meta ? meta.label : bank;
    syncUrlParams();
  });

  // Echo selector
  els.echoGroup.addEventListener("click", (e) => {
    const btn = e.target.closest(".seg-btn");
    if (!btn) return;
    setEcho(btn.dataset.echo);
  });

  // Tempo slider & reset
  els.tempoSlider.addEventListener("input", () => {
    state.bpm = Number(els.tempoSlider.value);
    els.tempoVal.textContent = `${state.bpm} BPM`;
    syncUrlParams(true);
  });

  els.tempoSlider.addEventListener("change", () => {
    state.bpm = Number(els.tempoSlider.value);
    els.tempoVal.textContent = `${state.bpm} BPM`;
    syncUrlParams(false);
  });

  els.btnTempoReset.addEventListener("click", () => {
    state.bpm = 150;
    els.tempoSlider.value = "150";
    els.tempoVal.textContent = "150 BPM";
    syncUrlParams();
  });

  // Key transpose
  els.keySelect.addEventListener("change", () => {
    state.transpose = Number(els.keySelect.value);
    if (state.synth) state.synth.setTranspose(state.transpose);
    const sign = state.transpose > 0 ? `+${state.transpose}` : `${state.transpose}`;
    els.keyVal.textContent = `${keyNameForTranspose(state.transpose)} (${sign})`;
    syncUrlParams();
  });

  // 5-Track Mute/Solo mixer
  els.mixerList.addEventListener("click", (e) => {
    const mBtn = e.target.closest("[data-mute]");
    const sBtn = e.target.closest("[data-solo]");
    if (!state.synth) return;

    if (mBtn) {
      const trk = mBtn.dataset.mute;
      const next = !state.synth.muted[trk];
      state.synth.setMuted(trk, next);
      mBtn.classList.toggle("is-muted", next);
      mBtn.setAttribute("aria-pressed", String(next));
      syncUrlParams();
    } else if (sBtn) {
      const trk = sBtn.dataset.solo;
      const next = !state.synth.solo[trk];
      state.synth.setSolo(trk, next);
      sBtn.classList.toggle("is-solo", next);
      sBtn.setAttribute("aria-pressed", String(next));
      syncUrlParams();
    }
  });

  // Export WAV
  els.btnExportWav.addEventListener("click", async () => {
    if (!state.ready || !state.synth) return;
    els.btnExportWav.disabled = true;
    const orig = els.btnExportWav.innerHTML;
    els.btnExportWav.textContent = "Rendering WAV…";
    try {
      const subset = state.phrases.slice(-8);
      const blob = await state.synth.renderPhrasesToWavBlob(subset, state.bpm);
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const hex = state.seedU16.toString(16).toUpperCase().padStart(4, "0");
      a.href = url;
      a.download = `wrong_decade_chiptune_0x${hex}_${state.bpm}bpm.wav`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 4000);
    } catch (err) {
      console.error("WAV export failed:", err);
      alert(`WAV export failed: ${err.message}`);
    } finally {
      els.btnExportWav.innerHTML = orig;
      els.btnExportWav.disabled = false;
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT" || e.target.tagName === "TEXTAREA") return;
    if (e.code === "Space") {
      e.preventDefault();
      togglePlayback();
    } else if (e.key === "r" || e.key === "R") {
      rollNewSeed();
    } else if (e.key === "n" || e.key === "N") {
      jumpToNextSection();
    } else if (e.key === "1" || e.key === "2" || e.key === "3" || e.key === "4") {
      setTemp(Number(e.key) - 1);
    } else if (e.key === "e" || e.key === "E") {
      const order = ["slapback", "deep", "dry"];
      setEcho(order[(order.indexOf(state.echoMode) + 1) % order.length]);
    }
  });
}

function setTemp(tIdx) {
  state.tempIdx = Math.max(0, Math.min(3, tIdx));
  if (state.session) state.session.setTemp(state.tempIdx);
  if (isChq2Model(state.modelId) && state.chq2WorkerReady) {
    callChq2Worker("setTemp", { tempIdx: state.tempIdx }).catch(() => {});
  }
  setActiveSeg(els.tempGroup, "data-temp", state.tempIdx);
  els.tempVal.textContent = `${TEMP_NAMES[state.tempIdx]} · ${TEMPERATURES[state.tempIdx].toFixed(2)}`;
  syncUrlParams();
}

function setEcho(modeId) {
  state.echoMode = modeId;
  if (state.synth) state.synth.setEchoMode(modeId);
  setActiveSeg(els.echoGroup, "data-echo", modeId);
  els.echoVal.textContent = ECHO_PRESETS[modeId].label;
  syncUrlParams();
}

// =============================================================================
// Boot
// =============================================================================

async function boot() {
  els.btnPlay.disabled = true;
  const urlCfg = parseUrlParams(window.location.search);
  setIosPlaybackSession();
  ensureKeepaliveAudio();
  resizeCanvas();
  window.addEventListener("resize", resizeCanvas);
  document.addEventListener("visibilitychange", () => {
    if (state.playing) {
      resumeIfSuspended();
      if (!document.hidden) updateStatsUI();
    }
  });
  const gestureRecover = () => {
    if (!state.playing || !state.synth || !state.synth.ctx) return;
    if (state.synth.ctx.state !== "running") {
      setIosPlaybackSession();
      const ka = ensureKeepaliveAudio();
      if (ka && ka.paused) ka.play().catch(() => {});
      resumeIfSuspended();
    }
  };
  document.addEventListener("pointerdown", gestureRecover, { passive: true });
  document.addEventListener("touchend", gestureRecover, { passive: true });
  buildArcStrip();
  populateKeys();
  wireControls();

  if (urlCfg.model === "hq") {
    els.loadingOverlay.textContent = "Decoding HQ 1.3 MB Transformer & 10.7 KB Sony BRR Soundfont…";
  } else if (isChq2Model(urlCfg.model)) {
    const v = CHQ2_VARIANTS[urlCfg.model];
    els.loadingOverlay.textContent = `Decoding ${v.short} (${v.sizeLbl}) Polyphonic Transformer & 10.7 KB Sony BRR Soundfont…`;
  }

  try {
    const loads = [
      loadChipAssets(".."),
      loadChipSoundfont("../spc/out/spc_brr_data.bin", "../spc/out/spc_soundfont_meta.json"),
    ];
    if (urlCfg.model === "hq") {
      loads.push(
        loadHqModel("./chiptune_hq.bin").catch((err) => {
          console.error("Failed to load HQ model from URL param:", err);
          return null;
        })
      );
    } else if (isChq2Model(urlCfg.model)) {
      loads.push(
        ensureChq2Loaded(urlCfg.model).catch((err) => {
          console.error(`Failed to load ${urlCfg.model} from URL param:`, err);
          return null;
        })
      );
    }

    const [assets, soundfont, extraModel] = await Promise.all(loads);

    state.model = assets.model;
    state.vocab = assets.vocab;
    state.seeds = assets.seeds;
    state.soundfont = soundfont;
    state.synth = new ChipSynth(soundfont);

    if (urlCfg.chq2Style) {
      state.chq2Style = urlCfg.chq2Style;
      if (els.styleGroup) setActiveSeg(els.styleGroup, "data-style", state.chq2Style);
      if (els.styleVal) els.styleVal.textContent = state.chq2Style.charAt(0).toUpperCase() + state.chq2Style.slice(1);
    }
    if (urlCfg.chq2Scale) {
      state.chq2Scale = urlCfg.chq2Scale;
      if (els.scaleGroup) setActiveSeg(els.scaleGroup, "data-scale", state.chq2Scale);
      if (els.scaleVal) els.scaleVal.textContent = state.chq2Scale.charAt(0).toUpperCase() + state.chq2Scale.slice(1);
    }

    if (urlCfg.model === "hq" && extraModel) {
      state.hqModel = extraModel;
      state.modelId = "hq";
      setActiveSeg(els.modelGroup, "data-model", "hq");
    } else if (isChq2Model(urlCfg.model) && extraModel) {
      state.modelId = urlCfg.model;
      setActiveSeg(els.modelGroup, "data-model", urlCfg.model);
    }
    updateModelBadgeUI();

    if (urlCfg.mode) {
      state.mode = urlCfg.mode;
      setActiveSeg(els.modeGroup, "data-mode", state.mode);
    }
    if (urlCfg.tempIdx !== undefined) {
      setTemp(urlCfg.tempIdx);
    }
    if (urlCfg.bank) {
      state.synthBank = urlCfg.bank;
      state.synth.setSynthBank(urlCfg.bank);
      setActiveSeg(els.bankGroup, "data-bank", urlCfg.bank);
      const meta = SYNTH_BANKS.find((b) => b.id === urlCfg.bank);
      els.bankVal.textContent = meta ? meta.label : urlCfg.bank;
    }
    if (urlCfg.echo) {
      setEcho(urlCfg.echo);
    }
    if (urlCfg.bpm !== undefined) {
      state.bpm = urlCfg.bpm;
      els.tempoSlider.value = String(urlCfg.bpm);
      els.tempoVal.textContent = `${urlCfg.bpm} BPM`;
    }
    if (urlCfg.transpose !== undefined) {
      state.transpose = urlCfg.transpose;
      state.synth.setTranspose(urlCfg.transpose);
      els.keySelect.value = String(urlCfg.transpose);
      const sign = urlCfg.transpose > 0 ? `+${urlCfg.transpose}` : `${urlCfg.transpose}`;
      els.keyVal.textContent = `${keyNameForTranspose(urlCfg.transpose)} (${sign})`;
    }
    if (urlCfg.muted) {
      for (const trk of urlCfg.muted) {
        state.synth.setMuted(trk, true);
        const btn = els.mixerList.querySelector(`[data-mute="${trk}"]`);
        if (btn) {
          btn.classList.add("is-muted");
          btn.setAttribute("aria-pressed", "true");
        }
      }
    }
    if (urlCfg.solo) {
      for (const trk of urlCfg.solo) {
        state.synth.setSolo(trk, true);
        const btn = els.mixerList.querySelector(`[data-solo="${trk}"]`);
        if (btn) {
          btn.classList.add("is-solo");
          btn.setAttribute("aria-pressed", "true");
        }
      }
    }

    populateSeeds(state.seeds);
    initSequence(urlCfg.seed ?? state.seeds[0] ?? 0x9e4e, true);
    state.ready = true;
    syncUrlParams();
    els.btnPlay.disabled = false;
    els.loadingOverlay.classList.add("is-hidden");
    state.rafId = window.requestAnimationFrame(rafLoop);
  } catch (err) {
    console.error("Failed to boot chiptune generator:", err);
    els.loadingOverlay.textContent = `Load error: ${err.message}`;
  }
}

boot();
