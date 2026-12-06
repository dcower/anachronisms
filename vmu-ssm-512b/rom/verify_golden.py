"""Verify the real assembled `vmu_ssm.vms` binary on the cycle-accurate Sanyo LC8670
emulator against ALL golden test cases in `vmu-ssm-512b/ml/out/golden_tests.json`.

Checks EVERY SINGLE STEP for 100% bit-exact agreement on:
  - out_tok (generated token ID)
  - top4 (all 4 candidate (token, logit) pairs)
  - rng_after (16-bit Galois LFSR state)
  - state_crc16 (CRC-16 of the 128-byte Bank 1 hidden state h[0..L-1])
  - full end-to-end ROM execution, WRAM <= 512B audit (0B VTRBF), VMS CRC-16,
    cycle count / chars-per-sec @ 600 kHz standalone & 6 MHz docked, and piezo blips.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Dict, List

from build_rom import build_vms
from vmu_emu import BTN_A, VMUEmulator, calc_vms_crc16, validate_vms_header

ROM_DIR = Path(__file__).resolve().parent
ML_DIR = ROM_DIR.parent / "ml"
BRAIN_DIR = Path("/Users/dcower/.gemini/antigravity/brain/59043daa-e6d8-4ddb-99c8-00dfd857a761")


def i8(x: int) -> int:
    return x - 256 if x >= 128 else x


def find_ssm_step_return_pc(rom_bytes: bytes) -> int:
    """Locate the exact PC immediately after `callf ssm_step` inside `run_generation`.
    In vmu_ssm.asm, `run_generation` writes $01 to $184 (FLASH icon ON), calls `ssm_step`,
    then writes $00 to $184 (FLASH icon OFF):
        mov #$02, XBNK   -> 23 25 02
        mov #$01, $184   -> 23 84 01
        mov #$00, XBNK   -> 23 25 00
        callf ssm_step   -> 20 hi lo
        <return_pc>:
        mov #$02, XBNK   -> 23 25 02
        mov #$00, $184   -> 23 84 00
    """
    pat_before = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x01, 0x23, 0x25, 0x00, 0x20])
    pat_after = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x00])
    idx = rom_bytes.find(pat_before)
    assert idx != -1, "Could not locate callf ssm_step in ROM"
    ret_pc = idx + len(pat_before) + 2
    assert rom_bytes[ret_pc : ret_pc + len(pat_after)] == pat_after, "Unexpected bytes after callf ssm_step"
    return ret_pc


def run_unprompted_golden(
    rom_bytes: bytes, ret_pc: int, case: Dict[str, object], save_pngs: List[Path]
) -> Dict[str, object]:
    seed = int(case["seed"])
    temp_mul = int(case["temp_mul"])
    trace = case["trace"]

    emu = VMUEmulator(rom_bytes)
    if seed == 0x1998 and temp_mul == 2:
        # True cold-boot run with zero RAM edits!
        pass
    else:
        # Let ROM boot through initial header load & first generation, then trigger via Button A
        assert emu.run(40_000_000) == 2
        prev_seed = (seed - 1) & 0xFFFF
        emu.state.ram[0][0x52] = prev_seed & 0xFF
        emu.state.ram[0][0x53] = (prev_seed >> 8) & 0xFF
        emu.state.ram[0][0x54] = temp_mul & 0xFF
        emu.state.cycles = 0
        emu.state.instr_count = 0
        emu.state.mul_count = 0
        emu.state.ldc_count = 0
        emu.state.buzz_count = 0
        emu.set_buttons(BTN_A)

    cfg_L = 2
    cfg_D = 64
    b1_h0 = 0x10

    for step_idx, exp in enumerate(trace):
        status = emu.run(5_000_000, stop_pc=ret_pc)
        assert status == 1, f"{case['name']} step {step_idx}: failed to reach ssm_step return (status={status})"
        if step_idx == 0:
            cfg_L = emu.read_ram(0, 0x04)
            cfg_D = emu.read_ram(0, 0x05)
            b1_h0 = emu.read_ram(0, 0x0A)

        out_tok = emu.read_ram(0, 0x55)
        rng_after = emu.read_ram(0, 0x50) | (emu.read_ram(0, 0x51) << 8)
        top4 = [[emu.read_ram(0, 0x40 + k), i8(emu.read_ram(0, 0x44 + k))] for k in range(4)]
        h_bytes = emu.read_ram_slice(1, b1_h0, cfg_L * cfg_D)
        state_crc = calc_vms_crc16(h_bytes)

        assert out_tok == exp["out_tok"], (
            f"{case['name']} step {step_idx}: out_tok emu={out_tok} != golden={exp['out_tok']}"
        )
        assert top4 == exp["top4"], (
            f"{case['name']} step {step_idx}: top4 emu={top4} != golden={exp['top4']}"
        )
        assert rng_after == exp["rng_after"], (
            f"{case['name']} step {step_idx}: rng emu=0x{rng_after:04X} != golden=0x{exp['rng_after']:04X}"
        )
        assert state_crc == exp["state_crc16"], (
            f"{case['name']} step {step_idx}: state_crc16 emu={state_crc} != golden={exp['state_crc16']}"
        )
        # Advance 1 instruction past stop_pc so next run doesn't immediately stop
        emu.step()

    # Let ROM finish rendering final token + completion chime + idle HALT
    assert emu.run(1_000_000) == 2
    emu.set_buttons(0)

    h_final = emu.read_ram_slice(1, b1_h0, cfg_L * cfg_D)
    assert calc_vms_crc16(h_final) == case["final_state_crc16"]
    final_rng = emu.read_ram(0, 0x50) | (emu.read_ram(0, 0x51) << 8)
    assert final_rng == case["final_rng"]

    rr = emu.ram_usage_report()
    assert rr["total_wram_touched"] <= 512
    assert rr["vtrbf_used"] is False
    assert rr["stack_max_sp"] <= 0xBF

    for p in save_pngs:
        p.parent.mkdir(parents=True, exist_ok=True)
        emu.save_lcd_png(p, scale=10, bezel=True)

    chars = emu.read_ram(0, 0x57)
    cycles = emu.cycles
    cyc_per_tok = cycles / max(1, len(trace))
    secs_600k = cycles / 100_000.0
    secs_6m = cycles / 1_000_000.0
    return {
        "name": case["name"],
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
    """Verify held-out prompt continuation case step-by-step using the ROM's real `ssm_step`."""
    seed = int(case["seed"])
    temp_mul = int(case["temp_mul"])
    prompt_tokens = list(case["prompt_tokens"])
    trace = case["trace"]

    emu = VMUEmulator(rom_bytes)
    # Boot cleanly and wait for idle
    assert emu.run(40_000_000) == 2
    # Start a new generation with TEMP_MUL=0 (greedy during prompt teacher-forcing)
    prev_seed = (seed - 1) & 0xFFFF
    emu.state.ram[0][0x52] = prev_seed & 0xFF
    emu.state.ram[0][0x53] = (prev_seed >> 8) & 0xFF
    emu.state.ram[0][0x54] = 0
    emu.state.cycles = 0
    emu.state.mul_count = 0
    emu.state.ldc_count = 0
    emu.set_buttons(BTN_A)

    cfg_L = emu.read_ram(0, 0x04)
    cfg_D = emu.read_ram(0, 0x05)
    b1_h0 = emu.read_ram(0, 0x0A)

    # Feed <BOS> (0) + prompt_tokens[:-1] teacher-forced into the ROM's real ssm_step
    for p_tok in prompt_tokens:
        assert emu.run(5_000_000, stop_pc=ret_pc) == 1
        # Override CUR_TOK with prompt token so ROM advances hidden state on prompt
        emu.state.ram[0][0x55] = p_tok & 0xFF
        # Keep GEN_STEP at 0 during prompt ingestion so screen/step counter starts clean
        emu.state.ram[0][0x56] = 0
        emu.step()
    # Now enable case's temp_mul right before the last prompt token triggers step 0!
    emu.state.ram[0][0x54] = temp_mul & 0xFF

    for step_idx, exp in enumerate(trace):
        assert emu.run(5_000_000, stop_pc=ret_pc) == 1
        out_tok = emu.read_ram(0, 0x55)
        rng_after = emu.read_ram(0, 0x50) | (emu.read_ram(0, 0x51) << 8)
        top4 = [[emu.read_ram(0, 0x40 + k), i8(emu.read_ram(0, 0x44 + k))] for k in range(4)]
        h_bytes = emu.read_ram_slice(1, b1_h0, cfg_L * cfg_D)
        state_crc = calc_vms_crc16(h_bytes)

        assert out_tok == exp["out_tok"], (
            f"{case['name']} step {step_idx}: out_tok emu={out_tok} != golden={exp['out_tok']}"
        )
        assert top4 == exp["top4"], (
            f"{case['name']} step {step_idx}: top4 emu={top4} != golden={exp['top4']}"
        )
        assert rng_after == exp["rng_after"], (
            f"{case['name']} step {step_idx}: rng emu={rng_after} != golden={exp['rng_after']}"
        )
        assert state_crc == exp["state_crc16"], (
            f"{case['name']} step {step_idx}: state_crc16 emu={state_crc} != golden={exp['state_crc16']}"
        )
        emu.step()

    emu.set_buttons(0)
    return {
        "name": case["name"],
        "seed": f"0x{seed:04X}",
        "temp_mul": temp_mul,
        "prompt_len": len(prompt_tokens),
        "steps_verified": len(trace),
        "bit_exact": True,
        "text": case["text"],
        "final_state_crc16": case["final_state_crc16"],
    }


