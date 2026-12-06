/**
 * SNES SuperFX AI Game Mixer — Interactive Playable Controller & Live Inspector
 */

import {
  GAME_NAMES,
  GAME_LABELS,
  GAME_C_LABELS,
  TWIST_LABELS,
  MOVE_NAMES,
  BG_NAMES,
  OP_NAMES,
  OP_ART_DONE,
  OP_HALT,
  BTN_UP,
  BTN_DOWN,
  BTN_LEFT,
  BTN_RIGHT,
  BTN_B,
  BTN_Y,
  parseMixerBinary,
  promptIndex,
  isOodPrompt,
  formatMashupShort,
  bgr555ToHex,
  opCategory,
  createLlmSession,
  stepLlmSession,
  compileAndForge,
  MixerSim,
  smartBotPad,
  renderSpriteToCanvas,
  buildSpriteOffscreens,
  renderMixerFrame,
} from "./gmix.js";
import { createMixerExplainer } from "./explainer.js";
import { createMixerCodeTour } from "./code_tour.js";

const PAL_ROLE_LABELS = [
  "0 · Transparent",
  "1 · Auto Dark Ink Outline",
  "2 · Game A Shadow",
  "3 · Game A Midtone",
  "4 · Game A Highlight",
  "5 · Game B Shadow",
  "6 · Game B Midtone",
  "7 · Game B Highlight",
  "8 · Blended Shadow (50/50)",
  "9 · Blended Midtone (50/50)",
  "10 · Blended Highlight (50/50)",
  "11 · Game A Hot Accent",
  "12 · Game B Hot Accent",
  "13 · Specular Accent Blend",
  "14 · Warm Ivory Shine",
  "15 · Pure Specular White",
];

function summarizeMechanics(cfg) {
  const tools = [];
  if (cfg.tools & 1) tools.push("Laser Up");
  if (cfg.tools & 2) tools.push(cfg.move === 0 ? "Laser Fwd" : "Homing Laser");
  if (cfg.tools & 4) tools.push("Energy Ball");
  if (cfg.tools & 8) tools.push("Neon Trail");
  if (cfg.tools & 16) tools.push("Shield");

  const worlds = [];
  if (cfg.worldMask & 1) worlds.push("Pipes");
  if (cfg.worldMask & 2) worlds.push("Bricks");
  if (cfg.worldMask & 4) worlds.push("Traffic");

  const enemies = ["None", "Aliens", "Meteors", "Drones"][cfg.enemy] || "None";
  const efire = ["", " · Fire Down", " · Aimed Fire"][cfg.efire] || "";
  const pickup = ["None", "Drift Pickups", "Arena Pickups"][cfg.pickup] || "None";
  const spd = ["Slow", "Med", "Fast"][cfg.spd] || "Med";

  return [
    { k: "Movement & Arena", v: `${MOVE_NAMES[cfg.move]} (${spd}) · ${BG_NAMES[cfg.bg]}` },
    { k: "Hero Tools", v: tools.length ? tools.join(" + ") : "Passive" },
    { k: "World Hazards", v: worlds.length ? worlds.join(" + ") : "Open Arena" },
    { k: "Enemies & Pickups", v: `${enemies}${efire} · ${pickup}` },
  ];
}

