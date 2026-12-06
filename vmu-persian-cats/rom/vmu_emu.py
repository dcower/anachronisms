"""Python interface to the cycle-accurate C Sanyo LC8670 / Dreamcast VMU emulator."""

from __future__ import annotations

import ctypes
import hashlib
import subprocess
from pathlib import Path
from typing import Dict, List, Optional

ROM_DIR = Path(__file__).resolve().parent
C_SRC = ROM_DIR / "lc8670_emu.c"
DYLIB = ROM_DIR / "liblc8670.dylib"

MAX_BUZZ_EVENTS = 4096

# Port 3 active-low button bits (0 = pressed, 1 = released)
BTN_UP    = 1 << 0
BTN_DOWN  = 1 << 1
BTN_LEFT  = 1 << 2
BTN_RIGHT = 1 << 3
BTN_A     = 1 << 4
BTN_B     = 1 << 5
BTN_MODE  = 1 << 6
BTN_SLEEP = 1 << 7


class BuzzEvent(ctypes.Structure):
    _fields_ = [
        ("cycle", ctypes.c_uint64),
        ("on",    ctypes.c_uint8),
        ("t1lr",  ctypes.c_uint8),
        ("t1lc",  ctypes.c_uint8),
        ("pad",   ctypes.c_uint8),
    ]


class LC8670State(ctypes.Structure):
    _fields_ = [
        ("rom",         ctypes.c_uint8 * 65536),
        ("ram",         (ctypes.c_uint8 * 256) * 2),
        ("ram_touched", (ctypes.c_uint8 * 256) * 2),
        ("sfr",         ctypes.c_uint8 * 256),
        ("xram",        (ctypes.c_uint8 * 128) * 3),

        ("pc",          ctypes.c_uint16),
        ("t1lr_latch",  ctypes.c_uint8),
        ("t1hr_latch",  ctypes.c_uint8),
        ("p3_buttons",  ctypes.c_uint8),
        ("halted",      ctypes.c_uint8),
        ("sp_max",      ctypes.c_uint8),
        ("vtrbf_used",  ctypes.c_uint8),

        ("cycles",      ctypes.c_uint64),
        ("instr_count", ctypes.c_uint64),
        ("mul_count",   ctypes.c_uint64),
        ("div_count",   ctypes.c_uint64),
        ("ldc_count",   ctypes.c_uint64),

        ("buzz_count",  ctypes.c_uint32),
        ("buzz_active", ctypes.c_uint8),
        ("buzz_events", BuzzEvent * MAX_BUZZ_EVENTS),
    ]


def ensure_lib() -> ctypes.CDLL:
    if not DYLIB.exists() or DYLIB.stat().st_mtime < C_SRC.stat().st_mtime:
        subprocess.run(
            ["cc", "-O3", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
             str(C_SRC), "-o", str(DYLIB)],
            check=True,
        )
    lib = ctypes.CDLL(str(DYLIB))
    lib.emu_reset.argtypes = [ctypes.POINTER(LC8670State)]
    lib.emu_load_rom.argtypes = [ctypes.POINTER(LC8670State), ctypes.c_char_p, ctypes.c_uint32]
    lib.emu_set_buttons.argtypes = [ctypes.POINTER(LC8670State), ctypes.c_uint8]
    lib.emu_step.argtypes = [ctypes.POINTER(LC8670State)]
    lib.emu_step.restype = ctypes.c_uint32
    lib.emu_run.argtypes = [ctypes.POINTER(LC8670State), ctypes.c_uint64, ctypes.c_uint32]
    lib.emu_run.restype = ctypes.c_int
    lib.emu_get_lcd.argtypes = [ctypes.POINTER(LC8670State), ctypes.POINTER(ctypes.c_uint8)]
    lib.emu_struct_size.restype = ctypes.c_uint32
    c_size = lib.emu_struct_size()
    py_size = ctypes.sizeof(LC8670State)
    assert c_size == py_size, f"Struct size mismatch: C={c_size} vs Python={py_size}"
    return lib


def calc_vms_crc16(data: bytes, zero_offset: Optional[int] = None) -> int:
    """Standard Sega Dreamcast VMS CRC-16 (CCITT poly 0x1021, init 0x0000)."""
    buf = bytearray(data)
    if zero_offset is not None and zero_offset + 2 <= len(buf):
        buf[zero_offset] = 0
        buf[zero_offset + 1] = 0
    n = 0
    for b in buf:
        n ^= (b << 8)
        for _ in range(8):
            if n & 0x8000:
                n = ((n << 1) ^ 0x1021) & 0xFFFF
            else:
                n = (n << 1) & 0xFFFF
    return n & 0xFFFF


