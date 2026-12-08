/**
 * Interactive Web App for the 1993 SNES SuperFX Persian Cat Generator (`snes-persian-gen`).
 * Loads ./ml/out/persian_snes.bin and ./rom/out/hud_font.bin with zero external dependencies.
 */

import {
  COAT_NAMES,
  parsePcfx,
  parseHudFont,
  prepareCatSession,
  composeMode3Screen,
  bgr555ToHex,
  bgr555ToRgb,
} from "./pcfx.js";
import { createExplainer } from "./explainer.js";
import { createCatCodeTour } from "./code_tour.js";

// Authentic 21.47 MHz SuperFX GSU-2 timing (~17.4 s total: ~2.0 s global + 8 x 1.925 s strips)
const SUPERFX_GLOBAL_MS = 2000;
const SUPERFX_STRIP_MS = 1925;
const SUPERFX_TOTAL_SEC = 17.4;

const state = {
  model: null,
  hudTiles: null,

  seed: 1,
  coatId: 0,
  speedMode: "turbo", // "turbo" | "superfx"
  crtOn: false,
  autoMode: true,

  // Active render session & animation handles
  renderToken: 0,
  streamTimers: [],
  hudTickTimer: null,
  autoTimer: null,

  // Live screen state
  currentCat: null,
  stripsVisible: 8,
  stateCode: 2, // 0=MAP, 1=GEN, 2=READY
  elapsedSec: SUPERFX_TOTAL_SEC,
  lastComputeMs: 0,
  swatchCounts: new Uint16Array(256),
  uniqueColors: 0,
  selectedSwatch: 4,
  userPickedSwatch: false,
};

const explainer = createExplainer({ onInteract: pauseAutoMode });
const codeTour = createCatCodeTour(document.getElementById("code-tour-root"));

