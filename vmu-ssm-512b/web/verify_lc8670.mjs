/**
 * Node.js bit-exact verification harness for `web/lc8670.js`.
 * Boots the REAL compiled `rom/out/vmu_ssm.vms` binary and checks ALL 10 golden
 * test cases in `ml/out/golden_tests.json` (143 inference steps) for 100% bit-exact
 * agreement on out_tok, Top-12 logits, 16-bit LFSR RNG, 192B hidden-state CRC-16,
 * WRAM budget (<= 512B), 0B VTRBF, and VMS CRC-16.
 */

import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  LC8670,
  BTN_A,
  BTN_UP,
  SUB_START_TOKS,
  calcVmsCrc16,
  toSigned8,
} from './lc8670.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, '..');
const romPath = path.join(rootDir, 'rom', 'out', 'vmu_ssm.vms');
const goldenPath = path.join(rootDir, 'ml', 'out', 'golden_tests.json');

const romBytes = new Uint8Array(fs.readFileSync(romPath));
const golden = JSON.parse(fs.readFileSync(goldenPath, 'utf8'));

function assert(cond, msg) {
  if (!cond) {
    throw new Error(`ASSERTION FAILED: ${msg}`);
  }
}

function startTokToSubIdx(startTok) {
  const idx = SUB_START_TOKS.indexOf(startTok);
  return idx >= 0 ? idx : 4;
}

function readTopKRaw(emu, kCheck) {
  const out = [];
  for (let k = 0; k < kCheck; k++) {
    const tok = emu.readRam(0, 0x40 + k) | (emu.readRam(0, 0xA8 + k) << 8);
    const logit = toSigned8(emu.readRam(0, 0x4C + k));
    out.push([tok, logit]);
  }
  return out;
}

const t0 = performance.now();
let totalSteps = 0;
let totalCycles = 0;

for (let ci = 0; ci < golden.cases.length; ci++) {
  const tc = golden.cases[ci];
  const emu = new LC8670();
  emu.loadRom(romBytes);
  assert(emu.vmsHeader.crc16Valid, 'VMS header CRC-16 mismatch');
  assert(emu.hooks && emu.hooks.retStepPc > 0, 'Failed to locate ssm_step return hook');

  const retPc = emu.hooks.retStepPc;
  const bootStatus = emu.run(500_000);
  assert(bootStatus === 2, `${tc.name}: boot did not halt (status=${bootStatus})`);
  assert(emu.readRam(0, 0x68) === 0, `${tc.name}: ROM_STATUS after boot != 0`);

  const seed = tc.seed;
  const tempMul = tc.temp_mul;
  const startTok = tc.start_tok ?? 0;
  const subIdx = startTokToSubIdx(startTok);
  const promptTokens = tc.prompt_tokens || [];

  emu.writeRamDirect(0, 0x5E, seed & 0xFF);
  emu.writeRamDirect(0, 0x5F, (seed >> 8) & 0xFF);
  emu.writeRamDirect(0, 0x60, promptTokens.length > 0 ? 0 : (tempMul & 0xFF));
  emu.writeRamDirect(0, 0x61, subIdx & 0xFF);
  emu.cycles = 0;
  emu.instrCount = 0;
  emu.mulCount = 0;
  emu.ldcCount = 0;
  emu.setButtons(BTN_A);

  for (const pTok of promptTokens) {
    assert(emu.run(10_000_000, retPc) === 1, `${tc.name}: prompt step did not hit retPc`);
    emu.writeRamDirect(0, 0x62, pTok & 0xFF);
    emu.writeRamDirect(0, 0xA4, (pTok >> 8) & 0xFF);
    emu.writeRamDirect(0, 0x63, 0);
    emu.step();
  }
  if (promptTokens.length > 0) {
    emu.writeRamDirect(0, 0x60, tempMul & 0xFF);
  }

  for (let si = 0; si < tc.trace.length; si++) {
    const exp = tc.trace[si];
    const st = emu.run(10_000_000, retPc);
    assert(st === 1, `${tc.name} step ${si}: failed to reach retPc (status=${st})`);

    const outTok = emu.readRam(0, 0x62) | (emu.readRam(0, 0xA4) << 8);
    const rngAfter = emu.readRam(0, 0x5C) | (emu.readRam(0, 0x5D) << 8);
    const expTopK = exp.topk || exp.top4;
    const gotTopK = readTopKRaw(emu, expTopK.length);
    const hBytes = emu.readFullHiddenState();
    const stateCrc = calcVmsCrc16(hBytes);

    assert(outTok === exp.out_tok, `${tc.name} step ${si}: out_tok ${outTok} !== ${exp.out_tok}`);
    assert(
      JSON.stringify(gotTopK) === JSON.stringify(expTopK),
      `${tc.name} step ${si}: topk mismatch`
    );
    assert(rngAfter === exp.rng_after, `${tc.name} step ${si}: rng ${rngAfter} !== ${exp.rng_after}`);
    assert(stateCrc === exp.state_crc16, `${tc.name} step ${si}: state_crc ${stateCrc} !== ${exp.state_crc16}`);

    emu.step();
    totalSteps++;
  }

  if (promptTokens.length === 0) {
    assert(emu.run(2_000_000) === 2, `${tc.name}: post-gen did not halt`);
    emu.setButtons(0);
    emu.run(500);
    const finalCrc = calcVmsCrc16(emu.readFullHiddenState());
    assert(finalCrc === tc.final_state_crc16, `${tc.name}: final_state_crc16 mismatch`);
    const finalRng = emu.readRam(0, 0x5C) | (emu.readRam(0, 0x5D) << 8);
    assert(finalRng === tc.final_rng, `${tc.name}: final_rng mismatch`);

    if (ci === 0) {
      const k0 = emu.readRam(0, 0x74);
      emu.setButtons(BTN_UP);
      assert(emu.run(500_000) === 2, 'Upvote did not halt');
      emu.setButtons(0);
      emu.run(500);
      assert(emu.readRam(0, 0x74) === k0 + 1, 'Upvote did not increment karma');
    }
  }

  const rr = emu.ramUsageReport();
  assert(rr.totalTouched <= 512, `${tc.name}: WRAM touched ${rr.totalTouched} > 512`);
  assert(!rr.vtrbfUsed, `${tc.name}: VTRBF used!`);
  assert(rr.stackMaxSp <= 0x9F, `${tc.name}: SP overflow 0x${rr.stackMaxSp.toString(16)}`);

  totalCycles += emu.cycles;
  console.log(
    `[PASS] ${tc.name.padEnd(20)} | steps=${String(tc.trace.length).padStart(2)} | ` +
    `WRAM=${rr.totalTouched}/512B (B0=${rr.bank0Touched} B1=${rr.bank1Touched} SP=${rr.stackDepthBytes}B) | ` +
    `cyc=${emu.cycles.toLocaleString()} | MUL=${emu.mulCount.toLocaleString()} | LDC=${emu.ldcCount.toLocaleString()}`
  );
}

const dtSec = (performance.now() - t0) / 1000;
const mCycPerSec = (totalCycles / dtSec) / 1e6;
console.log(
  `\nALL ${golden.cases.length}/${golden.cases.length} GOLDEN CASES (${totalSteps} steps) 100% BIT-EXACT PASS ` +
  `in ${dtSec.toFixed(2)}s (${mCycPerSec.toFixed(1)}M LC8670 cyc/s)!`
);
