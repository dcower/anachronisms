/**
 * Interactive Web App for SNES SuperFX AI Raw JIT (Zero-VM Self-Modifying GSU-2)
 *
 * Loads ./ml/out/jit_llm.bin (62,184 B) and ./rom/out/hud_font.bin (8,192 B),
 * streams raw 1993 SuperFX GSU-2 machine-code bytes into simulated Cart SRAM
 * ($70:0130..), disassembles them live, and executes them natively in Mode 3
 * at 15–20 FPS with an interactive pixel-probe Register Stepper (R0–R14).
 */

import {
  VM_W,
  VM_H,
  VM_PIXELS,
  VIBE_NAMES,
  VIBE_META,
  JIT_PROLOGUE_BYTES,
  JIT_EPILOGUE_BYTES,
  parseSjitBin,
  parseHudFont,
  createJitGenerator,
  emitGsu2Bytes,
  disassembleSramBody,
  renderJitFrame,
  traceGsu2Pixel,
  composeJitScreen,
  bgr555ToHex,
  fmtHex4,
} from "./jit_engine.js";
import { createVisualExplainer } from "./explainer.js";
import { createJitCodeTour } from "./code_tour.js";

// Authentic 21.47 MHz SuperFX LLM token timing (~115 ms/token ≈ 2.2s for 19 ops)
const TOKEN_PACE_MS = 115;

// Authentic hardware frame interval matching bsnes 15–20 FPS (~60 ms)
const FRAME_STEP_MS = 56;

const HERO_REGS = [
  { r: 0,  label: "R0 acc" },
  { r: 7,  label: "R7 A" },
  { r: 8,  label: "R8 B" },
  { r: 1,  label: "R1 x" },
  { r: 2,  label: "R2 y" },
  { r: 3,  label: "R3 t" },
  { r: 4,  label: "R4 cx" },
  { r: 5,  label: "R5 cy" },
  { r: 11, label: "R11 px" },
  { r: 14, label: "R14 ROM" },
];

const state = {
  model: null,
  hudTiles: null,

  vibeId: 0,
  seed: VIBE_META[0].defaultSeed,
  time: 0,
  paused: false,

  pace: "stream", // "stream" | "instant"
  showAsm: true,  // X toggles live $70:0130 hex + GSU-2 disassembly on HUD
  crtOn: false,

  // Active shader & generator state
  generator: null,
  generating: false,
  prog: [],
  bodyBytes: new Uint8Array(0),
  disasm: null,
  stepDetails: [],
  llmSec: VIBE_META[0].llmSec,

  // Cart SRAM Inspector & Pixel Probe
  selectedRow: -1,
  probeX: 48,
  probeY: 28,
  probeActive: false,

  // Palette swatch selection
  selectedSwatch: 48,
};

const el = {
  vibeBar: document.getElementById("vibe-bar"),
  canvas: document.getElementById("gsu-canvas"),
  viewportFrame: document.getElementById("viewport-frame"),
  loadingOverlay: document.getElementById("loading-overlay"),

  btnPaceStream: document.getElementById("btn-pace-stream"),
  btnPaceInstant: document.getElementById("btn-pace-instant"),
  btnSeedDec: document.getElementById("btn-seed-dec"),
  btnSeedInc: document.getElementById("btn-seed-inc"),
  seedReadout: document.getElementById("seed-readout"),
  btnPauseToggle: document.getElementById("btn-pause-toggle"),
  lblPauseToggle: document.getElementById("lbl-pause-toggle"),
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

  sramHint: document.getElementById("sram-hint"),
  sramSegPro: document.getElementById("sram-seg-pro"),
  sramSegBody: document.getElementById("sram-seg-body"),
  sramSegEpi: document.getElementById("sram-seg-epi"),
  sramBodyLen: document.getElementById("sram-body-len"),
  sramFreeLen: document.getElementById("sram-free-len"),
  sramTable: document.getElementById("sram-table"),

  heroProbeXy: document.getElementById("hero-probe-xy"),
  heroProbePc: document.getElementById("hero-probe-pc"),
  heroProbeSwatch: document.getElementById("hero-probe-swatch"),
  heroProbeColor: document.getElementById("hero-probe-color"),
  heroRegGrid: document.getElementById("hero-reg-grid"),

  icacheSramBytes: document.getElementById("icache-sram-bytes"),
  icacheSramFill: document.getElementById("icache-sram-fill"),

  cgramGrid: document.getElementById("cgram-grid"),
  cgramPreview: document.getElementById("cgram-preview"),
  cgramReadout: document.getElementById("cgram-readout"),
};