async function boot() {
  const canvas = document.getElementById("mixer-canvas");
  const ctx = canvas.getContext("2d");
  const viewportFrame = document.getElementById("viewport-frame");
  const loadingOverlay = document.getElementById("loading-overlay");

  const slotAEl = document.getElementById("slot-a");
  const slotBEl = document.getElementById("slot-b");
  const slotCEl = document.getElementById("slot-c");
  const slotTwistEl = document.getElementById("slot-twist");

  const oodBadge = document.getElementById("ood-badge");
  const oodTag = document.getElementById("ood-tag");
  const oodNote = document.getElementById("ood-note");
  const btnTryOod = document.getElementById("btn-try-ood");

  const btnPaceReal = document.getElementById("btn-pace-real");
  const btnPaceInstant = document.getElementById("btn-pace-instant");
  const btnCtrlHuman = document.getElementById("btn-ctrl-human");
  const btnCtrlBot = document.getElementById("btn-ctrl-bot");
  const btnCrtToggle = document.getElementById("btn-crt-toggle");

  const telScore = document.getElementById("tel-score");
  const telHp = document.getElementById("tel-hp");
  const telMove = document.getElementById("tel-move");
  const telSeed = document.getElementById("tel-seed");

  const artForgeNote = document.getElementById("art-forge-note");
  const sprCanvases = [0, 1, 2, 3].map((i) => document.getElementById(`spr-canvas-${i}`));
  const sprPartsEls = [0, 1, 2, 3].map((i) => document.getElementById(`spr-parts-${i}`));
  const objPalEl = document.getElementById("obj-pal-swatches");
  const palReadout = document.getElementById("palette-readout");

  const artInspectorPanel = document.getElementById("art-inspector-panel");
  const rulesInspectorPanel = document.getElementById("rules-inspector-panel");
  const rulesStatusBadge = document.getElementById("rules-status-badge");
  const part1Count = document.getElementById("part1-count");
  const part2Count = document.getElementById("part2-count");
  const bytecodePart1El = document.getElementById("bytecode-part1");
  const bytecodePart2El = document.getElementById("bytecode-part2");
  const mechSummaryEl = document.getElementById("mech-summary-grid");

  // Populate 4-Slot Game Mixer dropdowns
  GAME_LABELS.forEach((lbl, i) => {
    slotAEl.add(new Option(lbl, String(i)));
    slotBEl.add(new Option(lbl, String(i)));
  });
  GAME_C_LABELS.forEach((lbl, i) => {
    slotCEl.add(new Option(lbl, String(i)));
  });
  TWIST_LABELS.forEach((lbl, i) => {
    slotTwistEl.add(new Option(lbl, String(i)));
  });

  const explainer = createMixerExplainer();
  const codeTour = createMixerCodeTour();

  // Wire [ Visual Pipeline | Inside the Assembly ] tabs
  const archTabs = Array.from(document.querySelectorAll("[data-arch-tab]"));
  const archVisualPanel = document.getElementById("arch-panel-visual");
  const archAsmPanel = document.getElementById("arch-panel-assembly");
  archTabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.archTab;
      archTabs.forEach((b) => {
        const active = b.dataset.archTab === target;
        b.classList.toggle("active", active);
        b.setAttribute("aria-selected", active ? "true" : "false");
      });
      const showVisual = target === "visual";
      archVisualPanel.hidden = !showVisual;
      archVisualPanel.classList.toggle("is-active", showVisual);
      archAsmPanel.hidden = showVisual;
      archAsmPanel.classList.toggle("is-active", !showVisual);
      explainer.setVisible(showVisual);
      codeTour.setVisible(!showVisual);
    });
  });

  const st = {
    model: null,
    gameA: 1, // FLAPPY
    gameB: 0, // SPACE
    gameC: 0, // NONE
    twist: 0, // CLASSIC
    seed: 1,
    showcaseIdx: 0,
    liveForge: true,
    autoBot: false,
    paused: false,
    forging: false,
    session: null,
    forgeAccumMs: 0,
    prog: [],
    forged: null,
    sprites: null,
    sim: null,
    keyPad: 0,
    btnPad: 0,
    part2ChipEls: [], // { op, el }
    lastScoreStr: "",
    lastHpStr: "",
    lastTs: 0,
    simAccumMs: 0,
  };

  function syncDropdownsAndBadge() {
    slotAEl.value = String(st.gameA);
    slotBEl.value = String(st.gameB);
    slotCEl.value = String(st.gameC);
    slotTwistEl.value = String(st.twist);
    telSeed.textContent = `#${st.seed}`;

    if (!st.model) return;
    const pidx = promptIndex(st.gameA, st.gameB, st.gameC, st.twist);
    const ood = isOodPrompt(st.model, pidx);
    oodBadge.classList.toggle("is-ood", ood);
    if (ood) {
      oodTag.textContent = "[OOD] Unseen Mashup";
      oodNote.textContent = "Zero training examples";
      oodBadge.title = "Strictly held out from training — synthesized live on chip";
    } else {
      oodTag.textContent = "In-Distribution Mix";
      oodNote.textContent = `${formatMashupShort(st.gameA, st.gameB, st.gameC, st.twist)}`;
      oodBadge.title = "Combination seen during training (remixed by seed)";
    }
  }

  function renderPaletteSwatches(objPal) {
    objPalEl.innerHTML = "";
    for (let i = 0; i < 16; i++) {
      const c = objPal[i];
      const hex = bgr555ToHex(c);
      const bgrHex = "$" + c.toString(16).toUpperCase().padStart(4, "0");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "pal-swatch" + (i === 0 ? " is-trans" : "");
      if (i > 0) btn.style.backgroundColor = hex;
      btn.setAttribute("aria-label", `${PAL_ROLE_LABELS[i]} ${hex} (${bgrHex})`);
      const show = () => {
        palReadout.textContent = `${PAL_ROLE_LABELS[i]} · ${hex.toUpperCase()} (${bgrHex})`;
      };
      btn.addEventListener("mouseenter", show);
      btn.addEventListener("focus", show);
      btn.addEventListener("click", show);
      objPalEl.appendChild(btn);
    }
  }

  function renderForgedInspector(forged, prog, isFinal) {
    if (!forged) return;
    for (let s = 0; s < 4; s++) {
      renderSpriteToCanvas(forged.canvases[s], forged.objPal, sprCanvases[s]);
      const layers = forged.slotLayers[s];
      sprPartsEls[s].textContent = layers.length
        ? layers.map((l) => l.name.replace(/^[HAEZP]_/, "")).join(" + ")
        : isFinal
          ? "DEFAULT"
          : "…";
    }
    artForgeNote.textContent = `${GAME_NAMES[forged.cfg.palA]} × ${GAME_NAMES[forged.cfg.palB]} · 4bpp`;
    renderPaletteSwatches(forged.objPal);

    const artDoneIdx = prog.indexOf(OP_ART_DONE);
    const p1 = artDoneIdx >= 0 ? prog.slice(0, artDoneIdx + 1) : prog;
    const p2 = artDoneIdx >= 0 ? prog.slice(artDoneIdx + 1) : [];

    part1Count.textContent = `${p1.length} ops`;
    part2Count.textContent = `${p2.length} ops`;
    rulesStatusBadge.textContent = st.forging
      ? `Forging ${prog.length} B…`
      : `${prog.length} bytes · ${st.paused ? "Paused" : "Live"}`;

    bytecodePart1El.innerHTML = p1
      .map((op) => `<span class="op-chip cat-${opCategory(op)}">${OP_NAMES[op]}</span>`)
      .join("");

    bytecodePart2El.innerHTML = "";
    st.part2ChipEls = [];
    for (const op of p2) {
      const span = document.createElement("span");
      span.className = `op-chip cat-${opCategory(op)}`;
      span.textContent = OP_NAMES[op];
      bytecodePart2El.appendChild(span);
      st.part2ChipEls.push({ op, el: span });
    }

    const summary = summarizeMechanics(forged.cfg);
    mechSummaryEl.innerHTML = summary
      .map(
        (m) =>
          `<div class="mech-pill"><span class="mech-pill-k">${m.k}</span><span class="mech-pill-v">${m.v}</span></div>`
      )
      .join("");

    telMove.textContent = MOVE_NAMES[forged.cfg.move];
  }

  function updateLiveRuleHighlights() {
    if (!st.sim) return;
    const scoreStr = `${String(st.sim.score).padStart(2, "0")} / ${String(st.sim.cfg.goal).padStart(2, "0")}`;
    const hpStr = `${st.sim.hp} / ${st.sim.cfg.hpMax}`;
    if (scoreStr !== st.lastScoreStr) {
      telScore.textContent = scoreStr;
      st.lastScoreStr = scoreStr;
    }
    if (hpStr !== st.lastHpStr) {
      telHp.textContent = hpStr;
      st.lastHpStr = hpStr;
    }
    for (const item of st.part2ChipEls) {
      const firing = st.sim.ruleTimers.has(item.op);
      const seen = st.sim.firedOps.has(item.op);
      item.el.classList.toggle("is-firing", firing);
      item.el.classList.toggle("is-seen", !firing && seen);
    }
  }

  function setPaused(val, scrollIntoView = false) {
    st.paused = val;
    const padX = document.getElementById("pad-x");
    if (padX) padX.classList.toggle("active", st.paused);
    artInspectorPanel.classList.toggle("is-focused", st.paused);
    rulesInspectorPanel.classList.toggle("is-focused", st.paused);
    if (st.prog.length) {
      rulesStatusBadge.textContent = `${st.prog.length} bytes · ${st.paused ? "Paused" : "Live"}`;
    }
    if (st.paused && scrollIntoView && window.innerWidth <= 980) {
      rulesInspectorPanel.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }

  function finishMixFromSession() {
    st.forging = false;
    st.prog = st.session.prog.slice();
    st.forged = compileAndForge(st.prog, st.model, { applyDefaults: true });
    st.sprites = buildSpriteOffscreens(st.forged.canvases, st.forged.objPal);
    st.sim = new MixerSim(st.forged.cfg, st.session.pidx, st.seed, st.model.sinLut);
    st.lastScoreStr = "";
    st.lastHpStr = "";
    renderForgedInspector(st.forged, st.prog, true);
    updateLiveRuleHighlights();
    explainer.setActiveMashup({
      gameA: st.gameA,
      gameB: st.gameB,
      gameC: st.gameC,
      twist: st.twist,
      seed: st.seed,
      prog: st.prog,
      forged: st.forged,
    });
  }

  function startMix({ instant = false } = {}) {
    if (!st.model) return;
    setPaused(false);
    syncDropdownsAndBadge();
    st.session = createLlmSession(st.model, st.gameA, st.gameB, st.gameC, st.twist, st.seed);
    st.forgeAccumMs = 0;

    if (instant || !st.liveForge) {
      while (!st.session.done) {
        stepLlmSession(st.session);
      }
      finishMixFromSession();
    } else {
      st.forging = true;
      st.prog = [];
      st.forged = compileAndForge([], st.model, { applyDefaults: false });
      st.sprites = buildSpriteOffscreens(st.forged.canvases, st.forged.objPal);
      st.sim = new MixerSim(st.forged.cfg, st.session.pidx, st.seed, st.model.sinLut);
      renderForgedInspector(st.forged, st.prog, false);
    }
  }

  function restartCurrentGame() {
    if (!st.sim) return;
    setPaused(false);
    st.sim.reset();
    st.lastScoreStr = "";
    st.lastHpStr = "";
    updateLiveRuleHighlights();
  }

  function cycleOodShowcase(delta = 1) {
    if (!st.model || !st.model.oodShowcase.length) return;
    const n = st.model.oodShowcase.length;
    st.showcaseIdx = (st.showcaseIdx + delta + n) % n;
    const item = st.model.oodShowcase[st.showcaseIdx];
    st.gameA = item.gameA;
    st.gameB = item.gameB;
    st.gameC = item.gameC;
    st.twist = item.twist;
    st.seed = st.showcaseIdx + 1;
    startMix({ instant: false });
  }

  function remixSeed() {
    st.seed = (st.seed + 1) & 0xffff;
    if (st.seed === 0) st.seed = 1;
    startMix({ instant: false });
  }

  // Dropdown events
  const onSlotChange = () => {
    st.gameA = Number(slotAEl.value);
    st.gameB = Number(slotBEl.value);
    st.gameC = Number(slotCEl.value);
    st.twist = Number(slotTwistEl.value);
    st.seed = 1;
    startMix({ instant: false });
  };
  slotAEl.addEventListener("change", onSlotChange);
  slotBEl.addEventListener("change", onSlotChange);
  slotCEl.addEventListener("change", onSlotChange);
  slotTwistEl.addEventListener("change", onSlotChange);

  btnTryOod.addEventListener("click", () => cycleOodShowcase(1));

  // Display bar buttons
  btnPaceReal.addEventListener("click", () => {
    st.liveForge = true;
    btnPaceReal.classList.add("active");
    btnPaceInstant.classList.remove("active");
  });
  btnPaceInstant.addEventListener("click", () => {
    st.liveForge = false;
    btnPaceInstant.classList.add("active");
    btnPaceReal.classList.remove("active");
    if (st.forging && st.session) {
      while (!st.session.done) stepLlmSession(st.session);
      finishMixFromSession();
    }
  });
  btnCtrlHuman.addEventListener("click", () => {
    st.autoBot = false;
    btnCtrlHuman.classList.add("active");
    btnCtrlBot.classList.remove("active");
  });
  btnCtrlBot.addEventListener("click", () => {
    st.autoBot = true;
    btnCtrlBot.classList.add("active");
    btnCtrlHuman.classList.remove("active");
  });
  btnCrtToggle.addEventListener("click", () => {
    const on = btnCrtToggle.getAttribute("aria-pressed") !== "true";
    btnCrtToggle.setAttribute("aria-pressed", on ? "true" : "false");
    viewportFrame.classList.toggle("crt-on", on);
  });

  // SNES Gamepad Hold-Buttons (D-Pad + B + Y)
  function bindHoldButton(id, mask) {
    const el = document.getElementById(id);
    if (!el) return;
    const down = (e) => {
      e.preventDefault();
      st.autoBot = false;
      btnCtrlHuman.classList.add("active");
      btnCtrlBot.classList.remove("active");
      st.btnPad |= mask;
      el.classList.add("pressed");
    };
    const up = () => {
      st.btnPad &= ~mask;
      el.classList.remove("pressed");
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("pointerup", up);
    el.addEventListener("pointerleave", up);
    el.addEventListener("pointercancel", up);
  }
  bindHoldButton("pad-up", BTN_UP);
  bindHoldButton("pad-down", BTN_DOWN);
  bindHoldButton("pad-left", BTN_LEFT);
  bindHoldButton("pad-right", BTN_RIGHT);
  bindHoldButton("pad-b", BTN_B);
  bindHoldButton("pad-y", BTN_Y);

  // SNES Gamepad Tap-Buttons (A, X, START, SELECT, L, R)
  document.getElementById("pad-a").addEventListener("click", remixSeed);
  document.getElementById("pad-x").addEventListener("click", () => {
    if (!st.forging) setPaused(!st.paused, true);
  });
  document.getElementById("pad-start").addEventListener("click", restartCurrentGame);
  document.getElementById("pad-select").addEventListener("click", () => cycleOodShowcase(1));
  document.getElementById("pad-l").addEventListener("click", () => cycleOodShowcase(-1));
  document.getElementById("pad-r").addEventListener("click", () => cycleOodShowcase(1));

  // Keyboard Controls
  const KEY_TO_MASK = {
    ArrowUp: BTN_UP,
    KeyW: BTN_UP,
    ArrowDown: BTN_DOWN,
    KeyS: BTN_DOWN,
    ArrowLeft: BTN_LEFT,
    KeyA: BTN_LEFT,
    ArrowRight: BTN_RIGHT,
    KeyD: BTN_RIGHT,
    Space: BTN_B | BTN_Y,
    KeyZ: BTN_B,
    KeyJ: BTN_B,
    KeyK: BTN_Y,
    KeyC: BTN_Y,
  };
  const MASK_TO_BTN_ID = [
    [BTN_UP, "pad-up"],
    [BTN_DOWN, "pad-down"],
    [BTN_LEFT, "pad-left"],
    [BTN_RIGHT, "pad-right"],
    [BTN_B, "pad-b"],
    [BTN_Y, "pad-y"],
  ];

  function syncPadVisuals() {
    const active = st.keyPad | st.btnPad;
    for (const [m, id] of MASK_TO_BTN_ID) {
      const el = document.getElementById(id);
      if (el) el.classList.toggle("pressed", (active & m) !== 0);
    }
  }

  window.addEventListener("keydown", (e) => {
    const tag = e.target && e.target.tagName;
    if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;

    if (KEY_TO_MASK[e.code]) {
      e.preventDefault();
      if (st.autoBot) {
        st.autoBot = false;
        btnCtrlHuman.classList.add("active");
        btnCtrlBot.classList.remove("active");
      }
      st.keyPad |= KEY_TO_MASK[e.code];
      syncPadVisuals();
      return;
    }

    if (e.code === "KeyX" && !e.repeat) {
      e.preventDefault();
      if (!st.forging) setPaused(!st.paused, false);
    } else if ((e.code === "Enter" || e.code === "KeyR") && !e.repeat) {
      e.preventDefault();
      restartCurrentGame();
    } else if (e.code === "KeyO" && !e.repeat) {
      e.preventDefault();
      cycleOodShowcase(1);
    } else if (e.code === "KeyN" && !e.repeat) {
      e.preventDefault();
      remixSeed();
    }
  });

  window.addEventListener("keyup", (e) => {
    if (KEY_TO_MASK[e.code]) {
      st.keyPad &= ~KEY_TO_MASK[e.code];
      syncPadVisuals();
    }
  });

  window.addEventListener("blur", () => {
    st.keyPad = 0;
    st.btnPad = 0;
    syncPadVisuals();
  });

  // Main 60 FPS Animation Loop
  const FRAME_MS = 1000 / 60;
  function tick(ts) {
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(80, ts - st.lastTs);
    st.lastTs = ts;

    if (st.model && st.sim) {
      if (st.forging && st.session) {
        // Stream ~32 tokens/sec (vivid ~1.25s live Art Forge build!)
        st.forgeAccumMs += dt;
        let stepped = false;
        while (st.forgeAccumMs >= 30 && !st.session.done) {
          st.forgeAccumMs -= 30;
          stepLlmSession(st.session);
          stepped = true;
        }
        if (stepped) {
          st.prog = st.session.prog.slice();
          if (st.session.done) {
            finishMixFromSession();
          } else {
            st.forged = compileAndForge(st.prog, st.model, { applyDefaults: false });
            st.sprites = buildSpriteOffscreens(st.forged.canvases, st.forged.objPal);
            renderForgedInspector(st.forged, st.prog, false);
          }
        }
      } else if (!st.paused) {
        st.simAccumMs += dt;
        let steps = 0;
        while (st.simAccumMs >= FRAME_MS && steps < 3) {
          st.simAccumMs -= FRAME_MS;
          const pad = st.autoBot ? smartBotPad(st.sim) : (st.keyPad | st.btnPad);
          st.sim.stepFrame(pad);
          steps++;
        }
        if (steps > 0) updateLiveRuleHighlights();
      }

      const lastTok = st.prog.length ? OP_NAMES[st.prog[st.prog.length - 1]] : "PREFILL";
      renderMixerFrame(ctx, {
        sim: st.sim,
        sprites: st.sprites,
        bgPal: st.forged.bgPal,
        objPal: st.forged.objPal,
        gameA: st.gameA,
        gameB: st.gameB,
        gameC: st.gameC,
        twist: st.twist,
        isOod: st.session ? st.session.isOod : true,
        forging: st.forging,
        forgeProgress: st.prog.length,
        forgeTotal: 42,
        lastTokName: lastTok,
        paused: st.paused,
        autoBot: st.autoBot,
        showHud: true,
      });
    }

    requestAnimationFrame(tick);
  }

  // Load mixer_llm.bin directly from ./ml/out/mixer_llm.bin
  try {
    const resp = await fetch("./ml/out/mixer_llm.bin");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const ab = await resp.arrayBuffer();
    st.model = parseMixerBinary(ab);
    loadingOverlay.classList.add("hidden");

    explainer.setModel(st.model);
    codeTour.setModel(st.model);

    // Boot directly into Showcase #0 (FLAPPY + SPACE [CLASSIC], seed=1) in playable mode
    const first = st.model.oodShowcase[0] || { gameA: 1, gameB: 0, gameC: 0, twist: 0 };
    st.gameA = first.gameA;
    st.gameB = first.gameB;
    st.gameC = first.gameC;
    st.twist = first.twist;
    st.seed = 1;
    startMix({ instant: true });
    // Advance 36 bot frames on initial boot so the viewport opens mid-action with enemies, pipes & glowing rules!
    for (let f = 0; f < 36; f++) {
      st.sim.stepFrame(smartBotPad(st.sim));
    }
    updateLiveRuleHighlights();

    requestAnimationFrame(tick);
  } catch (err) {
    loadingOverlay.textContent = `Failed to load mixer_llm.bin (${err.message})`;
    console.error(err);
  }
}

boot();
