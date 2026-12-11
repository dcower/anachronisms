/**
 * Interactive Training & Distillation Pipeline, Progression Explorer & Architecture Diagram.
 * Reads `./ml/out/experiments.json` directly — zero external dependencies.
 */

const TRAIN_PIPELINE_STAGES = [
  {
    id: 'corpus',
    num: '01',
    shortName: 'Corpus & BPE',
    title: 'Leak-Free Reddit Corpus & 448-Token Pruned-BPE Viterbi',
    script: 'ml/build_v4_corpus.py · ml/corpus.py',
    tone: 'blue',
    badgeRight: '2.21 chars/tok',
    svgLines: ['223.7K Reddit titles', '4 subs · leak-free', '448 pruned-BPE', 'Viterbi EM (2.21 c/t)'],
    pillTop: '3,584 B vocab',
    pillBot: '1,199 test excluded',
    mobileLines: [
      '223,700 clean titles (4 subreddits)',
      '496→448 pruned BPE + Viterbi EM',
      '3,584 B vocab · 1,199 test excluded',
    ],
    flowLabel: '223.7K + 448 BPE',
    summary:
      'Streams four HuggingFace Reddit datasets (r/AskReddit, r/AITA, r/ELI5, r/DadJokes) into 223,700 dictionary-cleaned titles, strictly excluding the frozen 1,199-title benchmark_test.json (41,583 chars) and both validation splits via whitespace-normalized deduplication. Fits a 496-merge BPE table on 150K balanced titles, prunes 48 dead absorbed merges back to 448 slots, and runs 3 iterations of Unigram EM Viterbi segmentation.',
    specs: [
      { k: 'Inputs', v: '4 HF datasets + 137.4K v3 train' },
      { k: 'Split Hygiene', v: '0 overlap w/ 1,199 test, val_v2, val_v3' },
      { k: 'Tokenizer', v: 'V=448 (8 ctrl, 44 ASCII, 396 BPE)' },
      { k: 'Density / ROM', v: '2.21 chars/tok · 3,584 B @ off_vocab' },
    ],
    formula:
      'Filter: every word ∈ (/usr/share/dict/words ∪ train_v3) OR doc_freq ≥ 8  (val_v2 OOV: 2.98% → 2.03%)\n' +
      'Epoch balance: 56,000 × 4 = 224,000 titles/epoch (exact 25% per subreddit, 5% <ANY> dropout)\n' +
      'Pruned-BPE: train(448 + 48) → drop dead merges (WIB=0, WIBT, AVOR, GIR, FAM) → 3× Viterbi EM (2.14 → 2.21 c/t)',
    takeawayTitle: 'Why prune BPE + add Viterbi?',
    takeaway:
      'Standard greedy BPE leaves intermediate bridge tokens in the table even after later merges absorb every occurrence (for example, WIB had zero remaining occurrences once WIBTA formed). Oversampling by 48, dropping dead merges, and switching to Viterbi DP cut sequence length by 3.2% with zero extra ROM bytes.',
  },
  {
    id: 'teacher',
    num: '02',
    shortName: 'Teacher Ensemble',
    title: '2×9.1M FP32 Causal Transformer Teacher Ensemble',
    script: 'ml/train_v35_v36.py (run_teacher_stage)',
    tone: 'purple',
    badgeRight: '1.3788 BPC',
    svgLines: ['2 × 9.1M FP32', 'L=5, d=384, h=6', 'Softmax prob average', 'Top-24 + tail mass'],
    pillTop: '1.3788 test BPC',
    pillBot: '7.148 PPL (−0.36 v3)',
    mobileLines: [
      '2× (L=5, d=384, h=6) = 18.14M FP32',
      'Softmax avg → 1.3788 BPC / 7.15 PPL',
      'Top-24 fp16 cache + 18.1% tail mass',
    ],
    flowLabel: 'Top-24 + tail cache',
    summary:
      'Trains two independently seeded FP32 Causal Transformers (seeds 1998 and 2026; L=5, d=384, 6 heads, d_ff=1536; 18,139,392 combined parameters, ~72.6 MB) on the 223.7K corpus with V=448 pruned-BPE Viterbi tokens. Softmax-averaging their output distributions cuts held-out test BPC to 1.3788 (7.148 PPL)—0.3595 BPC sharper than the old v3 single 3.29M teacher (1.7383 BPC).',
    specs: [
      { k: 'Architecture', v: '2× (L=5, d=384, h=6, d_ff=1536)' },
      { k: 'Schedule', v: '12 ep · AdamW lr=1.5e-3 · wd=0.05' },
      { k: 'Ensemble Score', v: '1.3788 test BPC · 7.148 PPL' },
      { k: 'KD Artifact', v: 'Top-24 int16/fp16 + exact tail mass' },
    ],
    formula:
      'p_ens(v | x_<t) = 0.5 · softmax(z_1 / 1.0) + 0.5 · softmax(z_2 / 1.0)\n' +
      'Cache per (title, pos): top_ids[24] (int16), top_logp[24] (fp16), p_tail = 1 − Σ_{k=1..24} exp(top_logp[k])\n' +
      'Measured mass outside Top-24: 18.1% median probability mass preserved via explicit tail bucket',
    takeawayTitle: 'Why cache Top-24 + tail mass instead of full 448 logits?',
    takeaway:
      'Evaluating two 9.1M Transformers live inside a 60-epoch QAT loop slows student experiments by >6×. Caching Top-24 fp16 log-probs keeps student training fast on MPS, while tracking the exact residual probability p_tail = 1 − Σ p_k avoids truncating the 18.1% probability mass sitting outside Top-24.',
  },
  {
    id: 'qat',
    num: '03',
    shortName: 'KD + INT4 QAT',
    title: 'Annealed KD, Progressive INT4 QAT & Logit Stability',
    script: 'ml/train_v4.py · ml/polish_v4_champion.py',
    tone: 'orange',
    badgeRight: '1.7441 PyT',
    svgLines: ['105,632-param VSSM', 'qb: 0 → 1 + LSQ', 'Annealed KL + Z-loss', 'Tail polish + EMA'],
    pillTop: '1.7441 PyT BPC',
    pillBot: 'ALL-INT4 · tied Emb',
    mobileLines: [
      '105.6K VSSM · qb 0→1 + LSQ + LUT',
      'Annealed KL + Z-loss → tail polish',
      'Micro-LR cool + EMA → 1.7441 PyT',
    ],
    flowLabel: '1.7441 PyT ckpt',
    summary:
      'Trains the 105,632-parameter ALL-INT4 weight-tied student with progressive quantization (qb: 0→1: 4 ep FP32 warmup → LSQ + 15-level tied EMB_LUT init → 6 ep soft ramp → 50 ep hard STE matching LC8670 |x|>>1 and mul_i8_q7). Pairs annealed Teacher-Student KL + Hard CE + Logit-Centering Z-loss with an 18-epoch exact tail-mass T=1.0 polish and micro-LR cooling + EMA.',
    specs: [
      { k: 'Student', v: '105,632 params (−20.4% vs v3.4)' },
      { k: 'QAT Schedule', v: 'qb 0→1 · LSQ · tied EMB_LUT[16]' },
      { k: 'Main KD + Z', v: 'T: 1.4→1.0 · α: 0.70→0 · Z-loss' },
      { k: 'Tail Polish', v: 'T=1.0 + p_tail · 1.7441 PyT BPC' },
    ],
    formula:
      'Main (60 ep): L = (1−α)·CE + α·(0.80·FwdKL + 0.20·RevKL)·T² + 5e-3·(LSE(z) − 6.8)²   [EMA 0.997 → 1.7517 int]\n' +
      'Polish (18 ep): L_KD = −Σ_{k∈Top24} p_t(k)·log p_s(k) − p_{t,tail}·log(1 − Σ p_s(k))   [T = 1.0, α: 0.65 → 0.45]\n' +
      'Range guard: L_range = 5e-4·ReLU(|z| − 7.5)²   (0 distortion in [−7.5, +7.5], cushions ±7.94 int8 wall)',
    takeawayTitle: 'Why naive v3.3 KD failed—and what fixed both drift and flattening',
    takeaway:
      'In v3.3, fixed T=2.0 full-vocab KD flattened 8-bit Q4.4 logits and hurt BPC (1.9309 → 1.9882); meanwhile unconstrained CE let int8 logits drift to a −56.5 mean with 17% clipped at −127. Centering LSE near 6.8 during main QAT stopped −127 clipping, and then switching to exact Top-24 + 18.1% tail-mass T=1.0 KL with a zero-distortion |z|>7.5 hinge and micro-LR cooling (2.5e-4 → 3e-6, EMA 0.998) stopped INT4 boundary chatter and dropped BPC to 1.7441 PyT.',
  },
  {
    id: 'polish',
    num: '04',
    shortName: 'Integer Polish',
    title: '2-Pass Discrete Integer Coordinate Post-Polish',
    script: 'ml/export_final_v4.py (deep_discrete_polish_v4)',
    tone: 'teal',
    badgeRight: '1.7460 Int',
    svgLines: ['Freeze INT4 nibbles', '2-pass ref_infer.py', 'Tune scale_u8, bias', 'EMB_LUT + pos_lut'],
    pillTop: '1.7460 int BPC',
    pillBot: '+0.0019 quant gap',
    mobileLines: [
      'Freeze INT4 nibbles · ref_infer.py',
      '2-pass scale_u8, bias, EMB & pos LUT',
      '1.7460 int test BPC (+0.0019 gap)',
    ],
    flowLabel: '59,339 B .bin',
    summary:
      'Freezes every discrete 4-bit weight nibble and exports directly into the pure-integer VSSMModel (ref_infer.py). Runs 2-pass coordinate descent on bit-exact integer NLL over 2,400 training calibration titles—optimizing per-row lm_head scales, global logit bias offset, per-layer scale_u8, EMB_LUT[16], and pos_lut[16]—accepting updates only when disjoint val_v2 improves.',
    specs: [
      { k: 'Frozen State', v: 'All sign-mag INT4 nibbles locked' },
      { k: 'Tuned Params', v: 'scale_u8 (per-row LM), bias, LUTs' },
      { k: 'Calibration', v: '2,400 train titles · gated on val_v2' },
      { k: 'Exact Int BPC', v: '1.7460 (+0.0019 vs 1.7441 PyT)' },
    ],
    formula:
      '1. lm_head row_scales[448] × {0.95..1.05}  +  lm_head bias_i8 shift ±{1,2,4,6}\n' +
      '2. Layer scale_u8 ±{1,2,3} across W_z, W_h, W_o, 2×(W_up, W_dn) in all 3 layers\n' +
      '3. EMB_LUT[16] ±{1,3} (keeping LUT[8] == LUT[0])  +  pos_lut[16] ±{1,2}  →  1.7470 → 1.7460 int BPC (12.069 PPL)',
    takeawayTitle: 'Why polish directly on integer silicon math?',
    takeaway:
      'Even with STE matching |x|>>1 and scale_u8 >> shift_u8, exporting continuous weights to discrete power-of-two shifts and int8 clamps introduces tiny rounding bias across 3 recurrent layers. Two fast coordinate passes against exact integer NLL eliminate almost the entire PyTorch-to-hardware gap (+0.0019 BPC) without ever touching benchmark_test.json.',
  },
  {
    id: 'rom',
    num: '05',
    shortName: '64 KB VMU ROM',
    title: '64 KB Dreamcast .vms Image & 3-Way Bit-Exact Verification',
    script: 'rom/build_rom.py · rom/verify_golden.py · web/verify_lc8670.mjs',
    tone: 'amber',
    badgeRight: '0xC8DA',
    svgLines: ['59,339 B + 5,744 B', 'LC8670 65,536 B .vms', '491/512 B · 0 VTRBF', 'decode_cfg = 0x03'],
    pillTop: 'CRC-16 0xC8DA',
    pillBot: '10/10 golden exact',
    mobileLines: [
      '59,339 B wts (0x6D1B) + 5,744 B ASM',
      '491/512 B · 0 VTRBF · decode 0x03',
      '100% 4×12 · 99.6% wrd · 10/10 exact',
    ],
    flowLabel: '',
    summary:
      'Packs 59,339 B of weights (CRC-16 0x6D1B, +53 B under $1800) together with the 5,744 B waterbear-assembled LC8670 kernel (+400 B free below $1800) into a bootable 65,536 B (128-block) Dreamcast VMU image (CRC-16 0xC8DA). Enables decode_cfg=0x03 inside Top-12 selection and verifies all 10 golden traces (143 steps) bit-for-bit across Python, C, and browser JS.',
    specs: [
      { k: 'ROM Packing', v: '5,744 B ASM + 59,339 B wts = 65,536 B' },
      { k: 'WRAM / Speed', v: '491/512 B · 0 B VTRBF · 3.79M cyc/tok' },
      { k: 'Output Quality', v: '100% 4×12 · 97.8% BAL / 99.6% CALM' },
      { k: 'Verification', v: '10/10 golden (143 steps) Py = C = JS' },
    ],
    formula:
      'vmu_ssm.vms (65,536 B, VMS CRC-16 0xC8DA): $0050 font/assets | $0200 VMS hdr | $0480 kernel | $1800 weights (0x6D1B)\n' +
      'decode_cfg = 0x03: b0 = 4×12 wrap & blank-line guard (CUR_COL + len ≤ 12), b1 = 4-tok BPE rep penalty (−24 = −1.5 nats)\n' +
      'Per-subreddit int test BPC: AITA 1.2719 · ASKRED 1.7372 · DADJOK 2.0035 · ELI5 2.0115  (overall 1.7460)',
    takeawayTitle: 'Zero-BPC-distortion formatting guard in < 1,500 cycles/token',
    takeaway:
      'Because decode_cfg=0x03 runs only inside filter_and_insert_topk after a single fast-reject comparison against TOP_LOG[11], ~95% of vocabulary rows skip it completely (<0.04% cycle cost). Raw lm_head logits stay completely untouched for honest BPC measurement while real VMU output hits 100.0% valid 4×12 layout.',
  },
];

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

