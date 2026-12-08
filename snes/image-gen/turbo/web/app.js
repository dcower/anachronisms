/**
 * Interactive Web App for SNES SuperFX Turbo Persian Cats (`snes-persian-fast`).
 * Loads ./ml/out/persian_fast_snes.bin and ./rom/out/hud_font.bin directly in browser.
 */

import {
  COAT_NAMES,
  parseFastGan,
  parseHudFont,
  prepareTurboCatSession,
  inferFastStriped,
  composeTurboMode3Screen,
} from "./fastgan.js";
import { createTurboExplainer } from "./explainer.js";
import { createFastCodeTour } from "./code_tour.js";

// Verified bsnes hardware timings (Frame 77 = 1.28s preview, Frame 315 = 5.24s final)
const HW_PREVIEW_MS = 1280;
const HW_TOTAL_MS = 5240;
const HW_SLICE_MS = (HW_TOTAL_MS - HW_PREVIEW_MS) / 16; // ~247.5ms/slice

// Brisk Live Sweep demo pace so visitors immediately see 16x16 preview -> 16-slice sharpen
const SWEEP_MAP_MS = 220;
const SWEEP_PREVIEW_HOLD_MS = 380;
const SWEEP_SLICE_MS = 75;

const CURATED_GALLERY = [
  { seed: 88, coatId: 0, label: "Any" },
  { seed: 2026, coatId: 1, label: "White" },
  { seed: 314, coatId: 2, label: "Ginger" },
  { seed: 7, coatId: 3, label: "Silver" },
  { seed: 256, coatId: 4, label: "Black" },
  { seed: 64, coatId: 5, label: "Calico" },
];

const state = {
  model: null,
  hudTiles: null,

  seed: 88, // Matches boot seed in rom/src/main.asm
  coatId: 0,
  paceMode: "sweep", // "sweep" | "instant" | "hw"
  crtOn: false,
  autoMode: true,

  // Active render session & animation handles
  renderToken: 0,
  streamTimers: [],
  hudTickTimer: null,
  autoTimer: null,

  // Live screen state
  currentCat: null,
  stripsVisible: 16,
  stateCode: 3, // 0=MAP, 1=PRV16, 2=SHARP, 3=READY
  elapsedSec: 5.24,
  lastComputeMs: 0,

  // Progressive Reveal Inspector state
  inspectMode: "split", // "split" | "slices"
  splitPct: 50,
  inspectSlice: 8, // 0..16
};

const explainer = createTurboExplainer();
const codeTour = createFastCodeTour(document.getElementById("code-tour-root"));

const el = {
  canvas: document.getElementById("gsu-canvas"),
  viewportFrame: document.getElementById("viewport-frame"),
  loadingOverlay: document.getElementById("loading-overlay"),
  coatBar: document.getElementById("coat-bar"),

  btnPaceSweep: document.getElementById("btn-pace-sweep"),
  btnPaceInstant: document.getElementById("btn-pace-instant"),
  btnPaceHw: document.getElementById("btn-pace-hw"),
  btnCrtToggle: document.getElementById("btn-crt-toggle"),

  revealStage: document.getElementById("reveal-stage"),
  revealCanvas: document.getElementById("reveal-canvas"),
  revealHandle: document.getElementById("reveal-handle"),
  revealRange: document.getElementById("reveal-range"),
  revealSliderLabel: document.getElementById("reveal-slider-label"),
  revealSliderVal: document.getElementById("reveal-slider-val"),
  revealReadout: document.getElementById("reveal-readout"),
  btnInspectSplit: document.getElementById("btn-inspect-split"),
  btnInspectSlices: document.getElementById("btn-inspect-slices"),
  btnReplaySweep: document.getElementById("btn-replay-sweep"),

  galleryStrip: document.getElementById("gallery-strip"),
  gallerySeedBadge: document.getElementById("gallery-seed-badge"),
  btnSeedPrev: document.getElementById("btn-seed-prev"),
  btnSeedNext: document.getElementById("btn-seed-next"),

  telCoat: document.getElementById("tel-coat"),
  telSeed: document.getElementById("tel-seed"),
  telHw: document.getElementById("tel-hw"),
  telPace: document.getElementById("tel-pace"),

  padL: document.getElementById("pad-l"),
  padR: document.getElementById("pad-r"),
  padUp: document.getElementById("pad-up"),
  padDown: document.getElementById("pad-down"),
  padLeft: document.getElementById("pad-left"),
  padRight: document.getElementById("pad-right"),
  padSelect: document.getElementById("pad-select"),
  padStart: document.getElementById("pad-start"),
  padA: document.getElementById("pad-a"),
};

