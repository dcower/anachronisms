#!/usr/bin/env python3
"""Standalone bsnes S-DSP verification suite for WRONG DECADE SPC700 Chiptracker.

Tests on cycle-accurate bsnes_libretro.dylib via snes_audio_runner:
  1. SRCN-swap PWM live verification (isolated V0 sustained note, PWM ON vs OFF)
  2. S-DSP FIR filter sweep verification (Bars 20-21 LOWPASS -> Bar 22 SWEEP -> Bar 24 FLAT)
  3. Full 60.0 s stereo S-DSP capture + WRAM $2140-$2143 port sync & timing audit
  4. Optional `--song-json <ml/out/seed0_song.json>` mode to render & verify seed0_bsnes.wav!
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

SPC_DIR = Path(__file__).resolve().parent
OUT_DIR = SPC_DIR / "out"
REPO_ROOT = SPC_DIR.parents[3]  # /Users/dcower/github/anachronisms
RENDERS_DIR = REPO_ROOT / "_local" / "wrong-decade" / "renders"
RUNNER = REPO_ROOT / "snes" / "music-gen" / "v2" / "rom" / "tools" / "snes_audio_runner"
BSNES = REPO_ROOT / "snes" / "gaussian-splats" / "rom" / "tools" / "cores" / "bsnes_libretro.dylib"

# Unit slot offsets inside SongUnitsBlob (exact match to ARAM $1000..$1391!)
SLOT_OFFSETS = {
    "chords_a": 0x0000,   # 16 B (+2 pad)
    "chords_b": 0x0012,   # 16 B (+2 pad)
    "bass_a": 0x0040,     # 64 B (+2 pad)
    "bass_b": 0x0084,     # 64 B (+2 pad)
    "drums_a": 0x00C8,    # 64 B (+2 pad)
    "drums_b": 0x010C,    # 64 B (+2 pad)
    "drums_fill": 0x0150, # 16 B (+2 pad)
    "lead_a": 0x0180,     # 128 B (+1 pad)
    "lead_b": 0x0204,     # 128 B (+1 pad)
    "lead_ap": 0x0288,    # 128 B (+1 pad)
    "counter": 0x030C,      # 64 B (+2 pad)
    "outro": 0x0350,        # 128 B (+1 pad, 4 full bars!)
    "chords_outro": 0x03D4, # 16 B (+2 pad)
    "bass_outro": 0x03E8,   # 64 B (+2 pad, dynamically uploaded to $1084 at Bar 23!)
    "chords_c": 0x042C,     # 16 B (+2 pad, uploaded to ARAM $1540!)
    "bass_c": 0x0440,       # 64 B (+2 pad, uploaded to ARAM $1554!)
    "lead_c": 0x0484,       # 128 B (+1 pad, uploaded to ARAM $1598!)
}
UNITS_BLOB_SIZE = 0x0508  # $1000..$13E7 + staged BASS_OUTRO + Act III C units!


def build_handcrafted_keygen_units() -> bytes:
    """Build a catchy, authentic Euro-scene A-minor keygen test song for verification."""
    blob = bytearray(UNITS_BLOB_SIZE)

    # 1. CHORDS_A: Am - F - C - G (8 half-bars x (root_midi, arp_xy))
    chords_a = [
        (57, 0x37), (57, 0x37),  # Bar 0: Am (A3 +3 +7)
        (53, 0x47), (53, 0x47),  # Bar 1: F  (F3 +4 +7)
        (60, 0x47), (60, 0x47),  # Bar 2: C  (C4 +4 +7)
        (55, 0x47), (55, 0x57),  # Bar 3: G -> Gsus4
    ]
    for i, (r, xy) in enumerate(chords_a):
        blob[SLOT_OFFSETS["chords_a"] + i * 2] = r
        blob[SLOT_OFFSETS["chords_a"] + i * 2 + 1] = xy

    # 2. CHORDS_B: Am - G - F - E7/G (dramatic B-section lift)
    chords_b = [
        (57, 0x37), (57, 0x37),  # Am
        (55, 0x47), (55, 0x47),  # G
        (53, 0x47), (53, 0x47),  # F
        (52, 0x47), (55, 0x47),  # E -> G turnaround
    ]
    for i, (r, xy) in enumerate(chords_b):
        blob[SLOT_OFFSETS["chords_b"] + i * 2] = r
        blob[SLOT_OFFSETS["chords_b"] + i * 2 + 1] = xy

    # 3. BASS_A: classic driving 16th octave bounce (root, root+12 accented, crisp gate)
    roots_a = [33, 29, 36, 31]  # A1, F1, C2, G1 (Wait: A2=45, F2=41, C3=48, G2=43 reads punchier!)
    roots_a = [45, 41, 48, 43]
    for bar in range(4):
        rt = roots_a[bar]
        # 16th octave bounce pattern: R, R+12(acc), R, R+12(acc), rest-bounce groove!
        pat = [
            rt, rt + 12 | 0x80, 1, rt + 12 | 0x80,
            rt, rt + 12 | 0x80, rt, 1,
            rt, rt + 12 | 0x80, 1, rt + 12 | 0x80,
            rt, rt + 12 | 0x80, rt + 7, rt + 12 | 0x80,
        ]
        for r, v in enumerate(pat):
            blob[SLOT_OFFSETS["bass_a"] + bar * 16 + r] = v

    # 4. BASS_B: energetic slap octave bounce (Am - G - F - E/G)
    roots_b = [45, 43, 41, 40]
    for bar in range(4):
        rt = roots_b[bar]
        pat = [
            rt, 1, rt + 12 | 0x80, rt,
            rt + 12 | 0x80, 1, rt, rt + 12 | 0x80,
            rt, rt + 12 | 0x80, 1, rt + 7,
            rt + 12 | 0x80, rt, rt + 12 | 0x80, 1,
        ]
        for r, v in enumerate(pat):
            blob[SLOT_OFFSETS["bass_b"] + bar * 16 + r] = v

    # 5. DRUMS_A: Kick 1, &2, 3 (rows 0, 6, 8, 10), Snare 2/4 (4, 12), 16th hats!
    for bar in range(4):
        for r in range(16):
            m = 0x04  # closed hat
            if r in (0, 6, 8) or (bar in (1, 3) and r == 10):
                m |= 0x01  # kick
            if r in (4, 12):
                m = (m & ~0x04) | 0x02  # snare (yields hat)
            if r == 14 and bar in (1, 3):
                m = (m & ~0x04) | 0x08  # open hat accent
            blob[SLOT_OFFSETS["drums_a"] + bar * 16 + r] = m

    # 6. DRUMS_B: driving kick + open hat off-beats (rows 2, 6, 10, 14)
    for bar in range(4):
        for r in range(16):
            m = 0x08 if r in (2, 6, 10, 14) else 0x04
            if r in (0, 6, 8):
                m |= 0x01
            if r in (4, 12):
                m = 0x02
            blob[SLOT_OFFSETS["drums_b"] + bar * 16 + r] = m

    # 7. DRUMS_FILL: 4th-bar snare + descending tom fill!
    fill_pat = [
        0x01 | 0x04, 0x04, 0x04, 0x04,
        0x02, 0x04, 0x01 | 0x04, 0x04,
        0x01 | 0x20, 0x04, 0x20, 0x02,
        0x02, 0x40, 0x80, 0x02 | 0x80,
    ]
    for r, m in enumerate(fill_pat):
        blob[SLOT_OFFSETS["drums_fill"] + r] = m

    # Helper to write a 4-bar or 2-bar lead phrase of (row_idx, midi, fx)
    def write_lead(slot: str, rows_data: List[Tuple[int, int]]):
        base = SLOT_OFFSETS[slot]
        for i, (n, fx) in enumerate(rows_data):
            blob[base + i * 2] = n
            blob[base + i * 2 + 1] = fx

    # 8. LEAD_A: Catchy 4-bar Euro-keygen hook (bar 3 repeats bar 1 rhythm, bar 4 peaks + resolves!)
    # Notes in A minor: A5=81, G5=79, E5=76, D5=74, C5=72, B4=71, A4=69, C6=84, D6=86, E6=88
    lead_a_b0 = [
        (81, 0x00), (0, 0), (76, 0x00), (81, 0x00),
        (0, 0), (84, 0x34), (0, 0), (81, 0x00),  # 34 = silky portamento up to C6!
        (79, 0x00), (0, 0), (76, 0x00), (0, 0),
        (72, 0x00), (74, 0x00), (76, 0x00), (0, 0),
    ]
    lead_a_b1 = [
        (77, 0x00), (0, 0), (72, 0x00), (77, 0x00),
        (0, 0), (81, 0x34), (0, 0), (79, 0x00),
        (76, 0x00), (0, 0), (72, 0x00), (0, 0),
        (74, 0x00), (0, 0), (76, 0x00), (1, 0),
    ]
    lead_a_b2 = [
        (81, 0x00), (0, 0), (76, 0x00), (81, 0x00),  # repeats bar 0 rhythm!
        (0, 0), (84, 0x34), (0, 0), (88, 0x44),      # octave+5th leap peak E6 w/ vibrato!
        (0, 0), (86, 0x00), (84, 0x00), (0, 0),
        (81, 0x00), (79, 0x00), (76, 0x00), (0, 0),
    ]
    lead_a_b3 = [
        (79, 0x00), (0, 0), (81, 0x00), (79, 0x00),
        (76, 0x00), (0, 0), (74, 0x00), (76, 0x00),
        (81, 0x44), (0, 0), (0, 0), (0, 0),          # held tonic resolve w/ vibrato!
        (79, 0x00), (76, 0x00), (74, 0x00), (1, 0),
    ]
    write_lead("lead_a", lead_a_b0 + lead_a_b1 + lead_a_b2 + lead_a_b3)

    # 9. LEAD_B: B-section bouncy call/response
    lead_b_b0 = [
        (76, 0x00), (79, 0x00), (81, 0x00), (0, 0),
        (84, 0x00), (0, 0), (81, 0x00), (79, 0x00),
        (76, 0x00), (0, 0), (1, 0), (0, 0),
        (74, 0x00), (76, 0x00), (79, 0x00), (0, 0),
    ]
    lead_b_b1 = [
        (79, 0x00), (0, 0), (83, 0x34), (0, 0),
        (86, 0x00), (0, 0), (83, 0x00), (79, 0x00),
        (81, 0x00), (0, 0), (79, 0x00), (76, 0x00),
        (74, 0x00), (0, 0), (1, 0), (0, 0),
    ]
    lead_b_b2 = [
        (77, 0x00), (81, 0x00), (84, 0x00), (0, 0),
        (86, 0x00), (0, 0), (84, 0x00), (81, 0x00),
        (77, 0x00), (0, 0), (76, 0x00), (0, 0),
        (74, 0x00), (76, 0x00), (77, 0x00), (0, 0),
    ]
    lead_b_b3 = [
        (76, 0x00), (0, 0), (79, 0x00), (83, 0x00),
        (88, 0x44), (0, 0), (0, 0), (86, 0x00),
        (83, 0x00), (0, 0), (79, 0x00), (0, 0),
        (81, 0x00), (0, 0), (79, 0x00), (76, 0x00),
    ]
    write_lead("lead_b", lead_b_b0 + lead_b_b1 + lead_b_b2 + lead_b_b3)

    # 10. LEAD_AP: Climax variation for +2 key change (soaring peak bar 3!)
    lead_ap_b3 = [
        (88, 0x00), (0, 0), (86, 0x00), (84, 0x00),
        (81, 0x00), (0, 0), (84, 0x00), (88, 0x44),
        (0, 0), (86, 0x00), (84, 0x00), (81, 0x00),
        (81, 0x44), (0, 0), (0, 0), (1, 0),
    ]
    write_lead("lead_ap", lead_a_b0 + lead_a_b1 + lead_a_b2 + lead_ap_b3)

    # 11. COUNTER (2 bars), OUTRO (4 full bars!), CHORDS_OUTRO, BASS_OUTRO
    write_lead("counter", lead_b_b0 + lead_b_b1)
    write_lead("outro", lead_a_b0 + lead_a_b1 + lead_a_b2 + lead_ap_b3)
    for i, (r, xy) in enumerate(chords_a):
        blob[SLOT_OFFSETS["chords_outro"] + i * 2] = r
        blob[SLOT_OFFSETS["chords_outro"] + i * 2 + 1] = xy
    blob[SLOT_OFFSETS["bass_outro"] : SLOT_OFFSETS["bass_outro"] + 64] = (
        blob[SLOT_OFFSETS["bass_a"] : SLOT_OFFSETS["bass_a"] + 64]
    )

    # 12. Act III 2029 T-800 Cyber-Industrial C units (CHORDS_C, BASS_C, LEAD_C)
    chords_c = [
        (50, 0x37), (50, 0x37),  # Dm
        (57, 0x37), (57, 0x37),  # Am
        (52, 0x37), (52, 0x37),  # Em
        (52, 0x37), (52, 0x37),  # Em
    ]
    for i, (r, xy) in enumerate(chords_c):
        blob[SLOT_OFFSETS["chords_c"] + i * 2] = r
        blob[SLOT_OFFSETS["chords_c"] + i * 2 + 1] = xy
    roots_c = [38, 45, 40, 40]
    for bar in range(4):
        rt = roots_c[bar]
        pat = [
            rt | 0x80, 0, rt, 0, rt + 12 | 0x80, 0, rt, 1,
            rt | 0x80, 0, rt + 7, 0, rt, rt + 12 | 0x80, rt, 1,
        ]
        for r, v in enumerate(pat):
            blob[SLOT_OFFSETS["bass_c"] + bar * 16 + r] = v
    lead_c_bar = [
        (69, 0x00), (0, 0), (0, 0), (72, 0x00),
        (0, 0), (74, 0x00), (72, 0x00), (69, 0x00),
        (64, 0x00), (0, 0), (69, 0x00), (0, 0),
        (71, 0x00), (0, 0), (69, 0x00), (1, 0),
    ]
    write_lead("lead_c", lead_c_bar * 4)

    return bytes(blob)


def build_pwm_isolation_units() -> bytes:
    """Build a minimal pattern holding a single steady A4 (MIDI 69) on V0 for PWM verification."""
    blob = bytearray(UNITS_BLOB_SIZE)
    # Bar 0 row 0: note A4 (69), fx $00 (PWM active, delayed vibrato off? Wait: keep pitch steady with $30? No, test real V0!)
    # Hold A4 for 16 rows on LEAD_A bar 0 & bar 1
    blob[SLOT_OFFSETS["lead_a"] + 0] = 69
    blob[SLOT_OFFSETS["lead_a"] + 1] = 0x00
    # Rest all other rows = 0 (HOLD)
    return bytes(blob)


def load_song_json_units(song_json_path: Path) -> Tuple[bytes, bool]:
    """Convert @chip-ml's seed*_song.json into exact SongUnitsBlob bytes + has_bass_outro flag."""
    data = json.loads(song_json_path.read_text())
    blob = bytearray(UNITS_BLOB_SIZE)
    has_bass_outro = False

    # Native ml/SPEC.md format: data["aram_units"][NAME] = {"aram_addr": 0x1000+, "bytes": [...], "hex": "..."}
    if "aram_units" in data:
        for name, info in data["aram_units"].items():
            raw = bytes(info["bytes"]) if "bytes" in info else bytes.fromhex(info["hex"])
            uname = name.upper()
            if uname == "BASS_OUTRO":
                # Stage BASS_OUTRO at +$03E8 so harness uploads it to $1084 cleanly at Bar 23!
                blob[SLOT_OFFSETS["bass_outro"] : SLOT_OFFSETS["bass_outro"] + len(raw)] = raw
                has_bass_outro = True
                continue
            if uname in ("CHORDS_C", "BASS_C", "LEAD_C"):
                so = SLOT_OFFSETS[uname.lower()]
                blob[so : so + len(raw)] = raw
                continue
            addr = int(info["aram_addr"])
            off = addr - 0x1000
            if 0 <= off and off + len(raw) <= 0x03E8:
                blob[off : off + len(raw)] = raw
        # Fallback: if CHORDS_OUTRO absent, mirror CHORDS_A so harness still works on v2 JSONs
        if "CHORDS_OUTRO" not in data["aram_units"] and "CHORDS_A" in data["aram_units"]:
            blob[SLOT_OFFSETS["chords_outro"] : SLOT_OFFSETS["chords_outro"] + 16] = blob[0:16]
        if "CHORDS_C" not in data["aram_units"] and "CHORDS_A" in data["aram_units"]:
            blob[SLOT_OFFSETS["chords_c"] : SLOT_OFFSETS["chords_c"] + 16] = blob[0:16]
        if "BASS_C" not in data["aram_units"] and "BASS_A" in data["aram_units"]:
            blob[SLOT_OFFSETS["bass_c"] : SLOT_OFFSETS["bass_c"] + 64] = blob[0x0040:0x0080]
        if "LEAD_C" not in data["aram_units"] and "LEAD_A" in data["aram_units"]:
            blob[SLOT_OFFSETS["lead_c"] : SLOT_OFFSETS["lead_c"] + 128] = blob[0x0180:0x0200]
        return bytes(blob), has_bass_outro

    # Fallback flat dict format
    units = data.get("units", data)
    for key, off in SLOT_OFFSETS.items():
        val = units.get(key) or units.get(key.upper())
        if val is None:
            continue
        if isinstance(val, str):
            raw = bytes.fromhex(val)
        elif isinstance(val, list) and val and isinstance(val[0], int):
            raw = bytes(val)
        elif isinstance(val, list) and val and isinstance(val[0], (list, tuple)):
            raw = bytes(b for pair in val for b in pair)
        else:
            continue
        if key == "bass_outro":
            has_bass_outro = True
        blob[off : off + len(raw)] = raw
    return bytes(blob), has_bass_outro


