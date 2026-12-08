/**
 * Interactive Web App for SNES SuperFX Persian Cat Diffusion (`snes-persian-diffusion`).
 * Loads ./ml/out/persian_diff_snes.bin and ./rom/out/hud_font.bin with zero external dependencies.
 */

import {
  COAT_NAMES,
  parseDiffModel,
  parseHudFont,
  generateTrajectory,
  composeDiffScreen,
} from "./diff_engine.js";
import { createDiffExplainer } from "./explainer.js";
import { createDiffCodeTour } from "./code_tour.js";

// Authentic 21.47 MHz GSU-2 hardware timing from bsnes captures
const HW_STEP_SEC = 5.57; // ~33.4 s for 6-step HQ, ~22.3 s for 4-step FAST
const HW_GLOBAL_MS = 2350;
const HW_STRIP_MS = 402;

// Snappy Live Sweep animation (~2.5s total for 6-step, ~1.8s for 4-step)
const SWEEP_STATIC_MS = 220;
const SWEEP_GLOBAL_MS = 60;
const SWEEP_STRIP_MS = 38;

const state = {
  model: null,
  hudTiles: null,

  seed: 7, // Curated boot Persian cat matching main.asm!
  coatId: 0,
  nSteps: 6, // 6 (HQ) | 4 (FAST)
  paceMode: "sweep", // "sweep" | "instant" | "hw"
  viewMode: "state", // "state" | "velocity" | "pred"
  crtOn: false,
  autoMode: true,

  traj: null,
  lastComputeMs: 0,

  // Active display / scrub / sweep state
  renderToken: 0,
  timers: [],
  hudTickTimer: null,
  autoTimer: null,

  isSweeping: false,
  displayStep: 6, // 0..nSteps
  sweepStepIdx: 0, // 0..nSteps-1 during sweep
  stripsDone: 8, // 0..8
  stateCode: 2, // 0=NOISE, 1=DENOISING, 2=READY
  elapsedSec: 33.4,
};

const explainer = createDiffExplainer();
const codeTour = createDiffCodeTour(document.getElementById("code-tour-root"));

const el = {
  canvas: document.getElementById("gsu-canvas"),
  viewportFrame: document.getElementById("viewport-frame"),
  viewModeBadge: document.getElementById("view-mode-badge"),
  loadingOverlay: document.getElementById("loading-overlay"),
  coatBar: document.getElementById("coat-bar"),

  btnSched6: document.getElementById("btn-sched-6"),
  btnSched4: document.getElementById("btn-sched-4"),
  btnPaceSweep: document.getElementById("btn-pace-sweep"),
  btnPaceInstant: document.getElementById("btn-pace-instant"),
  btnPaceHw: document.getElementById("btn-pace-hw"),
  btnCrtToggle: document.getElementById("btn-crt-toggle"),

  trajFilmstrip: document.getElementById("traj-filmstrip"),
  trajRange: document.getElementById("traj-range"),
  trajStepLabel: document.getElementById("traj-step-label"),
  trajTVal: document.getElementById("traj-t-val"),
  trajEquation: document.getElementById("traj-equation"),
  btnReplaySweep: document.getElementById("btn-replay-sweep"),
  viewModeBtns: document.querySelectorAll("[data-view-mode]"),

  telCoat: document.getElementById("tel-coat"),
  telSeed: document.getElementById("tel-seed"),
  telSched: document.getElementById("tel-sched"),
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
  padX: document.getElementById("pad-x"),
};

const ctx = el.canvas.getContext("2d", { alpha: false });
const img256 = ctx.createImageData(256, 224);
const rgba256 = new Uint32Array(img256.data.buffer);

function clearTimers() {
  for (const id of state.timers) clearTimeout(id);
  state.timers = [];
  if (state.hudTickTimer) {
    clearInterval(state.hudTickTimer);
    state.hudTickTimer = null;
  }
  if (state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = null;
  }
  state.isSweeping = false;
}

function getHwTotalSec() {
  return state.nSteps === 4 ? 22.3 : 33.4;
}