export function initTrainingPipeline(container) {
  if (!container) return;

  let activeIdx = 2; // Default to Stage 03 (Annealed KD + INT4 QAT)
  let isMobile = window.matchMedia ? window.matchMedia('(max-width: 720px)').matches : false;

  container.innerHTML = `
    <div class="explorer-head tp-head">
      <div>
        <div class="eyebrow">Training &amp; Distillation Recipe &middot; 5 Stages</div>
        <h3>How r/VMU v4.0 Is Trained</h3>
      </div>
      <div class="tp-step-pills" role="tablist" aria-label="Training pipeline stages">
        ${TRAIN_PIPELINE_STAGES.map(
          (st, idx) => `
          <button type="button" class="tp-pill${idx === activeIdx ? ' is-active' : ''}"
                  data-tp-idx="${idx}" role="tab" aria-selected="${idx === activeIdx}">
            <span>${st.num}</span>${escHtml(st.shortName)}
          </button>`
        ).join('')}
      </div>
    </div>
    <div class="tp-svg-wrap" id="tp-svg-wrap"></div>
    <div class="tp-detail" id="tp-detail" aria-live="polite"></div>
  `;

  const svgWrap = container.querySelector('#tp-svg-wrap');
  const detailEl = container.querySelector('#tp-detail');
  const pills = Array.from(container.querySelectorAll('[data-tp-idx]'));

  function toneTokens(tone) {
    switch (tone) {
      case 'blue':
        return { stroke: '#2B6CB0', hdr: 'var(--svg-hdr-blue)', hdrT: 'var(--svg-hdr-blue-t)', sub: 'var(--svg-sub-blue)', subB: 'var(--svg-sub-blue-b)' };
      case 'purple':
        return { stroke: '#7C3AED', hdr: 'var(--svg-hdr-purple)', hdrT: 'var(--svg-hdr-purple-t)', sub: 'var(--svg-sub-purple)', subB: 'var(--svg-sub-purple-b)' };
      case 'orange':
        return { stroke: 'var(--accent)', hdr: 'var(--svg-hdr-orange)', hdrT: 'var(--svg-hdr-orange-t)', sub: 'var(--svg-sub-orange)', subB: 'var(--svg-sub-orange-b)' };
      case 'teal':
        return { stroke: 'var(--svg-teal)', hdr: 'var(--svg-hdr-teal)', hdrT: 'var(--svg-hdr-teal-t)', sub: 'var(--svg-sub-teal)', subB: 'var(--svg-sub-teal-b)' };
      default:
        return { stroke: '#D97706', hdr: 'var(--svg-hdr-amber)', hdrT: 'var(--svg-hdr-amber-t)', sub: 'var(--svg-sub-amber)', subB: 'var(--svg-sub-amber-b)' };
    }
  }

  function buildDesktopSvg() {
    const W = 980;
    const H = 296;
    const cardW = 168;
    const cardH = 168;
    const cardY = 38;
    const xs = [16, 211, 406, 601, 796];

    const bypassActive = activeIdx === 0 || activeIdx === 2;
    const bypassStroke = bypassActive ? 'var(--accent)' : 'var(--svg-oracle-line)';
    const bypassMarker = bypassActive ? 'url(#tp-arr-hi)' : 'url(#tp-arr)';

    let arrowsSvg = '';
    for (let i = 0; i < 4; i++) {
      const x1 = xs[i] + cardW + 2;
      const x2 = xs[i + 1] - 3;
      const y = cardY + 84;
      const isHi = activeIdx === i || activeIdx === i + 1;
      arrowsSvg += `
        <line x1="${x1}" y1="${y}" x2="${x2}" y2="${y}"
              stroke="${isHi ? 'var(--accent)' : 'var(--svg-oracle-line)'}"
              stroke-width="${isHi ? '2.2' : '1.6'}"
              marker-end="${isHi ? 'url(#tp-arr-hi)' : 'url(#tp-arr)'}" />`;
    }

    const cardsSvg = TRAIN_PIPELINE_STAGES.map((st, idx) => {
      const x = xs[idx];
      const isSel = idx === activeIdx;
      const tk = toneTokens(st.tone);
      const borderStroke = isSel ? 'var(--accent)' : tk.stroke;
      const borderW = isSel ? '2.4' : '1.5';
      const glowRect = isSel
        ? `<rect x="-3" y="-3" width="${cardW + 6}" height="${cardH + 6}" rx="10" fill="none" stroke="var(--accent)" stroke-width="1.4" opacity="0.32" />`
        : '';

      return `
        <g class="tp-node${isSel ? ' is-selected' : ''}" data-tp-node="${idx}"
           transform="translate(${x}, ${cardY})" tabindex="0" role="button"
           aria-pressed="${isSel}" aria-label="Stage ${st.num}: ${escHtml(st.title)}">
          ${glowRect}
          <rect x="0" y="0" width="${cardW}" height="${cardH}" rx="8"
                fill="var(--svg-card-bg)" stroke="${borderStroke}" stroke-width="${borderW}" />
          <rect x="1" y="1" width="${cardW - 2}" height="26" rx="7" fill="${tk.hdr}" />
          <text x="${cardW / 2}" y="18" text-anchor="middle" class="tp-box-t" fill="${tk.hdrT}">
            ${st.num} &middot; ${escHtml(st.shortName)}
          </text>
          <text x="${cardW / 2}" y="46" text-anchor="middle" class="tp-box-m">${escHtml(st.svgLines[0])}</text>
          <text x="${cardW / 2}" y="65" text-anchor="middle" class="tp-box-s">${escHtml(st.svgLines[1])}</text>
          <text x="${cardW / 2}" y="82" text-anchor="middle" class="tp-box-s">${escHtml(st.svgLines[2])}</text>
          <text x="${cardW / 2}" y="99" text-anchor="middle" class="tp-box-s">${escHtml(st.svgLines[3])}</text>
          <rect x="10" y="112" width="${cardW - 20}" height="46" rx="5" fill="${tk.sub}" stroke="${tk.subB}" />
          <text x="${cardW / 2}" y="131" text-anchor="middle" class="tp-pill-top" fill="${tk.hdrT}">${escHtml(st.pillTop)}</text>
          <text x="${cardW / 2}" y="148" text-anchor="middle" class="tp-pill-bot">${escHtml(st.pillBot)}</text>
        </g>`;
    }).join('');

    return `
      <svg viewBox="0 0 ${W} ${H}" class="tp-svg" role="img"
           aria-label="Five-stage VSSM v4.0 training and distillation pipeline from Reddit corpus to 64 KB VMU ROM">
        <defs>
          <marker id="tp-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--svg-oracle-line)" />
          </marker>
          <marker id="tp-arr-hi" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)" />
          </marker>
        </defs>

        <text x="16" y="21" class="tp-kicker">CLICK OR HOVER ANY STAGE TO INSPECT LOSS TERMS, SCHEDULES &amp; ARTIFACTS</text>
        <text x="964" y="21" text-anchor="end" class="tp-kicker-r">223.7K train &middot; 18.2M teacher &rarr; 105.6K int4 ROM</text>

        ${arrowsSvg}
        ${cardsSvg}

        <!-- Direct Hard-CE + 2D Cursor Target Flow: Stage 1 -> Stage 3 -->
        <path d="M 100 206 L 100 236 L 462 236 L 462 210"
              fill="none" stroke="${bypassStroke}" stroke-width="${bypassActive ? '1.9' : '1.4'}"
              stroke-dasharray="4 3" marker-end="${bypassMarker}" />
        <rect x="184" y="226" width="194" height="20" rx="10"
              fill="var(--svg-card-bg)" stroke="${bypassActive ? 'var(--accent)' : 'var(--border-strong)'}" stroke-width="1" />
        <text x="281" y="239.5" text-anchor="middle" class="tp-arc-lbl${bypassActive ? ' is-hi' : ''}">
          Hard CE + 2D cursor pos
        </text>

        <!-- Frozen Test Audit Guardrail Bar -->
        <rect x="16" y="258" width="948" height="26" rx="5" fill="var(--svg-rom-bg)" stroke="var(--border)" />
        <text x="28" y="274.5" class="tp-audit-l">
          FROZEN AUDIT: 1,199-title benchmark_test.json (41,583 chars) strictly excluded from stages 1&ndash;4
        </text>
        <text x="952" y="274.5" text-anchor="end" class="tp-audit-r">
          97.8% / 99.6% words &middot; 100% 4&times;12 &middot; Py/C/JS exact
        </text>
      </svg>`;
  }

  function buildMobileSvg() {
    const W = 330;
    const H = 660;
    const cardX = 28;
    const cardW = 292;
    const cardH = 96;
    const ys = [26, 148, 270, 392, 514];

    const bypassActive = activeIdx === 0 || activeIdx === 2;
    const bypassStroke = bypassActive ? 'var(--accent)' : 'var(--svg-oracle-line)';
    const bypassMarker = bypassActive ? 'url(#tp-m-arr-hi)' : 'url(#tp-m-arr)';

    let arrowsSvg = '';
    for (let i = 0; i < 4; i++) {
      const y1 = ys[i] + cardH + 2;
      const y2 = ys[i + 1] - 3;
      const midY = (y1 + y2) / 2 + 3;
      const isHi = activeIdx === i || activeIdx === i + 1;
      arrowsSvg += `
        <line x1="150" y1="${y1}" x2="150" y2="${y2}"
              stroke="${isHi ? 'var(--accent)' : 'var(--svg-oracle-line)'}"
              stroke-width="${isHi ? '2' : '1.5'}"
              marker-end="${isHi ? 'url(#tp-m-arr-hi)' : 'url(#tp-m-arr)'}" />
        <text x="162" y="${midY.toFixed(1)}" class="tp-m-flow${isHi ? ' is-hi' : ''}">
          ${escHtml(TRAIN_PIPELINE_STAGES[i].flowLabel)}
        </text>`;
    }

    const cardsSvg = TRAIN_PIPELINE_STAGES.map((st, idx) => {
      const y = ys[idx];
      const isSel = idx === activeIdx;
      const tk = toneTokens(st.tone);
      const borderStroke = isSel ? 'var(--accent)' : tk.stroke;
      const borderW = isSel ? '2.2' : '1.4';
      return `
        <g class="tp-node${isSel ? ' is-selected' : ''}" data-tp-node="${idx}"
           transform="translate(${cardX}, ${y})" tabindex="0" role="button"
           aria-pressed="${isSel}" aria-label="Stage ${st.num}: ${escHtml(st.title)}">
          <rect x="0" y="0" width="${cardW}" height="${cardH}" rx="8"
                fill="var(--svg-card-bg)" stroke="${borderStroke}" stroke-width="${borderW}" />
          <rect x="1" y="1" width="${cardW - 2}" height="24" rx="7" fill="${tk.hdr}" />
          <text x="10" y="16.5" class="tp-box-t" fill="${tk.hdrT}">
            ${st.num} &middot; ${escHtml(st.shortName)}
          </text>
          <text x="${cardW - 10}" y="16.5" text-anchor="end" class="tp-m-badge" fill="${tk.hdrT}">
            ${escHtml(st.badgeRight)}
          </text>
          <text x="10" y="44" class="tp-m-line1">${escHtml(st.mobileLines[0])}</text>
          <text x="10" y="63" class="tp-m-line2">${escHtml(st.mobileLines[1])}</text>
          <text x="10" y="82" class="tp-m-line3">${escHtml(st.mobileLines[2])}</text>
        </g>`;
    }).join('');

    return `
      <svg viewBox="0 0 ${W} ${H}" class="tp-svg tp-svg-mobile" role="img"
           aria-label="Five-stage VSSM v4.0 training and distillation pipeline">
        <defs>
          <marker id="tp-m-arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--svg-oracle-line)" />
          </marker>
          <marker id="tp-m-arr-hi" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6.5" markerHeight="6.5" orient="auto-start-reverse">
            <path d="M 0 1 L 10 5 L 0 9 z" fill="var(--accent)" />
          </marker>
        </defs>

        <text x="10" y="15" class="tp-kicker">TAP ANY STAGE TO INSPECT THE v4.0 RECIPE</text>

        <!-- Hard-CE Bypass Rail: Stage 1 -> Stage 3 -->
        <path d="M 28 74 L 11 74 L 11 318 L 24 318"
              fill="none" stroke="${bypassStroke}" stroke-width="${bypassActive ? '1.9' : '1.4'}"
              stroke-dasharray="4 3" marker-end="${bypassMarker}" />

        ${arrowsSvg}
        ${cardsSvg}

        <rect x="10" y="624" width="310" height="26" rx="5" fill="var(--svg-rom-bg)" stroke="var(--border)" />
        <text x="165" y="640.5" text-anchor="middle" class="tp-audit-m">
          1,199 test titles excluded &middot; 10/10 golden exact
        </text>
      </svg>`;
  }

  function renderDetail() {
    const st = TRAIN_PIPELINE_STAGES[activeIdx];
    detailEl.innerHTML = `
      <div class="tp-detail-head">
        <div>
          <span class="stage-tag">Stage ${st.num} / 05</span>
          <span class="tp-script-chip">${escHtml(st.script)}</span>
          <h4>${escHtml(st.title)}</h4>
        </div>
        <div class="tp-nav-btns">
          <button type="button" class="vexp-mini-btn" id="tp-prev" aria-label="Previous stage">&larr; Prev</button>
          <button type="button" class="vexp-mini-btn" id="tp-next" aria-label="Next stage">Next &rarr;</button>
        </div>
      </div>

      <p class="tp-summary">${escHtml(st.summary)}</p>

      <div class="tp-specs-grid">
        ${st.specs.map((sp) => `
          <div class="sm-item">
            <span>${escHtml(sp.k)}</span>
            <strong>${escHtml(sp.v)}</strong>
          </div>`).join('')}
      </div>

      <div class="tp-formula-box">
        <div class="tp-formula-lbl">Exact v4.0 Equations &amp; Schedule</div>
        <pre class="tp-formula-pre">${escHtml(st.formula)}</pre>
      </div>

      <div class="tp-takeaway">
        <strong>${escHtml(st.takeawayTitle)}:</strong> ${escHtml(st.takeaway)}
      </div>
    `;

    detailEl.querySelector('#tp-prev')?.addEventListener('click', () => {
      setActive((activeIdx + TRAIN_PIPELINE_STAGES.length - 1) % TRAIN_PIPELINE_STAGES.length);
    });
    detailEl.querySelector('#tp-next')?.addEventListener('click', () => {
      setActive((activeIdx + 1) % TRAIN_PIPELINE_STAGES.length);
    });
  }

  function drawSvg() {
    svgWrap.innerHTML = isMobile ? buildMobileSvg() : buildDesktopSvg();
    svgWrap.querySelectorAll('[data-tp-node]').forEach((node) => {
      const idx = Number(node.getAttribute('data-tp-node'));
      node.addEventListener('click', () => setActive(idx));
      node.addEventListener('mouseenter', () => {
        if (!isMobile && idx !== activeIdx) setActive(idx);
      });
      node.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          setActive(idx);
        }
      });
    });
  }

  function setActive(idx) {
    activeIdx = Math.max(0, Math.min(TRAIN_PIPELINE_STAGES.length - 1, idx));
    pills.forEach((btn, i) => {
      const on = i === activeIdx;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', String(on));
    });
    drawSvg();
    renderDetail();
  }

  pills.forEach((btn) => {
    btn.addEventListener('click', () => setActive(Number(btn.getAttribute('data-tp-idx'))));
  });

  if (window.matchMedia) {
    const mq = window.matchMedia('(max-width: 720px)');
    const onBp = (e) => {
      if (e.matches !== isMobile) {
        isMobile = e.matches;
        drawSvg();
      }
    };
    if (mq.addEventListener) mq.addEventListener('change', onBp);
    else if (mq.addListener) mq.addListener(onBp);
  }

  setActive(activeIdx);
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
      <rect x="${pad.left + 8}" y="${(oy - 23).toFixed(1)}" width="248" height="19" rx="3" fill="var(--svg-oracle-bg)" opacity="0.95" />
      <text x="${pad.left + 13}" y="${(oy - 10).toFixed(1)}" class="svg-oracle">
        v3 3.29M FP32 Oracle: ${oracleV3.test_bpc_pytorch.toFixed(3)} BPC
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
    // Offset v3.2 & v3.6a below their dots so connecting slopes and neighbors never crowd
    const labelDy = (s.key === 'v36a_nffn3' || s.key === 'exp2_v3_arch') ? 20 : -13;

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
    gapNote = `<span class="badge-accent">Closes 95.6% of gap to v3 3.29M FP32 Oracle</span>`;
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