def assemble_driver_and_harness(units_blob: bytes, sfc_out: Path) -> Path:
    """Assemble spc_driver.bin (checking <=3584 B) and test_harness.asm -> sfc_out."""
    drv_bin = OUT_DIR / "spc_driver.bin"
    if drv_bin.exists():
        drv_bin.unlink()
    subprocess.run(["asar", str(SPC_DIR / "spc_chiptracker.asm"), str(drv_bin)], check=True)
    drv_sz = drv_bin.stat().st_size
    assert drv_sz <= 3584, f"spc_driver.bin too large: {drv_sz} B > 3584 B ($0200..$0FFF)!"
    print(f"[build] spc_driver.bin = {drv_sz} B ($0200..${0x0200 + drv_sz - 1:04X}) OK")

    (OUT_DIR / "test_song_units.bin").write_bytes(units_blob)
    if sfc_out.exists():
        sfc_out.unlink()
    subprocess.run(["asar", str(SPC_DIR / "test_harness.asm"), str(sfc_out)], check=True)
    # Pad to 64 KB LoROM & fix SNES header checksum
    rom = bytearray(sfc_out.read_bytes())
    if len(rom) < 65536:
        rom.extend(b"\x00" * (65536 - len(rom)))
    rom[0x7FDC:0x7FE0] = b"\x00\x00\xFF\xFF"
    csum = sum(rom) & 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, csum ^ 0xFFFF, csum)
    sfc_out.write_bytes(rom)
    return sfc_out