const ctx = el.canvas.getContext("2d", { alpha: false });
const img256 = ctx.createImageData(256, 224);
const rgba256 = new Uint32Array(img256.data.buffer);
const fbMain = new Uint8Array(VM_PIXELS);

const explainer = createVisualExplainer({
  onSelectVibe: (vibeId) => selectVibe(vibeId),
  onProbeChange: (x, y) => {
    state.probeX = x;
    state.probeY = y;
    state.probeActive = true;
    syncHeroRegTrace();
    renderMainScreen();
  },
});

const codeTour = createJitCodeTour(document.getElementById("code-tour-root"));

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/* ---- Prompt Bar & Mode 3 Palette ---- */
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

/* ---- Live Cart SRAM $70:0130 Hex + GSU-2 Disassembly Inspector ---- */
function inspectedRowIndex() {
  const len = state.disasm ? state.disasm.items.length : 0;
  if (len === 0) return -1;
  if (state.selectedRow >= 0 && state.selectedRow < len) return state.selectedRow;
  return len - 1;
}

function renderSramInspector(streamingLatest = false) {
  if (!state.disasm) return;
  const { items, bodyBytesLen, totalKernelBytes } = state.disasm;
  const proLen = JIT_PROLOGUE_BYTES.length;
  const epiLen = state.generating ? 0 : JIT_EPILOGUE_BYTES.length;
  const used = proLen + bodyBytesLen + epiLen;
  const free = Math.max(0, 512 - used);

  el.sramSegPro.style.width = `${(proLen / 512) * 100}%`;
  el.sramSegBody.style.width = `${(bodyBytesLen / 512) * 100}%`;
  el.sramSegEpi.style.width = `${(epiLen / 512) * 100}%`;
  el.sramBodyLen.textContent = `${bodyBytesLen}B`;
  el.sramFreeLen.textContent = `${free}B free / 512B I-cache`;

  if (el.icacheSramBytes && el.icacheSramFill) {
    const pct = ((totalKernelBytes / 512) * 100).toFixed(1);
    el.icacheSramBytes.textContent = `${totalKernelBytes} / 512 B (${pct}%)`;
    el.icacheSramFill.style.width = `${Math.min(100, (totalKernelBytes / 512) * 100)}%`;
  }

  el.sramTable.innerHTML = "";
  const frag = document.createDocumentFragment();
  const sel = inspectedRowIndex();

  items.forEach((it, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.role = "option";
    btn.className = "sram-row" + (idx === sel ? " is-selected" : "") + (streamingLatest && idx === items.length - 1 ? " is-streaming" : "");
    btn.setAttribute("aria-selected", String(idx === sel));
    btn.title = it.desc;
    btn.innerHTML = `
      <span class="sram-addr">$70:${fmtHex4(it.addr)}</span>
      <span class="sram-hex">${escHtml(it.hexStr)}</span>
      <span class="sram-asm cat-${it.cat}">${escHtml(it.gsuAsm)}</span>
      <span class="sram-tag">${escHtml(it.safetyTag)}</span>
    `;
    btn.addEventListener("click", () => {
      state.selectedRow = idx;
      syncSramSelection();
      explainer.selectStep(idx);
    });
    frag.appendChild(btn);
  });

  el.sramTable.appendChild(frag);
  if (streamingLatest) {
    el.sramTable.scrollTop = el.sramTable.scrollHeight;
  }
  syncHeroRegTrace();
}

