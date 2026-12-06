/**
 * Main interactive controller for SNES SuperFX AI Turtle.
 *
 * Runs the bit-exact 1.58-bit MinGRU LLM + 50-opcode Q10.6 Turtle VM
 * directly on ml/out/turtle_llm.bin with:
 * - Authentic 256x224 SNES Mode 3 + syntax-colored BG2 HUD (or raw 160x128)
 * - Glowing 8-direction pixel-art turtle cursor
 * - Real 21 MHz Pace (live token streaming -> stroke-by-stroke sketch) vs Instant
 * - Full SNES gamepad & keyboard controls (A, B, X, Y, L, R, SELECT, START, D-Pad)
 * - Interactive Bytecode Step Scrubber + clickable opcode chips + 4-deep stack & REP inspector
 * - [ Visual Pipeline | Inside the Assembly ] architecture tabs
 */

import {
  CANVAS_W,
  CANVAS_H,
  PROMPT_META,
  COLOR_ROLE_LABELS,
  OP_NAMES,
  OP_HUD_NAMES,
  opCategory,
  isVisibleDrawOp,
  bgr555ToHex,
  unpackModel,
  createLlmSession,
  stepLlmSession,
  executeTurtle,
  renderFbToImageData,
} from "./trtl.js";
import { createTurtleExplainer } from "./explainer.js";
import { createTurtleCodeTour } from "./code_tour.js";

// =============================================================================
// Crisp 5x7 Pixel Bitmap Font (Authentic SNES BG2 HUD Look)
// =============================================================================

const FONT_5X7 = {
  " ": [0, 0, 0, 0, 0, 0, 0],
  "0": [0x0e, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0e],
  "1": [0x04, 0x0c, 0x04, 0x04, 0x04, 0x04, 0x0e],
  "2": [0x0e, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1f],
  "3": [0x1f, 0x02, 0x04, 0x06, 0x01, 0x11, 0x0e],
  "4": [0x02, 0x06, 0x0a, 0x12, 0x1f, 0x02, 0x02],
  "5": [0x1f, 0x10, 0x1e, 0x01, 0x01, 0x11, 0x0e],
  "6": [0x06, 0x08, 0x10, 0x1e, 0x11, 0x11, 0x0e],
  "7": [0x1f, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08],
  "8": [0x0e, 0x11, 0x11, 0x0e, 0x11, 0x11, 0x0e],
  "9": [0x0e, 0x11, 0x11, 0x0f, 0x01, 0x02, 0x0c],
  A: [0x0e, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11],
  B: [0x1e, 0x11, 0x11, 0x1e, 0x11, 0x11, 0x1e],
  C: [0x0e, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0e],
  D: [0x1c, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1c],
  E: [0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x1f],
  F: [0x1f, 0x10, 0x10, 0x1e, 0x10, 0x10, 0x10],
  G: [0x0e, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0f],
  H: [0x11, 0x11, 0x11, 0x1f, 0x11, 0x11, 0x11],
  I: [0x0e, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0e],
  J: [0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0c],
  K: [0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11],
  L: [0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1f],
  M: [0x11, 0x1b, 0x15, 0x15, 0x11, 0x11, 0x11],
  N: [0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11],
  O: [0x0e, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e],
  P: [0x1e, 0x11, 0x11, 0x1e, 0x10, 0x10, 0x10],
  Q: [0x0e, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0d],
  R: [0x1e, 0x11, 0x11, 0x1e, 0x14, 0x12, 0x11],
  S: [0x0f, 0x10, 0x10, 0x0e, 0x01, 0x01, 0x1e],
  T: [0x1f, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04],
  U: [0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0e],
  V: [0x11, 0x11, 0x11, 0x11, 0x11, 0x0a, 0x04],
  W: [0x11, 0x11, 0x11, 0x15, 0x15, 0x1b, 0x11],
  X: [0x11, 0x11, 0x0a, 0x04, 0x0a, 0x11, 0x11],
  Y: [0x11, 0x11, 0x0a, 0x04, 0x04, 0x04, 0x04],
  Z: [0x1f, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1f],
  ":": [0x00, 0x04, 0x04, 0x00, 0x04, 0x04, 0x00],
  ".": [0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x04],
  "-": [0x00, 0x00, 0x00, 0x1f, 0x00, 0x00, 0x00],
  "+": [0x00, 0x04, 0x04, 0x1f, 0x04, 0x04, 0x00],
  "/": [0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10],
  "[": [0x0e, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0e],
  "]": [0x0e, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0e],
  "<": [0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02],
  ">": [0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08],
  "!": [0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04],
  "_": [0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1f],
  "#": [0x0a, 0x1f, 0x0a, 0x0a, 0x1f, 0x0a, 0x00],
};