const ctx = el.canvas.getContext("2d", { alpha: false });
const img256 = ctx.createImageData(256, 224);
const rgba256 = new Uint32Array(img256.data.buffer);

function clearStreamTimers() {
  for (const id of state.streamTimers) clearTimeout(id);
  state.streamTimers = [];
  if (state.hudTickTimer) {
    clearInterval(state.hudTickTimer);
    state.hudTickTimer = null;
  }
  if (state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = null;
  }
}

function redrawScreen() {
  if (!state.model) return;
  composeTurboMode3Screen(
    state.currentCat,
    state.model,
    {
      seed: state.seed,
      coatId: state.coatId,
      stripsVisible: state.stripsVisible,
      stateCode: state.stateCode,
      elapsedSec: state.elapsedSec,
      autoMode: state.autoMode,
    },
    state.hudTiles,
    rgba256
  );
  ctx.putImageData(img256, 0, 0);
}

// ---- Interactive Progressive Reveal Inspector (16x16 Preview vs 64x64 Final) ----

function renderRevealInspector() {
  if (!state.currentCat || !state.model || !el.revealCanvas) return;
  const c = el.revealCanvas;
  const rctx = c.getContext("2d", { alpha: false });
  const w = c.width; // 256
  const h = c.height; // 256
  const pal = state.model.paletteRgba;

  // Render 16x16 preview offscreen
  const offPrev = document.createElement("canvas");
  offPrev.width = 16;
  offPrev.height = 16;
  const pCtx = offPrev.getContext("2d");
  const pImg = pCtx.createImageData(16, 16);
  const pU32 = new Uint32Array(pImg.data.buffer);
  for (let i = 0; i < 256; i++) pU32[i] = pal[state.currentCat.prev16Idx[i]];
  pCtx.putImageData(pImg, 0, 0);

  // Render 64x64 final offscreen
  const offFinal = document.createElement("canvas");
  offFinal.width = 64;
  offFinal.height = 64;
  const fCtx = offFinal.getContext("2d");
  const fImg = fCtx.createImageData(64, 64);
  const fU32 = new Uint32Array(fImg.data.buffer);
  for (let i = 0; i < 4096; i++) fU32[i] = pal[state.currentCat.mode3Idx[i]];
  fCtx.putImageData(fImg, 0, 0);

  rctx.imageSmoothingEnabled = false;

  if (state.inspectMode === "split") {
    el.revealStage.classList.remove("slice-mode");
    const splitX = Math.round((state.splitPct / 100) * w);

    // Left: 16x16 preview (8x8 blocks)
    rctx.drawImage(offPrev, 0, 0, w, h);

    // Right: 64x64 sharpened portrait clipped from splitX..w
    rctx.save();
    rctx.beginPath();
    rctx.rect(splitX, 0, w - splitX, h);
    rctx.clip();
    rctx.drawImage(offFinal, 0, 0, w, h);
    rctx.restore();

    el.revealHandle.hidden = false;
    el.revealHandle.style.left = `${state.splitPct}%`;
    el.revealSliderLabel.textContent = "Curtain Position";
    el.revealSliderVal.textContent = `${state.splitPct}%`;
    el.revealReadout.innerHTML =
      `Left: <strong>16×16 preview</strong> ready at <strong>1.28s</strong> (0.82M MACs). ` +
      `Right: <strong>64×64 Mode 3</strong> sharpened via 2×2 Pixel-Shuffle by <strong>5.24s</strong>.`;
  } else {
    el.revealStage.classList.add("slice-mode");
    el.revealHandle.hidden = true;
    const s = state.inspectSlice; // 0..16
    const cutY = Math.round((s / 16) * h);

    // Base: 16x16 preview
    rctx.drawImage(offPrev, 0, 0, w, h);

    // Top 0..cutY: sharpened slices
    if (cutY > 0) {
      rctx.save();
      rctx.beginPath();
      rctx.rect(0, 0, w, cutY);
      rctx.clip();
      rctx.drawImage(offFinal, 0, 0, w, h);
      rctx.restore();
    }

    // Glowing horizontal scanline cursor
    if (s > 0 && s < 16) {
      rctx.fillStyle = "#38bdf8";
      rctx.fillRect(0, cutY - 1, w, 2);
    }

    const hwSec = (1.28 + (s / 16) * (5.24 - 1.28)).toFixed(2);
    el.revealSliderLabel.textContent = "Sharpening Slice";
    el.revealSliderVal.textContent = s === 0 ? "Preview (0/16)" : s === 16 ? "Final (16/16)" : `Slice ${s}/16`;
    el.revealReadout.innerHTML =
      s === 0
        ? `<strong>1.28s on hardware</strong> — 16×16 coarse preview popped into Mode 3 VRAM as 8×8 blocks.`
        : s === 16
          ? `<strong>5.24s on hardware</strong> — all 16 horizontal 4×64 slices finished sharpening.`
          : `<strong>~${hwSec}s on hardware</strong> — rows <strong>0–${s * 4 - 1}</strong> sharpened crisp while rows <strong>${s * 4}–63</strong> hold the 16×16 preview.`;
  }
}

