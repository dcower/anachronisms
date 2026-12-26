#!/usr/bin/env python3
"""Cycle-accurate bsnes libretro runner, MinGRU benchmark, golden-vector verifier,
and 60.0-second unedited video + stereo S-DSP audio capture tool for WRONG DECADE.

Modes:
  --bench-ml         : Run standalone MinGRU benchmark on bsnes (measures exact f/tok
                       and verifies bit-exact match against ml/out/golden_vectors.json!)
  --capture-mp4 PATH : Capture full 60.0s unedited bsnes video (4x nearest -> 1080p60
                       pillarbox) + direct stereo S-DSP audio + dense contact sheets + QA!
  --quick-frames N   : Fast N-frame smoke test with telemetry + snapshots!
"""

from __future__ import annotations

import argparse
import ctypes
import json
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROM_DIR = Path(__file__).resolve().parent
DEMO_DIR = ROM_DIR.parent
REPO_ROOT = DEMO_DIR.parents[2]
DEFAULT_SFC = DEMO_DIR / "out" / "wrong_decade.sfc"
CORE_BSNES = REPO_ROOT / "snes" / "gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"
RENDERS_DIR = REPO_ROOT / "_local" / "wrong-decade" / "renders"
GOLDEN_PATH = DEMO_DIR / "ml" / "out" / "v7_golden_vectors.json"
ASSET_INC = ROM_DIR / "out" / "asset_addrs.inc"


class RetroVar(ctypes.Structure):
    _fields_ = [("key", ctypes.c_char_p), ("value", ctypes.c_char_p)]


class RetroGameInfo(ctypes.Structure):
    _fields_ = [
        ("path", ctypes.c_char_p),
        ("data", ctypes.c_void_p),
        ("size", ctypes.c_size_t),
        ("meta", ctypes.c_char_p),
    ]


class RetroGameGeometry(ctypes.Structure):
    _fields_ = [
        ("base_width", ctypes.c_uint),
        ("base_height", ctypes.c_uint),
        ("max_width", ctypes.c_uint),
        ("max_height", ctypes.c_uint),
        ("aspect_ratio", ctypes.c_float),
    ]


class RetroSystemTiming(ctypes.Structure):
    _fields_ = [("fps", ctypes.c_double), ("sample_rate", ctypes.c_double)]


class RetroSystemAvInfo(ctypes.Structure):
    _fields_ = [("geometry", RetroGameGeometry), ("timing", RetroSystemTiming)]


class RetroMemDesc(ctypes.Structure):
    _fields_ = [
        ("flags", ctypes.c_uint64),
        ("ptr", ctypes.c_void_p),
        ("offset", ctypes.c_size_t),
        ("start", ctypes.c_size_t),
        ("select", ctypes.c_size_t),
        ("disconnect", ctypes.c_size_t),
        ("len", ctypes.c_size_t),
        ("addrspace", ctypes.c_char_p),
    ]


class RetroMemMap(ctypes.Structure):
    _fields_ = [("descriptors", ctypes.POINTER(RetroMemDesc)), ("num_descriptors", ctypes.c_uint)]


def patch_boot_config(sfc_bytes: bytes, seed_idx: int = 0, bench_mode: int = 0, start_bar: int = 1) -> bytes:
    rom = bytearray(sfc_bytes)
    struct.pack_into("<HBB", rom, 0x0010, seed_idx & 0xFFFF, bench_mode & 0xFF, start_bar & 0xFF)
    rom[0x7FDC:0x7FE0] = b"\xFF\xFF\x00\x00"
    csum = sum(rom) & 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, csum ^ 0xFFFF, csum)
    return bytes(rom)


