/**
 * Cycle-accurate Sanyo LC8670 ("Potato") / Sega Dreamcast VMU Emulator (ES6)
 *
 * Bit-exact JavaScript port of `vmu-ssm-512b/rom/lc8670_emu.c`.
 * Executes real compiled `.vms` binaries (`vmu_ssm.vms`) natively in the browser
 * with strict 512-byte WRAM (Bank 0 + Bank 1), 192-byte XRAM LCD + icons,
 * 64 KB Flash ROM (`LDC`), hardware `MUL`/`DIV`, Port 3 buttons, and Timer 1 piezo telemetry.
 */

export const SFR_ACC    = 0x00;
export const SFR_PSW    = 0x01;
export const SFR_B      = 0x02;
export const SFR_C      = 0x03;
export const SFR_TRL    = 0x04;
export const SFR_TRH    = 0x05;
export const SFR_SP     = 0x06;
export const SFR_PCON   = 0x07;
export const SFR_IE     = 0x08;
export const SFR_IP     = 0x09;
export const SFR_EXT    = 0x0D;
export const SFR_OCR    = 0x0E;
export const SFR_T0CON  = 0x10;
export const SFR_T0PRR  = 0x11;
export const SFR_T0L    = 0x12;
export const SFR_T0LR   = 0x13;
export const SFR_T0H    = 0x14;
export const SFR_T0HR   = 0x15;
export const SFR_T1CNT  = 0x18;
export const SFR_T1LC   = 0x1A;
export const SFR_T1L    = 0x1B;
export const SFR_T1HC   = 0x1C;
export const SFR_T1H    = 0x1D;
export const SFR_MCR    = 0x20;
export const SFR_STAD   = 0x22;
export const SFR_CNR    = 0x23;
export const SFR_TDR    = 0x24;
export const SFR_XBNK   = 0x25;
export const SFR_VCCR   = 0x27;
export const SFR_P1     = 0x44;
export const SFR_P3     = 0x4C;
export const SFR_P3DDR  = 0x4D;
export const SFR_P3INT  = 0x4E;
export const SFR_P7     = 0x5C;
export const SFR_VSEL   = 0x63;
export const SFR_VRMAD1 = 0x64;
export const SFR_VRMAD2 = 0x65;
export const SFR_VTRBF  = 0x66;

export const PSW_CY     = 0x80;
export const PSW_AC     = 0x40;
export const PSW_IRBK1  = 0x10;
export const PSW_IRBK0  = 0x08;
export const PSW_OV     = 0x04;
export const PSW_RAMBK0 = 0x02;
export const PSW_P      = 0x01;

// Port 3 active-high button bitmasks (inverted to active-low inside setButtons)
export const BTN_UP    = 1 << 0;
export const BTN_DOWN  = 1 << 1;
export const BTN_LEFT  = 1 << 2;
export const BTN_RIGHT = 1 << 3;
export const BTN_A     = 1 << 4;
export const BTN_B     = 1 << 5;
export const BTN_MODE  = 1 << 6;
export const BTN_SLEEP = 1 << 7;

export const SUB_NAMES = ['r/ASKRED', 'r/AITA', 'r/ELI5', 'r/DADJOK', 'r/ALL'];
export const SUB_START_TOKS = [4, 5, 6, 7, 0];
export const TEMP_LABELS = { 2: 'BAL', 4: 'CALM', 1: 'WILD', 0: 'GRDY' };

const PARITY_LUT = new Uint8Array(256);
for (let i = 0; i < 256; i++) {
  let v = i;
  v ^= v >> 4;
  v ^= v >> 2;
  v ^= v >> 1;
  PARITY_LUT[i] = v & 1;
}

export function toSigned8(u) {
  return u >= 128 ? u - 256 : u;
}

export function calcVmsCrc16(data, zeroOffset = -1) {
  let n = 0;
  for (let i = 0; i < data.length; i++) {
    const b = (zeroOffset >= 0 && (i === zeroOffset || i === zeroOffset + 1)) ? 0 : data[i];
    n ^= (b << 8);
    for (let bit = 0; bit < 8; bit++) {
      if (n & 0x8000) {
        n = ((n << 1) ^ 0x1021) & 0xFFFF;
      } else {
        n = (n << 1) & 0xFFFF;
      }
    }
  }
  return n & 0xFFFF;
}

