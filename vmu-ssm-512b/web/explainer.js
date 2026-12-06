/**
 * Interactive Visual Explainer for r/VMU ("How does an LLM fit in 512 bytes of RAM?")
 *
 * Three tactile, zero-dependency widgets matching the exact 3-layer d=64 MinGRU ROM:
 *   1. Memory Race: Transformer KV cache (384 B/token -> OOM at token 2) vs. MinGRU (192 B fixed)
 *   2. 1.58-Bit Ternary Byte Inspector: 4 weights packed in 1 Flash byte, zero hardware multiplies
 *   3. MinGRU Memory Gate Visualizer: 8-bit integer blend h_t = (1 - z) * h_{t-1} + z * h~
 */

const VMU_RAM_BYTES = 512;
const LAYERS = 3;
const DIM = 64;
const MINGRU_STATE_BYTES = LAYERS * DIM; // 192 B
const MINGRU_OTHER_BYTES = 277;          // 64B x + 48B FFN + 36B Top-12 + 32B stack + 97B UI/ctrl = 469 B total
const KV_BYTES_PER_TOKEN = 2 * LAYERS * DIM; // 384 B/token (K + V per layer, int8)
const MAX_TOKENS = 32;
const CEILING_PCT = 44; // Position of the 512 B red ceiling line on the horizontal track

const SAMPLE_STREAM = [
  'AITA', 'FOR', 'BEING', 'UPSET', 'MY', "FRIEND'S", 'PARTY', '?',
  'REDDIT,', 'WHAT', 'IS', 'YOUR', 'FAVORITE', 'SOUND', '?',
  'HOW', 'DID', 'THE', 'ROMANS', 'BUILD', 'ROADS', '?',
  'WHAT', 'DO', 'YOU', 'CALL', 'A', 'DOG', 'IN', 'A', 'DREAM', '?',
];

// Curated authentic ternary bytes (MSB->LSB trit pairs: 00=0, 01=+1, 10=-1)
const DEFAULT_TERNARY_SAMPLES = [
  { byte: 0x96, label: 'Packed Flash Byte', act: [28, -14, 42, -19] },
  { byte: 0x59, label: 'MinGRU Gate Row',   act: [34, 18, -26, 15] },
  { byte: 0x00, label: 'Zero-Skip Byte',    act: [28, -14, 42, -19] },
  { byte: 0x64, label: 'FFN Up-Proj Row',   act: [-31, 22, 16, -24] },
  { byte: 0xA5, label: 'MinGRU Cand Row',   act: [19, -27, 35, 12] },
  { byte: 0x18, label: 'Sparse Weight',     act: [40, -16, -22, 29] },
];

// 8 representative signed int8 lanes from the 192-byte hidden state
const GATE_OLD_H  = [96, -72, 84, -40, 110, -88, 64, -52];
const GATE_CAND_H = [-60, 94, -36, 104, -74, 52, -92, 86];

function fmtSigned(n) {
  return n > 0 ? `+${n}` : `${n}`;
}

function fmtHex2(b) {
  return `0x${(b & 0xFF).toString(16).toUpperCase().padStart(2, '0')}`;
}

function fmtBinaryTrits(b) {
  const s = (b & 0xFF).toString(2).padStart(8, '0');
  return `${s.slice(0, 2)} ${s.slice(2, 4)} ${s.slice(4, 6)} ${s.slice(6, 8)}`;
}

/**
 * Decode a packed ternary byte into 4 trits ordered MSB -> LSB (b7:6, b5:4, b3:2, b1:0)
 * so the visual cards read left-to-right identically to the binary representation.
 * Exact LC8670 encoding: 00 -> 0 (SKIP), 01 -> +1 (ADD), 10 -> -1 (SUB).
 */
function unpackTrits(byte) {
  const shifts = [6, 4, 2, 0];
  return shifts.map((sh) => {
    const code = (byte >> sh) & 0x03;
    if (code === 1) return 1;
    if (code === 2) return -1;
    return 0;
  });
}

