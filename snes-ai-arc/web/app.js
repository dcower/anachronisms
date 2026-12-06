/**
 * SNES AI ARC — Interactive Handheld Mini-ARC Deck & Best-of-12 Execution-Verified Search UI.
 */

import {
  OP_NAMES,
  OP_META,
  OP_HALT,
  ARC_PALETTE,
  CUSTOM_TEMPLATES,
  loadArcModel,
  runVmSteps,
  buildTemplatePuzzle,
} from "./arc_engine.js";
import { createArcExplainer } from "./explainer.js";
import { createArcCodeTour } from "./code_tour.js";

const EDITABLE_GRIDS = ["ex1In", "ex1Out", "ex2In", "ex2Out", "testIn"];
const GRID_LABELS = {
  ex1In: "DEMO 1 IN",
  ex1Out: "DEMO 1 OUT",
  ex2In: "DEMO 2 IN",
  ex2Out: "DEMO 2 OUT",
  testIn: "TEST IN",
};

const dom = {
  puzzleSelect: document.getElementById("puzzle-select"),
  btnEditMode: document.getElementById("btn-edit-mode"),
  btnSolveNow: document.getElementById("btn-solve-now"),
  editorBar: document.getElementById("editor-bar"),
  editorHintLbl: document.getElementById("editor-hint-lbl"),
  brushBtns: document.querySelectorAll(".brush-btn"),
  btnCustomTmpl: document.getElementById("btn-custom-tmpl"),
  btnClearGrid: document.getElementById("btn-clear-grid"),

  arcScreen: document.getElementById("arc-screen"),
  loadingOverlay: document.getElementById("loading-overlay"),
  hudPuzName: document.getElementById("hud-puz-name"),
  hudStatusBadge: document.getElementById("hud-status-badge"),
  scoreEx1: document.getElementById("score-ex1"),
  scoreEx2: document.getElementById("score-ex2"),
  scoreTest: document.getElementById("score-test"),
  lblTestOut: document.getElementById("lbl-testOut"),
  hudCodePrefix: document.getElementById("hud-code-prefix"),
  hudCodeOps: document.getElementById("hud-code-ops"),

  grids: {
    ex1In: document.getElementById("grid-ex1In"),
    ex1Out: document.getElementById("grid-ex1Out"),
    ex2In: document.getElementById("grid-ex2In"),
    ex2Out: document.getElementById("grid-ex2Out"),
    testIn: document.getElementById("grid-testIn"),
    testOut: document.getElementById("grid-testOut"),
  },
  gridCols: {
    ex1In: document.querySelector('.arc-grid-col[data-grid-key="ex1In"]'),
    ex1Out: document.querySelector('.arc-grid-col[data-grid-key="ex1Out"]'),
    ex2In: document.querySelector('.arc-grid-col[data-grid-key="ex2In"]'),
    ex2Out: document.querySelector('.arc-grid-col[data-grid-key="ex2Out"]'),
    testIn: document.querySelector('.arc-grid-col[data-grid-key="testIn"]'),
  },

  // Controller buttons
  padL: document.getElementById("pad-l"),
  padR: document.getElementById("pad-r"),
  lblPadL: document.getElementById("lbl-pad-l"),
  lblPadR: document.getElementById("lbl-pad-r"),
  padUp: document.getElementById("pad-up"),
  padDown: document.getElementById("pad-down"),
  padLeft: document.getElementById("pad-left"),
  padRight: document.getElementById("pad-right"),
  padSelect: document.getElementById("pad-select"),
  padStart: document.getElementById("pad-start"),
  padA: document.getElementById("pad-a"),
  padB: document.getElementById("pad-b"),
  padX: document.getElementById("pad-x"),
  padY: document.getElementById("pad-y"),
  padLegend: document.getElementById("pad-legend"),

  // Display bar
  btnPaceAnim: document.getElementById("btn-pace-anim"),
  btnPaceInstant: document.getElementById("btn-pace-instant"),
  btnSeedBump: document.getElementById("btn-seed-bump"),
  hudSeedVal: document.getElementById("hud-seed-val"),
  btnCrtToggle: document.getElementById("btn-crt-toggle"),

  // Trace & stepper
  traceRescuePill: document.getElementById("trace-rescue-pill"),
  traceSummaryText: document.getElementById("trace-summary-text"),
  traceTryCount: document.getElementById("trace-try-count"),
  traceList: document.getElementById("trace-list"),
  stepPanel: document.getElementById("step-panel"),
  stepStrip: document.getElementById("step-strip"),
  btnStepNext: document.getElementById("btn-step-next"),

  // Tabs
  archTabs: document.querySelectorAll(".arch-tab"),
  panelVisual: document.getElementById("arch-panel-visual"),
  panelAssembly: document.getElementById("arch-panel-assembly"),
};

