/**
 * Interactive Visual Pipeline & Zero-Memorization Generalization Explorer
 * for SNES AI Sketch.
 *
 * Driven directly by live inference from sketch_llm.bin (zero baked tables!).
 */

import {
  OP_SHORT,
  OP_IS_SUB,
  buildFeaturesInt,
  computeInterUnion,
  describeInstr,
  drawBeveled16x16,
  synthesizeFullInt,
} from "./sketch_engine.js";

const PIPELINE_SHAPE_IDS = [2, 5, 0, 9, 1, 3]; // HOUSE, CROWN, HEART, LETTER A, SMILEY, SWORD

const SHAPE_BLURBS = {
  HEART: "Inverted triangle body first, then subtractive notch carving for the upper cleft",
  SMILEY: "Round disc face first, then subtractive rectangles carve eyes and mouth",
  HOUSE: "Coarse house body and pitched roof first, then subtractive carving for door and windows",
  SWORD: "Diagonal blade, crossguard, and handle notch in just 3 drawing primitives",
  STAR: "Central core and crossbar first, then point carving and lower leg stroke",
  CROWN: "Bold horizontal band first, then alternating additive peaks and subtractive notches",
  MUG: "Outer cup silhouette first, then large subtractive rectangle hollows the interior",
  CAT: "Compact body block followed by subtractive ear notch in 2 primitives",
  TREE: "Canopy disc and trunk column first, then layered diagonal boughs and edge trim",
  "LETTER A": "Solid block first, then subtractive carving punches out the legs and upper counter",
  INVADER: "Wide torso block first, then corner and antenna carving shapes the silhouette",
  KEY: "Bow and shaft first, then subtractive disc hollows the ring and carves key teeth",
};

function prepHiRes(canvas) {
  if (canvas.width !== 320 || canvas.height !== 256) {
    canvas.width = 320;
    canvas.height = 256;
  }
  const ctx = canvas.getContext("2d");
  ctx.save();
  ctx.scale(2, 2);
  return { ctx, W: 160, H: 128 };
}

function drawStage0Residual(canvas, target, prevRendered) {
  const { ctx, W, H } = prepHiRes(canvas);
  ctx.fillStyle = "#080c18";
  ctx.fillRect(0, 0, W, H);

  // Left: 16x16 residual grid (5px/cell = 80x80 at x=12, y=14)
  drawBeveled16x16(ctx, 12, 14, 5, target, prevRendered, "diff");

  // Extract 576-dim features to draw exact row/col missing & extra projection bars
  const v = buildFeaturesInt(target, prevRendered);

  // Right margin bars: row missing (emerald) + row extra (coral)
  const barX = 98;
  for (let y = 0; y < 16; y++) {
    const py = 14 + y * 5;
    const missPx = Math.round((v[512 + y] / 48) * 24);
    const overPx = Math.round((v[544 + y] / 48) * 24);
    ctx.fillStyle = "#141d34";
    ctx.fillRect(barX, py, 24, 4);
    ctx.fillRect(barX + 28, py, 24, 4);
    if (missPx > 0) {
      ctx.fillStyle = "#24e068";
      ctx.fillRect(barX, py, missPx, 4);
    }
    if (overPx > 0) {
      ctx.fillStyle = "#ff4058";
      ctx.fillRect(barX + 28, py, overPx, 4);
    }
  }

  // Bottom margin bars: col missing (emerald)
  const colY = 98;
  for (let x = 0; x < 16; x++) {
    const px = 12 + x * 5;
    const missH = Math.round((v[528 + x] / 48) * 16);
    const overH = Math.round((v[560 + x] / 48) * 16);
    ctx.fillStyle = "#141d34";
    ctx.fillRect(px, colY, 4, 16);
    if (missH > 0) {
      ctx.fillStyle = "#24e068";
      ctx.fillRect(px, colY + (16 - missH), 4, missH);
    } else if (overH > 0) {
      ctx.fillStyle = "#ff4058";
      ctx.fillRect(px, colY + (16 - overH), 4, overH);
    }
  }

  ctx.font = "bold 7.5px ui-monospace, monospace";
  ctx.fillStyle = "#98a2b3";
  ctx.fillText("16×16 DIFF", 12, 10);
  ctx.fillStyle = "#24e068";
  ctx.fillText("+ROW", 98, 10);
  ctx.fillStyle = "#ff5c70";
  ctx.fillText("-ROW", 126, 10);
  ctx.fillStyle = "#667085";
  ctx.fillText("COL SUMS", 12, 123);
  ctx.fillStyle = "#f2c14e";
  ctx.fillText("576 B", 104, 123);
  ctx.restore();
}

