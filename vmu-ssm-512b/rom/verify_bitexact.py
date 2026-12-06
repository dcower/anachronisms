"""Bit-exact verification harness comparing the real LC8670 `.vms` binary running
on our cycle-accurate VMU emulator against the locked integer SSM specification.

Works with both synthetic smoke-test weights and `@vmu-ml`'s trained `ssm_weights.bin`.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import struct
from pathlib import Path
from typing import Dict, List, Tuple

from build_rom import build_vms
from vmu_emu import BTN_A, BTN_B, VMUEmulator, calc_vms_crc16, validate_vms_header

ROM_DIR = Path(__file__).resolve().parent


# ---------------------------------------------------------------------------
# Reference Python Integer Engine (Exact #11 + #15 Specification)
# ---------------------------------------------------------------------------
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
            if code == 1:
                out.append(1)
            elif code == 2:
                out.append(-1)
            else:
                out.append(0)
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
    k = len(x)
    w = unpack_ternary_row(buf, w_off, k)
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
            self.flags,
            self.off_vocab,
            self.off_luts,
            self.off_emb,
            self.off_layers,
            self.off_lm_head,
            self.total_bytes,
            self.crc16,
        ) = struct.unpack_from("<BBBBBBHHHHHHH", data, 4)
        self.vocab = []
        for v in range(self.V):
            raw = data[self.off_vocab + v * 4 : self.off_vocab + v * 4 + 4]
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
        self, seed: int, temp_mul: int = 2, max_steps: int = 60
    ) -> Dict[str, object]:
        rng = seed & 0xFFFF
        if rng == 0:
            rng = 0xACE1
        h = [[0] * self.D for _ in range(self.L)]
        tok = 0  # <BOS>
        tokens = []
        step_h_hex = []
        text = ""
        col, row, chars = 0, 0, 0

        for _ in range(max_steps):
            # 1. Load embedding
            e_off = self.off_emb + tok * self.D
            x = [i8(self.data[e_off + i]) for i in range(self.D)]

            # 2. Layers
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

            # 3. LM Head + Top-4
            lm_w, lm_b, lm_s, lm_sh, _ = self._parse_mat(self.off_lm_head, self.V, self.D)
            top: List[Tuple[int, int]] = []  # (logit, tok)
            for v in range(self.V):
                logit = scaled_ternary_dot(
                    self.data, lm_w + v * (self.D // 4), x, i8(self.data[lm_b + v]), lm_s, lm_sh
                )
                if len(top) < 4:
                    top.append((logit, v))
                    top.sort(key=lambda t: (-t[0], t[1]))
                elif logit > top[3][0]:
                    top[3] = (logit, v)
                    top.sort(key=lambda t: (-t[0], t[1]))

            if temp_mul == 0:
                tok = top[0][1]
            else:
                rng = (rng >> 1) ^ (0xB400 if (rng & 1) else 0)
                w_list = []
                for k in range(4):
                    diff = min(255, ((top[0][0] - top[k][0]) & 0xFF) * temp_mul)
                    w_list.append(self.exp_lut[diff])
                s = sum(w_list)
                thresh = ((rng & 0xFF) * s) >> 8
                cum = 0
                tok = top[3][1]
                for k in range(4):
                    cum += w_list[k]
                    if cum > thresh:
                        tok = top[k][1]
                        break

            tokens.append(tok)
            h_bytes = bytes((v & 0xFF) for layer in h for v in layer)
            step_h_hex.append(h_bytes.hex())

            if tok == 1:  # <EOS>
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
                    if row >= 5 or chars >= 60:
                        break
                    text += ch
                    col += 1
                    chars += 1
            if row >= 5 or chars >= 60:
                break

        return {
            "seed": seed,
            "temp_mul": temp_mul,
            "tokens": tokens,
            "text": text,
            "final_h": bytes((v & 0xFF) for layer in h for v in layer),
            "final_x": bytes((v & 0xFF) for v in x),
            "final_rng": rng,
            "char_count": chars,
        }


def make_synthetic_weights(L: int = 2, D: int = 48, D_ff: int = 48, V: int = 128) -> bytes:
    """Create a deterministic synthetic ssm_weights.bin matching #11+#15 for ROM smoke testing."""
    rng = random.Random(20241998)
    vocab_tokens = ["", "", "\n", " "]
    single = list("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.,!?'-:/")
    vocab_tokens.extend(single[:44])
    merges = [
        "THE ", "AND ", "SEA ", "WIND", "MOON", "STAR", "WAVE", "SOFT",
        "BLUE", "GOLD", "MIST", "DAWN", "DUSK", "LEAF", "RAIN", "SNOW",
        "DREAM", "CAST", "CHAO", "SOUL", "PATH", "GLOW", "CALM", "DEEP",
        "FLOW", "RISE", "FALL", "LIGHT", "NIGHT", "SONG", "ECHO", "TIME",
    ]
    while len(vocab_tokens) < V:
        m = merges[(len(vocab_tokens) - 48) % len(merges)][:4]
        vocab_tokens.append(m)

    vocab_bytes = bytearray()
    for t in vocab_tokens[:V]:
        b = t.encode("ascii")[:4]
        vocab_bytes.extend(b + b"\x00" * (4 - len(b)))

    sig_lut = bytes(round(255 / (1.0 + math.exp(-((u - 128) / 32.0)))) for u in range(256))
    tanh_lut = bytes((round(127 * math.tanh((u - 128) / 32.0))) & 0xFF for u in range(256))
    exp_lut = bytes((round(255 * math.exp(-d / 16.0)) >> 2) for d in range(256))
    luts_bytes = sig_lut + tanh_lut + exp_lut

    emb_bytes = bytes(rng.randint(-96, 96) & 0xFF for _ in range(V * D))

    def rand_mat(m: int, k: int, scale: int = 140, shift: int = 11) -> bytes:
        mat = [[rng.choice([-1, 0, 0, 1]) for _ in range(k)] for _ in range(m)]
        w = pack_ternary_matrix(mat)
        b = bytes(rng.randint(-12, 12) & 0xFF for _ in range(m))
        return w + b + bytes([scale, shift])

    layers_bytes = bytearray()
    for _ in range(L):
        layers_bytes.extend(rand_mat(D, D, scale=160, shift=10))      # W_z
        layers_bytes.extend(rand_mat(D, D, scale=160, shift=10))      # W_h
        layers_bytes.extend(rand_mat(D, D, scale=130, shift=11))      # W_o
        layers_bytes.extend(rand_mat(D_ff, D, scale=150, shift=10))   # W_up
        layers_bytes.extend(rand_mat(D, D_ff, scale=130, shift=11))   # W_dn

    lm_bytes = rand_mat(V, D, scale=180, shift=10)

    off_vocab = 32
    off_luts = off_vocab + len(vocab_bytes)
    off_emb = off_luts + len(luts_bytes)
    off_layers = off_emb + len(emb_bytes)
    off_lm = off_layers + len(layers_bytes)
    total = off_lm + len(lm_bytes)

    hdr = struct.pack(
        "<4sBBBBBBHHHHHHH8s",
        b"VSSM", 1, L, D, D_ff, V, 0,
        off_vocab, off_luts, off_emb, off_layers, off_lm, total, 0, b"\x00" * 8,
    )
    payload = bytearray(hdr + vocab_bytes + luts_bytes + emb_bytes + layers_bytes + lm_bytes)
    crc = calc_vms_crc16(bytes(payload), zero_offset=22)
    payload[22:24] = crc.to_bytes(2, "little")
    return bytes(payload)


