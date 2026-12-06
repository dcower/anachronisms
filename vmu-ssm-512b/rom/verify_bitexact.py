"""Bit-exact verification harness for `r/VMU` (VSSM v1 & v2: L<=3, D<=64, D_ff<=48,
V<=255, tok_bytes=4|6, top_k=4|12, Bank 0 h[2] at $C0..$FF, subreddit conditioning).
"""

from __future__ import annotations

import argparse
import math
import random
import struct
from pathlib import Path
from typing import Dict, List, Tuple

from build_rom import build_vms
from vmu_emu import BTN_A, VMUEmulator, calc_vms_crc16, validate_vms_header

ROM_DIR = Path(__file__).resolve().parent
SUB_START_TOKS = [4, 5, 6, 7, 0]


def i8(x: int) -> int:
    x &= 0xFF
    return x - 256 if x >= 128 else x


def clamp_i7(x: int) -> int:
    return -127 if x < -127 else (127 if x > 127 else x)


def unpack_ternary_row(buf: bytes, offset: int, k: int) -> List[int]:
    out = []
    for bi in range(k // 4):
        b = buf[offset + bi]
        for s in (0, 2, 4, 6):
            code = (b >> s) & 3
            out.append(1 if code == 1 else (-1 if code == 2 else 0))
    return out


def pack_ternary_matrix(mat: List[List[int]]) -> bytes:
    out = bytearray()
    for row in mat:
        assert len(row) % 4 == 0
        for i in range(0, len(row), 4):
            b = 0
            for j in range(4):
                v = row[i + j]
                code = 1 if v > 0 else (2 if v < 0 else 0)
                b |= code << (2 * j)
            out.append(b)
    return bytes(out)


def scaled_ternary_dot(
    buf: bytes, w_off: int, x: List[int], bias: int, scale_u8: int, shift_u8: int
) -> int:
    w = unpack_ternary_row(buf, w_off, len(x))
    acc = 0
    for wi, xi in zip(w, x):
        if wi == 1:
            acc += xi
        elif wi == -1:
            acc -= xi
    mag = abs(acc)
    q = (mag * scale_u8) >> shift_u8
    val = -q if acc < 0 else q
    return clamp_i7(val + bias)


class RefSSM:
    def __init__(self, data: bytes):
        self.data = data
        assert data[:4] == b"VSSM"
        (
            self.ver,
            self.L,
            self.D,
            self.D_ff,
            self.V,
            tok_bytes_raw,
            self.off_vocab,
            self.off_luts,
            self.off_emb,
            self.off_layers,
            self.off_lm_head,
            self.total_bytes,
            self.crc16,
        ) = struct.unpack_from("<BBBBBBHHHHHHH", data, 4)
        self.tok_bytes = tok_bytes_raw if tok_bytes_raw > 0 else 4
        top_k_raw = data[0x18]
        self.top_k = top_k_raw if top_k_raw > 0 else 4

        self.vocab = []
        for v in range(self.V):
            raw = data[self.off_vocab + v * self.tok_bytes : self.off_vocab + (v + 1) * self.tok_bytes]
            self.vocab.append(raw.split(b"\x00", 1)[0].decode("ascii", errors="replace"))
        self.sig_lut = list(data[self.off_luts : self.off_luts + 256])
        self.tanh_lut = [i8(b) for b in data[self.off_luts + 256 : self.off_luts + 512]]
        self.exp_lut = list(data[self.off_luts + 512 : self.off_luts + 768])

    def _parse_mat(self, off: int, m: int, k: int) -> Tuple[int, int, int, int, int]:
        w_off = off
        b_off = off + m * (k // 4)
        scale_u8 = self.data[b_off + m]
        shift_u8 = self.data[b_off + m + 1]
        next_off = b_off + m + 2
        return w_off, b_off, scale_u8, shift_u8, next_off

    def generate(
        self, seed: int, temp_mul: int = 2, start_tok: int = 4, max_steps: int = 60, max_chars: int = 48
    ) -> Dict[str, object]:
        rng = seed & 0xFFFF
        if rng == 0:
            rng = 0xACE1
        h = [[0] * self.D for _ in range(self.L)]
        tok = start_tok
        tokens = []
        text = ""
        col, row, chars = 0, 1, 0  # Rows 1..4 on LCD!

        for _ in range(max_steps):
            e_off = self.off_emb + tok * self.D
            x = [i8(self.data[e_off + i]) for i in range(self.D)]

            cur = self.off_layers
            for l in range(self.L):
                wz_w, wz_b, wz_s, wz_sh, cur = self._parse_mat(cur, self.D, self.D)
                wh_w, wh_b, wh_s, wh_sh, cur = self._parse_mat(cur, self.D, self.D)
                for i in range(self.D):
                    pre_z = scaled_ternary_dot(
                        self.data, wz_w + i * (self.D // 4), x, i8(self.data[wz_b + i]), wz_s, wz_sh
                    )
                    pre_h = scaled_ternary_dot(
                        self.data, wh_w + i * (self.D // 4), x, i8(self.data[wh_b + i]), wh_s, wh_sh
                    )
                    z = self.sig_lut[(pre_z & 0xFF) ^ 0x80]
                    ht = self.tanh_lut[(pre_h & 0xFF) ^ 0x80]
                    hu = (h[l][i] & 0xFF) ^ 0x80
                    htu = (ht & 0xFF) ^ 0x80
                    h_new_u = ((((255 - z) * hu + z * htu + 128) >> 8) ^ 0x80) & 0xFF
                    h[l][i] = i8(h_new_u)

                wo_w, wo_b, wo_s, wo_sh, cur = self._parse_mat(cur, self.D, self.D)
                for j in range(self.D):
                    d = scaled_ternary_dot(
                        self.data, wo_w + j * (self.D // 4), h[l], i8(self.data[wo_b + j]), wo_s, wo_sh
                    )
                    x[j] = clamp_i7(x[j] + d)

                wup_w, wup_b, wup_s, wup_sh, cur = self._parse_mat(cur, self.D_ff, self.D)
                tmp = [0] * self.D_ff
                for m in range(self.D_ff):
                    d = scaled_ternary_dot(
                        self.data, wup_w + m * (self.D // 4), x, i8(self.data[wup_b + m]), wup_s, wup_sh
                    )
                    tmp[m] = max(0, d)

                wdn_w, wdn_b, wdn_s, wdn_sh, cur = self._parse_mat(cur, self.D, self.D_ff)
                for j in range(self.D):
                    d = scaled_ternary_dot(
                        self.data, wdn_w + j * (self.D_ff // 4), tmp, i8(self.data[wdn_b + j]), wdn_s, wdn_sh
                    )
                    x[j] = clamp_i7(x[j] + d)

            # LM head + Top-K
            lm_w, lm_b, lm_s, lm_sh, _ = self._parse_mat(self.off_lm_head, self.V, self.D)
            top: List[Tuple[int, int]] = []
            for v in range(self.V):
                logit = scaled_ternary_dot(
                    self.data, lm_w + v * (self.D // 4), x, i8(self.data[lm_b + v]), lm_s, lm_sh
                )
                if len(top) < self.top_k:
                    top.append((logit, v))
                    top.sort(key=lambda t: (-t[0], t[1]))
                elif logit > top[-1][0]:
                    top[-1] = (logit, v)
                    top.sort(key=lambda t: (-t[0], t[1]))

            if temp_mul == 0:
                tok = top[0][1]
            else:
                rng = (rng >> 1) ^ (0xB400 if (rng & 1) else 0)
                w_list = [
                    self.exp_lut[min(255, ((top[0][0] - top[k][0]) & 0xFF) * temp_mul)]
                    for k in range(self.top_k)
                ]
                s = sum(w_list)
                thresh = ((rng & 0xFF) * s) >> 8
                cum = 0
                tok = top[-1][1]
                for k in range(self.top_k):
                    cum += w_list[k]
                    if cum > thresh:
                        tok = top[k][1]
                        break

            tokens.append(tok)
            if tok == 1:
                break

            piece = self.vocab[tok]
            for ch in piece:
                if ch == "\n":
                    col = 0
                    row += 1
                    text += "\n"
                    if row >= 5:
                        break
                else:
                    if col >= 12:
                        col = 0
                        row += 1
                    if row >= 5 or chars >= max_chars:
                        break
                    text += ch
                    col += 1
                    chars += 1
            if row >= 5 or chars >= max_chars:
                break

        return {
            "seed": seed,
            "temp_mul": temp_mul,
            "start_tok": start_tok,
            "tokens": tokens,
            "text": text,
            "final_h": bytes((v & 0xFF) for layer in h for v in layer),
            "final_x": bytes((v & 0xFF) for v in x),
            "final_rng": rng,
            "char_count": chars,
        }


def make_synthetic_v2_weights(
    L: int = 3, D: int = 64, D_ff: int = 48, V: int = 255, tok_bytes: int = 6, top_k: int = 12
) -> bytes:
    """Create a synthetic VSSM v2 weights binary matching #33/#40 for ROM smoke testing."""
    rng = random.Random(19982026)
    vocab_tokens = ["", "", "\n", " ", "", "", "", ""]
    single = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?'-:/")
    vocab_tokens.extend(single[:44])
    merges = [
        "WHAT ", "WHY ", "AITA ", "FOR ", "ELI5 ", "MY ", "BOSS ", "CAT ",
        "DREAM", "CAST ", "WIFI ", "TODAY", "NIGHT", "WATER", "BRAIN", "SLEEP",
        "MOVIE", "PIZZA", "DOG ", "JOKE ", "WALK ", "INTO ", "A BAR", "TIME ",
        "PEOPLE", "THINK ", "NEVER ", "ALWAYS", "WOULD ", "COULD ", "ABOUT ", "THING ",
    ]
    while len(vocab_tokens) < V:
        vocab_tokens.append(merges[(len(vocab_tokens) - 52) % len(merges)][:tok_bytes])

    vocab_bytes = bytearray()
    for t in vocab_tokens[:V]:
        b = t.encode("ascii")[:tok_bytes]
        vocab_bytes.extend(b + b"\x00" * (tok_bytes - len(b)))

    sig_lut = bytes(round(255 / (1.0 + math.exp(-((u - 128) / 32.0)))) for u in range(256))
    tanh_lut = bytes((round(127 * math.tanh((u - 128) / 32.0))) & 0xFF for u in range(256))
    exp_max = 21 if top_k == 12 else 63
    exp_lut = bytes(round(exp_max * math.exp(-d / 16.0)) for d in range(256))
    luts_bytes = sig_lut + tanh_lut + exp_lut

    emb_bytes = bytes(rng.randint(-96, 96) & 0xFF for _ in range(V * D))

    def rand_mat(m: int, k: int, scale: int = 140, shift: int = 11) -> bytes:
        mat = [[rng.choice([-1, 0, 0, 1]) for _ in range(k)] for _ in range(m)]
        w = pack_ternary_matrix(mat)
        b = bytes(rng.randint(-12, 12) & 0xFF for _ in range(m))
        return w + b + bytes([scale, shift])

    layers_bytes = bytearray()
    for _ in range(L):
        layers_bytes.extend(rand_mat(D, D, scale=160, shift=10))
        layers_bytes.extend(rand_mat(D, D, scale=160, shift=10))
        layers_bytes.extend(rand_mat(D, D, scale=130, shift=11))
        layers_bytes.extend(rand_mat(D_ff, D, scale=150, shift=10))
        layers_bytes.extend(rand_mat(D, D_ff, scale=130, shift=11))

    lm_bytes = rand_mat(V, D, scale=180, shift=10)

    off_vocab = 32
    off_luts = off_vocab + len(vocab_bytes)
    off_emb = off_luts + len(luts_bytes)
    off_layers = off_emb + len(emb_bytes)
    off_lm = off_layers + len(layers_bytes)
    total = off_lm + len(lm_bytes)

    hdr = struct.pack(
        "<4sBBBBBBHHHHHHHB7s",
        b"VSSM", 2, L, D, D_ff, V, tok_bytes,
        off_vocab, off_luts, off_emb, off_layers, off_lm, total, 0, top_k, b"\x00" * 7,
    )
    payload = bytearray(hdr + vocab_bytes + luts_bytes + emb_bytes + layers_bytes + lm_bytes)
    crc = calc_vms_crc16(bytes(payload), zero_offset=22)
    payload[22:24] = crc.to_bytes(2, "little")
    return bytes(payload)


def read_full_h(emu: VMUEmulator, L: int, D: int) -> bytes:
    b1_h0 = emu.read_ram(0, 0x0C)
    h = emu.read_ram_slice(1, b1_h0, min(L, 2) * D)
    if L >= 3:
        h += emu.read_ram_slice(0, 0xC0, D)
    return h


def verify_v2(
    weights_path: Path,
    out_vms: Path,
    cases: List[Tuple[int, int, int]],
    screenshot_dir: Path | None = None,
) -> None:
    build_vms(weights_path, out_vms)
    rom_bytes = out_vms.read_bytes()
    hdr = validate_vms_header(rom_bytes)
    assert hdr["crc16_valid"]

    ref = RefSSM(weights_path.read_bytes())
    print(
        f"Model: v{ref.ver} L={ref.L}, D={ref.D}, D_ff={ref.D_ff}, V={ref.V}, "
        f"tok_bytes={ref.tok_bytes}, top_k={ref.top_k}, weights={len(ref.data)}B"
    )

    # First verify boot splash renders cleanly and halts in ROM_STATUS=0!
    emu = VMUEmulator(rom_bytes)
    assert emu.run(500_000) == 2
    assert emu.read_ram(0, 0x68) == 0  # ROM_STATUS == splash
    if screenshot_dir is not None:
        screenshot_dir.mkdir(parents=True, exist_ok=True)
        emu.save_lcd_png(screenshot_dir / "vmu_splash.png", scale=10, bezel=True)
        print(f"  Saved boot splash: {screenshot_dir / 'vmu_splash.png'}")

    for seed, temp_mul, sub_idx in cases:
        start_tok = SUB_START_TOKS[sub_idx]
        ref_out = ref.generate(seed=seed, temp_mul=temp_mul, start_tok=start_tok)

        # Boot -> set SEED/TEMP/SUB -> press A to generate authentically!
        emu = VMUEmulator(rom_bytes)
        assert emu.run(500_000) == 2
        emu.state.ram[0][0x5E] = seed & 0xFF
        emu.state.ram[0][0x5F] = (seed >> 8) & 0xFF
        emu.state.ram[0][0x60] = temp_mul & 0xFF
        emu.state.ram[0][0x61] = sub_idx & 0xFF
        emu.state.cycles = 0
        emu.state.mul_count = 0
        emu.state.ldc_count = 0
        emu.state.buzz_count = 0
        emu.set_buttons(BTN_A)
        assert emu.run(80_000_000) == 2, f"Generation timed out for seed=0x{seed:04X}"
        emu.set_buttons(0)

        h_emu = read_full_h(emu, ref.L, ref.D)
        x_emu = emu.read_ram_slice(1, emu.read_ram(0, 0x0E), ref.D)
        rng_emu = emu.read_ram(0, 0x5C) | (emu.read_ram(0, 0x5D) << 8)
        steps_emu = emu.read_ram(0, 0x63)
        chars_emu = emu.read_ram(0, 0x64)

        assert steps_emu == len(ref_out["tokens"]), f"Steps mismatch: emu={steps_emu} vs ref={len(ref_out['tokens'])}"
        assert h_emu == ref_out["final_h"], f"192B hidden state h[0..2] mismatch for seed=0x{seed:04X}!"
        assert x_emu == ref_out["final_x"], f"x mismatch for seed=0x{seed:04X}!"
        assert rng_emu == ref_out["final_rng"], f"LFSR mismatch: 0x{rng_emu:04X} vs 0x{ref_out['final_rng']:04X}"
        assert chars_emu == ref_out["char_count"], f"Chars mismatch: {chars_emu} vs {ref_out['char_count']}"

        rr = emu.ram_usage_report()
        assert rr["total_wram_touched"] <= 512, f"WRAM overflow: {rr['total_wram_touched']}"
        assert rr["vtrbf_used"] is False
        assert rr["stack_max_sp"] <= 0xBF

        cyc_per_tok = emu.cycles / max(1, steps_emu)
        secs = emu.cycles / 100_000.0
        cps = chars_emu / secs if secs > 0 else 0.0
        print(
            f"  [BIT-EXACT V2 PASS] sub={sub_idx}(tok={start_tok}) seed=0x{seed:04X} t={temp_mul} | "
            f"toks={steps_emu} chars={chars_emu} | {cyc_per_tok:,.0f} cyc/tok ({cps:.2f} c/s @600kHz) | "
            f"WRAM={rr['total_wram_touched']}/512B (B0={rr['bank0_bytes_touched']}B B1={rr['bank1_bytes_touched']}B SP={rr['stack_depth_bytes']}B) | "
            f"buzz={len(emu.buzz_events())} | {ref_out['text']!r}"
        )
        if screenshot_dir is not None:
            p = screenshot_dir / f"vmu_v2_sub{sub_idx}_seed_{seed:04x}.png"
            emu.save_lcd_png(p, scale=10, bezel=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=ROM_DIR / "build" / "smoke_v2.vms")
    ap.add_argument("--screenshots", type=Path, default=ROM_DIR / "build" / "smoke_v2_png")
    args = ap.parse_args()

    if args.weights is None:
        w = ROM_DIR / "build" / "smoke_v2_weights.bin"
        w.parent.mkdir(exist_ok=True)
        w.write_bytes(make_synthetic_v2_weights(L=3, D=64, D_ff=48, V=255, tok_bytes=6, top_k=12))
        weights_path = w
    else:
        weights_path = args.weights

    cases = [(0x1998, 2, 0), (0x1999, 0, 1), (0x0042, 4, 2), (0xBEEF, 1, 3), (0x0000, 2, 4)]
    verify_v2(weights_path, args.out, cases, screenshot_dir=args.screenshots)


if __name__ == "__main__":
    main()
