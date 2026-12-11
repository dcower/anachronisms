/**
 * Interactive Training Progression Explorer & Architecture Diagram.
 * Reads `./ml/out/experiments.json` directly — zero external dependencies.
 */

const STAGE_ORDER = [
  'exp0_v2_baseline',
  'exp1_data_scale',
  'exp2_v3_arch',
  'exp3_teacher_kd',
  'exp4_final_v3',
  'v35_zero_asm_lift',
  'v36a_nffn3',
  'v36b_v512',
  'v40_final',
];

const SHORT_LABELS = {
  exp0_v2_baseline:  'v2.0\nBase',
  exp1_data_scale:   'v3.1\n6× Data',
  exp2_v3_arch:      'v3.2\nV=448',
  exp3_teacher_kd:   'v3.3\nKD',
  exp4_final_v3:     'v3.4\nCE Polish',
  v35_zero_asm_lift: 'v3.5\n0-ASM',
  v36a_nffn3:        'v3.6a\n3×FFN',
  v36b_v512:         'v3.6b\nV=512',
  v40_final:         'v4.0\nShipped',
};

const STAGE_BADGES = {
  exp0_v2_baseline:  'Exp 0 · v2.0',
  exp1_data_scale:   'Exp 1 · v3.1',
  exp2_v3_arch:      'Exp 2 · v3.2',
  exp3_teacher_kd:   'Exp 3 · v3.3',
  exp4_final_v3:     'Exp 4 · v3.4',
  v35_zero_asm_lift: 'v3.5 · Zero-ASM',
  v36a_nffn3:        'v3.6a · Ablation',
  v36b_v512:         'v3.6b · Ablation',
  v40_final:         'v4.0 · Shipped ROM',
};

const STAGE_TITLES = {
  exp0_v2_baseline:  'v2.0 Baseline',
  exp1_data_scale:   '6.4× Cleaned Corpus',
  exp2_v3_arch:      '448-Token Vocab, INT4 Head & Dual-Tile FFN',
  exp3_teacher_kd:   '3.29M Transformer Distillation',
  exp4_final_v3:     'v3.4 Cross-Entropy Polish',
  v35_zero_asm_lift: 'Zero-ASM QAT, Viterbi BPE & Ensemble KD',
  v36a_nffn3:        'Zero-ASM 3× Ternary FFN Tiles (144 Units)',
  v36b_v512:         'Zero-ASM V=512 Vocabulary',
  v40_final:         'ALL-INT4 Weight-Tied SSM + Pre-Norm + Conv + Guard',
};

const STAGE_INSIGHTS = {
  exp0_v2_baseline:
    'Initial ROM inside 512 bytes: 21.6K titles, 255-token vocab, ternary head, and one 48-unit FFN per layer in 448 B of RAM.',
  exp1_data_scale:
    'Scaling to 137.4K dictionary-cleaned titles improved word rate, but test BPC stayed flat at 2.124 because the ternary output head remained the bottleneck.',
  exp2_v3_arch:
    'Switching to 448 BPE tokens, INT4 embeddings and output head, and two 48-unit FFN passes sharing the same 48 B scratchpad dropped integer BPC by 0.193.',
  exp3_teacher_kd:
    'Distilling from a 3.29M FP32 Transformer lifted real English words to 96.0%, though soft KD targets flattened the 8-bit logits and raised BPC to 1.988.',
  exp4_final_v3:
    '18 epochs of pure cross-entropy cosine decay sharpened the 8-bit logits while keeping the cleaner vocabulary, reaching 1.913 integer BPC.',
  v35_zero_asm_lift:
    'Drop-in weights for the exact v3.4 ROM: 223.7K corpus, pruned-BPE Viterbi (2.21 chars/tok), learned EMB_LUT, progressive LSQ QAT, Top-24 KD from a 2×9.1M ensemble (1.379 BPC), EMA, and integer polish cut BPC to 1.824.',
  v36a_nffn3:
    'Adding a third ternary FFN tile (151.5K params, 58.2 KB) raised CALM word accuracy to 98.9%, but ternary quantization noise kept test BPC at 1.834.',
  v36b_v512:
    'Widening the vocabulary to 512 tokens (57.9 KB) increased tail sparsity at d=64 and landed at 1.838 BPC, confirming precision and state health were the real bottlenecks.',
  v40_final:
    'Weight-tying INT4 Emb+LM freed 14.3 KB of Flash for ALL-INT4 MinGRU and 2× SiLU4 FFN layers, scale-folded L1 Pre-Norm, Flash-fetched k=3 conv, diagonal state feedback, 2D cursor pos embeddings, per-row lm_head scales, and a 4×12 decode guard. Reaches 1.746 int BPC (+0.0019 quant gap) with 20.4% fewer parameters than v3.4.',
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
    container.innerHTML = `<div class="chart-error">Unable to load training data (${escHtml(err.message)}).</div>`;
  }
}