function drawStage1Logits(canvas, stepRec) {
  const { ctx, W, H } = prepHiRes(canvas);
  ctx.fillStyle = "#080c18";
  ctx.fillRect(0, 0, W, H);

  ctx.font = "bold 7.5px ui-monospace, monospace";
  ctx.fillStyle = "#98a2b3";
  ctx.fillText("OP HEAD LOGITS (INT8)", 8, 12);

  const logits = stepRec && stepRec.logitsOp ? stepRec.logitsOp : null;
  if (!logits) {
    ctx.fillStyle = "#667085";
    ctx.fillText("HALT (EARLY STOP)", 28, 68);
    ctx.restore();
    return;
  }

  const topSet = new Set(stepRec.topOps || []);
  const winOp = stepRec.cmd ? stepRec.cmd[0] : -1;
  const maxAbs = Math.max(16, ...logits.slice(0, 9).map((v) => Math.abs(v)));

  for (let op = 0; op < 9; op++) {
    const y = 20 + op * 11.5;
    const lv = logits[op];
    const isWin = op === winOp;
    const isTop = topSet.has(op);
    const isSub = OP_IS_SUB[op];

    ctx.font = isWin ? "bold 7.5px ui-monospace, monospace" : "7px ui-monospace, monospace";
    ctx.fillStyle = isWin ? "#f2c14e" : isSub ? "#ff8c9b" : "#cbd5e1";
    ctx.fillText(OP_SHORT[op], 8, y + 7);

    // Zero-centered bar from x=48..134 (mid=91)
    const mid = 91;
    const half = 40;
    ctx.fillStyle = "#141d34";
    ctx.fillRect(48, y + 1, 86, 7);
    ctx.fillStyle = "#2b3a5e";
    ctx.fillRect(mid, y, 1, 9);

    const bw = Math.max(1, Math.round((Math.abs(lv) / maxAbs) * half));
    ctx.fillStyle = isWin ? "#f2c14e" : isTop ? "#24d8f8" : lv >= 0 ? "#3b82f6" : "#475569";
    if (lv >= 0) {
      ctx.fillRect(mid, y + 1, bw, 7);
    } else {
      ctx.fillRect(mid - bw, y + 1, bw, 7);
    }

    ctx.fillStyle = isWin ? "#f2c14e" : "#98a2b3";
    ctx.fillText(String(lv), 137, y + 7);
  }
  ctx.restore();
}

function renderStage2Candidates(container, stepRec) {
  container.innerHTML = "";
  const cands = stepRec && stepRec.candidates ? stepRec.candidates : [];
  if (!cands.length) {
    container.innerHTML = `<div class="cand-row"><span>Early stop (100% or blank)</span></div>`;
    return;
  }

  // Sort copy by IoU desc so top tested candidates are clear, flagging the winning instruction
  const winAsm = stepRec.asm;
  const shown = [...cands]
    .sort((a, b) => b.inter * a.union - a.inter * b.union)
    .slice(0, 7);

  for (const c of shown) {
    const isWin = stepRec.improved && c.asm === winAsm;
    const isSub = OP_IS_SUB[c.cmd[0]];
    const row = document.createElement("div");
    row.className = `cand-row${isWin ? " is-win" : ""}${isSub ? " is-sub" : ""}`;
    row.innerHTML = `
      <span class="cand-op">${isWin ? "★ " : ""}${c.asm}</span>
      <span>${c.iouPct}%</span>
    `;
    container.appendChild(row);
  }
}

