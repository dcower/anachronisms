# Overview film

The gallery serves `assets/overview.mp4`. Editing, capture, benchmarking and plotting scripts live here. The full production inputs, intermediate renders and local dependencies are private, not part of a fresh web checkout. Local media can be restored under `video/{clips,data,critique,out,sheets}`. The editor expects ffmpeg and ffprobe in PATH.

Run from the repository root (use a new output path to avoid overwriting an old cut):

```sh
uv run --with numpy --with pillow video/edit_v42.py --out video/out/review.mp4 --preset medium
uv run --with numpy --with pillow video/verify_stability.py video/out/review.mp4 --timeline video/timeline_v42.py
```

The 386 capture patch adds frame export to `386/image-gen/persian386.c` without maintaining another copy of the engine. Mini-ARC scripts use `snes/code-gen/arc/ml`; run `arc_curve.py`, `arc_extended.py` and `arc_consensus.py` in that order. The extended results are reference-solver experiments, not timings or features of the shipping SNES ROM.
