"""Real-time-paced capture of CAT512 (vmu_cats.vms) from the project's LC8670 emulator.

Usage:
  capture_vmu.py sweep OUT_PNG coat:seed:temp ...       -> final-cat contact sheet
  capture_vmu.py take OUT_DIR coat:seed:temp [...]      -> video.mkv (48x32 raw LCD, 30 fps) + audio.wav
Pacing: 1,000,000 LC8670 cycles per second (6 MHz crystal / 6, docked VMU).
"""
import subprocess, sys, wave
from pathlib import Path
import numpy as np

ROM_DIR = (Path(__file__).resolve().parents[3] / "vmu/image-gen/rom")
sys.path.insert(0, str(ROM_DIR))
from vmu_emu import VMUEmulator, BTN_A  # noqa: E402

VMS = (ROM_DIR / "out" / "vmu_cats.vms").read_bytes()
BG = np.array((158, 179, 147), np.uint8)   # project LCD background
FG = np.array((24, 38, 28), np.uint8)      # project LCD dark pixel
FPS = 30
CPS = 1_000_000
SR = 44100


def parse(spec):
    c, s, t = spec.split(":")
    return int(c), int(s, 0), int(t)


def lcd(emu):
    px = np.array(emu.get_lcd_pixels(), np.uint8)
    return np.where(px[..., None] == 1, FG, BG)


def boot(emu):
    assert emu.run(500_000) == 2


def set_cfg(emu, coat, seed, temp):
    r = emu.state.ram[0]
    r[0x5E] = seed & 0xFF; r[0x5F] = (seed >> 8) & 0xFF; r[0x60] = temp; r[0x61] = coat


class Recorder:
    def __init__(self, emu):
        self.emu = emu
        self.frames = []
        self.t = 0.0                 # virtual seconds
        self.audio_events = []       # (time_s, on, freq)
        self.cyc0 = emu.cycles
        self.halt_offset = 0.0       # virtual time spent halted (cycles don't advance)

    def drain_buzz(self):
        for ev in self.emu.buzz_events():
            ts = self.halt_offset + (ev["cycle"] - self.cyc0) / CPS
            self.audio_events.append((ts, ev["on"], ev["freq_hz"]))
        self.emu.state.buzz_count = 0

    def advance(self, seconds, buttons=None):
        if buttons is not None:
            self.emu.set_buttons(buttons)
        n = int(round(seconds * FPS))
        for _ in range(n):
            self.t += 1.0 / FPS
            target = self.cyc0 + int((self.t - self.halt_offset) * CPS)
            while self.emu.cycles < target:
                st = self.emu.run(target - self.emu.cycles)
                if st == 2:  # halted waiting for input: wall time passes, cycles don't
                    self.halt_offset = self.t - (self.emu.cycles - self.cyc0) / CPS
                    break
            self.drain_buzz()
            self.frames.append(lcd(self.emu))

    def is_halted(self):
        return bool(self.emu.state.halted)


def render_audio(events, dur):
    n = int(dur * SR)
    out = np.zeros(n, np.float32)
    events = sorted(events)
    for i, (ts, on, f) in enumerate(events):
        if not on or f <= 0:
            continue
        te = dur
        for ts2, on2, _ in events[i + 1:]:
            te = ts2; break
        te = min(te, ts + 0.25)
        a, b = int(ts * SR), int(te * SR)
        if b <= a:
            b = a + int(0.004 * SR)
        tt = np.arange(b - a) / SR
        out[a:b] += 0.25 * np.sign(np.sin(2 * np.pi * f * tt))
    out = np.clip(out, -1, 1)
    return (out * 32767).astype(np.int16)


def take(out_dir, specs):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    emu = VMUEmulator(VMS)
    rec = Recorder(emu)
    rec.frames.append(lcd(emu))
    boot(emu)  # power-on -> splash (0.5 s of cycles, captured as static splash)
    rec.cyc0 = emu.cycles
    rec.advance(1.5)
    for i, spec in enumerate(specs):
        coat, seed, temp = parse(spec)
        set_cfg(emu, coat, seed, temp)
        rec.advance(0.2, BTN_A)
        rec.advance(0.1, 0)
        # run until generation finishes (halted again)
        while not rec.is_halted():
            rec.advance(1.0 / FPS)
        rec.advance(2.0)
    frames = np.stack(rec.frames)
    dur = len(frames) / FPS
    p = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                        "-s", "48x32", "-r", str(FPS), "-i", "-", "-c:v", "ffv1", "-pix_fmt", "rgb24",
                        str(out_dir / "video.mkv")], input=frames.tobytes())
    assert p.returncode == 0
    pcm = render_audio(rec.audio_events, dur)
    with wave.open(str(out_dir / "audio.wav"), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(pcm.tobytes())
    print(f"{out_dir}: {len(frames)} frames, {dur:.2f}s, {len(rec.audio_events)} buzz events")


def sweep(out_png, specs):
    from PIL import Image
    tiles = []
    for spec in specs:
        coat, seed, temp = parse(spec)
        emu = VMUEmulator(VMS); boot(emu); set_cfg(emu, coat, seed, temp)
        emu.set_buttons(BTN_A)
        emu.run(200_000_000)
        emu.set_buttons(0); emu.run(1000)
        tiles.append(lcd(emu))
        print(spec, emu.cycles)
    cols = 4
    rows = (len(tiles) + cols - 1) // cols
    sheet = np.zeros((rows * 36, cols * 52, 3), np.uint8)
    for i, t in enumerate(tiles):
        y, x = (i // cols) * 36 + 2, (i % cols) * 52 + 2
        sheet[y:y + 32, x:x + 48] = t
    Image.fromarray(sheet).resize((sheet.shape[1] * 4, sheet.shape[0] * 4), Image.NEAREST).save(out_png)


if __name__ == "__main__":
    mode, out, *specs = sys.argv[1:]
    (sweep if mode == "sweep" else take)(out, specs)
