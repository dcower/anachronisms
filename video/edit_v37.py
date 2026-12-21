"""Full film with platform-only lower thirds and a longer moving end card."""
import edit_v36 as prev
from edit_v36 import e,sh,ex,Image,ImageDraw,np,ink
from launch_edit import txt, muted


def render(seg,f0,n,shells,explainers):
    if seg.layout=='outro_wall':
        streams=[e.shot_frames(s,n) for s in seg.shots]
        for i in range(n):
            # The wall's existing opacity curve spans 0.14 to 0.25.
            u=0 if i<180 else .14+.11*min(1,(i-180)/40)
            yield shells.render_outro_wall([stream[i] for stream in streams],u)
        return
    for i,a in enumerate(prev.render(seg,f0,n,shells,explainers)):
        if seg.layout=='vmu_tiles_split':
            im=Image.fromarray(a);ImageDraw.Draw(im).rectangle((5,854,491,937),fill=ink)
            txt(im,894,'Time-lapse',30,muted,250,True);a=np.asarray(im)
        yield a


def setup():
    e.DEFAULT_TIMELINE=e.ROOT/'timeline_v37.py';e.DEFAULT_AUDIO=e.ROOT/'out/soundtrack_v37.wav';e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v37.mp4'
    e.PROTECTED_OUTPUTS.update(f'anachronistic_v{i}.mp4' for i in range(23,37))
    ns=dict(Seg=e.Seg,Shot=e.Shot);exec(e.DEFAULT_TIMELINE.read_text(),ns)
    e.TOTAL_BARS=sum(s.bars for s in ns['TIMELINE']);e.TOTAL_FRAMES=round(e.TOTAL_BARS*128);e.TOTAL_SEC=e.TOTAL_FRAMES/60
    original=sh.compose_frame
    def platform_only(stage_948,caption,spec_badge,platform,*args,**kwargs):
        return original(stage_948,caption,'',platform,*args,**kwargs)
    sh.compose_frame=platform_only;e.render_segment=render
    return ns['TIMELINE']
if __name__=='__main__':setup();e.main()