class BsnesSession:
    def __init__(self, rom_bytes: bytes, rom_name: str | None = None, record_audio: bool = True) -> None:
        self.lib = ctypes.CDLL(str(CORE_BSNES))
        self.pix_fmt = 0
        self.last_frame: np.ndarray | None = None
        self.wram_ptr: int | None = None
        self.sram_ptr: int | None = None
        self.record_audio = record_audio
        self.audio_chunks: list[bytes] = []
        self.btn_mask = 0
        self._tmp_rom: tempfile.NamedTemporaryFile | None = None
        if rom_name is None or not Path(rom_name).exists():
            self._tmp_rom = tempfile.NamedTemporaryFile(prefix="wd_", suffix=".sfc", delete=False)
            self._tmp_rom.write(rom_bytes)
            self._tmp_rom.close()
            rom_name = self._tmp_rom.name

        raw_vars = {
            b"bsnes_gamma": b"100",
            b"bsnes_luminance": b"100",
            b"bsnes_saturation": b"100",
            b"bsnes_video_gamma": b"100",
            b"bsnes_video_luminance": b"100",
            b"bsnes_video_saturation": b"100",
            b"bsnes_gamma_ramp": b"OFF",
        }

        ENV = ctypes.CFUNCTYPE(ctypes.c_bool, ctypes.c_uint, ctypes.c_void_p)
        VID = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_size_t)
        AUD = ctypes.CFUNCTYPE(None, ctypes.c_int16, ctypes.c_int16)
        AUDB = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t)
        POLL = ctypes.CFUNCTYPE(None)
        INP = ctypes.CFUNCTYPE(ctypes.c_int16, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint)

        def on_env(cmd: int, data: int) -> bool:
            if cmd == 10 and data:
                self.pix_fmt = ctypes.cast(data, ctypes.POINTER(ctypes.c_uint))[0]
                return True
            if cmd == 3 and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = True
                return True
            if cmd in (9, 31) and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_char_p))[0] = b"/tmp"
                return True
            if cmd == 15 and data:
                v = ctypes.cast(data, ctypes.POINTER(RetroVar)).contents
                if v.key in raw_vars:
                    v.value = raw_vars[v.key]
                    return True
            if cmd == 17 and data:
                ctypes.cast(data, ctypes.POINTER(ctypes.c_bool))[0] = False
                return True
            if cmd == (36 | 0x10000) and data:
                mm = ctypes.cast(data, ctypes.POINTER(RetroMemMap)).contents
                for i in range(mm.num_descriptors):
                    d = mm.descriptors[i]
                    if not d.ptr or d.len == 0:
                        continue
                    if d.start in (0x7E0000, 0x000000) and d.len >= 0x10000 and not self.wram_ptr:
                        self.wram_ptr = d.ptr + d.offset
                    elif ((d.start & 0xF00000) in (0x700000, 0x600000) or d.start == 0x006000) and d.len >= 0x8000 and not self.sram_ptr:
                        self.sram_ptr = d.ptr + d.offset
                return True
            return False

        def on_vid(data: int, w: int, h: int, pitch: int) -> None:
            if not data or w == 0 or h == 0:
                return
            buf = np.ctypeslib.as_array(ctypes.cast(data, ctypes.POINTER(ctypes.c_uint8)), shape=(h, pitch))
            if self.pix_fmt == 1:
                row = buf[:, : w * 4].reshape(h, w, 4)
                rgb = np.stack([row[:, :, 2], row[:, :, 1], row[:, :, 0]], axis=2)
            elif self.pix_fmt == 2:
                p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
                rgb = np.stack(
                    [((p16 >> 11) & 0x1F) << 3, ((p16 >> 5) & 0x3F) << 2, (p16 & 0x1F) << 3], axis=2
                ).astype(np.uint8)
            else:
                p16 = buf[:, : w * 2].view(np.uint16).reshape(h, w)
                rgb = np.stack(
                    [((p16 >> 10) & 0x1F) << 3, ((p16 >> 5) & 0x1F) << 3, (p16 & 0x1F) << 3], axis=2
                ).astype(np.uint8)
            # Handle bsnes hi-res 512x224 or 512x448 -> downsample cleanly to 256x224
            if w == 512:
                rgb = rgb[:, ::2, :]
            if h == 448:
                rgb = rgb[::2, :, :]
            self.last_frame = rgb.copy()

        def on_aud(l: int, r: int) -> None:
            if self.record_audio:
                self.audio_chunks.append(struct.pack("<hh", l, r))

        def on_audb(data: int, nframes: int) -> int:
            if self.record_audio and data and nframes > 0:
                self.audio_chunks.append(ctypes.string_at(data, nframes * 4))
            return nframes

        self._cbs = (
            ENV(on_env),
            VID(on_vid),
            AUD(on_aud),
            AUDB(on_audb),
            POLL(lambda: None),
            INP(lambda p, d, i, b: 1 if (p == 0 and d == 1 and i == 0 and (self.btn_mask & (1 << b))) else 0),
        )
        self.lib.retro_set_environment(self._cbs[0])
        self.lib.retro_set_video_refresh(self._cbs[1])
        self.lib.retro_set_audio_sample(self._cbs[2])
        self.lib.retro_set_audio_sample_batch(self._cbs[3])
        self.lib.retro_set_input_poll(self._cbs[4])
        self.lib.retro_set_input_state(self._cbs[5])
        self.lib.retro_init()

        self._rom_buf = ctypes.create_string_buffer(rom_bytes, len(rom_bytes))
        gi = RetroGameInfo(rom_name.encode(), ctypes.cast(self._rom_buf, ctypes.c_void_p), len(rom_bytes), None)
        assert self.lib.retro_load_game(ctypes.byref(gi)), "bsnes failed to load ROM!"

        av = RetroSystemAvInfo()
        self.lib.retro_get_system_av_info(ctypes.byref(av))
        self.fps = float(av.timing.fps)
        self.sample_rate = float(av.timing.sample_rate)

        self.lib.retro_get_memory_data.restype = ctypes.c_void_p
        self.lib.retro_serialize_size.restype = ctypes.c_size_t
        self.lib.retro_serialize.restype = ctypes.c_bool
        if not self.wram_ptr:
            self.wram_ptr = self.lib.retro_get_memory_data(2)
        if not self.sram_ptr:
            self.sram_ptr = self.lib.retro_get_memory_data(0)
        self._ser_sz = self.lib.retro_serialize_size()
        self._ser_buf = ctypes.create_string_buffer(self._ser_sz) if self._ser_sz else None
        self._wram_ser_off: int | None = None
        self._sram_ser_off: int | None = None
        self._ser_dirty = True

    def step(self) -> None:
        self.lib.retro_run()
        self._ser_dirty = True

    def _ensure_ser(self) -> bytes:
        assert self._ser_buf is not None
        if self._ser_dirty:
            assert self.lib.retro_serialize(self._ser_buf, self._ser_sz)
            self._ser_dirty = False
        raw = self._ser_buf.raw
        if self._wram_ser_off is None:
            idx = raw.find(b"WDWRAM93")
            if idx >= 0x01F8:
                self._wram_ser_off = idx - 0x01F8
        if self._sram_ser_off is None:
            idx = raw.find(b"WDSRAM93")
            if idx >= 0x01F8:
                self._sram_ser_off = idx - 0x01F8
        return raw

    def read_tel(self) -> dict[str, int]:
        if self.wram_ptr:
            raw = ctypes.string_at(self.wram_ptr, 0x40)
            off = 0x10
        else:
            raw = self._ensure_ser()
            if self._wram_ser_off is None:
                return {k: 0 for k in (
                    "vbl", "frames", "last_vbl", "fps", "vis", "bar", "row", "act",
                    "seed", "ml_steps", "ml_vbl", "ml_last", "ml_toks", "units",
                    "scene", "vfx", "kaleido", "gsu_busy", "grid_vbl", "sync_err",
                )}
            off = self._wram_ser_off + 0x10
        vals = struct.unpack_from("<20H", raw, off)
        keys = [
            "vbl", "frames", "last_vbl", "fps", "vis", "bar", "row", "act",
            "seed", "ml_steps", "ml_vbl", "ml_last", "ml_toks", "units",
            "scene", "vfx", "kaleido", "gsu_busy", "grid_vbl", "sync_err",
        ]
        return dict(zip(keys, vals))

    def read_sram(self, off: int, n: int) -> bytes:
        if self.sram_ptr:
            return ctypes.string_at(self.sram_ptr + off, n)
        raw = self._ensure_ser()
        if self._sram_ser_off is None:
            return bytes(n)
        return raw[self._sram_ser_off + off : self._sram_ser_off + off + n]

    def close(self) -> None:
        self.lib.retro_unload_game()
        self.lib.retro_deinit()
        if self._tmp_rom is not None:
            Path(self._tmp_rom.name).unlink(missing_ok=True)
            self._tmp_rom = None