function drawPixelText(ctx, text, x, y, color, bg = null) {
  const s = String(text).toUpperCase();
  if (bg) {
    ctx.fillStyle = bg;
    ctx.fillRect(x - 1, y - 1, s.length * 6 + 1, 9);
  }
  ctx.fillStyle = color;
  let cx = x;
  for (let i = 0; i < s.length; i++) {
    const glyph = FONT_5X7[s[i]] || FONT_5X7[" "];
    for (let row = 0; row < 7; row++) {
      const bits = glyph[row];
      if (!bits) continue;
      for (let col = 0; col < 5; col++) {
        if (bits & (1 << (4 - col))) {
          ctx.fillRect(cx + col, y + row, 1, 1);
        }
      }
    }
    cx += 6;
  }
}

// Cute 8-direction pixel-art glowing turtle cursor
function drawPixelTurtle(ctx, ox, oy, ang, pulsePhase) {
  const dir8 = Math.round(((ang % 24) / 24) * 8) % 8;
  const dirVecs = [
    [0, -1], [1, -1], [1, 0], [1, 1],
    [0, 1], [-1, 1], [-1, 0], [-1, -1],
  ];
  const [hx, hy] = dirVecs[dir8];
  const glow = 0.28 + 0.18 * Math.sin(pulsePhase * 0.008);

  // Soft pulsing cyan/emerald glow halo
  ctx.fillStyle = `rgba(32, 232, 248, ${glow.toFixed(2)})`;
  ctx.fillRect(ox - 5, oy - 4, 11, 9);
  ctx.fillRect(ox - 4, oy - 5, 9, 11);

  // 4 little flippers
  ctx.fillStyle = "#22a06b";
  ctx.fillRect(ox - 4, oy - 3, 2, 2);
  ctx.fillRect(ox + 3, oy - 3, 2, 2);
  ctx.fillRect(ox - 4, oy + 2, 2, 2);
  ctx.fillRect(ox + 3, oy + 2, 2, 2);

  // Emerald shell body
  ctx.fillStyle = "#34d399";
  ctx.fillRect(ox - 3, oy - 2, 7, 5);
  ctx.fillRect(ox - 2, oy - 3, 5, 7);

  // Shell pattern highlight
  ctx.fillStyle = "#a7f3d0";
  ctx.fillRect(ox - 1, oy - 1, 3, 3);
  ctx.fillStyle = "#10b981";
  ctx.fillRect(ox, oy, 1, 1);

  // Directional head + gold eye glint
  const headX = ox + hx * 4;
  const headY = oy + hy * 4;
  ctx.fillStyle = "#f2c14e";
  ctx.fillRect(headX - 1, headY - 1, 3, 3);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(headX, headY, 1, 1);
}

// Mini HUD turtle icon (top-left of 256x224 screen)
function drawMiniTurtleIcon(ctx, x, y) {
  ctx.fillStyle = "#34d399";
  ctx.fillRect(x + 1, y + 2, 5, 4);
  ctx.fillRect(x + 2, y + 1, 3, 6);
  ctx.fillStyle = "#a7f3d0";
  ctx.fillRect(x + 3, y + 3, 1, 2);
  ctx.fillStyle = "#f2c14e";
  ctx.fillRect(x + 3, y, 1, 1);
}

const COMPASS_ARROWS = [
  "↑", "↗", "↗", "↗", "↗", "→", "→", "↘",
  "↘", "↘", "↘", "↓", "↓", "↙", "↙", "↙",
  "↙", "←", "←", "↖", "↖", "↖", "↖", "↑",
];

// =============================================================================
// Application State & Wiring
// =============================================================================

