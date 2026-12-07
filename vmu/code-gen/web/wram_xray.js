/**
 * Live 512-Byte RAM X-Ray Inspector, PROG_BUF Bytecode Monitor, VM Stack & Top-8 View.
 *
 * Maps every byte of LC8670 WRAM Bank 0 and Bank 1 to its exact symbol in
 * `vmu_bytecode.asm`, visually highlighting `PROG_BUF` ($A0..$AF) as the
 * MinGRU writes opcodes straight into Bank 0 and `VM_STK` ($B0..$B5) as the
 * 8-bit Stack-VM evaluates shaders and Piezo Bytebeat pitches.
 */

import { toSigned8 } from './lc8670.js';

export const WRAM_REGIONS = {
  state:  { id: 'state',  label: 'Hidden state h[0..2]', size: '192 B', color: '#E85D22', bg: '#FCE6DC', darkColor: '#FF6A2B', darkBg: '#2A1814' },
  act:    { id: 'act',    label: 'Activation x[64]',     size: '64 B',  color: '#2B6CB0', bg: '#DCEAF8', darkColor: '#3B82F6', darkBg: '#132036' },
  ffn:    { id: 'ffn',    label: 'FFN scratch tmp',      size: '48 B',  color: '#0D9488', bg: '#D6F3EF', darkColor: '#14B8A6', darkBg: '#112829' },
  prog:   { id: 'prog',   label: 'PROG_BUF ($A0..$AF)',  size: '16 B',  color: '#15803D', bg: '#DCFCE7', darkColor: '#22C55E', darkBg: '#12291C' },
  vmstk:  { id: 'vmstk',  label: 'VM_STK ($B0..$B5)',    size: '6 B',   color: '#BE185D', bg: '#FCE7F3', darkColor: '#EC4899', darkBg: '#2D1526' },
  topk:   { id: 'topk',   label: 'Top-8 sampler',        size: '16 B',  color: '#B45309', bg: '#FBECC8', darkColor: '#F59E0B', darkBg: '#292112' },
  stack:  { id: 'stack',  label: 'CPU stack',            size: '24 B',  color: '#7C3AED', bg: '#ECE4FC', darkColor: '#A855F7', darkBg: '#1F1733' },
  ctrl:   { id: 'ctrl',   label: 'Control / VM / Audio', size: '140 B', color: '#475569', bg: '#E5E7EB', darkColor: '#64748B', darkBg: '#1A212E' },
  spare:  { id: 'spare',  label: 'Free headroom',        size: '6 B',   color: '#94A3B8', bg: '#F3F2EE', darkColor: '#475569', darkBg: '#151B26' },
};

const BANK0_SYMBOLS = {
  0x00: 'B0_R0 (RAM ptr)', 0x01: 'B0_R1 (RAM ptr)', 0x02: 'B0_R2 (XRAM ptr)', 0x03: 'B0_R3 (SFR ptr)',
  0x04: 'CFG_L (3 layers)', 0x05: 'CFG_D (64 dim)', 0x06: 'CFG_D4 (16 B/row)', 0x07: 'CFG_D2 (32 B/row)',
  0x08: 'CFG_DFF (48)', 0x09: 'CFG_DFF4 (12)', 0x0A: 'CFG_NFFN (2 tiles)', 0x0B: 'CFG_MOUT (28 ops)',
  0x0C: 'B1_H0 ($10)', 0x0D: 'B1_H1 ($50)', 0x0E: 'B1_X ($90)', 0x0F: 'B1_TMP ($D0)',
  0x28: 'PG_SIG ($21)', 0x29: 'PG_TANH ($22)', 0x2A: 'PG_EXP ($23)', 0x2B: 'PG_SIN ($24)',
  0x32: 'CUR_LAYER (0..2)', 0x33: 'CUR_H_BASE', 0x34: 'ROW_IDX', 0x35: 'ROW_MAX',
  0x36: 'PRE_Z', 0x37: 'PRE_H', 0x38: 'GATE_Z', 0x39: 'GATE_HT', 0x3A: 'GATE_H',
  0x54: 'CFG_TOPK (8)', 0x56: 'CFG_MINLEN (8)', 0x57: 'CFG_MAXLEN (16)',
  0x58: 'TOP_SUM', 0x59: 'TOP_THRESH', 0x5A: 'CAND_TOK', 0x5B: 'CAND_LOG',
  0x5C: 'RNG_L (LFSR)', 0x5D: 'RNG_H (LFSR)', 0x5E: 'SEED_L', 0x5F: 'SEED_H',
  0x60: 'TEMP_MUL', 0x61: 'VIBE_IDX (0..3)', 0x62: 'CUR_TOK', 0x63: 'GEN_STEP',
  0x64: 'FFN_IDX (0..1)', 0x65: 'CUR_COL', 0x66: 'CUR_ROW', 0x67: 'PREV_P3',
  0x68: 'ROM_STATUS', 0x69: 'MUTE_FLAG',
  0x7C: 'BUZZ_PITCH', 0x7D: 'VM_T (frame t)', 0x7E: 'PROG_LEN', 0x7F: 'VM_SP (stack ptr)',
  0x98: 'VM_PC', 0x99: 'VM_X (0..23)', 0x9A: 'VM_Y (0..15)',
  0x9B: 'VM_PX_L', 0x9C: 'VM_PX_H', 0x9D: 'VM_A', 0x9E: 'VM_B', 0x9F: 'VM_KX',
  0xB6: 'VM_ROW_TOP (Bayer)', 0xB7: 'VM_ROW_BOT (Bayer)', 0xB8: 'VM_BX',
  0xB9: 'VM_XADDR', 0xBA: 'VM_XBNK', 0xBB: 'VM_AUD_TOS',
  0xBC: 'VM_T1LR (piezo)', 0xBD: 'VM_T1LC (duty)', 0xBE: 'CFG_FLAGS', 0xBF: 'MNEM_LEN',
};

