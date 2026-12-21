from pathlib import Path
import launch_cuts
exec(Path(launch_cuts.__file__).with_name('timeline_v36.py').read_text())
for seg in TIMELINE:
    seg.spec=''
    if seg.phase_pills:
        seg.phase_pills[0]=('Generating sprites and rules · time-lapse',seg.phase_pills[0][1])
    if seg.layout=='outro_wall':
        seg.bars=5
        for s in seg.shots:
            if s.slug=='vmu-cats':s.src,s.end=25,59.9
            if s.slug=='vmu-lm':s.src,s.end=8.55,10.99
            if s.slug=='persian386':s.src=0
            if s.slug=='arc':s.src,s.end=11.4,16.65
            if s.slug=='arcade':s.end=18.9
            if s.slug=='proto-boss':s.src,s.end=10.2,20.7
            if s.slug=='3dgs':s.end=7.5
            if s.end is not None:s.speed=(s.end-s.src)/(seg.bars*128/60)
