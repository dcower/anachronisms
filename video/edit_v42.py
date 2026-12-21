"""Render the opening captures directly, without the old promotional title layers."""
from functools import partial
from edit_v38 import setup, e, sh, render, txt, gold, np
from launch_edit import put, Image, white


def gallery_render(seg, f0, n, shells, explainers):
    if seg.layout != 'cold_open_3dgs':
        yield from render(seg, f0, n, shells, explainers)
        return
    edges = [0, *(round(b*e.BEAT*e.FPS) for b in seg.cuts), n]
    labels = ('Vision Pro', 'Relighting', 'Cross section', 'Morph')
    for k, shot in enumerate(seg.shots):
        for i, frame in enumerate(e.shot_frames(shot, edges[k+1]-edges[k])):
            stage = Image.new('RGB', (1080,948), tuple(map(int, frame[50,55])))
            if k == 0:
                put(stage,frame[81:161,80:176],540,470,864,720)
            else:
                put(stage,frame[50:174,50:206],540,469,936,744)
                txt(stage,58,'21 MHz SuperFX  /  64 KB cart SRAM',32,gold,mono=True)
            txt(stage,888,labels[k],47,white)
            elapsed = edges[k]+i
            yield shells.compose_frame(np.asarray(stage),seg.caption,'',seg.platform,
                                       (f0+elapsed)/(e.TOTAL_FRAMES-1),elapsed+8)


if __name__=='__main__':
    setup()
    e.DEFAULT_TIMELINE=e.ROOT/'timeline_v42.py'
    e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v42.mp4'
    e.PROTECTED_OUTPUTS.update(f'anachronistic_v{i}.mp4' for i in range(38,42))
    sh.render_outro_wall=partial(sh.render_outro_wall,closing_line='Try the demos')
    e.render_segment=gallery_render
    e.main()