function renderThumbnailCanvas(canvas, stepObj, viewMode) {
  if (!canvas || !stepObj || !state.model) return;
  const cctx = canvas.getContext("2d", { alpha: false });
  const img = cctx.createImageData(64, 64);

  if (viewMode === "velocity" && stepObj.velRgb64) {
    const src = stepObj.velRgb64;
    const dst = img.data;
    for (let i = 0, j = 0; i < 4096; i++, j += 3) {
      const o = i * 4;
      dst[o] = src[j];
      dst[o + 1] = src[j + 1];
      dst[o + 2] = src[j + 2];
      dst[o + 3] = 255;
    }
  } else if (viewMode === "pred" && stepObj.predRgb64) {
    const src = stepObj.predRgb64;
    const dst = img.data;
    for (let i = 0, j = 0; i < 4096; i++, j += 3) {
      const o = i * 4;
      dst[o] = src[j];
      dst[o + 1] = src[j + 1];
      dst[o + 2] = src[j + 2];
      dst[o + 3] = 255;
    }
  } else {
    const u32 = new Uint32Array(img.data.buffer);
    const pal = state.model.paletteRgba;
    const idx = stepObj.idx64;
    for (let i = 0; i < 4096; i++) {
      u32[i] = pal[idx[i]];
    }
  }

  cctx.putImageData(img, 0, 0);
}

function buildFilmstrip() {
  if (!el.trajFilmstrip || !state.traj) return;
  const { nSteps, steps } = state.traj;
  el.trajFilmstrip.classList.toggle("steps-4", nSteps === 4);
  el.trajFilmstrip.innerHTML = "";

  for (let i = 0; i <= nSteps; i++) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.role = "tab";
    btn.className = "traj-thumb" + (i === state.displayStep ? " active" : "");
    btn.setAttribute("aria-selected", String(i === state.displayStep));
    btn.setAttribute("aria-label", i === 0 ? "Step 0 pure noise" : `Step ${i} of ${nSteps}`);

    const c = document.createElement("canvas");
    c.width = 64;
    c.height = 64;
    renderThumbnailCanvas(c, steps[i], state.viewMode);

    const lbl = document.createElement("span");
    lbl.className = "traj-thumb-lbl";
    lbl.textContent = i === 0 ? "Noise" : `S${i}`;

    btn.appendChild(c);
    btn.appendChild(lbl);
    btn.addEventListener("click", () => {
      scrubToStep(i);
    });
    el.trajFilmstrip.appendChild(btn);
  }
}

function updateFilmstripSelection() {
  if (!el.trajFilmstrip || !state.traj) return;
  const thumbs = el.trajFilmstrip.querySelectorAll(".traj-thumb");
  thumbs.forEach((b, i) => {
    const on = i === state.displayStep;
    b.classList.toggle("active", on);
    b.setAttribute("aria-selected", String(on));
  });
}

function updateTrajectoryMeta() {
  if (!state.traj) return;
  const { nSteps, steps } = state.traj;
  const stepIdx = Math.max(0, Math.min(nSteps, state.displayStep));
  const cur = steps[stepIdx];

  el.trajRange.max = String(nSteps);
  el.trajRange.value = String(stepIdx);
  el.trajStepLabel.textContent =
    stepIdx === 0 ? `Step 0 / ${nSteps} (Static)` : `Step ${stepIdx} / ${nSteps}`;
  el.trajTVal.textContent = `t = ${cur.tVal.toFixed(2)}`;

  if (el.viewModeBadge) {
    if (state.viewMode === "velocity") {
      el.viewModeBadge.hidden = false;
      el.viewModeBadge.textContent =
        stepIdx === 0 ? "Velocity v(x₀, 0.00)" : `Velocity v(xₜ, ${steps[stepIdx - 1].tVal.toFixed(2)})`;
    } else if (state.viewMode === "pred") {
      el.viewModeBadge.hidden = false;
      el.viewModeBadge.textContent =
        stepIdx === 0 ? "1-Step Guess x̂₁ from Noise" : `1-Step Guess x̂₁ (Step ${stepIdx})`;
    } else {
      el.viewModeBadge.hidden = true;
    }
  }

  if (el.trajEquation) {
    if (stepIdx === 0) {
      if (state.viewMode === "velocity") {
        el.trajEquation.innerHTML = `
          <span><strong>Step 0 Velocity</strong> · U-Net push <code class="indigo">v(x₀, 0) = x̂₁ − x₀</code></span>
          <span>Mean push: <strong class="gold">${cur.meanVelMag.toFixed(2)}</strong></span>
        `;
      } else if (state.viewMode === "pred") {
        el.trajEquation.innerHTML = `
          <span><strong>1-Step Guess x̂₁</strong> · What the U-Net predicts from pure noise alone</span>
        `;
      } else {
        el.trajEquation.innerHTML = `
          <span><strong>Step 0 Static</strong> · 12,288 Gaussian bytes in <code>X_STATE</code></span>
          <span>Ready for <strong class="gold">${nSteps}</strong> Euler waves</span>
        `;
      }
    } else if (cur.alphaQ15 === 0) {
      el.trajEquation.innerHTML = `
        <span><strong>Final Step ${stepIdx}/${nSteps}</strong> · Full projection <code class="emerald">x_final = x̂₁</code></span>
        <span>Mean correction: <strong class="gold">${cur.meanVelMag.toFixed(2)}</strong></span>
      `;
    } else {
      const alphaFloat = (cur.alphaQ15 / 32768).toFixed(3);
      el.trajEquation.innerHTML = `
        <span><strong>Euler Step ${stepIdx}/${nSteps}</strong> · <code>x_next = xₜ + ${alphaFloat}·(x̂₁ − xₜ)</code></span>
        <span>Push: <strong class="indigo">${cur.meanVelMag.toFixed(2)}</strong></span>
      `;
    }
  }

  updateFilmstripSelection();
}