const state = {
  model: null,
  puzIdx: 0, // 0..11 or -1 for custom
  puzzle: null,
  seedU16: 0x1993,
  isCustom: false,
  customTmplIdx: 0,

  // Search state
  animated: true,
  searching: false,
  searchTimer: 0,
  traces: [],
  selectedTryIdx: 0,
  bestTryIdx: 0,
  bestScore: 0,
  solved: false,
  testOut: new Uint8Array(36),

  // Bytecode execution stepping (X button)
  stepMode: false,
  stepFrameIdx: 0,
  stepFrames: [],

  // Live Grid Editor (B button or direct click)
  editMode: false,
  brushColor: 1,
  editGridIdx: 0,
  cursorX: 0,
  cursorY: 0,
  paintingPointer: false,
};

const explainer = createArcExplainer();
const codeTour = createArcCodeTour(document.getElementById("code-tour-root"));

function clonePuzzle(p) {
  return {
    idx: p.idx,
    name: p.name,
    ex1In: Uint8Array.from(p.ex1In),
    ex1Out: Uint8Array.from(p.ex1Out),
    ex2In: Uint8Array.from(p.ex2In),
    ex2Out: Uint8Array.from(p.ex2Out),
    testIn: Uint8Array.from(p.testIn),
    seedU16: p.seedU16,
  };
}

function flashBtn(el) {
  if (!el) return;
  el.classList.add("pressed");
  setTimeout(() => el.classList.remove("pressed"), 140);
}

function stopSearchTimer() {
  if (state.searchTimer) {
    clearTimeout(state.searchTimer);
    state.searchTimer = 0;
  }
  state.searching = false;
}

// ---------------------------------------------------------------------------
// Grid Rendering & Interactive Painting
// ---------------------------------------------------------------------------
function initGridCells() {
  for (const key of [...EDITABLE_GRIDS, "testOut"]) {
    const container = dom.grids[key];
    if (!container) continue;
    container.innerHTML = "";
    const editable = key !== "testOut";
    for (let i = 0; i < 36; i++) {
      const cell = document.createElement("button");
      cell.type = "button";
      cell.className = "arc-cell c0";
      cell.dataset.idx = String(i);
      const x = i % 6;
      const y = Math.floor(i / 6);
      cell.setAttribute("aria-label", `${key} cell ${x},${y}`);
      if (!editable) {
        cell.tabIndex = -1;
      } else {
        cell.addEventListener("pointerdown", (e) => {
          if (e.button === 2) {
            e.preventDefault();
            paintCell(key, i, 0);
            return;
          }
          state.paintingPointer = true;
          const gIdx = EDITABLE_GRIDS.indexOf(key);
          if (gIdx >= 0) state.editGridIdx = gIdx;
          state.cursorX = x;
          state.cursorY = y;
          const curVal = state.puzzle[key][i];
          const nextVal = curVal === state.brushColor ? 0 : state.brushColor;
          paintCell(key, i, nextVal);
        });
        cell.addEventListener("pointerenter", (e) => {
          if (!state.paintingPointer || !(e.buttons & 1)) return;
          paintCell(key, i, state.brushColor);
        });
        cell.addEventListener("contextmenu", (e) => {
          e.preventDefault();
          paintCell(key, i, 0);
        });
      }
      container.appendChild(cell);
    }
  }
  window.addEventListener("pointerup", () => {
    state.paintingPointer = false;
  });
}

function paintCell(gridKey, idx, colorVal) {
  if (!state.puzzle) return;
  stopSearchTimer();
  state.puzzle[gridKey][idx] = colorVal & 3;
  state.isCustom = true;
  state.puzzle.name = "CUSTOM PUZZLE";
  state.stepMode = false;
  if (dom.puzzleSelect) {
    dom.puzzleSelect.value = "custom";
  }
  // Clear stale solved badge so user knows to hit Solve (A)
  state.solved = false;
  renderAll();
  dom.hudStatusBadge.textContent = "EDITED · PRESS SOLVE (A)";
  dom.hudStatusBadge.className = "arc-hud-status is-edit";
}

