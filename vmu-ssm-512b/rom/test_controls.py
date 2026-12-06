"""End-to-end ROM tests: interactive P3 controls (A/B/D-pad) + multi-shape SSM configs."""

from __future__ import annotations

from pathlib import Path

from build_rom import build_vms
from verify_bitexact import RefSSM, make_synthetic_weights, verify
from vmu_emu import BTN_A, BTN_B, BTN_DOWN, BTN_LEFT, BTN_RIGHT, BTN_UP, VMUEmulator

ROM_DIR = Path(__file__).resolve().parent


def test_interactive_buttons():
    smoke_w = ROM_DIR / "build" / "smoke_ctrl_weights.bin"
    smoke_vms = ROM_DIR / "build" / "smoke_ctrl.vms"
    smoke_w.parent.mkdir(exist_ok=True)
    smoke_w.write_bytes(make_synthetic_weights(L=2, D=48, D_ff=48, V=64))
    build_vms(smoke_vms.with_name("smoke_ctrl_weights.bin"), smoke_vms)
    rom = smoke_vms.read_bytes()
    ref = RefSSM(smoke_w.read_bytes())

    emu = VMUEmulator(rom)
    # 1. Cold boot -> default seed=$1998, temp_mul=2
    assert emu.run(30_000_000) == 2
    assert emu.read_ram(0, 0x5B) == 2  # ROM_STATUS == idle
    assert (emu.read_ram(0, 0x52) | (emu.read_ram(0, 0x53) << 8)) == 0x1998
    assert emu.read_ram(0, 0x54) == 2

    def press_and_check(btn_mask: int, exp_seed: int, exp_temp: int):
        emu.set_buttons(btn_mask)
        assert emu.run(30_000_000) == 2
        # Release button cleanly
        emu.set_buttons(0)
        emu.run(500)
        got_seed = emu.read_ram(0, 0x52) | (emu.read_ram(0, 0x53) << 8)
        got_temp = emu.read_ram(0, 0x54)
        assert got_seed == exp_seed, f"Expected seed 0x{exp_seed:04X}, got 0x{got_seed:04X}"
        assert got_temp == exp_temp, f"Expected temp {exp_temp}, got {got_temp}"
        ref_out = ref.generate(seed=exp_seed, temp_mul=exp_temp)
        gen_step = emu.read_ram(0, 0x56)
        toks = list(emu.read_ram_slice(0, 0x60, min(gen_step, 28)))
        assert toks == ref_out["tokens"][:28], f"Button press bit-exact mismatch!"

    # A -> seed + 1 ($1999, temp=2)
    press_and_check(BTN_A, 0x1999, 2)
    # B -> cycle temp 2 -> 4 ($1999, temp=4)
    press_and_check(BTN_B, 0x1999, 4)
    # B -> cycle temp 4 -> 1 ($1999, temp=1)
    press_and_check(BTN_B, 0x1999, 1)
    # B -> cycle temp 1 -> 0 greedy ($1999, temp=0)
    press_and_check(BTN_B, 0x1999, 0)
    # D-pad Left -> seed - 1 ($1998, temp=0)
    press_and_check(BTN_LEFT, 0x1998, 0)
    # D-pad Up -> seed + 16 ($19A8, temp=0)
    press_and_check(BTN_UP, 0x19A8, 0)
    # D-pad Down -> seed - 16 ($1998, temp=0)
    press_and_check(BTN_DOWN, 0x1998, 0)
    # D-pad Right -> seed + 1 ($1999, temp=0)
    press_and_check(BTN_RIGHT, 0x1999, 0)
    print("[PASS] All interactive P3 controls (A, B, Up, Down, Left, Right) verified bit-exact!")


def test_alternate_model_shapes():
    """Verify dynamic Bank 1 offsets work for D=64,D_ff=48 (240B) and D=48,D_ff=64 (208B)."""
    for L, D, D_ff, V in [(2, 64, 48, 128), (2, 48, 64, 128), (1, 64, 48, 64)]:
        w_path = ROM_DIR / "build" / f"shape_L{L}_D{D}_F{D_ff}.bin"
        v_path = ROM_DIR / "build" / f"shape_L{L}_D{D}_F{D_ff}.vms"
        w_path.write_bytes(make_synthetic_weights(L=L, D=D, D_ff=D_ff, V=V))
        verify(w_path, v_path, [(0x1998, 2), (0x0007, 0)])
        print(f"[PASS] Shape (L={L}, D={D}, D_ff={D_ff}, V={V}) bit-exact!")


if __name__ == "__main__":
    test_interactive_buttons()
    test_alternate_model_shapes()
    print("ALL CONTROL & SHAPE TESTS PASSED!")