export function parseVmsHeader(romBytes) {
  const dec = (start, len) => {
    let s = '';
    for (let i = 0; i < len; i++) {
      const c = romBytes[start + i];
      if (c === 0) break;
      s += String.fromCharCode(c);
    }
    return s.trimEnd();
  };
  const h = 0x0200;
  const crcStored = romBytes[h + 0x46] | (romBytes[h + 0x47] << 8);
  const crcCalc = calcVmsCrc16(romBytes, h + 0x46);
  const dataSize =
    romBytes[h + 0x48] |
    (romBytes[h + 0x49] << 8) |
    (romBytes[h + 0x4A] << 16) |
    (romBytes[h + 0x4B] << 24);
  return {
    sizeBytes: romBytes.length,
    blocks512b: Math.ceil(romBytes.length / 512),
    shortDesc: dec(h + 0x00, 16),
    longDesc: dec(h + 0x10, 32),
    appId: dec(h + 0x30, 16),
    crc16Stored: crcStored,
    crc16Calc: crcCalc,
    crc16Valid: crcStored === crcCalc,
    dataSize,
  };
}

export class LC8670 {
  constructor() {
    this.rom = new Uint8Array(65536);
    this.ram = new Uint8Array(512);         // [0..255]=Bank 0, [256..511]=Bank 1
    this.ramTouched = new Uint8Array(512);  // bit 0 = read, bit 1 = write
    this.ramActivity = new Uint8Array(512); // live write/read heat for X-Ray UI
    this.sfr = new Uint8Array(256);
    this.xram = new Uint8Array(3 * 128);    // XBNK 0..2, 128 bytes each

    this.pc = 0;
    this.t1lrLatch = 0;
    this.t1hrLatch = 0;
    this.p3Buttons = 0xFF;
    this.halted = 0;
    this.spMax = 0x7F;
    this.vtrbfUsed = 0;

    this.cycles = 0;
    this.instrCount = 0;
    this.mulCount = 0;
    this.divCount = 0;
    this.ldcCount = 0;

    this.buzzActive = 0;
    this.buzzQueue = [];
    this.buzzTotalCount = 0;

    // Cached ROM metadata (populated when VSSM weights are present at $1800)
    this.vocab = [];
    this.weightsMeta = null;
    this.vmsHeader = null;
    this.hooks = null;

    this.reset();
  }

  reset() {
    this.ram.fill(0);
    this.ramTouched.fill(0);
    this.ramActivity.fill(0);
    this.sfr.fill(0);
    this.xram.fill(0);

    this.pc = 0x0000;
    this.sfr[SFR_PSW]  = PSW_RAMBK0; // VMU firmware selects Bank 1 on game entry
    this.sfr[SFR_SP]   = 0x7F;
    this.sfr[SFR_OCR]  = 0x81;       // 600 kHz RC / 6 = 100 kHz cycle rate
    this.sfr[SFR_MCR]  = 0x09;       // LCD graphics mode + refresh ON
    this.sfr[SFR_VCCR] = 0x80;       // LCD display ON
    this.sfr[SFR_P7]   = 0x02;       // battery OK, standalone
    this.p3Buttons     = 0xFF;       // no buttons pressed (active-low)
    this.t1lrLatch     = 0;
    this.t1hrLatch     = 0;
    this.halted        = 0;
    this.spMax         = 0x7F;
    this.vtrbfUsed     = 0;
    this.cycles        = 0;
    this.instrCount    = 0;
    this.mulCount      = 0;
    this.divCount      = 0;
    this.ldcCount      = 0;
    this.buzzActive    = 0;
    this.buzzQueue.length = 0;
    this.buzzTotalCount = 0;
  }

  loadRom(bytes) {
    this.rom.fill(0);
    const len = Math.min(bytes.length, 65536);
    this.rom.set(bytes.subarray(0, len), 0);
    this.vmsHeader = parseVmsHeader(bytes);
    this._parseEmbeddedWeights();
    this._findHooks();
    this.reset();
  }

  _parseEmbeddedWeights() {
    const base = 0x1800;
    if (
      this.rom[base] !== 0x56 || // 'V'
      this.rom[base + 1] !== 0x53 || // 'S'
      this.rom[base + 2] !== 0x53 || // 'S'
      this.rom[base + 3] !== 0x4D    // 'M'
    ) {
      this.weightsMeta = null;
      this.vocab = [];
      return;
    }
    const ver = this.rom[base + 4];
    const L = this.rom[base + 5];
    const D = this.rom[base + 6];
    const D_ff = this.rom[base + 7];
    let V, tokBytes, nFfn, flags;
    if (ver >= 3) {
      V = this.rom[base + 8] | (this.rom[base + 9] << 8);
      tokBytes = this.rom[base + 0x19] || 6;
      nFfn = this.rom[base + 0x1A] || 1;
      flags = this.rom[base + 0x1B];
    } else {
      V = this.rom[base + 8];
      tokBytes = this.rom[base + 9] || 4;
      nFfn = 1;
      flags = 0;
    }
    const u16 = (off) => this.rom[base + off] | (this.rom[base + off + 1] << 8);
    const offVocab = u16(10);
    const offLuts = u16(12);
    const offEmb = u16(14);
    const offLayers = u16(16);
    const offLmHead = u16(18);
    const totalBytes = u16(20);
    const crc16 = u16(22);
    const topK = this.rom[base + 0x18] || 4;

    this.weightsMeta = {
      ver, L, D, D_ff, V, tokBytes, topK, nFfn, flags,
      offVocab, offLuts, offEmb, offLayers, offLmHead,
      totalBytes, crc16,
      expLutAddr: base + offLuts + 512,
    };

    const vocab = new Array(V);
    const specialLabels = {
      0: '<ANY>',
      1: '<EOS>',
      2: '\\n',
      3: '␣',
      4: '<ASKRED>',
      5: '<AITA>',
      6: '<ELI5>',
      7: '<DADJOK>',
    };
    for (let v = 0; v < V; v++) {
      if (v in specialLabels) {
        vocab[v] = specialLabels[v];
        continue;
      }
      const start = base + offVocab + v * tokBytes;
      let s = '';
      for (let i = 0; i < tokBytes; i++) {
        const c = this.rom[start + i];
        if (c === 0) break;
        s += String.fromCharCode(c);
      }
      vocab[v] = s.replace(/\n/g, '\\n');
    }
    this.vocab = vocab;
  }