function redrawScreen() {
  if (!state.model || !state.traj) return;
  const { steps, nSteps } = state.traj;

  let viewportData;
  let hudCompletedSteps;
  let hudActiveStepIdx;

  if (state.isSweeping && state.viewMode === "state") {
    if (state.stateCode === 0) {
      viewportData = {
        curIdx: steps[0].idx64,
        prevIdx: steps[0].idx64,
        stripsDone: 8,
      };
      hudCompletedSteps = 0;
      hudActiveStepIdx = 0;
    } else {
      const k = state.sweepStepIdx; // 0..nSteps-1
      viewportData = {
        prevIdx: steps[k].idx64,
        curIdx: steps[k + 1].idx64,
        stripsDone: state.stripsDone,
      };
      hudCompletedSteps = k;
      hudActiveStepIdx = k;
    }
  } else {
    const s = steps[Math.max(0, Math.min(nSteps, state.displayStep))];
    if (state.viewMode === "velocity" && s.velRgb64) {
      viewportData = { overrideRgb64: s.velRgb64, stripsDone: 8 };
    } else if (state.viewMode === "pred" && s.predRgb64) {
      viewportData = { overrideRgb64: s.predRgb64, stripsDone: 8 };
    } else {
      viewportData = { curIdx: s.idx64, prevIdx: s.idx64, stripsDone: 8 };
    }
    hudCompletedSteps = state.displayStep;
    hudActiveStepIdx = Math.max(0, state.displayStep - 1);
  }

  composeDiffScreen(
    viewportData,
    state.model,
    {
      seed: state.seed,
      coatId: state.coatId,
      nSteps,
      completedSteps: hudCompletedSteps,
      activeStepIdx: hudActiveStepIdx,
      stateCode: state.stateCode,
      elapsedSec: state.elapsedSec,
      autoMode: state.autoMode,
    },
    state.hudTiles,
    rgba256
  );
  ctx.putImageData(img256, 0, 0);
}

function updateStatsUI() {
  el.telCoat.textContent = COAT_NAMES[state.coatId];
  el.telSeed.textContent = `#${String(state.seed).padStart(5, "0")}`;
  el.telSched.textContent =
    state.nSteps === 4 ? "4-Step FAST · ~22.3s" : "6-Step HQ · ~33.4s";

  if (state.isSweeping && state.paceMode === "hw") {
    el.telPace.textContent =
      state.stateCode === 0
        ? "Noise Init (GSU-2)"
        : `Step ${state.sweepStepIdx + 1}/${state.nSteps} · ${state.elapsedSec.toFixed(1)}s`;
    el.telPace.className = "stat-val gold";
  } else {
    el.telPace.textContent =
      state.lastComputeMs > 0
        ? `${Math.round(state.lastComputeMs)} ms (${state.nSteps} steps)`
        : "Ready";
    el.telPace.className = "stat-val emerald";
  }
}