function syncSramSelection() {
  const sel = inspectedRowIndex();
  const rows = el.sramTable.querySelectorAll(".sram-row");
  rows.forEach((r, i) => {
    const on = i === sel;
    r.classList.toggle("is-selected", on);
    r.setAttribute("aria-selected", String(on));
  });
  if (sel >= 0 && state.disasm && state.disasm.items[sel]) {
    const it = state.disasm.items[sel];
    el.sramHint.textContent = `#${sel + 1}/${state.disasm.items.length} · ${it.name}`;
  } else {
    el.sramHint.textContent = "Tap any row to step";
  }
  syncHeroRegTrace();
}

function syncHeroRegTrace() {
  if (!state.model || state.prog.length === 0) return;
  const trace = traceGsu2Pixel(state.prog, state.probeX, state.probeY, state.time, state.model);
  if (trace.steps.length === 0) return;
  const idx = Math.max(0, Math.min(trace.steps.length - 1, inspectedRowIndex()));
  const stp = trace.steps[idx];
  const colorHex = state.model.palettesHex[state.vibeId][stp.colorIdx];
  const changedSet = new Set(stp.changed);

  el.heroProbeXy.textContent = `(${state.probeX}, ${state.probeY})`;
  el.heroProbePc.textContent = `$70:${fmtHex4(stp.pcBefore)}`;
  el.heroProbeSwatch.style.background = colorHex;
  el.heroProbeColor.textContent = `#${stp.colorIdx} (${colorHex})`;

  el.heroRegGrid.innerHTML = HERO_REGS.map(({ r, label }) => {
    const rawVal = stp.regsAfter[r];
    const display = r === 14 ? `$${fmtHex4(rawVal)}` : String(rawVal);
    const chg = changedSet.has(r);
    return `
      <div class="reg-mini-cell${chg ? " is-changed" : ""}">
        <span class="reg-mini-k">${label}</span>
        <span class="reg-mini-v">${display}</span>
      </div>
    `;
  }).join("");
}

/* ---- Main SNES Screen & Stats ---- */
function syncControlsUI() {
  el.btnPaceStream.classList.toggle("active", state.pace === "stream");
  el.btnPaceInstant.classList.toggle("active", state.pace === "instant");
  el.seedReadout.textContent = `SD:${String(state.seed).padStart(4, "0")}`;

  el.btnPauseToggle.classList.toggle("active", state.paused);
  el.btnPauseToggle.setAttribute("aria-pressed", String(state.paused));
  el.lblPauseToggle.textContent = state.paused ? "Resume" : "Pause";

  el.btnCrtToggle.classList.toggle("active", state.crtOn);
  el.btnCrtToggle.setAttribute("aria-pressed", String(state.crtOn));
  el.viewportFrame.classList.toggle("crt-on", state.crtOn);

  el.padX.classList.toggle("active", state.showAsm);
  el.padStart.classList.toggle("active", !state.paused);
  syncVibeBar();
}

function updateStatsUI() {
  const vibe = VIBE_NAMES[state.vibeId] || "PLASMA";
  const meta = VIBE_META[state.vibeId] || VIBE_META[0];
  const bodyLen = state.bodyBytes.length;
  const totalLen = JIT_PROLOGUE_BYTES.length + bodyLen + (state.generating ? 0 : JIT_EPILOGUE_BYTES.length);

  el.telVibe.textContent = `${vibe} · #${String(state.seed).padStart(4, "0")}`;
  el.telProg.textContent = `${bodyLen} B body · ${totalLen} / 512 B`;

  if (state.generating) {
    el.telState.textContent = "Emitting $70:0130…";
    el.telState.className = "stat-val gold";
  } else if (state.paused) {
    el.telState.textContent = `Paused (T=${state.time})`;
    el.telState.className = "stat-val indigo";
  } else {
    el.telState.textContent = "PBR=$70 Native";
    el.telState.className = "stat-val emerald";
  }
  el.telSpeed.textContent = `${meta.hwFps} FPS · ${state.llmSec.toFixed(1)}s emit`;
}

