/**
 * Interactive Code-to-Visual Assembly Walkthrough for SNES SuperFX AI 3D Coder.
 *
 * Pairs verbatim excerpts from rom/src/gsu_mesh3d.asm (verified line numbers)
 * via a dynamic glowing SVG curly brace & connector with live interactive
 * SuperFX GSU-2 hardware visualizations:
 *   01. 1.58-Bit Ternary MatVec & Top-8 Sampler — L417–436, L469–488, L756–761
 *   02. Table-Driven Primitive Emit & X-Mirror  — L1316–1332, L1383–1396
 *   03. FMULT Projection, Backface & Lambert    — L1580–1606, L1721–1737, L1774–1787
 *   04. 256-Bucket Painter Sort & Scanline PLOT — L1898–1911, L2012–2040
 */

import {
  CANVAS_W,
  CANVAS_H,
  OP_NAMES,
  OP_ID,
  createLlmSession,
  stepLlmSession,
  compileMesh,
  renderMesh,
  blitFbToImageData,
  fmult,
  fmultRol,
  clampI8,
  LC_X,
  LC_Y,
  LC_Z,
} from "./mesh3d_engine.js";

const GSU_OPCODES = new Set([
  "lms", "sms", "from", "to", "with", "fmult", "lmult", "mult", "umult",
  "add", "sub", "xor", "bpl", "bmi", "bne", "beq", "bge", "blt", "bcs", "bcc",
  "bra", "hib", "lob", "swap", "move", "moves", "ibt", "iwt", "romb", "ramb",
  "getb", "getbh", "getbs", "inc", "dec", "ldw", "stw", "ldb", "stb", "cmp",
  "or", "and", "lsr", "asr", "rol", "not", "sex", "color", "plot", "rpix",
  "loop", "jmp", "nop", "cache", "cmode", "stop", "macro", "endmacro",
]);