function syncControlsUI() {
  el.btnSched6.classList.toggle("active", state.nSteps === 6);
  el.btnSched4.classList.toggle("active", state.nSteps === 4);
  el.padX.classList.toggle("fast-on", state.nSteps === 4);

  el.btnPaceSweep.classList.toggle("active", state.paceMode === "sweep");
  el.btnPaceInstant.classList.toggle("active", state.paceMode === "instant");
  el.btnPaceHw.classList.toggle("active", state.paceMode === "hw");

  el.btnCrtToggle.classList.toggle("active", state.crtOn);
  el.btnCrtToggle.setAttribute("aria-pressed", String(state.crtOn));
  el.viewportFrame.classList.toggle("crt-on", state.crtOn);
  el.padStart.classList.toggle("active", state.autoMode);
  el.padStart.setAttribute("aria-pressed", String(state.autoMode));

  el.viewModeBtns.forEach((b) => {
    b.classList.toggle("active", b.dataset.viewMode === state.viewMode);
  });

  const coatBtns = el.coatBar.querySelectorAll(".coat-btn");
  coatBtns.forEach((b, i) => {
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
  const delayMs = 2200;
  state.autoTimer = setTimeout(() => {
    state.autoTimer = null;
    if (!state.autoMode || document.hidden) return;
    state.seed = (state.seed + 1) & 0xffff;
    state.coatId = (state.coatId + 1) % COAT_NAMES.length;
    runNewDiffusion();
  }, delayMs);
}

function scrubToStep(stepIdx, { pauseAuto = true } = {}) {
  if (!state.traj) return;
  if (pauseAuto) pauseAutoMode();
  clearTimers();
  const clamped = Math.max(0, Math.min(state.traj.nSteps, stepIdx));
  state.displayStep = clamped;
  state.stripsDone = 8;
  state.stateCode = clamped === 0 ? 0 : clamped === state.traj.nSteps ? 2 : 1;
  state.elapsedSec =
    clamped === 0 ? 0.0 : clamped === state.traj.nSteps ? getHwTotalSec() : clamped * HW_STEP_SEC;
  updateTrajectoryMeta();
  redrawScreen();
  updateStatsUI();
  explainer.syncStep(clamped);
}

function startSweepPlayback() {
  if (!state.traj) return;
  clearTimers();
  const token = ++state.renderToken;
  const { nSteps } = state.traj;

  // Ensure state view during live denoising sweep
  if (state.viewMode !== "state") {
    state.viewMode = "state";
    syncControlsUI();
    buildFilmstrip();
  }

  state.isSweeping = true;
  state.displayStep = 0;
  state.sweepStepIdx = 0;
  state.stripsDone = 0;
  state.stateCode = 0; // NOISE
  state.elapsedSec = 0.0;
  updateTrajectoryMeta();
  redrawScreen();
  updateStatsUI();

  const isHw = state.paceMode === "hw";
  const staticMs = isHw ? 420 : SWEEP_STATIC_MS;
  const globalMs = isHw ? HW_GLOBAL_MS : SWEEP_GLOBAL_MS;
  const stripMs = isHw ? HW_STRIP_MS : SWEEP_STRIP_MS;
  const hwTotal = getHwTotalSec();
  const totalAnimMs = staticMs + nSteps * (globalMs + 8 * stripMs);

  const startMs = performance.now();
  state.hudTickTimer = setInterval(() => {
    if (token !== state.renderToken) return;
    const elapsed = performance.now() - startMs;
    if (isHw) {
      state.elapsedSec = Math.min(hwTotal, elapsed / 1000);
    } else {
      state.elapsedSec = Math.min(hwTotal, (elapsed / totalAnimMs) * hwTotal);
    }
    redrawScreen();
    updateStatsUI();
  }, 80);

  let cursorMs = staticMs;
  for (let k = 0; k < nSteps; k++) {
    // Enter step k (Encoder + Bottleneck)
    const enterTime = cursorMs;
    state.timers.push(
      setTimeout(() => {
        if (token !== state.renderToken) return;
        state.stateCode = 1;
        state.sweepStepIdx = k;
        state.stripsDone = 0;
        state.displayStep = k;
        updateTrajectoryMeta();
        redrawScreen();
        updateStatsUI();
      }, enterTime)
    );

    cursorMs += globalMs;
    for (let s = 0; s < 8; s++) {
      cursorMs += stripMs;
      const stripTime = cursorMs;
      state.timers.push(
        setTimeout(() => {
          if (token !== state.renderToken) return;
          state.stateCode = 1;
          state.sweepStepIdx = k;
          state.stripsDone = s + 1;
          if (s === 7) {
            state.displayStep = k + 1;
            updateTrajectoryMeta();
            explainer.syncStep(k + 1);
          }
          if (k === nSteps - 1 && s === 7) {
            state.isSweeping = false;
            state.stateCode = 2;
            state.elapsedSec = hwTotal;
            if (state.hudTickTimer) {
              clearInterval(state.hudTickTimer);
              state.hudTickTimer = null;
            }
            scheduleNextAutoCat();
          }
          redrawScreen();
          updateStatsUI();
        }, stripTime)
      );
    }
  }
}

function runNewDiffusion() {
  if (!state.model) return;
  clearTimers();
  syncControlsUI();

  const t0 = performance.now();
  state.traj = generateTrajectory(state.model, state.seed, state.coatId, state.nSteps);
  state.lastComputeMs = performance.now() - t0;

  buildFilmstrip();
  explainer.updateTrajectory(state.traj);
  codeTour.updateTrajectory(state.traj);

  if (state.paceMode === "instant") {
    state.displayStep = state.nSteps;
    state.stripsDone = 8;
    state.stateCode = 2;
    state.elapsedSec = getHwTotalSec();
    updateTrajectoryMeta();
    redrawScreen();
    updateStatsUI();
    scheduleNextAutoCat();
  } else {
    startSweepPlayback();
  }
}

// ---- Actions & Input Wiring ----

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
      runNewDiffusion();
    });
    el.coatBar.appendChild(btn);
  });
}