  _findHooks() {
    // Locate `callf ssm_step` and its return PC (identical signature to verify_golden.py)
    const patBefore = [0x23, 0x25, 0x02, 0x23, 0x84, 0x01, 0x23, 0x25, 0x00, 0x20];
    let idx = -1;
    outer: for (let i = 0; i < 0x1800 - patBefore.length; i++) {
      for (let j = 0; j < patBefore.length; j++) {
        if (this.rom[i + j] !== patBefore[j]) continue outer;
      }
      idx = i;
      break;
    }
    if (idx !== -1) {
      const preStepPc = idx + patBefore.length - 1;
      const retStepPc = idx + patBefore.length + 2;
      this.hooks = { preStepPc, retStepPc };
    } else {
      this.hooks = null;
    }
  }

  setButtonsRaw(p3ActiveLow) {
    const v = p3ActiveLow & 0xFF;
    if (v !== this.p3Buttons) {
      this.p3Buttons = v;
      this.halted = 0;
    }
  }

  setButtons(pressedMask) {
    this.setButtonsRaw((~pressedMask) & 0xFF);
  }

  readRam(bank, addr) {
    const idx = ((bank & 1) << 8) | (addr & 0xFF);
    return this.ram[idx];
  }

  writeRamDirect(bank, addr, val) {
    const idx = ((bank & 1) << 8) | (addr & 0xFF);
    this.ram[idx] = val & 0xFF;
  }

  decayActivity(amount = 24) {
    const act = this.ramActivity;
    for (let i = 0; i < 512; i++) {
      const v = act[i];
      if (v > 0) act[i] = v > amount ? v - amount : 0;
    }
  }

  drainBuzzEvents() {
    if (this.buzzQueue.length === 0) return [];
    const out = this.buzzQueue;
    this.buzzQueue = [];
    return out;
  }

  _readRam(bank, addr) {
    const idx = (bank << 8) | addr;
    this.ramTouched[idx] |= 1;
    if (this.ramActivity[idx] < 96) this.ramActivity[idx] = 96;
    return this.ram[idx];
  }

  _writeRam(bank, addr, val) {
    const idx = (bank << 8) | addr;
    this.ramTouched[idx] |= 2;
    this.ramActivity[idx] = 255;
    this.ram[idx] = val & 0xFF;
  }

  _logBuzz(on) {
    this.buzzActive = on;
    this.buzzTotalCount++;
    if (this.buzzQueue.length < 256) {
      this.buzzQueue.push({
        cycle: this.cycles,
        on: on !== 0,
        t1lr: this.t1lrLatch,
        t1lc: this.sfr[SFR_T1LC],
      });
    }
  }

  _readSfr(reg) {
    if (reg >= 0x80 && reg <= 0xFB) {
      const xbnk = this.sfr[SFR_XBNK] & 0x03;
      return xbnk < 3 ? this.xram[(xbnk << 7) | (reg - 0x80)] : 0;
    }
    if (reg === SFR_PSW) {
      return (this.sfr[SFR_PSW] & ~PSW_P) | PARITY_LUT[this.sfr[SFR_ACC]];
    }
    if (reg === SFR_P3) {
      return this.p3Buttons;
    }
    if (reg === SFR_VTRBF) {
      this.vtrbfUsed = 1;
      return 0;
    }
    return this.sfr[reg];
  }