function renderGrid(key, data, opts = {}) {
  const container = dom.grids[key];
  if (!container || !data) return;
  const cells = container.children;
  const compareTo = opts.compareTo || null;
  const showCursor = Boolean(opts.showCursor);
  const curIdx = state.cursorY * 6 + state.cursorX;

  for (let i = 0; i < 36; i++) {
    const v = data[i] & 3;
    const el = cells[i];
    if (!el) continue;
    let cls = `arc-cell c${v}`;
    if (compareTo && compareTo[i] !== data[i]) {
      cls += " is-mismatch";
    }
    if (showCursor && i === curIdx) {
      cls += " is-cursor";
    }
    if (el.className !== cls) {
      el.className = cls;
    }
  }
}

function getActiveTrace() {
  if (state.traces.length === 0) return null;
  const idx = Math.max(0, Math.min(state.selectedTryIdx, state.traces.length - 1));
  return state.traces[idx];
}

function renderScreen() {
  if (!state.puzzle) return;
  const activeTry = getActiveTrace();
  const activeGridKey = EDITABLE_GRIDS[state.editGridIdx];

  dom.hudPuzName.textContent = state.puzzle.name;
  dom.hudSeedVal.textContent = `0x${(state.seedU16 & 0xffff).toString(16).toUpperCase().padStart(4, "0")}`;

  // Highlight active grid column in edit mode
  for (const key of EDITABLE_GRIDS) {
    const col = dom.gridCols[key];
    if (col) col.classList.toggle("is-editing", state.editMode && key === activeGridKey);
  }

  // Render Demo 1, Demo 2, Test In
  renderGrid("ex1In", state.puzzle.ex1In, {
    showCursor: state.editMode && activeGridKey === "ex1In",
  });
  renderGrid("ex1Out", state.puzzle.ex1Out, {
    compareTo: !state.editMode && activeTry && activeTry.ex1Score < 36 ? activeTry.cur1 : null,
    showCursor: state.editMode && activeGridKey === "ex1Out",
  });
  renderGrid("ex2In", state.puzzle.ex2In, {
    showCursor: state.editMode && activeGridKey === "ex2In",
  });
  renderGrid("ex2Out", state.puzzle.ex2Out, {
    compareTo: !state.editMode && activeTry && activeTry.ex2Score < 36 ? activeTry.cur2 : null,
    showCursor: state.editMode && activeGridKey === "ex2Out",
  });
  renderGrid("testIn", state.puzzle.testIn, {
    showCursor: state.editMode && activeGridKey === "testIn",
  });

  // Render Test Out (either active step frame or active try's testOut)
  let outGrid = state.testOut;
  if (state.stepMode && state.stepFrames.length > 0) {
    const f = state.stepFrames[Math.min(state.stepFrameIdx, state.stepFrames.length - 1)];
    outGrid = f.grid;
    dom.lblTestOut.textContent =
      state.stepFrameIdx === 0 ? "STEP 0" : `AFTER #${state.stepFrameIdx}`;
    dom.scoreTest.textContent =
      state.stepFrameIdx === 0 ? "TEST IN" : f.name;
  } else if (activeTry && activeTry.testOut) {
    outGrid = activeTry.testOut;
    dom.lblTestOut.textContent = "AI OUT";
    dom.scoreTest.textContent =
      activeTry.totalScore === 72
        ? "VERIFIED ✓"
        : `TRY #${activeTry.tryIdx + 1}`;
  } else {
    dom.lblTestOut.textContent = "AI OUT";
    dom.scoreTest.textContent = "AI OUT";
  }
  renderGrid("testOut", outGrid);

  // Demo scores
  if (activeTry) {
    const s1 = activeTry.ex1Score;
    const s2 = activeTry.ex2Score;
    dom.scoreEx1.textContent = s1 === 36 ? "36/36 ✓" : `${s1}/36 ✗`;
    dom.scoreEx1.className = `arc-pair-score ${s1 === 36 ? "is-pass" : "is-fail"}`;
    dom.scoreEx2.textContent = s2 === 36 ? "36/36 ✓" : `${s2}/36 ✗`;
    dom.scoreEx2.className = `arc-pair-score ${s2 === 36 ? "is-pass" : "is-fail"}`;
  } else {
    dom.scoreEx1.textContent = "— / 36";
    dom.scoreEx1.className = "arc-pair-score";
    dom.scoreEx2.textContent = "— / 36";
    dom.scoreEx2.className = "arc-pair-score";
  }

  // HUD status badge
  if (state.editMode) {
    dom.hudStatusBadge.textContent = `EDIT · ${GRID_LABELS[activeGridKey]}`;
    dom.hudStatusBadge.className = "arc-hud-status is-edit";
  } else if (state.searching) {
    dom.hudStatusBadge.textContent = `SEARCHING TRY #${state.traces.length + 1}/12`;
    dom.hudStatusBadge.className = "arc-hud-status is-search";
  } else if (state.stepMode && state.stepFrames.length > 0) {
    const maxStep = state.stepFrames.length - 1;
    dom.hudStatusBadge.textContent = `STEP ${state.stepFrameIdx}/${maxStep}`;
    dom.hudStatusBadge.className = "arc-hud-status is-step";
  } else if (activeTry && activeTry.totalScore === 72) {
    dom.hudStatusBadge.textContent = `SOLVED 72/72 · TRY #${activeTry.tryIdx + 1}`;
    dom.hudStatusBadge.className = "arc-hud-status is-pass";
  } else if (activeTry) {
    dom.hudStatusBadge.textContent = `TRY #${activeTry.tryIdx + 1} · ${activeTry.totalScore}/72`;
    dom.hudStatusBadge.className = "arc-hud-status is-fail";
  }

  // Bytecode strip inside screen
  if (activeTry) {
    const ops = activeTry.prog.filter((o) => o !== OP_HALT);
    dom.hudCodePrefix.textContent = `TRY #${activeTry.tryIdx + 1}`;
    dom.hudCodeOps.innerHTML =
      ops
        .map((op, idx) => {
          const isCur = state.stepMode && idx + 1 === state.stepFrameIdx;
          return `<span class="hud-op-chip cat-${OP_META[op].cat}${isCur ? " is-active-step" : ""}">${OP_NAMES[op]}</span>`;
        })
        .join(`<span class="hud-op-arr">→</span>`) +
      `<span class="hud-op-arr">→</span><span class="hud-op-chip cat-ctrl">HALT</span>`;
  } else {
    dom.hudCodePrefix.textContent = "CODE";
    dom.hudCodeOps.innerHTML = `<span class="hud-op-chip cat-ctrl">READY</span>`;
  }

  // Sync controller active states & labels
  dom.btnEditMode.classList.toggle("active", state.editMode);
  dom.btnEditMode.setAttribute("aria-pressed", String(state.editMode));
  dom.padB.classList.toggle("active", state.editMode);
  dom.padX.classList.toggle("active", state.stepMode);
  dom.editorBar.classList.toggle("is-edit-active", state.editMode);
  dom.editorHintLbl.textContent = state.editMode
    ? `Editing ${GRID_LABELS[activeGridKey]} (${state.cursorX},${state.cursorY}):`
    : "Click any grid cell to paint:";

  dom.lblPadL.textContent = state.editMode ? "Prev Grid" : "Prev Puz";
  dom.lblPadR.textContent = state.editMode ? "Next Grid" : "Next Puz";
  dom.padLegend.innerHTML = state.editMode
    ? `<span><strong>A</strong> Solve</span><span><strong>Y</strong> Paint</span><span><strong>B</strong> Done</span><span><strong>L/R</strong> Grid</span><span><strong>D-Pad</strong> Move</span><span><strong>STA</strong> Clear</span>`
    : `<span><strong>A</strong> Solve</span><span><strong>Y</strong> Step Try</span><span><strong>B</strong> Edit</span><span><strong>X</strong> Step Code</span><span><strong>L/R</strong> Puzzle</span><span><strong>STA</strong> Seed+1</span>`;
}

