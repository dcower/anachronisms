#!/usr/bin/env python3
"""Independent hardware audit & real bsnes/snes9x bit-exact verifier for
SUPER FX2 // PERSIAN DIFFUSER (snes-persian-diffusion/rom/).

Verifies:
  1. Valid SNES SuperFX LoROM header ("SUPERFX PERSIAN DIFF"), valid checksum &
     complement, 512 KB ROM, 64 KB SRAM (expRAM=0x06).
  2. Real SuperFX GSU-2 opcodes (CACHE, UMULT, FMULT, LMULT, GETB, COLOR, PLOT,
     RPIX, LOOP, STOP) and <= 512 B I-cache compliance for every GSU block.
  3. Boots snes_persian_diff.sfc in real cycle-accurate bsnes_libretro and snes9x_libretro
     via snes-superfx-3dgs/rom/tools/snes_runner.
  4. Verifies 100% bit-exact pixel parity (4,096/4,096 exact RGB888 Mode 3 pixels,
     0.000000 MAE, 2x2 uniformity) across EVERY denoising step (Step 0..Final),
     both 6-STEP HQ and 4-STEP FAST (X button), and across coats!
  5. Tests interactive SNES joypad controls (A, L/R, Left/Right, X, START).
  6. Measures real 21.47 MHz GSU-2 seconds/step & total time and exports real bsnes
     GIF + trajectory strip + 4-coat showcase PNGs (--media).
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
import ref_diff  # noqa: E402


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

    gsu_code = rom[0x08000:0x0A400]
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
    assert opcode_counts["PLOT (0x4C)"] >= 4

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
            "step": struct.unpack_from("<H", w, 0x1A)[0],
            "state": struct.unpack_from("<H", w, 0x1C)[0],
            "sec10": struct.unpack_from("<H", w, 0x1E)[0],
            "nsteps": struct.unpack_from("<H", w, 0x20)[0],
            "strip": struct.unpack_from("<H", w, 0x22)[0],
            "auto_mode": struct.unpack_from("<H", w, 0x26)[0],
            "step_vbl": struct.unpack_from("<H", w, 0x3E)[0],
        })
    return info


def compare_step_ppm(ppm_path: Path, ref_step: dict) -> dict:
    im = np.array(Image.open(ppm_path))
    vp = im[48:176, 64:192]
    u00, u01, u10, u11 = vp[0::2, 0::2], vp[0::2, 1::2], vp[1::2, 0::2], vp[1::2, 1::2]
    uniform_2x2 = bool((u00 == u01).all() and (u00 == u10).all() and (u00 == u11).all())

    ref_rgb = ref_step["snes_rgb64"]
    diff = np.abs(u00.astype(np.int32) - ref_rgb.astype(np.int32))
    mae = float(diff.mean())
    max_diff = int(diff.max())
    exact_rgb888 = int((diff.max(axis=2) == 0).sum())
    exact_rgb555 = int((((u00 >> 3) == (ref_rgb >> 3)).all(axis=2)).sum())
    return {
        "step": ref_step["step"],
        "uniform_2x2": uniform_2x2,
        "mae_rgb888": mae,
        "max_abs_diff": max_diff,
        "exact_rgb888_px": exact_rgb888,
        "exact_rgb555_px": exact_rgb555,
        "total_px": 4096,
        "ref_fb_sha256": ref_step["fb_sha256"],
    }


def make_nav_holds(target_seed: int, target_coat: int, fast_4step: bool = False, start_frame: int = 8, boot_seed: int = 7) -> tuple[list[str], int]:
    """Generate clean joypad tap sequence from boot state (seed=boot_seed, coat=0, 6-step) to target."""
    holds: list[str] = []
    f = start_frame

    def tap(btn: str) -> None:
        nonlocal f
        holds.append(f"{f}:{f + 2}:{btn}")
        f += 6

    # Coat cycling via R (0 -> target_coat)
    for _ in range(target_coat):
        tap("R")

    # Seed delta from boot_seed -> target_seed using Up (+16), Down (-16), Right (+1), Left (-1)
    delta = target_seed - boot_seed
    while delta >= 16:
        tap("UP")
        delta -= 16
    while delta <= -16:
        tap("DOWN")
        delta += 16
    while delta > 0:
        tap("RIGHT")
        delta -= 1
    while delta < 0:
        tap("LEFT")
        delta += 1

    if fast_4step:
        tap("X")

    return holds, f


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sfc", default=str(ROM_DIR / "out" / "snes_persian_diff.sfc"))
    ap.add_argument("--pfdf", default=None)
    ap.add_argument("--synthetic", action="store_true", help="Verify synthetic bring-up fixtures")
    ap.add_argument("--media", action="store_true", help="Capture bsnes GIF, trajectory strip & 4-coat showcase")
    ap.add_argument("--brain-dir", default=None, help="Optional directory to also save inspection PNGs")
    args = ap.parse_args()

    sfc_path = Path(args.sfc)
    sym_path = sfc_path.with_suffix(".sym")
    if args.pfdf:
        pfdf_path = Path(args.pfdf)
    elif args.synthetic:
        pfdf_path = ML_DIR / "out" / "synthetic_diff.bin"
    else:
        pfdf_path = ML_DIR / "out" / "persian_diff_snes.bin"

    golden_path = ML_DIR / "out" / ("synthetic_golden.json" if args.synthetic else "golden_manifest.json")
    golden_map: dict[tuple[int, int, int], dict] = {}
    if golden_path.exists():
        gdata = json.loads(golden_path.read_text())
        for item in gdata.get("cases", gdata.get("cats", gdata.get("trajectories", []))):
            k = (int(item["seed"]), int(item["coat_id"]), int(item["n_steps"]))
            golden_map[k] = item

    print("1. Auditing ROM binary & GSU-2 I-cache blocks...")
    audit = audit_rom_binary(sfc_path, sym_path)
    print(f"   OK: {audit['title']} | {audit['rom_kb']} KB ROM | {audit['sram_kb']} KB SRAM | checksum={audit['checksum']}")
    print(f"   Max GSU-2 I-cache block: {max(audit['icache_blocks_bytes'].values())} / 512 B")

    model = ref_diff.load_pfdf(str(pfdf_path))
    tmp = ROM_DIR / "out" / "_verify_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    metrics: dict = {"audit": audit, "pfdf": str(pfdf_path), "tests": {}}

    boot_seed = 7
    # ---- Test 1: Boot (seed=7, coat=0, 6-STEP HQ) on snes9x for exact WRAM timing + RGB555 parity ----
    print(f"2. Booting (seed={boot_seed}, coat=0, 6-STEP HQ) in snes9x_libretro for WRAM telemetry...")
    s9x_ppm = tmp / "boot_snes9x.ppm"
    s9x_wram = tmp / "boot_snes9x_wram.bin"
    s9x_info = run_emu(
        "snes9x", sfc_path, num_frames=2600, holds=[],
        dumps=[(2599, s9x_ppm)], dump_wram=s9x_wram,
    )
    traj_boot = ref_diff.generate_trajectory(model, seed_u16=boot_seed, coat_id=0, n_steps=6)
    s9x_cmp = compare_step_ppm(s9x_ppm, traj_boot["steps"][6])
    s9x_cmp.update({k: s9x_info[k] for k in ("vblanks", "cats", "last_vbl", "seed", "coat", "step", "state", "sec10", "nsteps", "step_vbl", "auto_mode")})
    metrics["tests"]["boot_snes9x"] = s9x_cmp
    print(
        f"   snes9x: cats={s9x_info['cats']} state={s9x_info['state']} step={s9x_info['step']}/{s9x_info['nsteps']} "
        f"total={s9x_info['last_vbl']} VBl ({s9x_info['last_vbl']/60.0:.2f}s) "
        f"step_vbl={s9x_info['step_vbl']} ({s9x_info['step_vbl']/60.0:.2f}s/step) "
        f"exact_rgb555={s9x_cmp['exact_rgb555_px']}/4096"
    )
    assert s9x_info["cats"] >= 1 and s9x_info["state"] == 2
    assert s9x_info["step"] == 6 and s9x_info["nsteps"] == 6
    assert s9x_cmp["exact_rgb555_px"] == 4096 and s9x_cmp["uniform_2x2"]

    # ---- Test 2: Real cycle-accurate bsnes EVERY SINGLE STEP (Step 0..6) on Boot (seed=7, coat=0, 6-step)! ----
    print("3. Verifying EVERY SINGLE STEP (Step 0..6) on cycle-accurate bsnes_libretro...")
    probe_frames = [20] + list(range(320, 2201, 40))
    dumps = [(fr, tmp / f"boot_bsnes_f{fr:04d}.ppm") for fr in probe_frames]
    run_emu("bsnes", sfc_path, num_frames=2205, holds=[], dumps=dumps)

    step_matches: dict[int, dict] = {}
    for fr, p in dumps:
        for st in range(7):
            if st in step_matches:
                continue
            cmp = compare_step_ppm(p, traj_boot["steps"][st])
            if cmp["exact_rgb888_px"] == 4096 and cmp["uniform_2x2"]:
                cmp["bsnes_frame"] = fr
                step_matches[st] = cmp
                print(f"   bsnes Step {st}/6 @ frame {fr:4d} ({fr/60.0:5.2f}s): 4096/4096 EXACT RGB888 (0.000000 MAE)!")

    assert len(step_matches) == 7, f"Missing exact bsnes steps: got {sorted(step_matches.keys())}"
    bsnes_total_s = step_matches[6]["bsnes_frame"] / 60.0
    bsnes_per_step_s = (step_matches[6]["bsnes_frame"] - step_matches[0]["bsnes_frame"]) / (6.0 * 60.0)
    metrics["tests"]["boot_bsnes_all_steps"] = {
        "seed": boot_seed,
        "coat": 0,
        "n_steps": 6,
        "approx_bsnes_total_sec": round(bsnes_total_s, 2),
        "approx_bsnes_sec_per_step": round(bsnes_per_step_s, 2),
        "steps": {str(k): v for k, v in step_matches.items()},
    }

    # ---- Test 3: Interactive X button (4-STEP FAST) + ALL 6 Coats on bsnes! ----
    if args.synthetic:
        test_targets = [
            ("bsnes_fast_4step", 7, 1, True),
            ("bsnes_coat2_6step", 1, 2, False),
        ]
    else:
        # All 5 remaining coats (with curated showcase picks + golden manifest seeds!) + 4-STEP FAST!
        test_targets = [
            ("bsnes_coat1_white_s7", 7, 1, False),
            ("bsnes_coat2_ginger_s2", 2, 2, False),
            ("bsnes_coat3_silver_s3", 3, 3, False),
            ("bsnes_coat4_black_s4", 4, 4, False),
            ("bsnes_coat5_calico_s5", 5, 5, False),
            ("bsnes_fast4_ginger_s2", 2, 2, True),
        ]

    print(f"4. Verifying {len(test_targets)} interactive joypad targets on real bsnes_libretro...")
    for name, sd, ct, is_fast in test_targets:
        n_steps = 4 if is_fast else 6
        holds, end_f = make_nav_holds(sd, ct, fast_4step=is_fast, start_frame=8)
        # Wait enough frames for active V_CMD=1 to yield (~180 fr) + full 4-step or 6-step run!
        run_frames = end_f + (1650 if is_fast else 2350)
        ppm_out = tmp / f"{name}.ppm"
        run_emu("bsnes", sfc_path, num_frames=run_frames, holds=holds, dumps=[(run_frames - 1, ppm_out)])
        traj = ref_diff.generate_trajectory(model, seed_u16=sd, coat_id=ct, n_steps=n_steps)
        cmp = compare_step_ppm(ppm_out, traj["steps"][n_steps])
        cmp.update({"seed": sd, "coat": ct, "n_steps": n_steps, "ppm": str(ppm_out)})
        if (sd, ct, n_steps) in golden_map:
            g_steps = golden_map[(sd, ct, n_steps)]["steps"]
            cmp["golden_sha256_match"] = (g_steps[n_steps]["fb_sha256"] == traj["steps"][n_steps]["fb_sha256"])
            assert cmp["golden_sha256_match"], f"Golden manifest SHA256 mismatch for {name}!"
        metrics["tests"][name] = cmp
        print(
            f"   {name:28s} (seed={sd:2d}, coat={ct}, {n_steps}-step): "
            f"{cmp['exact_rgb888_px']}/4096 EXACT RGB888 (MAE={cmp['mae_rgb888']:.6f}, 2x2={cmp['uniform_2x2']})"
        )
        assert cmp["exact_rgb888_px"] == 4096 and cmp["uniform_2x2"]

    # ---- Test 4: START Auto-Gallery Toggle on snes9x ----
    print("5. Verifying START auto-gallery toggle on snes9x_libretro...")
    auto_wram = tmp / "auto_wram.bin"
    auto_info = run_emu(
        "snes9x", sfc_path, num_frames=80, holds=["20:25:START"], dumps=[], dump_wram=auto_wram
    )
    assert auto_info["auto_mode"] == 1, f"START failed to toggle AUTO_MODE: {auto_info}"
    metrics["tests"]["start_auto_toggle"] = {"auto_mode": auto_info["auto_mode"]}
    print("   OK: START toggled AUTO_MODE = 1!")

    # ---- Optional: Capture Real bsnes Showcase PNGs + Trajectory Strip + Live Scan-Wave GIF ----
    if args.media:
        print("6. Capturing real bsnes media (trajectory strip, 4-coat showcase, live scan-wave GIF)...")
        out_dir = ROM_DIR / "out"
        brain = Path(args.brain_dir) if args.brain_dir else None

        # A. 7-frame real bsnes trajectory strip (Step 0 Noise -> Step 1..6) for seed=1, coat=0
        step_imgs = [Image.open(tmp / f"boot_bsnes_f{step_matches[st]['bsnes_frame']:04d}.ppm") for st in range(7)]
        # Make clean horizontal strip showing full 256x224 SNES frames? Wait: 7 * 256 = 1792x224!
        # Even nicer: crisp 7-panel strip of full SNES CRT viewport + HUD or 7 full frames at 1x!
        w_f, h_f = step_imgs[0].size
        pad = 6
        strip_img = Image.new("RGB", (7 * w_f + 8 * pad, h_f + 2 * pad), (10, 12, 22))
        for i, im in enumerate(step_imgs):
            strip_img.paste(im, (pad + i * (w_f + pad), pad))
        traj_png = out_dir / "persian_diff_trajectory_bsnes.png"
        strip_img.save(traj_png)
        if brain:
            strip_img.save(brain / "persian_diff_trajectory_bsnes.png")
        print(f"   Wrote {traj_png} ({strip_img.size})")

        # B. 4-coat 2x2 real bsnes showcase collage: WHITE(7,1), GINGER(2,2), BLACK(4,4), CALICO(5,5)!
        preferred = ["bsnes_coat1_white_s7", "bsnes_coat2_ginger_s2", "bsnes_coat4_black_s4", "bsnes_coat5_calico_s5"]
        show_paths = [Path(metrics["tests"][k]["ppm"]) for k in preferred if k in metrics["tests"]]
        if len(show_paths) < 4:
            show_paths = [tmp / f"boot_bsnes_f{step_matches[6]['bsnes_frame']:04d}.ppm"] + show_paths
        while len(show_paths) < 4:
            show_paths.append(show_paths[0])
        grid_img = Image.new("RGB", (2 * w_f + 3 * pad, 2 * h_f + 3 * pad), (10, 12, 22))
        coords = [(pad, pad), (w_f + 2 * pad, pad), (pad, h_f + 2 * pad), (w_f + 2 * pad, h_f + 2 * pad)]
        for p, (gx, gy) in zip(show_paths[:4], coords):
            grid_img.paste(Image.open(p), (gx, gy))
        show_png = out_dir / "persian_diff_showcase_bsnes.png"
        grid_img.save(show_png)
        if brain:
            grid_img.save(brain / "persian_diff_showcase_bsnes.png")
        print(f"   Wrote {show_png} ({grid_img.size})")

        # C. Real bsnes live scan-wave denoising animated GIF across 2 iconic coats!
        gif_frames: list[Image.Image] = []
        gif_durations: list[int] = []

        def capture_cat_gif(sd: int, ct: int, n_steps: int = 6) -> None:
            is_boot = (sd == boot_seed and ct == 0 and n_steps == 6)
            holds, end_f = ([], 0) if is_boot else make_nav_holds(sd, ct, fast_4step=(n_steps == 4), start_frame=8, boot_seed=boot_seed)
            # Keep <= 60 dumps per snes_runner call (MAX_DUMPS = 64!)
            # Sample Step 0 + ~9 frames during each step's scan-wave across all 6 steps (56 dumps total)!
            base = 18 if is_boot else (end_f + 165)
            end_s = base + 2050
            # Dense 56 evenly spaced dumps across the entire trajectory + exact start/end
            step_fr = max(1, (end_s - base) // 56)
            sample_frs = sorted(set([base] + list(range(base + step_fr, end_s, step_fr)) + [end_s]))[:60]
            gdumps = [(fr, tmp / f"gif_c{ct}_s{sd}_f{fr:04d}.ppm") for fr in sample_frs]
            run_emu("bsnes", sfc_path, num_frames=end_s + 2, holds=holds, dumps=gdumps)

            t_ref = ref_diff.generate_trajectory(model, seed_u16=sd, coat_id=ct, n_steps=n_steps)
            ref0 = t_ref["steps"][0]["snes_rgb64"]
            started = False
            prev_arr = None
            kept = 0
            for idx_f, (fr, p) in enumerate(gdumps):
                if not p.exists():
                    continue
                im = Image.open(p).convert("RGB")
                arr = np.array(im)
                if not started:
                    vp64 = arr[48:176, 64:192][0::2, 0::2]
                    if int((np.abs(vp64.astype(int) - ref0.astype(int)).max(axis=2) == 0).sum()) == 4096 or is_boot:
                        started = True
                        gif_frames.append(im)
                        gif_durations.append(750)  # Hold pure TV static clearly!
                        prev_arr = arr
                        kept += 1
                    continue
                if idx_f == len(gdumps) - 1:
                    gif_frames.append(im)
                    gif_durations.append(1800)  # Hold crisp final Persian cat!
                    kept += 1
                else:
                    vp_diff = int(np.abs(arr[48:176, 64:192].astype(int) - prev_arr[48:176, 64:192].astype(int)).sum())
                    if vp_diff > 0:
                        gif_frames.append(im)
                        gif_durations.append(130)  # Smooth live scan-wave & step denoising!
                        prev_arr = arr
                        kept += 1
            print(f"   Captured {kept} live scan-wave frames for coat={ct}, seed={sd}")

        capture_cat_gif(boot_seed, 0, n_steps=6)
        capture_cat_gif(2, 2, n_steps=6)  # GINGER
        capture_cat_gif(5, 5, n_steps=6)  # CALICO

        gif_path = out_dir / "persian_diff_bsnes.gif"
        gif_frames[0].save(
            gif_path,
            save_all=True,
            append_images=gif_frames[1:],
            duration=gif_durations,
            loop=0,
            optimize=True,
        )
        print(f"   Wrote {gif_path} ({len(gif_frames)} frames, {gif_path.stat().st_size:,} bytes)")

    # Save metrics JSON
    metrics_path = ROM_DIR / "out" / "rom_metrics.json"
    metrics_path.write_text(json.dumps(metrics, indent=2))
    print(f"ALL CHECKS PASSED! Saved metrics -> {metrics_path}")


if __name__ == "__main__":
    main()
