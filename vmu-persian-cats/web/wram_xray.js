/**
 * Live 512-Byte RAM X-Ray Inspector & Top-12 Visual Tile Candidate Monitor.
 *
 * Renders two 16×16 live heatmaps for LC8670 WRAM Bank 0 and Bank 1,
 * lets you hover or tap any byte to inspect its symbol and value,
 * and shows the live Top-12 candidate 8×8 tiles read directly from Bank 0.
 */

import { toSigned8 } from './lc8670.js';

export const WRAM_REGIONS = {
  state:  { id: 'state',  label: 'Hidden state h[0..2]', size: '192 B', color: '#E85D22', bg: '#FCE6DC', darkColor: '#FF6A2B', darkBg: '#2A1814' },
  act:    { id: 'act',    label: 'Activation x[64]',     size: '64 B',  color: '#2B6CB0', bg: '#DCEAF8', darkColor: '#3B82F6', darkBg: '#132036' },
  ffn:    { id: 'ffn',    label: 'FFN scratch tmp',      size: '48 B',  color: '#0D9488', bg: '#D6F3EF', darkColor: '#14B8A6', darkBg: '#112829' },
  topk:   { id: 'topk',   label: 'Top-12 tile table',    size: '24 B',  color: '#B45309', bg: '#FBECC8', darkColor: '#F59E0B', darkBg: '#292112' },
  stack:  { id: 'stack',  label: 'Hardware stack',       size: '32 B',  color: '#7C3AED', bg: '#ECE4FC', darkColor: '#A855F7', darkBg: '#1F1733' },
  ctrl:   { id: 'ctrl',   label: 'Control / UI / Dot',   size: '129 B', color: '#475569', bg: '#E5E7EB', darkColor: '#64748B', darkBg: '#1A212E' },
  spare:  { id: 'spare',  label: 'Free headroom',        size: '23 B',  color: '#94A3B8', bg: '#F3F2EE', darkColor: '#475569', darkBg: '#151B26' },
};

