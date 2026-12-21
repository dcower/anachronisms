"""Run with version 32 (complete film) or 33 (X trailer)."""
import sys
import numpy as np
from PIL import Image, ImageDraw
import edit_v23 as e, shells as sh, explainers as ex
from launch_cuts import build

base=e.render_segment
ink=(10,13,20); white=(244,246,252); muted=(181,193,209); gold=sh.ACCENT; orange=(255,150,94); green=(104,227,156)

def page():return Image.new('RGB',(1080,948),ink)
def txt(im,y,label,size=44,color=white,x=540,mono=False):
    d=ImageDraw.Draw(im);ft=sh.font(sh.F_MONO_BOLD if mono else sh.F_TITLE,size)
    assert d.textlength(label,font=ft)<2*min(x,1080-x),label
    d.text((x,y),label,font=ft,fill=color,anchor='mm')
def put(im,a,cx,cy,w,h):
    im.paste(Image.fromarray(a).resize((w,h),Image.Resampling.NEAREST),(cx-w//2,cy-h//2))

def intro(seg,n):
    edges=[0]+[round(32*b) for b in seg.cuts]+[n]
    for k,s in enumerate(seg.shots):
        frames=e.shot_frames(s,edges[k+1]-edges[k]);label=['Vision Pro','Relighting','Cross section','Morph'][k]
        for i,f in enumerate(frames):
            im=Image.new('RGB',(1080,948),tuple(map(int,f[50,55])))
            if k==0:put(im,f[81:161,80:176],540,470,864,720)
            else:put(im,f[50:174,50:206],540,469,936,744)
            txt(im,58,'Play all 19 demos in your browser' if k==0 else '21 MHz SuperFX  /  64 KB cart SRAM',44 if k==0 else 32,gold,mono=k>0)
            txt(im,888,label,47,white,mono=False)
            yield im, f'{1016 if k==0 else 1532:,} splats · {s.speed:g}×'

def walkthrough(n):
    for i in range(n):
        im=page();k=min(3,i//144);p=(i%144)/144
        if i<576:
            # One full orbit, one 80-frame wipe per boundary. Same yaw on both sides.
            stages=ex._render_mario_4stages_cached(round(-32+256*i/576)%256,18800)
            a=stages[k].copy(); w=0
            if k<3:
                w=round(160*ex._ease_in_out((i%144-63)/80));a[:,:w]=stages[k+1][:,:w]
            put(im,a,540,475,960,768)
            if 0<w<160:ImageDraw.Draw(im).line((60+w*6,91,60+w*6,859),fill=gold,width=3)
            names=['3D points','Depth order','Solid discs','Bayer dithering'];tips=['Project each point onto the screen','Draw distant splats first','Give each point a radius','Use a dot pattern to show opacity']
            j=k+int(w>=80);txt(im,48,f'{j+1} / 4     {names[j]}',46,gold);txt(im,900,tips[j],38)
        else:
            p=(i-576)/(n-577);u=ex._ease_in_out((p-.08)/.8);op=round(12+50*u)
            txt(im,100,'How SuperFX draws a soft edge',58);txt(im,221,'Smooth blend',43,muted,277);txt(im,221,'SNES pixels',43,gold,803)
            bg,g=ex._smooth_gpu_splat_base(450,7);alpha=g[...,None]*(op/64);color=np.array([241,77,57]);put(im,(bg*(1-alpha)+color*alpha).astype('uint8'),277,497,450,450)
            yy,xx=np.indices((15,15));lut=ex._gsu_luts()[3][7];mask=((op*lut.astype(int))>>8)>ex.BAYER4[yy%4,xx%4];dots=np.where(mask[:,:,None],color,[27,32,43]).astype('uint8');dots=dots.repeat(30,0).repeat(30,1);dots[::30]=ink;dots[:,::30]=ink;put(im,dots,803,497,450,450)
            txt(im,791,f'{round(op*100/64)}% opacity',36,muted,277);txt(im,791,f'{mask.sum()} solid pixels',36,gold,803);txt(im,882,'More dots make the splat look more opaque.',42)
        yield im, '1,532 splats' if i<576 else '4×4 Bayer'

def pc(n):
    for i in range(n):
        t=i/(n-1);a,j,_,_=e.persian386_step_at(t,.06,.79);im=page()
        txt(im,66,'MS-DOS  /  8 MB RAM',38,green,mono=True);put(im,a,540,456,640,640)
        txt(im,828,'Denoising step %d of 8'%j if t<.79 else '128 × 128 output',40)
        txt(im,896,'4-bit weights fit in memory   /   time-lapse',31,muted,mono=True)
        yield im,'9.4M params'

def cats(seg,n):
    seq=[e.shot_frames(s,n) for s in seg.shots]
    for i in range(n):
        im=page();txt(im,115,'Two GANs and a diffusion model',56);txt(im,186,'64 × 64 pixels   /   time-lapse',31,muted,mono=True)
        for j,(name,count,dur) in enumerate([('Turbo GAN','66K','5.2 s'),('HQ GAN','214K','16.3 s'),('Diffusion','54K','33.4 s')]):
            x=192+j*348;txt(im,282,name,42,white,x);put(im,seq[j][i][48:176,64:192],x,489,320,320);txt(im,705,count+' params',29,muted,x,True);txt(im,839,dur,51,gold,x)
        txt(im,770,'Generation time on SuperFX',31,muted)
        yield im,seg.spec

def jit(n):
    trace=ex._load_jit_trace();rows=ex._JIT_DISPLAY_ROWS
    for i in range(n):
        t=i/n;im=page();step=min(17,int(t*23));idx=next(j for j,r in enumerate(rows) if r[0]<=step<=r[1]);row=rows[idx]
        txt(im,59,'A language model writes 43 bytes of code',49,gold)
        a=trace['step_frames'][step] if t<.78 else trace['anim_frames'][int((t-.78)*n/4)%len(trace['anim_frames'])]
        put(im,a,540,405,720,576)
        if t<.78:
            txt(im,770,row[2]+'    '+row[4].replace('·','  '),36,muted,mono=True);txt(im,857,row[5].capitalize(),54)
        else:
            txt(im,770,'SuperFX runs the code from cartridge RAM',43);txt(im,857,'No interpreter',38,muted)
        yield im,'148K params'

def sketch(seg,n):
    for i,a in enumerate(e.shot_frames(seg.shots[0],n)):
        im=page();txt(im,140,'Draw with the D-pad',50);txt(im,248,'Your sketch',41,muted,274);txt(im,248,'Vector program',41,gold,806)
        for x,cx in [(16,274),(144,806)]:put(im,a[24:120,x:x+96],cx,477,432,432)
        txt(im,791,'The model adds or erases one shape at a time.',40);txt(im,864,'16 × 16 pixels',32,muted,mono=True);yield im,seg.spec

def memory(n):
    for i in range(n):
        t=i/(n-1);a=ex.render_explainer_vmu(t,sh.render_vmu_single);im=Image.fromarray(a);d=ImageDraw.Draw(im);d.rectangle((496,0,1080,948),fill=ink)
        def right(y,s,z=38,c=white):txt(im,y,s,z,c,789)
        right(101,'512 bytes of RAM',51,orange)
        if t<.51:
            right(204,'Each square is one byte.',37);put(im,a[112:385,520:1036],789,431,516,273);right(648,'491 bytes in use',47);right(720,'21 bytes free',39,green)
        else:
            right(215,'Memory for two tokens',37);right(318,'Example transformer cache',34,muted);right(389,'2 × 384 = 768 bytes',44);right(536,'MinGRU state',36,muted);right(610,'192 bytes',56,green);right(730,'Same size for every token.',36)
        right(860,'VMU emulator  /  sped up',30,muted);yield im,'106K params'

def tiles(seg,n):
    raw=e.load_range(e.CLIPS/'vmu-cats/take3/video.mkv',0,61);changes=np.flatnonzero((raw[1:]!=raw[:-1]).any((1,2,3)))+1
    assert len(changes)==26
    def split(a):return (a[:,:,0]<90).reshape(4,8,6,8).transpose(0,2,1,3).reshape(24,8,8)
    bits=split(raw[-1]);assert all(np.array_equal(split(raw[j])[:k],bits[:k]) for k,j in enumerate(changes[1:]))
    for i in range(n):
        frame=min(len(raw)-1,46+8*i);done=np.searchsorted(changes[2:],frame,side='right');p=ex.render_vmu_tiles_panel((done+.01)/24*.7,complete_t=.7,tiles=bits)
        a=sh.render_vmu_split_stage(raw[frame],p,shell_color='pearl',btn_a_down=i<6,icons=('GAME',));im=Image.fromarray(a);txt(im,894,'16× playback',29,muted,250,True);yield im,seg.spec

def render(seg,f0,n,shells,explainers):
    layout=seg.layout
    if layout=='cold_open_3dgs':stream=intro(seg,n)
    elif layout=='explainer_3dgs':stream=walkthrough(n)
    elif layout=='solo_386':stream=pc(n)
    elif layout=='split_3':stream=cats(seg,n)
    elif layout=='explainer_jit':stream=jit(n)
    elif layout=='sketch':stream=sketch(seg,n)
    elif layout=='explainer_vmu':stream=memory(n)
    elif layout=='vmu_tiles_split':stream=tiles(seg,n)
    else:
        for i,a in enumerate(base(seg,f0,n,shells,explainers)):
            if layout=='arc_with_strip':
                im=Image.fromarray(a);ImageDraw.Draw(im).rectangle((0,742,1080,947),fill=ink)
                txt(im,798,'SuperFX tests each program against the examples.',40)
                if i/n<.77:txt(im,879,'One attempt: 45.7% of 460 puzzles solved',37,muted)
                else:txt(im,879,'Up to 12 attempts: 73.7% solved',46,green)
                a=np.array(im)
            if layout=='snes_music':
                im=Image.fromarray(a);ImageDraw.Draw(im).rectangle((0,818,1080,859),fill=ink);txt(im,838,'Soundtrack generated by this SNES cartridge',34,gold);a=np.array(im)
            yield a
        return
    for i,(im,badge) in enumerate(stream):
        yield sh.compose_frame(np.asarray(im),seg.caption,badge,seg.platform,(f0+i)/(e.TOTAL_FRAMES-1),i+8)

if __name__=='__main__':
    v=int(sys.argv.pop(1));assert v in (32,33)
    e.TOTAL_BARS=sum(s.bars for s in build(v,e.Seg,e.Shot));e.TOTAL_FRAMES=round(e.TOTAL_BARS*128);e.TOTAL_SEC=e.TOTAL_FRAMES/60
    e.DEFAULT_AUDIO=e.ROOT/f'out/soundtrack_v{v}.wav';e.DEFAULT_TIMELINE=e.ROOT/f'timeline_v{v}.py';e.DEFAULT_OUT=e.ROOT/f'out/anachronistic_v{v}.mp4'
    assert not e.DEFAULT_OUT.exists();e.PROTECTED_OUTPUTS.update(f'anachronistic_v{i}.mp4' for i in range(23,34) if i!=v)
    e.render_segment=render;e.main()