function renderTracePanel() {
  if (!dom.traceList) return;
  const n = state.traces.length;
  dom.traceTryCount.textContent = `${n} / 12 tries`;

  if (state.searching) {
    dom.traceRescuePill.textContent = "Searching…";
    dom.traceRescuePill.className = "rescue-pill is-search";
    dom.traceSummaryText.textContent = `Testing candidate #${n} on Demo 1 & Demo 2…`;
  } else if (state.solved) {
    if (state.bestTryIdx === 0) {
      dom.traceRescuePill.textContent = "pass@1 · Greedy Solved";
      dom.traceRescuePill.className = "rescue-pill is-pass1";
      dom.traceSummaryText.textContent = "Greedy Try #1 hit 72/72 exact match immediately.";
    } else {
      dom.traceRescuePill.textContent = `pass@${state.bestTryIdx + 1} Search Rescue`;
      dom.traceRescuePill.className = "rescue-pill is-rescue";
      dom.traceSummaryText.textContent = `Try #1 missed (${state.traces[0].totalScore}/72) — on-chip search rescued at Try #${state.bestTryIdx + 1}!`;
    }
  } else if (n > 0) {
    dom.traceRescuePill.textContent = `Best ${state.bestScore}/72`;
    dom.traceRescuePill.className = "rescue-pill is-partial";
    dom.traceSummaryText.textContent = `Exhausted 12 tries · closest candidate was Try #${state.bestTryIdx + 1} (${state.bestScore}/72).`;
  } else {
    dom.traceRescuePill.textContent = "Ready";
    dom.traceRescuePill.className = "rescue-pill";
    dom.traceSummaryText.textContent = "Press Solve (A) to run Best-of-12 search.";
  }

  dom.traceList.innerHTML = state.traces
    .map((tr, idx) => {
      const pass = tr.totalScore === 72;
      const isSelected = idx === state.selectedTryIdx;
      const isBest = idx === state.bestTryIdx;
      const ops = tr.prog
        .filter((o) => o !== OP_HALT)
        .map((o) => `<span class="op-pill cat-${OP_META[o].cat}">${OP_NAMES[o]}</span>`)
        .join(`<span class="tr-arr">→</span>`);

      const d1Cls = tr.ex1Score === 36 ? "is-ok" : "is-bad";
      const d2Cls = tr.ex2Score === 36 ? "is-ok" : "is-bad";
      const d1Txt = tr.ex1Score === 36 ? "D1 ✓" : `D1 ${tr.ex1Score}/36`;
      const d2Txt = tr.ex2Score === 36 ? "D2 ✓" : `D2 ${tr.ex2Score}/36`;
      const statusBadge = pass
        ? `<span class="tr-badge is-pass">72/72 PASS</span>`
        : isBest && !state.solved && !state.searching
        ? `<span class="tr-badge is-best">${tr.totalScore}/72 BEST</span>`
        : `<span class="tr-badge is-fail">${tr.totalScore}/72</span>`;

      return `
      <button type="button" class="trace-row${isSelected ? " is-selected" : ""}${pass ? " is-winner" : ""}" data-try-idx="${idx}" role="option" aria-selected="${isSelected}">
        <div class="trace-row-top">
          <span class="trace-try-tag">#${tr.tryIdx + 1} <small>${tr.tryIdx === 0 ? "Greedy" : "Top-8"}</small></span>
          <div class="trace-checks">
            <span class="tr-chk ${d1Cls}">${d1Txt}</span>
            <span class="tr-chk ${d2Cls}">${d2Txt}</span>
            ${statusBadge}
          </div>
        </div>
        <div class="trace-ops-row">${ops || `<span class="op-pill cat-ctrl">HALT</span>`}</div>
      </button>`;
    })
    .join("");

  dom.traceList.querySelectorAll(".trace-row").forEach((btn) => {
    btn.addEventListener("click", () => {
      selectTry(Number(btn.dataset.tryIdx));
    });
  });
}

