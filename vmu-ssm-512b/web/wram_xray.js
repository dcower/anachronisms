/**
 * Live 512-Byte WRAM X-Ray Inspector & Top-12 Logit Monitor.
 *
 * Maps every single byte of Sanyo LC8670 WRAM (Bank 0: $00..$FF, Bank 1: $00..$FF)
 * directly against `vmu-ssm-512b/rom/WRAM_MAP.md` and renders:
 *   1. Two crisp 16×16 live memory heatmaps (Bank 0 & Bank 1) with activation
 *      intensity + real-time write flashes + hover byte inspection.
 *   2. Live Top-12 candidate probability bar read directly out of Bank 0 WRAM
 *      (`TOP_TOK0` $40..$4B, `TOP_TOK_H0` $A8..$B3, `TOP_LOG0` $4C..$57).
 *   3. Hardware telemetry (Cycles, MUL, LDC, WRAM touched, Stack SP, VTRBF=0).
 */

import { toSigned8 } from './lc8670.js';

export const WRAM_REGIONS = {
  state:  { id: 'state',  label: 'SSM State h[0..2]', size: '192 B', color: '#E85D22', bg: '#FCE6DC' },
  act:    { id: 'act',    label: 'Activation x[64]',  size: '64 B',  color: '#2B6CB0', bg: '#DCEAF8' },
  ffn:    { id: 'ffn',    label: 'Dual-Tile FFN tmp', size: '48 B',  color: '#0D9488', bg: '#D6F3EF' },
  topk:   { id: 'topk',   label: 'Top-12 Table',      size: '36 B',  color: '#B45309', bg: '#FBECC8' },
  stack:  { id: 'stack',  label: 'Hardware Stack',    size: '32 B',  color: '#7C3AED', bg: '#ECE4FC' },
  ctrl:   { id: 'ctrl',   label: 'Control / UI / Dot',size: '122 B', color: '#475569', bg: '#E5E7EB' },
  spare:  { id: 'spare',  label: 'Unused Headroom',   size: '18 B',  color: '#94A3B8', bg: '#F3F2EE' },
};

