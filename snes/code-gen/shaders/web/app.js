/**
 * Interactive Web App for SNES SuperFX AI Demoscene Coder
 *
 * Loads ./ml/out/demo_llm.bin (60,448 B) and ./rom/out/hud_font.bin (6,656 B),
 * streams tokens live from the bit-exact 1.58-bit MinGRU at authentic 21.47 MHz
 * pace (or Instant), then executes the freshly written bytecode live in Mode 3.
 */

import {
  VM_W,
  VM_H,
  VM_PIXELS,
  VIBE_NAMES,
  VIBE_META,
  parseDsfxBin,
  parseHudFont,
  createShaderGenerator,
  renderVmFrame,
  blitVmRaw160,
  blitVm80,
  composeDemosceneScreen,
  analyzeProgram,
  bgr555ToHex,
} from "./dsfx.js";
import { createVisualExplainer } from "./explainer.js";
import { createDemosceneCodeTour } from "./code_tour.js";

// Authentic 21.47 MHz SuperFX LLM token timing (~116 ms/token ≈ 2.2s for 19 ops)
const TOKEN_PACE_MS = 116;

const state = {
  model: null,
  hudTiles: null,

  vibeId: 0,
  seed: VIBE_META[0].defaultSeed,
  time: 0,
  paused: false,

  pace: "21mhz",     // "21mhz" | "instant"
  hudMode: true,     // true = 256x224 Mode 3 HUD | false = 160x128 raw shader
  showAsm: true,     // X toggles live ASM listing on BG2 HUD
  crtOn: false,

  // Active shader & generator state
  generator: null,
  generating: false,
  prog: [],
  stepDetails: [],
  analysis: null,
  llmSec: 2.21,

  // Bytecode Expression Inspector
  hoverIdx: -1,
  pinnedIdx: -1,

  // Palette swatch selection
  selectedSwatch: 48,
};

const el = {
  vibeBar: document.getElementById("vibe-bar"),
  canvas: document.getElementById("gsu-canvas"),
  viewportFrame: document.getElementById("viewport-frame"),
  loadingOverlay: document.getElementById("loading-overlay"),

  btnPace21: document.getElementById("btn-pace-21mhz"),
  btnPaceInst: document.getElementById("btn-pace-instant"),
  btnViewHud: document.getElementById("btn-view-hud"),
  btnViewRaw: document.getElementById("btn-view-raw"),
  btnCrtToggle: document.getElementById("btn-crt-toggle"),

  padL: document.getElementById("pad-l"),
  padR: document.getElementById("pad-r"),
  padUp: document.getElementById("pad-up"),
  padDown: document.getElementById("pad-down"),
  padLeft: document.getElementById("pad-left"),
  padRight: document.getElementById("pad-right"),
  padSelect: document.getElementById("pad-select"),
  padStart: document.getElementById("pad-start"),
  padX: document.getElementById("pad-x"),
  padY: document.getElementById("pad-y"),
  padA: document.getElementById("pad-a"),
  padB: document.getElementById("pad-b"),

  telVibe: document.getElementById("tel-vibe"),
  telProg: document.getElementById("tel-prog"),
  telState: document.getElementById("tel-state"),
  telSpeed: document.getElementById("tel-speed"),

  exprHint: document.getElementById("expr-hint"),
  exprOpChips: document.getElementById("expr-op-chips"),
  exprFieldCanvas: document.getElementById("expr-field-canvas"),
  exprCanvasTag: document.getElementById("expr-canvas-tag"),
  exprFormula: document.getElementById("expr-formula"),
  exprDesc: document.getElementById("expr-desc"),
  exprBadges: document.getElementById("expr-badges"),

  cgramGrid: document.getElementById("cgram-grid"),
  cgramPreview: document.getElementById("cgram-preview"),
  cgramReadout: document.getElementById("cgram-readout"),
};

const ctx = el.canvas.getContext("2d", { alpha: false });
const img256 = ctx.createImageData(256, 224);
const rgba256 = new Uint32Array(img256.data.buffer);
const img160 = ctx.createImageData(160, 128);
const rgba160 = new Uint32Array(img160.data.buffer);
const fbMain = new Uint8Array(VM_PIXELS);

const exprCtx = el.exprFieldCanvas.getContext("2d", { alpha: false });
const exprImg80 = exprCtx.createImageData(VM_W, VM_H);
const exprRgba80 = new Uint32Array(exprImg80.data.buffer);
const fbExpr = new Uint8Array(VM_PIXELS);

const explainer = createVisualExplainer({
  onSelectVibe: (vibeId) => selectVibe(vibeId),
});
const codeTour = createDemosceneCodeTour(document.getElementById("code-tour-root"));