function updateStatsUI() {
  el.telCoat.textContent = COAT_NAMES[state.coatId];
  const seedStr = `#${String(state.seed).padStart(5, "0")}`;
  el.telSeed.textContent = seedStr;
  if (el.gallerySeedBadge) el.gallerySeedBadge.textContent = seedStr;

  if (state.stateCode === 0) {
    el.telHw.textContent = "Global 4→16…";
    el.telHw.className = "stat-val";
  } else if (state.stateCode === 1) {
    el.telHw.textContent = "1.28s · 16×16 Preview";
    el.telHw.className = "stat-val cyan";
  } else if (state.stateCode === 2) {
    el.telHw.textContent = `Slice ${state.stripsVisible}/16 · ${state.elapsedSec.toFixed(1)}s`;
    el.telHw.className = "stat-val gold";
  } else {
    el.telHw.textContent = "1.28s → 5.24s (GSU-2)";
    el.telHw.className = "stat-val gold";
  }

  el.telPace.textContent =
    state.lastComputeMs > 0 ? `${state.lastComputeMs.toFixed(1)} ms (JS INT8)` : "—";
}

function syncControlsUI() {
  el.btnPaceSweep.classList.toggle("active", state.paceMode === "sweep");
  el.btnPaceInstant.classList.toggle("active", state.paceMode === "instant");
  el.btnPaceHw.classList.toggle("active", state.paceMode === "hw");
  el.btnCrtToggle.classList.toggle("active", state.crtOn);
  el.btnCrtToggle.setAttribute("aria-pressed", String(state.crtOn));
  el.viewportFrame.classList.toggle("crt-on", state.crtOn);
  el.padStart.classList.toggle("active", state.autoMode);
  el.padStart.setAttribute("aria-pressed", String(state.autoMode));

  el.btnInspectSplit.classList.toggle("active", state.inspectMode === "split");
  el.btnInspectSlices.classList.toggle("active", state.inspectMode === "slices");

  const btns = el.coatBar.querySelectorAll(".coat-btn");
  btns.forEach((b, i) => {
    const active = i === state.coatId;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });

  if (el.galleryStrip) {
    const items = el.galleryStrip.querySelectorAll(".gal-item");
    items.forEach((item, idx) => {
      const g = CURATED_GALLERY[idx];
      item.classList.toggle("active", g && g.seed === state.seed && g.coatId === state.coatId);
    });
  }
}

function pauseAutoMode() {
  if (state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = null;
  }
  if (!state.autoMode) return;
  state.autoMode = false;
  syncControlsUI();
  redrawScreen();
}

function scheduleNextAutoCat() {
  if (state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = null;
  }
  if (!state.autoMode || document.hidden) return;
  const delayMs = 2000;
  state.autoTimer = setTimeout(() => {
    state.autoTimer = null;
    if (!state.autoMode || document.hidden) return;
    state.seed = (state.seed + 1) & 0xffff;
    generateCat();
  }, delayMs);
}

