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
];

const SHORT_LABELS = {
  exp0_v2_baseline: 'Step 1\nv2 Base',
  exp1_data_scale:  'Step 2\n6× Data',
  exp2_v3_arch:     'Step 3\nINT4 + 2×FFN',
  exp3_teacher_kd:  'Step 4\nDistill',
  exp4_final_v3:    'Step 5\nFinal ROM',
};

const STAGE_BADGES = {
  exp0_v2_baseline: 'Step 1',
  exp1_data_scale:  'Step 2',
  exp2_v3_arch:     'Step 3',
  exp3_teacher_kd:  'Step 4',
  exp4_final_v3:    'Step 5 · Shipped',
};

const STAGE_TITLES = {
  exp0_v2_baseline: 'First Working Baseline',
  exp1_data_scale:  '6× More Training Data',
  exp2_v3_arch:     'Larger Vocab, INT4 & Dual-Tile FFN',
  exp3_teacher_kd:  'Distilling from a 3.3M Transformer',
  exp4_final_v3:    'Final Polish',
};

const STAGE_INSIGHTS = {
  exp0_v2_baseline:
    'The first ROM that ran inside 512 bytes: 21K titles, a 255-token vocab, and a single small FFN per layer. It fit in 448 bytes of RAM, though the headlines still went off the rails fast.',
  exp1_data_scale:
    'Scaling to 137K cleaned Reddit titles improved structure, but quality barely budged—the old ternary output head was the bottleneck.',
  exp2_v3_arch:
    'Jumping to 448 whole-word tokens, INT4 embeddings and output head, and two back-to-back FFN passes per layer (reusing the same 48-byte buffer) delivered the biggest quality leap.',
  exp3_teacher_kd:
    'Distilling from a 3.3M-parameter Transformer taught the tiny model cleaner English words, though softer targets slightly flattened the 8-bit logits.',
  exp4_final_v3:
    'A final pass of plain cross-entropy sharpened the logits back up while keeping the cleaner vocabulary—closing over half the gap to the 3.3M teacher.',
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
  const oracle = exps.exp3a_teacher_oracle;
  const stages = STAGE_ORDER.map((k) => ({ key: k, ...exps[k] })).filter((s) => s.exp_id);

  let activeMetric = 'bpc'; // 'bpc' | 'words'
  let selectedKey = 'exp4_final_v3';

  container.innerHTML = `
    <div class="explorer-head">
      <div>
        <div class="eyebrow">Training Notes</div>
        <h3>How the Model Got Better</h3>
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
  const H = 315;
  const pad = { top: 30, right: 34, bottom: 58, left: 52 };
  const plotW = W - pad.left - pad.right;
  const plotH = H - pad.top - pad.bottom;

  const yMin = 1.68;
  const yMax = 2.18;
  const xFor = (i) => pad.left + (i / (stages.length - 1)) * plotW;
  const yFor = (v) => pad.top + ((yMax - v) / (yMax - yMin)) * plotH;

  const ticks = [1.70, 1.80, 1.90, 2.00, 2.10];
  let gridSvg = '';
  for (const t of ticks) {
    const y = yFor(t);
    gridSvg += `
      <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--svg-grid)" stroke-width="1" />
      <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="svg-axis">${t.toFixed(2)}</text>`;
  }

  let oracleSvg = '';
  if (oracle && oracle.test_bpc_pytorch) {
    const oy = yFor(oracle.test_bpc_pytorch);
    oracleSvg = `
      <line x1="${pad.left}" y1="${oy.toFixed(1)}" x2="${W - pad.right}" y2="${oy.toFixed(1)}"
            stroke="var(--svg-oracle-line)" stroke-width="1.5" stroke-dasharray="5 4" />
      <rect x="${pad.left + 8}" y="${(oy - 23).toFixed(1)}" width="248" height="19" rx="3" fill="var(--svg-oracle-bg)" opacity="0.94" />
      <text x="${pad.left + 13}" y="${(oy - 10).toFixed(1)}" class="svg-oracle">
        3.3M Transformer Teacher: ${oracle.test_bpc_pytorch.toFixed(2)} BPC
      </text>`;
  }

  const ptsInt = stages.map((s, i) => [xFor(i), yFor(s.test_bpc_int_exact)]);
  const ptsPyt = stages.map((s, i) => [xFor(i), yFor(s.test_bpc_pytorch)]);
  const pathInt = ptsInt.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');
  const pathPyt = ptsPyt.map((p, i) => `${i === 0 ? 'M' : 'L'}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join(' ');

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
    const labelDy = -14;

    nodesSvg += `
      <g class="hc-pt${isSel ? ' is-selected' : ''}" data-stage-key="${s.key}" style="cursor:pointer">
        <line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${H - pad.bottom}" stroke="var(--svg-grid-sub)" stroke-width="1" />
        <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="${isSel ? 8 : 5.5}"
                fill="${isFinal ? 'var(--accent)' : (isSel ? 'var(--ink)' : 'var(--svg-dot-bg)')}"
                stroke="${isFinal ? 'var(--accent)' : 'var(--ink)'}" stroke-width="2.2" />
        <text x="${x.toFixed(1)}" y="${(y + labelDy).toFixed(1)}" text-anchor="middle"
              class="svg-val${isFinal ? ' is-accent' : ''}">${s.test_bpc_int_exact.toFixed(2)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 19}" text-anchor="middle" class="svg-xlab-top">${escHtml(l1)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 35}" text-anchor="middle" class="svg-xlab-sub">${escHtml(l2 || '')}</text>
        <rect x="${(x - 42).toFixed(1)}" y="${pad.top}" width="84" height="${H - pad.top - 10}" fill="transparent" />
      </g>`;
  });

  return `
    <svg viewBox="0 0 ${W} ${H}" class="hc-svg" role="img" aria-label="Bits per character across training stages, lower is better">
      ${gridSvg}
      ${oracleSvg}
      <line x1="${lastX.toFixed(1)}" y1="${firstY.toFixed(1)}" x2="${lastX.toFixed(1)}" y2="${lastY.toFixed(1)}"
            stroke="var(--accent)" stroke-width="1.2" stroke-dasharray="2 3" opacity="0.65" />
      <text x="${(lastX - 8).toFixed(1)}" y="${((firstY + lastY) / 2 + 4).toFixed(1)}" text-anchor="end" class="svg-delta">−0.21 BPC</text>
      <path d="${pathPyt}" fill="none" stroke="var(--svg-muted-line)" stroke-width="1.5" stroke-dasharray="3 3" />
      <path d="${pathInt}" fill="none" stroke="var(--ink)" stroke-width="2.5" stroke-linejoin="round" />
      ${nodesSvg}
      <g transform="translate(${pad.left}, 15)">
        <line x1="0" y1="0" x2="16" y2="0" stroke="var(--ink)" stroke-width="2.5" />
        <text x="22" y="4" class="svg-legend">8-bit VMU (lower is better)</text>
        <line x1="192" y1="0" x2="208" y2="0" stroke="var(--svg-muted-line)" stroke-width="1.5" stroke-dasharray="3 3" />
        <text x="214" y="4" class="svg-legend">Float QAT</text>
      </g>
    </svg>`;
}

