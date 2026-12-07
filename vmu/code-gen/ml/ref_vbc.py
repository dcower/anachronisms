"""Pure-integer bit-exact reference implementation for VBC1 v1.

Implements both:
- Engine A: 1.58-bit MinGRU + Dual-Tile ReLU FFN + INT4 EMB/LM_HEAD (VSSM v3 math)
- Engine B: 8-bit Pocket Bytecode Stack-VM (28 opcodes, 6-deep uint8 stack),
            24x16 -> 48x32 native sub-pixel 4x4 Bayer dithering, and Piezo Bytebeat.

Also provides VBC1 binary packing/unpacking, olive-LCD PNG rendering,
and `--make-synthetic` for early ROM bring-up.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
from PIL import Image

# ---------------------------------------------------------------------------
# Constants & ISA Definition (Locked to SPEC.md)
# ---------------------------------------------------------------------------

MAGIC = b"VBC1"
VERSION = 1

DEFAULT_L = 3
DEFAULT_D = 64
DEFAULT_D_FF = 48
DEFAULT_N_FFN = 2
DEFAULT_V = 32
DEFAULT_M_OUT = 28
DEFAULT_N_VIBES = 4
DEFAULT_TOP_K = 8
DEFAULT_MIN_LEN = 8
DEFAULT_MAX_LEN = 16
DEFAULT_FLAGS = 0x03
DEFAULT_TEMP = 2

VM_W = 24
VM_H = 16
LCD_W = 48
LCD_H = 32
LCD_BYTES = 192  # 32 rows * 6 bytes/row
STACK_DEPTH = 6

# Opcode IDs (0..27)
OP_X = 0
OP_Y = 1
OP_T = 2
OP_CX = 3
OP_CY = 4
OP_DIST = 5
OP_ANG = 6
OP_K1 = 7
OP_K2 = 8
OP_K3 = 9
OP_K4 = 10
OP_K7 = 11
OP_K15 = 12
OP_SIN = 13
OP_SHR1 = 14
OP_SHR2 = 15
OP_SHL1 = 16
OP_SHL2 = 17
OP_ADD = 18
OP_SUB = 19
OP_MUL = 20
OP_XOR = 21
OP_AND = 22
OP_OR = 23
OP_AVG = 24
OP_DUP = 25
OP_SWAP = 26
OP_HALT = 27

# Vibe prompt start tokens (28..31, input-only)
TOK_PLASMA = 28
TOK_RADAR = 29
TOK_WAVES = 30
TOK_MATRIX = 31

VIBE_NAMES = ["PLASMA", "RADAR", "WAVES", "MATRIX"]
VIBE_TOKENS = [TOK_PLASMA, TOK_RADAR, TOK_WAVES, TOK_MATRIX]
VIBE_SALT = [((i + 1) * 0x9E37) & 0xFFFF for i in range(4)]

MNEMONICS_4B: List[str] = [
    "X   ", "Y   ", "T   ", "CX  ", "CY  ", "DIST", "ANG ",
    "K1  ", "K2  ", "K3  ", "K4  ", "K7  ", "K15 ",
    "SIN ", "SHR1", "SHR2", "SHL1", "SHL2",
    "ADD ", "SUB ", "MUL ", "XOR ", "AND ", "OR  ", "AVG ",
    "DUP ", "SWAP", "HALT",
    "PLSM", "RADR", "WAVE", "MTRX",
]
assert len(MNEMONICS_4B) == 32
assert all(len(m) == 4 for m in MNEMONICS_4B)

OP_NAME = [m.strip() for m in MNEMONICS_4B]
NAME_TO_OP = {name: i for i, name in enumerate(OP_NAME)}

# Stack arity: (pops, pushes)
STACK_ARITY: Dict[int, Tuple[int, int]] = {
    OP_X: (0, 1), OP_Y: (0, 1), OP_T: (0, 1), OP_CX: (0, 1), OP_CY: (0, 1),
    OP_DIST: (0, 1), OP_ANG: (0, 1),
    OP_K1: (0, 1), OP_K2: (0, 1), OP_K3: (0, 1), OP_K4: (0, 1),
    OP_K7: (0, 1), OP_K15: (0, 1),
    OP_SIN: (1, 1), OP_SHR1: (1, 1), OP_SHR2: (1, 1),
    OP_SHL1: (1, 1), OP_SHL2: (1, 1),
    OP_ADD: (2, 1), OP_SUB: (2, 1), OP_MUL: (2, 1),
    OP_XOR: (2, 1), OP_AND: (2, 1), OP_OR: (2, 1), OP_AVG: (2, 1),
    OP_DUP: (1, 2), OP_SWAP: (2, 2),
    OP_HALT: (0, 0),
}

# Authentic Dreamcast VMU olive LCD RGB palette
VMU_BG_RGB = (155, 180, 130)   # pixel OFF (olive LCD background)
VMU_FG_RGB = (30, 44, 28)      # pixel ON  (dark LCD ink)


# ---------------------------------------------------------------------------
# Integer Helpers & CRC-16/CCITT
# ---------------------------------------------------------------------------

def to_i8(x: int) -> int:
    x &= 0xFF
    return x - 256 if x >= 128 else x


def clamp_i8(x: int) -> int:
    if x < -127:
        return -127
    if x > 127:
        return 127
    return x


def crc16_ccitt(data: bytes) -> int:
    crc = 0x0000
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def lfsr_step(rng: int) -> int:
    rng &= 0xFFFF
    lsb = rng & 1
    rng >>= 1
    if lsb:
        rng ^= 0xB400
    return rng & 0xFFFF


def init_rng(vibe_id: int, seed_u16: int) -> int:
    rng = (seed_u16 ^ VIBE_SALT[vibe_id]) & 0xFFFF
    return 0xACE1 if rng == 0 else rng


# ---------------------------------------------------------------------------
# Exact Lookup Tables (SPEC.md §5)
# ---------------------------------------------------------------------------

def build_luts() -> Dict[str, List[int]]:
    sigmoid = [
        int(round(255.0 / (1.0 + math.exp(-(u - 128) / 32.0))))
        for u in range(256)
    ]
    tanh = [
        int(round(127.0 * math.tanh((u - 128) / 32.0)))
        for u in range(256)
    ]
    exp_lut = [
        int(round(31.0 * math.exp(-d / 16.0)))
        for d in range(256)
    ]
    sin_lut = [
        int(round(128.0 + 127.0 * math.sin(2.0 * math.pi * i / 256.0)))
        for i in range(256)
    ]
    dist_lut: List[int] = []
    ang_lut: List[int] = []
    for y in range(VM_H):
        dy = y - 7.5
        for x in range(VM_W):
            dx = x - 11.5
            dist_lut.append(min(255, int(round(math.hypot(dx, dy) * 18.0))))
            ang = int(round((math.atan2(dy, dx) + math.pi) / (2.0 * math.pi) * 256.0)) & 0xFF
            ang_lut.append(ang)

    b4 = [
        [0, 8, 2, 10],
        [12, 4, 14, 6],
        [3, 11, 1, 9],
        [15, 7, 13, 5],
    ]
    bayer2x2 = [0] * 64
    for y1 in range(2):
        for x1 in range(2):
            for val4 in range(16):
                b00 = 1 if (val4 > b4[y1 * 2 + 0][x1 * 2 + 0] or val4 == 15) else 0
                b01 = 1 if (val4 > b4[y1 * 2 + 0][x1 * 2 + 1] or val4 == 15) else 0
                b10 = 1 if (val4 > b4[y1 * 2 + 1][x1 * 2 + 0] or val4 == 15) else 0
                b11 = 1 if (val4 > b4[y1 * 2 + 1][x1 * 2 + 1] or val4 == 15) else 0
                idx = (y1 << 5) | (x1 << 4) | val4
                bayer2x2[idx] = (b00 << 3) | (b01 << 2) | (b10 << 1) | b11

    return {
        "sigmoid": sigmoid,
        "tanh": tanh,
        "exp": exp_lut,
        "sin": sin_lut,
        "dist": dist_lut,
        "ang": ang_lut,
        "bayer2x2": bayer2x2,
    }


DEFAULT_LUTS = build_luts()
_SIN_NP = np.array(DEFAULT_LUTS["sin"], dtype=np.uint8)
_DIST_NP = np.array(DEFAULT_LUTS["dist"], dtype=np.uint8).reshape(VM_H, VM_W)
_ANG_NP = np.array(DEFAULT_LUTS["ang"], dtype=np.uint8).reshape(VM_H, VM_W)
_BAYER_NP = np.array(DEFAULT_LUTS["bayer2x2"], dtype=np.uint8)
_X_GRID = np.broadcast_to(np.arange(VM_W, dtype=np.uint8)[None, :], (VM_H, VM_W)).copy()
_Y_GRID = np.broadcast_to(np.arange(VM_H, dtype=np.uint8)[:, None], (VM_H, VM_W)).copy()
_CX_GRID = np.abs(_X_GRID.astype(np.int16) - 12).astype(np.uint8)
_CY_GRID = np.abs(_Y_GRID.astype(np.int16) - 8).astype(np.uint8)
_PHASE_GRID = (((_Y_GRID & 1) << 5) | ((_X_GRID & 1) << 4)).astype(np.uint8)


# ---------------------------------------------------------------------------
# Engine B: 8-Bit Pocket Bytecode Stack-VM (Scalar Reference + Fast NumPy)
# ---------------------------------------------------------------------------

def disasm(prog: Sequence[int]) -> str:
    return " ".join(OP_NAME[op] for op in prog)


def parse_asm(text: str) -> List[int]:
    return [NAME_TO_OP[tok.strip().upper()] for tok in text.strip().split() if tok.strip()]


def check_stack_valid(prog: Sequence[int]) -> Tuple[bool, str]:
    """Check strict stack validity: no underflow, no overflow > 6, ends with HALT, final depth == 1."""
    if not prog:
        return False, "empty"
    if len(prog) < 2 or len(prog) > DEFAULT_MAX_LEN:
        return False, f"len={len(prog)}"
    if prog[-1] != OP_HALT:
        return False, "missing_halt"
    if OP_HALT in prog[:-1]:
        return False, "early_halt"
    sp = 0
    for i, op in enumerate(prog[:-1]):
        if op < 0 or op >= DEFAULT_M_OUT:
            return False, f"bad_op={op}"
        pops, pushes = STACK_ARITY[op]
        if sp < pops:
            return False, f"underflow@{i}:{OP_NAME[op]}"
        sp = sp - pops + pushes
        if sp > STACK_DEPTH:
            return False, f"overflow@{i}:{OP_NAME[op]}"
    if sp != 1:
        return False, f"final_sp={sp}"
    return True, "ok"


def vm_eval_pixel(
    prog: Sequence[int],
    x: int,
    y: int,
    t: int,
    sin_lut: Sequence[int] = DEFAULT_LUTS["sin"],
    dist_lut: Sequence[int] = DEFAULT_LUTS["dist"],
    ang_lut: Sequence[int] = DEFAULT_LUTS["ang"],
) -> int:
    """Bit-exact scalar Stack-VM evaluation for one pixel (x, y) at frame t."""
    stk = [0] * STACK_DEPTH
    sp = 0
    px = y * VM_W + x
    cx = abs(x - 12)
    cy = abs(y - 8)
    t8 = t & 0xFF

    def push(v: int) -> None:
        nonlocal sp
        v &= 0xFF
        if sp < STACK_DEPTH:
            stk[sp] = v
            sp += 1
        else:
            stk[STACK_DEPTH - 1] = v

    def pop() -> int:
        nonlocal sp
        if sp > 0:
            sp -= 1
            return stk[sp]
        return 0

    def peek() -> int:
        return stk[sp - 1] if sp > 0 else 0

    for op in prog:
        if op == OP_X:
            push(x)
        elif op == OP_Y:
            push(y)
        elif op == OP_T:
            push(t8)
        elif op == OP_CX:
            push(cx)
        elif op == OP_CY:
            push(cy)
        elif op == OP_DIST:
            push(dist_lut[px])
        elif op == OP_ANG:
            push(ang_lut[px])
        elif op == OP_K1:
            push(1)
        elif op == OP_K2:
            push(2)
        elif op == OP_K3:
            push(3)
        elif op == OP_K4:
            push(4)
        elif op == OP_K7:
            push(7)
        elif op == OP_K15:
            push(15)
        elif op == OP_SIN:
            a = pop()
            push(sin_lut[a])
        elif op == OP_SHR1:
            a = pop()
            push(a >> 1)
        elif op == OP_SHR2:
            a = pop()
            push(a >> 2)
        elif op == OP_SHL1:
            a = pop()
            push((a << 1) & 0xFF)
        elif op == OP_SHL2:
            a = pop()
            push((a << 2) & 0xFF)
        elif op == OP_ADD:
            b = pop()
            a = pop()
            push((a + b) & 0xFF)
        elif op == OP_SUB:
            b = pop()
            a = pop()
            push((a - b) & 0xFF)
        elif op == OP_MUL:
            b = pop()
            a = pop()
            push((a * b) & 0xFF)
        elif op == OP_XOR:
            b = pop()
            a = pop()
            push(a ^ b)
        elif op == OP_AND:
            b = pop()
            a = pop()
            push(a & b)
        elif op == OP_OR:
            b = pop()
            a = pop()
            push(a | b)
        elif op == OP_AVG:
            b = pop()
            a = pop()
            push((a + b) >> 1)
        elif op == OP_DUP:
            push(peek())
        elif op == OP_SWAP:
            if sp >= 2:
                stk[sp - 1], stk[sp - 2] = stk[sp - 2], stk[sp - 1]
        elif op == OP_HALT:
            break

    return peek()


def vm_eval_piezo(
    prog: Sequence[int],
    t: int,
    sin_lut: Sequence[int] = DEFAULT_LUTS["sin"],
    dist_lut: Sequence[int] = DEFAULT_LUTS["dist"],
    ang_lut: Sequence[int] = DEFAULT_LUTS["ang"],
) -> Tuple[int, int, int]:
    """Returns (audio_tos, t1lr, t1lc) for frame t."""
    t8 = t & 0xFF
    audio_tos = vm_eval_pixel(prog, t8 & 15, (t8 >> 2) & 15, t8, sin_lut, dist_lut, ang_lut)
    t1lr = 0x50 + (audio_tos >> 1)
    t1lc = t1lr >> 1
    return audio_tos, t1lr, t1lc


def vm_render_frame_scalar(
    prog: Sequence[int],
    t: int,
    sin_lut: Sequence[int] = DEFAULT_LUTS["sin"],
    dist_lut: Sequence[int] = DEFAULT_LUTS["dist"],
    ang_lut: Sequence[int] = DEFAULT_LUTS["ang"],
    bayer2x2: Sequence[int] = DEFAULT_LUTS["bayer2x2"],
) -> bytes:
    """Bit-exact scalar renderer -> 192-byte 48x32 VMU LCD framebuffer."""
    fb = bytearray(LCD_BYTES)
    for y in range(VM_H):
        row_top_off = (y * 2) * 6
        row_bot_off = (y * 2 + 1) * 6
        y1 = (y & 1) << 5
        for bx in range(6):
            top_byte = 0
            bot_byte = 0
            x_base = bx * 4
            for k in range(4):
                x = x_base + k
                tos = vm_eval_pixel(prog, x, y, t, sin_lut, dist_lut, ang_lut)
                idx = y1 | ((x & 1) << 4) | (tos >> 4)
                entry = bayer2x2[idx]
                top_byte = (top_byte << 2) | ((entry >> 2) & 0x03)
                bot_byte = (bot_byte << 2) | (entry & 0x03)
            fb[row_top_off + bx] = top_byte
            fb[row_bot_off + bx] = bot_byte
    return bytes(fb)


def vm_eval_grid_fast(prog: Sequence[int], t: int) -> np.ndarray:
    """Vectorized NumPy evaluator for 24x16 grid, bit-exact with vm_eval_pixel."""
    stk = np.zeros((STACK_DEPTH, VM_H, VM_W), dtype=np.uint8)
    sp = 0
    t_arr = np.full((VM_H, VM_W), t & 0xFF, dtype=np.uint8)

    def push(arr: np.ndarray) -> None:
        nonlocal sp
        if sp < STACK_DEPTH:
            stk[sp] = arr
            sp += 1
        else:
            stk[STACK_DEPTH - 1] = arr

    def pop() -> np.ndarray:
        nonlocal sp
        if sp > 0:
            sp -= 1
            return stk[sp].copy()
        return np.zeros((VM_H, VM_W), dtype=np.uint8)

    def peek() -> np.ndarray:
        return stk[sp - 1].copy() if sp > 0 else np.zeros((VM_H, VM_W), dtype=np.uint8)

    for op in prog:
        if op == OP_X:
            push(_X_GRID)
        elif op == OP_Y:
            push(_Y_GRID)
        elif op == OP_T:
            push(t_arr)
        elif op == OP_CX:
            push(_CX_GRID)
        elif op == OP_CY:
            push(_CY_GRID)
        elif op == OP_DIST:
            push(_DIST_NP)
        elif op == OP_ANG:
            push(_ANG_NP)
        elif op == OP_K1:
            push(np.full((VM_H, VM_W), 1, dtype=np.uint8))
        elif op == OP_K2:
            push(np.full((VM_H, VM_W), 2, dtype=np.uint8))
        elif op == OP_K3:
            push(np.full((VM_H, VM_W), 3, dtype=np.uint8))
        elif op == OP_K4:
            push(np.full((VM_H, VM_W), 4, dtype=np.uint8))
        elif op == OP_K7:
            push(np.full((VM_H, VM_W), 7, dtype=np.uint8))
        elif op == OP_K15:
            push(np.full((VM_H, VM_W), 15, dtype=np.uint8))
        elif op == OP_SIN:
            a = pop()
            push(_SIN_NP[a])
        elif op == OP_SHR1:
            push(pop() >> np.uint8(1))
        elif op == OP_SHR2:
            push(pop() >> np.uint8(2))
        elif op == OP_SHL1:
            push((pop() << np.uint8(1)) & np.uint8(0xFF))
        elif op == OP_SHL2:
            push((pop() << np.uint8(2)) & np.uint8(0xFF))
        elif op == OP_ADD:
            b = pop()
            a = pop()
            push(((a.astype(np.uint16) + b.astype(np.uint16)) & 0xFF).astype(np.uint8))
        elif op == OP_SUB:
            b = pop()
            a = pop()
            push(((a.astype(np.int16) - b.astype(np.int16)) & 0xFF).astype(np.uint8))
        elif op == OP_MUL:
            b = pop()
            a = pop()
            push(((a.astype(np.uint16) * b.astype(np.uint16)) & 0xFF).astype(np.uint8))
        elif op == OP_XOR:
            b = pop()
            a = pop()
            push(np.bitwise_xor(a, b))
        elif op == OP_AND:
            b = pop()
            a = pop()
            push(np.bitwise_and(a, b))
        elif op == OP_OR:
            b = pop()
            a = pop()
            push(np.bitwise_or(a, b))
        elif op == OP_AVG:
            b = pop()
            a = pop()
            push(((a.astype(np.uint16) + b.astype(np.uint16)) >> 1).astype(np.uint8))
        elif op == OP_DUP:
            push(peek())
        elif op == OP_SWAP:
            if sp >= 2:
                tmp = stk[sp - 1].copy()
                stk[sp - 1] = stk[sp - 2]
                stk[sp - 2] = tmp
        elif op == OP_HALT:
            break

    return peek()


def grid_to_lcd_fb(tos_grid: np.ndarray) -> bytes:
    """Convert 24x16 uint8 grid to 192-byte 48x32 VMU LCD framebuffer via BAYER2X2_LUT."""
    idx = _PHASE_GRID | (tos_grid >> np.uint8(4))
    entries = _BAYER_NP[idx]  # (16, 24), 0b0000_TTBB
    top2 = (entries >> 2) & 0x03
    bot2 = entries & 0x03
    # Pack 4 logical pixels -> 1 byte (8 physical pixels)
    top2_g = top2.reshape(VM_H, 6, 4)
    bot2_g = bot2.reshape(VM_H, 6, 4)
    top_bytes = (top2_g[:, :, 0] << 6) | (top2_g[:, :, 1] << 4) | (top2_g[:, :, 2] << 2) | top2_g[:, :, 3]
    bot_bytes = (bot2_g[:, :, 0] << 6) | (bot2_g[:, :, 1] << 4) | (bot2_g[:, :, 2] << 2) | bot2_g[:, :, 3]
    fb = np.empty((LCD_H, 6), dtype=np.uint8)
    fb[0::2, :] = top_bytes
    fb[1::2, :] = bot_bytes
    return fb.tobytes()


def vm_render_frame_fast(prog: Sequence[int], t: int) -> bytes:
    return grid_to_lcd_fb(vm_eval_grid_fast(prog, t))


def lcd_sha256(fb: bytes) -> str:
    assert len(fb) == LCD_BYTES
    return hashlib.sha256(fb).hexdigest()


def lcd_fb_to_bits(fb: bytes) -> np.ndarray:
    """Unpack 192B framebuffer to (32, 48) uint8 binary array (0 or 1)."""
    arr = np.frombuffer(fb, dtype=np.uint8).reshape(LCD_H, 6)
    return np.unpackbits(arr, axis=1)


def render_olive_lcd(fb: bytes, scale: int = 4, pixel_grid: bool = True) -> Image.Image:
    """Render 192B framebuffer onto an authentic Dreamcast VMU olive LCD PIL Image."""
    bits = lcd_fb_to_bits(fb)
    h, w = LCD_H * scale, LCD_W * scale
    rgb = np.empty((h, w, 3), dtype=np.uint8)
    bg = np.array(VMU_BG_RGB, dtype=np.uint8)
    fg = np.array(VMU_FG_RGB, dtype=np.uint8)
    up = np.repeat(np.repeat(bits, scale, axis=0), scale, axis=1)
    rgb[up == 0] = bg
    rgb[up == 1] = fg
    if pixel_grid and scale >= 4:
        # Subtle LCD sub-pixel gridlines
        grid_bg = np.clip(bg.astype(np.int16) - 10, 0, 255).astype(np.uint8)
        rgb[scale - 1 :: scale, :] = (rgb[scale - 1 :: scale, :].astype(np.int16) * 7 + grid_bg) // 8
        rgb[:, scale - 1 :: scale] = (rgb[:, scale - 1 :: scale].astype(np.int16) * 7 + grid_bg) // 8
    return Image.fromarray(rgb, mode="RGB")


# ---------------------------------------------------------------------------
# Engine A: Pure-Integer 1.58-Bit MinGRU + INT4 EMB / LM_HEAD (VBC1 v1)
# ---------------------------------------------------------------------------

@dataclass
class TernaryBlock:
    M: int
    K: int
    W_trits: np.ndarray  # (M, K) int8 in {-1, 0, +1}
    bias: np.ndarray     # (M,) int8 in [-127, 127]
    scale: int           # uint8 1..255
    shift: int           # uint8 8..15


@dataclass
class Int4Block:
    M: int
    K: int
    W_i4: np.ndarray     # (M, K) int8 in [-7, +7]
    bias: np.ndarray     # (M,) int8 in [-127, 127]
    scale: int           # uint8 1..255
    shift: int           # uint8 8..15


@dataclass
class LayerWeights:
    W_z: TernaryBlock
    W_h: TernaryBlock
    W_o: TernaryBlock
    ffn_pairs: List[Tuple[TernaryBlock, TernaryBlock]]


@dataclass
class VBCModel:
    L: int
    D: int
    D_ff: int
    n_ffn: int
    V: int
    M_out: int
    n_vibes: int
    top_k: int
    min_len: int
    max_len: int
    flags: int
    default_temp: int
    mnem: List[str]
    bayer2x2: List[int]
    sigmoid: List[int]
    tanh: List[int]
    exp_lut: List[int]
    sin_lut: List[int]
    dist_lut: List[int]
    ang_lut: List[int]
    emb_lut: np.ndarray          # (16,) int8
    emb_idx: np.ndarray          # (V, D) uint8 in 0..15
    layers: List[LayerWeights]
    lm_head: Int4Block


def pack_ternary_block(blk: TernaryBlock) -> bytes:
    assert blk.K % 4 == 0
    M, K = blk.M, blk.K
    out = bytearray()
    for m in range(M):
        row = blk.W_trits[m]
        for k in range(0, K, 4):
            b = 0
            for j in range(4):
                w = int(row[k + j])
                code = 1 if w > 0 else (2 if w < 0 else 0)
                b |= code << (2 * j)
            out.append(b)
    for m in range(M):
        out.append(int(blk.bias[m]) & 0xFF)
    out.append(blk.scale & 0xFF)
    out.append(blk.shift & 0xFF)
    return bytes(out)


def unpack_ternary_block(buf: bytes, off: int, M: int, K: int) -> Tuple[TernaryBlock, int]:
    assert K % 4 == 0
    W = np.zeros((M, K), dtype=np.int8)
    k4 = K // 4
    lut = (0, 1, -1, 0)
    for m in range(M):
        for g in range(k4):
            b = buf[off]
            off += 1
            W[m, g * 4 + 0] = lut[b & 3]
            W[m, g * 4 + 1] = lut[(b >> 2) & 3]
            W[m, g * 4 + 2] = lut[(b >> 4) & 3]
            W[m, g * 4 + 3] = lut[(b >> 6) & 3]
    bias = np.array([to_i8(buf[off + m]) for m in range(M)], dtype=np.int8)
    off += M
    scale = buf[off]
    shift = buf[off + 1]
    off += 2
    return TernaryBlock(M, K, W, bias, scale, shift), off


def pack_int4_signmag_block(blk: Int4Block) -> bytes:
    assert blk.K % 2 == 0
    M, K = blk.M, blk.K
    out = bytearray()
    for m in range(M):
        row = blk.W_i4[m]
        for k in range(0, K, 2):
            v0 = int(row[k])
            v1 = int(row[k + 1])
            n0 = ((1 << 3) | (-v0)) if v0 < 0 else (v0 & 7)
            n1 = ((1 << 3) | (-v1)) if v1 < 0 else (v1 & 7)
            out.append((n0 & 0x0F) | ((n1 & 0x0F) << 4))
    for m in range(M):
        out.append(int(blk.bias[m]) & 0xFF)
    out.append(blk.scale & 0xFF)
    out.append(blk.shift & 0xFF)
    return bytes(out)


def unpack_int4_signmag_block(buf: bytes, off: int, M: int, K: int) -> Tuple[Int4Block, int]:
    assert K % 2 == 0
    W = np.zeros((M, K), dtype=np.int8)
    k2 = K // 2
    for m in range(M):
        for g in range(k2):
            b = buf[off]
            off += 1
            for j, nib in enumerate((b & 0x0F, (b >> 4) & 0x0F)):
                mag = nib & 7
                W[m, g * 2 + j] = -mag if (nib & 8) else mag
    bias = np.array([to_i8(buf[off + m]) for m in range(M)], dtype=np.int8)
    off += M
    scale = buf[off]
    shift = buf[off + 1]
    off += 2
    return Int4Block(M, K, W, bias, scale, shift), off


def pack_vbc(model: VBCModel) -> bytes:
    mnem_bytes = b"".join(m.encode("ascii")[:4].ljust(4, b" ") for m in model.mnem)
    assert len(mnem_bytes) == model.V * 4

    bayer_bytes = bytes(model.bayer2x2)
    assert len(bayer_bytes) == 64

    luts_bytes = (
        bytes(model.sigmoid)
        + bytes(x & 0xFF for x in model.tanh)
        + bytes(model.exp_lut)
    )
    assert len(luts_bytes) == 768

    sin_bytes = bytes(model.sin_lut)
    dist_bytes = bytes(model.dist_lut)
    ang_bytes = bytes(model.ang_lut)
    assert len(sin_bytes) == 256 and len(dist_bytes) == 384 and len(ang_bytes) == 384

    # INT4 embeddings: 16B LUT + V*(D/2) packed nibbles
    emb_out = bytearray(int(x) & 0xFF for x in model.emb_lut)
    for v in range(model.V):
        row = model.emb_idx[v]
        for k in range(0, model.D, 2):
            emb_out.append((int(row[k]) & 0x0F) | ((int(row[k + 1]) & 0x0F) << 4))
    emb_bytes = bytes(emb_out)

    layers_out = bytearray()
    for ly in model.layers:
        layers_out += pack_ternary_block(ly.W_z)
        layers_out += pack_ternary_block(ly.W_h)
        layers_out += pack_ternary_block(ly.W_o)
        for w_up, w_dn in ly.ffn_pairs:
            layers_out += pack_ternary_block(w_up)
            layers_out += pack_ternary_block(w_dn)
    layers_bytes = bytes(layers_out)

    lm_bytes = pack_int4_signmag_block(model.lm_head)

    off_mnem = 0x0040
    off_bayer = off_mnem + len(mnem_bytes)
    off_luts = off_bayer + len(bayer_bytes)
    assert off_luts == 0x0100, f"Expected page-aligned off_luts=0x0100, got {hex(off_luts)}"
    off_sin = off_luts + len(luts_bytes)
    assert off_sin == 0x0400
    off_dist = off_sin + len(sin_bytes)
    off_ang = off_dist + len(dist_bytes)
    off_emb = off_ang + len(ang_bytes)
    off_layers = off_emb + len(emb_bytes)
    off_lm_head = off_layers + len(layers_bytes)
    total_bytes = off_lm_head + len(lm_bytes)

    hdr = struct.pack(
        "<4sBBBBBBBBBBBBHHHHHHHHHHHB25s",
        MAGIC,
        VERSION,
        model.L,
        model.D,
        model.D_ff,
        model.n_ffn,
        model.V,
        model.M_out,
        model.n_vibes,
        model.top_k,
        model.min_len,
        model.max_len,
        model.flags,
        off_mnem,
        off_luts,
        off_sin,
        off_dist,
        off_ang,
        off_bayer,
        off_emb,
        off_layers,
        off_lm_head,
        total_bytes,
        0,  # crc16 placeholder
        model.default_temp,
        b"\x00" * 25,
    )
    assert len(hdr) == 64

    body = (
        mnem_bytes
        + bayer_bytes
        + luts_bytes
        + sin_bytes
        + dist_bytes
        + ang_bytes
        + emb_bytes
        + layers_bytes
        + lm_bytes
    )
    blob = bytearray(hdr + body)
    assert len(blob) == total_bytes
    crc = crc16_ccitt(bytes(blob))
    struct.pack_into("<H", blob, 0x24, crc)
    return bytes(blob)


def load_vbc(path_or_bytes: str | Path | bytes) -> Tuple[VBCModel, int]:
    data = path_or_bytes if isinstance(path_or_bytes, (bytes, bytearray)) else Path(path_or_bytes).read_bytes()
    hdr = struct.unpack_from("<4sBBBBBBBBBBBBHHHHHHHHHHHB25s", data, 0)
    (
        magic, ver, L, D, D_ff, n_ffn, V, M_out, n_vibes, top_k, min_len, max_len, flags,
        off_mnem, off_luts, off_sin, off_dist, off_ang, off_bayer, off_emb, off_layers,
        off_lm_head, total_bytes, crc_stored, default_temp, _reserved,
    ) = hdr
    assert magic == MAGIC, f"Bad magic: {magic!r}"
    assert ver == VERSION, f"Bad version: {ver}"
    assert len(data) == total_bytes, f"Length mismatch: {len(data)} != {total_bytes}"

    check_buf = bytearray(data)
    struct.pack_into("<H", check_buf, 0x24, 0)
    crc_calc = crc16_ccitt(bytes(check_buf))
    assert crc_calc == crc_stored, f"CRC16 mismatch: calc=0x{crc_calc:04X} stored=0x{crc_stored:04X}"

    mnem = [data[off_mnem + i * 4 : off_mnem + (i + 1) * 4].decode("ascii") for i in range(V)]
    bayer2x2 = list(data[off_bayer : off_bayer + 64])
    sigmoid = list(data[off_luts : off_luts + 256])
    tanh = [to_i8(b) for b in data[off_luts + 256 : off_luts + 512]]
    exp_lut = list(data[off_luts + 512 : off_luts + 768])
    sin_lut = list(data[off_sin : off_sin + 256])
    dist_lut = list(data[off_dist : off_dist + 384])
    ang_lut = list(data[off_ang : off_ang + 384])

    emb_lut = np.array([to_i8(b) for b in data[off_emb : off_emb + 16]], dtype=np.int8)
    emb_idx = np.zeros((V, D), dtype=np.uint8)
    p = off_emb + 16
    for v in range(V):
        for g in range(D // 2):
            b = data[p]
            p += 1
            emb_idx[v, g * 2] = b & 0x0F
            emb_idx[v, g * 2 + 1] = (b >> 4) & 0x0F

    layers: List[LayerWeights] = []
    p = off_layers
    for _ in range(L):
        W_z, p = unpack_ternary_block(data, p, D, D)
        W_h, p = unpack_ternary_block(data, p, D, D)
        W_o, p = unpack_ternary_block(data, p, D, D)
        pairs = []
        for _f in range(n_ffn):
            W_up, p = unpack_ternary_block(data, p, D_ff, D)
            W_dn, p = unpack_ternary_block(data, p, D, D_ff)
            pairs.append((W_up, W_dn))
        layers.append(LayerWeights(W_z, W_h, W_o, pairs))
    assert p == off_lm_head, f"Layers end mismatch: {p} != {off_lm_head}"

    lm_head, p = unpack_int4_signmag_block(data, off_lm_head, M_out, D)
    assert p == total_bytes, f"LM head end mismatch: {p} != {total_bytes}"

    return (
        VBCModel(
            L=L, D=D, D_ff=D_ff, n_ffn=n_ffn, V=V, M_out=M_out, n_vibes=n_vibes,
            top_k=top_k, min_len=min_len, max_len=max_len, flags=flags,
            default_temp=default_temp, mnem=mnem, bayer2x2=bayer2x2,
            sigmoid=sigmoid, tanh=tanh, exp_lut=exp_lut,
            sin_lut=sin_lut, dist_lut=dist_lut, ang_lut=ang_lut,
            emb_lut=emb_lut, emb_idx=emb_idx, layers=layers, lm_head=lm_head,
        ),
        crc_stored,
    )


def _scaled_dot_vec(W: np.ndarray, vec: np.ndarray, bias: np.ndarray, scale: int, shift: int) -> np.ndarray:
    """Bit-exact VSSM v3 scaled_dot over all rows of W."""
    acc = (W.astype(np.int32) @ vec.astype(np.int32))
    neg = acc < 0
    mag = np.where(neg, -acc, acc)
    q = (mag * int(scale)) >> int(shift)
    val = np.where(neg, -q, q) + bias.astype(np.int32)
    return np.clip(val, -127, 127).astype(np.int8)


def state_crc16(h: List[np.ndarray]) -> int:
    raw = b"".join(bytes(int(v) & 0xFF for v in layer_h) for layer_h in h)
    return crc16_ccitt(raw)


def step_token(model: VBCModel, tok: int, h: List[np.ndarray]) -> List[int]:
    """Bit-exact Engine A forward pass (updates h in-place, returns int8[M_out] logits)."""
    x = model.emb_lut[model.emb_idx[tok]].copy()

    sig = model.sigmoid
    th = model.tanh

    for l in range(model.L):
        ly = model.layers[l]
        z_pre = _scaled_dot_vec(ly.W_z.W_trits, x, ly.W_z.bias, ly.W_z.scale, ly.W_z.shift)
        h_pre = _scaled_dot_vec(ly.W_h.W_trits, x, ly.W_h.bias, ly.W_h.scale, ly.W_h.shift)

        hl = h[l]
        for i in range(model.D):
            z = sig[int(z_pre[i]) + 128]
            ht = th[int(h_pre[i]) + 128]
            h_u = (int(hl[i]) & 0xFF) ^ 0x80
            ht_u = (int(ht) & 0xFF) ^ 0x80
            num = (255 - z) * h_u + z * ht_u + 128
            hl[i] = to_i8((num >> 8) ^ 0x80)

        o_delta = _scaled_dot_vec(ly.W_o.W_trits, hl, ly.W_o.bias, ly.W_o.scale, ly.W_o.shift)
        x = np.clip(x.astype(np.int32) + o_delta.astype(np.int32), -127, 127).astype(np.int8)

        for w_up, w_dn in ly.ffn_pairs:
            tmp = _scaled_dot_vec(w_up.W_trits, x, w_up.bias, w_up.scale, w_up.shift)
            tmp = np.maximum(tmp, 0).astype(np.int8)
            d_delta = _scaled_dot_vec(w_dn.W_trits, tmp, w_dn.bias, w_dn.scale, w_dn.shift)
            x = np.clip(x.astype(np.int32) + d_delta.astype(np.int32), -127, 127).astype(np.int8)

    # INT4 sign-magnitude LM head with pre-shift x >> 1 (arithmetic)
    x_s7 = (x.astype(np.int32) >> 1).astype(np.int8)
    logits = _scaled_dot_vec(
        model.lm_head.W_i4, x_s7, model.lm_head.bias, model.lm_head.scale, model.lm_head.shift
    )
    return [int(v) for v in logits]


def generate_program(
    model: VBCModel,
    vibe_id: int,
    seed_u16: int,
    temp_mul: Optional[int] = None,
    record_trace: bool = False,
) -> Tuple[List[int], int, List[dict]]:
    """Bit-exact deterministic program generation (SPEC.md §6)."""
    if temp_mul is None:
        temp_mul = model.default_temp

    h = [np.zeros(model.D, dtype=np.int8) for _ in range(model.L)]
    rng = init_rng(vibe_id, seed_u16)
    tok = model.M_out + vibe_id
    prog: List[int] = []
    trace: List[dict] = []

    for step in range(model.max_len):
        if step == model.max_len - 1:
            prog.append(OP_HALT)
            if record_trace:
                trace.append({
                    "step": step,
                    "in_tok": tok,
                    "forced_halt": True,
                    "out_tok": OP_HALT,
                    "rng_after": rng,
                    "state_crc16": state_crc16(h),
                })
            break

        logits = step_token(model, tok, h)
        if step < model.min_len:
            logits[OP_HALT] = -128

        # Top-K insertion (lower token ID wins ties via strict '>')
        K = model.top_k
        top_idx = [0] * K
        top_val = [-129] * K
        for v in range(model.M_out):
            lv = logits[v]
            for p in range(K):
                if lv > top_val[p]:
                    for q in range(K - 1, p, -1):
                        top_idx[q] = top_idx[q - 1]
                        top_val[q] = top_val[q - 1]
                    top_idx[p] = v
                    top_val[p] = lv
                    break

        if temp_mul == 0:
            next_tok = top_idx[0]
        else:
            max_l = top_val[0]
            weights = [0] * K
            sum_w = 0
            for i in range(K):
                d = min(255, (max_l - top_val[i]) * temp_mul)
                w = model.exp_lut[d]
                weights[i] = w
                sum_w += w
            rng = lfsr_step(rng)
            thresh = ((rng & 0xFF) * sum_w) >> 8
            acc = 0
            next_tok = top_idx[K - 1]
            for i in range(K):
                acc += weights[i]
                if acc > thresh:
                    next_tok = top_idx[i]
                    break

        prog.append(next_tok)
        if record_trace:
            trace.append({
                "step": step,
                "in_tok": tok,
                "out_tok": next_tok,
                "top8_idx": list(top_idx),
                "top8_val": list(top_val),
                "rng_after": rng,
                "state_crc16": state_crc16(h),
            })

        if next_tok == OP_HALT:
            break
        tok = next_tok

    return prog, rng, trace


# ---------------------------------------------------------------------------
# Golden Test Builder & Synthetic Binary Generator
# ---------------------------------------------------------------------------

HANDCRAFTED_VM_TESTS = [
    ("plasma_demo", "X SHL2 T ADD SIN Y SHL2 T SUB SIN AVG HALT"),
    ("radar_demo", "DIST K2 MUL T SHL1 SUB ANG ADD SIN HALT"),
    ("waves_demo", "X SHL2 T ADD SIN SHR2 Y SHL2 ADD SIN HALT"),
    ("matrix_demo", "X T ADD Y T SUB XOR K15 MUL SIN HALT"),
    ("edge_stack", "CX CY ADD K7 MUL T XOR DUP SHR1 AVG SWAP SUB HALT"),
]


def build_golden_json(model: VBCModel, crc16: int, total_bytes: int, cases: List[Tuple[int, int, int]]) -> dict:
    vm_unit_tests = []
    for name, asm_str in HANDCRAFTED_VM_TESTS:
        prog = parse_asm(asm_str)
        fb0 = vm_render_frame_scalar(prog, 0, model.sin_lut, model.dist_lut, model.ang_lut, model.bayer2x2)
        fb8 = vm_render_frame_scalar(prog, 8, model.sin_lut, model.dist_lut, model.ang_lut, model.bayer2x2)
        assert fb0 == vm_render_frame_fast(prog, 0)
        assert fb8 == vm_render_frame_fast(prog, 8)
        p0 = vm_eval_piezo(prog, 0, model.sin_lut, model.dist_lut, model.ang_lut)
        p8 = vm_eval_piezo(prog, 8, model.sin_lut, model.dist_lut, model.ang_lut)
        vm_unit_tests.append({
            "name": name,
            "asm": disasm(prog),
            "prog": prog,
            "t0": {"lcd_sha256": lcd_sha256(fb0), "audio_tos": p0[0], "t1lr": p0[1], "t1lc": p0[2]},
            "t8": {"lcd_sha256": lcd_sha256(fb8), "audio_tos": p8[0], "t1lr": p8[1], "t1lc": p8[2]},
        })

    e2e_cases = []
    for vibe_id, seed_u16, temp_mul in cases:
        prog, final_rng, trace = generate_program(model, vibe_id, seed_u16, temp_mul, record_trace=True)
        fb0 = vm_render_frame_scalar(prog, 0, model.sin_lut, model.dist_lut, model.ang_lut, model.bayer2x2)
        fb8 = vm_render_frame_scalar(prog, 8, model.sin_lut, model.dist_lut, model.ang_lut, model.bayer2x2)
        assert fb0 == vm_render_frame_fast(prog, 0)
        assert fb8 == vm_render_frame_fast(prog, 8)
        p0 = vm_eval_piezo(prog, 0, model.sin_lut, model.dist_lut, model.ang_lut)
        p8 = vm_eval_piezo(prog, 8, model.sin_lut, model.dist_lut, model.ang_lut)
        e2e_cases.append({
            "vibe_id": vibe_id,
            "vibe": VIBE_NAMES[vibe_id],
            "seed": seed_u16,
            "temp_mul": temp_mul,
            "init_rng": init_rng(vibe_id, seed_u16),
            "prog": prog,
            "asm": disasm(prog),
            "final_rng": final_rng,
            "trace": trace,
            "t0": {"lcd_sha256": lcd_sha256(fb0), "audio_tos": p0[0], "t1lr": p0[1], "t1lc": p0[2]},
            "t8": {"lcd_sha256": lcd_sha256(fb8), "audio_tos": p8[0], "t1lr": p8[1], "t1lc": p8[2]},
        })

    return {
        "spec": "VBC1-v1",
        "total_bytes": total_bytes,
        "crc16": f"0x{crc16:04X}",
        "default_temp": model.default_temp,
        "vm_unit_tests": vm_unit_tests,
        "cases": e2e_cases,
    }


def make_synthetic_model(seed: int = 1998) -> VBCModel:
    """Create a deterministic random VBC1 model for early LC8670 ROM bring-up."""
    rng = np.random.default_rng(seed)
    L, D, D_ff, n_ffn, V, M_out = DEFAULT_L, DEFAULT_D, DEFAULT_D_FF, DEFAULT_N_FFN, DEFAULT_V, DEFAULT_M_OUT

    emb_lut = np.linspace(-112, 112, 16).round().astype(np.int8)
    emb_idx = rng.integers(0, 16, size=(V, D), dtype=np.uint8)

    def rand_ternary(M: int, K: int) -> TernaryBlock:
        W = rng.choice(np.array([-1, 0, 1], dtype=np.int8), size=(M, K), p=[0.3, 0.4, 0.3])
        bias = rng.integers(-24, 25, size=M, dtype=np.int8)
        scale = int(rng.integers(40, 120))
        shift = 10
        return TernaryBlock(M, K, W, bias, scale, shift)

    layers = []
    for _ in range(L):
        pairs = [(rand_ternary(D_ff, D), rand_ternary(D, D_ff)) for _ in range(n_ffn)]
        layers.append(LayerWeights(rand_ternary(D, D), rand_ternary(D, D), rand_ternary(D, D), pairs))

    W_lm = rng.integers(-7, 8, size=(M_out, D), dtype=np.int8)
    b_lm = rng.integers(-20, 21, size=M_out, dtype=np.int8)
    lm_head = Int4Block(M_out, D, W_lm, b_lm, scale=80, shift=11)

    luts = build_luts()
    return VBCModel(
        L=L, D=D, D_ff=D_ff, n_ffn=n_ffn, V=V, M_out=M_out, n_vibes=DEFAULT_N_VIBES,
        top_k=DEFAULT_TOP_K, min_len=DEFAULT_MIN_LEN, max_len=DEFAULT_MAX_LEN,
        flags=DEFAULT_FLAGS, default_temp=DEFAULT_TEMP, mnem=list(MNEMONICS_4B),
        bayer2x2=luts["bayer2x2"], sigmoid=luts["sigmoid"], tanh=luts["tanh"],
        exp_lut=luts["exp"], sin_lut=luts["sin"], dist_lut=luts["dist"], ang_lut=luts["ang"],
        emb_lut=emb_lut, emb_idx=emb_idx, layers=layers, lm_head=lm_head,
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--make-synthetic", action="store_true")
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).parent / "out")
    args = ap.parse_args()

    if args.make_synthetic:
        args.out_dir.mkdir(parents=True, exist_ok=True)
        model = make_synthetic_model(1998)
        blob = pack_vbc(model)
        bin_path = args.out_dir / "synthetic_vbc.bin"
        bin_path.write_bytes(blob)

        # Round-trip reload verification
        reloaded, crc = load_vbc(bin_path)
        cases = [
            (0, 0x0001, 2),
            (1, 0x0002, 2),
            (2, 0x0003, 2),
            (3, 0x0004, 2),
            (0, 0x0000, 0),  # greedy argmax + zero seed
            (2, 0x1998, 1),  # T=1.0
        ]
        golden = build_golden_json(reloaded, crc, len(blob), cases)
        golden_path = args.out_dir / "synthetic_golden.json"
        golden_path.write_text(json.dumps(golden, indent=2) + "\n")
        print(f"Wrote {bin_path} ({len(blob)} B, CRC16=0x{crc:04X}) and {golden_path} ({len(cases)} e2e + {len(HANDCRAFTED_VM_TESTS)} VM tests)")


if __name__ == "__main__":
    main()
