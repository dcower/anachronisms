"""v32 full film with a clean start for all generators and a keyed VMU trace."""
import numpy as np
from PIL import Image, ImageDraw
import launch_edit as launch
from launch_edit import e, sh, ex, txt, put, page, gold, green, muted, white, ink


def pc(n):
    for i in range(n):
        t=i/(n-1);a,j,_,_=e.persian386_step_at(t,.075,.77);im=page()
        txt(im,56,'MS-DOS  /  integer-only diffusion',34,green,mono=True)
        put(im,a,540,423,608,608)
        txt(im,774,('Denoising step %d of 8'%j if j else 'Starting from noise') if t<.77 else '128 × 128 output',38)
        txt(im,849,'4-bit NF4: two weights per byte',43,green)
        txt(im,906,'5.55 MB model file  /  8 MB RAM  /  time-lapse',29,muted,mono=True)
        yield im,'9.4M params'


def cats(seg,n):
    # Keep all output steps. Compress only the leading computation before
    # first visible pixels, then play the visible generation at a steady rate.
    seq=[]
    for shot,start,finish in zip(seg.shots,(13,32,6),(210,246,278)):
        raw=e.load_range(e.CLIPS/shot.slug/shot.take,0,shot.end+.1)[:,48:176,64:192]
        first=int(np.flatnonzero(raw.max((1,2,3))>60)[0]);last=round(shot.end*60)
        idx=np.interp(np.arange(n),[0,start-1,start,finish],[round(shot.src*60),first-1,first,last]).astype(int)
        assert raw[idx[0]].max()<=60 and raw[idx[start]].max()>60
        seq.append(raw[idx])
    for i in range(n):
        im=page();txt(im,115,'Two GANs and a diffusion model',56);txt(im,186,'64 × 64 pixels   /   time-lapse',31,muted,mono=True)
        for j,(name,count,dur) in enumerate([('Turbo GAN','66K','5.2 s'),('HQ GAN','214K','16.3 s'),('Diffusion','54K','33.4 s')]):
            x=192+j*348;txt(im,282,name,42,white,x)
            ImageDraw.Draw(im).rectangle((x-162,327,x+161,650),outline=(68,79,100),width=2)
            put(im,seq[j][i],x,489,320,320);txt(im,705,count+' params',29,muted,x,True);txt(im,839,dur,51,gold,x)
        txt(im,770,'Generation time on SuperFX',31,muted)
        yield im,seg.spec


def memory(n):
    trace=ex._load_vmu_xray()
    labels=['Model state','Math workspace','Other RAM']
    colors=np.array([(240,132,65),(70,192,224),(149,151,187)],dtype=float)
    regions={'state':0,'act':1,'ffn':1,'ctrl':2,'stack':2,'topk':2}
    ids=np.array([regions[ex._classify_wram(*divmod(i,256))[0]] for i in range(512)])
    assert np.bincount(ids).tolist()==[192,112,208]
    for i in range(n):
        t=i/(n-1);st=ex.get_vmu_state(t);fi=st['frame_idx'];im=page()
        canvas=np.array(im);sh.render_vmu_single(ex.get_vmu_lcd_frame(t),cx=254,cy=474,scale=7,variant='smoke',btn_a_down=st['btn_a'],icons=st['icons'],canvas=canvas)
        im=Image.fromarray(canvas);d=ImageDraw.Draw(im)
        def right(y,s,z=36,c=white):txt(im,y,s,z,c,789)
        right(85,'512 bytes of RAM',53,launch.orange)
        right(154,'1 square = 1 byte. Writes flash white.',31,muted)
        heat=trace['act'][fi].astype(float)[:,None]/255
        rgb=colors[ids]*.74;rgb+=(255-rgb)*heat
        for bank,x in enumerate((536,800)):
            block=rgb[bank*256:(bank+1)*256].reshape(16,16,3).astype(np.uint8)
            grid=block.repeat(15,0).repeat(15,1);grid[14::15,:]=ink;grid[:,14::15]=ink
            im.paste(Image.fromarray(grid),(x,205))
        for j,label in enumerate(labels):
            y=495+j*52;d.rectangle((539,y-13,565,y+13),fill=tuple(colors[j].astype(int).tolist()))
            d.text((587,y),label,font=sh.font(sh.F_TITLE,35),fill=white,anchor='lm')
            d.text((1036,y),('192 B','112 B','208 B')[j],font=sh.font(sh.F_MONO_BOLD,29),fill=tuple(colors[j].astype(int).tolist()),anchor='rm')
        d.line((538,649,1038,649),fill=(59,67,82),width=2)
        if t<.45:
            right(715,'491 bytes used at peak',39);right(778,'21 bytes free',35,green)
        else:
            right(715,'Each new token updates',38);right(774,'the same 192 bytes.',42,launch.orange)
        right(873,'VMU emulator  /  sped up',29,muted)
        yield im,'106K params'


def render(seg,f0,n,shells,explainers):
    if seg.layout in ('solo_386','split_3','explainer_vmu'):
        stream={'solo_386':lambda:pc(n),'split_3':lambda:cats(seg,n),'explainer_vmu':lambda:memory(n)}[seg.layout]()
        for i,(im,badge) in enumerate(stream):
            yield sh.compose_frame(np.asarray(im),seg.caption,badge,seg.platform,(f0+i)/(e.TOTAL_FRAMES-1),i+8)
    else:yield from launch.render(seg,f0,n,shells,explainers)

if __name__=='__main__':
    e.DEFAULT_TIMELINE=e.ROOT/'timeline_v34.py';e.DEFAULT_AUDIO=e.ROOT/'out/soundtrack_v32.wav';e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v34.mp4'
    e.PROTECTED_OUTPUTS.update(f'anachronistic_v{i}.mp4' for i in range(23,34))
    e.TOTAL_BARS=sum(s.bars for s in launch.build(32,e.Seg,e.Shot));e.TOTAL_FRAMES=round(e.TOTAL_BARS*128);e.TOTAL_SEC=e.TOTAL_FRAMES/60
    e.render_segment=render;e.main()