function renderStepStrip() {
  if (!dom.stepStrip) return;
  const activeTry = getActiveTrace();
  if (!activeTry || !state.puzzle) {
    dom.stepStrip.innerHTML = "";
    return;
  }
  state.stepFrames = runVmSteps(state.puzzle.testIn, activeTry.prog);

  dom.stepStrip.innerHTML = state.stepFrames
    .map((f, idx) => {
      const isCur = state.stepMode
        ? idx === state.stepFrameIdx
        : idx === state.stepFrames.length - 1;
      const cells = Array.from(f.grid)
        .map((v) => `<span class="mini-c c${v}"></span>`)
        .join("");
      const tag = idx === 0 ? "TEST IN" : `${idx}. ${f.name}`;
      return `
      ${idx > 0 ? `<span class="step-arrow" aria-hidden="true">→</span>` : ""}
      <button type="button" class="step-card${isCur ? " is-active" : ""}" data-step-frame="${idx}" title="Preview grid at ${tag}">
        <div class="mini-grid">${cells}</div>
        <span class="step-card-lbl">${tag}</span>
      </button>`;
    })
    .join("");

  dom.stepStrip.querySelectorAll(".step-card").forEach((btn) => {
    btn.addEventListener("click", () => {
      const idx = Number(btn.dataset.stepFrame);
      state.stepMode = idx < state.stepFrames.length - 1;
      state.stepFrameIdx = idx;
      renderAll();
    });
  });
}

function renderAll() {
  renderScreen();
  renderTracePanel();
  renderStepStrip();
}

// ---------------------------------------------------------------------------
// Search Execution (Animated Best-of-12 or Instant)
// ---------------------------------------------------------------------------
function selectTry(idx) {
  if (state.traces.length === 0) return;
  state.selectedTryIdx = ((idx % state.traces.length) + state.traces.length) % state.traces.length;
  state.stepMode = false;
  state.stepFrameIdx = 0;
  renderAll();
}