function packTrits(trits) {
  const shifts = [6, 4, 2, 0];
  let out = 0;
  for (let i = 0; i < 4; i++) {
    const t = trits[i];
    const code = t === 1 ? 1 : (t === -1 ? 2 : 0);
    out |= (code << shifts[i]);
  }
  return out & 0xFF;
}

function isCleanTernaryByte(b) {
  for (let sh = 0; sh < 8; sh += 2) {
    if (((b >> sh) & 0x03) === 3) return false;
  }
  return true;
}

/**
 * Piece-wise linear (0..512 B) + logarithmic (>512 B..12,288 B) track position.
 * Keeps the 512 B hardware ceiling prominent while letting token 2 visibly slam past it
 * and token 32 (12,288 B) reach 100%.
 */
function bytesToTrackPct(bytes) {
  if (bytes <= VMU_RAM_BYTES) {
    return (bytes / VMU_RAM_BYTES) * CEILING_PCT;
  }
  const maxBytes = KV_BYTES_PER_TOKEN * MAX_TOKENS; // 12,288 B
  const ratio = Math.log2(bytes / VMU_RAM_BYTES) / Math.log2(maxBytes / VMU_RAM_BYTES);
  return CEILING_PCT + Math.min(1, ratio) * (100 - CEILING_PCT);
}

function blendInt8(hPrev, hCand, z) {
  const num = (255 - z) * hPrev + z * hCand;
  return Math.max(-127, Math.min(127, Math.round(num / 255)));
}