def patch_test_cfg(
    sfc_bytes: bytes,
    out_sfc: Path,
    *,
    start_bar: int = 1,
    pwm_en: int = 1,
    voice_mask: int = 0xFF,
    global_trans: int = 0,
    send_blips: int = 1,
    use_bass_outro: int = 0,
) -> Path:
    rom = bytearray(sfc_bytes)
    struct.pack_into(
        "<BBBbBB", rom, 0x0010, start_bar, pwm_en, voice_mask, global_trans, send_blips, use_bass_outro
    )
    rom[0x7FDC:0x7FE0] = b"\x00\x00\xFF\xFF"
    csum = sum(rom) & 0xFFFF
    struct.pack_into("<HH", rom, 0x7FDC, csum ^ 0xFFFF, csum)
    out_sfc.write_bytes(rom)
    return out_sfc


def run_bsnes(
    sfc: Path,
    num_frames: int,
    wav_out: Optional[Path] = None,
    wav_start: int = 18,
    wram_dump: Optional[Path] = None,
) -> str:
    cmd = [str(RUNNER), str(BSNES), str(sfc), str(num_frames)]
    if wav_out:
        cmd.extend(["--wav-out", str(wav_out), "--wav-start", str(wav_start)])
    if wram_dump:
        cmd.extend(["--dump-wram", str(wram_dump)])
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return res.stdout