const BANK1_SYMBOLS = {
  0x00: 'B1_R0 (vec walk)', 0x01: 'B1_R1 (helper)', 0x02: 'B1_R2 (unused)', 0x03: 'B1_R3 (unused)',
  0x04: 'DOT_ACC_L', 0x05: 'DOT_ACC_H', 0x06: 'DOT_IDX', 0x07: 'DOT_K4',
  0x08: 'DOT_TRITS', 0x09: 'DOT_VAL',
};

export function classifyWramByte(bank, addr) {
  if (bank === 0) {
    if (addr >= 0xC0) {
      return { region: WRAM_REGIONS.state, symbol: `h[2][${addr - 0xC0}]`, signedVec: true };
    }
    if (addr >= 0xA0 && addr <= 0xAF) {
      return { region: WRAM_REGIONS.prog, symbol: `PROG_BUF[${addr - 0xA0}]`, signedVec: false };
    }
    if (addr >= 0xB0 && addr <= 0xB5) {
      return { region: WRAM_REGIONS.vmstk, symbol: `VM_STK[${addr - 0xB0}]`, signedVec: false };
    }
    if (addr >= 0x80 && addr <= 0x97) {
      return { region: WRAM_REGIONS.stack, symbol: `CPU Stack +${addr - 0x7F}`, signedVec: false };
    }
    if (addr >= 0x40 && addr <= 0x47) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_TOK[${addr - 0x40}]`, signedVec: false };
    }
    if (addr >= 0x48 && addr <= 0x4F) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_LOG[${addr - 0x48}]`, signedVec: true };
    }
    const sym = BANK0_SYMBOLS[addr] || (
      addr >= 0x10 && addr <= 0x27 ? 'ROM Table Pointer' :
      addr >= 0x2C && addr <= 0x3F ? 'MinGRU Gate Var' :
      addr >= 0x76 && addr <= 0x7B ? 'Bank-0 Dot Engine' :
      'System / LCD Var'
    );
    return { region: WRAM_REGIONS.ctrl, symbol: sym, signedVec: false };
  }

  // Bank 1
  if (addr >= 0x10 && addr <= 0x4F) {
    return { region: WRAM_REGIONS.state, symbol: `h[0][${addr - 0x10}]`, signedVec: true };
  }
  if (addr >= 0x50 && addr <= 0x8F) {
    return { region: WRAM_REGIONS.state, symbol: `h[1][${addr - 0x50}]`, signedVec: true };
  }
  if (addr >= 0x90 && addr <= 0xCF) {
    return { region: WRAM_REGIONS.act, symbol: `x[${addr - 0x90}]`, signedVec: true };
  }
  if (addr >= 0xD0) {
    return { region: WRAM_REGIONS.ffn, symbol: `tmp[${addr - 0xD0}] (FFN)`, signedVec: true };
  }
  if (addr >= 0x0A && addr <= 0x0F) {
    return { region: WRAM_REGIONS.spare, symbol: 'Free Bank 1 byte', signedVec: false };
  }
  return { region: WRAM_REGIONS.ctrl, symbol: BANK1_SYMBOLS[addr] || 'Dot Register', signedVec: false };
}

