"""Preserve the extended edit while distinguishing ROM downloads from browser demos."""
from functools import partial
from edit_v38 import setup, e, sh, render, page, txt, gold, np


def gallery_render(seg, f0, n, shells, explainers):
    for i, frame in enumerate(render(seg, f0, n, shells, explainers)):
        if seg.layout == 'cold_open_3dgs' and i < 128:
            header = page()
            txt(header, 58, '17 browser demos and 2 downloadable games', 43, gold)
            frame = frame.copy()
            frame[:96] = np.asarray(header)[:96]
        yield frame


if __name__ == '__main__':
    setup()
    e.DEFAULT_TIMELINE = e.ROOT / 'timeline_v40.py'
    e.DEFAULT_OUT = e.ROOT / 'out/anachronistic_v40.mp4'
    e.PROTECTED_OUTPUTS.update(('anachronistic_v38.mp4','anachronistic_v39.mp4'))
    sh.render_outro_wall = partial(sh.render_outro_wall, closing_line='Explore all 19 projects')
    e.render_segment = gallery_render
    e.main()