function generateCat(forcePace = null) {
  if (!state.model) return;
  clearStreamTimers();
  const token = ++state.renderToken;
  const pace = forcePace || state.paceMode;

  syncControlsUI();

  // Compute full session in ~4ms so inspector & explainers update immediately
  const t0 = performance.now();
  const session = prepareTurboCatSession(state.model, state.seed, state.coatId);
  for (let s = 0; s < 16; s++) {
    session.runStrip(s);
  }
  state.lastComputeMs = performance.now() - t0;
  state.currentCat = session;

  renderRevealInspector();
  explainer.updateCat(session);
  codeTour.updateCat(session);

  if (pace === "instant") {
    state.stripsVisible = 16;
    state.stateCode = 3;
    state.elapsedSec = 5.24;
    redrawScreen();
    updateStatsUI();
    scheduleNextAutoCat();
    return;
  }

  const isHw = pace === "hw";
  const previewDelayMs = isHw ? HW_PREVIEW_MS : SWEEP_MAP_MS;
  const holdAfterPrevMs = isHw ? 180 : SWEEP_PREVIEW_HOLD_MS;
  const sliceMs = isHw ? HW_SLICE_MS : SWEEP_SLICE_MS;
  const totalAnimMs = previewDelayMs + holdAfterPrevMs + 16 * sliceMs;

  state.stripsVisible = 0;
  state.stateCode = 0; // MAP
  state.elapsedSec = 0.0;
  redrawScreen();
  updateStatsUI();

  const startMs = performance.now();
  state.hudTickTimer = setInterval(() => {
    if (token !== state.renderToken) return;
    const elapsedReal = performance.now() - startMs;
    if (isHw) {
      state.elapsedSec = Math.min(5.24, elapsedReal / 1000);
    } else {
      // Scale live sweep clock cleanly to real 5.24s hardware timeline
      state.elapsedSec = Math.min(5.24, (elapsedReal / totalAnimMs) * 5.24);
    }
    redrawScreen();
    updateStatsUI();
  }, 60);

  // Snap in 16x16 coarse preview!
  state.streamTimers.push(
    setTimeout(() => {
      if (token !== state.renderToken) return;
      state.stateCode = 1; // PRV16
      state.stripsVisible = 0;
      if (isHw) state.elapsedSec = 1.28;
      redrawScreen();
      updateStatsUI();
    }, previewDelayMs)
  );

  // Sweep 16 horizontal 4x64 sharpening slices top-to-bottom over the preview!
  for (let s = 0; s < 16; s++) {
    const tSlice = previewDelayMs + holdAfterPrevMs + (s + 1) * sliceMs;
    state.streamTimers.push(
      setTimeout(() => {
        if (token !== state.renderToken) return;
        state.stripsVisible = s + 1;
        state.stateCode = s === 15 ? 3 : 2;
        if (s === 15) {
          state.elapsedSec = 5.24;
          if (state.hudTickTimer) {
            clearInterval(state.hudTickTimer);
            state.hudTickTimer = null;
          }
          scheduleNextAutoCat();
        }
        redrawScreen();
        updateStatsUI();
      }, tSlice)
    );
  }
}

// ---- Build Coat Bar & Curated Gallery ----

function buildCoatBar() {
  el.coatBar.innerHTML = "";
  COAT_NAMES.forEach((name, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.role = "tab";
    btn.className = "coat-btn" + (idx === state.coatId ? " active" : "");
    btn.setAttribute("aria-selected", String(idx === state.coatId));
    btn.textContent = name;
    btn.addEventListener("click", () => {
      state.coatId = idx;
      generateCat();
    });
    el.coatBar.appendChild(btn);
  });
}

function buildCuratedGallery() {
  if (!el.galleryStrip || !state.model) return;
  el.galleryStrip.innerHTML = "";
  const pal = state.model.paletteRgba;

  CURATED_GALLERY.forEach((item) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "gal-item";
    btn.title = `${item.label} Persian · Seed #${item.seed}`;

    const cvs = document.createElement("canvas");
    cvs.width = 64;
    cvs.height = 64;
    const gctx = cvs.getContext("2d", { alpha: false });
    const img = gctx.createImageData(64, 64);
    const u32 = new Uint32Array(img.data.buffer);
    const res = inferFastStriped(state.model, item.seed, item.coatId);
    for (let i = 0; i < 4096; i++) u32[i] = pal[res.mode3Idx[i]];
    gctx.putImageData(img, 0, 0);

    const lbl = document.createElement("span");
    lbl.className = "gal-lbl";
    lbl.textContent = item.label;

    btn.appendChild(cvs);
    btn.appendChild(lbl);
    btn.addEventListener("click", () => {
      pauseAutoMode();
      state.seed = item.seed;
      state.coatId = item.coatId;
      generateCat();
    });
    el.galleryStrip.appendChild(btn);
  });
}