function hex2(n) {
  return (n & 0xFF).toString(16).toUpperCase().padStart(2, '0');
}

function hex4(n) {
  return (n & 0xFFFF).toString(16).toUpperCase().padStart(4, '0');
}

function parseHexRgb(hex) {
  const n = parseInt(hex.slice(1), 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}

function mixRgb(a, b, t) {
  const r = Math.round(a[0] + (b[0] - a[0]) * t);
  const g = Math.round(a[1] + (b[1] - a[1]) * t);
  const bl = Math.round(a[2] + (b[2] - a[2]) * t);
  return `rgb(${r},${g},${bl})`;
}

export class WramXrayView {
  constructor(opts) {
    this.canvasB0 = opts.canvasB0;
    this.canvasB1 = opts.canvasB1;
    this.ctxB0 = this.canvasB0.getContext('2d');
    this.ctxB1 = this.canvasB1.getContext('2d');
    this.inspectEl = opts.inspectEl;
    this.progEl = opts.progEl;
    this.progMetaEl = opts.progMetaEl;
    this.vmStripEl = opts.vmStripEl;
    this.topkEl = opts.topkEl;
    this.telemetryEls = opts.telemetryEls;
    this.audio = opts.audio || null;

    this.cellSize = 15;
    this.gap = 1;
    this.gridPx = 16 * (this.cellSize + this.gap) - this.gap;

    for (const c of [this.canvasB0, this.canvasB1]) {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      c.width = this.gridPx * dpr;
      c.height = this.gridPx * dpr;
      c.style.width = `${this.gridPx}px`;
      c.style.height = `${this.gridPx}px`;
      c.getContext('2d').setTransform(dpr, 0, 0, dpr, 0, 0);
    }

    this.meta = new Array(512);
    for (let bank = 0; bank < 2; bank++) {
      for (let addr = 0; addr < 256; addr++) {
        const info = classifyWramByte(bank, addr);
        this.meta[(bank << 8) | addr] = {
          bank,
          addr,
          ...info,
          baseRgb: parseHexRgb(info.region.bg),
          accentRgb: parseHexRgb(info.region.color),
          darkBaseRgb: parseHexRgb(info.region.darkBg),
          darkAccentRgb: parseHexRgb(info.region.darkColor),
        };
      }
    }

    this.hoverCell = null;
    this.pinnedCell = null;
    this.lastEmu = null;
    this._bindInspect(this.canvasB0, 0);
    this._bindInspect(this.canvasB1, 1);
  }

  _cellFromEvent(canvas, bank, e) {
    const step = this.cellSize + this.gap;
    const rect = canvas.getBoundingClientRect();
    const x = ((e.clientX - rect.left) / rect.width) * this.gridPx;
    const y = ((e.clientY - rect.top) / rect.height) * this.gridPx;
    const col = Math.max(0, Math.min(15, Math.floor(x / step)));
    const row = Math.max(0, Math.min(15, Math.floor(y / step)));
    return { bank, addr: (row << 4) | col };
  }

  _bindInspect(canvas, bank) {
    canvas.addEventListener('mousemove', (e) => {
      this.hoverCell = this._cellFromEvent(canvas, bank, e);
      if (this.lastEmu) this._updateInspectBar(this.lastEmu);
    });
    canvas.addEventListener('mouseleave', () => {
      this.hoverCell = null;
      if (this.lastEmu) this._updateInspectBar(this.lastEmu);
    });
    canvas.addEventListener('pointerdown', (e) => {
      const cell = this._cellFromEvent(canvas, bank, e);
      if (
        this.pinnedCell &&
        this.pinnedCell.bank === cell.bank &&
        this.pinnedCell.addr === cell.addr
      ) {
        this.pinnedCell = null;
      } else {
        this.pinnedCell = cell;
      }
      if (this.lastEmu) this._updateInspectBar(this.lastEmu);
    });
  }

  render(emu) {
    this.lastEmu = emu;
    const app = emu.readAppState();
    this._renderBank(this.ctxB0, emu, 0, app);
    this._renderBank(this.ctxB1, emu, 1, app);
    this._updateInspectBar(emu);
    this._renderProgAndVm(emu, app);
    this._renderTopK(emu, app);
    this._renderTelemetry(emu, app);
  }

  refreshTheme() {
    if (!this.lastEmu) return;
    const app = this.lastEmu.readAppState();
    this._renderBank(this.ctxB0, this.lastEmu, 0, app);
    this._renderBank(this.ctxB1, this.lastEmu, 1, app);
    this._updateInspectBar(this.lastEmu);
  }

  _renderBank(ctx, emu, bank, app) {
    const step = this.cellSize + this.gap;
    const cs = this.cellSize;
    const ram = emu.ram;
    const act = emu.ramActivity;
    const touched = emu.ramTouched;
    const sp = emu.sfr[0x06];
    const bankOff = bank << 8;
    const focusCell = this.hoverCell || this.pinnedCell;
    const activeProgLen = app.romStatus === 1 ? app.genStep : app.progLen;
    const isDark = document.documentElement.dataset.theme === 'dark';

    ctx.fillStyle = isDark ? '#0D121C' : '#E6E2D8';
    ctx.fillRect(0, 0, this.gridPx, this.gridPx);

    const flashRgb = [255, 250, 224];
    const focusStroke = isDark ? '#EEF2F8' : '#181A1D';
    const progStroke = isDark ? '#4ADE80' : '#15803D';
    const progSoftStroke = isDark ? 'rgba(74, 222, 128, 0.5)' : 'rgba(21, 128, 61, 0.45)';
    const vmstkStroke = isDark ? '#F472B6' : '#BE185D';
    const stackStroke = isDark ? '#C084FC' : '#7C3AED';

    for (let addr = 0; addr < 256; addr++) {
      const idx = bankOff | addr;
      const m = this.meta[idx];
      const baseRgb = isDark ? m.darkBaseRgb : m.baseRgb;
      const accentRgb = isDark ? m.darkAccentRgb : m.accentRgb;
      const val = ram[idx];
      const heat = act[idx] / 255;
      const row = addr >> 4;
      const col = addr & 15;
      const x = col * step;
      const y = row * step;

      let fill;
      if (m.signedVec) {
        const mag = Math.min(1, Math.abs(toSigned8(val)) / 108);
        const t = Math.min(1, 0.14 + mag * 0.8);
        fill = mixRgb(baseRgb, accentRgb, t);
      } else if (m.region.id === 'prog') {
        const slot = addr - 0xA0;
        const filled = slot < activeProgLen;
        fill = mixRgb(baseRgb, accentRgb, filled ? 0.65 : 0.08);
      } else if (m.region.id === 'vmstk') {
        const slot = addr - 0xB0;
        const live = app.romStatus === 2 && slot < Math.max(1, app.vmSp);
        const used = touched[idx] !== 0;
        fill = mixRgb(baseRgb, accentRgb, live ? 0.74 : (used ? 0.32 : 0.08));
      } else if (m.region.id === 'spare') {
        fill = isDark ? m.region.darkBg : m.region.bg;
      } else {
        const isUsed = touched[idx] !== 0;
        const t = isUsed ? (val !== 0 ? 0.38 : 0.18) : 0.05;
        fill = mixRgb(baseRgb, accentRgb, t);
      }

      if (heat > 0.18) {
        const ht = Math.min(0.65, heat * 0.55);
        fill = mixRgb(accentRgb, flashRgb, ht);
      }

      ctx.fillStyle = fill;
      ctx.fillRect(x, y, cs, cs);

      // Highlight PROG_BUF write head during generation or VM_PC during execution
      if (bank === 0 && m.region.id === 'prog') {
        const slot = addr - 0xA0;
        if (app.romStatus === 1 && slot === Math.max(0, app.genStep - 1) && app.genStep > 0) {
          ctx.strokeStyle = progStroke;
          ctx.lineWidth = 1.75;
          ctx.strokeRect(x + 0.75, y + 0.75, cs - 1.5, cs - 1.5);
        } else if (app.romStatus === 2 && slot < activeProgLen) {
          ctx.strokeStyle = progSoftStroke;
          ctx.lineWidth = 1;
          ctx.strokeRect(x + 0.5, y + 0.5, cs - 1, cs - 1);
        }
      }

      // Highlight VM_STK active top-of-stack during live execution
      if (bank === 0 && m.region.id === 'vmstk' && app.romStatus === 2) {
        const slot = addr - 0xB0;
        if (slot === 0) {
          ctx.strokeStyle = vmstkStroke;
          ctx.lineWidth = 1.5;
          ctx.strokeRect(x + 0.75, y + 0.75, cs - 1.5, cs - 1.5);
        }
      }

      // Highlight Hardware Stack Pointer (SP) in Bank 0
      if (bank === 0 && addr === sp && sp >= 0x80) {
        ctx.strokeStyle = stackStroke;
        ctx.lineWidth = 1.5;
        ctx.strokeRect(x + 0.75, y + 0.75, cs - 1.5, cs - 1.5);
      }

      // Highlight hovered or tapped cell
      if (focusCell && focusCell.bank === bank && focusCell.addr === addr) {
        ctx.strokeStyle = focusStroke;
        ctx.lineWidth = 1.75;
        ctx.strokeRect(x + 0.75, y + 0.75, cs - 1.5, cs - 1.5);
      }
    }
  }

  _updateInspectBar(emu) {
    if (!this.inspectEl) return;
    const activeCell = this.hoverCell || this.pinnedCell;
    if (!activeCell) {
      const rr = emu.ramUsageReport();
      this.inspectEl.innerHTML =
        `<span class="xray-hint">Hover or tap any byte to inspect its address &amp; value</span>` +
        `<span class="xray-pill">B0: ${rr.bank0Touched}/256 B &middot; B1: ${rr.bank1Touched}/256 B</span>`;
      return;
    }
    const { bank, addr } = activeCell;
    const idx = (bank << 8) | addr;
    const m = this.meta[idx];
    const u8 = emu.ram[idx];
    const s8 = toSigned8(u8);
    const rw = emu.ramTouched[idx];
    const rwStr = rw === 3 ? 'R/W' : rw === 2 ? 'W' : rw === 1 ? 'R' : 'unused';
    let extra = `0x${hex2(u8)} (${s8 >= 0 ? '+' : ''}${s8}) · ${rwStr}`;
    if (bank === 0 && addr >= 0xA0 && addr <= 0xAF && u8 < emu.mnems.length) {
      extra = `0x${hex2(u8)} (${emu.mnems[u8]}) · ${rwStr}`;
    }
    const isDark = document.documentElement.dataset.theme === 'dark';
    const symColor = isDark ? m.region.darkColor : m.region.color;
    this.inspectEl.innerHTML =
      `<span class="xray-addr">Bank ${bank} $${hex2(addr)}</span>` +
      `<span class="xray-sym" style="color:${symColor}">${m.symbol}</span>` +
      `<span class="xray-val">${extra}</span>`;
  }

  _renderProgAndVm(emu, app) {
    if (this.progEl) {
      const prog = emu.readProgram();
      if (this.progMetaEl) {
        if (app.romStatus === 0 && prog.len === 0) {
          this.progMetaEl.textContent = '$A0–$AF · waiting for A';
        } else if (app.romStatus === 1) {
          this.progMetaEl.textContent = `$A0–$AF · writing ${prog.len}/${prog.maxLen} B`;
        } else {
          this.progMetaEl.textContent = `$A0–$AF · ${prog.len} bytes live`;
        }
      }

      if (prog.len === 0) {
        this.progEl.innerHTML =
          `<div class="prog-empty">Press <strong>A</strong> on the VMU to watch the neural net write opcodes into Bank 0 <code>$A0..$AF</code>.</div>`;
      } else {
        let html = '';
        for (let i = 0; i < 16; i++) {
          if (i < prog.len) {
            const item = prog.ops[i];
            const isWriting = app.romStatus === 1 && i === prog.len - 1;
            const isHalt = item.op === 27;
            html += `
              <span class="prog-chip${isWriting ? ' is-writing' : ''}${isHalt ? ' is-halt' : ''}" title="$${hex2(0xA0 + i)} = 0x${hex2(item.op)} (${item.mnem})">
                <em class="prog-addr">${hex2(0xA0 + i)}</em>
                <strong>${item.mnem}</strong>
              </span>`;
          } else {
            html += `<span class="prog-chip is-empty" title="$${hex2(0xA0 + i)} empty"><em class="prog-addr">${hex2(0xA0 + i)}</em><strong>··</strong></span>`;
          }
        }
        this.progEl.innerHTML = html;
      }
    }

    if (this.vmStripEl) {
      const stk = emu.readVmStack();
      const freq = this.audio ? Math.round(this.audio.t1lrToFreq(app.vmT1lr || 0x80)) : 781;
      const pitchPct = app.romStatus === 2 ? Math.round(((app.vmT1lr - 0x50) / 0x7F) * 100) : 0;
      const clampedPct = Math.max(0, Math.min(100, pitchPct));
      const stkHtml = stk.slots.map((val, i) => {
        const active = app.romStatus === 2 && i < Math.max(1, stk.sp);
        return `<span class="vmstk-slot${active ? ' is-live' : ''}" title="VM_STK[${i}] ($${hex2(0xB0 + i)})">${val}</span>`;
      }).join('');

      const audioState = app.romStatus === 2
        ? (app.muteFlag ? 'Muted' : `${freq} Hz`)
        : (app.romStatus === 1 ? 'Clicks' : 'Idle');

      this.vmStripEl.innerHTML = `
        <div class="vm-subcard">
          <div class="vm-subhead"><span>VM_STK ($B0–$B5)</span><span>sp=${stk.sp} · t=${app.vmT}</span></div>
          <div class="vmstk-row">${stkHtml}</div>
        </div>
        <div class="vm-subcard">
          <div class="vm-subhead"><span>Piezo Bytebeat (T1LR)</span><strong>${audioState}</strong></div>
          <div class="piezo-meter">
            <div class="piezo-fill" style="width:${app.romStatus === 2 && !app.muteFlag ? clampedPct : 0}%"></div>
          </div>
          <div class="piezo-meta">
            <span>tos=${app.vmAudTos}</span>
            <span>T1LR=$${hex2(app.vmT1lr)}</span>
            <span>T1LC=$${hex2(app.vmT1lc)}</span>
          </div>
        </div>
      `;
    }
  }

  _renderTopK(emu, app) {
    if (!this.topkEl) return;
    if (app.romStatus === 0 && app.genStep === 0 && app.progLen === 0) {
      this.topkEl.innerHTML =
        `<div class="topk-empty">Press <strong>A</strong> (or tap any preset below) to watch the MinGRU score and sample opcodes live.</div>`;
      return;
    }

    const topk = emu.readTopK();
    let html = '';
    for (let i = 0; i < topk.entries.length; i++) {
      const e = topk.entries[i];
      const pct = (e.prob * 100).toFixed(1);
      const barW = Math.max(1.5, Math.min(100, e.prob * 100));
      html += `
        <div class="topk-row${e.selected ? ' is-selected' : ''}">
          <span class="topk-rank">${String(i + 1).padStart(2, '0')}</span>
          <span class="topk-tok" title="Opcode #${e.tok}">${e.label}</span>
          <div class="topk-bar-wrap">
            <div class="topk-bar" style="width:${barW.toFixed(1)}%"></div>
          </div>
          <span class="topk-logit">${e.logit >= 0 ? '+' : ''}${e.logit}</span>
          <span class="topk-pct">${pct}%</span>
        </div>`;
    }
    this.topkEl.innerHTML = html;
  }

  _renderTelemetry(emu, app) {
    const t = this.telemetryEls;
    if (!t) return;
    const rr = emu.ramUsageReport();

    if (t.cycles) t.cycles.textContent = emu.cycles.toLocaleString();
    if (t.mul) t.mul.textContent = emu.mulCount.toLocaleString();
    if (t.ldc) t.ldc.textContent = emu.ldcCount.toLocaleString();
    if (t.wram) t.wram.textContent = `${rr.totalTouched} / 512 B`;
    if (t.pc) t.pc.textContent = `$${hex4(app.pc)}`;
    if (t.stage) {
      if (app.romStatus === 1) {
        t.stage.textContent = `LLM L${app.curLayer + 1} · Op ${app.genStep}`;
      } else if (app.romStatus === 2) {
        t.stage.textContent = `VM Frame t=${app.vmT}`;
      } else if (app.romStatus === 3) {
        t.stage.textContent = `Disasm (${app.progLen} B)`;
      } else {
        t.stage.textContent = 'Boot Splash';
      }
    }
  }
}
