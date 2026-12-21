"""Pacing pass on the complete film; retain v37's lower thirds and outro."""
import edit_v37 as previous
from edit_v37 import e,sh,ex,Image,np,ink,txt
from launch_edit import page,put,gold


def render(seg,f0,n,shells,explainers):
    if seg.layout!='explainer_jit':
        yield from previous.render(seg,f0,n,shells,explainers)
        return
    # Keep the instruction-by-instruction build at its original speed. Spend
    # the extra time on the running shader, not on a frozen frame of text.
    frames=ex._load_jit_trace()['anim_frames']
    start=275
    for i,frame in enumerate(previous.render(seg,f0,352,shells,explainers)):
        if i==start:break
        yield frame
    for i in range(start,n):
        im=page();txt(im,59,'A language model generates 43 bytes of SuperFX code.',40,gold)
        put(im,frames[(i-start)*len(frames)//(n-start)],540,405,720,576)
        txt(im,817,'The SuperFX directly executes those instructions.',43)
        yield sh.compose_frame(np.asarray(im),seg.caption,'',seg.platform,(f0+i)/(e.TOTAL_FRAMES-1),i+8)


def setup():
    previous.setup();e.DEFAULT_TIMELINE=e.ROOT/'timeline_v38.py';e.DEFAULT_AUDIO=e.ROOT/'out/soundtrack_v38.wav';e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v38.mp4'
    e.PROTECTED_OUTPUTS.add('anachronistic_v37.mp4');ns=dict(Seg=e.Seg,Shot=e.Shot);exec(e.DEFAULT_TIMELINE.read_text(),ns)
    e.TOTAL_BARS=sum(s.bars for s in ns['TIMELINE']);e.TOTAL_FRAMES=round(e.TOTAL_BARS*128);e.TOTAL_SEC=e.TOTAL_FRAMES/60
    e.render_segment=render;return ns['TIMELINE']
if __name__=='__main__':setup();e.main()
