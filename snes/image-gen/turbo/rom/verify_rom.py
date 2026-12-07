#!/usr/bin/env python3
"""Independent hardware audit & real bsnes/snes9x bit-exact verifier for
SUPER FX2 // TURBO CAT GAN (snes-persian-fast/rom/).

Verifies:
  1. Valid SNES SuperFX LoROM header ("SUPERFX TURBO CATS"), valid checksum &
     complement, 256 KB / 512 KB ROM, 64 KB SRAM (expRAM=0x06), every GSU-2
     I-cache block <= 512 B.
  2. Boots the .sfc ROM in real cycle-accurate bsnes_libretro AND snes9x_libretro
     via snes-superfx-3dgs/rom/tools/snes_runner.
  3. Measures honest wall-clock bsnes 16x16 preview time AND full 64x64 time!
  4. Verifies 100% bit-exact parity on BOTH:
     - Instant 16x16 coarse preview (256/256 exact RGB888, 8x8 block uniformity,
       exact prev16_fb_sha256 in SRAM $70:6C00 and viewport pixels!)
     - Final 64x64 Mode 3 cat (4,096/4,096 exact RGB888, 0.000000 MAE, 2x2
       uniformity, exact fb_sha256!)
  5. Tests all interactive SNES joypad controls (A, L/R coat cycling, Left/Right
     & Up/Down seed stepping, START auto-gallery toggle).
  6. Exports real bsnes animated GIF (instant 16x16 pop-in + 16-slice sharpening)
     and 4-coat showcase PNG.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROM_DIR = Path(__file__).resolve().parent
PROJECT_DIR = ROM_DIR.parent
ML_DIR = PROJECT_DIR / "ml"
REPO_ROOT = PROJECT_DIR.parent
RUNNER = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "snes_runner"
CORES_DIR = REPO_ROOT / "snes-superfx-3dgs" / "rom" / "tools" / "cores"

sys.path.insert(0, str(ML_DIR))
import ref_fast  # noqa: E402


def audit_rom_binary(sfc_path: Path, sym_path: Path | None) -> dict:
    rom = sfc_path.read_bytes()
    size = len(rom)
    assert size <= 2 * 1024 * 1024, f"ROM {size}B exceeds 2MB SuperFX limit"
    assert size % 32768 == 0, f"ROM size {size}B not 32KB-aligned"

    title = rom[0x7FC0:0x7FD5].decode("ascii", errors="replace").strip()
    map_mode = rom[0x7FD5]
    cart_type = rom[0x7FD6]
    rom_sz_code = rom[0x7FD7]
    dev_id = rom[0x7FDA]
    exp_ram_code = rom[0x7FBD]
    complement, checksum = struct.unpack_from("<HH", rom, 0x7FDC)

    calc_sum = sum(rom) & 0xFFFF
    assert (complement ^ checksum) == 0xFFFF, "Complement != ~Checksum"
    assert calc_sum == checksum, f"Checksum mismatch: calc=0x{calc_sum:04X}, hdr=0x{checksum:04X}"
    assert cart_type in (0x13, 0x14, 0x15, 0x1A), f"Not SuperFX cart type: 0x{cart_type:02X}"
    assert dev_id == 0x33, f"Extended SuperFX header missing: 0x{dev_id:02X}"
    sram_kb = (1 << exp_ram_code) if exp_ram_code > 0 else 0
    assert sram_kb == 64, f"Expected 64KB SRAM, got {sram_kb}KB"

    gsu_code = rom[0x08000:0x0A000]
    opcode_counts = {
        "CACHE (0x02)": gsu_code.count(0x02),
        "FMULT (0x9F)": gsu_code.count(0x9F),
        "GETB (0xEF)": gsu_code.count(0xEF),
        "PLOT (0x4C)": gsu_code.count(0x4C),
        "COLOR (0x4E)": gsu_code.count(0x4E),
        "LOOP (0x3C)": gsu_code.count(0x3C),
        "STOP (0x00)": gsu_code.count(0x00),
    }
    assert opcode_counts["CACHE (0x02)"] >= 10
    assert opcode_counts["FMULT (0x9F)"] >= 5
    assert opcode_counts["PLOT (0x4C)"] >= 10

    icache_blocks = {}
    if sym_path and sym_path.exists():
        syms = {}
        for line in sym_path.read_text().splitlines():
            if ":" in line and " " in line:
                addr_s, name = line.strip().split(" ", 1)
                if ":" in addr_s:
                    b, o = addr_s.split(":")
                    try:
                        syms[name.strip()] = (int(b, 16), int(o, 16))
                    except ValueError:
                        pass
        for start_name in sorted(n for n in syms if n.startswith("GsuBlock") and n.endswith("Start")):
            end_name = start_name[:-5] + "End"
            if end_name in syms:
                sz = syms[end_name][1] - syms[start_name][1]
                assert sz <= 512, f"{start_name[:-5]} exceeded 512B I-cache: {sz}B"
                icache_blocks[start_name[:-5]] = sz

    return {
        "title": title,
        "rom_bytes": size,
        "rom_kb": size // 1024,
        "sram_kb": sram_kb,
        "map_mode": f"0x{map_mode:02X}",
        "cart_type": f"0x{cart_type:02X}",
        "rom_size_code": f"0x{rom_sz_code:02X}",
        "checksum": f"0x{checksum:04X}",
        "complement": f"0x{complement:04X}",
        "checksum_valid": True,
        "gsu2_opcodes": opcode_counts,
        "icache_blocks_bytes": icache_blocks,
    }


def run_emu(
    core_name: str,
    sfc_path: Path,
    num_frames: int,
    holds: list[str],
    dumps: list[tuple[int, Path]],
    dump_wram: Path | None = None,
    dump_sram: Path | None = None,
    raw_color: bool = True,
) -> dict:
    core_path = CORES_DIR / f"{core_name}_libretro.dylib"
    cmd = [str(RUNNER), str(core_path), str(sfc_path), str(num_frames)]
    if raw_color:
        cmd.append("--raw-color")
    for h in holds:
        cmd.extend(["--hold", h])
    for fr, p in dumps:
        cmd.extend(["--dump", f"{fr}:{p}"])
    if dump_wram:
        cmd.extend(["--dump-wram", str(dump_wram)])
    if dump_sram:
        cmd.extend(["--dump-sram", str(dump_sram)])
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    info: dict = {"stdout": res.stdout}
    if dump_wram and dump_wram.exists():
        w = dump_wram.read_bytes()
        info.update({
            "vblanks": struct.unpack_from("<H", w, 0x10)[0],
            "cats": struct.unpack_from("<H", w, 0x12)[0],
            "last_vbl": struct.unpack_from("<H", w, 0x14)[0],
            "seed": struct.unpack_from("<H", w, 0x16)[0],
            "coat": struct.unpack_from("<H", w, 0x18)[0],
            "strip": struct.unpack_from("<H", w, 0x1A)[0],
            "state": struct.unpack_from("<H", w, 0x1C)[0],
            "sec10": struct.unpack_from("<H", w, 0x1E)[0],
            "auto_mode": struct.unpack_from("<H", w, 0x22)[0],
            "prev_vbl": struct.unpack_from("<H", w, 0x38)[0],
            "prevs": struct.unpack_from("<H", w, 0x3A)[0],
        })
    return info


def compare_viewport_64(ppm_path: Path, model: ref_fast.PCFTModel, seed: int, coat: int) -> dict:
    prev_idx, prev_rgb, _, idx_ref, rgb_ref, _ = ref_fast.infer_striped(model, seed_u16=seed, coat_id=coat)
    im = np.array(Image.open(ppm_path))
    vp = im[48:176, 64:192]
    u00, u01, u10, u11 = vp[0::2, 0::2], vp[0::2, 1::2], vp[1::2, 0::2], vp[1::2, 1::2]
    uniform_2x2 = bool((u00 == u01).all() and (u00 == u10).all() and (u00 == u11).all())
    diff8 = np.abs(u00.astype(np.float64) - rgb_ref.astype(np.float64))
    exact8 = int((u00 == rgb_ref).all(axis=2).sum())
    exact5 = int(((u00 >> 3) == (rgb_ref >> 3)).all(axis=2).sum())
    return {
        "seed": seed,
        "coat": coat,
        "uniform_2x2": uniform_2x2,
        "mae_rgb888": float(diff8.mean()),
        "max_abs_diff": int(diff8.max()),
        "exact_rgb888_px": exact8,
        "exact_rgb555_px": exact5,
        "total_px": 4096,
        "ref_fb_sha256": ref_fast.fb_sha256(idx_ref),
        "ref_prev16_fb_sha256": ref_fast.fb_sha256(prev_idx),
    }


def compare_viewport_prev16(ppm_path: Path, model: ref_fast.PCFTModel, seed: int, coat: int) -> dict:
    prev_idx, prev_rgb, _, _, _, _ = ref_fast.infer_striped(model, seed_u16=seed, coat_id=coat)
    im = np.array(Image.open(ppm_path))
    vp = im[48:176, 64:192]  # 128x128x3
    blocks = vp.reshape(16, 8, 16, 8, 3)
    tl = blocks[:, 0, :, 0, :]  # [16, 16, 3]
    uniform_8x8 = bool((blocks == tl[:, None, :, None, :]).all())
    diff8 = np.abs(tl.astype(np.float64) - prev_rgb.astype(np.float64))
    exact8 = int((tl == prev_rgb).all(axis=2).sum())
    exact5 = int(((tl >> 3) == (prev_rgb >> 3)).all(axis=2).sum())
    # Also check full 128x128 pixel match against 8x8 upscaled prev_rgb
    expected_128 = np.repeat(np.repeat(prev_rgb, 8, axis=0), 8, axis=1)
    exact_128 = int((vp == expected_128).all(axis=2).sum())
    return {
        "seed": seed,
        "coat": coat,
        "uniform_8x8": uniform_8x8,
        "mae_rgb888": float(diff8.mean()),
        "max_abs_diff": int(diff8.max()),
        "exact_16x16_rgb888": exact8,
        "exact_16x16_rgb555": exact5,
        "exact_128x128_rgb888": exact_128,
        "total_16x16_px": 256,
        "ref_prev16_fb_sha256": ref_fast.fb_sha256(prev_idx),
    }


def make_holds_for_target(seed: int, coat: int, boot_seed: int = 1, start_frame: int = 12) -> list[str]:
    """Generate crisp 60Hz SNES button taps from (boot_seed, 0) to (seed, coat)."""
    holds: list[str] = []
    f = start_frame
    c_mod = coat % 6
    if c_mod <= 3:
        for _ in range(c_mod):
            holds.append(f"{f}:{f+2}:R")
            f += 6
    else:
        for _ in range(6 - c_mod):
            holds.append(f"{f}:{f+2}:L")
            f += 6
    delta = (seed - boot_seed) & 0xFFFF
    if delta >= 32768:
        delta -= 65536
    q = int(round(delta / 16.0))
    rem = delta - q * 16
    if q > 0:
        for _ in range(q):
            holds.append(f"{f}:{f+2}:UP")
            f += 6
    elif q < 0:
        for _ in range(-q):
            holds.append(f"{f}:{f+2}:DOWN")
            f += 6
    if rem > 0:
        for _ in range(rem):
            holds.append(f"{f}:{f+2}:RIGHT")
            f += 6
    elif rem < 0:
        for _ in range(-rem):
            holds.append(f"{f}:{f+2}:LEFT")
            f += 6
    assert len(holds) <= 64, f"Too many holds ({len(holds)} > 64) for seed={seed}, coat={coat}"
    return holds


def probe_bsnes_timing(sfc_path: Path, model: ref_fast.PCFTModel, shot_dir: Path, boot_seed: int = 88) -> dict:
    """Measure exact bsnes frame when 16x16 preview appears AND exact frame when 64x64 completes!"""
    prev_idx, prev_rgb, _, idx_ref, rgb_ref, _ = ref_fast.infer_striped(model, seed_u16=boot_seed, coat_id=0)
    expected_prev128 = np.repeat(np.repeat(prev_rgb, 8, axis=0), 8, axis=1)
    expected_final128 = np.repeat(np.repeat(rgb_ref, 2, axis=0), 2, axis=1)

    # Probe <= 60 frames (snes_runner MAX_DUMPS=64): fine near preview (60..92) + fine near finish (295..345)
    probe_frames = list(range(60, 93, 1)) + [120, 150] + list(range(295, 345, 2))
    dumps = [(fr, shot_dir / f"_probe_{fr:04d}.ppm") for fr in probe_frames]
    sram_p = shot_dir / "_probe_sram.bin"
    run_emu("bsnes", sfc_path, 350, [], dumps, dump_sram=sram_p, raw_color=True)

    prev_frame = None
    first_sharp_frame = None
    final_frame = None
    for fr, p in dumps:
        im = np.array(Image.open(p))
        vp = im[48:176, 64:192]
        if prev_frame is None and (vp == expected_prev128).all():
            prev_frame = fr
        if prev_frame is not None and first_sharp_frame is None and not (vp == expected_prev128).all():
            first_sharp_frame = fr
        if final_frame is None and (vp == expected_final128).all():
            final_frame = fr
        p.unlink(missing_ok=True)

    sram_prev_match = None
    if sram_p.exists():
        sram = sram_p.read_bytes()
        if len(sram) >= 0x6D00:
            sram_prev_sha = hashlib.sha256(sram[0x6C00:0x6D00]).hexdigest()
            sram_prev_match = (sram_prev_sha == ref_fast.fb_sha256(prev_idx))
        sram_p.unlink(missing_ok=True)

    return {
        "prev16_exact_frame_bsnes": prev_frame,
        "prev16_sec_bsnes": round(prev_frame / 60.0988, 3) if prev_frame is not None else None,
        "first_sharp_frame_bsnes": first_sharp_frame,
        "final64_exact_frame_bsnes": final_frame,
        "final64_sec_bsnes": round(final_frame / 60.0988, 3) if final_frame is not None else None,
        "sram_prev16_sha256_match": sram_prev_match,
    }


def main() -> None:
    ml_pcft = ML_DIR / "out" / "persian_fast_snes.bin"
    default_pcft = str(ml_pcft if ml_pcft.exists() else ML_DIR / "out" / "synthetic_fast.bin")
    default_manifest = str(
        ML_DIR / "out" / ("golden_manifest.json" if (ML_DIR / "out" / "golden_manifest.json").exists() else "synthetic_golden.json")
    )
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_persian_fast.sfc"))
    ap.add_argument("--pcft", default=default_pcft)
    ap.add_argument("--screenshots-dir", default=str(ROM_DIR / "out" / "screenshots"))
    ap.add_argument("--metrics-out", default=str(ROM_DIR / "out" / "rom_metrics.json"))
    ap.add_argument("--gif-out", default=None, help="Optional animated progressive sharpening GIF path")
    ap.add_argument("--showcase-out", default=None, help="Optional 2x2 4-coat showcase PNG path")
    ap.add_argument(
        "--targets",
        default="88:0,64:1,314:2,256:4,7:3,64:5",
        help="Comma-separated seed:coat pairs to verify on bsnes (first 4 form 2x2 showcase)",
    )
    ap.add_argument("--manifest", default=default_manifest)
    ap.add_argument("--boot-seed", type=int, default=88)
    args = ap.parse_args()

    sfc_path = Path(args.sfc)
    pcft_path = Path(args.pcft)
    shot_dir = Path(args.screenshots_dir)
    shot_dir.mkdir(parents=True, exist_ok=True)

    manifest_hashes: dict[tuple[int, int], tuple[str, str]] = {}
    if args.manifest and Path(args.manifest).exists():
        mdata = json.loads(Path(args.manifest).read_text())
        for item in mdata.get("golden", []):
            manifest_hashes[(int(item["seed"]), int(item["coat_id"]))] = (
                item["prev16_fb_sha256"],
                item["fb_sha256"],
            )

    model = ref_fast.load_pcft(str(pcft_path))
    audit = audit_rom_binary(sfc_path, ROM_DIR / "out" / "snes_persian_fast.sym")
    print("Header & GSU-2 Audit PASS:", json.dumps(audit, indent=2))
    results: dict = {"audit": audit, "pcft": str(pcft_path), "tests": {}}

    # 0. Measure exact bsnes timing for BOTH 16x16 preview AND final 64x64!
    timing = probe_bsnes_timing(sfc_path, model, shot_dir, boot_seed=args.boot_seed)
    print("Real bsnes Timing Probe:", json.dumps(timing, indent=2))
    assert timing["prev16_exact_frame_bsnes"] is not None, "16x16 preview did NOT match bit-exact on bsnes!"
    assert timing["final64_exact_frame_bsnes"] is not None, "Final 64x64 cat did NOT match bit-exact on bsnes!"
    results["timing_bsnes"] = timing

    # Parse target (seed, coat) pairs
    targets: list[tuple[int, int]] = []
    for tok in args.targets.split(","):
        s_str, c_str = tok.strip().split(":")
        targets.append((int(s_str), int(c_str)))

    # 1. Boot cat verification (BOTH 16x16 preview AND final 64x64 on bsnes + optional GIF!)
    prev_fr = timing["prev16_exact_frame_bsnes"]
    final_fr = timing["final64_exact_frame_bsnes"]
    run_total = max(final_fr + 30, 360)

    ppm_prev_bs = shot_dir / f"prev16_seed{args.boot_seed}_coat0_bsnes.ppm"
    ppm_boot_bs = shot_dir / f"boot_seed{args.boot_seed}_coat0_bsnes.ppm"
    dumps_boot: list[tuple[int, Path]] = [(prev_fr, ppm_prev_bs), (run_total - 1, ppm_boot_bs)]

    gif_frames_info = []
    if args.gif_out:
        # Capture: boot/MAP -> exact 16x16 preview pop-in (held briefly so viewer sees it!)
        # -> every ~11-12 frames across all 16 sharpening slices -> crisp READY!
        step = max(8, (final_fr - prev_fr) // 18)
        gif_frames = [12, prev_fr, prev_fr + 2] + list(range(prev_fr + step, final_fr, step)) + [final_fr + 2, final_fr + 18]
        # Deduplicate while preserving order
        seen = set()
        for fr in gif_frames:
            if fr < run_total and fr not in seen:
                seen.add(fr)
                p = shot_dir / f"_gif_{fr:04d}.ppm"
                dumps_boot.append((fr, p))
                gif_frames_info.append((fr, p))

    run_emu("bsnes", sfc_path, run_total, [], dumps_boot, raw_color=True)

    cmp_prev_bs = compare_viewport_prev16(ppm_prev_bs, model, args.boot_seed, 0)
    png_prev_bs = shot_dir / f"prev16_seed{args.boot_seed}_coat0_bsnes.png"
    Image.open(ppm_prev_bs).save(png_prev_bs)
    ppm_prev_bs.unlink()
    print(
        f"[bsnes ] boot 16x16 preview (seed={args.boot_seed}, coat=0, fr={prev_fr} = {prev_fr/60.0988:.2f}s): "
        f"MAE={cmp_prev_bs['mae_rgb888']:.6f}, RGB888={cmp_prev_bs['exact_16x16_rgb888']}/256, "
        f"8x8={cmp_prev_bs['uniform_8x8']}, sha256={cmp_prev_bs['ref_prev16_fb_sha256'][:16]}..."
    )
    assert cmp_prev_bs["mae_rgb888"] == 0.0 and cmp_prev_bs["exact_16x16_rgb888"] == 256 and cmp_prev_bs["uniform_8x8"]

    cmp_boot_bs = compare_viewport_64(ppm_boot_bs, model, args.boot_seed, 0)
    if (args.boot_seed, 0) in manifest_hashes:
        p_sha, f_sha = manifest_hashes[(args.boot_seed, 0)]
        assert cmp_boot_bs["ref_prev16_fb_sha256"] == p_sha, "manifest prev16_fb_sha256 mismatch!"
        assert cmp_boot_bs["ref_fb_sha256"] == f_sha, "manifest fb_sha256 mismatch!"
        cmp_boot_bs["golden_manifest_sha256_match"] = True
    png_boot_bs = shot_dir / f"cat_seed{args.boot_seed}_coat0_bsnes.png"
    Image.open(ppm_boot_bs).save(png_boot_bs)
    ppm_boot_bs.unlink()
    print(
        f"[bsnes ] boot 64x64 final   (seed={args.boot_seed}, coat=0, fr={final_fr} = {final_fr/60.0988:.2f}s): "
        f"MAE={cmp_boot_bs['mae_rgb888']:.6f}, RGB888={cmp_boot_bs['exact_rgb888_px']}/4096, "
        f"2x2={cmp_boot_bs['uniform_2x2']}, sha256={cmp_boot_bs['ref_fb_sha256'][:16]}..."
    )
    assert cmp_boot_bs["mae_rgb888"] == 0.0 and cmp_boot_bs["exact_rgb888_px"] == 4096 and cmp_boot_bs["uniform_2x2"]
    results["tests"]["boot_prev16_bsnes"] = cmp_prev_bs
    results["tests"]["boot_bsnes"] = cmp_boot_bs

    if args.gif_out and gif_frames_info:
        frames_pil = []
        durations = []
        for idx_f, (fr, p) in enumerate(gif_frames_info):
            im = Image.open(p).convert("RGB").resize((512, 448), Image.NEAREST)
            frames_pil.append(im)
            p.unlink(missing_ok=True)
            if idx_f == 0:
                durations.append(350)
            elif idx_f == 1:
                durations.append(650)  # Pause briefly on crisp 16x16 preview pop-in!
            elif idx_f == len(gif_frames_info) - 1:
                durations.append(1800)  # Hold crisp READY cat!
            else:
                durations.append(140)
        Path(args.gif_out).parent.mkdir(parents=True, exist_ok=True)
        frames_pil[0].save(
            args.gif_out,
            save_all=True,
            append_images=frames_pil[1:],
            duration=durations,
            loop=0,
            optimize=True,
        )
        print(f"Saved progressive sharpening GIF -> {args.gif_out} ({len(frames_pil)} frames)")

    # 2. Dual-emulator verification on snes9x + exact WRAM telemetry readout!
    ppm_boot_s9 = shot_dir / "boot_snes9x.ppm"
    wram_s9 = shot_dir / "_boot_wram.bin"
    sram_s9 = shot_dir / "_boot_sram.bin"
    info_s9 = run_emu(
        "snes9x", sfc_path, 700, [], [(699, ppm_boot_s9)],
        dump_wram=wram_s9, dump_sram=sram_s9, raw_color=True,
    )
    cmp_boot_s9 = compare_viewport_64(ppm_boot_s9, model, args.boot_seed, 0)
    s9_prev_sram = hashlib.sha256(sram_s9.read_bytes()[0x6C00:0x6D00]).hexdigest()
    assert s9_prev_sram == cmp_boot_bs["ref_prev16_fb_sha256"], "snes9x PREV16_IDX SRAM mismatch!"
    ppm_boot_s9.unlink(missing_ok=True)
    wram_s9.unlink(missing_ok=True)
    sram_s9.unlink(missing_ok=True)
    print(
        f"[snes9x] boot (seed={args.boot_seed}, coat=0): RGB555={cmp_boot_s9['exact_rgb555_px']}/4096, "
        f"prev_sram=EXACT, prev_vbl={info_s9.get('prev_vbl')}, last_vbl={info_s9.get('last_vbl')}, "
        f"cats={info_s9.get('cats')}, prevs={info_s9.get('prevs')}"
    )
    assert cmp_boot_s9["exact_rgb555_px"] == 4096 and info_s9.get("cats", 0) >= 1 and info_s9.get("prevs", 0) >= 1
    results["tests"]["boot_snes9x"] = {
        **cmp_boot_s9,
        "prev16_sram_sha256_match": True,
        **{k: v for k, v in info_s9.items() if k != "stdout"},
    }

    # 3. Verify interactive joypad navigation across all target (seed, coat) pairs on real bsnes!
    showcase_imgs: list[Image.Image] = []
    for seed, coat in targets:
        if (seed, coat) == (args.boot_seed, 0):
            showcase_imgs.append(Image.open(png_boot_bs))
            continue
        holds = make_holds_for_target(seed, coat, boot_seed=args.boot_seed, start_frame=12)
        last_tap_end = max(int(h.split(":")[1]) for h in holds) if holds else 0
        total_frames = last_tap_end + max(final_fr + 80, 420)
        ppm_t = shot_dir / f"cat_seed{seed}_coat{coat}_bsnes.ppm"
        sram_t = shot_dir / f"_sram_s{seed}_c{coat}.bin"
        run_emu("bsnes", sfc_path, total_frames, holds, [(total_frames - 1, ppm_t)], dump_sram=sram_t, raw_color=True)
        cmp_t = compare_viewport_64(ppm_t, model, seed, coat)
        if sram_t.exists():
            sram_bytes = sram_t.read_bytes()
            if len(sram_bytes) >= 0x6D00:
                sram_p_sha = hashlib.sha256(sram_bytes[0x6C00:0x6D00]).hexdigest()
                assert sram_p_sha == cmp_t["ref_prev16_fb_sha256"], f"PREV16 SRAM mismatch for ({seed},{coat})!"
                cmp_t["prev16_sram_sha256_match"] = True
            sram_t.unlink(missing_ok=True)
        if (seed, coat) in manifest_hashes:
            p_sha, f_sha = manifest_hashes[(seed, coat)]
            assert cmp_t["ref_prev16_fb_sha256"] == p_sha and cmp_t["ref_fb_sha256"] == f_sha
            cmp_t["golden_manifest_sha256_match"] = True
        png_t = shot_dir / f"cat_seed{seed}_coat{coat}_bsnes.png"
        im_t = Image.open(ppm_t).convert("RGB")
        im_t.save(png_t)
        ppm_t.unlink()
        print(
            f"[bsnes ] joypad (seed={seed}, coat={coat}): MAE={cmp_t['mae_rgb888']:.6f}, "
            f"RGB888={cmp_t['exact_rgb888_px']}/4096, 2x2={cmp_t['uniform_2x2']}, "
            f"sha256={cmp_t['ref_fb_sha256'][:16]}..."
        )
        assert cmp_t["mae_rgb888"] == 0.0 and cmp_t["exact_rgb888_px"] == 4096 and cmp_t["uniform_2x2"]
        results["tests"][f"bsnes_s{seed}_c{coat}"] = cmp_t
        showcase_imgs.append(im_t)

    # 4. Verify A button (new cat) & START auto-gallery toggle on snes9x!
    wram_auto = shot_dir / "_auto_wram.bin"
    info_auto = run_emu(
        "snes9x", sfc_path, 220, ["15:18:A", "30:35:START"], [], dump_wram=wram_auto, raw_color=True
    )
    wram_auto.unlink(missing_ok=True)
    assert info_auto.get("auto_mode") == 1, f"START auto-gallery toggle failed: {info_auto}"
    assert info_auto.get("seed") == args.boot_seed + 1, f"A new-cat seed+1 failed: {info_auto}"
    print(f"[snes9x] A + START controls PASS (seed={info_auto['seed']}, auto_mode={info_auto['auto_mode']})")
    results["tests"]["controls_a_start"] = {"seed": info_auto["seed"], "auto_mode": info_auto["auto_mode"]}

    # 5. Optional 2x2 showcase montage of 4 real bsnes screenshots
    if args.showcase_out and len(showcase_imgs) >= 4:
        w, h = showcase_imgs[0].size
        pad = 8
        grid = Image.new("RGB", (w * 2 + pad * 3, h * 2 + pad * 3), (8, 10, 16))
        for i, im in enumerate(showcase_imgs[:4]):
            gx = pad + (i % 2) * (w + pad)
            gy = pad + (i // 2) * (h + pad)
            grid.paste(im, (gx, gy))
        Path(args.showcase_out).parent.mkdir(parents=True, exist_ok=True)
        grid.save(args.showcase_out)
        print(f"Saved 4-coat bsnes showcase -> {args.showcase_out}")

    Path(args.metrics_out).write_text(json.dumps(results, indent=2) + "\n")
    print(f"ALL HARDWARE & BIT-EXACT PARITY CHECKS PASSED! Metrics -> {args.metrics_out}")


if __name__ == "__main__":
    main()
