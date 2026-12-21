"""Edit decisions shared by the film and short. Durations are in 128-frame bars."""
from pathlib import Path


def build(version,Seg,Shot):
    ns=dict(Seg=Seg,Shot=Shot)
    exec(Path(__file__).with_name('timeline_v31.py').read_text(),ns)
    s=ns['TIMELINE']; short=version==33
    def setshot(j,caption,spec='',bars=None,**kwargs):
        item=s[j];item.caption=caption;item.spec=spec
        if bars: item.bars=bars
        for key,value in kwargs.items(): setattr(item,key,value)
    def clip(take,src,speed=1):return Shot('3dgs',f'take{take}/video.mkv',src,speed)
    setshot(0,'3D Gaussian Splatting on SNES','21 MHz SuperFX',3.5,shots=[clip(1,26.8,1.35),clip(2,1.6,2.0),clip(2,28.95,1.1),clip(2,36.44,1.35)],cuts=[4,7,9.5],top_stamp='')
    setshot(1,'Language model on a Dreamcast VMU','106K params',top_stamp='600 kHz on battery · 512 bytes of RAM')
    setshot(2,'Gaussian splatting on SuperFX','1,532 splats',2.5 if short else 6.5)
    setshot(3,'Image diffusion on an Intel 386','9.4M params',2.5 if short else 3.25)
    setshot(4,'Image generation on SNES','64 KB cart SRAM',2.75)
    setshot(5,'Generating SuperFX machine code','148K params',2 if short else 2.75)
    setshot(6,'SuperFX runs the generated code','15 fps',1 if short else 1.25)
    setshot(7,'Generating shaders and 3D models','SuperFX',1.75,tags=['Shader program · 146K params','3D model · 150K params'],footers=['The model writes shader bytecode','A CSG program builds the mesh'],header_text='Code generation on SNES')
    s[7].shots[1].speed=1.0
    setshot(8,'Turning sketches into vector code','223K params',1.75,layout='sketch',shots=[Shot('sketch','take1/video.mkv',1.25,.85,end=4.4)])
    turtle=Seg(bars=1.5,layout='single',shots=[Shot('turtle','take2/video.mkv',20.65,.54,end=22.4)],caption='Generating vector art programs on SNES',spec='153K params')
    setshot(9,'SNES generates game code and sprites','162K params',2.25,phase_pills=[('Generating sprites and rules · 2×',(226,184,87)),('Playing at 60 fps',(74,222,128))],cuts=[3.5]);s[9].shots[0].speed=2
    setshot(10,'Generating arcade rules on SNES','156K params',1.25,cuts=[2]);s[10].shots[0].speed=1
    setshot(11,'Solving Mini-ARC puzzles on SNES','203K params',2.75);s[11].shots[0].speed=.98
    setshot(12,'MinGRU composes music on SNES','55K params',2 if short else 2.75)
    setshot(13,'Text generation on Dreamcast VMU','106K params',2.5 if short else 3,trans_in='')
    setshot(14,'Autoregressive image generation','129K params',2.25,shots=[Shot('vmu-cats','take3/video.mkv',1.54,16)])
    setshot(15,'One program drives graphics and sound','79K params');s[15].shots[0].speed=.53
    setshot(16,'Text, images and sound on VMU','3 demos');s[16].shots[1]=Shot('vmu-cats','take3/video.mkv',32,16,end=59.4)
    setshot(17,'3DGS Game Demo: Specimen Tube','580 splats',1.5);s[17].shots[0].speed=1
    setshot(18,'3DGS Game Demo: Boss Fight','576 splats',2.25,cuts=[3.1]);s[18].shots[0].speed=1;s[18].shots[1].src=21.98;s[18].shots[1].speed=1
    s[19].shots[13]=Shot('vmu-cats','take3/video.mkv',58.6,.25,end=60.2);s[19].bars=1.75 if short else 2.25
    order=[0,18,3,5,6,12,13,14,19] if short else [0,1,2,17,18,3,4,5,6,7,'art',8,9,10,11,12,13,14,15,16,19]
    if short:
        s[0].bars=2; s[0].shots=s[0].shots[:2];s[0].cuts=[4];s[0].shots[1].speed=1.45
        s[13].bars=2.75;s[3].bars=2.75
    return [turtle if i=='art' else s[i] for i in order]