function flashBtn(btn) {
  if (!btn) return;
  btn.classList.add("pressed");
  setTimeout(() => btn.classList.remove("pressed"), 140);
}

function newRandomCat() {
  let next = (Math.floor(Math.random() * 65535) + 1) & 0xffff;
  if (next === state.seed) next = (next + 13) & 0xffff;
  state.seed = next;
  runNewDiffusion();
}

function stepSeed(delta) {
  state.seed = (state.seed + delta + 65536) & 0xffff;
  runNewDiffusion();
}

function cycleCoat(delta) {
  state.coatId = (state.coatId + delta + COAT_NAMES.length) % COAT_NAMES.length;
  runNewDiffusion();
}

function toggleSchedule() {
  state.nSteps = state.nSteps === 6 ? 4 : 6;
  runNewDiffusion();
}

function setViewMode(mode) {
  if (state.viewMode === mode) return;
  pauseAutoMode();
  if (state.isSweeping) {
    // Freeze cleanly on current step when switching into Velocity / Clean inspection
    const freezeStep = state.displayStep;
    clearTimers();
    state.displayStep = freezeStep;
    state.stripsDone = 8;
    state.stateCode = freezeStep === 0 ? 0 : freezeStep === state.traj.nSteps ? 2 : 1;
  }
  state.viewMode = mode;
  syncControlsUI();
  buildFilmstrip();
  updateTrajectoryMeta();
  redrawScreen();
}

function toggleAutoMode() {
  state.autoMode = !state.autoMode;
  syncControlsUI();
  redrawScreen();
  if (state.autoMode && !state.isSweeping) {
    scheduleNextAutoCat();
  } else if (!state.autoMode && state.autoTimer) {
    clearTimeout(state.autoTimer);
    state.autoTimer = null;
  }
}

