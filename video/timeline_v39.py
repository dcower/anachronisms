from pathlib import Path
import launch_cuts
exec(Path(launch_cuts.__file__).with_name('timeline_v37.py').read_text())
for seg in TIMELINE:
    slug=seg.shots[0].slug if seg.shots else ''
    if seg.layout=='cold_open_3dgs':
        # Complete the lighting orbit and slice/reveal before the next effect.
        seg.bars=6.75;seg.cuts=[6,14,21]
        for shot,start,stop,beats in zip(seg.shots,[26.3,1.48,29.32,36.64],[29.5,7.5,32.92,40.22],[6,8,7,6]):
            shot.src=start;shot.speed=(stop-start)*60/(beats*32);shot.end=stop
    elif seg.layout=='cold_open_vmu':
        seg.bars=1.5;seg.shots[0].speed=.78
    elif seg.layout=='explainer_jit':seg.bars=4
    elif seg.layout=='split_2':
        seg.bars=2.25;seg.shots[0].src=19.65
    elif seg.layout=='sketch':
        seg.bars=2.25;seg.shots[0].src=.45;seg.shots[0].speed=.83
    elif seg.layout=='arc_with_strip':
        seg.bars=3.25;seg.shots[0].speed=.82
    elif seg.layout=='vmu_rack':
        seg.bars=1.75
        for shot in seg.shots:shot.speed*=5/7
    elif seg.layout=='single':
        if slug=='proto-tube':seg.bars=2;seg.shots[0].src=11.25
        elif slug=='proto-boss':seg.bars=2.75;seg.cuts=[5];seg.shots[0].src=8.75
        elif slug=='jit':
            seg.bars=2;seg.cuts=[4];seg.shots[0].src=9.32;seg.shots[1].src=14.25
        elif slug=='mixer':
            seg.bars=2.75;seg.cuts=[5];seg.shots[0].src=7.75
        elif slug=='arcade':
            seg.bars=2.25;seg.cuts=[4];seg.shots[0].src=4.45;seg.shots[1].src=11.15;seg.shots[1].end=14.0