/* ---- Vibe Bar & Mode 3 Palette ---- */
function buildVibeBar() {
  if (!state.model) return;
  el.vibeBar.innerHTML = "";
  VIBE_META.forEach((vm, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.role = "tab";
    btn.className = "vibe-btn" + (idx === state.vibeId ? " active" : "");
    btn.setAttribute("aria-selected", String(idx === state.vibeId));

    const pal = state.model.palettesHex[idx];
    const grad = `linear-gradient(90deg, ${pal[36]}, ${pal[104]}, ${pal[168]}, ${pal[224]})`;
    btn.innerHTML = `
      <span class="vibe-swatch" style="background:${grad}"></span>
      <span class="vibe-name">${vm.label}</span>
    `;
    btn.addEventListener("click", () => selectVibe(idx));
    el.vibeBar.appendChild(btn);
  });
}

function syncVibeBar() {
  const btns = el.vibeBar.querySelectorAll(".vibe-btn");
  btns.forEach((b, i) => {
    const active = i === state.vibeId;
    b.classList.toggle("active", active);
    b.setAttribute("aria-selected", String(active));
  });
}

function buildCgramPalette() {
  if (!state.model) return;
  const pal555 = state.model.palettes555[state.vibeId];
  el.cgramGrid.innerHTML = "";
  const frag = document.createDocumentFragment();
  for (let i = 0; i < 256; i++) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "cgram-swatch" + (i === state.selectedSwatch ? " selected" : "");
    btn.style.background = bgr555ToHex(pal555[i]);
    btn.setAttribute("aria-label", `Color ${i}`);
    btn.addEventListener("mouseenter", () => inspectSwatch(i));
    btn.addEventListener("click", () => inspectSwatch(i));
    frag.appendChild(btn);
  }
  el.cgramGrid.appendChild(frag);
  inspectSwatch(state.selectedSwatch);
}

function inspectSwatch(idx) {
  if (!state.model) return;
  state.selectedSwatch = idx;
  const bgr = state.model.palettes555[state.vibeId][idx];
  const hex = state.model.palettesHex[state.vibeId][idx];
  const r5 = bgr & 31;
  const g5 = (bgr >> 5) & 31;
  const b5 = (bgr >> 10) & 31;
  const role = idx === 0 ? "Backdrop" : idx <= 3 ? "HUD" : "Shader";

  el.cgramPreview.style.background = hex;
  el.cgramReadout.innerHTML = `
    <strong>#${idx}</strong>
    <span class="gold">${hex}</span>
    <span>BGR555 (${r5},${g5},${b5})</span>
    <span>${role}</span>
  `;

  const swatches = el.cgramGrid.querySelectorAll(".cgram-swatch");
  swatches.forEach((s, i) => s.classList.toggle("selected", i === idx));
}

/* ---- Interactive Bytecode Expression Inspector ---- */
function inspectedIndex() {
  const len = state.analysis ? state.analysis.items.length : 0;
  if (len === 0) return -1;
  if (state.hoverIdx >= 0 && state.hoverIdx < len) return state.hoverIdx;
  if (state.pinnedIdx >= 0 && state.pinnedIdx < len) return state.pinnedIdx;
  return len - 1;
}

function buildExprChips(streamingLatest = false) {
  if (!state.analysis) return;
  el.exprOpChips.innerHTML = "";
  const frag = document.createDocumentFragment();
  const len = state.analysis.items.length;

  state.analysis.items.forEach((it, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = `op-chip cat-${it.category}`;
    if (streamingLatest && idx === len - 1) btn.classList.add("is-streaming");
    btn.textContent = it.name;
    btn.title = `#${idx + 1} ${it.name}: ${it.expr}`;
    btn.addEventListener("mouseenter", () => {
      state.hoverIdx = idx;
      syncExprInspector();
    });
    btn.addEventListener("mouseleave", () => {
      state.hoverIdx = -1;
      syncExprInspector();
    });
    btn.addEventListener("click", () => {
      state.pinnedIdx = state.pinnedIdx === idx ? -1 : idx;
      syncExprInspector();
      explainer.selectStep(idx);
    });
    frag.appendChild(btn);
  });

  el.exprOpChips.appendChild(frag);
  syncExprInspector();
}

