"""Verify the real assembled `CAT512` VCAT v1 `.vms` binary on the cycle-accurate
Sanyo LC8670 emulator against ALL golden test cases (`synthetic_golden.json` or `golden_tests.json`).

Checks EVERY SINGLE TILE STEP (p = 0..23) for 100% bit-exact agreement on:
  - out_tok (u8 tile ID 0..255)
  - top12 (all 12 (tile_id, logit) pairs)
  - rng_after (16-bit Galois LFSR state)
  - state_crc16 (CRC-16 of the 192-byte 3-layer hidden state h[0..2] across Bank 1 & Bank 0)
  - final 192-byte LCD framebuffer SHA-256 (`lcd_sha256`)!
  - Interactive P3 buttons (A, B, Up HUD toggle ON + OFF restoring exact lcd_sha256,
    Down temp cycle, Left/Right seed step, MODE splash return)
  - Strictly <= 512B WRAM audit (0B VTRBF, stack depth <= 32B) & valid VMS CRC-16.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List

from build_rom import build_vms
from vmu_emu import (
    BTN_A,
    BTN_B,
    BTN_DOWN,
    BTN_LEFT,
    BTN_MODE,
    BTN_RIGHT,
    BTN_UP,
    VMUEmulator,
    calc_vms_crc16,
    validate_vms_header,
)

ROM_DIR = Path(__file__).resolve().parent
ML_DIR = ROM_DIR.parent / "ml"
BRAIN_DIR = Path("/Users/dcower/.gemini/antigravity/brain/778a7f81-c4e9-4066-a88f-2ab4b3c23601")


def i8(x: int) -> int:
    return x - 256 if x >= 128 else x


def find_ssm_step_return_pc(rom_bytes: bytes) -> int:
    """Locate exact return PC of `callf ssm_step` inside `run_generation`."""
    # mov #$02, XBNK ($125) ; mov #$01, $184 ; mov #$00, XBNK ($125) ; callf ssm_step
    pat_before = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x01, 0x23, 0x25, 0x00, 0x20])
    pat_after = bytes([0x23, 0x25, 0x02, 0x23, 0x84, 0x00])
    idx = rom_bytes.find(pat_before)
    assert idx != -1, "Could not locate `callf ssm_step` in ROM"
    ret_pc = idx + len(pat_before) + 2
    assert rom_bytes[ret_pc : ret_pc + len(pat_after)] == pat_after, (
        f"Unexpected bytes after callf ssm_step at 0x{ret_pc:04X}"
    )
    return ret_pc


def read_full_h(emu: VMUEmulator, L: int, D: int) -> bytes:
    """Read persistent 192B hidden state h[0..L-1] (Bank 1 h[0], h[1] + Bank 0 $C0 h[2])."""
    out = bytearray()
    b1_h0 = emu.read_ram(0, 0x0C)
    b1_h1 = emu.read_ram(0, 0x0D)
    if L >= 1:
        out.extend(emu.read_ram_slice(1, b1_h0, D))
    if L >= 2:
        out.extend(emu.read_ram_slice(1, b1_h1, D))
    if L >= 3:
        out.extend(emu.read_ram_slice(0, 0xC0, D))
    return bytes(out)


def read_top12(emu: VMUEmulator, k_check: int = 12) -> List[List[int]]:
    return [
        [emu.read_ram(0, 0x40 + k), i8(emu.read_ram(0, 0x4C + k))]
        for k in range(k_check)
    ]


def verify_case(
    rom_bytes: bytes,
    ret_pc: int,
    case: Dict[str, object],
    idx: int,
    save_pngs: List[Path],
    test_hud: bool = False,
) -> Dict[str, object]:
    seed = int(case["seed"])
    temp_mul = int(case["temp_mul"])
    start_tok = int(case["start_tok"])
    coat_idx = start_tok - 256
    assert 0 <= coat_idx <= 5, f"Unexpected start_tok={start_tok}"
    trace = case["trace"]
    name = str(case.get("name", f"{case.get('coat', 'CAT').lower()}_s{seed:04x}_t{temp_mul}"))

    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2, "Failed to reach idle HALT after boot splash"
    assert emu.read_ram(0, 0x68) == 0, "Expected ROM_STATUS=0 on boot splash"

    emu.state.ram[0][0x5E] = seed & 0xFF
    emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
    emu.state.ram[0][0x60] = temp_mul & 0xFF
    emu.state.ram[0][0x61] = coat_idx & 0xFF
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
        assert status == 1, f"{name} step {step_idx}: failed to reach ssm_step return (status={status})"
        out_tok = emu.read_ram(0, 0x62)
        out_tok_h = emu.read_ram(0, 0xA4)
        assert out_tok_h == 0, f"{name} step {step_idx}: expected CUR_TOK_H=0, got {out_tok_h}"

        rng_after = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
        exp_topk = exp["top12"]
        got_topk = read_top12(emu, len(exp_topk))
        h_bytes = read_full_h(emu, cfg_L, cfg_D)
        state_crc = calc_vms_crc16(h_bytes)

        assert out_tok == exp["out_tok"], (
            f"{name} step {step_idx}: out_tok emu={out_tok} != golden={exp['out_tok']}"
        )
        assert got_topk == exp_topk, (
            f"{name} step {step_idx}: top12 emu={got_topk} != golden={exp_topk}"
        )
        assert rng_after == exp["rng_after"], (
            f"{name} step {step_idx}: rng emu=0x{rng_after:04X} != golden=0x{exp['rng_after']:04X}"
        )
        assert state_crc == exp["state_crc16"], (
            f"{name} step {step_idx}: state_crc16 emu={state_crc} != golden={exp['state_crc16']}"
        )
        emu.step()

    # Let final tile blit + completion chime run cleanly to idle HALT
    assert emu.run(2_000_000) == 2, f"{name}: did not return to idle HALT"
    emu.set_buttons(0)
    emu.run(500)

    assert emu.read_ram(0, 0x68) == 2, "Expected ROM_STATUS=2 after generation"

    h_final = read_full_h(emu, cfg_L, cfg_D)
    assert calc_vms_crc16(h_final) == case["final_state_crc16"], "final_state_crc16 mismatch"
    final_rng = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
    assert final_rng == case["final_rng"], "final_rng mismatch"

    got_lcd_sha = emu.get_lcd_sha256()
    exp_lcd_sha = str(case["lcd_sha256"])
    assert got_lcd_sha == exp_lcd_sha, (
        f"{name}: lcd_sha256 emu={got_lcd_sha} != golden={exp_lcd_sha}"
    )

    for p in save_pngs:
        p.parent.mkdir(parents=True, exist_ok=True)
        emu.save_lcd_png(p, scale=10, bezel=True)

    # Optionally test `Up` HUD overlay toggle ON -> verify LCD changes -> toggle OFF -> verify 100% exact lcd_sha256 restored!
    if test_hud:
        emu.set_buttons(BTN_UP)
        assert emu.run(500_000) == 2
        emu.set_buttons(0)
        emu.run(500)
        assert emu.read_ram(0, 0x74) == 1, "HUD_ON should be 1 after Up press"
        assert emu.get_lcd_sha256() != exp_lcd_sha, "HUD overlay should visibly change top row"
        emu.save_lcd_png(BRAIN_DIR / "scratch" / "hud_overlay_test.png", scale=10, bezel=True)

        emu.set_buttons(BTN_UP)
        assert emu.run(500_000) == 2
        emu.set_buttons(0)
        emu.run(500)
        assert emu.read_ram(0, 0x74) == 0, "HUD_ON should be 0 after second Up press"
        assert emu.get_lcd_sha256() == exp_lcd_sha, (
            "Restoring top tiles after HUD toggle OFF did NOT match exact original lcd_sha256!"
        )

    rr = emu.ram_usage_report()
    assert rr["total_wram_touched"] <= 512, f"WRAM exceeded 512B: {rr['total_wram_touched']}"
    assert rr["vtrbf_used"] is False, "VTRBF was touched!"
    assert rr["stack_max_sp"] <= 0x9F, f"Stack overflowed $9F: 0x{rr['stack_max_sp']:02X}"

    cycles = emu.cycles
    cyc_per_tile = cycles / max(1, len(trace))
    secs_600k = cycles / 100_000.0
    secs_6m = cycles / 1_000_000.0
    return {
        "name": name,
        "coat": case.get("coat", ""),
        "start_tok": start_tok,
        "seed": f"0x{seed:04X}",
        "temp_mul": temp_mul,
        "tiles": case["tiles"],
        "steps_verified": len(trace),
        "bit_exact": True,
        "lcd_sha256": got_lcd_sha,
        "cycles_total": cycles,
        "cycles_per_tile": round(cyc_per_tile, 1),
        "seconds_600khz_standalone": round(secs_600k, 2),
        "seconds_6mhz_docked": round(secs_6m, 2),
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


def verify_all_controls(rom_bytes: bytes) -> None:
    """Smoke-test all interactive P3 buttons (A, B, Down, Left, Right, Up, MODE)."""
    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2
    assert emu.read_ram(0, 0x68) == 0  # splash
    assert emu.read_ram(0, 0x61) == 0  # COAT_IDX = 0 (ANY)
    assert emu.read_ram(0, 0x60) == 2  # TEMP_MUL = 2 (BAL)
    splash_sha = emu.get_lcd_sha256()

    def press(btn: int, max_cyc: int = 90_000_000) -> None:
        emu.set_buttons(btn)
        st = emu.run(max_cyc)
        assert st == 2, f"Button 0x{btn:02X} did not return to HALT (st={st})"
        emu.set_buttons(0)
        emu.run(500)

    # Press B -> coat advances 0 -> 1 (WHITE) and generates
    press(BTN_B)
    assert emu.read_ram(0, 0x61) == 1
    assert emu.read_ram(0, 0x68) == 2
    cat1_sha = emu.get_lcd_sha256()

    # Press Up -> HUD ON, Press Up -> HUD OFF restores exact cat1_sha
    press(BTN_UP, 500_000)
    assert emu.read_ram(0, 0x74) == 1
    press(BTN_UP, 500_000)
    assert emu.read_ram(0, 0x74) == 0
    assert emu.get_lcd_sha256() == cat1_sha

    # Press Down -> temp 2 -> 4 (CALM)
    press(BTN_DOWN)
    assert emu.read_ram(0, 0x60) == 4

    # Press Right -> seed $1998 -> $1999; Press Left -> back to $1998
    press(BTN_RIGHT)
    assert (emu.read_ram(0, 0x5E) | (emu.read_ram(0, 0x5F) << 8)) == 0x1999
    press(BTN_LEFT)
    assert (emu.read_ram(0, 0x5E) | (emu.read_ram(0, 0x5F) << 8)) == 0x1998

    # Press MODE -> back to exact boot splash
    press(BTN_MODE, 500_000)
    assert emu.read_ram(0, 0x68) == 0
    assert emu.get_lcd_sha256() == splash_sha

    rr = emu.ram_usage_report()
    assert rr["total_wram_touched"] <= 512
    assert rr["vtrbf_used"] is False
    print(
        f"[OK] Interactive controls verified (A/B/Up/Down/L/R/MODE): "
        f"WRAM={rr['total_wram_touched']}/512B (B0={rr['bank0_bytes_touched']}B, "
        f"B1={rr['bank1_bytes_touched']}B, SP={rr['stack_depth_bytes']}B, VTRBF=0B)"
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, default=ML_DIR / "out" / "vmu_cats.bin")
    ap.add_argument("--golden", type=Path, default=ML_DIR / "out" / "golden_tests.json")
    ap.add_argument("--out", type=Path, default=ROM_DIR / "out" / "vmu_cats.vms")
    ap.add_argument("--report", type=Path, default=ROM_DIR / "out" / "rom_verification.json")
    ap.add_argument("--save-shots", action="store_true", help="Save splash + cat screenshots")
    args = ap.parse_args()

    build_vms(args.weights, args.out)
    rom_bytes = args.out.read_bytes()
    hdr = validate_vms_header(rom_bytes)
    assert hdr["crc16_valid"], "VMS CRC-16 invalid!"
    ret_pc = find_ssm_step_return_pc(rom_bytes)

    out_shots = ROM_DIR / "out" / "screenshots"
    emu_sp = VMUEmulator(rom_bytes)
    assert emu_sp.run(500_000) == 2
    if args.save_shots:
        out_shots.mkdir(parents=True, exist_ok=True)
        BRAIN_DIR.mkdir(parents=True, exist_ok=True)
        emu_sp.save_lcd_png(out_shots / "vmu_cats_splash.png", scale=10, bezel=True)
        emu_sp.save_lcd_png(BRAIN_DIR / "vmu_cats_splash.png", scale=10, bezel=True)

    golden = json.loads(args.golden.read_text())
    results = []

    for idx, case in enumerate(golden["cases"]):
        pngs: List[Path] = []
        if args.save_shots and idx < 6:
            coat_slug = str(case.get("coat", f"c{idx}")).lower()
            fname = f"vmu_cat_{idx}_{coat_slug}.png"
            pngs = [out_shots / fname, BRAIN_DIR / fname]
        r = verify_case(rom_bytes, ret_pc, case, idx, pngs, test_hud=(idx == 0))
        print(
            f"[BIT-EXACT 100%] {r['name']:22s} | {r['coat']:6s} | steps={r['steps_verified']:2d} | "
            f"{r['cycles_per_tile']:,.0f} cyc/tile ({r['seconds_6mhz_docked']:.2f}s @6MHz, "
            f"{r['seconds_600khz_standalone']:.1f}s @600kHz) | "
            f"WRAM={r['wram_bytes_touched']}/512B (B0={r['wram_bank0_touched']}B "
            f"B1={r['wram_bank1_touched']}B SP={r['stack_depth_bytes']}B) | "
            f"lcd={r['lcd_sha256'][:12]}"
        )
        results.append(r)

    verify_all_controls(rom_bytes)

    # Cross-check directly against Python ref_infer.py
    sys.path.insert(0, str(ML_DIR))
    import ref_infer  # type: ignore

    model = ref_infer.VCATModel.from_bytes(args.weights.read_bytes())
    eng = ref_infer.VCATIntegerEngine(model)
    c0 = golden["cases"][0]
    py_res = eng.generate(
        seed=int(c0["seed"]),
        temp_mul=int(c0["temp_mul"]),
        start_tok=int(c0["start_tok"]),
    )
    assert py_res["lcd_sha256"] == results[0]["lcd_sha256"], "Direct ref_infer.py lcd_sha256 mismatch!"
    assert py_res["final_state_crc16"] == results[0]["final_state_crc16"]

    report = {
        "project": "CAT512 — 1998 Dreamcast VMU 512-Byte Persian Cat Generator (VCAT v1)",
        "vms_file": str(args.out.relative_to(ROM_DIR.parent.parent)),
        "vms_header": hdr,
        "weights_meta": {k: v for k, v in golden.items() if k != "cases"},
        "all_golden_cases_bit_exact": True,
        "total_cases_verified": len(results),
        "total_steps_verified": sum(r["steps_verified"] for r in results),
        "cases": results,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(
        f"\nALL {len(results)} GOLDEN CASES ({report['total_steps_verified']} TOTAL TILE STEPS) "
        f"PASSED 100% BIT-EXACT (including 192B lcd_sha256)!"
    )


if __name__ == "__main__":
    main()
