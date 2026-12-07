/**
 * Main interactive controller for SNES SuperFX AI Turtle v3 (1,280-Combo Conceptual Fusion).
 *
 * Runs the integer 1.58-bit MinGRU fusion LLM + 56-opcode Q10.6 Turtle VM
 * directly on ml/out/turtle_llm.bin with:
 * - Natural free-text fusion prompt bar + compact 4-slot (Subject, Element, Form, Accent) composer
 * - Live [OOD] Unseen Fusion badge backed by OOD_MASK + one-tap Try Unseen [OOD] showcase cycler
 * - Authentic 256x224 SNES Mode 3 + 4-slot fusion BG2 HUD + live 8-color Elemental strip
 * - Glowing 8-direction pixel-art turtle cursor + MIRROR_X symmetry indicator
 * - Interactive Bytecode Step Scrubber (all 56 opcodes) + [ Visual Pipeline | Inside the Assembly ]
 */

import {
  CANVAS_W,
  CANVAS_H,
  MAX_VM_STEPS,
  N_SUBJECTS,
  N_ELEMENTS,
  SUBJECT_NAMES,
  SUBJECT_LABELS,
  ELEMENT_NAMES,
  ELEMENT_LABELS,
  FORM_NAMES,
  FORM_HUD_NAMES,
  FORM_LABELS,
  ACCENT_NAMES,
  ACCENT_LABELS,
  ELEMENT_COLOR_ROLES,
  OP_NAMES,
  OP_HUD_NAMES,
  opCategory,
  isVisibleDrawOp,
  isOodPrompt,
  parseFreeTextPrompt,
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
  "·": [0x00, 0x00, 0x00, 0x04, 0x00, 0x00, 0x00],
  "-": [0x00, 0x00, 0x00, 0x1f, 0x00, 0x00, 0x00],
  "+": [0x00, 0x04, 0x04, 0x1f, 0x04, 0x04, 0x00],
  "/": [0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10],
  "[": [0x0e, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0e],
  "]": [0x0e, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0e],
  "(": [0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02],
  ")": [0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08],
  ",": [0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x08],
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

// 8-direction pixel-art glowing turtle cursor
function drawPixelTurtle(ctx, ox, oy, ang, pulsePhase) {
  const dir8 = Math.round(((ang % 24) / 24) * 8) % 8;
  const dirVecs = [
    [0, -1], [1, -1], [1, 0], [1, 1],
    [0, 1], [-1, 1], [-1, 0], [-1, -1],
  ];
  const [hx, hy] = dirVecs[dir8];
  const glow = 0.28 + 0.18 * Math.sin(pulsePhase * 0.008);

  ctx.fillStyle = `rgba(32, 232, 248, ${glow.toFixed(2)})`;
  ctx.fillRect(ox - 5, oy - 4, 11, 9);
  ctx.fillRect(ox - 4, oy - 5, 9, 11);

  ctx.fillStyle = "#22a06b";
  ctx.fillRect(ox - 4, oy - 3, 2, 2);
  ctx.fillRect(ox + 3, oy - 3, 2, 2);
  ctx.fillRect(ox - 4, oy + 2, 2, 2);
  ctx.fillRect(ox + 3, oy + 2, 2, 2);

  ctx.fillStyle = "#34d399";
  ctx.fillRect(ox - 3, oy - 2, 7, 5);
  ctx.fillRect(ox - 2, oy - 3, 5, 7);

  ctx.fillStyle = "#a7f3d0";
  ctx.fillRect(ox - 1, oy - 1, 3, 3);
  ctx.fillStyle = "#10b981";
  ctx.fillRect(ox, oy, 1, 1);

  const headX = ox + hx * 4;
  const headY = oy + hy * 4;
  ctx.fillStyle = "#f2c14e";
  ctx.fillRect(headX - 1, headY - 1, 3, 3);
  ctx.fillStyle = "#ffffff";
  ctx.fillRect(headX, headY, 1, 1);
}

// Subtle mirror echo marker at (160 - px, py) when MIRROR_X is active
function drawMirrorGhost(ctx, mx, my, pulsePhase) {
  const alpha = 0.35 + 0.25 * Math.sin(pulsePhase * 0.01);
  ctx.fillStyle = `rgba(242, 193, 78, ${alpha.toFixed(2)})`;
  ctx.fillRect(mx - 2, my - 2, 5, 5);
  ctx.fillStyle = "#fff7d6";
  ctx.fillRect(mx, my, 1, 1);
}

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
    // Free-text prompt & 4-slot fusion composer
    promptForm: document.getElementById("fusion-prompt-form"),
    promptInput: document.getElementById("fusion-prompt-input"),
    promptHint: document.getElementById("fusion-prompt-hint"),
    slotSubj: document.getElementById("slot-subj"),
    slotElem: document.getElementById("slot-elem"),
    slotForm: document.getElementById("slot-form"),
    slotAcc: document.getElementById("slot-acc"),
    oodBadge: document.getElementById("ood-badge"),
    oodTag: document.getElementById("ood-tag"),
    oodNote: document.getElementById("ood-note"),
    btnTryOod: document.getElementById("btn-try-ood"),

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
    vmMirrorPill: document.getElementById("vm-mirror-pill"),
    vmStackSlots: document.getElementById("vm-stack-slots"),
    vmLoopPill: document.getElementById("vm-loop-pill"),

    // Palette Inspector
    paletteTitle: document.getElementById("palette-title"),
    paletteSubtitle: document.getElementById("palette-subtitle"),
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

  const fbCanvas = document.createElement("canvas");
  fbCanvas.width = CANVAS_W;
  fbCanvas.height = CANVAS_H;
  const fbCtx = fbCanvas.getContext("2d");
  const fbImg = fbCtx.createImageData(CANVAS_W, CANVAS_H);

  const explainer = createTurtleExplainer();
  const codeTour = createTurtleCodeTour(dom.codeTourRoot);

  const st = {
    model: null,
    // Default flagship OOD fusion: CAT + ICE · CHIBI · SHARDS (seed 0)
    subjId: 0,
    elemId: 1,
    formId: 1,
    accId: 2,
    seed: 0,
    oodCycleIdx: 0,

    // Mode toggles
    realPace: true,
    hudMode: true,
    crtOn: false,
    showFullCode: true,

    // Runtime phase: "llm" | "sketch" | "done" | "scrub"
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

  // Populate the 4-slot <select> dropdowns
  function populateSelect(el, labels) {
    el.innerHTML = labels
      .map((lbl, idx) => `<option value="${idx}">${lbl}</option>`)
      .join("");
  }
  populateSelect(dom.slotSubj, SUBJECT_LABELS);
  populateSelect(dom.slotElem, ELEMENT_LABELS);
  populateSelect(dom.slotForm, FORM_LABELS);
  populateSelect(dom.slotAcc, ACCENT_LABELS);

  function syncComposerControls() {
    dom.slotSubj.value = String(st.subjId);
    dom.slotElem.value = String(st.elemId);
    dom.slotForm.value = String(st.formId);
    dom.slotAcc.value = String(st.accId);

    const ood = isOodPrompt(st.model, st.subjId, st.elemId, st.formId, st.accId);
    dom.oodBadge.classList.toggle("is-ood", ood);
    dom.oodBadge.classList.toggle("is-seen", !ood);
    if (ood) {
      dom.oodTag.textContent = "[OOD] Unseen Fusion";
      dom.oodNote.textContent = "Held out from training";
      dom.oodBadge.title = "This subject + element pair was held out from training";
    } else {
      dom.oodTag.textContent = "Trained Pair";
      dom.oodNote.textContent = "Seen during training";
      dom.oodBadge.title = "This subject + element pair appeared in training";
    }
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
    const elemId = st.elemId;
    const palHex = st.model.palettesHex[elemId];
    const roles = ELEMENT_COLOR_ROLES[elemId];
    const indices = [7, 8, 9, 10, 11, 12, 13, 14, 15];

    if (dom.paletteTitle) {
      dom.paletteTitle.textContent = `${ELEMENT_LABELS[elemId]} Palette`;
    }
    if (dom.paletteSubtitle) {
      dom.paletteSubtitle.textContent = `Sky + 8 ${ELEMENT_LABELS[elemId]} Colors`;
    }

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
    const bgr = st.model.palettes[st.elemId][idx];
    const hex = bgr555ToHex(bgr);
    const roles = ELEMENT_COLOR_ROLES[st.elemId];
    const roleName = idx === 7 ? "Sky Backdrop" : `COL_${idx - 8} · ${roles[idx - 8]}`;
    dom.paletteReadout.innerHTML = `
      <span class="vm-swatch" style="background:${hex}"></span>
      <strong>${roleName}</strong>
      <span class="gold">${hex}</span>
      <span>BGR555 $${bgr.toString(16).toUpperCase().padStart(4, "0")}</span>
    `;
  }

  function hidePromptHint() {
    if (dom.promptHint) {
      dom.promptHint.hidden = true;
      dom.promptHint.textContent = "";
    }
  }

  function showPromptHint(msg) {
    if (dom.promptHint) {
      dom.promptHint.textContent = msg;
      dom.promptHint.hidden = false;
    }
  }

  // ---- Start Generation (Streamed or Instant) ----
  function startFusion(subjId, elemId, formId, accId, seed, opts = {}) {
    const { skipLlmStream = false } = opts;
    if (!st.model) return;

    st.subjId = ((subjId % N_SUBJECTS) + N_SUBJECTS) % N_SUBJECTS;
    st.elemId = ((elemId % N_ELEMENTS) + N_ELEMENTS) % N_ELEMENTS;
    st.formId = ((formId % 4) + 4) % 4;
    st.accId = ((accId % 4) + 4) % 4;
    st.seed = seed & 0xffff;

    syncComposerControls();
    renderPalettePanel();

    st.llmSession = createLlmSession(st.model, st.subjId, st.elemId, st.formId, st.accId, st.seed);
    st.llmAccumMs = 0;
    st.llmElapsedMs = 0;
    st.prog = [];
    st.fullTrace = [];
    st.vmStep = 0;
    st.sketchAccumMs = 0;

    if (!st.realPace || skipLlmStream) {
      while (!st.llmSession.done) {
        stepLlmSession(st.llmSession);
      }
      st.prog = st.llmSession.prog.slice();
      // Authentic 21.47 MHz GSU-2 cadence (~132ms/step incl. 3 prefill passes)
      st.llmElapsedMs = Math.round((st.prog.length + 3) * 132);
      const full = executeTurtle(st.prog, st.model.dxQ6, st.model.dyQ6, MAX_VM_STEPS, true);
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
    const full = executeTurtle(st.prog, st.model.dxQ6, st.model.dyQ6, MAX_VM_STEPS, true);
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
      st.llmElapsedMs = Math.round((st.llmSession.prog.length + 3) * 132);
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
          st.llmElapsedMs = Math.round((st.llmSession.prog.length + 3) * 132);
          finishLlmAndStartSketch();
        }
        const targetPc = Number(btn.dataset.opPc);
        const matchingSteps = [];
        for (let i = 0; i < st.fullTrace.length; i++) {
          if (st.fullTrace[i].pc === targetPc) matchingSteps.push(i + 1);
        }
        if (matchingSteps.length > 0) {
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

    const total = st.fullTrace.length;
    dom.scrubber.max = String(Math.max(1, total));
    dom.scrubber.value = String(Math.min(st.vmStep, total));
    dom.scrubber.disabled = st.phase === "llm";

    if (st.phase === "llm") {
      const ph = st.llmSession.prefillPhase;
      if (ph < 3) {
        const slotNames = [
          SUBJECT_NAMES[st.subjId],
          ELEMENT_NAMES[st.elemId],
          FORM_NAMES[st.formId],
        ];
        dom.scrubBadge.textContent = `Prefill ${ph + 1}/3 · ${slotNames[ph]}`;
      } else {
        dom.scrubBadge.textContent = `Writing ${st.llmSession.prog.length} B…`;
      }
    } else {
      dom.scrubBadge.textContent = `Step ${st.vmStep} / ${total}`;
    }

    const isSketching = st.phase === "sketch";
    dom.btnScrubPlay.classList.toggle("active", isSketching);
    dom.btnScrubPlay.setAttribute("aria-pressed", String(isSketching));
    dom.btnScrubPlay.innerHTML = isSketching
      ? `<span aria-hidden="true">❚❚</span><span>Pause</span>`
      : `<span aria-hidden="true">▶</span><span>Sketch</span>`;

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

    const deg = res.finalAng * 15;
    const arrow = COMPASS_ARROWS[res.finalAng] || "↑";
    const palHex = st.model.palettesHex[st.elemId];
    const colHex = palHex[8 + res.finalCol];
    const roleName = ELEMENT_COLOR_ROLES[st.elemId][res.finalCol];

    dom.vmPos.textContent = `(${res.px}, ${res.py})`;
    dom.vmHeading.textContent = `${deg}° · ${arrow}`;
    dom.vmColorSwatch.style.background = colHex;
    dom.vmColorName.textContent = roleName;
    dom.vmColorName.parentElement.title = `COL_${res.finalCol} · ${roleName} (${colHex})`;

    // MIRROR_X live indicator
    if (dom.vmMirrorPill) {
      const mirOn = res.finalMirrorX === 1;
      dom.vmMirrorPill.textContent = mirOn ? "ON · 160-x" : "OFF";
      dom.vmMirrorPill.classList.toggle("is-on", mirOn);
    }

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

    if (res.loopActive) {
      const pass = res.loopTotal - res.loopRem + 1;
      dom.vmLoopPill.textContent = `REP_${res.loopTotal} · pass ${pass}/${res.loopTotal}`;
      dom.vmLoopPill.classList.add("active");
    } else {
      dom.vmLoopPill.textContent = "Idle";
      dom.vmLoopPill.classList.remove("active");
    }
  }

  // ---- Authentic 256x224 SNES Mode 3 + 4-Slot Fusion BG2 HUD Renderer ----
  function renderScreen(nowTs) {
    if (!st.model || !st.lastResult) return;
    const palRgb = st.model.palettesRgb[st.elemId];
    const palHex = st.model.palettesHex[st.elemId];
    renderFbToImageData(st.lastResult.fb, palRgb, fbImg);
    fbCtx.putImageData(fbImg, 0, 0);

    const showCursor =
      st.phase === "sketch" ||
      (st.phase === "scrub" && st.vmStep > 0 && st.vmStep < st.fullTrace.length);

    if (!st.hudMode) {
      ctx.drawImage(fbCanvas, 0, 0);
      if (showCursor) {
        if (st.lastResult.finalMirrorX) {
          drawMirrorGhost(ctx, CANVAS_W - st.lastResult.px, st.lastResult.py, nowTs);
        }
        drawPixelTurtle(ctx, st.lastResult.px, st.lastResult.py, st.lastResult.finalAng, nowTs);
      }
      return;
    }

    // 256x224 Full SNES Mode 3 + BG2 Fusion HUD (matching real v3 ROM layout!)
    ctx.fillStyle = "#080a10";
    ctx.fillRect(0, 0, 256, 224);

    // Row 0: Title Bar
    drawMiniTurtleIcon(ctx, 6, 3);
    drawPixelText(ctx, "SUPER FX2 // AI TURTLE", 42, 3, "#f8c848");
    drawPixelText(ctx, "+", 244, 3, "#f8c848");

    // Row 1: 4-Slot Conceptual Fusion Header + [OOD] Badge
    const subjStr = SUBJECT_NAMES[st.subjId];
    const elemStr = ELEMENT_NAMES[st.elemId];
    const formStr = FORM_HUD_NAMES[st.formId];
    const accStr = ACCENT_NAMES[st.accId];
    const isOod = isOodPrompt(st.model, st.subjId, st.elemId, st.formId, st.accId);

    let hx = 4;
    const hy = 15;
    drawPixelText(ctx, subjStr, hx, hy, "#f8c848", "rgba(248, 200, 72, 0.16)");
    hx += subjStr.length * 6 + 3;
    drawPixelText(ctx, "+", hx, hy, "#20e8f8");
    hx += 8;
    drawPixelText(ctx, elemStr, hx, hy, "#f8f8f8");
    hx += elemStr.length * 6 + 3;
    drawPixelText(ctx, "·", hx, hy, "#707888");
    hx += 7;
    drawPixelText(ctx, formStr, hx, hy, "#cbd5e1");
    hx += formStr.length * 6 + 3;
    drawPixelText(ctx, "·", hx, hy, "#707888");
    hx += 7;
    drawPixelText(ctx, accStr, hx, hy, "#cbd5e1");

    if (isOod) {
      drawPixelText(ctx, "[OOD]", 222, hy, "#20e8f8", "rgba(32, 232, 248, 0.18)");
    }

    // Left Margin: VM Step Gauge + SEED + Status
    drawPixelText(ctx, "VM", 14, 36, "#707888");
    const totalSteps = Math.max(1, st.fullTrace.length);
    const fillSegs =
      st.phase === "llm"
        ? Math.min(12, Math.round((st.llmSession.prog.length / 64) * 12))
        : Math.round((st.vmStep / totalSteps) * 12);
    for (let s = 0; s < 12; s++) {
      const sy = 48 + (11 - s) * 6;
      const lit = s < fillSegs;
      ctx.fillStyle = lit
        ? st.phase === "llm"
          ? "#20e8f8"
          : "#38d058"
        : "#1e2433";
      ctx.fillRect(16, sy, 6, 4);
      if (lit) {
        ctx.fillStyle = "rgba(255,255,255,0.45)";
        ctx.fillRect(17, sy + 1, 2, 1);
      }
    }

    const seedStr = String(st.seed).padStart(4, "0");
    drawPixelText(ctx, "SEED", 8, 130, "#707888");
    drawPixelText(ctx, seedStr, 8, 139, "#f8f8f8");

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
    drawPixelText(ctx, statusTxt, 8, 149, statusCol);

    // Right Margin: Live 8-Color Elemental Palette Strip + MODE
    drawPixelText(ctx, "CL", 226, 36, "#707888");
    for (let c = 0; c < 8; c++) {
      const sy = 48 + c * 9;
      const isPen = st.lastResult.finalCol === c && st.phase !== "llm";
      if (isPen) {
        ctx.fillStyle = "#ffffff";
        ctx.fillRect(226, sy - 1, 10, 9);
      } else {
        ctx.fillStyle = "#2b3245";
        ctx.fillRect(227, sy, 8, 7);
      }
      ctx.fillStyle = palHex[8 + c];
      ctx.fillRect(228, sy + 1, 6, 5);
    }

    const paceTag = st.realPace ? "[ANM]" : "[FST]";
    drawPixelText(ctx, "MODE", 220, 130, "#707888");
    drawPixelText(ctx, paceTag, 218, 140, "#38d058");

    // Small live MIRROR_X indicator on right margin if active
    if (st.lastResult.finalMirrorX) {
      drawPixelText(ctx, "MIRX", 220, 151, "#f8c848");
    }

    // Centered 160x128 Canvas Frame at (48, 30)
    const fx = 48;
    const fy = 30;
    ctx.strokeStyle = "#404050";
    ctx.lineWidth = 1;
    ctx.strokeRect(fx - 1.5, fy - 1.5, CANVAS_W + 3, CANVAS_H + 3);

    // Gold corner brackets
    ctx.fillStyle = "#f8c848";
    ctx.fillRect(fx - 3, fy - 3, 5, 1);
    ctx.fillRect(fx - 3, fy - 3, 1, 5);
    ctx.fillRect(fx + CANVAS_W - 2, fy - 3, 5, 1);
    ctx.fillRect(fx + CANVAS_W + 2, fy - 3, 1, 5);
    ctx.fillRect(fx - 3, fy + CANVAS_H + 2, 5, 1);
    ctx.fillRect(fx - 3, fy + CANVAS_H - 2, 1, 5);
    ctx.fillRect(fx + CANVAS_W - 2, fy + CANVAS_H + 2, 5, 1);
    ctx.fillRect(fx + CANVAS_W + 2, fy + CANVAS_H - 2, 1, 5);

    ctx.drawImage(fbCanvas, fx, fy);

    if (showCursor) {
      if (st.lastResult.finalMirrorX) {
        // Subtle vertical symmetry guide & mirrored ghost cursor
        ctx.fillStyle = "rgba(242, 193, 78, 0.24)";
        for (let gy = 0; gy < CANVAS_H; gy += 4) {
          ctx.fillRect(fx + 80, fy + gy, 1, 2);
        }
        drawMirrorGhost(
          ctx,
          fx + (CANVAS_W - st.lastResult.px),
          fy + st.lastResult.py,
          nowTs
        );
      }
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

    drawMiniTurtleIcon(ctx, 5, 165);
    if (st.showFullCode) {
      const maxCols = 39;
      const rowTokens = [[], [], []];
      let startPc = 0;
      if (activePc > 16) startPc = Math.max(0, Math.min(activeProg.length - 14, activePc - 9));

      let r = 0;
      let col = 0;
      for (let pc = startPc; pc < activeProg.length && r < 3; pc++) {
        const txt = OP_HUD_NAMES[activeProg[pc]] || "NOP";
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
        const y = 165 + rowIdx * 10;
        for (const t of rowTokens[rowIdx]) {
          const isAct = t.pc === activePc;
          const cat = opCategory(t.op);
          let colHex = "#f8f8f8";
          if (isAct) colHex = "#20e8f8";
          else if (cat === "color") colHex = "#38d058";
          else if (cat === "loop" || cat === "mirror" || t.op === 48) colHex = "#f8c848";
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
    } else {
      const opName =
        activePc >= 0 && activeProg[activePc] !== undefined
          ? OP_NAMES[activeProg[activePc]]
          : "READY";
      drawPixelText(ctx, `PC:${String(Math.max(0, activePc)).padStart(2, "0")}`, 16, 173, "#707888");
      drawPixelText(ctx, opName, 54, 173, "#20e8f8", "rgba(32, 232, 248, 0.2)");
      drawPixelText(
        ctx,
        `XY:(${String(st.lastResult.px).padStart(3, " ")},${String(st.lastResult.py).padStart(3, " ")})`,
        122,
        173,
        "#f8c848"
      );
      drawPixelText(
        ctx,
        st.lastResult.finalMirrorX ? "MX:1" : "MX:0",
        216,
        173,
        st.lastResult.finalMirrorX ? "#f8c848" : "#707888"
      );
    }

    // Telemetry Row
    const llmSec = (st.llmElapsedMs / 1000).toFixed(2);
    const opLen = String(activeProg.length).padStart(2, "0");
    const stepStr = String(st.vmStep).padStart(3, "0");
    drawPixelText(ctx, `LLM:${llmSec}S`, 8, 199, "#98a2b3");
    drawPixelText(ctx, `OP:${opLen}`, 76, 199, "#f8f8f8");
    drawPixelText(ctx, `ST:${stepStr}`, 116, 199, "#f8f8f8");

    const badgeText =
      st.phase === "llm"
        ? st.llmSession.prefillPhase < 3
          ? "PREFILL"
          : "WRITING"
        : st.phase === "sketch"
        ? "SKETCH!"
        : st.phase === "scrub"
        ? "SCRUB"
        : "READY!";
    const badgeColor =
      st.phase === "llm" ? "#20e8f8" : st.phase === "scrub" ? "#f8c848" : "#38d058";
    drawPixelText(ctx, badgeText, 196, 199, badgeColor);

    // Controls Hint Row
    drawPixelText(ctx, "A:GO L/R:SUBJ <>:SD SL:OOD X:ASM", 8, 211, "#6b768b");
  }

  // ---- Main Animation Loop ----
  function tick(ts) {
    const dt = st.lastTs ? Math.min(80, ts - st.lastTs) : 16;
    st.lastTs = ts;

    let dirty = false;

    if (st.model && st.phase === "llm") {
      st.llmAccumMs += dt;
      st.llmElapsedMs += dt;
      // ~90ms per step matches authentic 21.47 MHz GSU-2 token streaming cadence
      while (st.llmAccumMs >= 90 && !st.llmSession.done) {
        st.llmAccumMs -= 90;
        const tok = stepLlmSession(st.llmSession);
        if (tok !== null) {
          rebuildBytecodeChips();
        }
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
      const strokeDelay = st.fullTrace.length > 90 ? 38 : 85;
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

  function flashBtn(el) {
    if (!el) return;
    el.classList.add("pressed");
    setTimeout(() => el.classList.remove("pressed"), 120);
  }

  // ---- Control Actions ----
  function actionNewArt() {
    flashBtn(dom.padA);
    hidePromptHint();
    startFusion(st.subjId, st.elemId, st.formId, st.accId, (st.seed + 1) & 0xffff);
  }

  function actionCycleOod(btnEl = dom.btnTryOod) {
    if (!st.model || !st.model.oodShowcase.length) return;
    flashBtn(btnEl);
    hidePromptHint();
    if (dom.promptInput) dom.promptInput.value = "";
    st.oodCycleIdx = (st.oodCycleIdx + 1) % st.model.oodShowcase.length;
    const item = st.model.oodShowcase[st.oodCycleIdx];
    startFusion(item.subjId, item.elemId, item.formId, item.accId, item.seed, {
      skipLlmStream: !st.realPace,
    });
  }

  function actionSubjDelta(delta, btnEl) {
    flashBtn(btnEl);
    hidePromptHint();
    if (dom.promptInput) dom.promptInput.value = "";
    startFusion(st.subjId + delta, st.elemId, st.formId, st.accId, 0);
  }

  function actionElemDelta(delta, btnEl) {
    flashBtn(btnEl);
    hidePromptHint();
    if (dom.promptInput) dom.promptInput.value = "";
    startFusion(st.subjId, st.elemId + delta, st.formId, st.accId, 0);
  }

  function actionSeedDelta(delta, btnEl) {
    flashBtn(btnEl);
    hidePromptHint();
    startFusion(st.subjId, st.elemId, st.formId, st.accId, (st.seed + delta) & 0xffff);
  }

  function actionResetSeed() {
    flashBtn(dom.padB);
    hidePromptHint();
    startFusion(st.subjId, st.elemId, st.formId, st.accId, 0);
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
        st.llmElapsedMs = Math.round((st.llmSession.prog.length + 3) * 132);
        finishLlmAndStartSketch();
      } else if (st.phase === "sketch") {
        st.vmStep = st.fullTrace.length;
        st.phase = "done";
        evaluateCurrentStep();
      }
    }
    renderScreen(performance.now());
  }

  // ---- Free-Text Fusion Prompt Bar ----
  dom.promptForm.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!st.model) return;
    const raw = dom.promptInput.value.trim();
    if (!raw) {
      actionCycleOod(dom.btnTryOod);
      return;
    }
    const parsed = parseFreeTextPrompt(
      raw,
      { subjId: st.subjId, elemId: st.elemId, formId: st.formId, accId: st.accId },
      st.model
    );
    if (!parsed.matched) {
      showPromptHint('Try phrases like "icy cat", "volcanic castle", "floral rocket", "cyber tree", or "cosmic owl".');
      return;
    }
    hidePromptHint();
    // Skip slow prefill stream on prompt submit so the user sees strokes right away!
    startFusion(parsed.subjId, parsed.elemId, parsed.formId, parsed.accId, parsed.seed ?? 0, {
      skipLlmStream: true,
    });
  });

  // ---- 4-Slot Composer Dropdowns ----
  function onSlotChange() {
    hidePromptHint();
    if (dom.promptInput) dom.promptInput.value = "";
    startFusion(
      Number(dom.slotSubj.value),
      Number(dom.slotElem.value),
      Number(dom.slotForm.value),
      Number(dom.slotAcc.value),
      0
    );
  }
  dom.slotSubj.addEventListener("change", onSlotChange);
  dom.slotElem.addEventListener("change", onSlotChange);
  dom.slotForm.addEventListener("change", onSlotChange);
  dom.slotAcc.addEventListener("change", onSlotChange);

  // ---- One-tap Try Unseen [OOD] ----
  dom.btnTryOod.addEventListener("click", () => actionCycleOod(dom.btnTryOod));

  // ---- Bind SNES Controller ----
  dom.padA.addEventListener("click", actionNewArt);
  dom.padB.addEventListener("click", actionResetSeed);
  dom.padX.addEventListener("click", actionToggleCodeHud);
  dom.padY.addEventListener("click", actionReplay);
  dom.padL.addEventListener("click", () => actionSubjDelta(-1, dom.padL));
  dom.padR.addEventListener("click", () => actionSubjDelta(1, dom.padR));
  dom.padSelect.addEventListener("click", () => actionCycleOod(dom.padSelect));
  dom.padStart.addEventListener("click", () => actionTogglePace());
  dom.padLeft.addEventListener("click", () => actionSeedDelta(-1, dom.padLeft));
  dom.padRight.addEventListener("click", () => actionSeedDelta(1, dom.padRight));
  dom.padUp.addEventListener("click", () => actionElemDelta(-1, dom.padUp));
  dom.padDown.addEventListener("click", () => actionElemDelta(1, dom.padDown));

  // ---- Display Bar ----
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

  // ---- Scrubber Controls ----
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

  // ---- Keyboard Shortcuts ----
  window.addEventListener("keydown", (e) => {
    if (
      e.target &&
      (e.target.tagName === "INPUT" ||
        e.target.tagName === "TEXTAREA" ||
        e.target.tagName === "SELECT")
    ) {
      return;
    }
    const k = e.key.toLowerCase();
    if (k === "a") {
      e.preventDefault();
      actionNewArt();
    } else if (k === "o") {
      e.preventDefault();
      actionCycleOod(dom.btnTryOod);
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
      actionSubjDelta(-1, dom.padL);
    } else if (k === "e") {
      e.preventDefault();
      actionSubjDelta(1, dom.padR);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      actionSeedDelta(-1, dom.padLeft);
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      actionSeedDelta(1, dom.padRight);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      actionElemDelta(-1, dom.padUp);
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      actionElemDelta(1, dom.padDown);
    } else if (e.key === " ") {
      e.preventDefault();
      actionTogglePace();
    }
  });

  // ---- Architecture Tabs [ Visual Pipeline | Inside the Assembly ] ----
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

  // ---- Load v3 weights directly in the browser ----
  try {
    const resp = await fetch("./ml/out/turtle_llm.bin");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const ab = await resp.arrayBuffer();
    st.model = unpackModel(ab);
    dom.loading.classList.add("hidden");

    explainer.setModel(st.model);
    codeTour.setModel(st.model);

    // Boot straight into showcase #0 (CAT + ICE · CHIBI · SHARDS) sketching live!
    const first = st.model.oodShowcase[0] || {
      subjId: 0,
      elemId: 1,
      formId: 1,
      accId: 2,
      seed: 0,
    };
    st.oodCycleIdx = 0;
    startFusion(first.subjId, first.elemId, first.formId, first.accId, first.seed, {
      skipLlmStream: true,
    });
    requestAnimationFrame(tick);
  } catch (err) {
    dom.loading.textContent = `Could not load turtle_llm.bin (${err.message})`;
  }
}

main();