function syncExprInspector() {
  if (!state.model || !state.analysis || state.analysis.items.length === 0) return;
  const idx = inspectedIndex();
  if (idx < 0) return;

  const item = state.analysis.items[idx];
  const chips = el.exprOpChips.querySelectorAll(".op-chip");
  chips.forEach((chip, i) => {
    chip.classList.toggle("is-selected", i === idx);
    chip.classList.toggle("in-span", i >= item.spanStart && i <= item.spanEnd);
  });

  const isPinned = state.pinnedIdx >= 0 && state.hoverIdx < 0;
  el.exprHint.textContent = isPinned
    ? `Pinned #${idx + 1} · tap to unpin`
    : state.hoverIdx >= 0
      ? `Op #${idx + 1} · ${item.name}`
      : "Hover or tap any opcode";

  el.exprCanvasTag.textContent = `OP #${idx + 1} · ${item.name}`;
  el.exprFormula.textContent = item.expr;
  el.exprDesc.textContent = item.desc;

  const primary = item.emitted[item.emitted.length - 1];
  el.exprBadges.innerHTML = `
    <span class="mini-badge gold">Stack ${item.spBefore} → ${item.spAfter} / 8</span>
    ${primary ? `<span class="mini-badge emerald">${primary.handler} · ${primary.note}</span>` : ""}
  `;

  renderExprField();
}

function renderExprField() {
  if (!state.model || state.prog.length === 0) return;
  const idx = inspectedIndex();
  if (idx < 0) return;
  renderVmFrame(state.prog, state.time, state.model, fbExpr, idx);
  blitVm80(fbExpr, state.model.palettesRgba[state.vibeId], exprRgba80);
  exprCtx.putImageData(exprImg80, 0, 0);
}

/* ---- Main SNES Screen & Stats ---- */
function configureCanvasSize() {
  if (state.hudMode) {
    if (el.canvas.width !== 256 || el.canvas.height !== 224) {
      el.canvas.width = 256;
      el.canvas.height = 224;
    }
    el.viewportFrame.classList.remove("raw-mode");
  } else {
    if (el.canvas.width !== 160 || el.canvas.height !== 128) {
      el.canvas.width = 160;
      el.canvas.height = 128;
    }
    el.viewportFrame.classList.add("raw-mode");
  }
  el.btnViewHud.classList.toggle("active", state.hudMode);
  el.btnViewRaw.classList.toggle("active", !state.hudMode);
}

function syncControlsUI() {
  el.btnPace21.classList.toggle("active", state.pace === "21mhz");
  el.btnPaceInst.classList.toggle("active", state.pace === "instant");
  el.btnCrtToggle.classList.toggle("active", state.crtOn);
  el.btnCrtToggle.setAttribute("aria-pressed", String(state.crtOn));
  el.viewportFrame.classList.toggle("crt-on", state.crtOn);

  el.padX.classList.toggle("active", state.showAsm);
  el.padStart.classList.toggle("active", !state.paused);
  syncVibeBar();
}

function updateStatsUI() {
  const vibe = VIBE_NAMES[state.vibeId] || "PLASMA";
  const hwFps = VIBE_META[state.vibeId]?.hwFps ?? 7.2;
  el.telVibe.textContent = `${vibe} · #${String(state.seed).padStart(4, "0")}`;
  el.telProg.textContent = `${state.prog.length} opcode${state.prog.length === 1 ? "" : "s"}`;
  if (state.generating) {
    el.telState.textContent = "LLM Writing…";
    el.telState.className = "stat-val gold";
  } else if (state.paused) {
    el.telState.textContent = `Paused (T=${state.time})`;
    el.telState.className = "stat-val indigo";
  } else {
    el.telState.textContent = "Executing VM";
    el.telState.className = "stat-val emerald";
  }
  el.telSpeed.textContent = `~${hwFps.toFixed(1)} FPS · ${state.llmSec.toFixed(1)}s gen`;
}

function renderMainScreen() {
  if (!state.model) return;
  const palRgba = state.model.palettesRgba[state.vibeId];
  const hwFps = VIBE_META[state.vibeId]?.hwFps ?? 7.2;

  if (state.prog.length > 0) {
    renderVmFrame(state.prog, state.time, state.model, fbMain, -1);
  } else {
    fbMain.fill(0);
  }

  if (state.hudMode) {
    composeDemosceneScreen(
      state.prog.length > 0 ? fbMain : null,
      palRgba,
      {
        vibeId: state.vibeId,
        seed: state.seed,
        prog: state.prog,
        generating: state.generating,
        paused: state.paused,
        showAsm: state.showAsm,
        fps: hwFps,
        llmSec: state.llmSec,
        time: state.time,
      },
      state.hudTiles,
      rgba256
    );
    ctx.putImageData(img256, 0, 0);
  } else {
    blitVmRaw160(fbMain, palRgba, rgba160);
    ctx.putImageData(img160, 0, 0);
  }
}