function runSearch() {
  if (!state.model || !state.puzzle) return;
  stopSearchTimer();
  state.editMode = false;
  state.stepMode = false;
  state.stepFrameIdx = 0;
  state.traces = [];
  state.selectedTryIdx = 0;
  state.bestTryIdx = 0;
  state.bestScore = 0;
  state.solved = false;
  state.testOut = new Uint8Array(36);

  const session = state.model.createSearchSession(state.puzzle, state.seedU16);

  if (!state.animated) {
    while (!session.done) {
      session.step();
    }
    const res = session.result();
    state.traces = res.traces;
    state.bestTryIdx = res.bestTry;
    state.selectedTryIdx = res.bestTry;
    state.bestScore = res.bestScore;
    state.solved = res.solved;
    state.testOut = res.testOut;
    renderAll();
    return;
  }

  state.searching = true;
  renderAll();

  function nextTry() {
    const tr = session.step();
    if (!tr) {
      state.searching = false;
      renderAll();
      return;
    }
    state.traces = session.traces.slice();
    state.selectedTryIdx = tr.tryIdx;
    state.bestTryIdx = session.bestTry;
    state.bestScore = session.bestScore;
    state.solved = session.solved;
    state.testOut = tr.testOut;

    if (session.done) {
      state.searching = false;
      state.selectedTryIdx = session.bestTry;
      state.testOut = session.result().testOut;
      renderAll();
    } else {
      renderAll();
      state.searchTimer = setTimeout(nextTry, 340);
    }
  }

  state.searchTimer = setTimeout(nextTry, 90);
}

function loadBuiltInPuzzle(idx, autoSolve = true) {
  if (!state.model) return;
  stopSearchTimer();
  state.puzIdx = ((idx % state.model.puzzles.length) + state.model.puzzles.length) % state.model.puzzles.length;
  state.puzzle = clonePuzzle(state.model.puzzles[state.puzIdx]);
  state.seedU16 = state.puzzle.seedU16;
  state.isCustom = false;
  state.editMode = false;
  state.stepMode = false;
  if (dom.puzzleSelect) dom.puzzleSelect.value = String(state.puzIdx);
  if (autoSolve) runSearch();
  else renderAll();
}

function loadCustomTemplate() {
  stopSearchTimer();
  const tmpl = CUSTOM_TEMPLATES[state.customTmplIdx % CUSTOM_TEMPLATES.length];
  state.customTmplIdx++;
  state.puzIdx = -1;
  state.puzzle = buildTemplatePuzzle(tmpl);
  state.seedU16 = state.puzzle.seedU16;
  state.isCustom = true;
  state.editMode = true;
  state.editGridIdx = 0;
  state.cursorX = 0;
  state.cursorY = 0;
  if (dom.puzzleSelect) dom.puzzleSelect.value = "custom";
  runSearch();
}

function stepBytecode() {
  const activeTry = getActiveTrace();
  if (!activeTry || !state.puzzle) return;
  state.stepFrames = runVmSteps(state.puzzle.testIn, activeTry.prog);
  if (state.stepFrames.length <= 1) return;
  if (!state.stepMode) {
    state.stepMode = true;
    state.stepFrameIdx = 1;
  } else {
    state.stepFrameIdx++;
    if (state.stepFrameIdx >= state.stepFrames.length) {
      state.stepMode = false;
      state.stepFrameIdx = 0;
    }
  }
  renderAll();
}

function toggleEditMode() {
  stopSearchTimer();
  state.editMode = !state.editMode;
  if (state.editMode) state.stepMode = false;
  renderAll();
}

function moveCursor(dx, dy) {
  if (!state.editMode) {
    state.editMode = true;
    state.stepMode = false;
  }
  state.cursorX = (state.cursorX + dx + 6) % 6;
  state.cursorY = (state.cursorY + dy + 6) % 6;
  renderAll();
}

function cycleCursorCell() {
  if (!state.puzzle) return;
  const key = EDITABLE_GRIDS[state.editGridIdx];
  const idx = state.cursorY * 6 + state.cursorX;
  const nextVal = (state.puzzle[key][idx] + 1) & 3;
  paintCell(key, idx, nextVal);
}

function clearActiveGrid() {
  if (!state.puzzle) return;
  stopSearchTimer();
  const key = EDITABLE_GRIDS[state.editGridIdx];
  state.puzzle[key].fill(0);
  state.isCustom = true;
  state.puzzle.name = "CUSTOM PUZZLE";
  if (dom.puzzleSelect) dom.puzzleSelect.value = "custom";
  renderAll();
}

