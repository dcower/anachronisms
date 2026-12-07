/**
 * Interactive Visual Pipeline & 3D CSG Primitive Builder for SNES AI 3D.
 *
 * 1. Live 4-Stage Pipeline:
 *    - Stage 01: 3-layer x 96-dim MinGRU hidden state heatmap
 *    - Stage 02: Compact 16-48 byte 52-opcode 3D CSG program
 *    - Stage 03: Compiled Cart SRAM vertices & wireframe edges
 *    - Stage 04: Final flat-shaded Lambertian 160x128 Mode 3 render
 * 2. Interactive 3D CSG Primitive Builder:
 *    - Synthesizes real 52-opcode CSG programs from user controls
 *    - Runs Engine B (compileMesh) + Engine C (renderMesh) live on canvas
 */

import {
  CANVAS_W,
  CANVAS_H,
  PROMPT_META,
  PRIM_NAMES,
  OP_ID,
  OP_NAMES,
  OP_HUD_NAMES,
  opCategory,
  bgr555ToHex,
  createLlmSession,
  stepLlmSession,
  compileMesh,
  renderMesh,
  blitFbToImageData,
} from "./mesh3d_engine.js";

function drawMinGruHeatmap(canvas, hLayers, promptMeta) {
  const ctx = canvas.getContext("2d");
  const W = canvas.width;
  const H = canvas.height;
  ctx.fillStyle = "#070b14";
  ctx.fillRect(0, 0, W, H);

  // Header tag
  ctx.fillStyle = "#11182b";
  ctx.fillRect(0, 0, W, 18);
  ctx.fillStyle = "#f2c14e";
  ctx.font = "bold 9px ui-monospace, monospace";
  ctx.fillText(`<${promptMeta.name}> -> h[3][96]`, 6, 12);

  // Draw 3 layers as 3x96 cell bands (24 cols x 4 rows per layer)
  const cellW = 5;
  const cellH = 6;
  const startX = 24;
  for (let l = 0; l < 3; l++) {
    const baseY = 26 + l * 33;
    ctx.fillStyle = "#94a3b8";
    ctx.font = "bold 8px ui-monospace, monospace";
    ctx.fillText(`L${l}`, 6, baseY + 14);
    const row = hLayers[l];
    for (let i = 0; i < 96; i++) {
      const gx = i % 24;
      const gy = (i / 24) | 0;
      const v = row[i]; // -127..127
      const mag = Math.min(1, Math.abs(v) / 110);
      if (v >= 0) {
        const g = Math.round(60 + 180 * mag);
        const b = Math.round(90 + 158 * mag);
        ctx.fillStyle = `rgb(24, ${g}, ${b})`;
      } else {
        const r = Math.round(70 + 175 * mag);
        const g = Math.round(45 + 120 * mag);
        ctx.fillStyle = `rgb(${r}, ${g}, 55)`;
      }
      ctx.fillRect(startX + gx * (cellW + 0.5), baseY + gy * (cellH + 1), cellW, cellH);
    }
  }
}