const el = {
  canvas: document.getElementById("gsu-canvas"),
  viewportFrame: document.getElementById("viewport-frame"),
  loadingOverlay: document.getElementById("loading-overlay"),
  coatBar: document.getElementById("coat-bar"),

  btnSpeedTurbo: document.getElementById("btn-speed-turbo"),
  btnSpeedSuperfx: document.getElementById("btn-speed-superfx"),
  btnCrtToggle: document.getElementById("btn-crt-toggle"),

  telCoat: document.getElementById("tel-coat"),
  telSeed: document.getElementById("tel-seed"),
  telColors: document.getElementById("tel-colors"),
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

  cgramGrid: document.getElementById("cgram-grid"),
  cgramPreview: document.getElementById("cgram-preview"),
  cgramReadout: document.getElementById("cgram-readout"),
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
  composeMode3Screen(
    state.currentCat ? state.currentCat.mode3Idx : null,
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

function updatePaletteUsage() {
  state.swatchCounts.fill(0);
  let unique = 0;
  if (state.currentCat && state.stripsVisible > 0) {
    const pxCount = Math.min(4096, state.stripsVisible * 8 * 64);
    const fb = state.currentCat.mode3Idx;
    for (let i = 0; i < pxCount; i++) {
      const idx = fb[i];
      if (state.swatchCounts[idx] === 0) unique++;
      state.swatchCounts[idx]++;
    }
  }
  state.uniqueColors = unique;

  // On initial load (or if current swatch is unused), pick the most-used fur swatch if user hasn't clicked yet
  if (!state.userPickedSwatch && state.currentCat && state.stripsVisible > 0) {
    let bestIdx = 4;
    let bestCount = -1;
    for (let i = 4; i < 256; i++) {
      if (state.swatchCounts[i] > bestCount) {
        bestCount = state.swatchCounts[i];
        bestIdx = i;
      }
    }
    state.selectedSwatch = bestIdx;
  }

  if (el.cgramGrid) {
    const swatches = el.cgramGrid.children;
    for (let i = 4; i < swatches.length; i++) {
      swatches[i].classList.toggle("unused", state.swatchCounts[i] === 0);
    }
  }
}

function updateStatsUI() {
  el.telCoat.textContent = COAT_NAMES[state.coatId];
  el.telSeed.textContent = `#${String(state.seed).padStart(5, "0")}`;
  el.telColors.textContent =
    state.uniqueColors > 0 ? `${state.uniqueColors} / 252 fur` : "Streaming…";

  if (state.speedMode === "turbo") {
    el.telPace.textContent =
      state.lastComputeMs > 0 ? `${Math.round(state.lastComputeMs)} ms (Turbo)` : "Instant";
    el.telPace.className = "stat-val emerald";
  } else {
    el.telPace.textContent =
      state.stateCode === 2
        ? `${SUPERFX_TOTAL_SEC.toFixed(1)} s (GSU-2)`
        : `Strip ${state.stripsVisible}/8 · ${state.elapsedSec.toFixed(1)} s`;
    el.telPace.className = "stat-val gold";
  }
}

function syncControlsUI() {
  el.btnSpeedTurbo.classList.toggle("active", state.speedMode === "turbo");
  el.btnSpeedSuperfx.classList.toggle("active", state.speedMode === "superfx");
  el.btnCrtToggle.classList.toggle("active", state.crtOn);
  el.btnCrtToggle.setAttribute("aria-pressed", String(state.crtOn));
  el.viewportFrame.classList.toggle("crt-on", state.crtOn);
  el.padStart.classList.toggle("active", state.autoMode);
  el.padStart.setAttribute("aria-pressed", String(state.autoMode));

  const btns = el.coatBar.querySelectorAll(".coat-btn");
  btns.forEach((b, i) => {
    const active = i === state.coatId;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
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

function generateCat() {
  if (!state.model) return;
  clearStreamTimers();
  const token = ++state.renderToken;

  syncControlsUI();

  const t0 = performance.now();
  const session = prepareCatSession(state.model, state.seed, state.coatId);

  if (state.speedMode === "turbo") {
    for (let s = 0; s < 8; s++) {
      session.runStrip(s);
    }
    state.lastComputeMs = performance.now() - t0;
    state.currentCat = session;
    state.stripsVisible = 8;
    state.stateCode = 2;
    state.elapsedSec = SUPERFX_TOTAL_SEC;

    updatePaletteUsage();
    redrawScreen();
    updateStatsUI();
    inspectCgramSwatch(state.selectedSwatch);
    explainer.updateCat(session);
    codeTour.updateCat(session);
    scheduleNextAutoCat();
    return;
  }

  // Authentic 1993 SuperFX (~17.4s) scanline strip-by-strip reveal!
  // Precompute all 8 strips in ~14ms so explainers stay live while screen reveals authentically
  for (let s = 0; s < 8; s++) {
    session.runStrip(s);
  }
  state.lastComputeMs = performance.now() - t0;
  state.currentCat = session;
  state.stripsVisible = 0;
  state.stateCode = 0; // MAP / global stages
  state.elapsedSec = 0.0;

  updatePaletteUsage();
  redrawScreen();
  updateStatsUI();
  explainer.updateCat(session);
  codeTour.updateCat(session);

  const startMs = performance.now();
  state.hudTickTimer = setInterval(() => {
    if (token !== state.renderToken) return;
    state.elapsedSec = Math.min(SUPERFX_TOTAL_SEC, (performance.now() - startMs) / 1000);
    redrawScreen();
    updateStatsUI();
  }, 100);

  // Transition MAP -> GEN after global stage duration
  state.streamTimers.push(
    setTimeout(() => {
      if (token !== state.renderToken) return;
      state.stateCode = 1;
      redrawScreen();
      updateStatsUI();
    }, SUPERFX_GLOBAL_MS)
  );

  // Reveal each of the 8 horizontal strips on real SuperFX cadence
  for (let s = 0; s < 8; s++) {
    const stripTime = SUPERFX_GLOBAL_MS + (s + 1) * SUPERFX_STRIP_MS;
    state.streamTimers.push(
      setTimeout(() => {
        if (token !== state.renderToken) return;
        state.stripsVisible = s + 1;
        if (s === 7) {
          state.stateCode = 2;
          state.elapsedSec = SUPERFX_TOTAL_SEC;
          if (state.hudTickTimer) {
            clearInterval(state.hudTickTimer);
            state.hudTickTimer = null;
          }
          scheduleNextAutoCat();
        }
        updatePaletteUsage();
        redrawScreen();
        updateStatsUI();
        inspectCgramSwatch(state.selectedSwatch);
      }, stripTime)
    );
  }
}

// ---- Coat Pills & 256-Color Mode 3 Palette Inspector ----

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

function inspectCgramSwatch(idx) {
  if (!state.model) return;
  state.selectedSwatch = idx;
  const bgr = state.model.cgramPal[idx];
  const hex = bgr555ToHex(bgr);
  const [r8, g8, b8] = bgr555ToRgb(bgr);

  el.cgramPreview.style.background = hex;

  let role = "Fur palette";
  if (idx === 0) role = "HUD backdrop";
  else if (idx === 1) role = "HUD white";
  else if (idx === 2) role = "HUD gold";
  else if (idx === 3) role = "HUD border";

  const count = state.swatchCounts[idx] || 0;
  const usage =
    idx < 4 ? role : count > 0 ? `${count} px in active cat` : "unused in this cat";

  el.cgramReadout.innerHTML = `
    <span><strong>#${idx}</strong></span>
    <span class="gold">0x${bgr.toString(16).toUpperCase().padStart(4, "0")}</span>
    <span>${hex.toUpperCase()} (${r8},${g8},${b8})</span>
    <span>${usage}</span>
  `;

  const prev = el.cgramGrid.querySelector(".cgram-swatch.selected");
  if (prev) prev.classList.remove("selected");
  const cur = el.cgramGrid.children[idx];
  if (cur) cur.classList.add("selected");
}

function buildCgramPalette() {
  if (!state.model) return;
  el.cgramGrid.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (let i = 0; i < 256; i++) {
    const sw = document.createElement("button");
    sw.type = "button";
    sw.className = "cgram-swatch" + (i < 4 ? " reserved" : "");
    sw.style.background = bgr555ToHex(state.model.cgramPal[i]);
    sw.setAttribute("aria-label", `Palette color ${i}`);
    sw.addEventListener("mouseenter", () => {
      state.userPickedSwatch = true;
      inspectCgramSwatch(i);
    });
    sw.addEventListener("focus", () => {
      state.userPickedSwatch = true;
      inspectCgramSwatch(i);
    });
    sw.addEventListener("click", () => {
      pauseAutoMode();
      state.userPickedSwatch = true;
      inspectCgramSwatch(i);
    });
    frag.appendChild(sw);
  }
  el.cgramGrid.appendChild(frag);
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
  if (state.autoMode && state.stateCode === 2) {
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

  el.btnSpeedTurbo.addEventListener("click", () => {
    if (state.speedMode === "turbo") return;
    state.speedMode = "turbo";
    generateCat();
  });

  el.btnSpeedSuperfx.addEventListener("click", () => {
    if (state.speedMode === "superfx") return;
    state.speedMode = "superfx";
    generateCat();
  });

  el.btnCrtToggle.addEventListener("click", () => {
    state.crtOn = !state.crtOn;
    syncControlsUI();
  });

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
    if (!document.hidden && state.autoMode && state.stateCode === 2 && !state.autoTimer) {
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
      fetch("./ml/out/persian_snes.bin"),
      fetch("./rom/out/hud_font.bin"),
    ]);

    if (!binResp.ok) throw new Error(`Failed to load persian_snes.bin (${binResp.status})`);

    const [binBuf, fontBuf] = await Promise.all([
      binResp.arrayBuffer(),
      fontResp.ok ? fontResp.arrayBuffer() : Promise.resolve(null),
    ]);

    state.model = parsePcfx(binBuf);
    if (fontBuf) {
      state.hudTiles = parseHudFont(fontBuf);
    }

    buildCgramPalette();
    explainer.init(state.model);
    codeTour.init(state.model);
    el.loadingOverlay.classList.add("hidden");

    generateCat();
  } catch (err) {
    console.error(err);
    el.loadingOverlay.textContent = "Could not load persian_snes.bin";
  }
}

boot();