function renderExplorer(container, data) {
  const exps = data.experiments || {};
  const oracleV3 = exps.exp3a_teacher_oracle;
  const oracleV4 = exps.teacher_v4_448_ens;
  const stages = STAGE_ORDER.map((k) => ({ key: k, ...exps[k] })).filter((s) => s.exp_id);

  let activeMetric = 'bpc'; // 'bpc' | 'words'
  let selectedKey = exps.v40_final ? 'v40_final' : 'exp4_final_v3';

  container.innerHTML = `
    <div class="explorer-head">
      <div>
        <div class="eyebrow">Experiments &middot; 1,199 Held-Out Titles</div>
        <h3>Training Progression (v2.0 &rarr; v4.0)</h3>
      </div>
      <div class="segmented" role="tablist" aria-label="Chart metric">
        <button type="button" class="seg-btn is-active" data-metric="bpc">Bits / Char</button>
        <button type="button" class="seg-btn" data-metric="words">Real English Words</button>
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
      ? buildBpcSvg(stages, oracleV3, oracleV4, selectedKey)
      : buildWordsSvg(stages, selectedKey);

    svgWrap.querySelectorAll('[data-stage-key]').forEach((node) => {
      node.addEventListener('click', () => {
        selectedKey = node.getAttribute('data-stage-key');
        draw();
      });
      node.addEventListener('mouseenter', () => {
        selectedKey = node.getAttribute('data-stage-key');
        renderDetail(detailEl, exps[selectedKey], selectedKey, oracleV3, oracleV4);
        svgWrap.querySelectorAll('.hc-pt').forEach((pt) => {
          pt.classList.toggle('is-selected', pt.getAttribute('data-stage-key') === selectedKey);
        });
      });
    });

    renderDetail(detailEl, exps[selectedKey], selectedKey, oracleV3, oracleV4);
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

function buildBpcSvg(stages, oracleV3, oracleV4, selectedKey) {
  const W = 660;
  const H = 330;
  const pad = { top: 36, right: 34, bottom: 58, left: 50 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const yMin = 1.66;
  const yMax = 2.20;
  const xInset = 22;
  const innerW = plotW - 2 * xInset;
  const xFor = (i) => pad.left + xInset + (i / Math.max(1, stages.length - 1)) * innerW;
  const yFor = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

  const ticks = [1.70, 1.80, 1.90, 2.00, 2.10, 2.20];
  let gridSvg = '';
  for (const t of ticks) {
    const y = yFor(t);
    gridSvg += `
      <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--svg-grid)" stroke-width="1" />
      <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="svg-axis">${t.toFixed(2)}</text>`;
  }

  let oracleSvg = '';
  if (oracleV3 && oracleV3.test_bpc_pytorch) {
    const oy = yFor(oracleV3.test_bpc_pytorch);
    oracleSvg = `
      <line x1="${pad.left}" y1="${oy.toFixed(1)}" x2="${W - pad.right}" y2="${oy.toFixed(1)}"
            stroke="var(--svg-oracle-line)" stroke-width="1.5" stroke-dasharray="5 4" />
      <rect x="${pad.left + 8}" y="${(oy - 23).toFixed(1)}" width="256" height="19" rx="3" fill="var(--svg-oracle-bg)" opacity="0.95" />
      <text x="${pad.left + 13}" y="${(oy - 10).toFixed(1)}" class="svg-oracle">
        3.29M FP32 Transformer: ${oracleV3.test_bpc_pytorch.toFixed(3)} BPC
      </text>`;
  }

  const ptsInt = stages.map((s, i) => [xFor(i), yFor(s.test_bpc_int_exact)]);
  const ptsPyt = stages.map((s, i) => [xFor(i), yFor(s.test_bpc_pytorch)]);
  const pathInt = ptsInt.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const pathPyt = ptsPyt.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

  const firstBpc = stages[0]?.test_bpc_int_exact ?? 2.1204;
  const lastBpc = stages[stages.length - 1]?.test_bpc_int_exact ?? 1.7460;
  const totalDrop = (firstBpc - lastBpc).toFixed(2);
  const lastX = ptsInt[ptsInt.length - 1][0];
  const lastY = ptsInt[ptsInt.length - 1][1];
  const firstY = ptsInt[0][1];

  const colStep = stages.length > 1 ? innerW / (stages.length - 1) : 64;
  const hitW = Math.max(36, Math.floor(colStep - 4));

  let nodesSvg = '';
  stages.forEach((s, i) => {
    const x = ptsInt[i][0];
    const y = ptsInt[i][1];
    const isSel = s.key === selectedKey;
    const isFinal = s.key === 'v40_final';
    const [l1, l2] = (SHORT_LABELS[s.key] || s.exp_id).split('\n');
    const valText = isFinal ? s.test_bpc_int_exact.toFixed(3) : s.test_bpc_int_exact.toFixed(2);
    // Offset v3.6a slightly below dot so v3.5 / v3.6a / v3.6b labels never crowd
    const labelDy = s.key === 'v36a_nffn3' ? 20 : -13;

    nodesSvg += `
      <g class="hc-pt${isSel ? ' is-selected' : ''}" data-stage-key="${s.key}" style="cursor:pointer">
        <line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${H - pad.bottom}" stroke="var(--svg-grid-sub)" stroke-width="1" />
        <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${isSel ? 7.5 : 5}"
                fill="${isFinal ? 'var(--accent)' : (isSel ? 'var(--ink)' : 'var(--svg-dot-bg)')}"
                stroke="${isFinal ? 'var(--accent)' : 'var(--ink)'}" stroke-width="2.1" />
        <text x="${x.toFixed(1)}" y="${(y + labelDy).toFixed(1)}" text-anchor="middle"
              class="svg-val${isFinal ? ' is-accent' : ''}">${valText}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 18}" text-anchor="middle" class="svg-xlab-top">${escHtml(l1)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 34}" text-anchor="middle" class="svg-xlab-sub">${escHtml(l2 || '')}</text>
        <rect x="${(x - hitW / 2).toFixed(1)}" y="${pad.top}" width="${hitW}" height="${H - pad.top - 8}" fill="transparent" />
      </g>`;
  });

  const ensNote = oracleV4 && oracleV4.test_bpc_pytorch
    ? `<text x="${W - pad.right}" y="19" text-anchor="end" class="svg-legend">2×9.1M v4 teacher: ${oracleV4.test_bpc_pytorch.toFixed(3)} BPC</text>`
    : '';

  return `
    <svg viewBox="0 0 ${W} ${H}" class="hc-svg" role="img" aria-label="Bits per character across training stages from v2.0 to v4.0, lower is better">
      ${gridSvg}
      ${oracleSvg}
      <line x1="${lastX.toFixed(1)}" y1="${firstY.toFixed(1)}" x2="${lastX.toFixed(1)}" y2="${lastY.toFixed(1)}"
            stroke="var(--accent)" stroke-width="1.2" stroke-dasharray="2 3" opacity="0.7" />
      <text x="${(lastX - 8).toFixed(1)}" y="${(firstY + 42).toFixed(1)}" text-anchor="end" class="svg-delta">&minus;${totalDrop} BPC</text>
      <path d="${pathPyt}" fill="none" stroke="var(--svg-muted-line)" stroke-width="1.5" stroke-dasharray="3 3" />
      <path d="${pathInt}" fill="none" stroke="var(--ink)" stroke-width="2.4" stroke-linejoin="round" />
      ${nodesSvg}
      <g transform="translate(${pad.left}, 15)">
        <line x1="0" y1="0" x2="16" y2="0" stroke="var(--ink)" stroke-width="2.4" />
        <text x="22" y="4" class="svg-legend">8-bit VMU (lower is better)</text>
        <line x1="186" y1="0" x2="202" y2="0" stroke="var(--svg-muted-line)" stroke-width="1.5" stroke-dasharray="3 3" />
        <text x="208" y="4" class="svg-legend">PyTorch QAT</text>
      </g>
      ${ensNote}
    </svg>`;
}

function buildWordsSvg(stages, selectedKey) {
  const W = 660;
  const H = 330;
  const pad = { top: 40, right: 34, bottom: 58, left: 50 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const yMin = 84;
  const yMax = 102;
  const xInset = 22;
  const innerW = plotW - 2 * xInset;
  const xFor = (i) => pad.left + xInset + (i / Math.max(1, stages.length - 1)) * innerW;
  const yFor = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

  const ticks = [86, 88, 90, 92, 94, 96, 98, 100];
  let gridSvg = '';
  for (const t of ticks) {
    const y = yFor(t);
    gridSvg += `
      <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--svg-grid)" stroke-width="1" />
      <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="svg-axis">${t}%</text>`;
  }

  const ptsBal = stages.map((s, i) => [xFor(i), yFor(s.known_word_rate_bal * 100)]);
  const ptsCalm = stages.map((s, i) => [xFor(i), yFor(s.known_word_rate_calm * 100)]);
  const pathBal = ptsBal.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const pathCalm = ptsCalm.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

  const colStep = stages.length > 1 ? innerW / (stages.length - 1) : 64;
  const hitW = Math.max(36, Math.floor(colStep - 4));

  let nodesSvg = '';
  stages.forEach((s, i) => {
    const x = ptsBal[i][0];
    const yBal = ptsBal[i][1];
    const yCalm = ptsCalm[i][1];
    const isSel = s.key === selectedKey;
    const isFinal = s.key === 'v40_final';
    const [l1, l2] = (SHORT_LABELS[s.key] || s.exp_id).split('\n');
    const balPct = (s.known_word_rate_bal * 100).toFixed(1);
    const calmPct = (s.known_word_rate_calm * 100).toFixed(1);
    const topY = Math.min(yBal, yCalm);
    const topVal = yCalm <= yBal ? calmPct : balPct;
    const extraBalLabel = isFinal
      ? `<text x="${x.toFixed(1)}" y="${(yBal + 18).toFixed(1)}" text-anchor="middle" class="svg-val is-accent">${balPct}%</text>`
      : '';

    nodesSvg += `
      <g class="hc-pt${isSel ? ' is-selected' : ''}" data-stage-key="${s.key}" style="cursor:pointer">
        <line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${H - pad.bottom}" stroke="var(--svg-grid-sub)" stroke-width="1" />
        <circle cx="${x.toFixed(1)}" cy="${yCalm.toFixed(1)}" r="${isSel ? 6 : 4.5}" fill="var(--svg-teal)" stroke="var(--svg-dot-bg)" stroke-width="1.5" />
        <circle cx="${x.toFixed(1)}" cy="${yBal.toFixed(1)}" r="${isSel ? 7.5 : 5}" fill="${isFinal ? 'var(--accent)' : 'var(--ink)'}" stroke="var(--svg-dot-bg)" stroke-width="1.8" />
        <text x="${x.toFixed(1)}" y="${(topY - 11).toFixed(1)}" text-anchor="middle" class="svg-val${isFinal ? ' is-accent' : ''}">${topVal}%</text>
        ${extraBalLabel}
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 18}" text-anchor="middle" class="svg-xlab-top">${escHtml(l1)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 34}" text-anchor="middle" class="svg-xlab-sub">${escHtml(l2 || '')}</text>
        <rect x="${(x - hitW / 2).toFixed(1)}" y="${pad.top}" width="${hitW}" height="${H - pad.top - 8}" fill="transparent" />
      </g>`;
  });

  return `
    <svg viewBox="0 0 ${W} ${H}" class="hc-svg" role="img" aria-label="Real English word rate across training stages from v2.0 to v4.0">
      ${gridSvg}
      <path d="${pathCalm}" fill="none" stroke="var(--svg-teal)" stroke-width="2" stroke-dasharray="4 3" />
      <path d="${pathBal}" fill="none" stroke="var(--ink)" stroke-width="2.4" />
      ${nodesSvg}
      <g transform="translate(${pad.left}, 15)">
        <line x1="0" y1="0" x2="16" y2="0" stroke="var(--svg-teal)" stroke-width="2" stroke-dasharray="4 3" />
        <text x="22" y="4" class="svg-legend">Calm</text>
        <line x1="78" y1="0" x2="94" y2="0" stroke="var(--ink)" stroke-width="2.4" />
        <text x="100" y="4" class="svg-legend">Balanced</text>
      </g>
    </svg>`;
}

function renderDetail(el, stage, key, oracleV3, oracleV4) {
  if (!stage) return;
  const samples = stage.samples_4_bal || {};
  const sampleHtml = Object.entries(samples).map(([sub, txt]) => `
    <div class="stage-sample">
      <span class="stage-sub">${escHtml(sub)}</span>
      <span class="stage-txt">${escHtml(txt)}</span>
    </div>`).join('');

  let gapNote = '';
  if (key === 'v40_final' && oracleV3) {
    gapNote = `<span class="badge-accent">Closes 95.6% of gap to 3.29M Transformer</span>`;
  } else if (key === 'exp4_final_v3' && oracleV3) {
    gapNote = `<span class="stage-tag">Prior shipped ROM</span>`;
  } else if (key === 'v35_zero_asm_lift' && oracleV4) {
    gapNote = `<span class="stage-tag">2×9.1M teacher: ${oracleV4.test_bpc_pytorch.toFixed(3)} BPC</span>`;
  }

  const badge = STAGE_BADGES[key] || stage.exp_id;
  const title = STAGE_TITLES[key] || stage.name;
  const paramsK = (stage.params / 1000).toFixed(1);
  const calmWords = (stage.known_word_rate_calm * 100).toFixed(1);
  const balWords = (stage.known_word_rate_bal * 100).toFixed(1);
  const fmtRate = Math.round((stage.valid_vmu_format_rate_bal || 0) * 100);
  const quantGap = (stage.test_bpc_int_exact - stage.test_bpc_pytorch);
  const quantStr = `${quantGap >= 0 ? '+' : ''}${quantGap.toFixed(4)}`;

  el.innerHTML = `
    <div class="stage-detail-head">
      <div>
        <span class="stage-tag">${escHtml(badge)}</span>
        ${gapNote}
        <h4>${escHtml(title)}</h4>
      </div>
    </div>
    <p class="stage-desc">${escHtml(STAGE_INSIGHTS[key] || stage.description || '')}</p>
    <div class="stage-metrics">
      <div class="sm-item"><span>Int BPC (gap)</span><strong>${stage.test_bpc_int_exact.toFixed(4)} <small>(${quantStr})</small></strong></div>
      <div class="sm-item"><span>Words (CALM/BAL)</span><strong>${calmWords}% / ${balWords}%</strong></div>
      <div class="sm-item"><span>4×12 Format</span><strong>${fmtRate}%</strong></div>
      <div class="sm-item"><span>Weights</span><strong>${stage.weights_bytes.toLocaleString()} B</strong></div>
      <div class="sm-item"><span>RAM Used</span><strong>${stage.wram_bytes} / 512 B</strong></div>
      <div class="sm-item"><span>Parameters</span><strong>${paramsK}K</strong></div>
    </div>
    <div class="stage-samples-title">Sample headlines (BAL)</div>
    <div class="stage-samples">${sampleHtml}</div>
  `;
}

export function renderArchitectureDiagram(container) {
  if (!container) return;
  container.innerHTML = `
    <div class="arch-scroll">
      <svg viewBox="0 0 920 348" class="arch-svg" role="img" aria-label="64 KB Flash ROM layout and 512-byte RAM inference pipeline for VSSM v4.0">
        <defs>
          <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--svg-oracle-line)" />
          </marker>
          <marker id="arr-o" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)" />
          </marker>
        </defs>

        <!-- Top Bar: 64 KB Flash ROM Budget (65,536 B exact, 128 VMU blocks) -->
        <text x="16" y="20" class="arch-kicker">64 KB SINGLE-BANK LDC FLASH ROM — 65,536 B (5,744 B KERNEL + 59,339 B WEIGHTS @ $1800)</text>
        <g transform="translate(16, 30)">
          <rect x="0" y="0" width="888" height="44" rx="6" fill="var(--svg-rom-bg)" stroke="var(--border-strong)" />
          <rect x="2" y="2" width="88" height="40" rx="4" fill="var(--svg-rom-kernel)" />
          <text x="46" y="19" text-anchor="middle" class="arch-bar-w">ASM + Hdr</text>
          <text x="46" y="33" text-anchor="middle" class="arch-bar-sub-w">5.7 KB</text>
          <rect x="92" y="2" width="112" height="40" rx="4" fill="#475569" />
          <text x="148" y="19" text-anchor="middle" class="arch-bar-w">Vocab + 5 LUTs</text>
          <text x="148" y="33" text-anchor="middle" class="arch-bar-sub-w">4.9 KB (448 tok)</text>
          <rect x="206" y="2" width="430" height="40" rx="4" fill="var(--accent)" />
          <text x="421" y="19" text-anchor="middle" class="arch-bar-w">3× ALL-INT4 MinGRU + Diag FB + 2× SiLU4 FFN</text>
          <text x="421" y="33" text-anchor="middle" class="arch-bar-sub-w">38.5 KB (2 sign-mag weights/byte via LDC)</text>
          <rect x="638" y="2" width="186" height="40" rx="4" fill="#0D9488" />
          <text x="731" y="19" text-anchor="middle" class="arch-bar-w">Tied INT4 Emb + LM</text>
          <text x="731" y="33" text-anchor="middle" class="arch-bar-sub-w">15.2 KB (per-row scale)</text>
          <rect x="826" y="2" width="60" height="40" rx="4" fill="#2B6CB0" />
          <text x="856" y="19" text-anchor="middle" class="arch-bar-w">Extra</text>
          <text x="856" y="33" text-anchor="middle" class="arch-bar-sub-w">656 B</text>
        </g>

        <!-- Bottom Inference Pipeline strictly inside 512 B WRAM -->
        <text x="16" y="106" class="arch-kicker">512-BYTE RAM INFERENCE PIPELINE (VSSM v4.0 · 491 B PEAK WRAM · 0 B VTRBF)</text>

        <!-- Step 1: Tied INT4 Embedding + Conv + Pos -->
        <g transform="translate(16, 120)">
          <rect width="152" height="178" rx="8" fill="var(--svg-card-bg)" stroke="#3B82F6" stroke-width="1.6" />
          <rect width="152" height="24" rx="7" fill="var(--svg-hdr-blue)" />
          <text x="76" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-blue-t)">1. Tied Emb + Conv</text>
          <text x="76" y="46" text-anchor="middle" class="arch-box-m">W_lm nibble &rarr; LUT</text>
          <text x="76" y="65" text-anchor="middle" class="arch-box-s">Frees 14.3 KB Flash</text>
          <text x="76" y="86" text-anchor="middle" class="arch-box-s">+ Flash k=3 conv</text>
          <text x="76" y="103" text-anchor="middle" class="arch-box-s">+ col/row pos emb</text>
          <rect x="8" y="116" width="136" height="26" rx="5" fill="var(--svg-hdr-blue)" opacity="0.5" />
          <text x="76" y="133" text-anchor="middle" class="arch-code">B1 x[64] = 64 B</text>
          <text x="76" y="162" text-anchor="middle" class="arch-box-s">4-tok hist in B0 (6 B)</text>
        </g>

        <line x1="170" y1="178" x2="196" y2="178" stroke="var(--svg-oracle-line)" stroke-width="1.6" marker-end="url(#arr)" />

        <!-- Step 2: 3-Layer ALL-INT4 MinGRU -->
        <g transform="translate(200, 120)">
          <rect width="234" height="178" rx="8" fill="var(--svg-card-bg)" stroke="var(--accent)" stroke-width="1.8" />
          <rect width="234" height="24" rx="7" fill="var(--svg-hdr-orange)" />
          <text x="117" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-orange-t)">2. 3× ALL-INT4 MinGRU</text>
          <text x="117" y="44" text-anchor="middle" class="arch-box-m">L1 Pre-Norm + pack_vec_sm</text>
          <text x="117" y="62" text-anchor="middle" class="arch-box-s">Diag feedback: u_z·h, u_h·h</text>
          <text x="117" y="79" text-anchor="middle" class="arch-code">h = ((255−z)·h + z·h̃ + 128) &gt;&gt; 8</text>
          <rect x="8" y="92" width="218" height="44" rx="5" fill="var(--svg-sub-orange)" stroke="var(--svg-sub-orange-b)" />
          <text x="117" y="109" text-anchor="middle" class="arch-box-s" fill="var(--svg-hdr-orange-t)">Fixed 192 B state + 8 B SM_LSB:</text>
          <text x="117" y="126" text-anchor="middle" class="arch-code">B1: h[0..1] 128B | B0: h[2] 64B</text>
          <text x="117" y="156" text-anchor="middle" class="arch-box-s">INT4 Wo·h &rarr; clamp(x, ±127)</text>
        </g>

        <line x1="436" y1="178" x2="462" y2="178" stroke="var(--svg-oracle-line)" stroke-width="1.6" marker-end="url(#arr)" />

        <!-- Step 3: Dual-Tile SiLU4 FFN -->
        <g transform="translate(466, 120)">
          <rect width="194" height="178" rx="8" fill="var(--svg-card-bg)" stroke="var(--svg-teal)" stroke-width="1.6" />
          <rect width="194" height="24" rx="7" fill="var(--svg-hdr-teal)" />
          <text x="97" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-teal-t)">3. Dual-Tile SiLU4 FFN</text>
          <text x="97" y="46" text-anchor="middle" class="arch-box-m">2 ALL-INT4 passes / layer</text>
          <text x="97" y="65" text-anchor="middle" class="arch-box-s">Scale-folded L1 Pre-Norm</text>
          <text x="97" y="83" text-anchor="middle" class="arch-box-s">tmp = SiLU4(Wup·x)</text>
          <text x="97" y="100" text-anchor="middle" class="arch-box-s">x += Wdn·tmp</text>
          <rect x="10" y="116" width="174" height="26" rx="5" fill="var(--svg-sub-teal)" stroke="var(--svg-sub-teal-b)" />
          <text x="97" y="133" text-anchor="middle" class="arch-code">B1 tmp[48] = 48 B</text>
          <text x="97" y="162" text-anchor="middle" class="arch-box-s" fill="var(--svg-hdr-teal-t)">96 FFN units, 0 B extra RAM</text>
        </g>

        <!-- Loop back arrow from FFN to MinGRU for L=0..2 -->
        <path d="M 563 298 L 563 326 L 317 326 L 317 300" fill="none" stroke="var(--accent)" stroke-width="1.4" stroke-dasharray="4 3" marker-end="url(#arr-o)" />
        <text x="440" y="321" text-anchor="middle" class="arch-loop">Repeat for layers 1, 2, 3</text>

        <line x1="662" y1="178" x2="688" y2="178" stroke="var(--svg-oracle-line)" stroke-width="1.6" marker-end="url(#arr)" />

        <!-- Step 4: Tied Per-Row INT4 LM Head + Guarded Top-12 + LCD -->
        <g transform="translate(692, 120)">
          <rect width="212" height="178" rx="8" fill="var(--svg-card-bg)" stroke="#D97706" stroke-width="1.6" />
          <rect width="212" height="24" rx="7" fill="var(--svg-hdr-amber)" />
          <text x="106" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-amber-t)">4. Guard, Sample &amp; Draw</text>
          <text x="106" y="45" text-anchor="middle" class="arch-box-m">448 rows · per-row scale</text>
          <text x="106" y="64" text-anchor="middle" class="arch-box-s">4×12 wrap + 4-tok rep guard</text>
          <text x="106" y="83" text-anchor="middle" class="arch-box-s">Top-12 (36 B) + EXP + LFSR</text>
          <text x="106" y="102" text-anchor="middle" class="arch-box-s">Emit token &amp; chirp piezo</text>
          <rect x="16" y="116" width="180" height="48" rx="5" fill="#9EB393" stroke="#5A6858" />
          <text x="106" y="136" text-anchor="middle" class="arch-lcd-t">48×32 1-BIT LCD</text>
          <text x="106" y="153" text-anchor="middle" class="arch-lcd-s">100% valid 4×12 layout</text>
        </g>
      </svg>
    </div>
    <div class="arch-pan-hint" aria-hidden="true">Swipe diagram to pan &harr;</div>
  `;
}
