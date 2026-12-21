from launch_cuts import build
BPM = 112.5
TIMELINE = build(32, Seg, Shot)
# Start at the first initialized framebuffer, before any image rows.
for seg in TIMELINE:
    if seg.layout == 'split_3':
        for shot, last in zip(seg.shots, (315, 985, 2011)):
            shot.src, shot.end, shot.speed = 3/60, last/60, 1.0
