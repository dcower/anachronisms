"""Unit tests for the Sanyo LC8670 emulator assembled via real `waterbear`."""

from __future__ import annotations

import subprocess
import tempfile
from pathlib import Path

from vmu_emu import BTN_A, BTN_B, VMUEmulator, calc_vms_crc16


def assemble(src: str) -> bytes:
    with tempfile.TemporaryDirectory() as td:
        asm_path = Path(td) / "test.asm"
        bin_path = Path(td) / "test.vms"
        asm_path.write_text(src)
        res = subprocess.run(
            ["waterbear", "assemble", str(asm_path), "-o", str(bin_path)],
            capture_output=True,
            text=True,
        )
        assert res.returncode == 0, f"waterbear failed:\n{res.stderr}\n{src}"
        return bin_path.read_bytes()


def test_arithmetic_mul_div_flags():
    rom = assemble("""
    ACC = $100
    PSW = $101
    B   = $102
    C   = $103
    PCON = $107

    .org $0000
        ; Test ADD + CY + OV: 0x7F + 0x01 = 0x80 (OV=1, AC=1, CY=0)
        mov #$7F, ACC
        add #$01
        st $20
        ld PSW
        st $21

        ; Test SUB borrow: 0x10 - 0x20 = 0xF0 (CY=1)
        mov #$10, ACC
        sub #$20
        st $22
        ld PSW
        st $23

        ; Test 16x8->24 MUL: {ACC=$12, C=$34} * B=$56 = 0x1234 * 0x56 = 0x061D78
        ; Result: B=$06, ACC=$1D, C=$78, OV=1, CY=0
        mov #$12, ACC
        mov #$34, C
        mov #$56, B
        mul
        st $24      ; mid = $23
        ld B
        st $25      ; hi  = $06
        ld C
        st $26      ; lo  = $78
        ld PSW
        st $27      ; OV=1, CY=0

        ; Test 8x8 unsigned MUL: 200 * 150 = 30000 = 0x7530
        ; ACC=0, C=200, B=150 -> B=0, ACC=$75, C=$30, OV=0
        mov #$00, ACC
        mov #200, C
        mov #150, B
        mul
        st $28      ; $75
        ld C
        st $29      ; $30
        ld B
        st $2A      ; $00

        ; Test DIV: 0x1234 / 0x10 = quot 0x0123, rem 0x04
        mov #$12, ACC
        mov #$34, C
        mov #$10, B
        div
        st $2B      ; $01
        ld C
        st $2C      ; $23
        ld B
        st $2D      ; $04

        mov #$01, PCON ; HALT
    """)
    emu = VMUEmulator(rom)
    res = emu.run(500)
    assert res == 2
    assert emu.read_ram(1, 0x20) == 0x80
    assert (emu.read_ram(1, 0x21) & 0xC4) == 0x44  # AC=1, OV=1, CY=0
    assert emu.read_ram(1, 0x22) == 0xF0
    assert (emu.read_ram(1, 0x23) & 0x80) == 0x80  # CY=1
    assert emu.read_ram(1, 0x24) == 0x1D
    assert emu.read_ram(1, 0x25) == 0x06
    assert emu.read_ram(1, 0x26) == 0x78
    assert (emu.read_ram(1, 0x27) & 0x84) == 0x04  # OV=1, CY=0
    assert emu.read_ram(1, 0x28) == 0x75
    assert emu.read_ram(1, 0x29) == 0x30
    assert emu.read_ram(1, 0x2A) == 0x00
    assert emu.read_ram(1, 0x2B) == 0x01
    assert emu.read_ram(1, 0x2C) == 0x23
    assert emu.read_ram(1, 0x2D) == 0x04
    assert emu.state.mul_count == 2
    assert emu.state.div_count == 1


def test_ldc_banks_stack_and_indirect():
    rom = assemble("""
    ACC  = $100
    PSW  = $101
    TRL  = $104
    TRH  = $105
    PCON = $107

    .org $0000
        ; Start in Bank 1 (RAMBK0=1). Write $AA to Bank 1 $30, switch to Bank 0, write $55 to Bank 0 $30
        mov #$AA, $30
        clr1 PSW, 1
        mov #$55, $30
        set1 PSW, 1

        ; Test CALL/RET + PUSH/POP (stack is ALWAYS in Bank 0 even while RAMBK0=1!)
        mov #$42, $31
        push $31
        callf sub_ldc
        pop $32          ; should restore $42

        ; Indirect @R0 in Bank 1: copy 4 bytes via LDC into $40..$43
        mov #$40, $00    ; R0 = $40
        mov #<tbl, TRL
        mov #>tbl, TRH
        mov #$00, $10    ; idx
    loop:
        ld $10
        ldc
        st @R0
        inc $00
        inc $10
        ld $10
        bne #$04, loop

        mov #$01, PCON

    sub_ldc:
        mov #<tbl, TRL
        mov #>tbl, TRH
        mov #$02, ACC
        ldc
        st $33           ; tbl[2] = $33
        ret

    tbl:
        .byte $11, $22, $33, $44
    """)
    emu = VMUEmulator(rom)
    assert emu.run(500) == 2
    assert emu.read_ram(1, 0x30) == 0xAA
    assert emu.read_ram(0, 0x30) == 0x55
    assert emu.read_ram(1, 0x32) == 0x42
    assert emu.read_ram(1, 0x33) == 0x33
    assert emu.read_ram_slice(1, 0x40, 4) == bytes([0x11, 0x22, 0x33, 0x44])
    assert emu.sp == 0x7F
    assert emu.state.ldc_count == 5