// ---- Actions & Input Wiring ----

function generateRandomCat() {
  let next = (Math.floor(Math.random() * 65535) + 1) & 0xffff;
  if (next === state.seed) next = (next + 17) & 0xffff;
  state.seed = next;
  generateCat();
}

function stepSeed(delta) {
  pauseAutoMode();
  state.seed = (state.seed + delta + 65536) & 0xffff;
  generateCat();
}

function cycleCoat(delta) {
  state.coatId = (state.coatId + delta + COAT_NAMES.length) % COAT_NAMES.length;
  generateCat();
}

function toggleAutoMode() {
  state.autoMode = !state.autoMode;
  syncControlsUI();
  redrawScreen();
  if (state.autoMode && state.stateCode === 3) {
    scheduleNextAutoCat();
  } else if (!state.autoMode && state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = null;
  }
}

function flashPadButton(btn) {
  if (!btn) return;
  btn.classList.add("pressed");
  setTimeout(() => btn.classList.remove("pressed"), 140);
}

function setInspectMode(mode) {
  state.inspectMode = mode;
  if (mode === "split") {
    el.revealRange.min = "0";
    el.revealRange.max = "100";
    el.revealRange.value = String(state.splitPct);
  } else {
    el.revealRange.min = "0";
    el.revealRange.max = "16";
    el.revealRange.value = String(state.inspectSlice);
  }
  syncControlsUI();
  renderRevealInspector();
}

function wireControls() {
  el.padA.addEventListener("click", () => {
    flashPadButton(el.padA);
    generateRandomCat();
  });
  el.padL.addEventListener("click", () => {
    flashPadButton(el.padL);
    cycleCoat(-1);
  });
  el.padR.addEventListener("click", () => {
    flashPadButton(el.padR);
    cycleCoat(1);
  });
  el.padSelect.addEventListener("click", () => {
    flashPadButton(el.padSelect);
    cycleCoat(1);
  });
  el.padStart.addEventListener("click", () => {
    flashPadButton(el.padStart);
    toggleAutoMode();
  });
  el.padLeft.addEventListener("click", () => {
    flashPadButton(el.padLeft);
    stepSeed(-1);
  });
  el.padRight.addEventListener("click", () => {
    flashPadButton(el.padRight);
    stepSeed(1);
  });
  el.padUp.addEventListener("click", () => {
    flashPadButton(el.padUp);
    stepSeed(16);
  });
  el.padDown.addEventListener("click", () => {
    flashPadButton(el.padDown);
    stepSeed(-16);
  });

  el.btnSeedPrev?.addEventListener("click", () => stepSeed(-1));
  el.btnSeedNext?.addEventListener("click", () => stepSeed(1));

  el.btnPaceSweep.addEventListener("click", () => {
    state.paceMode = "sweep";
    generateCat();
  });
  el.btnPaceInstant.addEventListener("click", () => {
    state.paceMode = "instant";
    generateCat();
  });
  el.btnPaceHw.addEventListener("click", () => {
    state.paceMode = "hw";
    generateCat();
  });

  el.btnCrtToggle.addEventListener("click", () => {
    state.crtOn = !state.crtOn;
    syncControlsUI();
  });

  el.btnReplaySweep?.addEventListener("click", () => {
    generateCat(state.paceMode === "instant" ? "sweep" : state.paceMode);
  });

  el.btnInspectSplit?.addEventListener("click", () => {
    pauseAutoMode();
    setInspectMode("split");
  });
  el.btnInspectSlices?.addEventListener("click", () => {
    pauseAutoMode();
    setInspectMode("slices");
  });

  el.revealRange?.addEventListener("input", () => {
    pauseAutoMode();
    const v = Number(el.revealRange.value);
    if (state.inspectMode === "split") {
      state.splitPct = v;
    } else {
      state.inspectSlice = v;
    }
    renderRevealInspector();
  });

  // Pointer drag directly on the Progressive Reveal Inspector canvas
  if (el.revealStage) {
    let dragging = false;
    const handlePointer = (e) => {
      const rect = el.revealStage.getBoundingClientRect();
      if (state.inspectMode === "split") {
        const nx = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
        state.splitPct = Math.round(nx * 100);
        el.revealRange.value = String(state.splitPct);
      } else {
        const ny = Math.max(0, Math.min(1, (e.clientY - rect.top) / rect.height));
        state.inspectSlice = Math.round(ny * 16);
        el.revealRange.value = String(state.inspectSlice);
      }
      renderRevealInspector();
    };
    el.revealStage.addEventListener("pointerdown", (e) => {
      pauseAutoMode();
      dragging = true;
      el.revealStage.setPointerCapture?.(e.pointerId);
      handlePointer(e);
    });
    el.revealStage.addEventListener("pointermove", (e) => {
      if (dragging) handlePointer(e);
    });
    el.revealStage.addEventListener("pointerup", () => {
      dragging = false;
    });
    el.revealStage.addEventListener("pointercancel", () => {
      dragging = false;
    });
  }

  window.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

    if (e.code === "Space" || e.key === "a" || e.key === "A") {
      e.preventDefault();
      flashPadButton(el.padA);
      generateRandomCat();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      flashPadButton(el.padRight);
      stepSeed(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      flashPadButton(el.padLeft);
      stepSeed(-1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      flashPadButton(el.padUp);
      stepSeed(16);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      flashPadButton(el.padDown);
      stepSeed(-16);
    } else if (e.key === "l" || e.key === "L") {
      flashPadButton(el.padL);
      cycleCoat(-1);
    } else if (e.key === "r" || e.key === "R") {
      flashPadButton(el.padR);
      cycleCoat(1);
    } else if (e.key === "g" || e.key === "G") {
      flashPadButton(el.padStart);
      toggleAutoMode();
    } else if (e.key >= "1" && e.key <= "6") {
      state.coatId = Number(e.key) - 1;
      generateCat();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.autoMode && state.stateCode === 3 && !state.autoTimer) {
      scheduleNextAutoCat();
    } else if (document.hidden && state.autoTimer) {
      clearTimeout(state.autoTimer);
      state.autoTimer = null;
    }
  });
}