/* ---- Shader Generation Lifecycle ---- */
function notifyDownstream() {
  explainer.setShader({
    vibeId: state.vibeId,
    seed: state.seed,
    prog: state.prog,
    stepDetails: state.stepDetails,
    analysis: state.analysis,
    time: state.time,
  });
  codeTour.setShader({
    vibeId: state.vibeId,
    prog: state.prog,
    analysis: state.analysis,
  });
}

function startGeneration({ forceInstant = false } = {}) {
  if (!state.model) return;
  state.hoverIdx = -1;
  state.pinnedIdx = -1;
  state.time = 0;

  const gen = createShaderGenerator(state.model, state.vibeId, state.seed);
  state.generator = gen;
  state.prog = [];
  state.stepDetails = [];
  state.llmSec = 0;

  if (forceInstant || state.pace === "instant") {
    gen.finishAll();
    state.prog = gen.prog.slice();
    state.stepDetails = gen.stepDetails.slice();
    state.generating = false;
    state.llmSec = (state.prog.length * TOKEN_PACE_MS) / 1000;
    state.analysis = analyzeProgram(state.prog);
    buildExprChips(false);
    updateStatsUI();
    renderMainScreen();
    notifyDownstream();
  } else {
    state.generating = true;
    // Emit first token immediately so screen responds on frame 0
    stepOneStreamToken();
  }
}

function stepOneStreamToken() {
  if (!state.generator || !state.generating) return;
  const detail = state.generator.nextToken();
  if (!detail) {
    state.generating = false;
    return;
  }
  state.prog = state.generator.prog.slice();
  state.stepDetails = state.generator.stepDetails.slice();
  state.llmSec = (state.prog.length * TOKEN_PACE_MS) / 1000;
  state.analysis = analyzeProgram(state.prog);

  if (state.generator.done) {
    state.generating = false;
    notifyDownstream();
  }
  buildExprChips(true);
  updateStatsUI();
  renderMainScreen();
}

/* ---- Actions (SNES Pad & Keyboard) ---- */
function selectVibe(vibeId, keepSeed = false) {
  state.vibeId = ((vibeId % 6) + 6) % 6;
  if (!keepSeed) state.seed = VIBE_META[state.vibeId].defaultSeed;
  syncControlsUI();
  buildCgramPalette();
  startGeneration();
}

function generateNewShader() {
  state.seed = (state.seed + 257) & 0xffff;
  startGeneration();
}

function stepSeed(delta) {
  state.seed = (state.seed + delta + 65536) & 0xffff;
  startGeneration();
}

function toggleAsmHud() {
  state.showAsm = !state.showAsm;
  syncControlsUI();
  renderMainScreen();
}

function togglePause() {
  state.paused = !state.paused;
  syncControlsUI();
  updateStatsUI();
  renderMainScreen();
}

function flashButton(btn) {
  if (!btn) return;
  btn.classList.add("pressed");
  setTimeout(() => btn.classList.remove("pressed"), 140);
}

/* ---- Main Animation Loop ---- */
let lastTs = 0;
let tokenAccum = 0;
let animAccum = 0;

function frameLoop(ts) {
  const dt = lastTs ? Math.min(100, ts - lastTs) : 16;
  lastTs = ts;

  if (state.model) {
    if (state.generating) {
      tokenAccum += dt;
      if (tokenAccum >= TOKEN_PACE_MS) {
        tokenAccum -= TOKEN_PACE_MS;
        stepOneStreamToken();
      }
    } else if (!state.paused && state.prog.length > 0) {
      // Smooth ~16 Hz time advancement (matches crisp demoscene cadence)
      animAccum += dt;
      if (animAccum >= 62) {
        animAccum = 0;
        state.time = (state.time + 1) & 0x7fff;
        renderMainScreen();
        renderExprField();
        explainer.setTime(state.time);
      }
    }
  }

  requestAnimationFrame(frameLoop);
}