async function main() {
  const dom = {
    promptBar: document.getElementById("prompt-bar"),
    viewportFrame: document.getElementById("viewport-frame"),
    canvas: document.getElementById("turtle-canvas"),
    loading: document.getElementById("loading-overlay"),

    btnPaceReal: document.getElementById("btn-pace-real"),
    btnPaceInstant: document.getElementById("btn-pace-instant"),
    btnViewHud: document.getElementById("btn-view-hud"),
    btnViewRaw: document.getElementById("btn-view-raw"),
    btnCrt: document.getElementById("btn-crt-toggle"),

    // Gamepad buttons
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

    // Scrubber & VM Inspector
    scrubBadge: document.getElementById("scrub-step-badge"),
    btnScrubPlay: document.getElementById("btn-scrub-play"),
    scrubber: document.getElementById("vm-scrubber"),
    chipsWrap: document.getElementById("bytecode-chips"),
    vmPos: document.getElementById("vm-pos"),
    vmHeading: document.getElementById("vm-heading"),
    vmColorSwatch: document.getElementById("vm-color-swatch"),
    vmColorName: document.getElementById("vm-color-name"),
    vmStackSlots: document.getElementById("vm-stack-slots"),
    vmLoopPill: document.getElementById("vm-loop-pill"),

    // Palette Inspector
    themeSwatches: document.getElementById("theme-swatches"),
    paletteReadout: document.getElementById("palette-readout"),

    // Architecture tabs
    archTabs: Array.from(document.querySelectorAll("[data-arch-tab]")),
    panelVisual: document.getElementById("arch-panel-visual"),
    panelAssembly: document.getElementById("arch-panel-assembly"),
    codeTourRoot: document.getElementById("code-tour-root"),
  };

  const ctx = dom.canvas.getContext("2d");
  ctx.imageSmoothingEnabled = false;

  // Offscreen 160x128 framebuffer canvas for crisp blitting into 256x224 HUD
  const fbCanvas = document.createElement("canvas");
  fbCanvas.width = CANVAS_W;
  fbCanvas.height = CANVAS_H;
  const fbCtx = fbCanvas.getContext("2d");
  const fbImg = fbCtx.createImageData(CANVAS_W, CANVAS_H);

  const explainer = createTurtleExplainer();
  const codeTour = createTurtleCodeTour(dom.codeTourRoot);

  const st = {
    model: null,
    promptId: 0, // CASTLE
    seed: 0,

    // Mode toggles
    realPace: true,     // true = Real 21 MHz Pace, false = Instant
    hudMode: true,      // true = 256x224 SNES HUD, false = 160x128 raw canvas
    crtOn: false,
    showFullCode: true, // X toggles 3-row bytecode vs compact active-op bar

    // Runtime phase: "llm" (streaming tokens) | "sketch" (drawing live) | "done" | "scrub"
    phase: "sketch",
    llmSession: null,
    llmAccumMs: 0,
    llmElapsedMs: 0,

    prog: [],
    fullTrace: [],
    vmStep: 0,
    sketchAccumMs: 0,
    lastResult: null,
    selectedSwatch: 8,

    lastTs: 0,
  };

  // Build prompt tabs
  dom.promptBar.innerHTML = PROMPT_META.map(
    (p, i) => `
      <button type="button" class="prompt-btn${i === 0 ? " active" : ""}" data-prompt-id="${p.id}" role="tab" aria-selected="${i === 0}">
        <span class="prompt-name">${p.name}</span>
        <span class="prompt-sub">${p.subtitle}</span>
      </button>`
  ).join("");
  const promptBtns = Array.from(dom.promptBar.querySelectorAll("[data-prompt-id]"));

  function syncPromptButtons() {
    promptBtns.forEach((btn) => {
      const on = Number(btn.dataset.promptId) === st.promptId;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", String(on));
    });
  }

  function syncModeButtons() {
    dom.btnPaceReal.classList.toggle("active", st.realPace);
    dom.btnPaceInstant.classList.toggle("active", !st.realPace);
    dom.padStart.classList.toggle("active", st.realPace);

    dom.btnViewHud.classList.toggle("active", st.hudMode);
    dom.btnViewRaw.classList.toggle("active", !st.hudMode);
    dom.viewportFrame.classList.toggle("raw-mode", !st.hudMode);
    dom.canvas.width = st.hudMode ? 256 : CANVAS_W;
    dom.canvas.height = st.hudMode ? 224 : CANVAS_H;

    dom.btnCrt.classList.toggle("active", st.crtOn);
    dom.btnCrt.setAttribute("aria-pressed", String(st.crtOn));
    dom.viewportFrame.classList.toggle("crt-on", st.crtOn);

    dom.padX.classList.toggle("active", st.showFullCode);
  }

  function renderPalettePanel() {
    if (!st.model) return;
    const pal555 = st.model.palettes[st.promptId];
    const palHex = st.model.palettesHex[st.promptId];
    const roles = COLOR_ROLE_LABELS[st.promptId];
    const indices = [7, 8, 9, 10, 11, 12, 13, 14, 15];

    dom.themeSwatches.innerHTML = indices
      .map((idx) => {
        const label = idx === 7 ? "SKY" : `C${idx - 8}`;
        const sel = idx === st.selectedSwatch ? " selected" : "";
        return `
          <button type="button" class="theme-swatch${sel}" data-swatch-idx="${idx}" title="${idx === 7 ? "Canvas Sky" : `COL_${idx - 8}: ${roles[idx - 8]}`}">
            <span class="theme-swatch-color" style="background:${palHex[idx]}"></span>
            <span class="theme-swatch-id">${label}</span>
          </button>`;
      })
      .join("");

    const btns = dom.themeSwatches.querySelectorAll("[data-swatch-idx]");
    btns.forEach((b) => {
      const inspect = () => {
        st.selectedSwatch = Number(b.dataset.swatchIdx);
        btns.forEach((x) => x.classList.toggle("selected", Number(x.dataset.swatchIdx) === st.selectedSwatch));
        updatePaletteReadout();
      };
      b.addEventListener("mouseenter", inspect);
      b.addEventListener("click", inspect);
    });
    updatePaletteReadout();
  }

  function updatePaletteReadout() {
    if (!st.model) return;
    const idx = st.selectedSwatch;
    const bgr = st.model.palettes[st.promptId][idx];
    const hex = bgr555ToHex(bgr);
    const roles = COLOR_ROLE_LABELS[st.promptId];
    const roleName = idx === 7 ? "Sky Backdrop" : `COL_${idx - 8} · ${roles[idx - 8]}`;
    dom.paletteReadout.innerHTML = `
      <span class="vm-swatch" style="background:${hex}"></span>
      <strong>${roleName}</strong>
      <span class="gold">${hex}</span>
      <span>BGR555 $${bgr.toString(16).toUpperCase().padStart(4, "0")}</span>
    `;
  }

  // ---- Start Generation (Streamed or Instant) ----
  function startProgram(promptId, seed, opts = {}) {
    const { skipLlmStream = false } = opts;
    if (!st.model) return;

    st.promptId = ((promptId % PROMPT_META.length) + PROMPT_META.length) % PROMPT_META.length;
    st.seed = seed & 0xffff;
    syncPromptButtons();
    renderPalettePanel();
    explainer.setPrompt(st.promptId);

    st.llmSession = createLlmSession(st.model, st.promptId, st.seed);
    st.llmAccumMs = 0;
    st.llmElapsedMs = 0;
    st.prog = [];
    st.fullTrace = [];
    st.vmStep = 0;
    st.sketchAccumMs = 0;

    if (!st.realPace || skipLlmStream) {
      // Run full LLM immediately
      while (!st.llmSession.done) {
        stepLlmSession(st.llmSession);
      }
      st.prog = st.llmSession.prog.slice();
      // Simulated authentic hardware time (~115ms per token on 21.47 MHz GSU-2)
      st.llmElapsedMs = Math.round(st.prog.length * 115);
      const full = executeTurtle(st.prog, st.model.dxQ6, st.model.dyQ6, 512, true);
      st.fullTrace = full.trace;

      if (!st.realPace) {
        st.vmStep = st.fullTrace.length;
        st.phase = "done";
      } else {
        st.vmStep = 0;
        st.phase = "sketch";
      }
    } else {
      st.phase = "llm";
    }

    rebuildBytecodeChips();
    evaluateCurrentStep();
    renderScreen(performance.now());
  }

  function finishLlmAndStartSketch() {
    st.prog = st.llmSession.prog.slice();
    const full = executeTurtle(st.prog, st.model.dxQ6, st.model.dyQ6, 512, true);
    st.fullTrace = full.trace;
    st.vmStep = 0;
    st.sketchAccumMs = 0;
    st.phase = st.realPace ? "sketch" : "done";
    if (!st.realPace) st.vmStep = st.fullTrace.length;
    rebuildBytecodeChips();
    evaluateCurrentStep();
  }

  function replayCurrentProgram() {
    if (!st.model) return;
    if (st.phase === "llm") {
      while (!st.llmSession.done) stepLlmSession(st.llmSession);
      st.llmElapsedMs = Math.round(st.llmSession.prog.length * 115);
      finishLlmAndStartSketch();
    }
    st.vmStep = 0;
    st.sketchAccumMs = 0;
    st.phase = "sketch";
    evaluateCurrentStep();
    renderScreen(performance.now());
  }

  function rebuildBytecodeChips() {
    const activeProg = st.phase === "llm" ? st.llmSession.prog : st.prog;
    dom.chipsWrap.innerHTML = activeProg
      .map((op, pc) => {
        const cat = opCategory(op);
        return `<button type="button" class="op-chip cat-${cat}" data-op-pc="${pc}" title="PC #${pc}: ${OP_NAMES[op]}">${OP_NAMES[op]}</button>`;
      })
      .join("");

    dom.chipsWrap.querySelectorAll("[data-op-pc]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (st.phase === "llm") {
          while (!st.llmSession.done) stepLlmSession(st.llmSession);
          st.llmElapsedMs = Math.round(st.llmSession.prog.length * 115);
          finishLlmAndStartSketch();
        }
        const targetPc = Number(btn.dataset.opPc);
        // Find all execution steps matching this PC (handles REP loops!)
        const matchingSteps = [];
        for (let i = 0; i < st.fullTrace.length; i++) {
          if (st.fullTrace[i].pc === targetPc) matchingSteps.push(i + 1);
        }
        if (matchingSteps.length > 0) {
          // If already on one of those steps, cycle to next loop occurrence
          const curIdx = matchingSteps.indexOf(st.vmStep);
          st.vmStep = matchingSteps[(curIdx + 1) % matchingSteps.length];
          st.phase = "scrub";
          evaluateCurrentStep();
          renderScreen(performance.now());
        }
      });
    });
  }

  function evaluateCurrentStep() {
    if (!st.model) return;
    const prog = st.phase === "llm" ? [] : st.prog;
    const res = executeTurtle(prog, st.model.dxQ6, st.model.dyQ6, st.vmStep, false);
    st.lastResult = res;

    // Sync scrubber slider & play button
    const total = st.fullTrace.length;
    dom.scrubber.max = String(Math.max(1, total));
    dom.scrubber.value = String(Math.min(st.vmStep, total));
    dom.scrubber.disabled = st.phase === "llm";

    if (st.phase === "llm") {
      dom.scrubBadge.textContent = `Writing ${st.llmSession.prog.length} B…`;
    } else {
      dom.scrubBadge.textContent = `Step ${st.vmStep} / ${total}`;
    }

    const isSketching = st.phase === "sketch";
    dom.btnScrubPlay.classList.toggle("active", isSketching);
    dom.btnScrubPlay.setAttribute("aria-pressed", String(isSketching));
    dom.btnScrubPlay.innerHTML = isSketching
      ? `<span aria-hidden="true">❚❚</span><span>Pause</span>`
      : `<span aria-hidden="true">▶</span><span>Sketch</span>`;

    // Active PC highlight in clickable bytecode chips
    const activePc =
      st.phase === "llm"
        ? st.llmSession.prog.length - 1
        : st.vmStep > 0 && st.vmStep <= st.fullTrace.length
        ? st.fullTrace[st.vmStep - 1].pc
        : -1;

    const chips = dom.chipsWrap.querySelectorAll("[data-op-pc]");
    chips.forEach((chip) => {
      const pc = Number(chip.dataset.opPc);
      chip.classList.toggle("is-active", pc === activePc);
      chip.classList.toggle("is-pending", st.phase !== "llm" && st.vmStep === 0);
    });

    // Update live VM state widgets
    const deg = res.finalAng * 15;
    const arrow = COMPASS_ARROWS[res.finalAng] || "↑";
    const palHex = st.model.palettesHex[st.promptId];
    const colHex = palHex[8 + res.finalCol];
    const roleName = COLOR_ROLE_LABELS[st.promptId][res.finalCol];

    dom.vmPos.textContent = `(${res.px}, ${res.py})`;
    dom.vmHeading.textContent = `${deg}° · ${arrow}`;
    dom.vmColorSwatch.style.background = colHex;
    dom.vmColorName.textContent = roleName;
    dom.vmColorName.parentElement.title = `COL_${res.finalCol} · ${roleName} (${colHex})`;

    // 4-Deep Stack visualization
    let slotsHtml = "";
    for (let s = 0; s < 4; s++) {
      const f = res.stack[s];
      if (f) {
        const sx = (f.xFp + 32) >> 6;
        const sy = (f.yFp + 32) >> 6;
        slotsHtml += `<div class="stack-slot filled" title="Saved (${sx},${sy}) ${f.ang * 15}°">(${sx},${sy})</div>`;
      } else {
        slotsHtml += `<div class="stack-slot">—</div>`;
      }
    }
    dom.vmStackSlots.innerHTML = slotsHtml;

    // REP loop counter pill
    if (res.loopActive) {
      const pass = res.loopTotal - res.loopRem + 1;
      dom.vmLoopPill.textContent = `REP_${res.loopTotal} · pass ${pass}/${res.loopTotal}`;
      dom.vmLoopPill.classList.add("active");
    } else {
      dom.vmLoopPill.textContent = "Idle";
      dom.vmLoopPill.classList.remove("active");
    }
  }

  // ---- Authentic 256x224 SNES Mode 3 + BG2 HUD Canvas Renderer ----
  function renderScreen(nowTs) {
    if (!st.model || !st.lastResult) return;
    const palRgb = st.model.palettesRgb[st.promptId];
    renderFbToImageData(st.lastResult.fb, palRgb, fbImg);
    fbCtx.putImageData(fbImg, 0, 0);

    const showCursor =
      st.phase === "sketch" ||
      (st.phase === "scrub" && st.vmStep > 0 && st.vmStep < st.fullTrace.length);

    if (!st.hudMode) {
      // Raw 160x128 Mode 3 framebuffer view
      ctx.drawImage(fbCanvas, 0, 0);
      if (showCursor) {
        drawPixelTurtle(ctx, st.lastResult.px, st.lastResult.py, st.lastResult.finalAng, nowTs);
      }
      return;
    }

    // 256x224 Full SNES Mode 3 + BG2 HUD
    ctx.fillStyle = "#080a10";
    ctx.fillRect(0, 0, 256, 224);

    // Top Header
    drawMiniTurtleIcon(ctx, 5, 3);
    drawPixelText(ctx, "SUPER FX2 // AI TURTLE", 24, 3, "#f8c848");
    drawPixelText(ctx, "+", 244, 3, "#f8c848");

    drawPixelText(ctx, "1.58B LLM -> LIVE VECTOR VM", 8, 12, "#707888");

    const pm = PROMPT_META[st.promptId];
    const seedStr = String(st.seed).padStart(4, "0");
    const paceTag = st.realPace ? "[ANM]" : "[FST]";
    const statusTxt =
      st.phase === "llm"
        ? "CODE"
        : st.phase === "sketch"
        ? "DRAW"
        : st.phase === "scrub"
        ? "STEP"
        : "DONE";
    const statusCol =
      st.phase === "llm"
        ? "#20e8f8"
        : st.phase === "sketch"
        ? "#38d058"
        : st.phase === "scrub"
        ? "#f8c848"
        : "#f8f8f8";

    drawPixelText(ctx, "ART:", 8, 21, "#707888");
    drawPixelText(ctx, pm.name, 32, 21, "#f8c848");
    drawPixelText(ctx, "SD:", 94, 21, "#707888");
    drawPixelText(ctx, seedStr, 112, 21, "#f8f8f8");
    drawPixelText(ctx, paceTag, 146, 21, "#38d058");
    drawPixelText(ctx, statusTxt, 220, 21, statusCol);

    // Side Margin Badges
    drawPixelText(ctx, "GSU2", 6, 52, "#707888");
    drawPixelText(ctx, "21MH", 6, 70, "#707888");
    drawPixelText(ctx, "1.58", 6, 112, "#707888");
    drawPixelText(ctx, "50OP", 6, 130, "#707888");

    drawPixelText(ctx, "MGRU", 220, 52, "#707888");
    drawPixelText(ctx, "Q106", 220, 70, "#707888");
    drawPixelText(ctx, "160P", 220, 112, "#707888");
    drawPixelText(ctx, "1993", 220, 130, "#707888");

    // Centered 160x128 Canvas Frame at (48, 32)
    const fx = 48;
    const fy = 32;
    ctx.strokeStyle = "#404050";
    ctx.lineWidth = 1;
    ctx.strokeRect(fx - 1.5, fy - 1.5, CANVAS_W + 3, CANVAS_H + 3);

    // Gold corner brackets matching real SNES ROM
    ctx.fillStyle = "#f8c848";
    // Top-left
    ctx.fillRect(fx - 3, fy - 3, 5, 1);
    ctx.fillRect(fx - 3, fy - 3, 1, 5);
    // Top-right
    ctx.fillRect(fx + CANVAS_W - 2, fy - 3, 5, 1);
    ctx.fillRect(fx + CANVAS_W + 2, fy - 3, 1, 5);
    // Bottom-left
    ctx.fillRect(fx - 3, fy + CANVAS_H + 2, 5, 1);
    ctx.fillRect(fx - 3, fy + CANVAS_H - 2, 1, 5);
    // Bottom-right
    ctx.fillRect(fx + CANVAS_W - 2, fy + CANVAS_H + 2, 5, 1);
    ctx.fillRect(fx + CANVAS_W + 2, fy + CANVAS_H - 2, 1, 5);

    ctx.drawImage(fbCanvas, fx, fy);

    // Live Glowing Turtle Cursor
    if (showCursor) {
      drawPixelTurtle(
        ctx,
        fx + st.lastResult.px,
        fy + st.lastResult.py,
        st.lastResult.finalAng,
        nowTs
      );
    }

    // Bottom Syntax-Colored Bytecode Listing (3 rows or compact bar via X)
    const activeProg = st.phase === "llm" ? st.llmSession.prog : st.prog;
    const activePc =
      st.phase === "llm"
        ? activeProg.length - 1
        : st.vmStep > 0 && st.vmStep <= st.fullTrace.length
        ? st.fullTrace[st.vmStep - 1].pc
        : -1;

    drawMiniTurtleIcon(ctx, 5, 166);
    if (st.showFullCode) {
      // 3-row syntax-colored window keeping activePc visible
      const maxCols = 39; // chars per row (x=16..250 -> 39*6 = 234px)
      const rows = ["", "", ""];
      // Pack tokens into rows with metadata
      const rowTokens = [[], [], []];
      // If program overflows 3 rows, slide window start near activePc
      let startPc = 0;
      if (activePc > 18) startPc = Math.max(0, Math.min(activeProg.length - 15, activePc - 10));

      let r = 0;
      let col = 0;
      for (let pc = startPc; pc < activeProg.length && r < 3; pc++) {
        const txt = OP_HUD_NAMES[activeProg[pc]];
        const need = txt.length + (col > 0 ? 1 : 0);
        if (col + need > maxCols) {
          r++;
          col = 0;
          if (r >= 3) break;
        }
        if (col > 0) col += 1;
        rowTokens[r].push({ pc, op: activeProg[pc], txt, x: 16 + col * 6 });
        col += txt.length;
      }

      for (let rowIdx = 0; rowIdx < 3; rowIdx++) {
        const y = 166 + rowIdx * 10;
        for (const t of rowTokens[rowIdx]) {
          const isAct = t.pc === activePc;
          const cat = opCategory(t.op);
          let colHex = "#f8f8f8";
          if (isAct) colHex = "#20e8f8";
          else if (cat === "color") colHex = "#38d058";
          else if (cat === "loop") colHex = "#f8c848";
          else if (cat === "stack") colHex = "#a5b4fc";
          drawPixelText(
            ctx,
            t.txt,
            t.x,
            y,
            colHex,
            isAct ? "rgba(32, 232, 248, 0.22)" : null
          );
        }
      }
      void rows;
    } else {
      // Compact active-opcode status bar
      const opName = activePc >= 0 && activeProg[activePc] !== undefined ? OP_NAMES[activeProg[activePc]] : "READY";
      drawPixelText(ctx, `PC:${String(Math.max(0, activePc)).padStart(2, "0")}`, 16, 174, "#707888");
      drawPixelText(ctx, opName, 56, 174, "#20e8f8", "rgba(32, 232, 248, 0.2)");
      drawPixelText(
        ctx,
        `XY:(${String(st.lastResult.px).padStart(3, " ")},${String(st.lastResult.py).padStart(3, " ")})`,
        118,
        174,
        "#f8c848"
      );
      drawPixelText(ctx, `SP:${st.lastResult.finalSp}`, 214, 174, "#a5b4fc");
    }

    // Telemetry Row
    const llmSec = (st.llmElapsedMs / 1000).toFixed(2);
    const opLen = String(activeProg.length).padStart(2, "0");
    const stepStr = String(st.vmStep).padStart(3, "0");
    drawPixelText(ctx, `LLM:${llmSec}S`, 8, 200, "#98a2b3");
    drawPixelText(ctx, `OP:${opLen}`, 76, 200, "#f8f8f8");
    drawPixelText(ctx, `ST:${stepStr}`, 116, 200, "#f8f8f8");

    const badgeText =
      st.phase === "llm"
        ? "WRITING"
        : st.phase === "sketch"
        ? "SKETCH!"
        : st.phase === "scrub"
        ? "SCRUB"
        : "READY!";
    const badgeColor =
      st.phase === "llm" ? "#20e8f8" : st.phase === "scrub" ? "#f8c848" : "#38d058";
    drawPixelText(ctx, badgeText, 196, 200, badgeColor);

    // Controls Hint Row
    drawPixelText(ctx, "A:NEW L/R:ART <>:SD X:ASM Y:REP", 8, 212, "#6b768b");
  }

  // ---- Main Animation Loop ----
  function tick(ts) {
    const dt = st.lastTs ? Math.min(80, ts - st.lastTs) : 16;
    st.lastTs = ts;

    let dirty = false;

    if (st.model && st.phase === "llm") {
      st.llmAccumMs += dt;
      st.llmElapsedMs += dt;
      // ~95ms per token matches authentic 21.47 MHz GSU-2 token streaming cadence
      while (st.llmAccumMs >= 95 && !st.llmSession.done) {
        st.llmAccumMs -= 95;
        stepLlmSession(st.llmSession);
        rebuildBytecodeChips();
        dirty = true;
      }
      if (st.llmSession.done) {
        finishLlmAndStartSketch();
        dirty = true;
      } else if (dirty) {
        evaluateCurrentStep();
      }
    } else if (st.model && st.phase === "sketch") {
      st.sketchAccumMs += dt;
      // Advance until next visible draw stroke (~90ms per stroke, brisk for loops)
      const strokeDelay = st.fullTrace.length > 90 ? 38 : 90;
      if (st.sketchAccumMs >= strokeDelay) {
        st.sketchAccumMs = 0;
        let stepped = 0;
        while (st.vmStep < st.fullTrace.length) {
          const nextEntry = st.fullTrace[st.vmStep];
          st.vmStep += 1;
          stepped += 1;
          if (isVisibleDrawOp(nextEntry.op) || stepped >= 6) break;
        }
        if (st.vmStep >= st.fullTrace.length) {
          st.phase = "done";
        }
        evaluateCurrentStep();
        dirty = true;
      } else {
        // Keep turtle cursor pulsing smoothly
        dirty = true;
      }
    } else if (st.model && st.phase === "scrub") {
      dirty = true;
    }

    if (dirty) {
      renderScreen(ts);
    }

    requestAnimationFrame(tick);
  }

  // ---- Tactile Button Flash Helper ----
  function flashBtn(el) {
    if (!el) return;
    el.classList.add("pressed");
    setTimeout(() => el.classList.remove("pressed"), 120);
  }

  // ---- Control Actions ----
  function actionNewArt() {
    flashBtn(dom.padA);
    startProgram(st.promptId, (st.seed + 257) & 0xffff);
  }

  function actionPrevPrompt() {
    flashBtn(dom.padL);
    const next = (st.promptId + PROMPT_META.length - 1) % PROMPT_META.length;
    startProgram(next, PROMPT_META[next].defaultSeed);
  }

  function actionNextPrompt(btnEl = dom.padR) {
    flashBtn(btnEl);
    const next = (st.promptId + 1) % PROMPT_META.length;
    startProgram(next, PROMPT_META[next].defaultSeed);
  }

  function actionSeedDelta(delta, btnEl) {
    flashBtn(btnEl);
    startProgram(st.promptId, (st.seed + delta) & 0xffff);
  }

  function actionResetSeed() {
    flashBtn(dom.padB);
    startProgram(st.promptId, PROMPT_META[st.promptId].defaultSeed);
  }

  function actionToggleCodeHud() {
    flashBtn(dom.padX);
    st.showFullCode = !st.showFullCode;
    syncModeButtons();
    renderScreen(performance.now());
  }

  function actionReplay() {
    flashBtn(dom.padY);
    replayCurrentProgram();
  }

  function actionTogglePace(forceReal = null) {
    flashBtn(dom.padStart);
    st.realPace = forceReal === null ? !st.realPace : Boolean(forceReal);
    syncModeButtons();
    if (!st.realPace) {
      if (st.phase === "llm") {
        while (!st.llmSession.done) stepLlmSession(st.llmSession);
        st.llmElapsedMs = Math.round(st.llmSession.prog.length * 115);
        finishLlmAndStartSketch();
      } else if (st.phase === "sketch") {
        st.vmStep = st.fullTrace.length;
        st.phase = "done";
        evaluateCurrentStep();
      }
    }
    renderScreen(performance.now());
  }

  // Bind Prompt Bar
  promptBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const id = Number(btn.dataset.promptId);
      startProgram(id, PROMPT_META[id].defaultSeed);
    });
  });

  // Bind SNES Controller
  dom.padA.addEventListener("click", actionNewArt);
  dom.padB.addEventListener("click", actionResetSeed);
  dom.padX.addEventListener("click", actionToggleCodeHud);
  dom.padY.addEventListener("click", actionReplay);
  dom.padL.addEventListener("click", actionPrevPrompt);
  dom.padR.addEventListener("click", () => actionNextPrompt(dom.padR));
  dom.padSelect.addEventListener("click", () => actionNextPrompt(dom.padSelect));
  dom.padStart.addEventListener("click", () => actionTogglePace());
  dom.padLeft.addEventListener("click", () => actionSeedDelta(-1, dom.padLeft));
  dom.padRight.addEventListener("click", () => actionSeedDelta(1, dom.padRight));
  dom.padUp.addEventListener("click", () => actionSeedDelta(16, dom.padUp));
  dom.padDown.addEventListener("click", () => actionSeedDelta(-16, dom.padDown));

  // Display Bar
  dom.btnPaceReal.addEventListener("click", () => actionTogglePace(true));
  dom.btnPaceInstant.addEventListener("click", () => actionTogglePace(false));
  dom.btnViewHud.addEventListener("click", () => {
    st.hudMode = true;
    syncModeButtons();
    renderScreen(performance.now());
  });
  dom.btnViewRaw.addEventListener("click", () => {
    st.hudMode = false;
    syncModeButtons();
    renderScreen(performance.now());
  });
  dom.btnCrt.addEventListener("click", () => {
    st.crtOn = !st.crtOn;
    syncModeButtons();
  });

  // Scrubber Controls
  dom.scrubber.addEventListener("input", () => {
    if (st.phase === "llm") return;
    st.vmStep = Number(dom.scrubber.value);
    st.phase = st.vmStep >= st.fullTrace.length ? "done" : "scrub";
    evaluateCurrentStep();
    renderScreen(performance.now());
  });

  dom.btnScrubPlay.addEventListener("click", () => {
    if (st.phase === "llm") return;
    if (st.phase === "sketch") {
      st.phase = "scrub";
      evaluateCurrentStep();
      renderScreen(performance.now());
    } else {
      if (st.vmStep >= st.fullTrace.length) st.vmStep = 0;
      st.phase = "sketch";
      st.sketchAccumMs = 0;
      evaluateCurrentStep();
      renderScreen(performance.now());
    }
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (e.target && (e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA")) return;
    const k = e.key.toLowerCase();
    if (k === "a" || e.key === "Enter") {
      e.preventDefault();
      actionNewArt();
    } else if (k === "y" || k === "r") {
      e.preventDefault();
      actionReplay();
    } else if (k === "x") {
      e.preventDefault();
      actionToggleCodeHud();
    } else if (k === "b") {
      e.preventDefault();
      actionResetSeed();
    } else if (k === "q") {
      e.preventDefault();
      actionPrevPrompt();
    } else if (k === "e") {
      e.preventDefault();
      actionNextPrompt(dom.padR);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      actionSeedDelta(-1, dom.padLeft);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      actionSeedDelta(1, dom.padRight);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      actionSeedDelta(16, dom.padUp);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      actionSeedDelta(-16, dom.padDown);
    } else if (e.key === " ") {
      e.preventDefault();
      actionTogglePace();
    } else if (k >= "1" && k <= "6") {
      const idx = Number(k) - 1;
      startProgram(idx, PROMPT_META[idx].defaultSeed);
    }
  });

  // Architecture Tabs [ Visual Pipeline | Inside the Assembly ]
  function setArchTab(tabName) {
    const isVisual = tabName === "visual";
    dom.archTabs.forEach((btn) => {
      const on = btn.dataset.archTab === tabName;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", String(on));
    });
    dom.panelVisual.hidden = !isVisual;
    dom.panelAssembly.hidden = isVisual;
    explainer.setVisible(isVisual);
    codeTour.setVisible(!isVisual);
  }

  dom.archTabs.forEach((btn) => {
    btn.addEventListener("click", () => setArchTab(btn.dataset.archTab));
  });

  syncModeButtons();

  // Load real trained weights directly in the browser
  try {
    const resp = await fetch("./ml/out/turtle_llm.bin");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const ab = await resp.arrayBuffer();
    st.model = unpackModel(ab);
    dom.loading.classList.add("hidden");

    explainer.setModel(st.model);
    codeTour.setModel(st.model);

    // Boot straight into Castle sketching stroke-by-stroke so the screen is immediately alive!
    startProgram(0, 0, { skipLlmStream: true });
    requestAnimationFrame(tick);
  } catch (err) {
    dom.loading.textContent = `Could not load turtle_llm.bin (${err.message})`;
  }
}

main();