def _rom_v7_seeds() -> tuple[int, int, int]:
    vals: dict[str, int] = {}
    for line in ASSET_INC.read_text().splitlines():
        for k in ("V7_SEED_A", "V7_SEED_B", "V7_SEED_C"):
            if line.startswith(f"!{k} "):
                vals[k] = int(line.split("$")[1], 16)
    return vals["V7_SEED_A"], vals["V7_SEED_B"], vals["V7_SEED_C"]


def run_ml_benchmark(sfc_path: Path) -> None:
    print("=== v7 Multi-Decade MinGRU GSU-2 Benchmark & Golden-Vector Audit (bsnes cycle-accurate) ===")
    rom = patch_boot_config(sfc_path.read_bytes(), seed_idx=0, bench_mode=1, start_bar=1)
    sess = BsnesSession(rom, record_audio=False)
    done = False
    for f in range(1200):
        sess.step()
        m_done = struct.unpack_from("<H", sess.read_sram(0xF690, 2))[0]
        if m_done == 0xBEEF:
            done = True
            break
    t = sess.read_tel()
    steps = max(1, t["ml_steps"])
    f_per_step = t["ml_vbl"] / steps
    print(f"  Completed={done} | SeedA=0x{t['seed']:04X} | Steps={t['ml_steps']} | EmittedToks={t['ml_toks']}")
    print(f"  Total VBlanks={t['ml_vbl']} | Measured Speed={f_per_step:.3f} frames/step (GATE <= 1.600!)")
    print(f"  Units Uploaded Bitmask=0x{t['units']:04X}")

    toks = list(sess.read_sram(0xFA00, t["ml_toks"]))
    h_fin = list(struct.unpack("<128b", sess.read_sram(0xF600, 128)))
    snaps = {k: list(struct.unpack("<128b", sess.read_sram(off, 128))) for k, off in (("A", 0xE800), ("B", 0xE880), ("C", 0xE900))}
    rng_end = struct.unpack_from("<H", sess.read_sram(0xF684, 2))[0]
    # Parse ARAM unit upload log at $70:C400: [dst u16, n_bytes u16, bytes...] ... dst=0 terminator
    log = sess.read_sram(0xC400, 0x1000)
    units: list[tuple[int, bytes]] = []
    pos = 0
    while pos + 4 <= len(log):
        dst, n = struct.unpack_from("<HH", log, pos)
        if dst == 0:
            break
        units.append((dst, log[pos + 4 : pos + 4 + n]))
        pos += 4 + n
    sess.close()

    if not GOLDEN_PATH.exists():
        print("  (no v7 golden vectors found)")
        return
    gv = json.loads(GOLDEN_PATH.read_text())
    sa, sb, sc = _rom_v7_seeds()
    runs = [r for r in gv["runs"] if (r["seed_a"], r["seed_b"], r["seed_c"]) == (sa, sb, sc)]
    if not runs:
        print(f"  No golden run for trio A=0x{sa:04X} B=0x{sb:04X} C=0x{sc:04X}!")
        return
    run = runs[0]
    st = run["steps"]
    exp_toks = [s["out_tok"] for s in st if s["cmd"] == 2]
    win_last = {}
    for s in st:
        if "h0" in s:
            win_last[s["window"]] = s["h0"] + s["h1"]
    exp_fin = st[-1]["h0"] + st[-1]["h1"]
    tok_ok = toks == exp_toks
    rng_ok = rng_end == int(run["rng_after"])
    steps_ok = t["ml_steps"] == run["total_steps"]
    fin_ok = h_fin == exp_fin
    snap_ok = {k: snaps[k] == win_last[w] for k, w in (("A", 1), ("B", 2), ("C", 3))}
    # ARAM units: compare LAST upload to each address with golden unit bytes (prefix, pads excluded)
    last_by_dst = {}
    for dst, b in units:
        last_by_dst[dst] = b
    unit_res = {}
    for name, hexs in run["aram_units_hex"].items():
        addr = int(gv["aram_addrs"][name], 16)
        exp = bytes.fromhex(hexs)
        if name == "BASS_B":
            got = [b for d, b in units if d == addr]
            got = got[-2] if len(got) >= 2 else b""
        else:
            got = last_by_dst.get(addr, b"")
        unit_res[name] = got[: len(exp)] == exp
    units_ok = all(unit_res.values())
    all_ok = done and tok_ok and rng_ok and steps_ok and fin_ok and all(snap_ok.values()) and units_ok and f_per_step <= 1.6
    print(f"  Golden Vector Audit (cand {run['cand_idx']}: A=0x{sa:04X} B=0x{sb:04X} C=0x{sc:04X}, win_steps={run['win_steps']}):")
    print(f"    Steps={t['ml_steps']}/{run['total_steps']} | Tokens({len(toks)}/{len(exp_toks)})={'PASS' if tok_ok else 'MISMATCH'} | RNG=0x{rng_end:04X}/0x{run['rng_after']:04X} ({'PASS' if rng_ok else 'MISMATCH'})")
    print(f"    h_A={'PASS' if snap_ok['A'] else 'MISMATCH'} | h_B={'PASS' if snap_ok['B'] else 'MISMATCH'} | h_C={'PASS' if snap_ok['C'] else 'MISMATCH'} | Final h[128]={'PASS' if fin_ok else 'MISMATCH'}")
    bad = [k for k, v in unit_res.items() if not v]
    print(f"    ARAM Units {sum(unit_res.values())}/{len(unit_res)} bit-exact" + (f" | MISMATCH: {bad}" if bad else " (PASS)"))
    print(f"    OVERALL={'100% BIT-EXACT PASS!' if all_ok else 'MISMATCH!'}")
    if not tok_ok:
        for i, (a, b) in enumerate(zip(toks, exp_toks)):
            if a != b:
                print(f"    First token mismatch at idx {i}: GSU={a}, Ref={b}")
                break
        else:
            print(f"    Token count differs: GSU={len(toks)} Ref={len(exp_toks)}")


