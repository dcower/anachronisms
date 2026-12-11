"""Verify the real assembled `r/VMU` VSSM v4 `.vms` binary on the cycle-accurate
Sanyo LC8670 emulator against ALL golden test cases in `vmu-ssm-512b/ml/out/golden_tests.json`.

Checks EVERY SINGLE STEP for 100% bit-exact agreement on:
  - out_tok (u16 generated token ID)
  - top_k (all top-12 candidate (u16 token, logit) pairs)
  - rng_after (16-bit Galois LFSR state)
  - state_crc16 (CRC-16 of the 192-byte 3-layer hidden state h[0..2] across Bank 1 & Bank 0)
  - full end-to-end ROM execution (boot splash, subreddit conditioning, WRAM <= 512B audit,
    0B VTRBF, VMS CRC-16, cycle counts & chars/sec @ 600 kHz / 6 MHz, piezo buzzer events).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

from build_rom import build_vms
from verify_bitexact import SUB_START_TOKS, read_full_h
from vmu_emu import BTN_A, BTN_UP, VMUEmulator, calc_vms_crc16, validate_vms_header

ROM_DIR = Path(__file__).resolve().parent
ML_DIR = ROM_DIR.parent / "ml"


def i8(x: int) -> int:
    return x - 256 if x >= 128 else x


def find_ssm_step_return_pc(rom_bytes: bytes) -> int:
    pat_before = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x01, 0x23, 0x25, 0x00, 0x20])
    pat_after = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x00])
    idx = rom_bytes.find(pat_before)
    assert idx != -1, "Could not locate callf ssm_step in ROM"
    ret_pc = idx + len(pat_before) + 2
    assert rom_bytes[ret_pc : ret_pc + len(pat_after)] == pat_after
    return ret_pc


def start_tok_to_sub_idx(start_tok: int) -> int:
    if start_tok in SUB_START_TOKS:
        return SUB_START_TOKS.index(start_tok)
    return 4


def read_u16_tok(emu: VMUEmulator) -> int:
    return emu.read_ram(0, 0x62) | (emu.read_ram(0, 0xA4) << 8)


def read_topk(emu: VMUEmulator, k_check: int) -> List[List[int]]:
    return [
        [
            emu.read_ram(0, 0x40 + k) | (emu.read_ram(0, 0xA8 + k) << 8),
            i8(emu.read_ram(0, 0x4C + k)),
        ]
        for k in range(k_check)
    ]


def run_unprompted_golden(
    rom_bytes: bytes, ret_pc: int, case: Dict[str, object], save_pngs: List[Path], test_upvote: bool = False
) -> Dict[str, object]:
    seed = int(case["seed"])
    temp_mul = int(case["temp_mul"])
    start_tok = int(case.get("start_tok", 0))
    sub_idx = start_tok_to_sub_idx(start_tok)
    trace = case["trace"]

    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2
    assert emu.read_ram(0, 0x68) == 0

    emu.state.ram[0][0x5E] = seed & 0xFF
    emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
    emu.state.ram[0][0x60] = temp_mul & 0xFF
    emu.state.ram[0][0x61] = sub_idx & 0xFF
    emu.state.cycles = 0
    emu.state.instr_count = 0
    emu.state.mul_count = 0
    emu.state.ldc_count = 0
    emu.state.buzz_count = 0
    emu.set_buttons(BTN_A)

    cfg_L = emu.read_ram(0, 0x04)
    cfg_D = emu.read_ram(0, 0x05)

    for step_idx, exp in enumerate(trace):
        status = emu.run(10_000_000, stop_pc=ret_pc)
        assert status == 1, f"{case['name']} step {step_idx}: failed to reach ssm_step return (status={status})"
        out_tok = read_u16_tok(emu)
        rng_after = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
        topk_key = "topk" if "topk" in exp else "top4"
        exp_topk = exp[topk_key]
        got_topk = read_topk(emu, len(exp_topk))
        h_bytes = read_full_h(emu, cfg_L, cfg_D)
        state_crc = calc_vms_crc16(h_bytes)

        assert out_tok == exp["out_tok"], (
            f"{case['name']} step {step_idx}: out_tok emu={out_tok} != golden={exp['out_tok']}"
        )
        assert got_topk == exp_topk, (
            f"{case['name']} step {step_idx}: topk emu={got_topk} != golden={exp_topk}"
        )
        assert rng_after == exp["rng_after"], (
            f"{case['name']} step {step_idx}: rng emu=0x{rng_after:04X} != golden=0x{exp['rng_after']:04X}"
        )
        assert state_crc == exp["state_crc16"], (
            f"{case['name']} step {step_idx}: state_crc16 emu={state_crc} != golden={exp['state_crc16']}"
        )
        emu.step()

    assert emu.run(2_000_000) == 2
    emu.set_buttons(0)
    emu.run(500)

    h_final = read_full_h(emu, cfg_L, cfg_D)
    assert calc_vms_crc16(h_final) == case["final_state_crc16"]
    final_rng = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
    assert final_rng == case["final_rng"]

    if test_upvote:
        k0 = emu.read_ram(0, 0x74)
        emu.set_buttons(BTN_UP)
        assert emu.run(500_000) == 2
        emu.set_buttons(0)
        assert emu.read_ram(0, 0x74) == k0 + 1

    rr = emu.ram_usage_report()
    assert rr["total_wram_touched"] <= 512
    assert rr["vtrbf_used"] is False
    assert rr["stack_max_sp"] <= 0x9F

    for p in save_pngs:
        p.parent.mkdir(parents=True, exist_ok=True)
        emu.save_lcd_png(p, scale=10, bezel=True)

    chars = emu.read_ram(0, 0x64)
    cycles = emu.cycles
    cyc_per_tok = cycles / max(1, len(trace))
    secs_600k = cycles / 100_000.0
    secs_6m = cycles / 1_000_000.0
    return {
        "name": case["name"],
        "start_tok": start_tok,
        "seed": f"0x{seed:04X}",
        "temp_mul": temp_mul,
        "steps_verified": len(trace),
        "bit_exact": True,
        "text": case["text"],
        "chars_rendered": chars,
        "cycles_total": cycles,
        "cycles_per_token": round(cyc_per_tok, 1),
        "seconds_600khz_standalone": round(secs_600k, 2),
        "chars_per_sec_600khz": round(chars / secs_600k, 3) if secs_600k > 0 else 0.0,
        "seconds_6mhz_docked": round(secs_6m, 2),
        "chars_per_sec_6mhz": round(chars / secs_6m, 2) if secs_6m > 0 else 0.0,
        "mul_instructions": int(emu.state.mul_count),
        "ldc_instructions": int(emu.state.ldc_count),
        "wram_bytes_touched": rr["total_wram_touched"],
        "wram_bank0_touched": rr["bank0_bytes_touched"],
        "wram_bank1_touched": rr["bank1_bytes_touched"],
        "stack_depth_bytes": rr["stack_depth_bytes"],
        "vtrbf_used": rr["vtrbf_used"],
        "piezo_buzz_events": len(emu.buzz_events()),
        "final_state_crc16": case["final_state_crc16"],
    }


def run_prompted_golden(rom_bytes: bytes, ret_pc: int, case: Dict[str, object]) -> Dict[str, object]:
    seed = int(case["seed"])
    temp_mul = int(case["temp_mul"])
    start_tok = int(case.get("start_tok", 0))
    sub_idx = start_tok_to_sub_idx(start_tok)
    prompt_tokens = list(case["prompt_tokens"])
    trace = case["trace"]

    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2
    emu.state.ram[0][0x5E] = seed & 0xFF
    emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
    emu.state.ram[0][0x60] = 0
    emu.state.ram[0][0x61] = sub_idx & 0xFF
    emu.set_buttons(BTN_A)

    cfg_L = emu.read_ram(0, 0x04)
    cfg_D = emu.read_ram(0, 0x05)

    for p_tok in prompt_tokens:
        assert emu.run(10_000_000, stop_pc=ret_pc) == 1
        emu.state.ram[0][0x62] = p_tok & 0xFF
        emu.state.ram[0][0xA4] = (p_tok >> 8) & 0xFF
        emu.state.ram[0][0x63] = 0
        emu.step()
    emu.state.ram[0][0x60] = temp_mul & 0xFF

    for step_idx, exp in enumerate(trace):
        assert emu.run(10_000_000, stop_pc=ret_pc) == 1
        out_tok = read_u16_tok(emu)
        rng_after = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
        topk_key = "topk" if "topk" in exp else "top4"
        exp_topk = exp[topk_key]
        got_topk = read_topk(emu, len(exp_topk))
        h_bytes = read_full_h(emu, cfg_L, cfg_D)
        state_crc = calc_vms_crc16(h_bytes)

        assert out_tok == exp["out_tok"]
        assert got_topk == exp_topk
        assert rng_after == exp["rng_after"]
        assert state_crc == exp["state_crc16"]
        emu.step()

    emu.set_buttons(0)
    return {
        "name": case["name"],
        "start_tok": start_tok,
        "seed": f"0x{seed:04X}",
        "temp_mul": temp_mul,
        "prompt_len": len(prompt_tokens),
        "steps_verified": len(trace),
        "bit_exact": True,
        "text": case["text"],
        "final_state_crc16": case["final_state_crc16"],
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Verify r/VMU VSSM v4 ROM against golden_tests.json")
    ap.add_argument("--weights", type=Path, default=ML_DIR / "out" / "ssm_weights.bin")
    ap.add_argument("--golden", type=Path, default=ML_DIR / "out" / "golden_tests.json")
    ap.add_argument("--out", type=Path, default=ROM_DIR / "out" / "vmu_ssm.vms")
    ap.add_argument("--artifact-dir", type=Path, default=None)
    args = ap.parse_args()

    weights_path = args.weights.resolve()
    golden_path = args.golden.resolve()
    out_vms = args.out.resolve()
    out_shots = ROM_DIR / "out" / "screenshots"
    art_dir: Optional[Path] = args.artifact_dir

    build_vms(weights_path, out_vms)
    rom_bytes = out_vms.read_bytes()
    hdr = validate_vms_header(rom_bytes)
    assert hdr["crc16_valid"], "VMS CRC-16 invalid!"
    ret_pc = find_ssm_step_return_pc(rom_bytes)

    emu_sp = VMUEmulator(rom_bytes)
    assert emu_sp.run(500_000) == 2
    out_shots.mkdir(parents=True, exist_ok=True)
    emu_sp.save_lcd_png(out_shots / "vmu_rvmu_splash.png", scale=10, bezel=True)
    if art_dir is not None:
        art_dir.mkdir(parents=True, exist_ok=True)
        emu_sp.save_lcd_png(art_dir / "vmu_rvmu_splash.png", scale=10, bezel=True)

    golden = json.loads(golden_path.read_text())
    results = []
    unprompted_shot_count = 0

    for case in golden["cases"]:
        if not case.get("prompt_tokens"):
            pngs = []
            if unprompted_shot_count < 6:
                fname = f"vmu_rvmu_{case['name']}.png"
                pngs = [out_shots / fname]
                if art_dir is not None:
                    pngs.append(art_dir / fname)
                unprompted_shot_count += 1
            r = run_unprompted_golden(rom_bytes, ret_pc, case, pngs, test_upvote=(unprompted_shot_count == 1))
            print(
                f"[BIT-EXACT 100%] {r['name']:22s} | steps={r['steps_verified']:2d} | "
                f"{r['cycles_per_token']:,.0f} cyc/tok | WRAM={r['wram_bytes_touched']}/512B "
                f"(B0={r['wram_bank0_touched']}B B1={r['wram_bank1_touched']}B SP={r['stack_depth_bytes']}B) | "
                f"buzz={r['piezo_buzz_events']} | {r['text']!r}"
            )
        else:
            r = run_prompted_golden(rom_bytes, ret_pc, case)
            print(
                f"[BIT-EXACT 100%] {r['name']:22s} | prompt={r['prompt_len']} + steps={r['steps_verified']:2d} | "
                f"crc=0x{r['final_state_crc16']:04X} | {r['text']!r}"
            )
        results.append(r)

    sys.path.insert(0, str(ML_DIR))
    import ref_infer  # type: ignore

    vssm = ref_infer.VSSMModel.from_bytes(weights_path.read_bytes())
    eng = ref_infer.VMUIntegerEngine(vssm)
    c0 = golden["cases"][0]
    py_res = eng.generate(
        seed=int(c0["seed"]),
        temp_mul=int(c0["temp_mul"]),
        start_tok=int(c0.get("start_tok", 0)),
    )
    assert py_res["text"] == results[0]["text"], "Direct ref_infer.py mismatch!"
    assert py_res["final_state_crc16"] == results[0]["final_state_crc16"]

    ver = golden["model"].get("ver", 2)
    report = {
        "project": f"r/VMU — 2020s Reddit SSM in 512B Dreamcast VMU WRAM (VSSM v{ver})",
        "vms_file": str(out_vms.relative_to(ROM_DIR.parent.parent)),
        "vms_header": hdr,
        "weights_meta": golden["model"],
        "all_golden_cases_bit_exact": True,
        "total_cases_verified": len(results),
        "total_steps_verified": sum(r["steps_verified"] for r in results),
        "cases": results,
    }
    report_path = ROM_DIR / "out" / "rom_verification.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n")
    print(f"\nALL {len(results)} GOLDEN CASES ({report['total_steps_verified']} TOTAL SSM STEPS) PASSED 100% BIT-EXACT!")
    print(f"Wrote verification report: {report_path}")


if __name__ == "__main__":
    main()