def run_emu_for_seed(
    rom_bytes: bytes, seed: int, temp_mul: int = 2, max_cycles: int = 40_000_000
) -> Tuple[VMUEmulator, Dict[str, object]]:
    emu = VMUEmulator(rom_bytes)
    # Run initial boot until first idle HALT, OR patch SEED/TEMP after boot?
    # Better: run real boot! For seed==0x1998 & temp_mul==2, ZERO patching at all!
    if seed == 0x1998 and temp_mul == 2:
        res = emu.run(max_cycles)
        assert res == 2, f"ROM did not reach idle HALT within {max_cycles} cycles (pc=0x{emu.pc:04X})"
    else:
        # Boot once cleanly, wait for idle, then inject SEED/TEMP_MUL & press button A (after setting seed-1)!
        # Or cleanly: run up to start of main_idle_loop? Even cleaner: press A/B/D-pad OR set SEED_L/H + press A!
        res = emu.run(max_cycles)
        assert res == 2, "Initial boot did not finish"
        # Reset metrics, set desired (seed - 1) and temp_mul, press button A to trigger authentic generation!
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
        res = emu.run(max_cycles)
        emu.set_buttons(0)
        assert res == 2, f"Generation for seed=0x{seed:04X} did not complete (pc=0x{emu.pc:04X})"

    cfg_L = emu.read_ram(0, 0x04)
    cfg_D = emu.read_ram(0, 0x05)
    b1_h0 = emu.read_ram(0, 0x0A)
    b1_x = emu.read_ram(0, 0x0C)
    gen_step = emu.read_ram(0, 0x56)
    char_cnt = emu.read_ram(0, 0x57)
    rng_final = emu.read_ram(0, 0x50) | (emu.read_ram(0, 0x51) << 8)
    tok_log = list(emu.read_ram_slice(0, 0x60, min(gen_step, 28)))
    h_final = emu.read_ram_slice(1, b1_h0, cfg_L * cfg_D)
    x_final = emu.read_ram_slice(1, b1_x, cfg_D)
    return emu, {
        "tokens_logged": tok_log,
        "gen_step": gen_step,
        "char_count": char_cnt,
        "final_h": h_final,
        "final_x": x_final,
        "final_rng": rng_final,
        "cycles": emu.cycles,
        "instrs": int(emu.state.instr_count),
        "mul_count": int(emu.state.mul_count),
        "ldc_count": int(emu.state.ldc_count),
        "buzz_events": len(emu.buzz_events()),
        "ram_report": emu.ram_usage_report(),
    }