// ---------------------------------------------------------------------------
// Event Wiring
// ---------------------------------------------------------------------------
function bindEvents() {
  dom.puzzleSelect?.addEventListener("change", () => {
    const v = dom.puzzleSelect.value;
    if (v === "custom") {
      loadCustomTemplate();
    } else {
      loadBuiltInPuzzle(Number(v), true);
    }
  });

  dom.btnEditMode?.addEventListener("click", () => {
    flashBtn(dom.padB);
    toggleEditMode();
  });
  dom.btnSolveNow?.addEventListener("click", () => {
    flashBtn(dom.padA);
    runSearch();
  });
  dom.btnCustomTmpl?.addEventListener("click", loadCustomTemplate);
  dom.btnClearGrid?.addEventListener("click", clearActiveGrid);

  dom.brushBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      state.brushColor = Number(btn.dataset.color) & 3;
      dom.brushBtns.forEach((b) => {
        const on = b === btn;
        b.classList.toggle("active", on);
        b.setAttribute("aria-pressed", String(on));
      });
    });
  });

  // SNES Gamepad bindings
  dom.padA?.addEventListener("click", () => {
    flashBtn(dom.padA);
    runSearch();
  });
  dom.padB?.addEventListener("click", () => {
    flashBtn(dom.padB);
    toggleEditMode();
  });
  dom.padY?.addEventListener("click", () => {
    flashBtn(dom.padY);
    if (state.editMode) {
      cycleCursorCell();
    } else if (state.traces.length > 0) {
      selectTry(state.selectedTryIdx + 1);
    }
  });
  dom.padX?.addEventListener("click", () => {
    flashBtn(dom.padX);
    if (state.editMode) {
      cycleCursorCell();
    } else {
      stepBytecode();
    }
  });
  dom.padL?.addEventListener("click", () => {
    flashBtn(dom.padL);
    if (state.editMode) {
      state.editGridIdx = (state.editGridIdx + EDITABLE_GRIDS.length - 1) % EDITABLE_GRIDS.length;
      renderAll();
    } else {
      loadBuiltInPuzzle((state.puzIdx < 0 ? 0 : state.puzIdx) - 1, true);
    }
  });
  dom.padR?.addEventListener("click", () => {
    flashBtn(dom.padR);
    if (state.editMode) {
      state.editGridIdx = (state.editGridIdx + 1) % EDITABLE_GRIDS.length;
      renderAll();
    } else {
      loadBuiltInPuzzle((state.puzIdx < 0 ? -1 : state.puzIdx) + 1, true);
    }
  });
  dom.padSelect?.addEventListener("click", () => {
    flashBtn(dom.padSelect);
    loadBuiltInPuzzle((state.puzIdx < 0 ? -1 : state.puzIdx) + 1, true);
  });
  dom.padStart?.addEventListener("click", () => {
    flashBtn(dom.padStart);
    if (state.editMode) {
      clearActiveGrid();
    } else {
      state.seedU16 = (state.seedU16 + 1) & 0xffff;
      runSearch();
    }
  });

  dom.padUp?.addEventListener("click", () => { flashBtn(dom.padUp); moveCursor(0, -1); });
  dom.padDown?.addEventListener("click", () => { flashBtn(dom.padDown); moveCursor(0, 1); });
  dom.padLeft?.addEventListener("click", () => { flashBtn(dom.padLeft); moveCursor(-1, 0); });
  dom.padRight?.addEventListener("click", () => { flashBtn(dom.padRight); moveCursor(1, 0); });

  // Display bar
  dom.btnPaceAnim?.addEventListener("click", () => {
    state.animated = true;
    dom.btnPaceAnim.classList.add("active");
    dom.btnPaceInstant.classList.remove("active");
  });
  dom.btnPaceInstant?.addEventListener("click", () => {
    state.animated = false;
    dom.btnPaceInstant.classList.add("active");
    dom.btnPaceAnim.classList.remove("active");
  });
  dom.btnSeedBump?.addEventListener("click", () => {
    state.seedU16 = (state.seedU16 + 1) & 0xffff;
    runSearch();
  });
  dom.btnCrtToggle?.addEventListener("click", () => {
    const on = dom.arcScreen.classList.toggle("crt-on");
    dom.btnCrtToggle.classList.toggle("active", on);
    dom.btnCrtToggle.setAttribute("aria-pressed", String(on));
  });

  dom.btnStepNext?.addEventListener("click", () => {
    flashBtn(dom.padX);
    stepBytecode();
  });

  // Architecture tabs: [ Visual Pipeline | Inside the Assembly ]
  dom.archTabs.forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.archTab;
      dom.archTabs.forEach((t) => {
        const on = t === tab;
        t.classList.toggle("active", on);
        t.setAttribute("aria-selected", String(on));
      });
      const showAsm = target === "assembly";
      dom.panelVisual.hidden = showAsm;
      dom.panelVisual.classList.toggle("is-active", !showAsm);
      dom.panelAssembly.hidden = !showAsm;
      dom.panelAssembly.classList.toggle("is-active", showAsm);
      codeTour.setVisible(showAsm);
    });
  });

  // Keyboard shortcuts (ignore when typing inside inputs/selects)
  window.addEventListener("keydown", (e) => {
    const tag = e.target?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;

    const k = e.key.toLowerCase();
    if (k === "a") {
      flashBtn(dom.padA);
      runSearch();
    } else if (k === "b") {
      flashBtn(dom.padB);
      toggleEditMode();
    } else if (k === "y") {
      flashBtn(dom.padY);
      if (state.editMode) cycleCursorCell();
      else if (state.traces.length > 0) selectTry(state.selectedTryIdx + 1);
    } else if (k === "x") {
      flashBtn(dom.padX);
      if (state.editMode) cycleCursorCell();
      else stepBytecode();
    } else if (k === "l" || k === "[") {
      flashBtn(dom.padL);
      if (state.editMode) {
        state.editGridIdx = (state.editGridIdx + EDITABLE_GRIDS.length - 1) % EDITABLE_GRIDS.length;
        renderAll();
      } else {
        loadBuiltInPuzzle((state.puzIdx < 0 ? 0 : state.puzIdx) - 1, true);
      }
    } else if (k === "r" || k === "]") {
      flashBtn(dom.padR);
      if (state.editMode) {
        state.editGridIdx = (state.editGridIdx + 1) % EDITABLE_GRIDS.length;
        renderAll();
      } else {
        loadBuiltInPuzzle((state.puzIdx < 0 ? -1 : state.puzIdx) + 1, true);
      }
    } else if (k === "s") {
      flashBtn(dom.padStart);
      if (state.editMode) clearActiveGrid();
      else {
        state.seedU16 = (state.seedU16 + 1) & 0xffff;
        runSearch();
      }
    } else if (state.editMode && k === "arrowup") {
      e.preventDefault(); flashBtn(dom.padUp); moveCursor(0, -1);
    } else if (state.editMode && k === "arrowdown") {
      e.preventDefault(); flashBtn(dom.padDown); moveCursor(0, 1);
    } else if (state.editMode && k === "arrowleft") {
      e.preventDefault(); flashBtn(dom.padLeft); moveCursor(-1, 0);
    } else if (state.editMode && k === "arrowright") {
      e.preventDefault(); flashBtn(dom.padRight); moveCursor(1, 0);
    }
  });

  window.addEventListener("anach-theme-change", () => {
    explainer.redraw();
  });
}

