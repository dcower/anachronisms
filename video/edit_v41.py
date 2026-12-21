"""Count-independent invitation, same footage and audio as v39."""
from functools import partial
from edit_v38 import setup, e, sh, render, page, txt, gold, np


def gallery_render(seg, f0, n, shells, explainers):
    for i, frame in enumerate(render(seg, f0, n, shells, explainers)):
        if seg.layout == 'cold_open_3dgs' and i < 128:
            header = page()
            txt(header, 58, 'Try the demos', 43, gold)
            frame = frame.copy()
            frame[:96] = np.asarray(header)[:96]
        yield frame


if __name__ == '__main__':
    setup()
    e.DEFAULT_TIMELINE = e.ROOT / 'timeline_v41.py'
    e.DEFAULT_OUT = e.ROOT / 'out/anachronistic_v41.mp4'
    e.PROTECTED_OUTPUTS.update(('anachronistic_v38.mp4','anachronistic_v39.mp4','anachronistic_v40.mp4'))
    sh.render_outro_wall = partial(sh.render_outro_wall, closing_line='Try the demos')
    e.render_segment = gallery_render
    e.main()