/* ---- Event Wiring ---- */
function bindUI() {
  el.btnPace21.addEventListener("click", () => {
    state.pace = "21mhz";
    syncControlsUI();
  });
  el.btnPaceInst.addEventListener("click", () => {
    state.pace = "instant";
    syncControlsUI();
    if (state.generating) startGeneration({ forceInstant: true });
  });

  el.btnViewHud.addEventListener("click", () => {
    state.hudMode = true;
    configureCanvasSize();
    renderMainScreen();
  });
  el.btnViewRaw.addEventListener("click", () => {
    state.hudMode = false;
    configureCanvasSize();
    renderMainScreen();
  });
  el.btnCrtToggle.addEventListener("click", () => {
    state.crtOn = !state.crtOn;
    syncControlsUI();
  });

  // SNES Gamepad Buttons
  el.padA.addEventListener("click", () => { flashButton(el.padA); generateNewShader(); });
  el.padB.addEventListener("click", () => {
    flashButton(el.padB);
    state.seed = VIBE_META[state.vibeId].defaultSeed;
    startGeneration();
  });
  el.padX.addEventListener("click", () => { flashButton(el.padX); toggleAsmHud(); });
  el.padY.addEventListener("click", () => {
    flashButton(el.padY);
    state.pace = "21mhz";
    syncControlsUI();
    startGeneration();
  });
  el.padL.addEventListener("click", () => { flashButton(el.padL); selectVibe(state.vibeId - 1); });
  el.padR.addEventListener("click", () => { flashButton(el.padR); selectVibe(state.vibeId + 1); });
  el.padSelect.addEventListener("click", () => { flashButton(el.padSelect); selectVibe(state.vibeId + 1); });
  el.padStart.addEventListener("click", () => { flashButton(el.padStart); togglePause(); });
  el.padLeft.addEventListener("click", () => { flashButton(el.padLeft); stepSeed(-1); });
  el.padRight.addEventListener("click", () => { flashButton(el.padRight); stepSeed(+1); });
  el.padUp.addEventListener("click", () => { flashButton(el.padUp); stepSeed(+16); });
  el.padDown.addEventListener("click", () => { flashButton(el.padDown); stepSeed(-16); });

  // Keyboard Controls
  window.addEventListener("keydown", (e) => {
    const tag = e.target?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

    if (e.key === "a" || e.key === "A" || e.key === "Enter") {
      if (tag === "BUTTON" && e.key === "Enter") return;
      e.preventDefault();
      flashButton(el.padA);
      generateNewShader();
    } else if (e.key === "l" || e.key === "L") {
      flashButton(el.padL);
      selectVibe(state.vibeId - 1);
    } else if (e.key === "r" || e.key === "R") {
      flashButton(el.padR);
      selectVibe(state.vibeId + 1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      flashButton(el.padLeft);
      stepSeed(-1);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      flashButton(el.padRight);
      stepSeed(+1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      flashButton(el.padUp);
      stepSeed(+16);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      flashButton(el.padDown);
      stepSeed(-16);
    } else if (e.key === "x" || e.key === "X") {
      flashButton(el.padX);
      toggleAsmHud();
    } else if (e.key === " ") {
      e.preventDefault();
      flashButton(el.padStart);
      togglePause();
    } else if (e.key >= "1" && e.key <= "6") {
      selectVibe(Number(e.key) - 1);
    }
  });

  // Architecture Tabs: Visual Pipeline | Inside the Assembly
  const tabBtns = Array.from(document.querySelectorAll("[data-arch-tab]"));
  const panelVisual = document.getElementById("arch-panel-visual");
  const panelAsm = document.getElementById("arch-panel-assembly");

  function setArchTab(name) {
    const isAsm = name === "assembly";
    tabBtns.forEach((btn) => {
      const on = btn.dataset.archTab === name;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", String(on));
    });
    panelVisual.hidden = isAsm;
    panelAsm.hidden = !isAsm;
    explainer.setVisible(!isAsm);
    codeTour.setVisible(isAsm);
  }

  tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => setArchTab(btn.dataset.archTab));
  });
}

/* ---- Boot ---- */
async function boot() {
  bindUI();
  configureCanvasSize();
  syncControlsUI();

  try {
    const [binRes, fontRes] = await Promise.all([
      fetch("./ml/out/demo_llm.bin"),
      fetch("./rom/out/hud_font.bin"),
    ]);
    if (!binRes.ok) throw new Error(`Failed to fetch demo_llm.bin (${binRes.status})`);
    const binBuf = await binRes.arrayBuffer();
    state.model = parseDsfxBin(binBuf);

    if (fontRes.ok) {
      state.hudTiles = parseHudFont(await fontRes.arrayBuffer());
    }

    explainer.setModel(state.model);
    codeTour.setModel(state.model);

    buildVibeBar();
    buildCgramPalette();

    el.loadingOverlay.classList.add("hidden");
    // Start with the first showcase shader ready & animating right away so the page pops,
    // while clicking A or any vibe streams token-by-token at authentic 21 MHz pace!
    startGeneration({ forceInstant: true });
    requestAnimationFrame(frameLoop);
  } catch (err) {
    console.error(err);
    el.loadingOverlay.textContent = `Load error: ${err.message}`;
  }
}

boot();