def main() -> None:
    weights_path = ML_DIR / "out" / "ssm_weights.bin"
    golden_path = ML_DIR / "out" / "golden_tests.json"
    out_vms = ROM_DIR / "out" / "vmu_ssm.vms"
    out_shots = ROM_DIR / "out" / "screenshots"

    build_vms(weights_path, out_vms)
    rom_bytes = out_vms.read_bytes()
    hdr = validate_vms_header(rom_bytes)
    assert hdr["crc16_valid"], "VMS CRC-16 invalid!"
    ret_pc = find_ssm_step_return_pc(rom_bytes)

    golden = json.loads(golden_path.read_text())
    results = []
    screenshot_cases = {"balanced_1998", "balanced_dc01", "low_temp_cafe", "wild_temp_0042"}

    for case in golden["cases"]:
        if not case["prompt_tokens"]:
            pngs = []
            if case["name"] in screenshot_cases:
                fname = f"vmu_{case['name']}.png"
                pngs = [out_shots / fname, BRAIN_DIR / fname]
            r = run_unprompted_golden(rom_bytes, ret_pc, case, pngs)
            print(
                f"[BIT-EXACT 100%] {r['name']:20s} | steps={r['steps_verified']:2d} | "
                f"{r['cycles_per_token']:,.0f} cyc/tok | WRAM={r['wram_bytes_touched']}/512B "
                f"(B0={r['wram_bank0_touched']}B B1={r['wram_bank1_touched']}B SP={r['stack_depth_bytes']}B) | "
                f"buzz={r['piezo_buzz_events']} | {r['text']!r}"
            )
        else:
            r = run_prompted_golden(rom_bytes, ret_pc, case)
            print(
                f"[BIT-EXACT 100%] {r['name']:20s} | prompt={r['prompt_len']} + steps={r['steps_verified']:2d} | "
                f"crc=0x{r['final_state_crc16']:04X} | {r['text']!r}"
            )
        results.append(r)

    # Cross-check direct import of @vmu-ml's ref_infer.py on seed=0x1998!
    sys.path.insert(0, str(ML_DIR))
    import ref_infer  # type: ignore

    vssm = ref_infer.VSSMModel.from_bytes(weights_path.read_bytes())
    eng = ref_infer.VMUIntegerEngine(vssm)
    py_res = eng.generate(seed=0x1998, temp_mul=2)
    assert py_res["text"] == results[1]["text"], "Direct ref_infer.py mismatch!"
    assert py_res["final_state_crc16"] == results[1]["final_state_crc16"]

    report = {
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