  _writeSfr(reg, val) {
    val &= 0xFF;
    if (reg >= 0x80 && reg <= 0xFB) {
      const xbnk = this.sfr[SFR_XBNK] & 0x03;
      if (xbnk < 3) this.xram[(xbnk << 7) | (reg - 0x80)] = val;
      return;
    }
    if (reg === SFR_PSW) {
      this.sfr[SFR_PSW] = val & ~PSW_P;
      return;
    }
    if (reg === SFR_T1L) {
      this.t1lrLatch = val;
      this.sfr[SFR_T1L] = val;
      if (this.buzzActive) this._logBuzz(1);
      return;
    }
    if (reg === SFR_T1H) {
      this.t1hrLatch = val;
      this.sfr[SFR_T1H] = val;
      return;
    }
    if (reg === SFR_T1LC) {
      this.sfr[SFR_T1LC] = val;
      if (this.buzzActive) this._logBuzz(1);
      return;
    }
    if (reg === SFR_T1CNT) {
      const wasOn = (this.sfr[SFR_T1CNT] & 0x40) ? 1 : 0;
      const nowOn = (val & 0x40) ? 1 : 0;
      this.sfr[SFR_T1CNT] = val;
      if (nowOn !== wasOn) this._logBuzz(nowOn);
      return;
    }
    if (reg === SFR_PCON) {
      this.sfr[SFR_PCON] = val;
      if (val & 0x03) this.halted = 1;
      return;
    }
    if (reg === SFR_VTRBF) {
      this.vtrbfUsed = 1;
      return;
    }
    this.sfr[reg] = val;
  }

  _readD9(addr) {
    if (addr < 0x100) {
      const bank = (this.sfr[SFR_PSW] & PSW_RAMBK0) ? 1 : 0;
      return this._readRam(bank, addr);
    }
    return this._readSfr(addr - 0x100);
  }

  _writeD9(addr, val) {
    if (addr < 0x100) {
      const bank = (this.sfr[SFR_PSW] & PSW_RAMBK0) ? 1 : 0;
      this._writeRam(bank, addr, val);
    } else {
      this._writeSfr(addr - 0x100, val);
    }
  }

  _resolveRi(ri) {
    const psw = this.sfr[SFR_PSW];
    const bank = (psw & PSW_RAMBK0) ? 1 : 0;
    const irbk = (psw >> 3) & 0x03;
    const ptrAddr = (irbk << 2) | (ri & 0x03);
    const ptr = this._readRam(bank, ptrAddr);
    return (ri & 0x02) ? (0x100 | ptr) : ptr;
  }

  _push(val) {
    const sp = (this.sfr[SFR_SP] + 1) & 0xFF;
    this.sfr[SFR_SP] = sp;
    if (sp > this.spMax) this.spMax = sp;
    this._writeRam(0, sp, val);
  }

  _pop() {
    const sp = this.sfr[SFR_SP];
    const val = this._readRam(0, sp);
    this.sfr[SFR_SP] = (sp - 1) & 0xFF;
    return val;
  }

  _doAdd(op, carryIn) {
    const sfr = this.sfr;
    const a = sfr[SFR_ACC];
    const res = a + op + carryIn;
    const r8 = res & 0xFF;
    let psw = sfr[SFR_PSW] & ~(PSW_CY | PSW_AC | PSW_OV);
    if (res > 0xFF) psw |= PSW_CY;
    if (((a & 0x0F) + (op & 0x0F) + carryIn) > 0x0F) psw |= PSW_AC;
    if (((~(a ^ op)) & (a ^ r8) & 0x80) !== 0) psw |= PSW_OV;
    sfr[SFR_PSW] = psw;
    sfr[SFR_ACC] = r8;
  }

  _doSub(op, borrowIn) {
    const sfr = this.sfr;
    const a = sfr[SFR_ACC];
    const res = a - op - borrowIn;
    const r8 = res & 0xFF;
    let psw = sfr[SFR_PSW] & ~(PSW_CY | PSW_AC | PSW_OV);
    if (res < 0) psw |= PSW_CY;
    if (((a & 0x0F) - (op & 0x0F) - borrowIn) < 0) psw |= PSW_AC;
    if (((a ^ op) & (a ^ r8) & 0x80) !== 0) psw |= PSW_OV;
    sfr[SFR_PSW] = psw;
    sfr[SFR_ACC] = r8;
  }

