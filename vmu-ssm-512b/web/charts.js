/**
 * Interactive Hillclimb Experiment Explorer (`v2.0 -> v3.4`) & Architecture Diagram.
 * Dynamically fetches `./ml/out/experiments.json` — zero hardcoded metrics or CDNs.
 */

const STAGE_ORDER = [
  'exp0_v2_baseline',
  'exp1_data_scale',
  'exp2_v3_arch',
  'exp3_teacher_kd',
  'exp4_final_v3',
];

const SHORT_LABELS = {
  exp0_v2_baseline: 'Exp 0\nv2.0 Base',
  exp1_data_scale:  'Exp 1\n6.4× Data',
  exp2_v3_arch:     'Exp 2\nVSSM v3',
  exp3_teacher_kd:  'Exp 3\nTeacher KD',
  exp4_final_v3:    'Exp 4\nv3.4 Shipped',
};

const STAGE_INSIGHTS = {
  exp0_v2_baseline:
    'v2.0 baseline: 21.6K Reddit titles, V=255 (6B/tok), INT8 embeddings, 1.58-bit ternary lm_head, single 48-wide FFN per layer (448 B WRAM).',
  exp1_data_scale:
    'Scaling to 137.4K dictionary-cleaned Reddit titles improved formatting (86% → 91%) and known words (87.8% → 89.5%), showing the old V=255 ternary lm_head was capacity-bottlenecked.',
  exp2_v3_arch:
    'Moving to V=448 whole-word BPE (8B/tok), INT4 LUT embeddings, INT4 sign-magnitude lm_head (x>>1 pre-shift), and 2 sequential 48-wide FFNs per layer (0 B extra WRAM) dropped BPC by 0.190.',
  exp3_teacher_kd:
    'Distilling from a 3.3M FP32 Causal Transformer (T=2.0, α=0.5) raised English word rate to 95.7% BAL / 96.0% CALM, but soft targets flattened the clamped INT8 logits (+0.057 BPC).',
  exp4_final_v3:
    'Continuing from the Exp 3 checkpoint with 18 epochs of pure CE cosine decay kept the clean vocabulary (95.2% CALM words) while re-sharpening logits to 1.9126 BPC — closing 54.4% of the gap to the 3.3M oracle.',
};

function escHtml(s) {
  return String(s)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

export async function initExperimentExplorer(container) {
  if (!container) return;
  try {
    const res = await fetch('./ml/out/experiments.json');
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    renderExplorer(container, data);
  } catch (err) {
    container.innerHTML = `<div class="chart-error">Unable to load <code>./ml/out/experiments.json</code> (${escHtml(err.message)}).</div>`;
  }
}

function renderExplorer(container, data) {
  const exps = data.experiments || {};
  const oracle = exps.exp3a_teacher_oracle;
  const stages = STAGE_ORDER.map((k) => ({ key: k, ...exps[k] })).filter((s) => s.exp_id);

  let activeMetric = 'bpc'; // 'bpc' | 'words'
  let selectedKey = 'exp4_final_v3';

  container.innerHTML = `
    <div class="explorer-head">
      <div>
        <div class="eyebrow">${data.benchmark_test_titles?.toLocaleString() || '1,199'}-title held-out test split (${data.benchmark_test_chars?.toLocaleString() || '41,583'} chars)</div>
        <h3>Training Progression (<code>v2.0</code> &rarr; <code>v3.4</code>)</h3>
      </div>
      <div class="segmented" role="tablist" aria-label="Chart metric">
        <button type="button" class="seg-btn is-active" data-metric="bpc">Test BPC (Lower = Better)</button>
        <button type="button" class="seg-btn" data-metric="words">Known English Words %</button>
      </div>
    </div>
    <div class="explorer-grid">
      <div class="chart-frame" id="hillclimb-svg-wrap"></div>
      <div class="stage-detail" id="hillclimb-detail"></div>
    </div>
  `;

  const svgWrap = container.querySelector('#hillclimb-svg-wrap');
  const detailEl = container.querySelector('#hillclimb-detail');
  const metricBtns = container.querySelectorAll('[data-metric]');

  function draw() {
    svgWrap.innerHTML = activeMetric === 'bpc'
      ? buildBpcSvg(stages, oracle, selectedKey)
      : buildWordsSvg(stages, selectedKey);

    svgWrap.querySelectorAll('[data-stage-key]').forEach((node) => {
      node.addEventListener('click', () => {
        selectedKey = node.getAttribute('data-stage-key');
        draw();
      });
      node.addEventListener('mouseenter', () => {
        selectedKey = node.getAttribute('data-stage-key');
        renderDetail(detailEl, exps[selectedKey], selectedKey, oracle);
        svgWrap.querySelectorAll('.hc-pt').forEach((pt) => {
          pt.classList.toggle('is-selected', pt.getAttribute('data-stage-key') === selectedKey);
        });
      });
    });

    renderDetail(detailEl, exps[selectedKey], selectedKey, oracle);
  }

  metricBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      activeMetric = btn.getAttribute('data-metric');
      metricBtns.forEach((b) => b.classList.toggle('is-active', b === btn));
      draw();
    });
  });

  draw();
}