export function createMesh3dExplainer(model) {
  // ---- 1. 4-Stage Visual Pipeline ----
  const pipePills = document.getElementById("pipe-prompt-pills");
  const cStage0 = document.getElementById("pipe-stage-0");
  const cStage1 = document.getElementById("pipe-stage-1");
  const cStage2 = document.getElementById("pipe-stage-2");
  const cStage3 = document.getElementById("pipe-stage-3");
  const m0 = document.getElementById("pipe-meta-0");
  const m1 = document.getElementById("pipe-meta-1");
  const m2 = document.getElementById("pipe-meta-2");
  const m3 = document.getElementById("pipe-meta-3");

  let pipePromptId = 0;

  function renderPipeline(pId) {
    pipePromptId = pId;
    const meta = PROMPT_META[pId];
    const seed = meta.showcaseSeed;

    const session = createLlmSession(model, pId, seed);
    while (!session.done) stepLlmSession(session);
    const prog = session.prog;
    const mesh = compileMesh(prog, model);

    // Stage 01: MinGRU state heatmap
    drawMinGruHeatmap(cStage0, session.h, meta);
    m0.textContent = `288 B · ${meta.short}`;

    // Stage 02: Compact 3D CSG bytecode
    const frag = document.createDocumentFragment();
    for (let i = 0; i < prog.length; i++) {
      const op = prog[i];
      const sp = document.createElement("span");
      const cat = opCategory(op);
      sp.className = `stage-tok-${cat}`;
      sp.textContent = OP_HUD_NAMES[op];
      frag.appendChild(sp);
    }
    cStage1.replaceChildren(frag);
    m1.textContent = `${prog.length} bytes`;

    // Stage 03: Wireframe + projected vertices
    const wire = renderMesh(mesh, model, {
      yawIdx: 30,
      pitchIdx: 18,
      wireframe: true,
      returnDetails: true,
    });
    const ctx2 = cStage2.getContext("2d");
    const img2 = ctx2.createImageData(CANVAS_W, CANVAS_H);
    blitFbToImageData(wire.fb, model, pId, img2);
    ctx2.putImageData(img2, 0, 0);
    // Highlight projected vertices as bright gold dots
    ctx2.fillStyle = "#facc15";
    for (let v = 0; v < mesh.nVerts; v++) {
      if (wire.projZ[v] >= 0) {
        const vx = wire.projX[v];
        const vy = wire.projY[v];
        if (vx >= 1 && vx < CANVAS_W - 1 && vy >= 1 && vy < CANVAS_H - 1) {
          ctx2.fillRect(vx, vy, 2, 2);
        }
      }
    }
    m2.textContent = `${mesh.nVerts} V · ${mesh.nTris} T`;

    // Stage 04: Solid Lambertian render
    const solid = renderMesh(mesh, model, {
      yawIdx: 30,
      pitchIdx: 18,
      wireframe: false,
    });
    const ctx3 = cStage3.getContext("2d");
    const img3 = ctx3.createImageData(CANVAS_W, CANVAS_H);
    blitFbToImageData(solid.fb, model, pId, img3);
    ctx3.putImageData(img3, 0, 0);
    m3.textContent = `${solid.visibleTris} vis tris`;

    pipePills.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.pid) === pId);
    });
  }

  if (pipePills) {
    const frag = document.createDocumentFragment();
    for (const meta of PROMPT_META) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "seg-btn" + (meta.id === 0 ? " active" : "");
      btn.dataset.pid = String(meta.id);
      btn.textContent = meta.short;
      btn.addEventListener("click", () => renderPipeline(meta.id));
      frag.appendChild(btn);
    }
    pipePills.replaceChildren(frag);
    renderPipeline(0);
  }

  // ---- 2. Interactive 3D CSG Primitive Builder ----
  const bldState = {
    primId: 3, // WING
    sx: 20,
    sy: 8,
    sz: 24,
    px: 24,
    mirror: true,
    rep: 1, // 1, 4, or 6
    matId: 1,
    yaw: 24,
  };

  const bldEls = {
    primPills: document.getElementById("builder-prim-pills"),
    presets: document.getElementById("builder-presets"),
    sx: document.getElementById("bld-sx"),
    sy: document.getElementById("bld-sy"),
    sz: document.getElementById("bld-sz"),
    px: document.getElementById("bld-px"),
    sxVal: document.getElementById("bld-sx-val"),
    syVal: document.getElementById("bld-sy-val"),
    szVal: document.getElementById("bld-sz-val"),
    pxVal: document.getElementById("bld-px-val"),
    mirrorBtn: document.getElementById("bld-mirror-btn"),
    repGroup: document.getElementById("bld-rep-group"),
    matPills: document.getElementById("bld-mat-pills"),
    codeBytes: document.getElementById("bld-code-bytes"),
    codeTokens: document.getElementById("bld-code-tokens"),
    canvas: document.getElementById("builder-canvas"),
    verts: document.getElementById("bld-verts"),
    tris: document.getElementById("bld-tris"),
    vis: document.getElementById("bld-vis"),
    sram: document.getElementById("bld-sram"),
  };

  const bldFb = new Uint8Array(CANVAS_W * CANVAS_H);
  let bldMesh = null;

  function buildOpcodesFromState() {
    const ops = [];
    // Add a small central reference fuselage/core when offset > 0 so symmetry/orbits read clearly
    if (bldState.px > 0) {
      ops.push(OP_ID.MAT_0, OP_ID.SC_LONG, OP_ID.PRISM, OP_ID.HOME);
    }

    ops.push(OP_ID[`MAT_${bldState.matId}`]);
    if (bldState.mirror && bldState.rep === 1) {
      ops.push(OP_ID.MIRROR_ON);
    }

    // Encode TX offset from 0..48 in steps of 12
    let remPx = bldState.px;
    while (remPx >= 24) {
      ops.push(OP_ID.TX_P24);
      remPx -= 24;
    }
    while (remPx >= 12) {
      ops.push(OP_ID.TX_P12);
      remPx -= 12;
    }

    // Encode SX/SY/SZ relative to default 12
    function emitAxisScale(target, upOp, downOp) {
      let cur = 12;
      while (target < cur && cur > 4) {
        ops.push(downOp);
        cur = Math.max(2, cur >> 1);
      }
      while (cur + 6 <= target && cur < 48) {
        ops.push(upOp);
        cur = Math.min(48, cur + 8);
      }
    }
    emitAxisScale(bldState.sx, OP_ID.SC_WIDE, OP_ID.SC_NARROW);
    emitAxisScale(bldState.sy, OP_ID.SC_TALL, OP_ID.SC_FLAT);
    emitAxisScale(bldState.sz, OP_ID.SC_LONG, OP_ID.SC_SHORT);

    if (bldState.rep === 4) {
      ops.push(OP_ID.REP_4, bldState.primId, OP_ID.ROT_Y_90, OP_ID.END_REP);
    } else if (bldState.rep === 6) {
      ops.push(OP_ID.REP_6, bldState.primId, OP_ID.ROT_Y_60, OP_ID.END_REP);
    } else {
      ops.push(bldState.primId);
    }
    ops.push(OP_ID.HALT);
    return ops;
  }

  function rebuildCsgPreview() {
    const ops = buildOpcodesFromState();
    bldMesh = compileMesh(ops, model);

    bldEls.sxVal.textContent = String(bldState.sx);
    bldEls.syVal.textContent = String(bldState.sy);
    bldEls.szVal.textContent = String(bldState.sz);
    bldEls.pxVal.textContent = bldState.px > 0 ? `+${bldState.px}` : "0";

    bldEls.codeBytes.textContent = `${ops.length} bytes`;
    const frag = document.createDocumentFragment();
    for (const op of ops) {
      const span = document.createElement("span");
      span.className = `op-chip cat-${opCategory(op)}`;
      span.textContent = OP_NAMES[op];
      frag.appendChild(span);
    }
    bldEls.codeTokens.replaceChildren(frag);

    bldEls.verts.textContent = `${bldMesh.nVerts} / 160`;
    bldEls.tris.textContent = `${bldMesh.nTris} / 160`;
    const sramBytes = bldMesh.nVerts * 6 + bldMesh.nTris * 8;
    bldEls.sram.textContent = `${sramBytes} B`;

    syncBuilderControls();
    renderBuilderFrame();
  }

  function renderBuilderFrame() {
    if (!bldMesh || !bldEls.canvas) return;
    const res = renderMesh(bldMesh, model, {
      yawIdx: Math.round(bldState.yaw) & 255,
      pitchIdx: 20,
      camDist: 16384,
      outFb: bldFb,
    });
    const ctx = bldEls.canvas.getContext("2d");
    const img = ctx.createImageData(CANVAS_W, CANVAS_H);
    blitFbToImageData(res.fb, model, 0, img);
    ctx.putImageData(img, 0, 0);
    bldEls.vis.textContent = `${res.visibleTris} vis · ${res.culledBackface} culled`;
  }

  function syncBuilderControls() {
    bldEls.sx.value = String(bldState.sx);
    bldEls.sy.value = String(bldState.sy);
    bldEls.sz.value = String(bldState.sz);
    bldEls.px.value = String(bldState.px);

    bldEls.primPills.querySelectorAll(".prim-pill").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.prim) === bldState.primId);
    });
    bldEls.mirrorBtn.classList.toggle("active", bldState.mirror && bldState.rep === 1);
    bldEls.mirrorBtn.setAttribute("aria-pressed", bldState.mirror && bldState.rep === 1 ? "true" : "false");

    bldEls.repGroup.querySelectorAll(".seg-btn").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.rep) === bldState.rep);
    });
    bldEls.matPills.querySelectorAll(".bld-mat-dot").forEach((b) => {
      b.classList.toggle("active", Number(b.dataset.mat) === bldState.matId);
    });
  }

  if (bldEls.primPills) {
    const pFrag = document.createDocumentFragment();
    for (let i = 0; i < PRIM_NAMES.length; i++) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "prim-pill" + (i === bldState.primId ? " active" : "");
      btn.dataset.prim = String(i);
      btn.textContent = PRIM_NAMES[i];
      btn.addEventListener("click", () => {
        bldState.primId = i;
        rebuildCsgPreview();
      });
      pFrag.appendChild(btn);
    }
    bldEls.primPills.replaceChildren(pFrag);

    // 6 Material color dots from Starfighter palette
    const mFrag = document.createDocumentFragment();
    const pal0 = model.palettes[0];
    for (let m = 0; m < 6; m++) {
      const dot = document.createElement("button");
      dot.type = "button";
      dot.className = "bld-mat-dot" + (m === bldState.matId ? " active" : "");
      dot.dataset.mat = String(m);
      dot.style.background = bgr555ToHex(pal0[m * 16 + 12]);
      dot.title = `MAT_${m}`;
      dot.setAttribute("aria-label", `Select material MAT_${m}`);
      dot.addEventListener("click", () => {
        bldState.matId = m;
        rebuildCsgPreview();
      });
      mFrag.appendChild(dot);
    }
    bldEls.matPills.replaceChildren(mFrag);

    bldEls.sx.addEventListener("input", () => { bldState.sx = Number(bldEls.sx.value); rebuildCsgPreview(); });
    bldEls.sy.addEventListener("input", () => { bldState.sy = Number(bldEls.sy.value); rebuildCsgPreview(); });
    bldEls.sz.addEventListener("input", () => { bldState.sz = Number(bldEls.sz.value); rebuildCsgPreview(); });
    bldEls.px.addEventListener("input", () => { bldState.px = Number(bldEls.px.value); rebuildCsgPreview(); });

    bldEls.mirrorBtn.addEventListener("click", () => {
      bldState.rep = 1;
      bldState.mirror = !bldState.mirror;
      rebuildCsgPreview();
    });

    bldEls.repGroup.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        bldState.rep = Number(btn.dataset.rep);
        if (bldState.rep > 1) bldState.mirror = false;
        rebuildCsgPreview();
      });
    });

    const PRESETS = {
      wing: { primId: 3, sx: 28, sy: 6, sz: 24, px: 24, mirror: true, rep: 1, matId: 1 },
      ring: { primId: 4, sx: 12, sy: 24, sz: 12, px: 24, mirror: false, rep: 4, matId: 2 },
      crystal: { primId: 5, sx: 12, sy: 28, sz: 12, px: 24, mirror: false, rep: 6, matId: 3 },
      nose: { primId: 2, sx: 20, sy: 16, sz: 36, px: 0, mirror: false, rep: 1, matId: 0 },
    };

    bldEls.presets.querySelectorAll(".seg-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const p = PRESETS[btn.dataset.bpreset];
        if (!p) return;
        Object.assign(bldState, p);
        bldEls.presets.querySelectorAll(".seg-btn").forEach((b) => b.classList.toggle("active", b === btn));
        rebuildCsgPreview();
      });
    });

    rebuildCsgPreview();

    // Gentle turntable animation for the primitive builder preview
    let lastBld = performance.now();
    function spinBuilder(now) {
      const dt = Math.min(60, now - lastBld);
      lastBld = now;
      bldState.yaw = (bldState.yaw + (dt / 1000) * 26) % 256;
      renderBuilderFrame();
      requestAnimationFrame(spinBuilder);
    }
    requestAnimationFrame(spinBuilder);
  }

  return { renderPipeline };
}