function drawStage3Result(canvas, target, nextRendered, stepRec) {
  const { ctx, W, H } = prepHiRes(canvas);
  ctx.fillStyle = "#080c18";
  ctx.fillRect(0, 0, W, H);

  // Left: Clean AI canvas (5px/cell = 80x80 at x=10, y=18)
  drawBeveled16x16(ctx, 10, 18, 5, target, nextRendered, "ai");

  // Right: Mini diff canvas (3px/cell = 48x48 at x=102, y=18)
  drawBeveled16x16(ctx, 102, 18, 3, target, nextRendered, "diff");

  ctx.font = "bold 7.5px ui-monospace, monospace";
  ctx.fillStyle = "#ffb828";
  ctx.fillText("AI CANVAS", 10, 12);
  ctx.fillStyle = "#24d8f8";
  ctx.fillText("NEXT DIFF", 102, 12);

  // Metrics block bottom-right
  const m = computeInterUnion(nextRendered, target);
  ctx.fillStyle = "#eef1f6";
  ctx.font = "bold 11px ui-monospace, monospace";
  ctx.fillText(`${m.iouPct}% IoU`, 102, 82);
  ctx.font = "7.5px ui-monospace, monospace";
  ctx.fillStyle = "#24e068";
  ctx.fillText(`+${m.missing} miss`, 102, 94);
  ctx.fillStyle = "#ff5c70";
  ctx.fillText(`-${m.overdrawn} extra`, 102, 104);

  // Bottom bar: committed instruction
  ctx.fillStyle = "#121a30";
  ctx.fillRect(8, 108, W - 16, 14);
  ctx.font = "bold 8px ui-monospace, monospace";
  const isSub = stepRec && stepRec.cmd && OP_IS_SUB[stepRec.cmd[0]];
  ctx.fillStyle = stepRec && !stepRec.improved ? "#98a2b3" : isSub ? "#ff7a8a" : "#34d399";
  ctx.fillText(stepRec ? `COMMIT: ${stepRec.asm}` : "HALT", 13, 118);
  ctx.restore();
}