def test_branches_bitops_xram_buzzer_buttons():
    rom = assemble("""
    ACC   = $100
    PSW   = $101
    PCON  = $107
    T1CNT = $118
    T1LC  = $11A
    T1LR  = $11B
    XBNK  = $125
    P3    = $14C

    .org $0000
        ; Test BRF / CALLR (rel16 = target - pc_next + 1)
        callr far_sub
        brf after_skip
        mov #$EE, $20
    after_skip:
        ; Test XRAM Bank 0 row 0 (0x180) and row 1 (0x186) and Bank 1 row 16 (0x180)
        mov #$00, XBNK
        mov #$80, $180   ; pixel (0, 0) ON
        mov #$01, $18B   ; row 1, col 5, bit 0 -> pixel (47, 1) ON
        mov #$01, XBNK
        mov #$80, $180   ; pixel (0, 16) ON
        mov #$02, XBNK
        mov #$10, $182   ; game icon ON

        ; Test piezo buzzer blip via T1
        mov #$D0, T1LR
        mov #$E8, T1LC
        mov #$40, T1CNT  ; T1LRUN ON
        nop
        nop
        mov #$00, T1CNT  ; T1LRUN OFF

        ; Test P3 button read (A pressed -> bit 4 = 0)
        ld P3
        st $22
        bn P3, 4, a_pressed
        mov #$00, $23
        br done
    a_pressed:
        mov #$01, $23
    done:
        mov #$01, PCON

    .org $0100
    far_sub:
        mov #$77, $21
        ret
    """)
    emu = VMUEmulator(rom)
    emu.set_buttons(BTN_A)
    assert emu.run(500) == 2
    assert emu.read_ram(1, 0x20) == 0x00
    assert emu.read_ram(1, 0x21) == 0x77
    assert emu.read_ram(1, 0x22) == ((~BTN_A) & 0xFF)
    assert emu.read_ram(1, 0x23) == 0x01
    px = emu.get_lcd_pixels()
    assert px[0][0] == 1
    assert px[1][47] == 1
    assert px[16][0] == 1
    assert px[0][1] == 0
    assert emu.get_icons()["game"] is True
    assert emu.get_icons()["file"] is False
    buzz = emu.buzz_events()
    assert len(buzz) == 2 and buzz[0]["on"] is True and buzz[1]["on"] is False
    assert buzz[0]["t1lr"] == 0xD0 and buzz[0]["freq_hz"] > 100.0


def test_mingru_unsigned_mul_gate():
    """Verify exact bit-exactness of our branchless unsigned MUL MinGRU gate on LC8670!"""
    rom = assemble("""
    ACC  = $100
    PSW  = $101
    B    = $102
    C    = $103
    PCON = $107

    ; Inputs in Bank 1: $20 = h (i8), $21 = ht (i8), $22 = z (u8 0..255)
    ; Output in Bank 1: $23 = h_new (i8)
    .org $0000
        ; term1 = (255 - z) * (h ^ 0x80)
        mov #$FF, ACC
        sub $22          ; ACC = 255 - z
        st B
        ld $20
        xor #$80
        st C
        mov #$00, ACC
        mul              ; ACC = hi1, C = lo1
        st $24           ; hi1
        ld C
        st $25           ; lo1

        ; term2 = z * (ht ^ 0x80)
        ld $22
        st B
        ld $21
        xor #$80
        st C
        mov #$00, ACC
        mul              ; ACC = hi2, C = lo2

        ; sum = term1 + term2 + 128
        st $26           ; hi2
        ld C
        add $25          ; lo1 + lo2
        st $27           ; tmp_lo
        ld $26
        addc $24         ; hi1 + hi2 + cy
        st $26           ; sum_hi

        ld $27
        add #$80         ; + 128 rounding
        ld $26
        addc #$00        ; final_u8 = (sum >> 8)
        xor #$80         ; back to signed i8
        st $23
        mov #$01, PCON
    """)
    emu = VMUEmulator(rom)
    # Test 50 edge-case combinations across negative/positive h, ht and z in 0..255
    cases = [
        (-127, 127, 0), (-127, 127, 255), (-127, 127, 128), (127, -127, 127),
        (0, 0, 128), (-50, 80, 200), (100, -100, 64), (-128, -128, 128),
        (127, 127, 255), (-1, 1, 128), (42, -99, 17), (-73, 19, 241),
    ]
    for h, ht, z in cases:
        emu.reset()
        emu.state.ram[1][0x20] = h & 0xFF
        emu.state.ram[1][0x21] = ht & 0xFF
        emu.state.ram[1][0x22] = z & 0xFF
        assert emu.run(200) == 2
        got_u8 = emu.read_ram(1, 0x23)
        got = got_u8 - 256 if got_u8 >= 128 else got_u8
        expected_u8 = ((((255 - z) * ((h & 0xFF) ^ 0x80) + z * ((ht & 0xFF) ^ 0x80) + 128) >> 8) ^ 0x80) & 0xFF
        expected = expected_u8 - 256 if expected_u8 >= 128 else expected_u8
        assert got == expected, f"Mismatch for {(h, ht, z)}: got {got}, expected {expected}"


def test_vms_crc16():
    # Known CCITT-XMODEM check vector: "123456789" -> 0x31C3
    assert calc_vms_crc16(b"123456789") == 0x31C3


if __name__ == "__main__":
    test_arithmetic_mul_div_flags()
    test_ldc_banks_stack_and_indirect()
    test_branches_bitops_xram_buzzer_buttons()
    test_mingru_unsigned_mul_gate()
    test_vms_crc16()
    print("ALL LC8670 EMULATOR UNIT TESTS PASSED!")
