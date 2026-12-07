/**
 * SNES SuperFX AI Arcade — Playable Micro-Game Controller & Live RPG Rules Inspector
 */

import {
  GENRE_META,
  GENRE_NAMES,
  OP_NAMES,
  BG_LABELS,
  PAL_LABELS,
  CTRL_LABELS,
  SPD_LABELS,
  ACT_LABELS,
  GOAL_LABELS,
  PLAYER_SPR_NAMES,
  ENT_SPR_NAMES,
  BTN_UP,
  BTN_DOWN,
  BTN_LEFT,
  BTN_RIGHT,
  BTN_B,
  BTN_Y,
  parseArcadeBinary,
  createLlmSession,
  stepLlmSession,
  compileGame,
  ArcadeSim,
  smartBotPad,
  opCategory,
  bgr555ToHex,
  drawEntitySpritePreview,
  renderArcadeFrame,
} from "./arcade_engine.js";
import { createArcadeExplainer } from "./explainer.js";
import { createArcadeCodeTour } from "./code_tour.js";

const AI_LABELS = ["Fall", "Sine Wave", "Chase", "Bounce", "Swoop", "Scroll Left", "Static Grid"];
const FIRE_LABELS = ["", " · Fire Down", " · Aimed Fire", " · Ring Fire", " · Spread Fire"];

function describeRules(cfg) {
  const gravTxt = ["No Gravity", "Low Grav", "Med Grav", "High Grav"][cfg.grav] || "No Gravity";
  const bndTxt = cfg.bounds === 1 ? "Wrap" : "Clamp";
  const e0 = cfg.ent[0];
  const e1 = cfg.ent[1];

  const entDesc = (ec) => {
    const spr = ENT_SPR_NAMES[ec.spr].replace("SPR_", "");
    const ai = AI_LABELS[ec.ai] || "Fall";
    const fire = FIRE_LABELS[ec.fire] || "";
    return `${spr} (${ai}${fire})`;
  };

  const hazards = [entDesc(e0)];
  if (e1.enabled) hazards.push(entDesc(e1));

  const triggers = [];
  for (const ec of [e0, e1]) {
    if (!ec.enabled) continue;
    if (ec.onShot === 1 && !triggers.includes("Shot→Kill")) triggers.push("Shot→Kill");
    if (ec.onShot === 2 && !triggers.includes("Shot→Bounce")) triggers.push("Shot→Bounce");
    if (ec.onTouch === 1 && !triggers.includes("Touch→+1")) triggers.push("Touch→+1");
    if (ec.onTouch === 2 && !triggers.includes("Touch→Hurt")) triggers.push("Touch→Hurt");
    if (ec.onTouch === 3 && !triggers.includes("Paddle Bounce")) triggers.push("Paddle Bounce");
    if (ec.onMiss === 1 && !triggers.includes("Miss→Hurt")) triggers.push("Miss→Hurt");
    if (ec.onMiss === 2 && !triggers.includes("Dodge→+1")) triggers.push("Dodge→+1");
  }

  return [
    { id: "move", label: "MOVE", cat: "move", val: `${CTRL_LABELS[cfg.ctrl]} · ${ACT_LABELS[cfg.act]} (${bndTxt})` },
    { id: "speed", label: "SPEED", cat: "speed", val: `${SPD_LABELS[cfg.spd]} · ${gravTxt}` },
    { id: "hazard", label: "HAZARD", cat: "hazard", val: hazards.join(" + ") },
    { id: "goal", label: "GOAL", cat: "goal", val: `${GOAL_LABELS[cfg.goal]} · ${cfg.hpMax} HP` },
    { id: "palette", label: "PALETTE", cat: "palette", val: `${PAL_LABELS[cfg.pal]} · ${BG_LABELS[cfg.bg]} Arena` },
    { id: "scoring", label: "SCORING", cat: "scoring", val: triggers.length ? triggers.join(" · ") : "Survive" },
  ];
}

function goalTargetLabel(cfg) {
  if (cfg.goal === 0) return "/ 10";
  if (cfg.goal === 1) return "/ 20";
  if (cfg.goal === 2) return "(15s)";
  return "(Clear)";
}