export function createSketchExplainer({ onLoadPreset }) {
  const shapePillsEl = document.getElementById("pipe-shape-pills");
  const stepPillsEl = document.getElementById("pipe-step-pills");
  const stepSummaryEl = document.getElementById("pipe-step-summary");
  const c0 = document.getElementById("pipe-stage-0");
  const c1 = document.getElementById("pipe-stage-1");
  const c2 = document.getElementById("pipe-stage-2");
  const c3 = document.getElementById("pipe-stage-3");
  const meta0 = document.getElementById("pipe-meta-0");
  const meta2 = document.getElementById("pipe-meta-2");
  const meta3 = document.getElementById("pipe-meta-3");

  const oodBoardEl = document.getElementById("ood-board");
  const sculptTitleEl = document.getElementById("sculpt-title");
  const sculptSubEl = document.getElementById("sculpt-sub");
  const sculptStripEl = document.getElementById("sculpt-strip");
  const loadIntoDeckBtn = document.getElementById("btn-load-into-deck");

  let model = null;
  let allResults = [];
  let pipePresetId = 2; // HOUSE
  let pipeStepIdx = 3;  // Step 4 (first SUB carving op on HOUSE!)
  let sculptPresetId = 2;

  function renderPipeline() {
    if (!model || !allResults.length) return;
    const preset = model.presets[pipePresetId];
    const res = allResults[pipePresetId];
    const maxIdx = Math.max(0, res.trace.length - 1);
    if (pipeStepIdx > maxIdx) pipeStepIdx = maxIdx;

    // Rebuild step pills
    stepPillsEl.innerHTML = "";
    res.trace.forEach((tr, idx) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `seg-btn${idx === pipeStepIdx ? " active" : ""}`;
      const isSub = OP_IS_SUB[tr.cmd[0]];
      btn.textContent = tr.cmd[0] === 9 ? `S${idx + 1} HALT` : `S${idx + 1} ${isSub ? "−" : "+"}`;
      btn.addEventListener("click", () => {
        pipeStepIdx = idx;
        renderPipeline();
      });
      stepPillsEl.appendChild(btn);
    });

    const stepRec = res.trace[pipeStepIdx];
    const prevCanv = res.snapshots[pipeStepIdx];
    const nextCanv = res.snapshots[pipeStepIdx + 1];

    if (stepSummaryEl && stepRec) {
      stepSummaryEl.textContent = `${preset.name} · Step ${pipeStepIdx + 1}: ${stepRec.asm} (${stepRec.prevIouPct}% → ${stepRec.iouPct}%)`;
    }
    if (meta0) {
      const pm = computeInterUnion(prevCanv, preset.grid);
      meta0.textContent = `+${pm.missing} / -${pm.overdrawn} px`;
    }
    if (meta2 && stepRec) meta2.textContent = `${stepRec.nCands} cands tested`;
    if (meta3 && stepRec) meta3.textContent = `${stepRec.prevIouPct}% → ${stepRec.iouPct}% IoU`;

    if (c0) drawStage0Residual(c0, preset.grid, prevCanv);
    if (c1) drawStage1Logits(c1, stepRec);
    if (c2) renderStage2Candidates(c2, stepRec);
    if (c3) drawStage3Result(c3, preset.grid, nextCanv, stepRec);
  }

  function renderSculptInspector() {
    if (!model || !allResults.length) return;
    const preset = model.presets[sculptPresetId];
    const res = allResults[sculptPresetId];
    const drawOps = res.trace.filter((t) => t.cmd[0] !== 9);

    if (sculptTitleEl) {
      sculptTitleEl.textContent = `${preset.name} — ${res.iouPct}% IoU in ${drawOps.length} primitives`;
    }
    if (sculptSubEl) {
      sculptSubEl.textContent = SHAPE_BLURBS[preset.name] || "Closed-loop additive and subtractive sculpting";
    }

    if (oodBoardEl) {
      oodBoardEl.querySelectorAll(".ood-card").forEach((el) => {
        el.classList.toggle("active", Number(el.dataset.pid) === sculptPresetId);
      });
    }

    if (!sculptStripEl) return;
    sculptStripEl.innerHTML = "";

    drawOps.forEach((tr, idx) => {
      const isSub = OP_IS_SUB[tr.cmd[0]];
      const cell = document.createElement("div");
      cell.className = `sculpt-cell${isSub ? " is-sub" : ""}`;
      cell.title = describeInstr(tr.cmd);

      const cv = document.createElement("canvas");
      cv.width = 64;
      cv.height = 64;
      drawBeveled16x16(cv.getContext("2d"), 0, 0, 4, preset.grid, res.snapshots[idx + 1], "diff");

      const opEl = document.createElement("div");
      opEl.className = "sculpt-op";
      opEl.textContent = `${idx + 1}. ${tr.asm}`;

      const iouEl = document.createElement("div");
      iouEl.className = "sculpt-iou";
      iouEl.textContent = `${tr.iouPct}% IoU`;

      cell.appendChild(cv);
      cell.appendChild(opEl);
      cell.appendChild(iouEl);
      sculptStripEl.appendChild(cell);
    });
  }

  function buildOodBoard() {
    if (!oodBoardEl || !model) return;
    oodBoardEl.innerHTML = "";
    // Sort by IoU descending for clean visual hierarchy
    const order = model.presets
      .map((p, idx) => ({ id: idx, name: p.name, res: allResults[idx] }))
      .sort((a, b) => b.res.iouPct - a.res.iouPct);

    for (const item of order) {
      const drawCount = item.res.trace.filter((t) => t.cmd[0] !== 9).length;
      const subCount = item.res.trace.filter((t) => OP_IS_SUB[t.cmd[0]]).length;
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `ood-card${item.id === sculptPresetId ? " active" : ""}`;
      btn.dataset.pid = String(item.id);
      btn.innerHTML = `
        <div class="ood-card-top">
          <span class="ood-card-name">${item.name}</span>
          <span class="ood-card-pct">${item.res.iouPct}%</span>
        </div>
        <div class="ood-bar-track"><div class="ood-bar-fill" style="width:${item.res.iouPct}%"></div></div>
        <div class="ood-card-meta">${drawCount} ops · ${subCount} carve</div>
      `;
      btn.addEventListener("click", () => {
        sculptPresetId = item.id;
        renderSculptInspector();
      });
      oodBoardEl.appendChild(btn);
    }
  }

  function setModel(loadedModel) {
    model = loadedModel;
    // Synthesize all 12 unseen shapes live from sketch_llm.bin (captures candidates for pipeline view)
    allResults = model.presets.map((p) => synthesizeFullInt(model, p.grid, true));

    if (shapePillsEl) {
      shapePillsEl.innerHTML = "";
      PIPELINE_SHAPE_IDS.forEach((pid) => {
        const p = model.presets[pid];
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = `seg-btn${pid === pipePresetId ? " active" : ""}`;
        btn.textContent = p.name;
        btn.addEventListener("click", () => {
          pipePresetId = pid;
          // Jump to first SUB op if present so the user sees carving right away
          const firstSub = allResults[pid].trace.findIndex((t) => OP_IS_SUB[t.cmd[0]]);
          pipeStepIdx = firstSub >= 0 ? firstSub : 0;
          shapePillsEl.querySelectorAll(".seg-btn").forEach((b) => b.classList.remove("active"));
          btn.classList.add("active");
          renderPipeline();
        });
        shapePillsEl.appendChild(btn);
      });
    }

    buildOodBoard();
    renderPipeline();
    renderSculptInspector();
  }

  if (loadIntoDeckBtn) {
    loadIntoDeckBtn.addEventListener("click", () => {
      if (onLoadPreset) onLoadPreset(sculptPresetId);
      const vp = document.getElementById("viewport");
      if (vp) vp.scrollIntoView({ behavior: "smooth", block: "start" });
    });
  }

  return { setModel };
}