class VMUEmulator:
    def __init__(self, rom_bytes: Optional[bytes] = None):
        self.lib = ensure_lib()
        self.state = LC8670State()
        if rom_bytes is not None:
            self.load_rom(rom_bytes)
        else:
            self.lib.emu_reset(ctypes.byref(self.state))

    def load_rom(self, rom_bytes: bytes) -> None:
        assert len(rom_bytes) <= 65536, f"ROM {len(rom_bytes)} > 65536 bytes"
        self.lib.emu_load_rom(ctypes.byref(self.state), rom_bytes, len(rom_bytes))

    def reset(self) -> None:
        self.lib.emu_reset(ctypes.byref(self.state))

    def set_buttons(self, pressed_mask: int = 0) -> None:
        """Pass OR of BTN_* bits for buttons currently pressed."""
        p3 = (~pressed_mask) & 0xFF
        self.lib.emu_set_buttons(ctypes.byref(self.state), p3)

    def step(self) -> int:
        return int(self.lib.emu_step(ctypes.byref(self.state)))

    def run(self, max_cycles: int, stop_pc: int = 0x10000) -> int:
        return int(self.lib.emu_run(ctypes.byref(self.state), max_cycles, stop_pc))

    @property
    def pc(self) -> int:
        return int(self.state.pc)

    @property
    def acc(self) -> int:
        return int(self.state.sfr[0x00])

    @property
    def psw(self) -> int:
        return int(self.state.sfr[0x01])

    @property
    def reg_b(self) -> int:
        return int(self.state.sfr[0x02])

    @property
    def reg_c(self) -> int:
        return int(self.state.sfr[0x03])

    @property
    def sp(self) -> int:
        return int(self.state.sfr[0x06])

    @property
    def cycles(self) -> int:
        return int(self.state.cycles)

    def read_ram(self, bank: int, addr: int) -> int:
        return int(self.state.ram[bank][addr])

    def read_ram_slice(self, bank: int, start: int, length: int) -> bytes:
        return bytes(self.state.ram[bank][start : start + length])

    def ram_usage_report(self) -> Dict[str, object]:
        b0 = [i for i in range(256) if self.state.ram_touched[0][i]]
        b1 = [i for i in range(256) if self.state.ram_touched[1][i]]
        return {
            "bank0_bytes_touched": len(b0),
            "bank1_bytes_touched": len(b1),
            "total_wram_touched": len(b0) + len(b1),
            "total_wram_budget": 512,
            "stack_max_sp": int(self.state.sp_max),
            "stack_depth_bytes": max(0, int(self.state.sp_max) - 0x7F),
            "vtrbf_used": bool(self.state.vtrbf_used),
            "bank0_addrs": b0,
            "bank1_addrs": b1,
        }

    def buzz_events(self) -> List[Dict[str, object]]:
        out = []
        for i in range(int(self.state.buzz_count)):
            ev = self.state.buzz_events[i]
            period_ticks = 256 - int(ev.t1lr)
            freq_hz = (32768.0 / 6.0) / period_ticks if period_ticks > 0 else 0.0
            out.append({
                "cycle": int(ev.cycle),
                "on": bool(ev.on),
                "t1lr": int(ev.t1lr),
                "t1lc": int(ev.t1lc),
                "freq_hz": round(freq_hz, 1),
            })
        return out

    def get_lcd_pixels(self) -> List[List[int]]:
        buf = (ctypes.c_uint8 * (48 * 32))()
        self.lib.emu_get_lcd(ctypes.byref(self.state), buf)
        return [[int(buf[y * 48 + x]) for x in range(48)] for y in range(32)]

    def get_lcd_bytes(self) -> bytes:
        """Canonical 192-byte row-major 48x32 1-bit framebuffer (32 rows x 6 bytes, MSB-first)."""
        out = bytearray(192)
        for y in range(32):
            bank = 1 if y >= 16 else 0
            row = y & 15
            base = ((row >> 1) << 4) + (6 if (row & 1) else 0)
            for col in range(6):
                out[y * 6 + col] = int(self.state.xram[bank][base + col])
        return bytes(out)

    def get_lcd_sha256(self) -> str:
        return hashlib.sha256(self.get_lcd_bytes()).hexdigest()

    def get_lcd_ascii(self) -> str:
        px = self.get_lcd_pixels()
        return "\n".join("".join("#" if p else "." for p in row) for row in px)

    def get_icons(self) -> Dict[str, bool]:
        b2 = self.state.xram[2]
        return {
            "file":  bool(b2[0x01] & 0x40),
            "game":  bool(b2[0x02] & 0x10),
            "clock": bool(b2[0x03] & 0x04),
            "flash": bool(b2[0x04] & 0x01),
        }

    def save_lcd_png(self, out_path: Path, scale: int = 8, bezel: bool = True) -> None:
        """Render the 48x32 VMU LCD (+ optional classic green LCD bezel & icons) to PNG."""
        from PIL import Image, ImageDraw

        px = self.get_lcd_pixels()
        BG_LCD = (158, 179, 147)
        FG_LCD = (24, 38, 28)
        GRID_LCD = (146, 167, 136)
        BEZEL = (42, 49, 58)
        BORDER = (90, 104, 88)

        w_lcd = 48 * scale
        h_lcd = 32 * scale
        if not bezel:
            img = Image.new("RGB", (w_lcd, h_lcd), BG_LCD)
            draw = ImageDraw.Draw(img)
            for y in range(32):
                for x in range(48):
                    if px[y][x]:
                        draw.rectangle(
                            [x * scale, y * scale, (x + 1) * scale - 2, (y + 1) * scale - 2],
                            fill=FG_LCD,
                        )
            img.save(out_path)
            return

        pad_x = 20
        pad_top = 20
        icon_h = 24
        pad_bot = 16
        W = w_lcd + 2 * pad_x
        H = h_lcd + pad_top + icon_h + pad_bot
        img = Image.new("RGB", (W, H), BEZEL)
        draw = ImageDraw.Draw(img)

        draw.rounded_rectangle(
            [pad_x - 8, pad_top - 8, pad_x + w_lcd + 7, pad_top + h_lcd + icon_h + 4],
            radius=8,
            fill=BG_LCD,
            outline=BORDER,
            width=2,
        )
        for y in range(32):
            for x in range(48):
                x0 = pad_x + x * scale
                y0 = pad_top + y * scale
                col = FG_LCD if px[y][x] else GRID_LCD
                draw.rectangle([x0, y0, x0 + scale - 2, y0 + scale - 2], fill=col)

        icons = self.get_icons()
        labels = [("FILE", icons["file"]), ("GAME", icons["game"]),
                  ("CLK", icons["clock"]), ("FLSH", icons["flash"])]
        iy = pad_top + h_lcd + 6
        step = w_lcd // 4
        for idx, (lbl, active) in enumerate(labels):
            ix = pad_x + idx * step + 8
            col = FG_LCD if active else (136, 157, 126)
            draw.rectangle([ix, iy + 2, ix + 10, iy + 12], outline=col, fill=col if active else None, width=2)
            draw.text((ix + 15, iy + 1), lbl, fill=col)

        img.save(out_path)