async function boot() {
  const canvas = document.getElementById("arcade-canvas");
  const ctx = canvas.getContext("2d");
  const viewportFrame = document.getElementById("viewport-frame");
  const loadingOverlay = document.getElementById("loading-overlay");

  const genreBarEl = document.getElementById("genre-bar");
  const seedInputEl = document.getElementById("seed-input");
  const btnSeedPrev = document.getElementById("btn-seed-prev");
  const btnSeedNext = document.getElementById("btn-seed-next");
  const btnNewGame = document.getElementById("btn-new-game");

  const btnPaceLive = document.getElementById("btn-pace-live");
  const btnPaceInstant = document.getElementById("btn-pace-instant");
  const btnCtrlHuman = document.getElementById("btn-ctrl-human");
  const btnCtrlBot = document.getElementById("btn-ctrl-bot");
  const btnCrtToggle = document.getElementById("btn-crt-toggle");

  const telScore = document.getElementById("tel-score");
  const telHp = document.getElementById("tel-hp");
  const telCtrl = document.getElementById("tel-ctrl");
  const telAct = document.getElementById("tel-act");

  const rpgRulesPanel = document.getElementById("rpg-rules-panel");
  const rulesStatusBadge = document.getElementById("rules-status-badge");
  const btnInspectToggle = document.getElementById("btn-inspect-toggle");
  const rpgClauseGrid = document.getElementById("rpg-clause-grid");
  const bytecodeCountEl = document.getElementById("bytecode-count");
  const bytecodeChipsEl = document.getElementById("bytecode-chips");

  const castPlayerCanvas = document.getElementById("cast-spr-player");
  const castEntACanvas = document.getElementById("cast-spr-enta");
  const castEntBCanvas = document.getElementById("cast-spr-entb");
  const castSlotEntB = document.getElementById("cast-slot-entb");
  const castLblPlayer = document.getElementById("cast-lbl-player");
  const castLblEntA = document.getElementById("cast-lbl-enta");
  const castLblEntB = document.getElementById("cast-lbl-entb");
  const palMiniName = document.getElementById("pal-mini-name");
  const palSwatchesEl = document.getElementById("pal-swatches");

  // Build 6-genre selector bar
  genreBarEl.innerHTML = GENRE_META.map(
    (g, i) => `
      <button type="button" class="genre-pill${i === 0 ? " active" : ""}" data-genre="${g.id}" role="tab" aria-selected="${i === 0 ? "true" : "false"}" title="${g.desc}">
        ${g.name}
      </button>
    `,
  ).join("");
  const genreBtns = Array.from(genreBarEl.querySelectorAll("[data-genre]"));

  const explainer = createArcadeExplainer();
  const codeTour = createArcadeCodeTour();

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
    genreId: 0,
    seed: GENRE_META[0].defaultSeed,
    liveCode: true,
    autoBot: false,
    paused: false,
    coding: false,
    session: null,
    codeAccumMs: 0,
    prog: [],
    trace: [],
    cfg: null,
    sim: null,
    keyPad: 0,
    btnPad: 0,
    chipEls: [],
    clauseEls: new Map(),
    lastScoreStr: "",
    lastHpStr: "",
    lastFiringOp: -1,
    lastTs: 0,
    simAccumMs: 0,
  };

  function syncControlsUi() {
    genreBtns.forEach((b) => {
      const active = Number(b.dataset.genre) === st.genreId;
      b.classList.toggle("active", active);
      b.setAttribute("aria-selected", active ? "true" : "false");
    });
    seedInputEl.value = String(st.seed);
  }

  function renderCastAndPalette(cfg) {
    const drawInto = (cnv, sprName, cls, onTouch) => {
      const c = cnv.getContext("2d");
      c.clearRect(0, 0, cnv.width, cnv.height);
      c.imageSmoothingEnabled = false;
      drawEntitySpritePreview(c, sprName, cfg.pal, cls, onTouch, 0, 0, 2);
    };

    const pSpr = PLAYER_SPR_NAMES[cfg.playerSpr];
    drawInto(castPlayerCanvas, pSpr, 0, 0);
    castLblPlayer.textContent = pSpr.replace("PLAYER_", "");

    const e0Spr = ENT_SPR_NAMES[cfg.ent[0].spr];
    drawInto(castEntACanvas, e0Spr, 0, cfg.ent[0].onTouch);
    castLblEntA.textContent = e0Spr.replace("SPR_", "");

    if (cfg.ent[1].enabled) {
      castSlotEntB.style.display = "";
      const e1Spr = ENT_SPR_NAMES[cfg.ent[1].spr];
      drawInto(castEntBCanvas, e1Spr, 1, cfg.ent[1].onTouch);
      castLblEntB.textContent = e1Spr.replace("SPR_", "");
    } else {
      castSlotEntB.style.display = "none";
    }

    palMiniName.textContent = `PAL_${PAL_LABELS[cfg.pal].toUpperCase()}`;
    const rawPal = st.model.palettes[cfg.pal];
    // Show 12 key swatches spanning BG + Player + EntA + EntB + Highlights
    const indices = [0, 2, 5, 7, 17, 18, 19, 21, 22, 25, 26, 29];
    palSwatchesEl.innerHTML = indices
      .map((idx) => {
        const hex = bgr555ToHex(rawPal[idx]);
        return `<span class="pal-swatch" style="background:${hex}" title="Index ${idx}: ${hex}"></span>`;
      })
      .join("");
  }

  function rebuildRulesInspector(prog, cfg) {
    const clauses = describeRules(cfg);
    rpgClauseGrid.innerHTML = clauses
      .map(
        (cl) => `
          <div class="rpg-clause" data-clause="${cl.id}">
            <div class="rpg-clause-k cat-${cl.cat}">
              <span>${cl.label}</span>
            </div>
            <div class="rpg-clause-v" title="${cl.val}">${cl.val}</div>
          </div>
        `,
      )
      .join("");
    st.clauseEls.clear();
    rpgClauseGrid.querySelectorAll("[data-clause]").forEach((el) => {
      st.clauseEls.set(el.dataset.clause, el);
    });

    bytecodeCountEl.textContent = `${prog.length} ops`;
    bytecodeChipsEl.innerHTML = prog
      .map((op) => {
        const cat = opCategory(op);
        const name = OP_NAMES[op] || `OP_${op}`;
        return `<span class="op-chip cat-${cat}" data-op="${op}"><span class="chip-arrow" aria-hidden="true">▶</span>${name}</span>`;
      })
      .join("");
    st.chipEls = Array.from(bytecodeChipsEl.querySelectorAll(".op-chip")).map((el) => ({
      op: Number(el.dataset.op),
      el,
    }));

    telCtrl.textContent = CTRL_LABELS[cfg.ctrl];
    telAct.textContent = ACT_LABELS[cfg.act];
    renderCastAndPalette(cfg);
    syncInspectorBadge();
  }

  function syncInspectorBadge() {
    if (st.coding) {
      rulesStatusBadge.textContent = `Coding ${st.prog.length}B…`;
    } else if (st.paused) {
      rulesStatusBadge.textContent = `${st.prog.length}B · Paused`;
    } else {
      rulesStatusBadge.textContent = `${st.prog.length}B · Live`;
    }
    rpgRulesPanel.classList.toggle("is-paused", st.paused);
    btnInspectToggle.setAttribute("aria-pressed", st.paused ? "true" : "false");
    btnInspectToggle.textContent = st.paused ? "Resume (X)" : "Inspect (X)";
    const padX = document.getElementById("pad-x");
    if (padX) padX.classList.toggle("active", st.paused);
  }

  function updateLiveHighlights() {
    if (!st.sim || !st.cfg) return;
    const scoreStr = `${String(st.sim.score).padStart(2, "0")} ${goalTargetLabel(st.cfg)}`;
    if (scoreStr !== st.lastScoreStr) {
      telScore.textContent = scoreStr;
      st.lastScoreStr = scoreStr;
    }
    const hpStr = `${st.sim.hp} / ${st.cfg.hpMax}`;
    if (hpStr !== st.lastHpStr) {
      telHp.textContent = hpStr;
      st.lastHpStr = hpStr;
    }

    const firingOp = st.sim.ruleFlash > 0 && st.sim.lastRuleOp < 80 ? st.sim.lastRuleOp : -1;
    const seen = st.sim.ruleSeen;
    for (let i = 0; i < st.chipEls.length; i++) {
      const { op, el } = st.chipEls[i];
      const isFiring = op === firingOp;
      const isSeen = seen[op] === 1;
      el.classList.toggle("is-firing", isFiring);
      el.classList.toggle("is-seen", !isFiring && isSeen);
    }

    const scoringClause = st.clauseEls.get("scoring");
    if (scoringClause) {
      scoringClause.classList.toggle("is-firing", firingOp >= 0);
    }
  }

  function finalizeGeneratedGame() {
    st.coding = false;
    st.prog = st.session.prog.slice();
    st.trace = st.session.trace.slice();
    st.cfg = compileGame(st.prog);
    st.sim = new ArcadeSim(st.cfg, st.genreId, st.seed, st.model.sinLut);
    st.lastScoreStr = "";
    st.lastHpStr = "";
    rebuildRulesInspector(st.prog, st.cfg);
    updateLiveHighlights();
    explainer.setActiveGame({
      genreId: st.genreId,
      seed: st.seed,
      prog: st.prog,
      trace: st.trace,
      cfg: st.cfg,
    });
    codeTour.setActiveGame({
      genreId: st.genreId,
      seed: st.seed,
      prog: st.prog,
      trace: st.trace,
      cfg: st.cfg,
    });
  }

  function startGeneration(immediate = false) {
    if (!st.model) return;
    st.paused = false;
    st.session = createLlmSession(st.model, st.genreId, st.seed);
    st.prog = [];
    st.trace = [];
    st.codeAccumMs = 0;
    syncControlsUi();

    if (immediate || !st.liveCode) {
      while (!st.session.done) {
        stepLlmSession(st.session, true);
      }
      finalizeGeneratedGame();
    } else {
      st.coding = true;
      // Emit first 2 tokens immediately so the modal already shows live streaming
      stepLlmSession(st.session, true);
      stepLlmSession(st.session, true);
      st.prog = st.session.prog.slice();
      st.cfg = compileGame(st.prog);
      st.sim = new ArcadeSim(st.cfg, st.genreId, st.seed, st.model.sinLut);
      rebuildRulesInspector(st.prog, st.cfg);
    }
  }

  function selectGenre(gid, useDefaultSeed = true) {
    st.genreId = ((gid % 6) + 6) % 6;
    if (useDefaultSeed) {
      st.seed = GENRE_META[st.genreId].defaultSeed;
    }
    startGeneration(false);
  }

  function inventNewSeed() {
    st.seed = (st.seed + 1) & 0xffff;
    startGeneration(false);
  }

  function restartGame() {
    if (!st.cfg || !st.model) return;
    if (st.coding) {
      while (st.session && !st.session.done) stepLlmSession(st.session, true);
      finalizeGeneratedGame();
      return;
    }
    st.paused = false;
    st.sim = new ArcadeSim(st.cfg, st.genreId, st.seed, st.model.sinLut);
    st.lastScoreStr = "";
    st.lastHpStr = "";
    syncInspectorBadge();
    updateLiveHighlights();
  }

  function toggleInspect() {
    if (st.coding) return;
    st.paused = !st.paused;
    syncInspectorBadge();
  }

  // Genre selector bar clicks
  genreBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      selectGenre(Number(btn.dataset.genre), true);
    });
  });

  // Seed stepper & New Game button
  btnSeedPrev.addEventListener("click", () => {
    st.seed = st.seed > 0 ? st.seed - 1 : 65535;
    startGeneration(false);
  });
  btnSeedNext.addEventListener("click", () => {
    st.seed = (st.seed + 1) & 0xffff;
    startGeneration(false);
  });
  seedInputEl.addEventListener("change", () => {
    const val = Math.max(0, Math.min(65535, Number(seedInputEl.value) | 0));
    st.seed = val;
    startGeneration(false);
  });
  btnNewGame.addEventListener("click", () => inventNewSeed());
  btnInspectToggle.addEventListener("click", () => toggleInspect());

  // Display bar controls
  btnPaceLive.addEventListener("click", () => {
    st.liveCode = true;
    btnPaceLive.classList.add("active");
    btnPaceInstant.classList.remove("active");
  });
  btnPaceInstant.addEventListener("click", () => {
    st.liveCode = false;
    btnPaceInstant.classList.add("active");
    btnPaceLive.classList.remove("active");
    if (st.coding && st.session) {
      while (!st.session.done) stepLlmSession(st.session, true);
      finalizeGeneratedGame();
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
    const next = btnCrtToggle.getAttribute("aria-pressed") !== "true";
    btnCrtToggle.setAttribute("aria-pressed", next ? "true" : "false");
    viewportFrame.classList.toggle("crt-on", next);
  });

  // SNES Gamepad Hold & Press bindings
  function bindHoldBtn(id, mask) {
    const el = document.getElementById(id);
    if (!el) return;
    const down = (ev) => {
      ev.preventDefault();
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

  bindHoldBtn("pad-up", BTN_UP);
  bindHoldBtn("pad-down", BTN_DOWN);
  bindHoldBtn("pad-left", BTN_LEFT);
  bindHoldBtn("pad-right", BTN_RIGHT);
  bindHoldBtn("pad-b", BTN_B);
  bindHoldBtn("pad-y", BTN_Y);

  const bindTapBtn = (id, fn) => {
    const el = document.getElementById(id);
    if (!el) return;
    el.addEventListener("click", () => {
      el.classList.add("pressed");
      setTimeout(() => el.classList.remove("pressed"), 110);
      fn();
    });
  };

  bindTapBtn("pad-a", () => inventNewSeed());
  bindTapBtn("pad-x", () => toggleInspect());
  bindTapBtn("pad-l", () => selectGenre(st.genreId - 1, true));
  bindTapBtn("pad-r", () => selectGenre(st.genreId + 1, true));
  bindTapBtn("pad-select", () => selectGenre(st.genreId + 1, true));
  bindTapBtn("pad-start", () => restartGame());

  // Keyboard controls (Arrows / WASD, Space / Z / X, Enter, R, A, Q / E)
  const KEY_TO_MASK = {
    ArrowUp: BTN_UP,
    KeyW: BTN_UP,
    ArrowDown: BTN_DOWN,
    KeyS: BTN_DOWN,
    ArrowLeft: BTN_LEFT,
    KeyA: BTN_LEFT,
    ArrowRight: BTN_RIGHT,
    KeyD: BTN_RIGHT,
    Space: BTN_B,
    KeyZ: BTN_B,
    KeyJ: BTN_Y,
  };

  window.addEventListener("keydown", (ev) => {
    if (ev.target && (ev.target.tagName === "INPUT" || ev.target.tagName === "TEXTAREA")) return;
    if (ev.code === "KeyX" && !ev.repeat) {
      ev.preventDefault();
      toggleInspect();
      return;
    }
    if ((ev.code === "Enter" || ev.code === "KeyR") && !ev.repeat) {
      ev.preventDefault();
      restartGame();
      return;
    }
    if (ev.code === "KeyN" && !ev.repeat) {
      ev.preventDefault();
      inventNewSeed();
      return;
    }
    if (ev.code === "KeyQ" && !ev.repeat) {
      ev.preventDefault();
      selectGenre(st.genreId - 1, true);
      return;
    }
    if (ev.code === "KeyE" && !ev.repeat) {
      ev.preventDefault();
      selectGenre(st.genreId + 1, true);
      return;
    }
    const mask = KEY_TO_MASK[ev.code];
    if (mask) {
      ev.preventDefault();
      st.keyPad |= mask;
    }
  });

  window.addEventListener("keyup", (ev) => {
    const mask = KEY_TO_MASK[ev.code];
    if (mask) st.keyPad &= ~mask;
  });

  window.addEventListener("blur", () => {
    st.keyPad = 0;
    st.btnPad = 0;
  });

  // Main 60 FPS animation loop
  function tick(ts) {
    if (!st.lastTs) st.lastTs = ts;
    const dt = Math.min(50, ts - st.lastTs);
    st.lastTs = ts;

    if (st.model && st.sim) {
      if (st.coding && st.session) {
        // Stream ~18 tokens/sec in Live Code mode so the user sees each bytecode op appear crisply
        st.codeAccumMs += dt;
        const stepMs = 56;
        let stepped = false;
        while (st.codeAccumMs >= stepMs && !st.session.done) {
          st.codeAccumMs -= stepMs;
          stepLlmSession(st.session, true);
          stepped = true;
        }
        if (st.session.done) {
          finalizeGeneratedGame();
        } else if (stepped) {
          st.prog = st.session.prog.slice();
          st.cfg = compileGame(st.prog);
          rebuildRulesInspector(st.prog, st.cfg);
        }
      } else if (!st.paused) {
        st.simAccumMs += dt;
        const frameMs = 1000 / 60;
        let steps = 0;
        while (st.simAccumMs >= frameMs && steps < 3) {
          st.simAccumMs -= frameMs;
          const pad = st.autoBot ? smartBotPad(st.sim) : (st.keyPad | st.btnPad);
          st.sim.stepFrame(pad);
          steps++;
        }
        if (steps > 0) updateLiveHighlights();
      }

      renderArcadeFrame(ctx, {
        sim: st.sim,
        genreId: st.genreId,
        seed: st.seed,
        prog: st.prog,
        coding: st.coding,
        paused: st.paused,
        autoBot: st.autoBot,
        sinLut: st.model.sinLut,
      });
    }

    requestAnimationFrame(tick);
  }

  // Load real trained arcade_llm.bin directly in the browser
  try {
    const resp = await fetch("./ml/out/arcade_llm.bin");
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const buf = await resp.arrayBuffer();
    st.model = parseArcadeBinary(buf);
    loadingOverlay.classList.add("hidden");

    explainer.setModel(st.model);
    codeTour.setModel(st.model);

    // Boot directly into playable SHMUP #0 (instant first boot so screen is immediately alive!)
    startGeneration(true);
    // Step 22 frames with smartBot so the opening frame already shows lively action
    for (let f = 0; f < 22; f++) {
      st.sim.stepFrame(smartBotPad(st.sim));
    }
    updateLiveHighlights();

    requestAnimationFrame(tick);
  } catch (err) {
    loadingOverlay.textContent = `Could not load arcade_llm.bin (${err.message})`;
  }
}

boot();