def verify(weights_path: Path, out_vms: Path, seeds: List[Tuple[int, int]], screenshot_dir: Path | None = None) -> None:
    build_vms(weights_path, out_vms)
    rom_bytes = out_vms.read_bytes()
    hdr_info = validate_vms_header(rom_bytes)
    assert hdr_info["crc16_valid"], "VMS CRC-16 invalid!"

    ref = RefSSM(weights_path.read_bytes())
    print(f"Model: L={ref.L}, D={ref.D}, D_ff={ref.D_ff}, V={ref.V}, weights={len(ref.data)}B")

    for idx, (seed, temp_mul) in enumerate(seeds):
        ref_out = ref.generate(seed=seed, temp_mul=temp_mul)
        emu, emu_out = run_emu_for_seed(rom_bytes, seed=seed, temp_mul=temp_mul)

        ref_toks_logged = ref_out["tokens"][:28]
        assert emu_out["gen_step"] == len(ref_out["tokens"]), (
            f"Step count mismatch seed=0x{seed:04X}: emu={emu_out['gen_step']} vs ref={len(ref_out['tokens'])}\n"
            f"  emu_toks={emu_out['tokens_logged']}\n  ref_toks={ref_toks_logged}"
        )
        assert emu_out["tokens_logged"] == ref_toks_logged, (
            f"Token mismatch seed=0x{seed:04X}!\n"
            f"  emu={emu_out['tokens_logged']}\n  ref={ref_toks_logged}"
        )
        assert emu_out["final_h"] == ref_out["final_h"], (
            f"Hidden state h mismatch seed=0x{seed:04X}!\n"
            f"  emu={emu_out['final_h'].hex()[:64]}...\n  ref={ref_out['final_h'].hex()[:64]}..."
        )
        assert emu_out["final_x"] == ref_out["final_x"], (
            f"Activation x mismatch seed=0x{seed:04X}!"
        )
        assert emu_out["final_rng"] == ref_out["final_rng"], (
            f"LFSR mismatch: emu=0x{emu_out['final_rng']:04X} vs ref=0x{ref_out['final_rng']:04X}"
        )
        assert emu_out["char_count"] == ref_out["char_count"], (
            f"Char count mismatch: emu={emu_out['char_count']} vs ref={ref_out['char_count']}"
        )

        rr = emu_out["ram_report"]
        assert rr["total_wram_touched"] <= 512
        assert rr["vtrbf_used"] is False
        assert rr["stack_max_sp"] <= 0xBF, f"Stack overflow: SP_max=0x{rr['stack_max_sp']:02X}"

        # 600 kHz RC clock / 6 = 100,000 LC8670 cycles/sec
        secs = emu_out["cycles"] / 100_000.0
        cps = emu_out["char_count"] / secs if secs > 0 else 0.0
        cyc_per_tok = emu_out["cycles"] / max(1, emu_out["gen_step"])
        print(
            f"  [BIT-EXACT PASS] seed=0x{seed:04X} temp={temp_mul} | "
            f"toks={emu_out['gen_step']} chars={emu_out['char_count']} | "
            f"cycles={emu_out['cycles']:,} ({cyc_per_tok:,.0f} cyc/tok, {secs:.2f}s @ 600kHz, {cps:.2f} chars/s) | "
            f"MUL={emu_out['mul_count']:,} LDC={emu_out['ldc_count']:,} | "
            f"WRAM={rr['total_wram_touched']}/512B (B0={rr['bank0_bytes_touched']}B B1={rr['bank1_bytes_touched']}B SP_depth={rr['stack_depth_bytes']}B) | "
            f"buzz={emu_out['buzz_events']} events"
        )
        print(f"    Text: {ref_out['text']!r}")
        if screenshot_dir is not None:
            screenshot_dir.mkdir(parents=True, exist_ok=True)
            png_path = screenshot_dir / f"vmu_lcd_seed_{seed:04x}_t{temp_mul}.png"
            emu.save_lcd_png(png_path, scale=10, bezel=True)
            print(f"    Saved LCD screenshot: {png_path}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=ROM_DIR / "out" / "vmu_ssm.vms")
    ap.add_argument("--screenshots", type=Path, default=None)
    args = ap.parse_args()

    if args.weights is None:
        smoke_w = ROM_DIR / "build" / "smoke_weights.bin"
        smoke_w.parent.mkdir(exist_ok=True)
        smoke_w.write_bytes(make_synthetic_weights(L=2, D=48, D_ff=48, V=128))
        weights_path = smoke_w
    else:
        weights_path = args.weights

    seeds = [(0x1998, 2), (0x1999, 0), (0x0042, 4), (0xBEEF, 1)]
    verify(weights_path, args.out, seeds, screenshot_dir=args.screenshots)


if __name__ == "__main__":
    main()
