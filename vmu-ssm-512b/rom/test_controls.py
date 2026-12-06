"""End-to-end tests for `r/VMU` VSSM v2:
- Boot splash screen (ROM_STATUS == 0)
- All P3 controls: A (generate), B (cycle subreddit 0..4), Up (Upvote! karma+1 + 2-tone chirp),
  Down (cycle temp 2->4->1->0->2), Left/Right (seed -1/+1), MODE (return to splash)
- Backward-compatibility check on v1 shape (L=2, D=64, D_ff=48, V=128, tok_bytes=4, top_k=4)
"""

from __future__ import annotations

from pathlib import Path

from build_rom import build_vms
from verify_bitexact import (
    SUB_START_TOKS,
    RefSSM,
    make_synthetic_v2_weights,
    read_full_h,
    verify_v2,
)
from vmu_emu import (
    BTN_A,
    BTN_B,
    BTN_DOWN,
    BTN_LEFT,
    BTN_MODE,
    BTN_RIGHT,
    BTN_UP,
    VMUEmulator,
)

ROM_DIR = Path(__file__).resolve().parent


def test_rvmu_interactive_controls():
    w_path = ROM_DIR / "build" / "smoke_v2_ctrl_weights.bin"
    vms_path = ROM_DIR / "build" / "smoke_v2_ctrl.vms"
    w_path.parent.mkdir(exist_ok=True)
    w_path.write_bytes(make_synthetic_v2_weights(L=3, D=64, D_ff=48, V=128, tok_bytes=6, top_k=12))
    build_vms(w_path, vms_path)
    rom = vms_path.read_bytes()
    ref = RefSSM(w_path.read_bytes())

    emu = VMUEmulator(rom)
    # 1. Cold boot -> displays r/VMU Boot Splash & halts in ROM_STATUS=0
    assert emu.run(500_000) == 2
    assert emu.read_ram(0, 0x68) == 0  # ROM_STATUS == splash
    assert (emu.read_ram(0, 0x5E) | (emu.read_ram(0, 0x5F) << 8)) == 0x1998
    assert emu.read_ram(0, 0x60) == 2  # temp_mul = BAL
    assert emu.read_ram(0, 0x61) == 0  # sub = r/ASKRED

    def press_and_verify_post(btn: int, exp_seed: int, exp_temp: int, exp_sub: int):
        emu.set_buttons(btn)
        assert emu.run(80_000_000) == 2
        emu.set_buttons(0)
        emu.run(500)
        assert emu.read_ram(0, 0x68) == 2  # ROM_STATUS == post_idle
        got_seed = emu.read_ram(0, 0x5E) | (emu.read_ram(0, 0x5F) << 8)
        got_temp = emu.read_ram(0, 0x60)
        got_sub = emu.read_ram(0, 0x61)
        assert got_seed == exp_seed, f"Seed {got_seed:#x} != {exp_seed:#x}"
        assert got_temp == exp_temp, f"Temp {got_temp} != {exp_temp}"
        assert got_sub == exp_sub, f"Sub {got_sub} != {exp_sub}"

        ref_out = ref.generate(seed=exp_seed, temp_mul=exp_temp, start_tok=SUB_START_TOKS[exp_sub])
        assert read_full_h(emu, ref.L, ref.D) == ref_out["final_h"]
        assert emu.read_ram(0, 0x63) == len(ref_out["tokens"])

    # A from splash -> generates first post at default seed $1998, temp=2, sub=0 (r/ASKRED)
    press_and_verify_post(BTN_A, 0x1998, 2, 0)
    # A again -> seed + 1 ($1999)
    press_and_verify_post(BTN_A, 0x1999, 2, 0)
    # Up -> UPVOTE! Increments KARMA_VAL by +1, fires ascending 2-tone chirp, does NOT regenerate!
    karma_before = emu.read_ram(0, 0x74)
    h_before = read_full_h(emu, ref.L, ref.D)
    buzz_before = len(emu.buzz_events())
    emu.set_buttons(BTN_UP)
    assert emu.run(500_000) == 2
    emu.set_buttons(0)
    emu.run(500)
    assert emu.read_ram(0, 0x74) == karma_before + 1
    assert read_full_h(emu, ref.L, ref.D) == h_before  # did not re-run SSM!
    assert len(emu.buzz_events()) >= buzz_before + 4   # 2-tone upvote chirp (2 on + 2 off)
    # B -> cycle subreddit 0 -> 1 (r/AITA), 1 -> 2 (r/ELI5), 2 -> 3 (r/DADJOK), 3 -> 4 (r/ALL), 4 -> 0
    press_and_verify_post(BTN_B, 0x1999, 2, 1)
    press_and_verify_post(BTN_B, 0x1999, 2, 2)
    press_and_verify_post(BTN_B, 0x1999, 2, 3)
    press_and_verify_post(BTN_B, 0x1999, 2, 4)
    press_and_verify_post(BTN_B, 0x1999, 2, 0)
    # Down -> cycle temp 2 -> 4 -> 1 -> 0 -> 2
    press_and_verify_post(BTN_DOWN, 0x1999, 4, 0)
    press_and_verify_post(BTN_DOWN, 0x1999, 1, 0)
    press_and_verify_post(BTN_DOWN, 0x1999, 0, 0)
    press_and_verify_post(BTN_DOWN, 0x1999, 2, 0)
    # Left / Right -> seed -1 / +1
    press_and_verify_post(BTN_LEFT, 0x1998, 2, 0)
    press_and_verify_post(BTN_RIGHT, 0x1999, 2, 0)
    # MODE -> return cleanly to r/VMU Boot Splash
    emu.set_buttons(BTN_MODE)
    assert emu.run(500_000) == 2
    emu.set_buttons(0)
    assert emu.read_ram(0, 0x68) == 0
    print("[PASS] All r/VMU P3 controls (Splash, A, B subs, Up Upvote!, Down temp, L/R seed, MODE) verified bit-exact!")


def test_v1_and_v2_shapes():
    for L, D, D_ff, V, tb, tk in [
        (3, 64, 48, 255, 6, 12),
        (2, 64, 48, 128, 4, 4),
    ]:
        w = ROM_DIR / "build" / f"shape_v2_L{L}_V{V}.bin"
        v = ROM_DIR / "build" / f"shape_v2_L{L}_V{V}.vms"
        w.write_bytes(make_synthetic_v2_weights(L=L, D=D, D_ff=D_ff, V=V, tok_bytes=tb, top_k=tk))
        verify_v2(w, v, [(0x1998, 2, 0), (0x0042, 0, 4)], screenshot_dir=None)
        print(f"[PASS] Shape (L={L}, D={D}, D_ff={D_ff}, V={V}, tb={tb}, top_k={tk}) bit-exact!")


if __name__ == "__main__":
    test_rvmu_interactive_controls()
    test_v1_and_v2_shapes()
    print("ALL V2 CONTROL & SHAPE TESTS PASSED!")