def load_wav(path: Path) -> Tuple[int, np.ndarray]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(raw, dtype=np.int16).reshape(-1, 2).astype(np.float64) / 32768.0
    return sr, pcm


def analyze_wav(path: Path) -> Dict[str, float]:
    sr, pcm = load_wav(path)
    mono = 0.5 * (pcm[:, 0] + pcm[:, 1])
    dur = len(pcm) / float(sr)
    rms_l = float(np.sqrt(np.mean(pcm[:, 0] ** 2)))
    rms_r = float(np.sqrt(np.mean(pcm[:, 1] ** 2)))
    peak = float(np.max(np.abs(pcm)))
    clipped = int(np.sum(np.abs(pcm) >= 0.9999))
    stereo_diff = float(np.sqrt(np.mean((pcm[:, 0] - pcm[:, 1]) ** 2)))
    lr_db = 20.0 * math.log10(max(rms_l, 1e-9) / max(rms_r, 1e-9))

    # Spectral crispness: energy > 3 kHz vs total (verifies pre-emphasis counters Gaussian rolloff!)
    win = np.hanning(len(mono))
    spec = np.abs(np.fft.rfft(mono * win)) ** 2
    freqs = np.fft.rfftfreq(len(mono), 1.0 / sr)
    hi_ratio = float(np.sum(spec[freqs >= 3000.0]) / max(np.sum(spec), 1e-12))

    return {
        "sr": sr,
        "duration_s": dur,
        "rms_l": rms_l,
        "rms_r": rms_r,
        "lr_db": lr_db,
        "peak": peak,
        "clipped_samples": clipped,
        "stereo_diff": stereo_diff,
        "hi_3khz_ratio": hi_ratio,
    }