function escHtml(s) {
  return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function highlightGsuLine(raw) {
  const commentIdx = raw.indexOf(";");
  const codePart = commentIdx >= 0 ? raw.slice(0, commentIdx) : raw;
  const commentPart = commentIdx >= 0 ? raw.slice(commentIdx) : "";

  const tokenRe =
    /(^\s*(?:\.[A-Za-z0-9_]+|[A-Za-z_][A-Za-z0-9_]*):)|(\.[A-Za-z0-9_]+)|(%[A-Za-z0-9_]+\([^)]*\))|(#!?\$?[0-9A-Fa-f-]+|!V_[A-Za-z0-9_]+|![A-Za-z0-9_]+)|(\b[rR](?:1[0-5]|[0-9])\b)|(\b[A-Za-z_][A-Za-z0-9_]*\b)/g;

  let out = "";
  let last = 0;
  let m;
  while ((m = tokenRe.exec(codePart)) !== null) {
    if (m.index > last) out += escHtml(codePart.slice(last, m.index));
    const tok = m[0];
    if (m[1] || m[2]) out += `<span class="tok-lbl">${escHtml(tok)}</span>`;
    else if (m[3]) out += `<span class="tok-op">${escHtml(tok)}</span>`;
    else if (m[4]) out += `<span class="tok-imm">${escHtml(tok)}</span>`;
    else if (m[5]) out += `<span class="tok-reg">${escHtml(tok)}</span>`;
    else if (m[6] && GSU_OPCODES.has(tok.toLowerCase())) out += `<span class="tok-op">${escHtml(tok)}</span>`;
    else out += escHtml(tok);
    last = m.index + tok.length;
  }
  if (last < codePart.length) out += escHtml(codePart.slice(last));
  if (commentPart) out += `<span class="tok-cmt">${escHtml(commentPart)}</span>`;
  return out;
}

const STEPS = [
  {
    id: "ternary",
    num: "01",
    shortTitle: "1.58-Bit Dot & Top-8",
    title: "Zero-Skip Ternary MatVec & Top-8 LFSR Sampler",
    blockTag: "Blocks 2 & 4 · $01:8400 / $01:8800",
    lineRange: "L417–435, L469–487, L756–761",
    summary:
      "Each ROM byte holds 4 ternary weights (-1, 0, +1). When a trit decodes as 00, trit_fast() skips the SRAM load completely—turning inner-loop multiplies into sparse adds/subs scaled once per row with FMULT; ROL.",
    lines: [
      [417, "macro trit_fast()"],
      [418, "    lsr                      ; CY = b0"],
      [419, "    bcs ?b0_1"],
      [420, "    lsr                      ; delay slot: CY = b1"],
      [421, "    bcc ?done                ; 00 -> skip (zero SRAM read!)"],
      [423, "    to r2 : ldb (r7)"],
      [424, "    with r2 : sex"],
      [425, "    with r4 : sub r2"],
      [null, "···"],
      [469, ".byte_lp:"],
      [470, "    getb : inc r14"],
      [472, "    %trit_fast() : %trit_fast() : %trit_fast() : %trit_fast()"],
      [476, "    loop : nop"],
      [485, "    from r4 : fmult"],
      [486, "    rol : add r1             ; Q15 row scale + int8 bias"],
      [null, "···"],
      [756, "    ; thresh = ((rng & 0xFF) * sum_w) >> 8 (UMULT + HIB)"],
      [757, "    lob : move r6, r5 : umult r6 : hib"],
    ],
  },
  {
    id: "emit",
    num: "02",
    shortTitle: "3D Emit & X-Mirror",
    title: "Table-Driven Primitive Emit & Automatic Winding Flip",
    blockTag: "Cache Block 7 · $01:8E00",
    lineRange: "L1316–1332, L1383–1395",
    summary:
      "Primitives live in ROM as compact vertex + outward-normal records. On a mirrored pass (MIRROR_ON), Engine B negates wx and swaps v1 and v2 so reflected wings and limbs stay outward-facing CCW with zero extra tables.",
    lines: [
      [1316, "    ; rx = (dx * rc + dz * rs) >> 6"],
      [1317, "    lms r5, (!V_RC) : lms r6, (!V_RS)"],
      [1319, "    from r7 : mult r5 : move r1, r0"],
      [1320, "    from r8 : mult r6 : add r1"],
      [1321, "    asr : asr : asr : asr : asr : asr"],
      [1327, "    lms r1, (!V_MIR_PASS)"],
      [1328, "    moves r1, r1 : beq .wx_nomir : nop"],
      [1329, "    move r1, r0 : sub r0 : sub r1      ; wx = -wx"],
      [1331, "    lob : swap : asr                   ; signed wx << 7 (Q2.14)"],
      [null, "···"],
      [1383, "    ; Store v0, v1, v2 (swapped v1<->v2 if mirrored!), mat_id"],
      [1385, "    lms r0, (!V_MIR_PASS)"],
      [1386, "    moves r0, r0 : bne .t_mir_idx : nop"],
      [1391, ".t_mir_idx:"],
      [1392, "    from r3 : add r10 : stb (r9) : inc r9"],
      [1393, "    from r2 : add r10 : stb (r9) : inc r9"],
    ],
  },
  {
    id: "cullshade",
    num: "03",
    shortTitle: "Project, Cull & Shade",
    title: "FMULT Projection, 32-Bit Backface Cull & Lambertian Shade",
    blockTag: "Blocks 9–11 · $01:9200–$01:9600",
    lineRange: "L1580–1606, L1721–1736, L1775–1787",
    summary:
      "Vertices project via one INV_Z_LUT lookup and FMULT. Each triangle checks 32-bit signed screen area with LMULT to drop backfaces early, then dots its face normal against the object-space key light into a 16-shade ramp.",
    lines: [
      [1580, "    lms r6, (!V_R20) : from r7 : to r3 : fmult"],
      [1581, "    lms r6, (!V_R21) : from r8 : fmult : with r3 : add r0"],
      [1582, "    lms r6, (!V_R22) : from r9 : fmult : with r3 : add r0"],
      [1594, "    add r0 : iwt r1, #!OFF_INV_Z : to r14 : add r1"],
      [1604, "    from r3 : fmult : ibt r1, #80 : add r1"],
      [null, "···"],
      [1721, "    ; Exact 32-bit Signed Area Backface Cull (keep iff P1 < P2)"],
      [1722, "    lms r1, (!V_SX0) : lms r0, (!V_SX1) : sub r1 : move r6, r0"],
      [1724, "    lmult                            ; P1 = (sx1-sx0)*(sy2-sy0)"],
      [1729, "    lmult                            ; P2 = (sy1-sy0)*(sx2-sx0)"],
      [1730, "    from r7 : cmp r0 : blt .go_shade : nop"],
      [null, "···"],
      [1775, "    ldb (r9) : inc r9 : lms r1, (!V_LX) : mult r1 : move r4, r0"],
      [1776, "    ldb (r9) : inc r9 : lms r1, (!V_LY) : mult r1 : with r4 : add r0"],
      [1777, "    ldb (r9) : lms r1, (!V_LZ) : mult r1 : add r4"],
      [1784, "    lsr : lsr : lsr : lsr            ; r0 = shade (0..15)"],
      [1787, "    iwt r1, #32 : add r1 : add r2    ; col = 32 + (mat<<4) + shade"],
    ],
  },
  {
    id: "raster",
    num: "04",
    shortTitle: "Buckets & Scanline PLOT",
    title: "256-Bucket Painter Sort & Division-Free Q10.6 Scanlines",
    blockTag: "Blocks 12–13 · $01:9800–$01:9A00",
    lineRange: "L1898–1909, L2012–2040",
    summary:
      "Front-facing triangles walk back-to-front from bucket 255 to 0. Edge slopes come from one FMULT; ROL against INV_DY_LUT, and the tightest inner loop is just LOOP / PLOT—streaming straight into 8bpp Mode 3 bitplanes.",
    lines: [
      [1898, "    ; da_q6 = step_q6(x2-x0, y2-y0) via INV_DY_LUT"],
      [1903, "    from r7 : sub r3                 ; dx = x2 - x0"],
      [1904, "    iwt r6, #128 : lmult             ; r4 = dx << 7"],
      [1906, "    add r0 : iwt r1, #!OFF_INV_DY : to r14 : add r1"],
      [1907, "    to r6 : getb : inc r14 : with r6 : getbh"],
      [1908, "    from r4 : fmult : rol            ; division-free Q10.6 slope!"],
      [null, "···"],
      [2012, "    ; lx = ((xa_q6 << 2) >> 8) - 48; rx = ((xb_q6 << 2) >> 8) - 48"],
      [2013, "    from r4 : add r4 : add r0 : hib : sub r8"],
      [2014, "    move r1, r0                      ; r1 = lx"],
      [2034, "    sub r1 : inc r0                  ; span len = rx - lx + 1"],
      [2036, "    move r12, r0 : move r13, r15"],
      [2038, ".px_lp:"],
      [2039, "    loop"],
      [2040, "    plot                             ; auto-increments R1!"],
    ],
  },
];

export function createMesh3dCodeTour(root, model) {
  if (!root || !model) return null;

  let activeIdx = 0;
  let playing = false;
  let playTimer = null;

  // Prepare Starfighter sample data for interactive tour panes
  const demoSession = createLlmSession(model, 0, 1);
  const step0Res = stepLlmSession(demoSession);
  while (!demoSession.done) stepLlmSession(demoSession);
  const demoProg = demoSession.prog;
  const demoMesh = compileMesh(demoProg, model);

  // Build shell HTML
  root.innerHTML = `
    <div class="ct-shell">
      <div class="ct-toolbar">
        <div class="ct-file-meta">
          <span class="ct-file-badge">rom/src/gsu_mesh3d.asm</span>
          <span class="ct-hw-note">15 I-Cache Blocks · 512 B max each · Bank $41</span>
        </div>
        <div class="ct-step-pills" id="ct-step-pills"></div>
        <div class="ct-controls">
          <button type="button" class="ct-btn" id="ct-prev">← Prev</button>
          <button type="button" class="ct-btn ct-btn-play" id="ct-play">▶ Auto Tour</button>
          <button type="button" class="ct-btn" id="ct-next">Next →</button>
        </div>
      </div>

      <div class="ct-stage" id="ct-stage">
        <div class="ct-editor">
          <div class="ct-editor-head">
            <span class="ct-dots"><i></i><i></i><i></i></span>
            <span class="ct-editor-file">gsu_mesh3d.asm</span>
            <span class="ct-editor-range" id="ct-editor-range"></span>
          </div>
          <div class="ct-code-body" id="ct-code-body"></div>
        </div>

        <div class="ct-bridge" id="ct-bridge" aria-hidden="true">
          <svg class="ct-bridge-svg" id="ct-bridge-svg">
            <defs>
              <linearGradient id="m3d-brace-grad" x1="0%" y1="0%" x2="100%" y2="0%">
                <stop offset="0%" stop-color="#f2c14e" />
                <stop offset="100%" stop-color="#20e8f8" />
              </linearGradient>
              <filter id="m3d-brace-glow" x="-40%" y="-40%" width="180%" height="180%">
                <feGaussianBlur stdDeviation="2.2" result="b" />
                <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>
            <path id="ct-brace-path" class="ct-brace-stroke" fill="none" />
            <path id="ct-conn-glow" class="ct-conn-glow" fill="none" />
            <path id="ct-conn-path" class="ct-conn-stroke" fill="none" />
            <path id="ct-conn-pulse" class="ct-conn-pulse" fill="none" />
            <circle id="ct-conn-dot" class="ct-conn-dot" r="4" />
          </svg>
        </div>

        <div class="ct-mobile-link">
          <span class="ct-mobile-link-line"></span>
          <span id="ct-mobile-link-lbl">Step 01 · Live Hardware State</span>
          <span class="ct-mobile-link-line"></span>
        </div>

        <div class="ct-visual-col">
          <div class="ct-visual-card" id="ct-visual-card">
            <div class="ct-vis-head">
              <span class="ct-vis-step" id="ct-vis-step">STEP 01</span>
              <span class="ct-vis-tag" id="ct-vis-tag"></span>
            </div>
            <h3 class="ct-vis-title" id="ct-vis-title"></h3>
            <p class="ct-vis-desc" id="ct-vis-desc"></p>

            <!-- Pane 0: Ternary Trit Unpack & Top-8 Sampler -->
            <div class="ct-pane" id="ct-pane-0">
              <div class="ct-mini-ctrl">
                <div class="ct-slider-lbl">
                  <span>Inspect packed ROM weight byte (4 trits)</span>
                  <strong class="mono" id="ct-byte-hex">$00</strong>
                </div>
                <input type="range" class="studio-range" id="ct-byte-slider" min="0" max="23" step="1" value="3" />
              </div>
              <div class="ct-trit-strip" id="ct-trit-strip"></div>
              <div class="ct-canvas-cap">Live Step-0 Top-8 Logit Distribution (&lt;STARFIGHTER&gt;, Seed #1)</div>
              <div class="ct-topk-list" id="ct-topk-list"></div>
            </div>

            <!-- Pane 1: Primitive Emit & X-Mirror Winding -->
            <div class="ct-pane" id="ct-pane-1" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-emit-canvas" width="160" height="128"></canvas>
                <div class="ct-canvas-cap" id="ct-emit-cap">WING primitive at TX=+24</div>
              </div>
              <div class="ct-inline-actions">
                <button type="button" class="ct-act-btn active" id="ct-emit-mirror-btn">MIRROR_ON (Flip v1↔v2)</button>
                <button type="button" class="ct-act-btn" id="ct-emit-rot-btn">Rotate +45°</button>
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg"><span class="ct-reg-k">V_MIR_PASS</span><span class="ct-reg-v gold" id="ct-reg-mir">0 + 1</span></div>
                <div class="ct-reg"><span class="ct-reg-k">WINDING</span><span class="ct-reg-v cyan" id="ct-reg-wind">v0,v2,v1</span></div>
                <div class="ct-reg"><span class="ct-reg-k">EMITTED</span><span class="ct-reg-v emerald" id="ct-reg-em">12V · 16T</span></div>
              </div>
            </div>

            <!-- Pane 2: FMULT Projection, Backface Cull & Lambert Shade -->
            <div class="ct-pane" id="ct-pane-2" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-cull-canvas" width="160" height="128"></canvas>
                <div class="ct-canvas-cap" id="ct-cull-cap">Object-space light L_model = Rᵀ · L_cam</div>
              </div>
              <div class="ct-mini-ctrl">
                <div class="ct-slider-lbl">
                  <span>Camera Orbit Yaw (SIN_LUT index 0..255)</span>
                  <strong class="mono" id="ct-yaw-val">24</strong>
                </div>
                <input type="range" class="studio-range" id="ct-yaw-slider" min="0" max="255" step="2" value="24" />
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg"><span class="ct-reg-k">VISIBLE FRONT</span><span class="ct-reg-v emerald" id="ct-reg-vis">0</span></div>
                <div class="ct-reg"><span class="ct-reg-k">BACKFACE CULLED</span><span class="ct-reg-v gold" id="ct-reg-culled">0</span></div>
                <div class="ct-reg"><span class="ct-reg-k">L_MODEL (X,Y,Z)</span><span class="ct-reg-v cyan" id="ct-reg-light">0,0,0</span></div>
              </div>
            </div>

            <!-- Pane 3: 256-Bucket Painter Sort & Scanline PLOT -->
            <div class="ct-pane" id="ct-pane-3" hidden>
              <div class="ct-canvas-box">
                <canvas id="ct-rast-canvas" width="160" height="128"></canvas>
                <div class="ct-canvas-cap" id="ct-rast-cap">Back-to-front painter traversal (bucket 255 → 0)</div>
              </div>
              <div class="ct-mini-ctrl">
                <div class="ct-slider-lbl">
                  <span>Triangles Drawn (Far → Near)</span>
                  <strong class="mono" id="ct-tri-val">0 / 0</strong>
                </div>
                <input type="range" class="studio-range" id="ct-tri-slider" min="1" max="34" step="1" value="34" />
              </div>
              <div class="ct-reg-grid">
                <div class="ct-reg"><span class="ct-reg-k">DEPTH BUCKETS</span><span class="ct-reg-v gold">256 LIFO</span></div>
                <div class="ct-reg"><span class="ct-reg-k">EDGE SLOPE</span><span class="ct-reg-v cyan">FMULT;ROL</span></div>
                <div class="ct-reg"><span class="ct-reg-k">PIXELS PLOTTED</span><span class="ct-reg-v emerald" id="ct-reg-px">0</span></div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  `;

  // Populate step pills & assembly blocks
  const pillsWrap = root.querySelector("#ct-step-pills");
  const codeBody = root.querySelector("#ct-code-body");
  const rangeEl = root.querySelector("#ct-editor-range");
  const visStep = root.querySelector("#ct-vis-step");
  const visTag = root.querySelector("#ct-vis-tag");
  const visTitle = root.querySelector("#ct-vis-title");
  const visDesc = root.querySelector("#ct-vis-desc");
  const mobLbl = root.querySelector("#ct-mobile-link-lbl");

  STEPS.forEach((st, idx) => {
    const pill = document.createElement("button");
    pill.type = "button";
    pill.className = "ct-pill";
    pill.innerHTML = `<span class="ct-pill-num">${st.num}</span><span>${st.shortTitle}</span>`;
    pill.addEventListener("click", () => { stopAuto(); selectStep(idx); });
    pillsWrap.appendChild(pill);

    const blk = document.createElement("div");
    blk.className = "ct-block";
    blk.dataset.idx = String(idx);
    const linesHtml = st.lines
      .map(([ln, src]) => {
        if (ln === null) {
          return `<span class="ct-line ct-ellipsis"><span class="ct-ln"></span><span class="ct-src">···</span></span>`;
        }
        return `<span class="ct-line"><span class="ct-ln">${ln}</span><span class="ct-src">${highlightGsuLine(src)}</span></span>`;
      })
      .join("");
    blk.innerHTML = `
      <div class="ct-block-banner">
        <span class="ct-block-num">${st.num}</span>
        <span class="ct-block-name">${escHtml(st.shortTitle)}</span>
        <span class="ct-block-tag">${escHtml(st.blockTag)}</span>
      </div>
      <div class="ct-code-scroll"><pre class="ct-pre">${linesHtml}</pre></div>
    `;
    blk.addEventListener("click", () => { stopAuto(); selectStep(idx); });
    codeBody.appendChild(blk);
  });

  // ---- Pane 0: Ternary Byte Unpack & Top-8 ----
  const byteSlider = root.querySelector("#ct-byte-slider");
  const byteHex = root.querySelector("#ct-byte-hex");
  const tritStrip = root.querySelector("#ct-trit-strip");
  const topkList = root.querySelector("#ct-topk-list");

  function renderPane0() {
    const idx = Number(byteSlider.value);
    const wRow = model.layers[0].wZ.weights;
    let byteVal = 0;
    const cells = [];
    for (let j = 0; j < 4; j++) {
      const w = wRow[idx * 4 + j];
      const code = w === 1 ? 1 : w === -1 ? 2 : 0;
      byteVal |= code << (j * 2);
      const bits = code.toString(2).padStart(2, "0");
      const cls = w === 1 ? "is-pos" : w === -1 ? "is-neg" : "is-zero";
      const opTxt = w === 1 ? "+x[k]" : w === -1 ? "−x[k]" : "SKIP";
      cells.push(`<div class="ct-trit-cell ${cls}"><div class="ct-trit-bits">trit ${j} · ${bits}</div><div class="ct-trit-op">${opTxt}</div></div>`);
    }
    byteHex.textContent = `Byte #${idx} = $${byteVal.toString(16).toUpperCase().padStart(2, "0")}`;
    tritStrip.innerHTML = cells.join("");

    if (step0Res && step0Res.topK) {
      topkList.innerHTML = step0Res.topK
        .map((item) => {
          const pct = Math.round(item.prob * 100);
          return `<div class="ct-topk-row ${item.chosen ? "is-chosen" : ""}">
            <span>${OP_NAMES[item.id]}</span>
            <div class="ct-topk-track"><div class="ct-topk-fill" style="width:${Math.max(4, pct)}%"></div></div>
            <span>${pct}%</span>
          </div>`;
        })
        .join("");
    }
  }
  byteSlider.addEventListener("input", renderPane0);
  renderPane0();

  // ---- Pane 1: Primitive Emit & X-Mirror ----
  let emitMirrored = true;
  let emitRotCount = 0;
  const emitCanvas = root.querySelector("#ct-emit-canvas");
  const emitCap = root.querySelector("#ct-emit-cap");
  const emitMirBtn = root.querySelector("#ct-emit-mirror-btn");
  const emitRotBtn = root.querySelector("#ct-emit-rot-btn");

  function renderPane1() {
    const ops = [OP_ID.MAT_0, OP_ID.SC_LONG, OP_ID.PRISM, OP_ID.HOME, OP_ID.MAT_1];
    if (emitMirrored) ops.push(OP_ID.MIRROR_ON);
    ops.push(OP_ID.TX_P24, OP_ID.SC_WIDE, OP_ID.SC_WIDE, OP_ID.SC_FLAT, OP_ID.SC_LONG);
    for (let r = 0; r < emitRotCount; r++) ops.push(OP_ID.ROT_Y_45);
    ops.push(OP_ID.WING, OP_ID.HALT);

    const mesh = compileMesh(ops, model);
    const res = renderMesh(mesh, model, { yawIdx: 28, pitchIdx: 22 });
    const ctx = emitCanvas.getContext("2d");
    const img = ctx.createImageData(CANVAS_W, CANVAS_H);
    blitFbToImageData(res.fb, model, 0, img);
    ctx.putImageData(img, 0, 0);

    emitMirBtn.classList.toggle("active", emitMirrored);
    emitCap.textContent = emitMirrored
      ? `MIRROR_ON active · yaw=${emitRotCount * 45}° (swapped v1↔v2)`
      : `Single side only · yaw=${emitRotCount * 45}°`;
    root.querySelector("#ct-reg-mir").textContent = emitMirrored ? "0 + 1" : "0 only";
    root.querySelector("#ct-reg-wind").textContent = emitMirrored ? "v0,v2,v1" : "v0,v1,v2";
    root.querySelector("#ct-reg-em").textContent = `${mesh.nVerts}V · ${mesh.nTris}T`;
  }
  emitMirBtn.addEventListener("click", () => { emitMirrored = !emitMirrored; renderPane1(); });
  emitRotBtn.addEventListener("click", () => { emitRotCount = (emitRotCount + 1) % 8; renderPane1(); });
  renderPane1();

  // ---- Pane 2: Projection, Backface Cull & Lambertian Shade ----
  const cullCanvas = root.querySelector("#ct-cull-canvas");
  const yawSlider = root.querySelector("#ct-yaw-slider");
  const yawVal = root.querySelector("#ct-yaw-val");

  function renderPane2() {
    const yaw = Number(yawSlider.value);
    yawVal.textContent = String(yaw);
    const res = renderMesh(demoMesh, model, {
      yawIdx: yaw,
      pitchIdx: 18,
      returnDetails: true,
    });
    const ctx = cullCanvas.getContext("2d");
    const img = ctx.createImageData(CANVAS_W, CANVAS_H);
    blitFbToImageData(res.fb, model, 0, img);
    ctx.putImageData(img, 0, 0);

    root.querySelector("#ct-reg-vis").textContent = `${res.visibleTris} / ${demoMesh.nTris}`;
    root.querySelector("#ct-reg-culled").textContent = String(res.culledBackface);
    root.querySelector("#ct-reg-light").textContent = res.lightModel.join(",");
  }
  yawSlider.addEventListener("input", renderPane2);
  renderPane2();

  // ---- Pane 3: 256-Bucket Painter Sort & Scanline PLOT ----
  const rastCanvas = root.querySelector("#ct-rast-canvas");
  const triSlider = root.querySelector("#ct-tri-slider");
  const triVal = root.querySelector("#ct-tri-val");

  // Compute sorted visible triangles once for painter order scrubbing
  function getPainterOrder(mesh, yawIdx, pitchIdx) {
    const sinLut = model.sinLut;
    const invZLut = model.invZLut;
    const sy = sinLut[yawIdx & 255];
    const cy = sinLut[(yawIdx + 64) & 255];
    const sp = sinLut[pitchIdx & 255];
    const cp = sinLut[(pitchIdx + 64) & 255];
    const r00 = cy, r02 = sy;
    const r10 = fmultRol(sp, sy), r11 = cp, r12 = fmultRol(-sp, cy);
    const r20 = fmultRol(-cp, sy), r21 = sp, r22 = fmultRol(cp, cy);
    const lx = clampI8(fmultRol(LC_X, r00) + fmultRol(LC_Y, r10) + fmultRol(LC_Z, r20));
    const ly = clampI8(fmultRol(LC_Y, r11) + fmultRol(LC_Z, r21));
    const lz = clampI8(fmultRol(LC_X, r02) + fmultRol(LC_Y, r12) + fmultRol(LC_Z, r22));

    const px = new Int16Array(mesh.nVerts);
    const py = new Int16Array(mesh.nVerts);
    const pz = new Int16Array(mesh.nVerts).fill(-1);
    for (let v = 0; v < mesh.nVerts; v++) {
      const vz = fmult(mesh.vertX[v], r20) + fmult(mesh.vertY[v], r21) + fmult(mesh.vertZ[v], r22) + 20480;
      if (vz < 8192) continue;
      const zIdx = (vz - 8192) >> 7;
      if (zIdx > 255) continue;
      const invZ = invZLut[zIdx];
      const vx = fmult(mesh.vertX[v], r00) + fmult(mesh.vertZ[v], r02);
      const vy = fmult(mesh.vertX[v], r10) + fmult(mesh.vertY[v], r11) + fmult(mesh.vertZ[v], r12);
      px[v] = 80 + fmult(vx, invZ);
      py[v] = 64 - fmult(vy, invZ);
      pz[v] = zIdx;
    }

    const buckets = Array.from({ length: 256 }, () => []);
    for (let t = 0; t < mesh.nTris; t++) {
      const i0 = mesh.triV0[t], i1 = mesh.triV1[t], i2 = mesh.triV2[t];
      if (pz[i0] < 0 || pz[i1] < 0 || pz[i2] < 0) continue;
      const sx0 = px[i0], sy0 = py[i0], sx1 = px[i1], sy1 = py[i1], sx2 = px[i2], sy2 = py[i2];
      if ((sx1 - sx0) * (sy2 - sy0) - (sy1 - sy0) * (sx2 - sx0) >= 0) continue;
      let dot = (mesh.triNx[t] * lx + mesh.triNy[t] * ly + mesh.triNz[t] * lz) >> 7;
      dot = Math.max(-128, Math.min(127, dot));
      const shade = (dot + 128) >> 4;
      const col = 32 + (mesh.triMat[t] << 4) + shade;
      const tz = Math.min(255, (pz[i0] + pz[i1] + pz[i2]) >> 1);
      buckets[tz].unshift({ x0: sx0, y0: sy0, x1: sx1, y1: sy1, x2: sx2, y2: sy2, col, tz });
    }
    const ordered = [];
    for (let b = 255; b >= 0; b--) {
      for (const item of buckets[b]) ordered.push(item);
    }
    return ordered;
  }

  const painterTris = getPainterOrder(demoMesh, 32, 20);
  triSlider.max = String(Math.max(1, painterTris.length));
  triSlider.value = String(painterTris.length);

  function renderPane3() {
    const count = Number(triSlider.value);
    triVal.textContent = `${count} / ${painterTris.length}`;
    const fb = new Uint8Array(CANVAS_W * CANVAS_H);
    const invDy = model.invDyLut;
    let pxCount = 0;

    for (let k = 0; k < count && k < painterTris.length; k++) {
      let { x0, y0, x1, y1, x2, y2, col } = painterTris[k];
      if (y0 > y1) { [x0, x1] = [x1, x0]; [y0, y1] = [y1, y0]; }
      if (y1 > y2) { [x1, x2] = [x2, x1]; [y1, y2] = [y2, y1]; }
      if (y0 > y1) { [x0, x1] = [x1, x0]; [y0, y1] = [y1, y0]; }
      if (y0 >= y2) continue;
      let xa = ((x0 + 48) << 6) + 32;
      const da = fmultRol((x2 - x0) << 7, invDy[y2 - y0]);
      const fillSpan = (yStart, yEnd, xbInit, db) => {
        let xb = xbInit;
        for (let y = yStart; y < yEnd; y++) {
          if (y >= 0 && y < CANVAS_H) {
            let lx = (xa >> 6) - 48;
            let rx = (xb >> 6) - 48;
            if (lx > rx) { const t = lx; lx = rx; rx = t; }
            const a = Math.max(0, lx);
            const b = Math.min(CANVAS_W - 1, rx);
            const row = y * CANVAS_W;
            for (let x = a; x <= b; x++) { fb[row + x] = col; pxCount++; }
          }
          xa = ((xa + da) << 16) >> 16;
          xb = ((xb + db) << 16) >> 16;
        }
      };
      if (y0 < y1) fillSpan(y0, y1, ((x0 + 48) << 6) + 32, fmultRol((x1 - x0) << 7, invDy[y1 - y0]));
      if (y1 < y2) fillSpan(y1, y2, ((x1 + 48) << 6) + 32, fmultRol((x2 - x1) << 7, invDy[y2 - y1]));
    }

    const ctx = rastCanvas.getContext("2d");
    const img = ctx.createImageData(CANVAS_W, CANVAS_H);
    blitFbToImageData(fb, model, 0, img);
    ctx.putImageData(img, 0, 0);
    root.querySelector("#ct-reg-px").textContent = `${pxCount} px`;
  }
  triSlider.addEventListener("input", renderPane3);
  renderPane3();

  // ---- Dynamic SVG Curly Brace Connector ----
  function updateBridge() {
    const bridge = root.querySelector("#ct-bridge");
    const activeBlk = codeBody.querySelector(`.ct-block[data-idx="${activeIdx}"]`);
    const visCard = root.querySelector("#ct-visual-card");
    if (!bridge || !activeBlk || !visCard || bridge.offsetParent === null) return;

    const brRect = bridge.getBoundingClientRect();
    const blkRect = activeBlk.getBoundingClientRect();
    const cardRect = visCard.getBoundingClientRect();

    const yTop = Math.max(6, blkRect.top - brRect.top + 8);
    const yBot = Math.min(brRect.height - 6, blkRect.bottom - brRect.top - 8);
    const yMid = (yTop + yBot) / 2;
    const targetY = Math.max(24, Math.min(brRect.height - 24, cardRect.top - brRect.top + 56));

    const braceD = `M 2 ${yTop} Q 12 ${yTop} 12 ${Math.min(yMid, yTop + 12)} L 12 ${Math.max(yTop, yMid - 8)} Q 12 ${yMid} 20 ${yMid} Q 12 ${yMid} 12 ${Math.min(yBot, yMid + 8)} L 12 ${Math.max(yMid, yBot - 12)} Q 12 ${yBot} 2 ${yBot}`;
    const connD = `M 20 ${yMid} C 36 ${yMid}, 38 ${targetY}, 54 ${targetY}`;

    root.querySelector("#ct-brace-path").setAttribute("d", braceD);
    root.querySelector("#ct-conn-glow").setAttribute("d", connD);
    root.querySelector("#ct-conn-path").setAttribute("d", connD);
    root.querySelector("#ct-conn-pulse").setAttribute("d", connD);
    const dot = root.querySelector("#ct-conn-dot");
    dot.setAttribute("cx", "54");
    dot.setAttribute("cy", String(targetY));
  }

  function selectStep(idx) {
    activeIdx = ((idx % STEPS.length) + STEPS.length) % STEPS.length;
    const st = STEPS[activeIdx];

    pillsWrap.querySelectorAll(".ct-pill").forEach((p, i) => p.classList.toggle("active", i === activeIdx));
    codeBody.querySelectorAll(".ct-block").forEach((b, i) => b.classList.toggle("is-active", i === activeIdx));
    for (let i = 0; i < STEPS.length; i++) {
      root.querySelector(`#ct-pane-${i}`).hidden = i !== activeIdx;
    }

    rangeEl.textContent = st.lineRange;
    visStep.textContent = `STEP ${st.num}`;
    visTag.textContent = st.blockTag;
    visTitle.textContent = st.title;
    visDesc.textContent = st.summary;
    mobLbl.textContent = `Step ${st.num} · ${st.shortTitle}`;

    const activeBlk = codeBody.querySelector(`.ct-block[data-idx="${activeIdx}"]`);
    if (activeBlk) {
      const top = activeBlk.offsetTop - 24;
      codeBody.scrollTo({ top: Math.max(0, top), behavior: "smooth" });
    }
    requestAnimationFrame(updateBridge);
  }

  const playBtn = root.querySelector("#ct-play");
  function stopAuto() {
    playing = false;
    if (playTimer) clearInterval(playTimer);
    playTimer = null;
    playBtn.classList.remove("active");
    playBtn.textContent = "▶ Auto Tour";
  }

  playBtn.addEventListener("click", () => {
    if (playing) {
      stopAuto();
    } else {
      playing = true;
      playBtn.classList.add("active");
      playBtn.textContent = "❚❚ Pause";
      playTimer = setInterval(() => selectStep(activeIdx + 1), 4200);
    }
  });
  root.querySelector("#ct-prev").addEventListener("click", () => { stopAuto(); selectStep(activeIdx - 1); });
  root.querySelector("#ct-next").addEventListener("click", () => { stopAuto(); selectStep(activeIdx + 1); });

  codeBody.addEventListener("scroll", () => requestAnimationFrame(updateBridge));
  window.addEventListener("resize", () => requestAnimationFrame(updateBridge));

  selectStep(0);

  return {
    onShow() {
      requestAnimationFrame(updateBridge);
    },
  };
}
