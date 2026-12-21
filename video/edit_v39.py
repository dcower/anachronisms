"""Keep the full pacing cut and use the same invitation at both ends."""
from functools import partial
from edit_v38 import setup,e,sh

if __name__=='__main__':
    setup()
    e.DEFAULT_TIMELINE=e.ROOT/'timeline_v39.py'
    e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v39.mp4'
    e.PROTECTED_OUTPUTS.add('anachronistic_v38.mp4')
    sh.render_outro_wall=partial(sh.render_outro_wall,closing_line='Try all 19 in your browser')
    e.main()