function renderMainScreen() {
  if (!state.model) return;
  const palRgba = state.model.palettesRgba[state.vibeId];
  const meta = VIBE_META[state.vibeId] || VIBE_META[0];

  if (state.prog.length > 0) {
    renderJitFrame(state.prog, state.time, state.model, fbMain, -1);
  } else {
    fbMain.fill(0);
  }

  composeJitScreen(
    state.prog.length > 0 ? fbMain : null,
    palRgba,
    {
      vibeId: state.vibeId,
      seed: state.seed,
      prog: state.prog,
      bodyBytes: state.bodyBytes,
      generating: state.generating,
      paused: state.paused,
      showAsm: state.showAsm,
      fps: meta.hwFps,
      llmSec: state.llmSec,
      time: state.time,
    },
    state.hudTiles,
    rgba256
  );
  ctx.putImageData(img256, 0, 0);

  // Subtle pixel-probe crosshair when user clicks inside the 160x128 viewport (48..207, 24..151)
  if (state.probeActive && state.prog.length > 0 && !state.generating) {
    const px = 48 + state.probeX * 2 + 1;
    const py = 24 + state.probeY * 2 + 1;
    ctx.strokeStyle = "rgba(0,0,0,0.85)";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(px - 6, py); ctx.lineTo(px + 6, py);
    ctx.moveTo(px, py - 6); ctx.lineTo(px, py + 6);
    ctx.stroke();
    ctx.strokeStyle = "#f2c14e";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(px - 5, py); ctx.lineTo(px + 5, py);
    ctx.moveTo(px, py - 5); ctx.lineTo(px, py + 5);
    ctx.stroke();
  }
}

/* ---- Shader Generation & Live Cart SRAM Streaming ---- */
let streamTimer = 0;

function stopStreaming() {
  if (streamTimer) {
    clearTimeout(streamTimer);
    streamTimer = 0;
  }
}

function finalizeShader() {
  state.generating = false;
  state.bodyBytes = emitGsu2Bytes(state.prog, state.model.emitTbl);
  state.disasm = disassembleSramBody(state.prog, state.model.emitTbl);
  state.selectedRow = Math.max(0, state.disasm.items.length - 1);
  state.llmSec = Math.max(1.1, Math.min(3.4, state.prog.length * 0.116));

  renderSramInspector(false);
  updateStatsUI();
  syncControlsUI();
  renderMainScreen();

  const payload = {
    vibeId: state.vibeId,
    seed: state.seed,
    prog: state.prog,
    bodyBytes: state.bodyBytes,
    disasm: state.disasm,
    stepDetails: state.stepDetails,
    time: state.time,
  };
  explainer.setShader(payload);
  codeTour.setShader(payload);
}

function startGeneration({ forceStream = false, forceInstant = false } = {}) {
  if (!state.model) return;
  stopStreaming();

  state.time = 0;
  state.selectedRow = -1;
  state.generator = createJitGenerator(state.model, state.vibeId, state.seed);
  state.prog = [];
  state.bodyBytes = new Uint8Array(0);
  state.stepDetails = [];
  state.disasm = disassembleSramBody([], state.model.emitTbl);

  const instant = forceInstant || (!forceStream && state.pace === "instant");
  if (instant) {
    state.generator.finishAll();
    state.prog = state.generator.prog.slice();
    state.stepDetails = state.generator.stepDetails.slice();
    finalizeShader();
    return;
  }

  state.generating = true;
  updateStatsUI();
  syncControlsUI();
  renderSramInspector(false);
  renderMainScreen();

  const tick = () => {
    if (!state.generator || state.generator.done) {
      finalizeShader();
      return;
    }
    state.generator.nextToken();
    state.prog = state.generator.prog.slice();
    state.stepDetails = state.generator.stepDetails.slice();
    state.bodyBytes = new Uint8Array(state.generator.emittedBytes);
    state.disasm = disassembleSramBody(state.prog, state.model.emitTbl);
    state.selectedRow = Math.max(0, state.disasm.items.length - 1);
    state.llmSec = state.prog.length * 0.116;

    renderSramInspector(true);
    updateStatsUI();
    renderMainScreen();

    if (state.generator.done) {
      finalizeShader();
    } else {
      streamTimer = setTimeout(tick, TOKEN_PACE_MS);
    }
  };
  streamTimer = setTimeout(tick, 40);
}

