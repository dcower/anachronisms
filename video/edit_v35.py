"""The complete film with a measured Mini-ARC search curve."""
import csv
from edit_v34 import e,sh,ex,launch,txt,put,page,green,muted,white,ink,gold,ImageDraw,Image,np
import edit_v34 as previous


def curve(n):
    with (e.ROOT/'data/mini_arc_v35.csv').open() as f:rows=list(csv.DictReader(f))
    assert [int(r['max_attempts']) for r in rows]==list(range(1,13))
    rates=[int(r['correct'])*100/int(r['puzzles']) for r in rows]
    canvas=page();d=ImageDraw.Draw(canvas)
    txt(canvas,80,'Mini-ARC accuracy by attempt limit',57)
    txt(canvas,158,'Exact matches on 460 held-out puzzles',37,muted)
    def y(v):return round(696-(v-40)*10.5)
    xs=[160+77*i for i in range(12)]
    for value in range(40,81,10):
        d.line((116,y(value),1040,y(value)),fill=(52,63,81),width=2)
        txt(canvas,y(value),str(value)+'%',27,muted,63,True)
    for j,x in enumerate(xs):txt(canvas,741,str(j+1),30,white,x,True)
    txt(canvas,804,'Maximum programs tried per puzzle',36)
    txt(canvas,888,'Search stops when a program matches both examples.',33,muted)
    for i in range(n):
        im=canvas.copy();d=ImageDraw.Draw(im);last=min(11,max(0,(i-22)//14))
        points=[(xs[k],y(rates[k])) for k in range(last+1)]
        if last:d.line(points,fill=green,width=6,joint='curve')
        for k,(x,cy) in enumerate(points):
            r=10 if k in (0,3,7,11) else 7
            d.ellipse((x-r,cy-r,x+r,cy+r),fill=gold if k==0 else green,outline=ink,width=2)
            if k in (0,3,7,11):txt(im,cy-(64 if k==0 else 42),f'{rates[k]:.1f}%',38,gold if k==0 else green,min(x,995))
        yield im


def render(seg,f0,n,shells,explainers):
    if seg.layout=='arc_curve':
        for i,im in enumerate(curve(n)):
            yield sh.compose_frame(np.asarray(im),seg.caption,seg.spec,seg.platform,(f0+i)/(e.TOTAL_FRAMES-1),i+8)
        return
    for i,a in enumerate(previous.render(seg,f0,n,shells,explainers)):
        im=Image.fromarray(a);d=ImageDraw.Draw(im);lay=seg.layout
        def band(lo,hi):d.rectangle((0,lo,1079,hi),fill=ink)
        if lay=='arc_with_strip':
            band(742,947)
            if i<n*.53:
                txt(im,796,'A three-layer MinGRU builds a program',44)
                txt(im,866,'one grid operation at a time.',44,gold)
            else:
                txt(im,796,'On retries, it samples from the top 8 operations',39)
                txt(im,866,'based on what still differs in both grids.',39,gold)
        elif lay=='sketch':
            band(721,947);txt(im,786,'A vision model generates vector bytecode',45);txt(im,849,'from your sketch.',45)
        elif lay=='snes_music':
            band(811,947);txt(im,849,"This video's music was composed by a 55K-param RNN",37,gold);txt(im,907,'running in real time on SNES.',39,white)
        elif lay=='explainer_jit':
            band(0,107);txt(im,59,'A language model generates 43 bytes of SuperFX code.',40,gold)
            if i/n>=.78:
                band(714,947);txt(im,817,'The SuperFX directly executes those instructions.',43)
        elif lay=='solo_386':
            band(817,947);txt(im,849,'4-bit quantization packs two weights per byte.',39,green);txt(im,906,'5.55 MB model file  /  8 MB RAM  /  time-lapse',29,muted,mono=True)
        elif lay=='cold_open_3dgs' and i<128:
            band(0,95);txt(im,58,'Try all 19 demos in your browser',44,gold)
        elif lay=='explainer_3dgs' and i<576:
            stage=min(3,(i+40)//144);band(864,947)
            txt(im,902,['Project 3D points onto the screen','Sort splats from back to front','Expand each point into a disc','Approximate transparency with dithering'][stage],38)
        elif lay=='explainer_3dgs':
            band(848,947);txt(im,892,'Denser dot patterns simulate higher opacity.',41)
        elif lay=='vmu_code_split':
            d.rectangle((6,844,492,939),fill=ink);txt(im,870,'A language model writes',33,white,250);txt(im,911,'one program for both.',33,white,250)
        yield np.asarray(im)


def setup():
    e.DEFAULT_TIMELINE=e.ROOT/'timeline_v35.py';e.DEFAULT_AUDIO=e.ROOT/'out/soundtrack_v35.wav';e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v35.mp4'
    e.PROTECTED_OUTPUTS.update(f'anachronistic_v{i}.mp4' for i in range(23,35))
    ns=dict(Seg=e.Seg,Shot=e.Shot);exec(e.DEFAULT_TIMELINE.read_text(),ns)
    e.TOTAL_BARS=sum(s.bars for s in ns['TIMELINE']);e.TOTAL_FRAMES=round(e.TOTAL_BARS*128);e.TOTAL_SEC=e.TOTAL_FRAMES/60
    e.render_segment=render;return ns['TIMELINE']
if __name__=='__main__':setup();e.main()