function wireControls() {
  el.padA.addEventListener("click", () => {
    flashBtn(el.padA);
    newRandomCat();
  });
  el.padX.addEventListener("click", () => {
    flashBtn(el.padX);
    toggleSchedule();
  });
  el.padL.addEventListener("click", () => {
    flashBtn(el.padL);
    cycleCoat(-1);
  });
  el.padR.addEventListener("click", () => {
    flashBtn(el.padR);
    cycleCoat(1);
  });
  el.padSelect.addEventListener("click", () => {
    flashBtn(el.padSelect);
    cycleCoat(1);
  });
  el.padStart.addEventListener("click", () => {
    flashBtn(el.padStart);
    toggleAutoMode();
  });
  el.padLeft.addEventListener("click", () => {
    flashBtn(el.padLeft);
    stepSeed(-1);
  });
  el.padRight.addEventListener("click", () => {
    flashBtn(el.padRight);
    stepSeed(1);
  });
  el.padUp.addEventListener("click", () => {
    flashBtn(el.padUp);
    stepSeed(16);
  });
  el.padDown.addEventListener("click", () => {
    flashBtn(el.padDown);
    stepSeed(-16);
  });

  el.btnSched6.addEventListener("click", () => {
    if (state.nSteps === 6) return;
    state.nSteps = 6;
    runNewDiffusion();
  });
  el.btnSched4.addEventListener("click", () => {
    if (state.nSteps === 4) return;
    state.nSteps = 4;
    runNewDiffusion();
  });

  el.btnPaceSweep.addEventListener("click", () => {
    state.paceMode = "sweep";
    syncControlsUI();
    startSweepPlayback();
  });
  el.btnPaceInstant.addEventListener("click", () => {
    state.paceMode = "instant";
    syncControlsUI();
    scrubToStep(state.nSteps, { pauseAuto: false });
    if (state.autoMode) scheduleNextAutoCat();
  });
  el.btnPaceHw.addEventListener("click", () => {
    state.paceMode = "hw";
    syncControlsUI();
    startSweepPlayback();
  });

  el.btnCrtToggle.addEventListener("click", () => {
    state.crtOn = !state.crtOn;
    syncControlsUI();
  });

  el.btnReplaySweep.addEventListener("click", () => {
    if (state.paceMode === "instant") state.paceMode = "sweep";
    syncControlsUI();
    startSweepPlayback();
  });

  el.trajRange.addEventListener("input", () => {
    scrubToStep(Number(el.trajRange.value));
  });

  el.viewModeBtns.forEach((btn) => {
    btn.addEventListener("click", () => setViewMode(btn.dataset.viewMode));
  });

  window.addEventListener("keydown", (e) => {
    const tag = document.activeElement?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

    if (e.code === "Space" || e.key === "a" || e.key === "A") {
      e.preventDefault();
      flashBtn(el.padA);
      newRandomCat();
    } else if (e.key === "x" || e.key === "X") {
      flashBtn(el.padX);
      toggleSchedule();
    } else if (e.key === "v" || e.key === "V") {
      setViewMode(state.viewMode === "velocity" ? "state" : "velocity");
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      flashBtn(el.padRight);
      stepSeed(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      flashBtn(el.padLeft);
      stepSeed(-1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      flashBtn(el.padUp);
      stepSeed(16);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      flashBtn(el.padDown);
      stepSeed(-16);
    } else if (e.key === "l" || e.key === "L") {
      flashBtn(el.padL);
      cycleCoat(-1);
    } else if (e.key === "r" || e.key === "R") {
      flashBtn(el.padR);
      cycleCoat(1);
    } else if (e.key === "g" || e.key === "G") {
      flashBtn(el.padStart);
      toggleAutoMode();
    } else if (e.key >= "1" && e.key <= "6") {
      state.coatId = Number(e.key) - 1;
      runNewDiffusion();
    }
  });

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && state.autoMode && !state.isSweeping && !state.autoTimer) {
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
      fetch("./ml/out/persian_diff_snes.bin"),
      fetch("./rom/out/hud_font.bin"),
    ]);

    if (!binResp.ok) throw new Error(`Failed to load persian_diff_snes.bin (${binResp.status})`);

    const [binBuf, fontBuf] = await Promise.all([
      binResp.arrayBuffer(),
      fontResp.ok ? fontResp.arrayBuffer() : Promise.resolve(null),
    ]);

    state.model = parseDiffModel(binBuf);
    if (fontBuf) {
      state.hudTiles = parseHudFont(fontBuf);
    }

    explainer.init(state.model);
    codeTour.init(state.model);
    el.loadingOverlay.classList.add("hidden");

    runNewDiffusion();
  } catch (err) {
    console.error(err);
    el.loadingOverlay.textContent = "Could not load persian_diff_snes.bin";
  }
}

boot();