/* ---- User Actions ---- */
function selectVibe(vibeId, resetSeed = true) {
  const next = ((vibeId % 6) + 6) % 6;
  state.vibeId = next;
  if (resetSeed) state.seed = VIBE_META[next].defaultSeed;
  buildCgramPalette();
  syncControlsUI();
  startGeneration();
}

function stepSeed(delta) {
  state.seed = (state.seed + delta + 65536) & 0xffff;
  syncControlsUI();
  startGeneration();
}

function flashBtn(btn) {
  if (!btn) return;
  btn.classList.add("pressed");
  setTimeout(() => btn.classList.remove("pressed"), 140);
}

function togglePause() {
  state.paused = !state.paused;
  syncControlsUI();
  updateStatsUI();
  renderMainScreen();
}

/* ---- Clickable Pixel Probe on Main 256x224 Mode 3 Viewport ---- */
function handleMainCanvasClick(e) {
  const rect = el.viewportFrame.getBoundingClientRect();
  const sx = ((e.clientX - rect.left) / rect.width) * 256;
  const sy = ((e.clientY - rect.top) / rect.height) * 224;
  // Mode 3 shader sits at X=48..207, Y=24..151 (160x128 doubled from 80x64)
  if (sx >= 48 && sx < 208 && sy >= 24 && sy < 152) {
    state.probeX = Math.max(0, Math.min(VM_W - 1, Math.floor((sx - 48) / 2)));
    state.probeY = Math.max(0, Math.min(VM_H - 1, Math.floor((sy - 24) / 2)));
    state.probeActive = true;
    syncHeroRegTrace();
    explainer.setProbe(state.probeX, state.probeY);
    renderMainScreen();
  }
}

el.viewportFrame.addEventListener("pointerdown", handleMainCanvasClick);

/* ---- Wire Controller, Display Bar & Keyboard ---- */
el.padL.addEventListener("click", () => { flashBtn(el.padL); selectVibe(state.vibeId - 1, true); });
el.padR.addEventListener("click", () => { flashBtn(el.padR); selectVibe(state.vibeId + 1, true); });
el.padSelect.addEventListener("click", () => { flashBtn(el.padSelect); selectVibe(state.vibeId + 1, true); });

el.padLeft.addEventListener("click", () => { flashBtn(el.padLeft); stepSeed(-1); });
el.padRight.addEventListener("click", () => { flashBtn(el.padRight); stepSeed(1); });
el.padUp.addEventListener("click", () => { flashBtn(el.padUp); stepSeed(16); });
el.padDown.addEventListener("click", () => { flashBtn(el.padDown); stepSeed(-16); });

el.padA.addEventListener("click", () => { flashBtn(el.padA); stepSeed(257); });
el.padB.addEventListener("click", () => {
  flashBtn(el.padB);
  state.seed = VIBE_META[state.vibeId].defaultSeed;
  syncControlsUI();
  startGeneration();
});
el.padY.addEventListener("click", () => {
  flashBtn(el.padY);
  startGeneration({ forceStream: true });
});
el.padX.addEventListener("click", () => {
  flashBtn(el.padX);
  state.showAsm = !state.showAsm;
  syncControlsUI();
  renderMainScreen();
});
el.padStart.addEventListener("click", () => {
  flashBtn(el.padStart);
  togglePause();
});

el.btnPaceStream.addEventListener("click", () => {
  state.pace = "stream";
  syncControlsUI();
});
el.btnPaceInstant.addEventListener("click", () => {
  state.pace = "instant";
  syncControlsUI();
  if (state.generating) startGeneration({ forceInstant: true });
});
el.btnSeedDec.addEventListener("click", () => stepSeed(-1));
el.btnSeedInc.addEventListener("click", () => stepSeed(1));
el.btnPauseToggle.addEventListener("click", togglePause);
el.btnCrtToggle.addEventListener("click", () => {
  state.crtOn = !state.crtOn;
  syncControlsUI();
});