// ---------------------------------------------------------------------------
// Bootstrap
// ---------------------------------------------------------------------------
async function boot() {
  initGridCells();
  bindEvents();

  try {
    const model = await loadArcModel("./ml/out/arc_llm.bin");
    state.model = model;

    // Populate puzzle selector with built-in held-out puzzles + pass@k tags
    if (dom.puzzleSelect) {
      const opts = model.puzzles.map((p, idx) => {
        const preview = model.solvePuzzle(p, p.seedU16);
        const tag = preview.bestTry === 0 ? "pass@1" : `pass@${preview.bestTry + 1} rescue`;
        return `<option value="${idx}">${String(idx + 1).padStart(2, "0")}. ${p.name} (${tag})</option>`;
      });
      opts.push(`<option value="custom">✦ Custom Editable Puzzle…</option>`);
      dom.puzzleSelect.innerHTML = opts.join("");
    }

    explainer.setModel(model);
    codeTour.setModel(model);

    dom.loadingOverlay?.classList.add("hidden");
    // Load Puzzle #0 (OOD-3OP#01 — classic pass@3 rescue!) and run instant first frame so hero is crisp immediately
    state.puzIdx = 0;
    state.puzzle = clonePuzzle(model.puzzles[0]);
    state.seedU16 = state.puzzle.seedU16;
    const prevAnim = state.animated;
    state.animated = false;
    runSearch();
    state.animated = prevAnim;
  } catch (err) {
    if (dom.loadingOverlay) {
      dom.loadingOverlay.textContent = `Error: ${err.message}`;
    }
    console.error(err);
  }
}

boot();
