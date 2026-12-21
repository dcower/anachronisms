from pathlib import Path
import launch_cuts
exec(Path(launch_cuts.__file__).with_name('timeline_v34.py').read_text())
for seg in TIMELINE:
    if seg.layout == 'explainer_3dgs': seg.caption='How Gaussian splatting works on SNES'
    if seg.layout == 'snes_music': seg.caption='MinGRU music generation on SNES';seg.spec='SuperFX + SPC700'
    if seg.layout == 'vmu_code_split':seg.caption='Generating graphics and sound in code'
    if seg.shots and seg.shots[0].slug=='mixer':seg.caption='An RNN generates game logic and sprites on SNES'
    if seg.shots and seg.shots[0].slug=='arcade':seg.caption='An RNN generates arcade games on SNES'
    if seg.layout=='arc_with_strip':seg.caption='Program synthesis for Mini-ARC on SNES'
index=next(i for i,s in enumerate(TIMELINE) if s.layout=='arc_with_strip')
TIMELINE.insert(index+1,Seg(bars=2.5,layout='arc_curve',caption='Test-time compute on SNES',spec='Mini-ARC'))