function setupArchTabs() {
  const tabs = Array.from(document.querySelectorAll("[data-arch-tab]"));
  const panelVisual = document.getElementById("arch-panel-visual");
  const panelAsm = document.getElementById("arch-panel-assembly");
  if (!tabs.length || !panelVisual || !panelAsm) return;

  const activate = (which) => {
    const isAsm = which === "assembly";
    tabs.forEach((btn) => {
      const on = btn.dataset.archTab === which;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", String(on));
    });
    panelVisual.hidden = isAsm;
    panelVisual.classList.toggle("is-active", !isAsm);
    panelAsm.hidden = !isAsm;
    panelAsm.classList.toggle("is-active", isAsm);
    codeTour.setVisible(isAsm);
  };

  tabs.forEach((btn) => {
    btn.addEventListener("click", () => activate(btn.dataset.archTab));
  });
}

// ---- Boot ----

async function boot() {
  buildCoatBar();
  wireControls();
  setupArchTabs();
  syncControlsUI();

  try {
    const [binResp, fontResp] = await Promise.all([
      fetch("./ml/out/persian_fast_snes.bin"),
      fetch("./rom/out/hud_font.bin"),
    ]);

    if (!binResp.ok) throw new Error(`Failed to load persian_fast_snes.bin (${binResp.status})`);

    const [binBuf, fontBuf] = await Promise.all([
      binResp.arrayBuffer(),
      fontResp.ok ? fontResp.arrayBuffer() : Promise.resolve(null),
    ]);

    state.model = parseFastGan(binBuf);
    if (fontBuf) {
      state.hudTiles = parseHudFont(fontBuf);
    }

    buildCuratedGallery();
    explainer.init(state.model);
    codeTour.init(state.model);
    el.loadingOverlay.classList.add("hidden");

    generateCat();
  } catch (err) {
    console.error(err);
    el.loadingOverlay.textContent = "Could not load persian_fast_snes.bin";
  }
}

boot();