const BANK0_SYMBOLS = {
  0x00: 'B0_R0 (RAM ptr)', 0x01: 'B0_R1 (RAM ptr)', 0x02: 'B0_R2 (XRAM ptr)', 0x03: 'B0_R3 (SFR ptr)',
  0x04: 'CFG_L (layers=3)', 0x05: 'CFG_D (dim=64)', 0x06: 'CFG_D4 (D/4=16)', 0x07: 'CFG_DFF (48)',
  0x08: 'CFG_DFF4 (12)', 0x09: 'CFG_V_L (vocab lo)', 0x0A: 'CFG_NPOS (24 tiles)', 0x0B: 'CFG_TOPK (12)',
  0x0C: 'B1_H0 ($10)', 0x0D: 'B1_H1 ($50)', 0x0E: 'B1_X ($90)', 0x0F: 'B1_TMP ($D0)',
  0x2E: 'CUR_LAYER (0..2)', 0x2F: 'CUR_H_BASE',
  0x30: 'ROW_IDX', 0x31: 'ROW_MAX', 0x32: 'PRE_Z', 0x33: 'PRE_H',
  0x34: 'GATE_Z', 0x35: 'GATE_HT', 0x36: 'GATE_H',
  0x58: 'TOP_SUM', 0x59: 'TOP_THRESH', 0x5A: 'CAND_TOK', 0x5B: 'CAND_LOG',
  0x5C: 'RNG_L (LFSR)', 0x5D: 'RNG_H (LFSR)', 0x5E: 'SEED_L', 0x5F: 'SEED_H',
  0x60: 'TEMP_MUL', 0x61: 'COAT_IDX', 0x62: 'CUR_TOK (lo)', 0x63: 'TILE_POS (0..23)',
  0x64: 'TILE_ROW (0..3)', 0x65: 'TILE_COL (0..5)', 0x66: 'CUR_ROW', 0x67: 'PREV_P3',
  0x68: 'ROM_STATUS', 0x69: 'BUZZ_PITCH', 0x74: 'HUD_ON', 0x75: 'HDR_INV',
  0x7C: 'K_IDX', 0x7D: 'K_MAXM1 (11)', 0x7E: 'CFG_MT_L (256)', 0x7F: 'CFG_MT_H',
  0xA0: 'CFG_V_H', 0xA1: 'CFG_NFFN (3 tiles)', 0xA2: 'CFG_FLAGS', 0xA3: 'FFN_IDX (0..2)',
  0xA4: 'CUR_TOK_H', 0xA5: 'ROW_IDX_H', 0xA6: 'PTR_POS_L', 0xA7: 'PTR_POS_H',
  0xA8: 'CFG_D2 (D/2=32)',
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
    if (addr >= 0xAF && addr <= 0xBF) {
      return { region: WRAM_REGIONS.spare, symbol: 'Free Bank 0 headroom', signedVec: false };
    }
    if (addr >= 0xA9 && addr <= 0xAE) {
      return { region: WRAM_REGIONS.ctrl, symbol: `TILE_BUF0[${addr - 0xA9}] (HUD restore)`, signedVec: false };
    }
    if (addr >= 0x80 && addr <= 0x9F) {
      return { region: WRAM_REGIONS.stack, symbol: `CPU Stack +${addr - 0x7F}`, signedVec: false };
    }
    if (addr >= 0x40 && addr <= 0x4B) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_TOK[${addr - 0x40}] (u8 tile)`, signedVec: false };
    }
    if (addr >= 0x4C && addr <= 0x57) {
      return { region: WRAM_REGIONS.topk, symbol: `TOP_LOG[${addr - 0x4C}]`, signedVec: true };
    }
    const sym = BANK0_SYMBOLS[addr] || (
      addr >= 0x10 && addr <= 0x27 ? 'ROM Section Pointer' :
      addr >= 0x28 && addr <= 0x3F ? 'MinGRU / Matvec Engine' :
      addr >= 0x76 && addr <= 0x7B ? 'Bank-0 Dot Engine (h[2])' :
      'System / Blitter / UI Var'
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
    return { region: WRAM_REGIONS.spare, symbol: 'Free Bank 1 headroom', signedVec: false };
  }
  return { region: WRAM_REGIONS.ctrl, symbol: BANK1_SYMBOLS[addr] || 'Dot Register', signedVec: false };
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

/**
 * Render an 8×8 1-bit codebook tile as a crisp inline SVG data URI on VMU olive LCD.
 */
export function renderTileSvg(tileBytes, size = 18) {
  let rects = '';
  if (tileBytes) {
    for (let r = 0; r < 8; r++) {
      const b = tileBytes[r];
      if (!b) continue;
      for (let c = 0; c < 8; c++) {
        if (b & (0x80 >> c)) {
          rects += `<rect x="${c}" y="${r}" width="1" height="1"/>`;
        }
      }
    }
  }
  return `<svg class="tile-thumb-svg" viewBox="0 0 8 8" width="${size}" height="${size}" shape-rendering="crispEdges" aria-hidden="true"><rect width="8" height="8" fill="#9EB393"/><g fill="#18261C">${rects}</g></svg>`;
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
    this.lastTopKKey = '';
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
    this._renderBank(this.ctxB0, emu, 0);
    this._renderBank(this.ctxB1, emu, 1);
    this._updateInspectBar(emu);
    this._renderTopK(emu);
    this._renderTelemetry(emu);
  }

  refreshTheme() {
    if (!this.lastEmu) return;
    this._renderBank(this.ctxB0, this.lastEmu, 0);
    this._renderBank(this.ctxB1, this.lastEmu, 1);
    this._updateInspectBar(this.lastEmu);
  }

  _renderBank(ctx, emu, bank) {
    const step = this.cellSize + this.gap;
    const cs = this.cellSize;
    const ram = emu.ram;
    const act = emu.ramActivity;
    const touched = emu.ramTouched;
    const sp = emu.sfr[0x06];
    const bankOff = bank << 8;
    const focusCell = this.hoverCell || this.pinnedCell;
    const isDark = document.documentElement.dataset.theme === 'dark';

    ctx.fillStyle = isDark ? '#0D121C' : '#E6E2D8';
    ctx.fillRect(0, 0, this.gridPx, this.gridPx);

    const flashRgb = [255, 250, 224];
    const focusStroke = isDark ? '#EEF2F8' : '#181A1D';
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
      } else if (m.region.id === 'spare') {
        fill = isDark ? m.region.darkBg : m.region.bg;
      } else {
        const isUsed = touched[idx] !== 0;
        const t = isUsed ? (val !== 0 ? 0.38 : 0.18) : 0.05;
        fill = mixRgb(baseRgb, accentRgb, t);
      }

      if (heat > 0.18) {
        const ht = Math.min(0.65, heat * 0.55);
        const curRgb = m.signedVec
          ? [
              Math.round(baseRgb[0] + (accentRgb[0] - baseRgb[0]) * Math.min(1, 0.14 + (Math.abs(toSigned8(val)) / 108) * 0.8)),
              Math.round(baseRgb[1] + (accentRgb[1] - baseRgb[1]) * Math.min(1, 0.14 + (Math.abs(toSigned8(val)) / 108) * 0.8)),
              Math.round(baseRgb[2] + (accentRgb[2] - baseRgb[2]) * Math.min(1, 0.14 + (Math.abs(toSigned8(val)) / 108) * 0.8)),
            ]
          : accentRgb;
        fill = mixRgb(curRgb, flashRgb, ht);
      }

      ctx.fillStyle = fill;
      ctx.fillRect(x, y, cs, cs);

      // Highlight live Hardware Stack Pointer (SP) in Bank 0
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
        `<span class="xray-hint">Hover or tap any byte to inspect its address and value</span>` +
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
    const isDark = document.documentElement.dataset.theme === 'dark';
    const symColor = isDark ? m.region.darkColor : m.region.color;
    this.inspectEl.innerHTML =
      `<span class="xray-addr">Bank ${bank} $${hex2(addr)}</span>` +
      `<span class="xray-sym" style="color:${symColor}">${m.symbol}</span>` +
      `<span class="xray-val">0x${hex2(u8)} (${s8 >= 0 ? '+' : ''}${s8}) &middot; ${rwStr}</span>`;
  }

  _renderTopK(emu) {
    if (!this.topkEl) return;
    const app = emu.readAppState();
    if (app.romStatus === 0 && app.tilePos === 0) {
      if (this.lastTopKKey !== 'empty') {
        this.lastTopKKey = 'empty';
        this.topkEl.innerHTML = `<div class="topk-empty">Press <strong>A</strong> on the VMU (or tap a cat portrait below) to watch the model pick its next 8&times;8 tile live.</div>`;
      }
      return;
    }

    const topk = emu.readTopK();
    const key = `${app.curTok}:${app.tempMul}:${topk.entries.map((e) => `${e.tok},${e.logit}`).join('|')}`;
    if (key === this.lastTopKKey) return;
    this.lastTopKKey = key;

    let html = '';
    for (let i = 0; i < topk.entries.length; i++) {
      const e = topk.entries[i];
      const pct = (e.prob * 100).toFixed(1);
      const barW = Math.max(1.5, Math.min(100, e.prob * 100));
      const thumb = renderTileSvg(emu.getTileBytes(e.tok), 18);
      html += `
        <div class="topk-row topk-tile-row${e.selected ? ' is-selected' : ''}">
          <span class="topk-rank">${String(i + 1).padStart(2, '0')}</span>
          <span class="topk-tile-thumb" title="Tile #${e.tok}">${thumb}</span>
          <span class="topk-tok" title="Tile #${e.tok}">#${String(e.tok).padStart(3, '0')}</span>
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
    if (t.pc) t.pc.textContent = `$${hex4(app.pc)}`;
    if (t.layer) {
      t.layer.textContent = app.romStatus === 1
        ? `Tile ${app.tilePos + 1}/24 · L${app.curLayer + 1}`
        : (app.romStatus === 0 ? 'Splash' : `Done (24 tiles)`);
    }
  }
}
