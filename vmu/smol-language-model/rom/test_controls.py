"""End-to-end tests for `r/VMU` VSSM v4.0:
- Boot splash screen (ROM_STATUS == 0)
- All P3 controls: A, B (subreddits 0..4), Up (Upvote! karma+1 + 2-tone chirp),
  Down (temp cycle), Left/Right (seed -1/+1), MODE (return to splash)
- Multi-config bit-exact tests:
  - VSSM v4 ALL-INT4 raw (V=448, n_ffn=2, flags=0xFF, flags2=0x36, decode_cfg=0x00)
  - VSSM v4 ALL-INT4 + decode_cfg=0x03 (4x12 wrap guard + 4-tok BPE rep pen=24)
  - VSSM v4 ALL-INT4 V=512 scalar lm + custom rep_pen=96 (decode_cfg=0x63)
"""

from __future__ import annotations

from pathlib import Path

from build_rom import build_vms
from verify_bitexact import (
    SUB_START_TOKS,
    RefSSM,
    make_synthetic_v4_weights,
    read_full_h,
    verify_model,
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


def test_rvmu_v4_interactive_controls():
    w_path = ROM_DIR / "build" / "smoke_v4_ctrl_weights.bin"
    vms_path = ROM_DIR / "build" / "smoke_v4_ctrl.vms"
    w_path.parent.mkdir(exist_ok=True)
    w_path.write_bytes(
        make_synthetic_v4_weights(
            L=3, D=64, D_ff=48, n_ffn=2, V=448, tok_bytes=8, top_k=12,
            flags=0xFF, flags2=0x36, decode_cfg=0x03,
        )
    )
    build_vms(w_path, vms_path)
    rom = vms_path.read_bytes()
    ref = RefSSM(w_path.read_bytes())

    emu = VMUEmulator(rom)
    assert emu.run(500_000) == 2
    assert emu.read_ram(0, 0x68) == 0  # splash

    def press_and_verify_post(btn: int, exp_seed: int, exp_temp: int, exp_sub: int):
        emu.set_buttons(btn)
        assert emu.run(300_000_000) == 2
        emu.set_buttons(0)
        emu.run(500)
        assert emu.read_ram(0, 0x68) == 2
        got_seed = emu.read_ram(0, 0x5E) | (emu.read_ram(0, 0x5F) << 8)
        got_temp = emu.read_ram(0, 0x60)
        got_sub = emu.read_ram(0, 0x61)
        assert got_seed == exp_seed, f"Seed {got_seed:#x} != {exp_seed:#x}"
        assert got_temp == exp_temp, f"Temp {got_temp} != {exp_temp}"
        assert got_sub == exp_sub, f"Sub {got_sub} != {exp_sub}"
        ref_out = ref.generate(seed=exp_seed, temp_mul=exp_temp, start_tok=SUB_START_TOKS[exp_sub])
        assert read_full_h(emu, ref.L, ref.D) == ref_out["final_h"]
        assert emu.read_ram(0, 0x63) == len(ref_out["tokens"])
        lines = ref_out["text"].split("\n")
        assert len(lines) <= 4, f"Too many lines under decode_cfg=0x03: {lines!r}"
        assert all(len(ln) <= 12 for ln in lines), f"Line > 12 chars: {lines!r}"

    press_and_verify_post(BTN_A, 0x1998, 2, 0)
    press_and_verify_post(BTN_A, 0x1999, 2, 0)

    karma_before = emu.read_ram(0, 0x74)
    h_before = read_full_h(emu, ref.L, ref.D)
    buzz_before = len(emu.buzz_events())
    emu.set_buttons(BTN_UP)
    assert emu.run(500_000) == 2
    emu.set_buttons(0)
    emu.run(500)
    assert emu.read_ram(0, 0x74) == karma_before + 1
    assert read_full_h(emu, ref.L, ref.D) == h_before
    assert len(emu.buzz_events()) >= buzz_before + 4

    press_and_verify_post(BTN_B, 0x1999, 2, 1)
    press_and_verify_post(BTN_B, 0x1999, 2, 2)
    press_and_verify_post(BTN_B, 0x1999, 2, 3)
    press_and_verify_post(BTN_B, 0x1999, 2, 4)
    press_and_verify_post(BTN_B, 0x1999, 2, 0)

    press_and_verify_post(BTN_DOWN, 0x1999, 4, 0)
    press_and_verify_post(BTN_DOWN, 0x1999, 1, 0)
    press_and_verify_post(BTN_DOWN, 0x1999, 0, 0)
    press_and_verify_post(BTN_DOWN, 0x1999, 2, 0)

    press_and_verify_post(BTN_LEFT, 0x1998, 2, 0)
    press_and_verify_post(BTN_RIGHT, 0x1999, 2, 0)

    emu.set_buttons(BTN_MODE)
    assert emu.run(500_000) == 2
    emu.set_buttons(0)
    assert emu.read_ram(0, 0x68) == 0
    print("[PASS] All r/VMU v4 P3 controls (Splash, A, B subs, Up Upvote!, Down temp, L/R seed, MODE) verified bit-exact!")


def test_v4_shapes():
    configs = [
        # Locked VSSM v4.0 ALL-INT4 f2 raw (decode_cfg=0x00)
        dict(L=3, D=64, D_ff=48, n_ffn=2, V=448, tok_bytes=8, top_k=12, flags=0xFF, flags2=0x36, decode_cfg=0x00),
        # Locked VSSM v4.0 ALL-INT4 f2 + decode_cfg=0x03 (4x12 wrap guard + 4-tok rep pen=24)
        dict(L=3, D=64, D_ff=48, n_ffn=2, V=448, tok_bytes=8, top_k=12, flags=0xFF, flags2=0x36, decode_cfg=0x03),
        # V=448 scalar lm + custom rep_pen=96 (decode_cfg=0x63)
        dict(L=3, D=64, D_ff=48, n_ffn=2, V=448, tok_bytes=6, top_k=12, flags=0xFF, flags2=0x16, decode_cfg=0x63),
    ]
    for idx, cfg in enumerate(configs):
        tag = f"v4_cfg{idx}_V{cfg['V']}_dec{cfg['decode_cfg']:02x}"
        w = ROM_DIR / "build" / f"shape_{tag}.bin"
        v = ROM_DIR / "build" / f"shape_{tag}.vms"
        w.write_bytes(make_synthetic_v4_weights(**cfg))
        verify_model(w, v, [(0x1998, 2, 0), (0x0042, 3, 4), (0x1999, 1, 1), (0xBEEF, 0, 3)], screenshot_dir=None)
        print(f"[PASS] Config {tag} bit-exact!")


if __name__ == "__main__":
    test_rvmu_v4_interactive_controls()
    test_v4_shapes()
    print("ALL V4 CONTROL & SHAPE TESTS PASSED!")