const BANK0_SYMBOLS = {
  0x00: 'B0_R0 (RAM ptr)', 0x01: 'B0_R1 (RAM ptr)', 0x02: 'B0_R2 (SFR/XRAM ptr)', 0x03: 'B0_R3 (SFR ptr)',
  0x04: 'CFG_L (layers=3)', 0x05: 'CFG_D (dim=64)', 0x06: 'CFG_D4 (D/4=16)', 0x07: 'CFG_DFF (48)',
  0x08: 'CFG_DFF4 (12)', 0x09: 'CFG_V_L (vocab lo)', 0x0A: 'CFG_TOK_B (8B)', 0x0B: 'CFG_TOPK (12)',
  0x0C: 'B1_H0 ($10)', 0x0D: 'B1_H1 ($50)', 0x0E: 'B1_X ($90)', 0x0F: 'B1_TMP ($D0)',
  0x2E: 'CUR_LAYER (0..2)', 0x2F: 'CUR_H_BASE',
  0x30: 'ROW_IDX', 0x31: 'ROW_MAX', 0x32: 'PRE_Z', 0x33: 'PRE_H',
  0x34: 'GATE_Z', 0x35: 'GATE_HT', 0x36: 'GATE_H',
  0x58: 'TOP_SUM', 0x59: 'TOP_THRESH', 0x5A: 'CAND_TOK', 0x5B: 'CAND_LOG',
  0x5C: 'RNG_L (LFSR)', 0x5D: 'RNG_H (LFSR)', 0x5E: 'SEED_L', 0x5F: 'SEED_H',
  0x60: 'TEMP_MUL', 0x61: 'SUB_IDX', 0x62: 'CUR_TOK (lo)', 0x63: 'GEN_STEP',
  0x64: 'CHAR_COUNT', 0x65: 'CUR_COL', 0x66: 'CUR_ROW', 0x67: 'PREV_P3',
  0x68: 'ROM_STATUS', 0x69: 'BUZZ_PITCH', 0x74: 'KARMA_VAL', 0x7E: 'UPV_FLASH', 0x7F: 'CFG_VER',
  0xA0: 'CFG_V_H (vocab hi)', 0xA1: 'CFG_NFFN (2 tiles)', 0xA2: 'CFG_FLAGS ($03)', 0xA3: 'FFN_IDX (0..1)',
  0xA4: 'CUR_TOK_H', 0xA5: 'CAND_TOK_H', 0xA6: 'ROW_IDX_H', 0xA7: 'CFG_D2 (D/2=32)',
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
    if (addr >= 0xB4 && addr <= 0xBF) {
      return { region: WRAM_REGIONS.spare, symbol: 'Spare Bank 0 headroom', signedVec: false };
    }
    if (addr >= 0xA8 && addr <= 0xB3) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_TOK_H[${addr - 0xA8}]`, signedVec: false };
    }
    if (addr >= 0x80 && addr <= 0x9F) {
      return { region: WRAM_REGIONS.stack, symbol: `CPU Stack +${addr - 0x7F}`, signedVec: false };
    }
    if (addr >= 0x40 && addr <= 0x4B) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_TOK_L[${addr - 0x40}]`, signedVec: false };
    }
    if (addr >= 0x4C && addr <= 0x57) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_LOG[${addr - 0x4C}]`, signedVec: true };
    }
    const sym = BANK0_SYMBOLS[addr] || (
      addr >= 0x10 && addr <= 0x27 ? 'ROM Matrix Pointer' :
      addr >= 0x28 && addr <= 0x3F ? 'MinGRU / Matvec Engine' :
      addr >= 0x76 && addr <= 0x7B ? 'Bank-0 Dot Engine (h[2])' :
      'System / LCD / UI Var'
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
    return { region: WRAM_REGIONS.ffn, symbol: `tmp[${addr - 0xD0}] (ReLU FFN)`, signedVec: true };
  }
  if (addr >= 0x0A && addr <= 0x0F) {
    return { region: WRAM_REGIONS.spare, symbol: 'Reserved Bank 1 scratch', signedVec: false };
  }
  return { region: WRAM_REGIONS.ctrl, symbol: BANK1_SYMBOLS[addr] || 'Hot Dot Reg', signedVec: false };
}

function hex2(n) {
  return n.toString(16).toUpperCase().padStart(2, '0');
}

function hex4(n) {
  return n.toString(16).toUpperCase().padStart(4, '0');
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
    this.topkEl = opts.topkEl;
    this.telemetryEls = opts.telemetryEls;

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

    // Precompute metadata and RGB tuples for all 512 bytes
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
        };
      }
    }

    this.hoverCell = null; // { bank, addr }
    this.lastEmu = null;
    this._bindHover(this.canvasB0, 0);
    this._bindHover(this.canvasB1, 1);
  }

  _bindHover(canvas, bank) {
    const step = this.cellSize + this.gap;
    canvas.addEventListener('mousemove', (e) => {
      const rect = canvas.getBoundingClientRect();
      const x = ((e.clientX - rect.left) / rect.width) * this.gridPx;
      const y = ((e.clientY - rect.top) / rect.height) * this.gridPx;
      const col = Math.max(0, Math.min(15, Math.floor(x / step)));
      const row = Math.max(0, Math.min(15, Math.floor(y / step)));
      this.hoverCell = { bank, addr: (row << 4) | col };
      if (this.lastEmu) this._updateInspectBar(this.lastEmu);
    });
    canvas.addEventListener('mouseleave', () => {
      this.hoverCell = null;
      if (this.lastEmu) this._updateInspectBar(this.lastEmu);
    });
  }

  render(emu) {
    this.lastEmu = emu;
    this._renderBank(this.ctxB0, emu, 0);
    this._renderBank(this.ctxB1, emu, 1);
    this._updateInspectBar(emu);
    this._renderTopK(emu);
    this._renderTelemetry(emu);
  }

  _renderBank(ctx, emu, bank) {
    const step = this.cellSize + this.gap;
    const cs = this.cellSize;
    const ram = emu.ram;
    const act = emu.ramActivity;
    const touched = emu.ramTouched;
    const sp = emu.sfr[0x06];
    const bankOff = bank << 8;

    ctx.fillStyle = '#E6E2D8';
    ctx.fillRect(0, 0, this.gridPx, this.gridPx);

    const flashRgb = [255, 250, 224];
    const inkDark = '#181A1D';

    for (let addr = 0; addr < 256; addr++) {
      const idx = bankOff | addr;
      const m = this.meta[idx];
      const val = ram[idx];
      const heat = act[idx] / 255;
      const row = addr >> 4;
      const col = addr & 15;
      const x = col * step;
      const y = row * step;

      let fill;
      if (m.signedVec) {
        const mag = Math.min(1, Math.abs(toSigned8(val)) / 108);
        // Stronger saturation as neural state activates
        const t = Math.min(1, 0.12 + mag * 0.78);
        fill = mixRgb(m.baseRgb, m.accentRgb, t);
      } else if (m.region.id === 'spare') {
        fill = m.region.bg;
      } else {
        const isUsed = touched[idx] !== 0;
        const t = isUsed ? (val !== 0 ? 0.34 : 0.16) : 0.04;
        fill = mixRgb(m.baseRgb, m.accentRgb, t);
      }

      if (heat > 0.18) {
        const ht = Math.min(0.65, heat * 0.55);
        const curRgb = m.signedVec
          ? [
              Math.round(m.baseRgb[0] + (m.accentRgb[0] - m.baseRgb[0]) * Math.min(1, 0.12 + (Math.abs(toSigned8(val)) / 108) * 0.78)),
              Math.round(m.baseRgb[1] + (m.accentRgb[1] - m.baseRgb[1]) * Math.min(1, 0.12 + (Math.abs(toSigned8(val)) / 108) * 0.78)),
              Math.round(m.baseRgb[2] + (m.accentRgb[2] - m.baseRgb[2]) * Math.min(1, 0.12 + (Math.abs(toSigned8(val)) / 108) * 0.78)),
            ]
          : m.accentRgb;
        fill = mixRgb(curRgb, flashRgb, ht);
      }

      ctx.fillStyle = fill;
      ctx.fillRect(x, y, cs, cs);

      // Highlight live Hardware Stack Pointer (SP) in Bank 0
      if (bank === 0 && addr === sp && sp >= 0x80) {
        ctx.strokeStyle = '#7C3AED';
        ctx.lineWidth = 1.5;
        ctx.strokeRect(x + 0.75, y + 0.75, cs - 1.5, cs - 1.5);
      }

      // Highlight hovered cell
      if (this.hoverCell && this.hoverCell.bank === bank && this.hoverCell.addr === addr) {
        ctx.strokeStyle = inkDark;
        ctx.lineWidth = 1.75;
        ctx.strokeRect(x + 0.75, y + 0.75, cs - 1.5, cs - 1.5);
      }
    }
  }

  _updateInspectBar(emu) {
    if (!this.inspectEl) return;
    if (!this.hoverCell) {
      const rr = emu.ramUsageReport();
      this.inspectEl.innerHTML =
        `<span class="xray-hint">Hover any cell to inspect exact byte address, symbol &amp; int8 value</span>` +
        `<span class="xray-pill">B0: ${rr.bank0Touched}/256 B &middot; B1: ${rr.bank1Touched}/256 B &middot; SP max: ${rr.stackDepthBytes} B</span>`;
      return;
    }
    const { bank, addr } = this.hoverCell;
    const idx = (bank << 8) | addr;
    const m = this.meta[idx];
    const u8 = emu.ram[idx];
    const s8 = toSigned8(u8);
    const rw = emu.ramTouched[idx];
    const rwStr = rw === 3 ? 'R/W' : rw === 2 ? 'W' : rw === 1 ? 'R' : 'untouched';
    this.inspectEl.innerHTML =
      `<span class="xray-addr">Bank ${bank} $${hex2(addr)}</span>` +
      `<span class="xray-sym" style="color:${m.region.color}">${m.symbol}</span>` +
      `<span class="xray-val">0x${hex2(u8)} (${s8 >= 0 ? '+' : ''}${s8}) &middot; ${rwStr}</span>`;
  }

  _renderTopK(emu) {
    if (!this.topkEl) return;
    const app = emu.readAppState();
    const topk = emu.readTopK();
    if (app.romStatus === 0 && app.genStep === 0) {
      this.topkEl.innerHTML = `<div class="topk-empty">Press <strong>A</strong> or pick a Sample Seed below to watch the live Top-12 INT4 <code>lm_head</code> probabilities stream straight out of Bank 0 WRAM (<code>$40..$57</code>).</div>`;
      return;
    }

    let html = '';
    for (let i = 0; i < topk.entries.length; i++) {
      const e = topk.entries[i];
      const pct = (e.prob * 100).toFixed(1);
      const barW = Math.max(1.5, Math.min(100, e.prob * 100));
      const safeLabel = e.label
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;');
      html += `
        <div class="topk-row${e.selected ? ' is-selected' : ''}">
          <span class="topk-rank">${String(i + 1).padStart(2, '0')}</span>
          <span class="topk-tok" title="Token #${e.tok}">${safeLabel}</span>
          <div class="topk-bar-wrap">
            <div class="topk-bar" style="width:${barW.toFixed(1)}%"></div>
          </div>
          <span class="topk-logit">${e.logit >= 0 ? '+' : ''}${e.logit}</span>
          <span class="topk-pct">${pct}%</span>
        </div>`;
    }
    this.topkEl.innerHTML = html;
  }

  _renderTelemetry(emu) {
    const t = this.telemetryEls;
    if (!t) return;
    const app = emu.readAppState();
    const rr = emu.ramUsageReport();

    if (t.cycles) t.cycles.textContent = emu.cycles.toLocaleString();
    if (t.mul) t.mul.textContent = emu.mulCount.toLocaleString();
    if (t.ldc) t.ldc.textContent = emu.ldcCount.toLocaleString();
    if (t.wram) t.wram.textContent = `${rr.totalTouched} / 512 B`;
    if (t.sp) t.sp.textContent = `$${hex2(app.sp)} (max ${rr.stackDepthBytes} B)`;
    if (t.pc) t.pc.textContent = `$${hex4(app.pc)}`;
    if (t.layer) {
      t.layer.textContent = app.romStatus === 1
        ? `L${app.curLayer} · FFN ${app.ffnIdx + 1}/2`
        : (app.romStatus === 0 ? 'Splash' : `Idle (${app.genStep} tok)`);
    }
    if (t.vtrbf) t.vtrbf.textContent = rr.vtrbfUsed ? 'USED!' : '0 B ✓';
  }
}