def capture_demo(sfc_path: Path, mp4_path: Path | None, max_frames: int, start_bar: int = 1, tag: str = "v1", mp4_4x3_path: Path | None = None) -> None:
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    rom = patch_boot_config(sfc_path.read_bytes(), seed_idx=0, bench_mode=0, start_bar=start_bar)
    sess = BsnesSession(rom, record_audio=(mp4_path is not None or mp4_4x3_path is not None))
    print(f"=== Running WRONG DECADE on cycle-accurate bsnes ({sess.fps:.3f} fps, {sess.sample_rate:.1f} Hz audio) ===")

    raw_vid_file = None
    tmp_dir = None
    if mp4_path is not None or mp4_4x3_path is not None:
        tmp_dir = tempfile.TemporaryDirectory(prefix="wd_cap_")
        raw_vid_path = Path(tmp_dir.name) / "video.rgb"
        raw_vid_file = raw_vid_path.open("wb")

    # Keyframe milestones to snapshot for v10 44.5-bar (71.20s) Laser-Peel + Aniso Master Cut: (label, target_bar, target_row)
    milestones = [
        ("01_b1_decrunch", 1, 8),
        ("02_b3_pixel2d", 3, 8),
        ("03_b4_laser_peel", 4, 8),
        ("04_b5_3d_swoop", 5, 11),
        ("05_b6_spout_swoop", 6, 8),
        ("06_b7_logo_drop", 7, 3),
        ("07_b11_teapot_sparks", 11, 6),
        ("08_b15_1994_clean", 15, 6),
        ("09_b19_morph_t800", 19, 8),
        ("10_b20_t800_chrome", 20, 8),
        ("11_b22_mri_hold", 22, 11),
        ("12_b23_twist1", 23, 8),
        ("13_b26_twist_line2", 26, 4),
        ("14_b28_live_proof", 28, 6),
        ("15_b30_ohshit_slam", 30, 3),
        ("16_b30_ohshit_wave", 30, 13),
        ("17_b31_ohshit_morph", 31, 4),
        ("18_b33_lsd_kaleido", 33, 8),
        ("19_b37_1993_2026", 37, 3),
        ("20_b45_bookend_end", 45, 1),
        ("21_b40_act5_eq_clean", 40, 8),
        ("22_b41_encore_t800", 41, 8),
        ("23_b22_mri_mid", 22, 2),
        ("24_b27_twist_all3", 27, 4),
    ]
    snaps: dict[str, np.ndarray] = {}
    act_frames: dict[int, list[int]] = {}
    act_fps_samples: dict[int, list[int]] = {}
    bar_start_vbl: dict[int, int] = {}
    blackout_frames = 0
    boot_done_f = None
    prev_bar = 0
    prev_gsu_f = 0

    for f in range(max_frames):
        sess.step()
        t = sess.read_tel()
        fr = sess.last_frame
        if fr is None:
            fr = np.zeros((224, 256, 3), dtype=np.uint8)

        # Wait for boot IPL pre-roll to finish (bar >= 1) before recording video/audio!
        if boot_done_f is None:
            if t["bar"] >= 1 and t["bar"] != 0xFF:
                boot_done_f = f
                sess.audio_chunks.clear()
                print(f"  Boot IPL finished at frame {f} ({f/60.0:.2f}s) -> Bar {t['bar']} starting! Seed=0x{t['seed']:04X}")
            else:
                continue

        demo_f = f - boot_done_f
        if raw_vid_file is not None:
            raw_vid_file.write(fr.tobytes())

        bar, row, act = t["bar"], t["row"], t["act"]
        if bar != prev_bar and 1 <= bar <= 45:
            bar_start_vbl[bar] = demo_f
            prev_bar = bar
            if bar in (1, 2, 3, 4, 5, 6, 7, 11, 15, 19, 20, 22, 23, 25, 27, 28, 29, 30, 31, 33, 35, 39, 44, 45):
                print(
                    f"  [f={demo_f:4d} t={demo_f/60:5.2f}s] Bar {bar:2d} Act {act} | "
                    f"FPS={t['fps']:2d} vis={t['vis']:4d} vfx={t['vfx']} kal={t['kaleido']} "
                    f"ml_steps={t['ml_steps']:3d} units=0x{t['units']:04X}"
                )

        if t["frames"] != prev_gsu_f:
            prev_gsu_f = t["frames"]
            act_fps_samples.setdefault(act, []).append(t["fps"])
        act_frames.setdefault(act, []).append(demo_f)

        # Blackout check (excluding intentional CRT beam/spark beats & b29.8-15 dead silence!)
        mean_luma = float(fr[16:208].mean())
        is_intentional_dark = (
            (demo_f <= 16)
            or (bar == 1 and row >= 14)
            or (bar == 2 and row <= 4)
            or (bar == 29 and row >= 8)
            or (bar == 30 and row == 0 and demo_f <= 2790)
            or (bar == 44 and row >= 7)
            or (bar in (45, 0xFF))
        )
        if mean_luma < 0.5 and not is_intentional_dark:
            blackout_frames += 1

        for lbl, mb, mr in milestones:
            if lbl not in snaps and bar == mb and row >= mr:
                snaps[lbl] = fr.copy()

        if bar == 0xFF or demo_f >= 4380:
            print(f"  Demo ended at demo_f={demo_f} ({demo_f/60.0:.2f}s), bar=0x{bar:02X}")
            break

    # Report per-act FPS & bar sync accuracy
    print("\n=== Telemetry & Sync Audit ===")
    for act in sorted(act_frames):
        s = act_fps_samples.get(act, [])
        avg_fps = sum(s) / len(s) if s else 0.0
        print(f"  Act {act}: {len(act_frames[act]):4d} VBlanks | {len(s):3d} GSU frames | avg_gsu_fps={avg_fps:.1f}")
    max_bar_err = 0
    for b, fv in sorted(bar_start_vbl.items()):
        exp_f = (b - 1) * 96
        err = abs(fv - exp_f)
        if b > 1:
            max_bar_err = max(max_bar_err, err)
    print(f"  Max Bar-Grid Drift vs 96 VBl/bar: {max_bar_err} VBlanks | Unintended Blackouts: {blackout_frames}")

    # Render dense 5x4 contact sheet + key zoomed crops!
    if snaps:
        cols, rows = 5, 4
        cw, ch = 256 * 2, 224 * 2
        pad = 6
        sheet = Image.new("RGB", (cols * (cw + pad) + pad, rows * (ch + pad) + pad), (8, 10, 18))
        draw = ImageDraw.Draw(sheet)
        for idx, (lbl, _, _) in enumerate(milestones[:20]):
            if lbl not in snaps:
                continue
            r, c = divmod(idx, cols)
            x0, y0 = pad + c * (cw + pad), pad + r * (ch + pad)
            im = Image.fromarray(snaps[lbl]).resize((cw, ch), Image.NEAREST)
            sheet.paste(im, (x0, y0))
            draw.rectangle([x0, y0, x0 + 210, y0 + 18], fill=(0, 0, 0))
            draw.text((x0 + 4, y0 + 3), lbl, fill=(140, 255, 217))
        sheet_path = RENDERS_DIR / f"contact_sheet_{tag}.png"
        sheet.save(sheet_path)
        print(f"  Saved 20-keyframe contact sheet -> {sheet_path}")

        # Save 4x zoomed crops matching v10 Director QA spec (#799)!
        crop_map = [
            ("01_b1_decrunch", "decrunch"),
            ("02_b3_pixel2d", "b3_pixel2d"),
            ("03_b4_laser_peel", "b4_laser_peel"),
            ("04_b5_3d_swoop", "b5_3d_swoop"),
            ("05_b6_spout_swoop", "b6_spout_swoop"),
            ("06_b7_logo_drop", "b7_logo_drop"),
            ("08_b15_1994_clean", "1994_clean"),
            ("10_b20_t800_chrome", "t800_chrome"),
            ("23_b22_mri_mid", "mri_mid"),
            ("11_b22_mri_hold", "mri_hold"),
            ("12_b23_twist1", "twist1"),
            ("13_b26_twist_line2", "twist_line2"),
            ("24_b27_twist_all3", "twist_all3"),
            ("14_b28_live_proof", "live_proof"),
            ("15_b30_ohshit_slam", "ohshit_slam"),
            ("16_b30_ohshit_wave", "ohshit_wave"),
            ("17_b31_ohshit_morph", "ohshit_morph"),
            ("18_b33_lsd_kaleido", "lsd_kaleido"),
            ("19_b37_1993_2026", "1993_2026"),
            ("21_b40_act5_eq_clean", "act5_eq_clean"),
            ("22_b41_encore_t800", "encore_t800"),
            ("20_b45_bookend_end", "bookend_end"),
        ]
        for k, short_name in crop_map:
            if k in snaps:
                p = RENDERS_DIR / f"crop_{tag}_{short_name}.png"
                Image.fromarray(snaps[k]).resize((1024, 896), Image.NEAREST).save(p)

    # Mux unedited 1080p60 MP4 (and optional crisp full-frame 4:3 1280x960 MP4!) + direct S-DSP stereo audio!
    if (mp4_path is not None or mp4_4x3_path is not None) and raw_vid_file is not None and tmp_dir is not None:
        raw_vid_file.close()
        wav_path = Path(tmp_dir.name) / "audio.wav"
        raw_pcm = b"".join(sess.audio_chunks)
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(int(round(sess.sample_rate)))
            wf.writeframes(raw_pcm)
        pcm = np.frombuffer(raw_pcm, dtype=np.int16).reshape(-1, 2).astype(np.float64) / 32768.0
        rms = float(np.sqrt(np.mean(pcm ** 2))) if len(pcm) else 0.0
        peak = float(np.max(np.abs(pcm))) if len(pcm) else 0.0
        print(f"  Audio PCM: {len(pcm)/sess.sample_rate:.2f}s @ {sess.sample_rate:.1f} Hz | RMS={rms:.4f} Peak={peak:.4f}")

        if mp4_path is not None:
            # 256x224 -> 4x nearest = 1024x896, pillarboxed cleanly into 1920x1080 @ 60 fps!
            ff_cmd = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "256x224", "-r", f"{sess.fps:.6f}",
                "-i", str(Path(tmp_dir.name) / "video.rgb"),
                "-i", str(wav_path),
                "-vf", "scale=1024:896:flags=neighbor,pad=1920:1080:(ow-iw)/2:(oh-ih)/2:black",
                "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                "-r", "60",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-shortest",
                str(mp4_path),
            ]
            subprocess.run(ff_cmd, check=True)
            print(f"  Saved unedited bsnes 1080p60 MP4 -> {mp4_path} ({mp4_path.stat().st_size / 1e6:.2f} MB)")

        if mp4_4x3_path is not None:
            # Crisp full-frame 4:3 1024x768: crop active 256x192 (y=16..207) -> exact 4x integer nearest (H.264 4x4 block-aligned!) @ 60 fps!
            ff_4x3 = [
                "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
                "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "256x224", "-r", f"{sess.fps:.6f}",
                "-i", str(Path(tmp_dir.name) / "video.rgb"),
                "-i", str(wav_path),
                "-vf", "crop=256:192:0:16,scale=1024:768:flags=neighbor",
                "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                "-r", "60",
                "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
                "-shortest",
                str(mp4_4x3_path),
            ]
            subprocess.run(ff_4x3, check=True)
            print(f"  Saved unedited bsnes 4:3 1024x768 MP4 -> {mp4_4x3_path} ({mp4_4x3_path.stat().st_size / 1e6:.2f} MB)")
        tmp_dir.cleanup()

    sess.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", type=Path, default=DEFAULT_SFC)
    ap.add_argument("--bench-ml", action="store_true")
    ap.add_argument("--capture-mp4", type=Path, default=None)
    ap.add_argument("--capture-4x3", type=Path, default=None)
    ap.add_argument("--max-frames", type=int, default=4500)
    ap.add_argument("--start-bar", type=int, default=1)
    ap.add_argument("--tag", type=str, default="v10")
    args = ap.parse_args()

    if args.bench_ml:
        run_ml_benchmark(args.sfc)
    else:
        capture_demo(args.sfc, args.capture_mp4, args.max_frames, args.start_bar, args.tag, args.capture_4x3)


if __name__ == "__main__":
    main()