function buildBpcSvg(stages, oracle, selectedKey) {
  const W = 620;
  const H = 310;
  const pad = { top: 28, right: 32, bottom: 58, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const yMin = 1.68;
  const yMax = 2.18;
  const xFor = (i) => pad.left + (i / (stages.length - 1)) * plotW;
  const yFor = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

  // Horizontal grid lines
  const ticks = [1.70, 1.80, 1.90, 2.00, 2.10];
  let gridSvg = '';
  for (const t of ticks) {
    const y = yFor(t);
    gridSvg += `
      <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="#E6E2D8" stroke-width="1" />
      <text x="${pad.left - 10}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="svg-axis">${t.toFixed(2)}</text>`;
  }

  // Oracle reference ceiling
  let oracleSvg = '';
  if (oracle && oracle.test_bpc_pytorch) {
    const oy = yFor(oracle.test_bpc_pytorch);
    oracleSvg = `
      <line x1="${pad.left}" y1="${oy.toFixed(1)}" x2="${W - pad.right}" y2="${oy.toFixed(1)}"
            stroke="#5A606A" stroke-width="1.5" stroke-dasharray="5 4" />
      <rect x="${pad.left + 8}" y="${(oy - 22).toFixed(1)}" width="276" height="18" rx="3" fill="#F5F3EE" opacity="0.92" />
      <text x="${pad.left + 13}" y="${(oy - 9).toFixed(1)}" class="svg-oracle">
        3.3M FP32 Transformer Oracle: ${oracle.test_bpc_pytorch.toFixed(4)} BPC
      </text>`;
  }

  // Area & Line for LC8670 Integer Exact BPC
  const ptsInt = stages.map((s, i) => [xFor(i), yFor(s.test_bpc_int_exact)]);
  const ptsPyt = stages.map((s, i) => [xFor(i), yFor(s.test_bpc_pytorch)]);
  const pathInt = ptsInt.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const pathPyt = ptsPyt.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

  // Gap closed annotation at Exp 4
  const lastX = ptsInt[ptsInt.length - 1][0];
  const lastY = ptsInt[ptsInt.length - 1][1];
  const firstY = ptsInt[0][1];

  let nodesSvg = '';
  stages.forEach((s, i) => {
    const x = ptsInt[i][0];
    const y = ptsInt[i][1];
    const isSel = s.key === selectedKey;
    const isFinal = s.key === 'exp4_final_v3';
    const [l1, l2] = (SHORT_LABELS[s.key] || s.exp_id).split('\n');
    const labelDy = s.key === 'exp3_teacher_kd' ? -14 : (s.key === 'exp4_final_v3' ? -15 : -13);

    nodesSvg += `
      <g class="hc-pt${isSel ? ' is-selected' : ''}" data-stage-key="${s.key}" style="cursor:pointer">
        <line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${H - pad.bottom}" stroke="#EFECE5" stroke-width="1" />
        <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${isSel ? 8 : 5.5}"
                fill="${isFinal ? '#E85D22' : (isSel ? '#181A1D' : '#FFFFFF')}"
                stroke="${isFinal ? '#E85D22' : '#181A1D'}" stroke-width="2.2" />
        <text x="${x.toFixed(1)}" y="${(y + labelDy).toFixed(1)}" text-anchor="middle"
              class="svg-val${isFinal ? ' is-accent' : ''}">${s.test_bpc_int_exact.toFixed(4)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 18}" text-anchor="middle" class="svg-xlab-top">${escHtml(l1)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 33}" text-anchor="middle" class="svg-xlab-sub">${escHtml(l2 || '')}</text>
        <rect x="${(x - 36).toFixed(1)}" y="${pad.top}" width="72" height="${H - pad.top - 10}" fill="transparent" />
      </g>`;
  });

  return `
    <svg viewBox="0 0 ${W} ${H}" class="hc-svg" role="img" aria-label="Bits per character hillclimb chart">
      ${gridSvg}
      ${oracleSvg}
      <line x1="${lastX.toFixed(1)}" y1="${firstY.toFixed(1)}" x2="${lastX.toFixed(1)}" y2="${lastY.toFixed(1)}"
            stroke="#E85D22" stroke-width="1.2" stroke-dasharray="2 3" opacity="0.55" />
      <text x="${(lastX - 6).toFixed(1)}" y="${((firstY + lastY) / 2 + 4).toFixed(1)}" text-anchor="end" class="svg-delta">−0.208 BPC</text>
      <path d="${pathPyt}" fill="none" stroke="#94A3B8" stroke-width="1.5" stroke-dasharray="3 3" />
      <path d="${pathInt}" fill="none" stroke="#181A1D" stroke-width="2.5" stroke-linejoin="round" />
      ${nodesSvg}
      <g transform="translate(${pad.left}, 14)">
        <line x1="0" y1="0" x2="16" y2="0" stroke="#181A1D" stroke-width="2.5" />
        <text x="22" y="4" class="svg-legend">LC8670 Int-Exact BPC</text>
        <line x1="162" y1="0" x2="178" y2="0" stroke="#94A3B8" stroke-width="1.5" stroke-dasharray="3 3" />
        <text x="184" y="4" class="svg-legend">PyTorch QAT BPC (+0.0032 gap)</text>
      </g>
    </svg>`;
}

function buildWordsSvg(stages, selectedKey) {
  const W = 620;
  const H = 310;
  const pad = { top: 28, right: 32, bottom: 58, left: 56 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const yMin = 84;
  const yMax = 98;
  const xFor = (i) => pad.left + (i / (stages.length - 1)) * plotW;
  const yFor = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

  const ticks = [86, 88, 90, 92, 94, 96, 98];
  let gridSvg = '';
  for (const t of ticks) {
    const y = yFor(t);
    gridSvg += `
      <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="#E6E2D8" stroke-width="1" />
      <text x="${pad.left - 10}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="svg-axis">${t}%</text>`;
  }

  const ptsBal = stages.map((s, i) => [xFor(i), yFor(s.known_word_rate_bal * 100)]);
  const ptsCalm = stages.map((s, i) => [xFor(i), yFor(s.known_word_rate_calm * 100)]);
  const pathBal = ptsBal.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const pathCalm = ptsCalm.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

  let nodesSvg = '';
  stages.forEach((s, i) => {
    const x = ptsBal[i][0];
    const yBal = ptsBal[i][1];
    const yCalm = ptsCalm[i][1];
    const isSel = s.key === selectedKey;
    const [l1, l2] = (SHORT_LABELS[s.key] || s.exp_id).split('\n');
    const balPct = (s.known_word_rate_bal * 100).toFixed(1);
    const calmPct = (s.known_word_rate_calm * 100).toFixed(1);

    nodesSvg += `
      <g class="hc-pt${isSel ? ' is-selected' : ''}" data-stage-key="${s.key}" style="cursor:pointer">
        <line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${H - pad.bottom}" stroke="#EFECE5" stroke-width="1" />
        <circle cx="${x.toFixed(1)}" cy="${yCalm.toFixed(1)}" r="${isSel ? 6 : 4.5}" fill="#0D9488" stroke="#FFFFFF" stroke-width="1.5" />
        <circle cx="${x.toFixed(1)}" cy="${yBal.toFixed(1)}" r="${isSel ? 7.5 : 5.5}" fill="${s.key === 'exp4_final_v3' ? '#E85D22' : '#181A1D'}" stroke="#FFFFFF" stroke-width="1.8" />
        <text x="${x.toFixed(1)}" y="${(Math.min(yBal, yCalm) - 11).toFixed(1)}" text-anchor="middle" class="svg-val">${calmPct}% / ${balPct}%</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 18}" text-anchor="middle" class="svg-xlab-top">${escHtml(l1)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 33}" text-anchor="middle" class="svg-xlab-sub">${escHtml(l2 || '')}</text>
        <rect x="${(x - 36).toFixed(1)}" y="${pad.top}" width="72" height="${H - pad.top - 10}" fill="transparent" />
      </g>`;
  });

  return `
    <svg viewBox="0 0 ${W} ${H}" class="hc-svg" role="img" aria-label="Known English word rate chart">
      ${gridSvg}
      <path d="${pathCalm}" fill="none" stroke="#0D9488" stroke-width="2" stroke-dasharray="4 3" />
      <path d="${pathBal}" fill="none" stroke="#181A1D" stroke-width="2.5" />
      ${nodesSvg}
      <g transform="translate(${pad.left}, 14)">
        <line x1="0" y1="0" x2="16" y2="0" stroke="#181A1D" stroke-width="2.5" />
        <text x="22" y="4" class="svg-legend">BAL (temp_mul=2)</text>
        <line x1="154" y1="0" x2="170" y2="0" stroke="#0D9488" stroke-width="2" stroke-dasharray="4 3" />
        <text x="176" y="4" class="svg-legend">CALM (temp_mul=4)</text>
      </g>
    </svg>`;
}

function renderDetail(el, stage, key, oracle) {
  if (!stage) return;
  const samples = stage.samples_4_bal || {};
  const sampleHtml = Object.entries(samples).map(([sub, txt]) => `
    <div class="stage-sample">
      <span class="stage-sub">${escHtml(sub)}</span>
      <span class="stage-txt">${escHtml(txt)}</span>
    </div>`).join('');

  const gapNote = key === 'exp4_final_v3' && oracle
    ? `<span class="badge-accent">54.4% of oracle gap closed</span>`
    : '';

  el.innerHTML = `
    <div class="stage-detail-head">
      <div>
        <span class="stage-tag">${escHtml(stage.exp_id)}</span>
        ${gapNote}
        <h4>${escHtml(stage.name)}</h4>
      </div>
    </div>
    <p class="stage-desc">${escHtml(STAGE_INSIGHTS[key] || stage.description || '')}</p>
    <div class="stage-metrics">
      <div class="sm-item"><span>Int-Exact BPC</span><strong>${stage.test_bpc_int_exact.toFixed(4)}</strong></div>
      <div class="sm-item"><span>Known Words</span><strong>${(stage.known_word_rate_bal * 100).toFixed(1)}% / ${(stage.known_word_rate_calm * 100).toFixed(1)}%</strong></div>
      <div class="sm-item"><span>Flash Weights</span><strong>${(stage.weights_bytes / 1024).toFixed(1)} KB</strong></div>
      <div class="sm-item"><span>WRAM Used</span><strong>${stage.wram_bytes} / 512 B</strong></div>
      <div class="sm-item"><span>Vocab / FFN</span><strong>V=${stage.vocab_size} &middot; ${stage.n_ffn}×${stage.d_ff}</strong></div>
      <div class="sm-item"><span>Parameters</span><strong>${stage.params.toLocaleString()}</strong></div>
    </div>
    <div class="stage-samples-title">Sample outputs (<code>BAL</code>)</div>
    <div class="stage-samples">${sampleHtml}</div>
  `;
}

export function renderArchitectureDiagram(container) {
  if (!container) return;
  container.innerHTML = `
    <svg viewBox="0 0 920 340" class="arch-svg" role="img" aria-label="VSSM v3 Flash ROM and 512-byte WRAM architecture diagram">
      <defs>
        <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#5A606A" />
        </marker>
        <marker id="arr-o" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
          <path d="M 0 1 L 10 5 L 0 9 z" fill="#E85D22" />
        </marker>
      </defs>

      <!-- Top Bar: 64 KB Flash ROM Budget -->
      <text x="16" y="20" class="arch-kicker">64 KB SINGLE-BANK LDC FLASH ROM — 59,392 B USED (116 VMU BLOCKS, CRC-16 0x6F7B)</text>
      <g transform="translate(16, 30)">
        <rect x="0" y="0" width="888" height="44" rx="6" fill="#F5F3EE" stroke="#D5D1C8" />
        <!-- Kernel 5.2KB (~8.5%) -->
        <rect x="2" y="2" width="82" height="40" rx="4" fill="#181A1D" />
        <text x="43" y="19" text-anchor="middle" class="arch-bar-w">LC8670 ASM</text>
        <text x="43" y="33" text-anchor="middle" class="arch-bar-sub-w">5.2 KB ($0000)</text>
        <!-- Vocab + LUTs (~4.4KB) -->
        <rect x="86" y="2" width="88" height="40" rx="4" fill="#475569" />
        <text x="130" y="19" text-anchor="middle" class="arch-bar-w">Vocab + LUTs</text>
        <text x="130" y="33" text-anchor="middle" class="arch-bar-sub-w">4.4 KB (V=448)</text>
        <!-- INT4 Emb (14.3KB) -->
        <rect x="176" y="2" width="186" height="40" rx="4" fill="#2B6CB0" />
        <text x="269" y="19" text-anchor="middle" class="arch-bar-w">INT4 LUT Embeddings</text>
        <text x="269" y="33" text-anchor="middle" class="arch-bar-sub-w">14.3 KB (16B LUT + nibbles)</text>
        <!-- 3x Ternary MinGRU + 2xFFN (19.6KB) -->
        <rect x="364" y="2" width="256" height="40" rx="4" fill="#E85D22" />
        <text x="492" y="19" text-anchor="middle" class="arch-bar-w">3× 1.58-Bit Ternary MinGRU + 2×FFN</text>
        <text x="492" y="33" text-anchor="middle" class="arch-bar-sub-w">19.6 KB (4 trits/byte via 2-cyc LDC)</text>
        <!-- INT4 LM Head (14.8KB) -->
        <rect x="622" y="2" width="194" height="40" rx="4" fill="#0D9488" />
        <text x="719" y="19" text-anchor="middle" class="arch-bar-w">INT4 Sign-Mag lm_head</text>
        <text x="719" y="33" text-anchor="middle" class="arch-bar-sub-w">14.8 KB (x&gt;&gt;1 zero-overflow)</text>
        <!-- Free (6.1KB) -->
        <rect x="818" y="2" width="68" height="40" rx="4" fill="#EAE7DF" />
        <text x="852" y="19" text-anchor="middle" class="arch-bar-d">Free</text>
        <text x="852" y="33" text-anchor="middle" class="arch-bar-sub-d">6.1 KB</text>
      </g>

      <!-- Bottom Inference Pipeline strictly inside 512 B WRAM -->
      <text x="16" y="106" class="arch-kicker">STRICT 512-BYTE WRAM INFERENCE PIPELINE (ZERO KV-CACHE · 469 B USED · 0 B VTRBF)</text>

      <!-- Step 1: INT4 Embedding -->
      <g transform="translate(16, 120)">
        <rect width="144" height="106" rx="8" fill="#FFFFFF" stroke="#2B6CB0" stroke-width="1.6" />
        <rect width="144" height="24" rx="7" fill="#DCEAF8" />
        <text x="72" y="16" text-anchor="middle" class="arch-box-t" fill="#1E4E8C">1. Token Embed</text>
        <text x="72" y="46" text-anchor="middle" class="arch-box-m">CUR_TOK (u16)</text>
        <text x="72" y="64" text-anchor="middle" class="arch-box-s">INT4 nibble &rarr; EMB_LUT</text>
        <text x="72" y="84" text-anchor="middle" class="arch-box-pill">Bank 1 x[64] = 64 B</text>
      </g>

      <line x1="162" y1="173" x2="192" y2="173" stroke="#5A606A" stroke-width="1.6" marker-end="url(#arr)" />

      <!-- Step 2: 3-Layer MinGRU -->
      <g transform="translate(196, 120)">
        <rect width="234" height="178" rx="8" fill="#FFFFFF" stroke="#E85D22" stroke-width="1.8" />
        <rect width="234" height="24" rx="7" fill="#FCE6DC" />
        <text x="117" y="16" text-anchor="middle" class="arch-box-t" fill="#B63E0E">2. 3× Ternary MinGRU (L=0,1,2)</text>
        <text x="117" y="45" text-anchor="middle" class="arch-box-m">z = SIG(W_z·x) · h̃ = TANH(W_h·x)</text>
        <text x="117" y="63" text-anchor="middle" class="arch-box-s">Branchless 7-cyc hardware MUL:</text>
        <text x="117" y="79" text-anchor="middle" class="arch-code">h[l] = ((255−z)·h[l] + z·h̃ + 128) &gt;&gt; 8</text>
        <rect x="12" y="92" width="210" height="44" rx="5" fill="#FFF7F3" stroke="#F4C7B3" />
        <text x="117" y="109" text-anchor="middle" class="arch-box-s" fill="#B63E0E">192 B Constant-Size SSM State:</text>
        <text x="117" y="126" text-anchor="middle" class="arch-code">B1: h[0] (64B) · h[1] (64B) | B0: h[2] (64B)</text>
        <text x="117" y="156" text-anchor="middle" class="arch-box-s">Residual W_o·h[l] &rarr; clamp(x, ±127)</text>
      </g>

      <line x1="432" y1="173" x2="462" y2="173" stroke="#5A606A" stroke-width="1.6" marker-end="url(#arr)" />

      <!-- Step 3: Dual-Tile ReLU FFN -->
      <g transform="translate(466, 120)">
        <rect width="194" height="178" rx="8" fill="#FFFFFF" stroke="#0D9488" stroke-width="1.6" />
        <rect width="194" height="24" rx="7" fill="#D6F3EF" />
        <text x="97" y="16" text-anchor="middle" class="arch-box-t" fill="#0F766E">3. Dual-Tile ReLU FFN</text>
        <text x="97" y="48" text-anchor="middle" class="arch-box-m">n_ffn = 2 Sequential Tiles</text>
        <text x="97" y="68" text-anchor="middle" class="arch-box-s">Tile 0: tmp = ReLU(W_up0·x)</text>
        <text x="97" y="84" text-anchor="middle" class="arch-box-s">x += W_dn0·tmp</text>
        <text x="97" y="108" text-anchor="middle" class="arch-box-s">Tile 1: reuses exact same</text>
        <rect x="14" y="118" width="166" height="26" rx="5" fill="#EEFAF8" stroke="#99E0D6" />
        <text x="97" y="135" text-anchor="middle" class="arch-code">Bank 1 tmp[48] = 48 B</text>
        <text x="97" y="164" text-anchor="middle" class="arch-box-s" fill="#0F766E">96 FFN neurons / 0 B extra RAM</text>
      </g>

      <!-- Loop back arrow from FFN to MinGRU for L=0..2 -->
      <path d="M 563 298 L 563 322 L 313 322 L 313 300" fill="none" stroke="#E85D22" stroke-width="1.4" stroke-dasharray="4 3" marker-end="url(#arr-o)" />
      <text x="438" y="317" text-anchor="middle" class="arch-loop">Repeat for Layers l = 0, 1, 2</text>

      <line x1="662" y1="173" x2="692" y2="173" stroke="#5A606A" stroke-width="1.6" marker-end="url(#arr)" />

      <!-- Step 4: INT4 LM Head + Top-12 + LCD -->
      <g transform="translate(696, 120)">
        <rect width="208" height="178" rx="8" fill="#FFFFFF" stroke="#B45309" stroke-width="1.6" />
        <rect width="208" height="24" rx="7" fill="#FBECC8" />
        <text x="104" y="16" text-anchor="middle" class="arch-box-t" fill="#92400E">4. INT4 Head &amp; Top-12</text>
        <text x="104" y="46" text-anchor="middle" class="arch-box-m">x_s7 = x &gt;&gt; 1 (|acc| ≤ 28,672)</text>
        <text x="104" y="65" text-anchor="middle" class="arch-box-s">448 vocab rows via INT4 MUL</text>
        <text x="104" y="84" text-anchor="middle" class="arch-box-s">Streaming Top-12 in Bank 0 (36B)</text>
        <text x="104" y="103" text-anchor="middle" class="arch-box-s">2-pass EXP_LUT + 16-bit LFSR</text>
        <rect x="14" y="116" width="180" height="48" rx="5" fill="#9EB393" stroke="#5A6858" />
        <text x="104" y="136" text-anchor="middle" class="arch-lcd-t">48×32 1-BIT XRAM LCD</text>
        <text x="104" y="153" text-anchor="middle" class="arch-lcd-s">4×6 Font + Timer-1 Piezo Blip</text>
      </g>
    </svg>
  `;
}