function buildWordsSvg(stages, selectedKey) {
  const W = 620;
  const H = 315;
  const pad = { top: 30, right: 34, bottom: 58, left: 52 };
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
      <line x1="${pad.left}" y1="${y.toFixed(1)}" x2="${W - pad.right}" y2="${y.toFixed(1)}" stroke="var(--svg-grid)" stroke-width="1" />
      <text x="${pad.left - 8}" y="${(y + 4).toFixed(1)}" text-anchor="end" class="svg-axis">${t}%</text>`;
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
    const balPct = Math.round(s.known_word_rate_bal * 100);
    const calmPct = Math.round(s.known_word_rate_calm * 100);

    nodesSvg += `
      <g class="hc-pt${isSel ? ' is-selected' : ''}" data-stage-key="${s.key}" style="cursor:pointer">
        <line x1="${x.toFixed(1)}" y1="${pad.top}" x2="${x.toFixed(1)}" y2="${H - pad.bottom}" stroke="var(--svg-grid-sub)" stroke-width="1" />
        <circle cx="${x.toFixed(1)}" cy="${yCalm.toFixed(1)}" r="${isSel ? 6 : 4.5}" fill="var(--svg-teal)" stroke="var(--svg-dot-bg)" stroke-width="1.5" />
        <circle cx="${x.toFixed(1)}" cy="${yBal.toFixed(1)}" r="${isSel ? 7.5 : 5.5}" fill="${s.key === 'exp4_final_v3' ? 'var(--accent)' : 'var(--ink)'}" stroke="var(--svg-dot-bg)" stroke-width="1.8" />
        <text x="${x.toFixed(1)}" y="${(Math.min(yBal, yCalm) - 12).toFixed(1)}" text-anchor="middle" class="svg-val">${calmPct}% / ${balPct}%</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 19}" text-anchor="middle" class="svg-xlab-top">${escHtml(l1)}</text>
        <text x="${x.toFixed(1)}" y="${H - pad.bottom + 35}" text-anchor="middle" class="svg-xlab-sub">${escHtml(l2 || '')}</text>
        <rect x="${(x - 42).toFixed(1)}" y="${pad.top}" width="84" height="${H - pad.top - 10}" fill="transparent" />
      </g>`;
  });

  return `
    <svg viewBox="0 0 ${W} ${H}" class="hc-svg" role="img" aria-label="Real English word rate across training stages">
      ${gridSvg}
      <path d="${pathCalm}" fill="none" stroke="var(--svg-teal)" stroke-width="2" stroke-dasharray="4 3" />
      <path d="${pathBal}" fill="none" stroke="var(--ink)" stroke-width="2.5" />
      ${nodesSvg}
      <g transform="translate(${pad.left}, 15)">
        <line x1="0" y1="0" x2="16" y2="0" stroke="var(--ink)" stroke-width="2.5" />
        <text x="22" y="4" class="svg-legend">Balanced</text>
        <line x1="96" y1="0" x2="112" y2="0" stroke="var(--svg-teal)" stroke-width="2" stroke-dasharray="4 3" />
        <text x="118" y="4" class="svg-legend">Calm</text>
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
    ? `<span class="badge-accent">Halfway to the 3.3M teacher</span>`
    : '';

  const badge = STAGE_BADGES[key] || stage.exp_id;
  const title = STAGE_TITLES[key] || stage.name;
  const kb = Math.round(stage.weights_bytes / 1024);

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
      <div class="sm-item"><span>Bits / Char</span><strong>${stage.test_bpc_int_exact.toFixed(2)}</strong></div>
      <div class="sm-item"><span>Real Words</span><strong>${Math.round(stage.known_word_rate_calm * 100)}%</strong></div>
      <div class="sm-item"><span>Weights</span><strong>${kb} KB</strong></div>
      <div class="sm-item"><span>RAM Used</span><strong>${stage.wram_bytes} / 512 B</strong></div>
      <div class="sm-item"><span>Vocab</span><strong>${stage.vocab_size} tokens</strong></div>
      <div class="sm-item"><span>Parameters</span><strong>${Math.round(stage.params / 1000)}K</strong></div>
    </div>
    <div class="stage-samples-title">Sample headlines</div>
    <div class="stage-samples">${sampleHtml}</div>
  `;
}

export function renderArchitectureDiagram(container) {
  if (!container) return;
  container.innerHTML = `
    <div class="arch-scroll">
      <svg viewBox="0 0 920 340" class="arch-svg" role="img" aria-label="64 KB Flash ROM layout and 512-byte RAM inference pipeline">
        <defs>
          <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--svg-oracle-line)" />
          </marker>
          <marker id="arr-o" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)" />
          </marker>
        </defs>

        <!-- Top Bar: 64 KB Flash ROM Budget -->
        <text x="16" y="20" class="arch-kicker">64 KB FLASH ROM LAYOUT — 59 KB USED</text>
        <g transform="translate(16, 30)">
          <rect x="0" y="0" width="888" height="44" rx="6" fill="var(--svg-rom-bg)" stroke="var(--border-strong)" />
          <rect x="2" y="2" width="82" height="40" rx="4" fill="var(--svg-rom-kernel)" />
          <text x="43" y="19" text-anchor="middle" class="arch-bar-w">LC8670 ASM</text>
          <text x="43" y="33" text-anchor="middle" class="arch-bar-sub-w">5 KB code</text>
          <rect x="86" y="2" width="88" height="40" rx="4" fill="#475569" />
          <text x="130" y="19" text-anchor="middle" class="arch-bar-w">Vocab + LUTs</text>
          <text x="130" y="33" text-anchor="middle" class="arch-bar-sub-w">4 KB (448 tok)</text>
          <rect x="176" y="2" width="186" height="40" rx="4" fill="#2B6CB0" />
          <text x="269" y="19" text-anchor="middle" class="arch-bar-w">INT4 Embeddings</text>
          <text x="269" y="33" text-anchor="middle" class="arch-bar-sub-w">14 KB (16-entry LUT)</text>
          <rect x="364" y="2" width="256" height="40" rx="4" fill="var(--accent)" />
          <text x="492" y="19" text-anchor="middle" class="arch-bar-w">3× Ternary MinGRU + 2× FFN</text>
          <text x="492" y="33" text-anchor="middle" class="arch-bar-sub-w">20 KB (4 weights/byte via LDC)</text>
          <rect x="622" y="2" width="194" height="40" rx="4" fill="#0D9488" />
          <text x="719" y="19" text-anchor="middle" class="arch-bar-w">INT4 Output Head</text>
          <text x="719" y="33" text-anchor="middle" class="arch-bar-sub-w">15 KB (448 vocab rows)</text>
          <rect x="818" y="2" width="68" height="40" rx="4" fill="var(--svg-rom-free)" />
          <text x="852" y="19" text-anchor="middle" class="arch-bar-d">Free</text>
          <text x="852" y="33" text-anchor="middle" class="arch-bar-sub-d">6 KB</text>
        </g>

        <!-- Bottom Inference Pipeline strictly inside 512 B WRAM -->
        <text x="16" y="106" class="arch-kicker">512-BYTE RAM INFERENCE PIPELINE (NO KV CACHE · 469 B USED)</text>

        <!-- Step 1: INT4 Embedding -->
        <g transform="translate(16, 120)">
          <rect width="144" height="106" rx="8" fill="var(--svg-card-bg)" stroke="#3B82F6" stroke-width="1.6" />
          <rect width="144" height="24" rx="7" fill="var(--svg-hdr-blue)" />
          <text x="72" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-blue-t)">1. Token Embed</text>
          <text x="72" y="46" text-anchor="middle" class="arch-box-m">Current token</text>
          <text x="72" y="64" text-anchor="middle" class="arch-box-s">INT4 nibble &rarr; LUT</text>
          <text x="72" y="84" text-anchor="middle" class="arch-box-pill">Bank 1 x[64] = 64 B</text>
        </g>

        <line x1="162" y1="173" x2="192" y2="173" stroke="var(--svg-oracle-line)" stroke-width="1.6" marker-end="url(#arr)" />

        <!-- Step 2: 3-Layer MinGRU -->
        <g transform="translate(196, 120)">
          <rect width="234" height="178" rx="8" fill="var(--svg-card-bg)" stroke="var(--accent)" stroke-width="1.8" />
          <rect width="234" height="24" rx="7" fill="var(--svg-hdr-orange)" />
          <text x="117" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-orange-t)">2. 3× Ternary MinGRU</text>
          <text x="117" y="45" text-anchor="middle" class="arch-box-m">z = sig(Wz·x) · h̃ = tanh(Wh·x)</text>
          <text x="117" y="63" text-anchor="middle" class="arch-box-s">Hardware 8-bit MUL blend:</text>
          <text x="117" y="79" text-anchor="middle" class="arch-code">h = ((255−z)·h + z·h̃ + 128) &gt;&gt; 8</text>
          <rect x="12" y="92" width="210" height="44" rx="5" fill="var(--svg-sub-orange)" stroke="var(--svg-sub-orange-b)" />
          <text x="117" y="109" text-anchor="middle" class="arch-box-s" fill="var(--svg-hdr-orange-t)">Fixed 192 B hidden state:</text>
          <text x="117" y="126" text-anchor="middle" class="arch-code">B1: h[0], h[1] (128B) | B0: h[2] (64B)</text>
          <text x="117" y="156" text-anchor="middle" class="arch-box-s">Residual Wo·h &rarr; clamp(x, ±127)</text>
        </g>

        <line x1="432" y1="173" x2="462" y2="173" stroke="var(--svg-oracle-line)" stroke-width="1.6" marker-end="url(#arr)" />

        <!-- Step 3: Dual-Tile ReLU FFN -->
        <g transform="translate(466, 120)">
          <rect width="194" height="178" rx="8" fill="var(--svg-card-bg)" stroke="var(--svg-teal)" stroke-width="1.6" />
          <rect width="194" height="24" rx="7" fill="var(--svg-hdr-teal)" />
          <text x="97" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-teal-t)">3. Dual-Tile FFN</text>
          <text x="97" y="48" text-anchor="middle" class="arch-box-m">2 sequential passes</text>
          <text x="97" y="68" text-anchor="middle" class="arch-box-s">Pass 1: tmp = ReLU(Wup·x)</text>
          <text x="97" y="84" text-anchor="middle" class="arch-box-s">x += Wdn·tmp</text>
          <text x="97" y="108" text-anchor="middle" class="arch-box-s">Pass 2 reuses the same</text>
          <rect x="14" y="118" width="166" height="26" rx="5" fill="var(--svg-sub-teal)" stroke="var(--svg-sub-teal-b)" />
          <text x="97" y="135" text-anchor="middle" class="arch-code">Bank 1 tmp[48] = 48 B</text>
          <text x="97" y="164" text-anchor="middle" class="arch-box-s" fill="var(--svg-hdr-teal-t)">96 FFN units, 0 B extra RAM</text>
        </g>

        <!-- Loop back arrow from FFN to MinGRU for L=0..2 -->
        <path d="M 563 298 L 563 322 L 313 322 L 313 300" fill="none" stroke="var(--accent)" stroke-width="1.4" stroke-dasharray="4 3" marker-end="url(#arr-o)" />
        <text x="438" y="317" text-anchor="middle" class="arch-loop">Repeat for layers 1, 2, 3</text>

        <line x1="662" y1="173" x2="692" y2="173" stroke="var(--svg-oracle-line)" stroke-width="1.6" marker-end="url(#arr)" />

        <!-- Step 4: INT4 LM Head + Top-12 + LCD -->
        <g transform="translate(696, 120)">
          <rect width="208" height="178" rx="8" fill="var(--svg-card-bg)" stroke="#D97706" stroke-width="1.6" />
          <rect width="208" height="24" rx="7" fill="var(--svg-hdr-amber)" />
          <text x="104" y="16" text-anchor="middle" class="arch-box-t" fill="var(--svg-hdr-amber-t)">4. Sample &amp; Draw</text>
          <text x="104" y="46" text-anchor="middle" class="arch-box-m">Score 448 vocab rows</text>
          <text x="104" y="65" text-anchor="middle" class="arch-box-s">Keep Top-12 in Bank 0 (36 B)</text>
          <text x="104" y="84" text-anchor="middle" class="arch-box-s">EXP lookup + 16-bit LFSR</text>
          <text x="104" y="103" text-anchor="middle" class="arch-box-s">Emit token &amp; chirp piezo</text>
          <rect x="14" y="116" width="180" height="48" rx="5" fill="#9EB393" stroke="#5A6858" />
          <text x="104" y="136" text-anchor="middle" class="arch-lcd-t">48×32 1-BIT LCD</text>
          <text x="104" y="153" text-anchor="middle" class="arch-lcd-s">4×6 pixel font + icons</text>
        </g>
      </svg>
    </div>
    <div class="arch-pan-hint" aria-hidden="true">Swipe diagram to pan &harr;</div>
  `;
}