export function initVisualExplainer(container) {
  if (!container) return null;

  // Shared state for the 3 interactive labs
  let tokenCount = 8;
  let playing = false;
  let playTimer = null;

  let ternarySamples = DEFAULT_TERNARY_SAMPLES.map((s) => ({ ...s, act: [...s.act] }));
  let sampleIdx = 0;
  let curTrits = unpackTrits(ternarySamples[0].byte);
  let curActs = [...ternarySamples[0].act];
  let curByteLabel = ternarySamples[0].label;

  let gateZ = 48;
  let activeLane = 0;

  container.innerHTML = `
    <!-- Lab 01: Interactive Memory Race -->
    <article class="vexp-card vexp-race-card" aria-label="Interactive memory race between Transformer KV cache and MinGRU state">
      <div class="vexp-head">
        <div class="vexp-title-row">
          <span class="explainer-num">01</span>
          <div>
            <h3>Memory Race: Transformer KV Cache vs. MinGRU State</h3>
            <p class="vexp-sub">
              Same 3-layer, <code>d=64</code> model generating a headline. A Transformer appends
              <code>384 B</code> to its KV cache on every word; MinGRU rewrites one fixed <code>192 B</code> state forever.
            </p>
          </div>
        </div>
        <div class="vexp-controls">
          <button type="button" class="vexp-play-btn" id="vexp-race-play" aria-pressed="false">
            <span class="vexp-play-ico" aria-hidden="true">&#9654;</span>
            <span class="vexp-play-txt">Play</span>
          </button>
          <div class="vexp-slider-wrap">
            <label class="sr-only" for="vexp-token-slider">Generated tokens</label>
            <input type="range" id="vexp-token-slider" class="vexp-range" min="1" max="${MAX_TOKENS}" value="${tokenCount}" />
          </div>
          <span class="vexp-readout" id="vexp-token-readout">Token 8 / 32</span>
        </div>
      </div>

      <div class="vexp-lcd-strip" aria-live="polite">
        <span class="vexp-lcd-kicker">STREAM</span>
        <div class="vexp-lcd-tokens" id="vexp-lcd-tokens"></div>
      </div>

      <div class="vexp-race-chart">
        <div class="vexp-ceiling-band" style="left:${CEILING_PCT}%" aria-hidden="true">
          <div class="vexp-ceiling-tag">512 B VMU LIMIT</div>
          <div class="vexp-overflow-label">OVERFLOW (&gt; 512 B)</div>
        </div>

        <!-- Row 1: Transformer -->
        <div class="vexp-race-row">
          <div class="vexp-race-meta">
            <span class="vexp-race-name">Transformer <small>KV cache = 2&times;3&times;64&times;t</small></span>
            <span class="vexp-race-stat" id="vexp-tf-stat"></span>
          </div>
          <div class="vexp-track">
            <div class="vexp-bar-safe" id="vexp-tf-safe"></div>
            <div class="vexp-bar-oom" id="vexp-tf-oom"></div>
            <span class="vexp-oom-flag" id="vexp-tf-flag">OOM!</span>
          </div>
        </div>

        <!-- Row 2: MinGRU SSM -->
        <div class="vexp-race-row">
          <div class="vexp-race-meta">
            <span class="vexp-race-name">MinGRU SSM <small>Fixed state = 3&times;64</small></span>
            <span class="vexp-race-stat" id="vexp-ssm-stat"></span>
          </div>
          <div class="vexp-track">
            <div class="vexp-bar-ssm" style="width:${bytesToTrackPct(MINGRU_STATE_BYTES).toFixed(2)}%">
              <span>192 B</span>
            </div>
            <div class="vexp-bar-sys"
                 style="left:${bytesToTrackPct(MINGRU_STATE_BYTES).toFixed(2)}%;width:${(bytesToTrackPct(MINGRU_STATE_BYTES + MINGRU_OTHER_BYTES) - bytesToTrackPct(MINGRU_STATE_BYTES)).toFixed(2)}%"
                 title="Activations, FFN scratchpad, stack, and LCD UI">
              <span>+277 B app</span>
            </div>
          </div>
        </div>

        <div class="vexp-axis" aria-hidden="true">
          <span style="left:0%">0 B</span>
          <span style="left:${bytesToTrackPct(192).toFixed(1)}%">192 B</span>
          <span class="is-limit" style="left:${CEILING_PCT}%">512 B</span>
          <span style="left:${bytesToTrackPct(2048).toFixed(1)}%">2 KB</span>
          <span class="is-end" style="left:100%">12 KB</span>
        </div>
      </div>

      <div class="vexp-verdict" id="vexp-race-verdict"></div>
    </article>

    <!-- Bottom 2-Column Interactive Labs -->
    <div class="vexp-labs-grid">
      <!-- Lab 02: 1.58-Bit Ternary Byte Inspector -->
      <article class="vexp-card" aria-label="Interactive 1.58-bit ternary byte inspector">
        <div class="vexp-head-compact">
          <div class="vexp-title-row">
            <span class="explainer-num">02</span>
            <div>
              <h3>4 Weights in 1 Byte, Zero Multiplies</h3>
              <p class="vexp-sub">
                Each Flash byte holds four 2-bit trits (<code>00</code> skip, <code>01</code> +1, <code>10</code> &minus;1).
                Tap any trit to flip it.
              </p>
            </div>
          </div>
        </div>

        <div class="vexp-byte-bar">
          <div class="vexp-byte-id">
            <code class="vexp-hex-pill" id="vexp-hex-val">0x96</code>
            <code class="vexp-bin-val" id="vexp-bin-val">10 01 01 10</code>
            <span class="vexp-byte-src" id="vexp-byte-src">Packed Flash Byte</span>
          </div>
          <button type="button" class="vexp-mini-btn" id="vexp-next-byte">Next Byte &rarr;</button>
        </div>

        <div class="vexp-trit-grid" id="vexp-trit-grid"></div>

        <div class="vexp-sum-box">
          <div class="vexp-sum-head">
            <span>Running 16-bit integer sum</span>
            <span class="vexp-zero-mul">0 HW MUL</span>
          </div>
          <div class="vexp-sum-tape" id="vexp-sum-tape"></div>
          <div class="vexp-sum-foot" id="vexp-sum-foot"></div>
        </div>
      </article>

      <!-- Lab 03: MinGRU Memory Gate Visualizer -->
      <article class="vexp-card" aria-label="Interactive MinGRU update gate visualizer">
        <div class="vexp-head-compact">
          <div class="vexp-title-row">
            <span class="explainer-num">03</span>
            <div>
              <h3>MinGRU Memory Gate</h3>
              <p class="vexp-sub">
                <code>h<sub>t</sub> = (1 &minus; z)&middot;h<sub>t&minus;1</sub> + z&middot;h&#771;</code> —
                one 8-bit gate decides whether to hold context or write a new word.
              </p>
            </div>
          </div>
        </div>

        <div class="vexp-gate-controls">
          <div class="vexp-gate-slider-row">
            <label for="vexp-gate-slider" class="vexp-gate-lbl">Gate <code>z</code></label>
            <input type="range" id="vexp-gate-slider" class="vexp-range" min="0" max="255" value="${gateZ}" />
            <span class="vexp-readout" id="vexp-gate-readout">z = 48</span>
          </div>
          <div class="vexp-preset-row" role="group" aria-label="Gate z presets">
            <button type="button" class="vexp-preset-btn" data-z="24">Hold (24)</button>
            <button type="button" class="vexp-preset-btn" data-z="128">Blend (128)</button>
            <button type="button" class="vexp-preset-btn" data-z="235">Overwrite (235)</button>
            <span class="vexp-gate-mix" id="vexp-gate-mix">81% old &middot; 19% new</span>
          </div>
        </div>

        <div class="vexp-gate-rows" id="vexp-gate-rows"></div>

        <div class="vexp-gate-math" id="vexp-gate-math"></div>
      </article>
    </div>

    <!-- Concise Notes for Tricks 04 & 05 -->
    <div class="vexp-notes-grid">
      <div class="vexp-note-card">
        <span class="explainer-num">04</span>
        <div>
          <h4>Dual-Tile FFNs + 4-Bit Output Head</h4>
          <p>
            Two FFN passes share the exact same 48-byte scratchpad back-to-back—doubling capacity
            for zero extra RAM—while embeddings and the word predictor stay at 4-bit.
          </p>
        </div>
      </div>
      <div class="vexp-note-card">
        <span class="explainer-num">05</span>
        <div>
          <h4>Whole-Word Vocab + Teacher Distillation</h4>
          <p>
            A 448-word Reddit vocabulary lets the model emit common words in one step instead of
            spelling letter-by-letter, and distilling from a larger teacher pushed fluency to ~95% real words.
          </p>
        </div>
      </div>
    </div>
  `;

  // ── Element References ──────────────────────────────────────────────────
  const playBtn = container.querySelector('#vexp-race-play');
  const playIco = playBtn.querySelector('.vexp-play-ico');
  const playTxt = playBtn.querySelector('.vexp-play-txt');
  const tokSlider = container.querySelector('#vexp-token-slider');
  const tokReadout = container.querySelector('#vexp-token-readout');
  const lcdTokensEl = container.querySelector('#vexp-lcd-tokens');
  const tfStatEl = container.querySelector('#vexp-tf-stat');
  const tfSafeEl = container.querySelector('#vexp-tf-safe');
  const tfOomEl = container.querySelector('#vexp-tf-oom');
  const tfFlagEl = container.querySelector('#vexp-tf-flag');
  const ssmStatEl = container.querySelector('#vexp-ssm-stat');
  const raceVerdictEl = container.querySelector('#vexp-race-verdict');

  const hexValEl = container.querySelector('#vexp-hex-val');
  const binValEl = container.querySelector('#vexp-bin-val');
  const byteSrcEl = container.querySelector('#vexp-byte-src');
  const nextByteBtn = container.querySelector('#vexp-next-byte');
  const tritGridEl = container.querySelector('#vexp-trit-grid');
  const sumTapeEl = container.querySelector('#vexp-sum-tape');
  const sumFootEl = container.querySelector('#vexp-sum-foot');

  const gateSlider = container.querySelector('#vexp-gate-slider');
  const gateReadout = container.querySelector('#vexp-gate-readout');
  const gateMixEl = container.querySelector('#vexp-gate-mix');
  const gateRowsEl = container.querySelector('#vexp-gate-rows');
  const gateMathEl = container.querySelector('#vexp-gate-math');
  const presetBtns = container.querySelectorAll('[data-z]');

  // ── Lab 01 Renderer: Memory Race ────────────────────────────────────────
  function renderRace() {
    const kvBytes = KV_BYTES_PER_TOKEN * tokenCount;
    const isOom = kvBytes > VMU_RAM_BYTES;
    const totalPct = bytesToTrackPct(kvBytes);

    tokSlider.value = String(tokenCount);
    tokReadout.textContent = `Token ${tokenCount} / ${MAX_TOKENS}`;

    // Render live olive-LCD token stream (show recent window so it stays compact on mobile)
    const startIdx = Math.max(0, tokenCount - 10);
    const visible = SAMPLE_STREAM.slice(startIdx, tokenCount);
    const prefixEllipsis = startIdx > 0 ? '<span class="vexp-tok-ell">&hellip;</span>' : '';
    lcdTokensEl.innerHTML = prefixEllipsis + visible.map((tok, i) => {
      const isLast = i === visible.length - 1;
      return `<span class="vexp-tok${isLast ? ' is-cur' : ''}">${tok}</span>`;
    }).join('');

    // Transformer bar split at the 512 B ceiling line
    if (!isOom) {
      tfSafeEl.style.width = `${totalPct.toFixed(2)}%`;
      tfSafeEl.classList.remove('is-breached');
      tfOomEl.style.left = `${CEILING_PCT}%`;
      tfOomEl.style.width = '0%';
      tfFlagEl.classList.remove('is-visible');
      tfStatEl.innerHTML =
        `<strong>${kvBytes} B</strong> <span class="vexp-pill is-warn">${VMU_RAM_BYTES - kvBytes} B left</span>`;
    } else {
      const overflowW = Math.max(2, totalPct - CEILING_PCT);
      const mult = (kvBytes / VMU_RAM_BYTES).toFixed(1).replace(/\.0$/, '');
      tfSafeEl.style.width = `${CEILING_PCT}%`;
      tfSafeEl.classList.add('is-breached');
      tfOomEl.style.left = `${CEILING_PCT}%`;
      tfOomEl.style.width = `${overflowW.toFixed(2)}%`;
      tfFlagEl.classList.add('is-visible');
      tfFlagEl.textContent = `OOM! ${mult}× RAM`;
      tfFlagEl.style.left = `${Math.min(88, Math.max(CEILING_PCT + 2, totalPct - 14)).toFixed(1)}%`;
      tfStatEl.innerHTML =
        `<strong class="is-danger">${kvBytes.toLocaleString()} B</strong> <span class="vexp-pill is-danger">OOM! +${(kvBytes - VMU_RAM_BYTES).toLocaleString()} B</span>`;
    }

    ssmStatEl.innerHTML =
      `<strong>${MINGRU_STATE_BYTES} B state</strong> <span class="vexp-pill is-ok">${VMU_RAM_BYTES - MINGRU_STATE_BYTES} B free</span>`;

    if (tokenCount === 1) {
      raceVerdictEl.innerHTML =
        `<strong>Token 1:</strong> Transformer KV cache already takes <code>384 B</code> (75% of RAM). Slide to token 2 to watch it crash.`;
    } else if (tokenCount === 2) {
      raceVerdictEl.innerHTML =
        `<strong class="is-danger">Token 2 — OOM!</strong> Transformer KV cache hits <code>768 B</code> and slams straight past the 512 B wall. MinGRU stays locked at <code>192 B</code>.`;
    } else {
      const mult = (kvBytes / VMU_RAM_BYTES).toFixed(1).replace(/\.0$/, '');
      raceVerdictEl.innerHTML =
        `<strong class="is-danger">Token ${tokenCount}:</strong> Transformer needs <code>${kvBytes.toLocaleString()} B</code> (${mult}&times; the entire VMU). MinGRU still uses <code>192 B</code>, leaving <code>320 B</code> for activations, stack, and UI.`;
    }
  }

  function setPlaying(next) {
    playing = next;
    playBtn.setAttribute('aria-pressed', String(playing));
    playBtn.classList.toggle('is-playing', playing);
    playIco.innerHTML = playing ? '&#10074;&#10074;' : '&#9654;';
    playTxt.textContent = playing ? 'Pause' : 'Play';

    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    if (playing) {
      if (tokenCount >= MAX_TOKENS) {
        tokenCount = 1;
        renderRace();
      }
      playTimer = setInterval(() => {
        if (tokenCount >= MAX_TOKENS) {
          tokenCount = 1;
        } else {
          tokenCount += 1;
        }
        renderRace();
      }, 340);
    }
  }

  playBtn.addEventListener('click', () => setPlaying(!playing));
  tokSlider.addEventListener('input', () => {
    if (playing) setPlaying(false);
    tokenCount = Number(tokSlider.value);
    renderRace();
  });

  // ── Lab 02 Renderer: 1.58-Bit Ternary Byte Inspector ────────────────────
  const BIT_LABELS = ['b7:6', 'b5:4', 'b3:2', 'b1:0'];

  function renderTernary() {
    const byteVal = packTrits(curTrits);
    hexValEl.textContent = fmtHex2(byteVal);
    binValEl.textContent = fmtBinaryTrits(byteVal);
    byteSrcEl.textContent = curByteLabel;

    let acc = 0;
    let addCnt = 0;
    let subCnt = 0;
    let skipCnt = 0;
    const steps = [{ label: 'Start', val: 0, kind: 'start' }];

    tritGridEl.innerHTML = curTrits.map((t, idx) => {
      const act = curActs[idx];
      const bits = t === 1 ? '01' : (t === -1 ? '10' : '00');
      const op = t === 1 ? 'ADD' : (t === -1 ? 'SUB' : 'SKIP');
      const weightTxt = t === 1 ? '+1' : (t === -1 ? '−1' : '0');
      const kind = t === 1 ? 'add' : (t === -1 ? 'sub' : 'skip');

      let deltaTxt = 'skip';
      if (t === 1) {
        acc += act;
        addCnt += 1;
        deltaTxt = fmtSigned(act);
        steps.push({ label: `ADD ${fmtSigned(act)}`, val: acc, kind: 'add' });
      } else if (t === -1) {
        acc -= act;
        subCnt += 1;
        deltaTxt = fmtSigned(-act);
        steps.push({ label: `SUB ${fmtSigned(act)}`, val: acc, kind: 'sub' });
      } else {
        skipCnt += 1;
        steps.push({ label: 'SKIP', val: acc, kind: 'skip' });
      }

      return `
        <button type="button" class="vexp-trit-card is-${kind}" data-trit-idx="${idx}"
                aria-label="Bits ${BIT_LABELS[idx]}, value ${weightTxt} ${op}, activation ${fmtSigned(act)}. Click to cycle.">
          <span class="vexp-trit-pos">${BIT_LABELS[idx]}</span>
          <strong class="vexp-trit-bits">${bits}</strong>
          <span class="vexp-trit-op">${weightTxt} &middot; ${op}</span>
          <span class="vexp-trit-act">x[${idx}] = ${fmtSigned(act)}</span>
          <span class="vexp-trit-delta">${deltaTxt}</span>
        </button>
      `;
    }).join('');

    tritGridEl.querySelectorAll('[data-trit-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const i = Number(btn.getAttribute('data-trit-idx'));
        // Cycle: 0 -> +1 -> -1 -> 0
        curTrits[i] = curTrits[i] === 0 ? 1 : (curTrits[i] === 1 ? -1 : 0);
        curByteLabel = 'Edited Byte';
        renderTernary();
      });
    });

    if (byteVal === 0x00) {
      sumTapeEl.innerHTML = `
        <div class="vexp-fast-skip">
          <strong>0x00 Fast-Skip!</strong> The LC8670 tests <code>bnz</code> once and skips all 4 weights in a single branch.
        </div>`;
    } else {
      sumTapeEl.innerHTML = steps.map((st, idx) => {
        const arrow = idx > 0 ? '<span class="vexp-tape-arr" aria-hidden="true">&rarr;</span>' : '';
        const isLast = idx === steps.length - 1;
        return `${arrow}<span class="vexp-tape-step is-${st.kind}${isLast ? ' is-final' : ''}">
          <em>${st.label}</em>
          <strong>${fmtSigned(st.val)}</strong>
        </span>`;
      }).join('');
    }

    sumFootEl.innerHTML = `
      <span>${addCnt} ADD &middot; ${subCnt} SUB &middot; ${skipCnt} SKIP</span>
      <strong>Dot sum = ${fmtSigned(acc)}</strong>
    `;
  }

  nextByteBtn.addEventListener('click', () => {
    sampleIdx = (sampleIdx + 1) % ternarySamples.length;
    const s = ternarySamples[sampleIdx];
    curTrits = unpackTrits(s.byte);
    curActs = [...s.act];
    curByteLabel = s.label;
    renderTernary();
  });

  // ── Lab 03 Renderer: MinGRU Memory Gate Visualizer ──────────────────────
  function renderGate() {
    const z = gateZ;
    const newPct = Math.round((z / 255) * 100);
    const oldPct = 100 - newPct;

    gateSlider.value = String(z);
    gateReadout.textContent = `z = ${z}`;
    gateMixEl.textContent = `${oldPct}% old · ${newPct}% new`;

    presetBtns.forEach((b) => {
      const bz = Number(b.getAttribute('data-z'));
      b.classList.toggle('is-active', Math.abs(bz - z) <= 4);
    });

    const blended = GATE_OLD_H.map((hv, i) => blendInt8(hv, GATE_CAND_H[i], z));

    let stateTag = 'Holding "AITA FOR"';
    let stateTone = 'is-hold';
    if (z >= 175) {
      stateTag = 'Overwriting with "PARTY?"';
      stateTone = 'is-write';
    } else if (z >= 80) {
      stateTag = 'Blending old + new';
      stateTone = 'is-blend';
    }

    const rows = [
      {
        title: 'Old memory h<sub>t&minus;1</sub>',
        tag: '"AITA FOR"',
        tagCls: 'is-old',
        vals: GATE_OLD_H,
      },
      {
        title: 'New candidate h&#771;',
        tag: '"PARTY?"',
        tagCls: 'is-new',
        vals: GATE_CAND_H,
      },
      {
        title: 'Updated state h<sub>t</sub>',
        tag: stateTag,
        tagCls: stateTone,
        vals: blended,
        isResult: true,
      },
    ];

    gateRowsEl.innerHTML = rows.map((row) => `
      <div class="vexp-gate-row${row.isResult ? ' is-result' : ''}">
        <div class="vexp-gate-row-head">
          <span class="vexp-gate-row-title">${row.title}</span>
          <span class="vexp-gate-tag ${row.tagCls}">${row.tag}</span>
        </div>
        <div class="vexp-cells">
          ${row.vals.map((v, i) => {
            const mag = Math.round((Math.abs(v) / 127) * 100);
            const signCls = v >= 0 ? 'is-pos' : 'is-neg';
            const selCls = i === activeLane ? ' is-lane-active' : '';
            return `
              <button type="button" class="vexp-cell ${signCls}${selCls}" data-lane="${i}"
                      aria-label="Lane ${i}, value ${fmtSigned(v)}">
                <span class="vexp-cell-bar-wrap" aria-hidden="true">
                  <span class="vexp-cell-bar" style="height:${Math.max(10, mag)}%"></span>
                </span>
                <span class="vexp-cell-val">${fmtSigned(v)}</span>
              </button>`;
          }).join('')}
        </div>
      </div>
    `).join('');

    gateRowsEl.querySelectorAll('[data-lane]').forEach((btn) => {
      btn.addEventListener('click', () => {
        activeLane = Number(btn.getAttribute('data-lane'));
        renderGate();
      });
    });

    const hOld = GATE_OLD_H[activeLane];
    const hNew = GATE_CAND_H[activeLane];
    const hOut = blended[activeLane];
    gateMathEl.innerHTML = `
      <span class="vexp-math-lbl">Lane ${activeLane}</span>
      <code>((255&minus;${z})&middot;(${fmtSigned(hOld)}) + ${z}&middot;(${fmtSigned(hNew)})) / 255 = <strong>${fmtSigned(hOut)}</strong></code>
    `;
  }

  gateSlider.addEventListener('input', () => {
    gateZ = Number(gateSlider.value);
    renderGate();
  });

  presetBtns.forEach((btn) => {
    btn.addEventListener('click', () => {
      gateZ = Number(btn.getAttribute('data-z'));
      renderGate();
    });
  });

  // Initial render
  renderRace();
  renderTernary();
  renderGate();

  return {
    /**
     * Optional hook: once `vmu_ssm.vms` finishes loading, enrich the Ternary Byte Inspector's
     * "Next Byte" deck with genuine packed ternary weight bytes straight from Flash ROM.
     */
    attachRom(romBytes, weightsMeta) {
      if (!romBytes || !weightsMeta) return;
      const start = 0x1800 + (weightsMeta.offLayers || 0) + 16;
      const end = Math.min(romBytes.length, 0x1800 + (weightsMeta.offLmHead || 0));
      if (end <= start + 64) return;

      const actsBank = [
        [28, -14, 42, -19],
        [34, 18, -26, 15],
        [-31, 22, 16, -24],
        [19, -27, 35, 12],
        [40, -16, -22, 29],
        [-18, 33, -25, 21],
      ];

      // Try to find a genuine 0x96 byte in Flash layers for authentic address citation
      let addr96 = -1;
      let addr00 = -1;
      const picked = [];
      const seenBytes = new Set([0x96, 0x00]);

      for (let a = start; a < end; a++) {
        const b = romBytes[a];
        if (addr96 < 0 && b === 0x96) addr96 = a;
        if (addr00 < 0 && b === 0x00) addr00 = a;
        if (addr96 >= 0 && addr00 >= 0) break;
      }

      const stride = Math.max(17, Math.floor((end - start) / 24));
      for (let a = start + 64; a < end && picked.length < 4; a += stride) {
        const b = romBytes[a];
        if (isCleanTernaryByte(b) && !seenBytes.has(b)) {
          seenBytes.add(b);
          picked.push({
            byte: b,
            label: `ROM $${a.toString(16).toUpperCase().padStart(4, '0')}`,
            act: actsBank[(picked.length + 1) % actsBank.length],
          });
        }
      }

      const nextDeck = [
        {
          byte: 0x96,
          label: addr96 >= 0 ? `ROM $${addr96.toString(16).toUpperCase().padStart(4, '0')}` : 'Packed Flash Byte',
          act: actsBank[0],
        },
        ...picked.slice(0, 2),
        {
          byte: 0x00,
          label: addr00 >= 0 ? `ROM $${addr00.toString(16).toUpperCase().padStart(4, '0')} · Zero-Skip` : 'Zero-Skip Byte',
          act: actsBank[0],
        },
        ...picked.slice(2),
      ];

      if (nextDeck.length >= 3) {
        ternarySamples = nextDeck;
        if (sampleIdx === 0 && packTrits(curTrits) === 0x96) {
          curByteLabel = ternarySamples[0].label;
          byteSrcEl.textContent = curByteLabel;
        }
      }
    },
  };
}