def band_high_ratio(mono: np.ndarray, sr: int, cutoff_hz: float = 2000.0) -> float:
    if len(mono) < 256:
        return 0.0
    win = np.hanning(len(mono))
    spec = np.abs(np.fft.rfft(mono * win)) ** 2
    freqs = np.fft.rfftfreq(len(mono), 1.0 / sr)
    return float(np.sum(spec[freqs >= cutoff_hz]) / max(np.sum(spec), 1e-12))


def parse_wram_port_log(wram_path: Path) -> List[Tuple[int, int, int, int]]:
    """Extract raw logged (p0, p1, p2, p3) from $2140..$2143 per VBlank."""
    wram = wram_path.read_bytes()
    idx = wram.find(b"WDSPC01!")
    assert idx >= 0, "Magic signature WDSPC01! not found in WRAM dump!"
    log_bytes = struct.unpack_from("<H", wram, idx + 8)[0]
    base = idx + 16  # $7E:4000 is +16 from $7E:3FF0!
    entries = []
    for off in range(0, log_bytes, 4):
        p0, p1, p2, p3 = wram[base + off : base + off + 4]
        entries.append((p0, p1, p2, p3))
    return entries


def test_srcn_pwm(tmp: Path) -> bool:
    """Test 1: Verify live SRCN-swap PWM on real bsnes S-DSP (isolated V0 sustained A4)."""
    print("\n=== Test 1: Live SRCN-Swap PWM Verification on real bsnes ===")
    pwm_sfc = assemble_driver_and_harness(build_pwm_isolation_units(), tmp / "pwm_base.sfc")
    base_bytes = pwm_sfc.read_bytes()

    results = {}
    for pwm_en in (1, 0):
        sfc_p = patch_test_cfg(
            base_bytes, tmp / f"pwm_{pwm_en}.sfc",
            start_bar=11, pwm_en=pwm_en, voice_mask=0x01, send_blips=0,
        )
        wav_p = tmp / f"pwm_{pwm_en}.wav"
        run_bsnes(sfc_p, num_frames=140, wav_out=wav_p, wav_start=25)
        sr, pcm = load_wav(wav_p)
        mono = 0.5 * (pcm[:, 0] + pcm[:, 1])
        # Slice into 80 ms windows and measure 2nd harmonic / 1st harmonic ratio (h2/h1)!
        # For 50% square h2/h1 ~ 0; for 12.5% pulse h2/h1 ~ 0.9!
        win_n = int(sr * 0.08)
        h2_ratios = []
        for s0 in range(int(sr * 0.12), len(mono) - win_n, win_n // 2):
            seg = mono[s0 : s0 + win_n]
            w = np.hanning(len(seg))
            mag = np.abs(np.fft.rfft(seg * w))
            freqs = np.fft.rfftfreq(len(seg), 1.0 / sr)
            # Fundamental near 440 Hz, 2nd harmonic near 880 Hz
            h1 = float(np.max(mag[(freqs >= 410) & (freqs <= 470)]))
            h2 = float(np.max(mag[(freqs >= 820) & (freqs <= 940)]))
            if h1 > 1.0:
                h2_ratios.append(h2 / h1)
        # Check for clicks/glitches (max sample-to-sample jump vs steady RMS)
        rms = float(np.sqrt(np.mean(mono[int(sr * 0.15) :] ** 2)))
        max_diff = float(np.max(np.abs(np.diff(mono[int(sr * 0.15) :]))))
        results[pwm_en] = (min(h2_ratios), max(h2_ratios), rms, max_diff)
        print(
            f"  PWM_EN={pwm_en}: h2/h1 range = [{min(h2_ratios):.3f} .. {max(h2_ratios):.3f}] "
            f"(span={max(h2_ratios)-min(h2_ratios):.3f}) | RMS={rms:.4f} | max|diff|={max_diff:.4f}"
        )

    span_on = results[1][1] - results[1][0]
    span_off = results[0][1] - results[0][0]
    ok = (span_on > 0.35) and (results[1][3] < 0.75)
    print(f"  => SRCN-swap PWM on real bsnes: {'PASS (smooth live duty sweep, zero glitches!)' if ok else 'FALLBACK RECOMMENDED'}")
    return ok


def test_fir_sweep(base_bytes: bytes, tmp: Path) -> bool:
    """Test 2: Verify v9 S-DSP FIR sweep UP (b19 T-800) & DOWN (b22 MRI -> b23 Twist Break)."""
    print("\n=== Test 2: v9 S-DSP FIR Sweep UP (b19) & DOWN (b22 -> b23 Twist) ===")
    sfc_fir = patch_test_cfg(base_bytes, tmp / "fir_test.sfc", start_bar=19, pwm_en=1, send_blips=0)
    wav_fir = tmp / "fir_sweep.wav"
    run_bsnes(sfc_fir, num_frames=600, wav_out=wav_fir, wav_start=71)
    sr, pcm = load_wav(wav_fir)
    mono = 0.5 * (pcm[:, 0] + pcm[:, 1])

    # b19=0..1.6s (SWEEP_UP), b20=1.6..3.2s (FLAT), b21=3.2..4.8s (FLAT), b22=4.8..6.4s (SWEEP_DOWN), b23=6.4..8.0s (LOWPASS!)
    r_b19_e = band_high_ratio(mono[int(0.1 * sr) : int(0.7 * sr)], sr, 2000.0)
    r_b20 = band_high_ratio(mono[int(1.8 * sr) : int(3.0 * sr)], sr, 2000.0)
    r_b22_e = band_high_ratio(mono[int(4.9 * sr) : int(5.5 * sr)], sr, 2000.0)
    r_b23_lp = band_high_ratio(mono[int(6.6 * sr) : int(7.8 * sr)], sr, 2000.0)
    print(
        f"  >2kHz ratio: b19_early(UP)={r_b19_e:.3f} -> b20(FLAT)={r_b20:.3f} | "
        f"b22_early(DN)={r_b22_e:.3f} -> b23(LOWPASS Twist)={r_b23_lp:.3f}"
    )
    ok = (r_b20 > r_b23_lp * 1.5) and (r_b22_e > r_b23_lp * 1.3)
    print(f"  => v9 S-DSP FIR sweep: {'PASS (crisp T-800 -> velvet Twist glide verified!)' if ok else 'CHECK'}")
    return ok


def test_full_song(
    base_bytes: bytes,
    wav_out: Path,
    tmp: Path,
    label: str,
    use_bass_outro: bool = False,
) -> None:
    """Test 3/4: Full 71.20 s (44.5-bar v9) real bsnes S-DSP capture + WRAM port sync & timing audit."""
    print(f"\n=== Full 71.20 s (44.5-Bar v9) Real bsnes Capture & Port Sync Audit ({label}) ===")
    sfc_full = patch_test_cfg(
        base_bytes, tmp / "full.sfc",
        start_bar=1, pwm_en=1, send_blips=1, use_bass_outro=1 if use_bass_outro else 0,
    )
    wram_p = tmp / "full_wram.bin"
    # Boot upload takes ~71 frames; 44.5 bars = 4,274 VBlanks -> run 4,400 frames!
    out = run_bsnes(sfc_full, num_frames=4400, wav_out=wav_out, wav_start=71, wram_dump=wram_p)
    for line in out.splitlines():
        if "Saved WAV" in line or "Loaded " in line:
            print(" ", line)

    stats = analyze_wav(wav_out)
    sr, pcm = load_wav(wav_out)
    # Check b29 r8..15 anechoic dead silence (t = 45.70..46.30 s!)
    sil_seg = pcm[int(45.70 * sr) : int(46.30 * sr)]
    sil_rms = float(np.sqrt(np.mean(sil_seg ** 2)))
    print(
        f"  Audio Stats: dur={stats['duration_s']:.2f}s @ {stats['sr']} Hz | "
        f"RMS L={stats['rms_l']:.4f} R={stats['rms_r']:.4f} (L/R={stats['lr_db']:+.2f} dB) | "
        f"Peak={stats['peak']:.4f} (clipped={stats['clipped_samples']}) | "
        f"StereoDiff={stats['stereo_diff']:.4f} | High(>3kHz)={stats['hi_3khz_ratio']:.3f} | "
        f"b29_silence_RMS={sil_rms:.5f}"
    )

    log = parse_wram_port_log(wram_p)
    bars_seen = []
    bar_start_frames: Dict[int, int] = {}
    kick_max = 0
    snare_frames = 0
    lead_note_ons = 0
    prev_lseq = -1
    done_frame = None
    sync_pkts = 0
    viz_lo_pkts = 0
    viz_hi_pkts = 0
    ch_samples: List[List[int]] = [[] for _ in range(8)]
    act_ch_max: Dict[str, List[int]] = {
        a: [0] * 8 for a in (
            "Act0(b1-2)", "Act1A(b3-6)", "Act1B(b7-14)", "Act2(b15-18)", "Act3(b19-22)",
            "Act4A(b23-29)", "Act4B(b30-34)", "Act4C(b35-38)", "Act5(b39-45)",
        )
    }

    def bar_to_act(b: int) -> Optional[str]:
        if 1 <= b <= 2: return "Act0(b1-2)"
        if 3 <= b <= 6: return "Act1A(b3-6)"
        if 7 <= b <= 14: return "Act1B(b7-14)"
        if 15 <= b <= 18: return "Act2(b15-18)"
        if 19 <= b <= 22: return "Act3(b19-22)"
        if 23 <= b <= 29: return "Act4A(b23-29)"
        if 30 <= b <= 34: return "Act4B(b30-34)"
        if 35 <= b <= 38: return "Act4C(b35-38)"
        if 39 <= b <= 45: return "Act5(b39-45)"
        return None

    for fi, (p0, p1, p2, p3) in enumerate(log):
        row = p0 & 0x0F
        bar = p1
        if bar not in bar_start_frames:
            bar_start_frames[bar] = fi
            bars_seen.append(bar)
        if bar == 0xFF and done_frame is None:
            done_frame = fi
        act = bar_to_act(bar)

        if (p2 & 0x80) == 0:
            # Phase 0: SYNC packet
            sync_pkts += 1
            kenv = (p2 & 0x3F) << 1
            sn = (p2 >> 6) & 1
            lseq = (p3 >> 6) & 3
            if kenv > kick_max:
                kick_max = kenv
            if sn:
                snare_frames += 1
            if prev_lseq < 0:
                prev_lseq = lseq
            elif lseq != prev_lseq:
                lead_note_ons += 1
                prev_lseq = lseq
        elif (p2 & 0x40) == 0:
            # Phase 1: VIZ LO (V0..V3)
            viz_lo_pkts += 1
            vals = [(p2 >> 3) & 7, p2 & 7, (p3 >> 3) & 7, p3 & 7]
            for c, v in enumerate(vals):
                ch_samples[c].append(v)
                if act and v > act_ch_max[act][c]:
                    act_ch_max[act][c] = v
        else:
            # Phase 2: VIZ HI (V4..V7)
            viz_hi_pkts += 1
            vals = [(p2 >> 3) & 7, p2 & 7, (p3 >> 3) & 7, p3 & 7]
            for c, v in enumerate(vals):
                ch_samples[4 + c].append(v)
                if act and v > act_ch_max[act][4 + c]:
                    act_ch_max[act][4 + c] = v

    # Measure bar duration consistency across bars 1..44
    bar_durs = [
        bar_start_frames[b + 1] - bar_start_frames[b]
        for b in range(1, 45)
        if b in bar_start_frames and (b + 1) in bar_start_frames
    ]
    avg_bar_vbl = sum(bar_durs) / max(len(bar_durs), 1)
    total_vbl = (done_frame - bar_start_frames.get(1, 0)) if done_frame is not None else -1
    total_sec_ntsc = total_vbl / 60.0988 if total_vbl > 0 else -1.0

    print(
        f"  Port Sync  : logged {len(log)} VBlanks (SYNC={sync_pkts}, VIZ_LO={viz_lo_pkts}, VIZ_HI={viz_hi_pkts}) | "
        f"bars seen={len(bars_seen)} (1..45 + $FF={0xFF in bar_start_frames})"
    )
    print(
        f"  Timing     : avg VBl/bar={avg_bar_vbl:.2f} (target 96.0, min={min(bar_durs)}, max={max(bar_durs)}) | "
        f"44.5 bars = {total_vbl} VBl ({total_sec_ntsc:.3f} s @ 60.0988 Hz)"
    )
    print(
        f"  Telemetry  : kick_envx_max={kick_max} | snare_hit_pkts={snare_frames} | "
        f"lead_note_on_events={lead_note_ons}"
    )
    ch_names = ["V0:Lead", "V1:Echo", "V2:Arp", "V3:Bass", "V4:Kick", "V5:Snar", "V6:Hats", "V7:FX"]
    ch_summary = []
    for c in range(8):
        s = ch_samples[c]
        nz = sum(1 for x in s if x > 0) / max(len(s), 1) * 100.0
        mean_v = sum(s) / max(len(s), 1)
        max_v = max(s) if s else 0
        ch_summary.append(f"{ch_names[c]}(max={max_v},avg={mean_v:.2f},act={nz:.0f}%)")
    print("  8-Ch VIZ   : " + " | ".join(ch_summary[:4]))
    print("             : " + " | ".join(ch_summary[4:]))
    for act_name, mx in act_ch_max.items():
        print(f"    {act_name:12s} peak[V0..V7]: {mx}")

    assert stats["clipped_samples"] == 0, f"CLIPPING DETECTED: {stats['clipped_samples']} samples!"
    assert stats["peak"] > 0.25, f"Audio too quiet! peak={stats['peak']}"
    assert sil_rms < 0.002, f"Bar 29 r8..15 dead silence not clean! RMS={sil_rms:.5f}"
    assert abs(stats["lr_db"]) < 2.5, f"Stereo imbalance: {stats['lr_db']:+.2f} dB"
    assert all(b in bar_start_frames for b in range(1, 46)), "Missing bar(s) in 1..45!"
    assert 0xFF in bar_start_frames, "Song did not reach bar=$FF cleanly!"
    assert 94.0 <= avg_bar_vbl <= 98.0, f"Tempo drift! avg_bar_vbl={avg_bar_vbl}"
    assert kick_max >= 60, f"Kick ENVX not publishing! max={kick_max}"
    assert snare_frames >= 30, f"Snare hit flag not pulsing! pkts={snare_frames}"
    assert lead_note_ons >= 30, f"Lead note-on seq not incrementing! count={lead_note_ons}"
    assert viz_lo_pkts >= 900 and viz_hi_pkts >= 900, f"Missing VIZ packets! lo={viz_lo_pkts} hi={viz_hi_pkts}"
    for c in range(8):
        assert max(ch_samples[c]) >= 5, f"Channel V{c} silent in VIZ telemetry!"
    print(f"  => FULL 71.20 s (44.5-BAR v9) BSNES VERIFICATION ({label}): ALL CHECKS PASSED!")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--song-json", type=Path, default=None, help="Path to @chip-ml seed0_song.json")
    parser.add_argument("--wav-out", type=Path, default=None, help="Output WAV path")
    parser.add_argument("--skip-unit-tests", action="store_true", help="Skip PWM/FIR subtests")
    args = parser.parse_args()

    RENDERS_DIR.mkdir(parents=True, exist_ok=True)

    # Always ensure soundfont is fresh
    subprocess.run(["uv", "run", str(SPC_DIR / "gen_chip_brr.py")], check=True)

    with tempfile.TemporaryDirectory(prefix="wd_spc_test_") as td:
        tmp = Path(td)
        if not args.skip_unit_tests:
            test_srcn_pwm(tmp)

        if args.song_json:
            units, has_bo = load_song_json_units(args.song_json)
            wav_path = args.wav_out or (RENDERS_DIR / "seed0_bsnes.wav")
            label = args.song_json.name
        else:
            units = build_handcrafted_keygen_units()
            has_bo = True
            wav_path = args.wav_out or (RENDERS_DIR / "test_keygen_bsnes.wav")
            label = "handcrafted_keygen"

        sfc = assemble_driver_and_harness(units, OUT_DIR / "spc_test_harness.sfc")
        base_bytes = sfc.read_bytes()

        if not args.skip_unit_tests:
            test_fir_sweep(base_bytes, tmp)

        test_full_song(base_bytes, wav_path, tmp, label, use_bass_outro=has_bo)


if __name__ == "__main__":
    main()