window.addEventListener("keydown", (e) => {
  if (e.target && /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;

  const k = e.key.toLowerCase();
  if (k === "a" || k === "enter") {
    e.preventDefault();
    flashBtn(el.padA);
    stepSeed(257);
  } else if (k === "l") {
    flashBtn(el.padL);
    selectVibe(state.vibeId - 1, true);
  } else if (k === "r") {
    flashBtn(el.padR);
    selectVibe(state.vibeId + 1, true);
  } else if (k === "arrowleft") {
    e.preventDefault();
    flashBtn(el.padLeft);
    stepSeed(-1);
  } else if (k === "arrowright") {
    e.preventDefault();
    flashBtn(el.padRight);
    stepSeed(1);
  } else if (k === "arrowup") {
    e.preventDefault();
    flashBtn(el.padUp);
    stepSeed(16);
  } else if (k === "arrowdown") {
    e.preventDefault();
    flashBtn(el.padDown);
    stepSeed(-16);
  } else if (k === "x") {
    flashBtn(el.padX);
    state.showAsm = !state.showAsm;
    syncControlsUI();
    renderMainScreen();
  } else if (k === "y") {
    flashBtn(el.padY);
    startGeneration({ forceStream: true });
  } else if (k === "b") {
    flashBtn(el.padB);
    state.seed = VIBE_META[state.vibeId].defaultSeed;
    syncControlsUI();
    startGeneration();
  } else if (k === " ") {
    e.preventDefault();
    flashBtn(el.padStart);
    togglePause();
  } else if (k >= "1" && k <= "6") {
    selectVibe(Number(k) - 1, true);
  }
});

/* ---- Architecture Tabs: [ Visual Pipeline | Inside the Assembly ] ---- */
const archTabs = document.querySelectorAll("[data-arch-tab]");
const panelVisual = document.getElementById("arch-panel-visual");
const panelAssembly = document.getElementById("arch-panel-assembly");

function setArchTab(name) {
  const isAsm = name === "assembly";
  archTabs.forEach((btn) => {
    const active = btn.dataset.archTab === name;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  panelVisual.hidden = isAsm;
  panelVisual.classList.toggle("is-active", !isAsm);
  panelAssembly.hidden = !isAsm;
  panelAssembly.classList.toggle("is-active", isAsm);

  explainer.setVisible(!isAsm);
  codeTour.setVisible(isAsm);
}

archTabs.forEach((btn) => {
  btn.addEventListener("click", () => setArchTab(btn.dataset.archTab));
});

/* ---- Animation Loop (~15–20 FPS authentic SuperFX native pacing) ---- */
let lastAnimTs = 0;

function animationLoop(ts) {
  if (!lastAnimTs) lastAnimTs = ts;
  if (state.model && !state.generating && !state.paused && state.prog.length > 0) {
    if (ts - lastAnimTs >= FRAME_STEP_MS) {
      lastAnimTs = ts;
      state.time = (state.time + 2) & 0x7fff;
      renderMainScreen();
      syncHeroRegTrace();
      explainer.setTime(state.time);
    }
  }
  requestAnimationFrame(animationLoop);
}

/* ---- Boot ---- */
async function boot() {
  try {
    const [binResp, fontResp] = await Promise.all([
      fetch("./ml/out/jit_llm.bin"),
      fetch("./rom/out/hud_font.bin"),
    ]);
    if (!binResp.ok) throw new Error(`Failed to fetch jit_llm.bin (${binResp.status})`);
    if (!fontResp.ok) throw new Error(`Failed to fetch hud_font.bin (${fontResp.status})`);

    const [binBuf, fontBuf] = await Promise.all([
      binResp.arrayBuffer(),
      fontResp.arrayBuffer(),
    ]);

    state.model = parseSjitBin(binBuf);
    state.hudTiles = parseHudFont(fontBuf);

    buildVibeBar();
    buildCgramPalette();
    explainer.setModel(state.model);
    codeTour.setModel(state.model);

    // Boot straight into live Plasma #0001 shader, then visitors can hit A or Y to watch streaming
    startGeneration({ forceInstant: true });
    el.loadingOverlay.classList.add("hidden");

    requestAnimationFrame(animationLoop);
  } catch (err) {
    console.error("Boot failed:", err);
    el.loadingOverlay.textContent = "Error loading jit_llm.bin — serve via HTTP";
  }
}

boot();