def validate_vms_header(rom_bytes: bytes) -> Dict[str, object]:
    """Parse and validate a Dreamcast VMU Game .vms binary (header at offset 0x200)."""
    assert len(rom_bytes) >= 0x480, f"VMS game file too small: {len(rom_bytes)}"
    assert len(rom_bytes) <= 65536, f"VMS ROM exceeds 64 KB single-bank LDC limit: {len(rom_bytes)}"
    hdr = rom_bytes[0x200:0x280]
    short_desc = hdr[0x00:0x10].decode("ascii", errors="replace").rstrip(" ")
    long_desc = hdr[0x10:0x30].decode("ascii", errors="replace").rstrip(" ")
    app_id = hdr[0x30:0x40].decode("ascii", errors="replace").rstrip("\x00")
    num_icons = int.from_bytes(hdr[0x40:0x42], "little")
    anim_speed = int.from_bytes(hdr[0x42:0x44], "little")
    eyecatch = int.from_bytes(hdr[0x44:0x46], "little")
    crc_stored = int.from_bytes(hdr[0x46:0x48], "little")
    data_size = int.from_bytes(hdr[0x48:0x4C], "little")
    crc_calc = calc_vms_crc16(rom_bytes, zero_offset=0x246)
    return {
        "size_bytes": len(rom_bytes),
        "blocks_512b": (len(rom_bytes) + 511) // 512,
        "short_desc": short_desc,
        "long_desc": long_desc,
        "app_id": app_id,
        "num_icons": num_icons,
        "anim_speed": anim_speed,
        "eyecatch": eyecatch,
        "data_size": data_size,
        "crc16_stored": f"0x{crc_stored:04X}",
        "crc16_calc": f"0x{crc_calc:04X}",
        "crc16_valid": crc_stored == crc_calc,
    }