  step() {
    if (this.halted) {
      this.cycles += 1;
      return 1;
    }

    const rom = this.rom;
    const sfr = this.sfr;
    let pc = this.pc;

    const op = rom[pc];
    pc = (pc + 1) & 0xFFFF;
    const hi = op >> 4;
    const lo = op & 0x0F;
    let cyc = 1;
    this.instrCount++;

    if (lo >= 8) {
      const b3 = op & 0x07;
      const d9Hi = ((op >> 4) & 0x01) ? 0x100 : 0x000;
      switch (op >> 5) {
        case 0: { // CALL a12
          const lo8 = rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const a12 = ((op & 0x10) << 7) | ((op & 0x07) << 8) | lo8;
          this.pc = pc;
          this._push(pc & 0xFF);
          this._push(pc >> 8);
          pc = (pc & 0xF000) | a12;
          cyc = 2;
          break;
        }
        case 1: { // JMP a12
          const lo8 = rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const a12 = ((op & 0x10) << 7) | ((op & 0x07) << 8) | lo8;
          pc = (pc & 0xF000) | a12;
          cyc = 2;
          break;
        }
        case 2: { // BPC d9, b3, r8
          const addr = d9Hi | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const rel = rb >= 128 ? rb - 256 : rb;
          const v = this._readD9(addr);
          const mask = 1 << b3;
          if (v & mask) {
            this._writeD9(addr, v & ~mask);
            pc = (pc + rel) & 0xFFFF;
          }
          cyc = 2;
          break;
        }
        case 3: { // BP d9, b3, r8
          const addr = d9Hi | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const rel = rb >= 128 ? rb - 256 : rb;
          if (this._readD9(addr) & (1 << b3)) {
            pc = (pc + rel) & 0xFFFF;
          }
          cyc = 2;
          break;
        }
        case 4: { // BN d9, b3, r8
          const addr = d9Hi | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc];
          pc = (pc + 1) & 0xFFFF;
          const rel = rb >= 128 ? rb - 256 : rb;
          if (!(this._readD9(addr) & (1 << b3))) {
            pc = (pc + rel) & 0xFFFF;
          }
          cyc = 2;
          break;
        }
        case 5: { // NOT1 d9, b3
          const addr = d9Hi | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, this._readD9(addr) ^ (1 << b3));
          cyc = 1;
          break;
        }
        case 6: { // CLR1 d9, b3
          const addr = d9Hi | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, this._readD9(addr) & ~(1 << b3));
          cyc = 1;
          break;
        }
        case 7: { // SET1 d9, b3
          const addr = d9Hi | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, this._readD9(addr) | (1 << b3));
          cyc = 1;
          break;
        }
      }
      this.pc = pc;
      this.cycles += cyc;
      return cyc;
    }

    switch (hi) {
      case 0x0:
        if (lo === 0) {
          cyc = 1;
        } else if (lo === 1) { // BR r8
          const rb = rom[pc];
          pc = (pc + 1) & 0xFFFF;
          pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // LD d9
          const addr = ((lo & 1) << 8) | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          sfr[SFR_ACC] = this._readD9(addr);
          cyc = 1;
        } else { // LD @Ri
          sfr[SFR_ACC] = this._readD9(this._resolveRi(lo & 3));
          cyc = 1;
        }
        break;

      case 0x1:
        if (lo === 0) { // CALLR r16
          const rlo = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rhi = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const r16 = (rhi << 8) | rlo;
          this._push(pc & 0xFF);
          this._push(pc >> 8);
          pc = (pc - 1 + r16) & 0xFFFF;
          cyc = 4;
        } else if (lo === 1) { // BRF r16
          const rlo = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rhi = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const r16 = (rhi << 8) | rlo;
          pc = (pc - 1 + r16) & 0xFFFF;
          cyc = 4;
        } else if (lo === 2 || lo === 3) { // ST d9
          const addr = ((lo & 1) << 8) | rom[pc];
          pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, sfr[SFR_ACC]);
          cyc = 1;
        } else { // ST @Ri
          this._writeD9(this._resolveRi(lo & 3), sfr[SFR_ACC]);
          cyc = 1;
        }
        break;

      case 0x2:
        if (lo === 0) { // CALLF a16
          const ahi = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const alo = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._push(pc & 0xFF);
          this._push(pc >> 8);
          pc = (ahi << 8) | alo;
          cyc = 2;
        } else if (lo === 1) { // JMPF a16
          const ahi = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const alo = rom[pc]; pc = (pc + 1) & 0xFFFF;
          pc = (ahi << 8) | alo;
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // MOV #i8, d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, imm);
          cyc = 2;
        } else { // MOV #i8, @Rj
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._writeD9(this._resolveRi(lo & 3), imm);
          cyc = 1;
        }
        break;

      case 0x3:
        if (lo === 0) { // MUL
          const lhs = (sfr[SFR_ACC] << 8) | sfr[SFR_C];
          const prod = lhs * sfr[SFR_B];
          sfr[SFR_B]   = (prod >>> 16) & 0xFF;
          sfr[SFR_ACC] = (prod >>> 8) & 0xFF;
          sfr[SFR_C]   = prod & 0xFF;
          sfr[SFR_PSW] = (sfr[SFR_PSW] & ~(PSW_CY | PSW_OV)) | (prod > 0xFFFF ? PSW_OV : 0);
          this.mulCount++;
          cyc = 7;
        } else if (lo === 1) { // BE #i8, r8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const a = sfr[SFR_ACC];
          if (a < imm) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          if (a === imm) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // BE d9, r8
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const v = this._readD9(addr);
          const a = sfr[SFR_ACC];
          if (a < v) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          if (a === v) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else { // BE @Rj, #i8, r8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const v = this._readD9(this._resolveRi(lo & 3));
          if (v < imm) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          if (v === imm) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        }
        break;

      case 0x4:
        if (lo === 0) { // DIV
          const num = (sfr[SFR_ACC] << 8) | sfr[SFR_C];
          const den = sfr[SFR_B];
          sfr[SFR_PSW] &= ~PSW_CY;
          if (den === 0) {
            sfr[SFR_ACC] = 0xFF;
            sfr[SFR_C]   = 0xFF;
            sfr[SFR_PSW] |= PSW_OV;
          } else {
            const q = (num / den) | 0;
            const r = num % den;
            sfr[SFR_ACC] = (q >> 8) & 0xFF;
            sfr[SFR_C]   = q & 0xFF;
            sfr[SFR_B]   = r;
            sfr[SFR_PSW] &= ~PSW_OV;
          }
          this.divCount++;
          cyc = 7;
        } else if (lo === 1) { // BNE #i8, r8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const a = sfr[SFR_ACC];
          if (a < imm) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          if (a !== imm) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // BNE d9, r8
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const v = this._readD9(addr);
          const a = sfr[SFR_ACC];
          if (a < v) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          if (a !== v) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else { // BNE @Rj, #i8, r8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const v = this._readD9(this._resolveRi(lo & 3));
          if (v < imm) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          if (v !== imm) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        }
        break;

      case 0x5:
        if (lo === 2 || lo === 3) { // DBNZ d9, r8
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const v = (this._readD9(addr) - 1) & 0xFF;
          this._writeD9(addr, v);
          if (v !== 0) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else if (lo >= 4) { // DBNZ @Ri, r8
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          const addr = this._resolveRi(lo & 3);
          const v = (this._readD9(addr) - 1) & 0xFF;
          this._writeD9(addr, v);
          if (v !== 0) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        }
        break;

      case 0x6:
        if (lo === 0 || lo === 1) { // PUSH d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._push(this._readD9(addr));
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // INC d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, (this._readD9(addr) + 1) & 0xFF);
          cyc = 1;
        } else { // INC @Ri
          const addr = this._resolveRi(lo & 3);
          this._writeD9(addr, (this._readD9(addr) + 1) & 0xFF);
          cyc = 1;
        }
        break;

      case 0x7:
        if (lo === 0 || lo === 1) { // POP d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, this._pop());
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // DEC d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._writeD9(addr, (this._readD9(addr) - 1) & 0xFF);
          cyc = 1;
        } else { // DEC @Ri
          const addr = this._resolveRi(lo & 3);
          this._writeD9(addr, (this._readD9(addr) - 1) & 0xFF);
          cyc = 1;
        }
        break;

      case 0x8:
        if (lo === 0) { // BZ r8
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          if (sfr[SFR_ACC] === 0) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else if (lo === 1) { // ADD #i8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doAdd(imm, 0);
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // ADD d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doAdd(this._readD9(addr), 0);
          cyc = 1;
        } else { // ADD @Ri
          this._doAdd(this._readD9(this._resolveRi(lo & 3)), 0);
          cyc = 1;
        }
        break;

      case 0x9:
        if (lo === 0) { // BNZ r8
          const rb = rom[pc]; pc = (pc + 1) & 0xFFFF;
          if (sfr[SFR_ACC] !== 0) pc = (pc + (rb >= 128 ? rb - 256 : rb)) & 0xFFFF;
          cyc = 2;
        } else if (lo === 1) { // ADDC #i8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doAdd(imm, (sfr[SFR_PSW] & PSW_CY) ? 1 : 0);
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // ADDC d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doAdd(this._readD9(addr), (sfr[SFR_PSW] & PSW_CY) ? 1 : 0);
          cyc = 1;
        } else { // ADDC @Ri
          this._doAdd(this._readD9(this._resolveRi(lo & 3)), (sfr[SFR_PSW] & PSW_CY) ? 1 : 0);
          cyc = 1;
        }
        break;

      case 0xA:
        if (lo === 0) { // RET
          const phi = this._pop();
          const plo = this._pop();
          pc = (phi << 8) | plo;
          cyc = 2;
        } else if (lo === 1) { // SUB #i8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doSub(imm, 0);
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // SUB d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doSub(this._readD9(addr), 0);
          cyc = 1;
        } else { // SUB @Ri
          this._doSub(this._readD9(this._resolveRi(lo & 3)), 0);
          cyc = 1;
        }
        break;

      case 0xB:
        if (lo === 0) { // RETI
          const phi = this._pop();
          const plo = this._pop();
          pc = (phi << 8) | plo;
          cyc = 2;
        } else if (lo === 1) { // SUBC #i8
          const imm = rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doSub(imm, (sfr[SFR_PSW] & PSW_CY) ? 1 : 0);
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // SUBC d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          this._doSub(this._readD9(addr), (sfr[SFR_PSW] & PSW_CY) ? 1 : 0);
          cyc = 1;
        } else { // SUBC @Ri
          this._doSub(this._readD9(this._resolveRi(lo & 3)), (sfr[SFR_PSW] & PSW_CY) ? 1 : 0);
          cyc = 1;
        }
        break;

      case 0xC:
        if (lo === 0) { // ROR
          const a = sfr[SFR_ACC];
          sfr[SFR_ACC] = ((a >> 1) | ((a & 1) << 7)) & 0xFF;
          cyc = 1;
        } else if (lo === 1) { // LDC
          const base = (sfr[SFR_TRH] << 8) | sfr[SFR_TRL];
          const addr = (base + sfr[SFR_ACC]) & 0xFFFF;
          sfr[SFR_ACC] = rom[addr];
          this.ldcCount++;
          cyc = 2;
        } else if (lo === 2 || lo === 3) { // XCH d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          const tmp = this._readD9(addr);
          this._writeD9(addr, sfr[SFR_ACC]);
          sfr[SFR_ACC] = tmp;
          cyc = 1;
        } else { // XCH @Ri
          const addr = this._resolveRi(lo & 3);
          const tmp = this._readD9(addr);
          this._writeD9(addr, sfr[SFR_ACC]);
          sfr[SFR_ACC] = tmp;
          cyc = 1;
        }
        break;

      case 0xD:
        if (lo === 0) { // RORC
          const a = sfr[SFR_ACC];
          const oldCy = (sfr[SFR_PSW] & PSW_CY) ? 0x80 : 0x00;
          if (a & 1) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          sfr[SFR_ACC] = (a >> 1) | oldCy;
          cyc = 1;
        } else if (lo === 1) { // OR #i8
          sfr[SFR_ACC] |= rom[pc]; pc = (pc + 1) & 0xFFFF;
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // OR d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          sfr[SFR_ACC] |= this._readD9(addr);
          cyc = 1;
        } else { // OR @Ri
          sfr[SFR_ACC] |= this._readD9(this._resolveRi(lo & 3));
          cyc = 1;
        }
        break;

      case 0xE:
        if (lo === 0) { // ROL
          const a = sfr[SFR_ACC];
          sfr[SFR_ACC] = ((a << 1) | (a >> 7)) & 0xFF;
          cyc = 1;
        } else if (lo === 1) { // AND #i8
          sfr[SFR_ACC] &= rom[pc]; pc = (pc + 1) & 0xFFFF;
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // AND d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          sfr[SFR_ACC] &= this._readD9(addr);
          cyc = 1;
        } else { // AND @Ri
          sfr[SFR_ACC] &= this._readD9(this._resolveRi(lo & 3));
          cyc = 1;
        }
        break;

      case 0xF:
        if (lo === 0) { // ROLC
          const a = sfr[SFR_ACC];
          const oldCy = (sfr[SFR_PSW] & PSW_CY) ? 1 : 0;
          if (a & 0x80) sfr[SFR_PSW] |= PSW_CY; else sfr[SFR_PSW] &= ~PSW_CY;
          sfr[SFR_ACC] = ((a << 1) | oldCy) & 0xFF;
          cyc = 1;
        } else if (lo === 1) { // XOR #i8
          sfr[SFR_ACC] ^= rom[pc]; pc = (pc + 1) & 0xFFFF;
          cyc = 1;
        } else if (lo === 2 || lo === 3) { // XOR d9
          const addr = ((lo & 1) << 8) | rom[pc]; pc = (pc + 1) & 0xFFFF;
          sfr[SFR_ACC] ^= this._readD9(addr);
          cyc = 1;
        } else { // XOR @Ri
          sfr[SFR_ACC] ^= this._readD9(this._resolveRi(lo & 3));
          cyc = 1;
        }
        break;
    }

    this.pc = pc;
    this.cycles += cyc;
    return cyc;
  }

  /**
   * Run up to `maxCycles`. Stops early if `pc === stopPc` (returns 1) or halted (returns 2).
   * Returns 0 if cycle budget reached.
   */
  run(maxCycles, stopPc = 0x10000) {
    const end = this.cycles + maxCycles;
    while (this.cycles < end) {
      if (stopPc <= 0xFFFF && this.pc === stopPc) return 1;
      if (this.halted) return 2;
      this.step();
    }
    return 0;
  }

  /**
   * Decode the 48x32 monochrome LCD from XRAM Banks 0 and 1 into a 1536-byte Uint8Array (0 or 1).
   */
  getLcdPixels(out = new Uint8Array(48 * 32)) {
    const xram = this.xram;
    for (let y = 0; y < 32; y++) {
      const bankOff = (y >= 16) ? 128 : 0;
      const row = y & 15;
      const base = bankOff + ((row >> 1) << 4) + ((row & 1) ? 6 : 0);
      const rowDst = y * 48;
      for (let col = 0; col < 6; col++) {
        const b = xram[base + col];
        const colDst = rowDst + (col << 3);
        out[colDst + 0] = (b & 0x80) ? 1 : 0;
        out[colDst + 1] = (b & 0x40) ? 1 : 0;
        out[colDst + 2] = (b & 0x20) ? 1 : 0;
        out[colDst + 3] = (b & 0x10) ? 1 : 0;
        out[colDst + 4] = (b & 0x08) ? 1 : 0;
        out[colDst + 5] = (b & 0x04) ? 1 : 0;
        out[colDst + 6] = (b & 0x02) ? 1 : 0;
        out[colDst + 7] = (b & 0x01) ? 1 : 0;
      }
    }
    return out;
  }

  getIcons() {
    const b2 = 256; // XBNK 2 offset in this.xram
    return {
      file:  (this.xram[b2 + 0x01] & 0x40) !== 0,
      game:  (this.xram[b2 + 0x02] & 0x10) !== 0,
      clock: (this.xram[b2 + 0x03] & 0x04) !== 0,
      flash: (this.xram[b2 + 0x04] & 0x01) !== 0,
    };
  }

  ramUsageReport() {
    let b0 = 0;
    let b1 = 0;
    for (let i = 0; i < 256; i++) {
      if (this.ramTouched[i]) b0++;
      if (this.ramTouched[256 + i]) b1++;
    }
    return {
      bank0Touched: b0,
      bank1Touched: b1,
      totalTouched: b0 + b1,
      budget: 512,
      stackMaxSp: this.spMax,
      stackDepthBytes: Math.max(0, this.spMax - 0x7F),
      vtrbfUsed: this.vtrbfUsed !== 0,
    };
  }

  /**
   * Read the live Top-K candidate table straight out of Bank 0 WRAM (`$40..$57` + `$A8..$B3`)
   * and compute exact hardware sampling weights using `EXP_LUT` in Flash ROM and `TEMP_MUL` (`$60`).
   */
  readTopK() {
    const kMax = this.ram[0x0B] || 12; // CFG_TOPK
    const tempMul = this.ram[0x60];
    const curTok = this.ram[0x62] | (this.ram[0xA4] << 8);
    const expAddr = this.weightsMeta ? this.weightsMeta.expLutAddr : 0;
    const entries = [];
    let top0Logit = toSigned8(this.ram[0x4C]);
    let sumW = 0;

    for (let k = 0; k < kMax; k++) {
      const tok = this.ram[0x40 + k] | (this.ram[0xA8 + k] << 8);
      const logit = toSigned8(this.ram[0x4C + k]);
      let w = 0;
      if (tempMul === 0) {
        w = k === 0 ? 1 : 0;
      } else if (expAddr > 0) {
        const diff = Math.min(255, ((top0Logit - logit) & 0xFF) * tempMul);
        w = this.rom[expAddr + diff];
      }
      sumW += w;
      entries.push({
        rank: k,
        tok,
        label: this.vocab[tok] !== undefined ? this.vocab[tok] : `#${tok}`,
        logit,
        weight: w,
        selected: tok === curTok,
      });
    }
    for (const e of entries) {
      e.prob = sumW > 0 ? e.weight / sumW : (e.rank === 0 ? 1 : 0);
    }
    return {
      entries,
      tempMul,
      curTok,
      sumW,
    };
  }

  /**
   * Read the full 192-byte 3-layer SSM hidden state h[0..2] across Bank 1 & Bank 0.
   */
  readFullHiddenState() {
    const L = this.ram[0x04] || 3;
    const D = this.ram[0x05] || 64;
    const b1H0 = this.ram[0x0C] || 0x10;
    const out = new Uint8Array(L * D);
    const bank1Layers = Math.min(L, 2);
    out.set(this.ram.subarray(256 + b1H0, 256 + b1H0 + bank1Layers * D), 0);
    if (L >= 3) {
      out.set(this.ram.subarray(0xC0, 0xC0 + D), 2 * D);
    }
    return out;
  }

  /**
   * Read high-level VMU app state straight from Bank 0 WRAM.
   */
  readAppState() {
    const ram = this.ram;
    const seed = ram[0x5E] | (ram[0x5F] << 8);
    const rng = ram[0x5C] | (ram[0x5D] << 8);
    const subIdx = ram[0x61];
    const tempMul = ram[0x60];
    return {
      seed,
      rng,
      subIdx,
      subName: SUB_NAMES[subIdx] || 'r/ALL',
      tempMul,
      tempLabel: TEMP_LABELS[tempMul] || `T${tempMul}`,
      karma: ram[0x74],
      romStatus: ram[0x68], // 0=splash, 1=generating, 2=post_idle
      genStep: ram[0x63],
      charCount: ram[0x64],
      curLayer: ram[0x2E],
      ffnIdx: ram[0xA3],
      curTok: ram[0x62] | (ram[0xA4] << 8),
      sp: this.sfr[SFR_SP],
      pc: this.pc,
      halted: this.halted !== 0,
    };
  }
}
