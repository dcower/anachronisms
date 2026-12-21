"""Use a single typographic style for each complete sentence."""
import edit_v35 as prev
from edit_v35 import e,sh,ex,Image,ImageDraw,np,white,ink


def block(im,box,lines,size,fill=ink):
    x0,y0,x1,y1=box
    d=ImageDraw.Draw(im);d.rectangle(box,fill=fill)
    face=sh.font(sh.F_TITLE,size);step=round(size*1.08)
    ascent=face.getbbox('H',anchor='ls')[1]
    y=round((y0+y1-step-ascent)/2)-2
    for line in lines:
        xy=((x0+x1)//2,y)
        l,t,r,b=d.textbbox(xy,line,font=face,anchor='ms')
        assert l>x0+6 and r<x1-6 and t>y0 and b<y1,(line,l,t,r,b)
        d.text(xy,line,font=face,fill=white,anchor='ms');y+=step


def revise(a,lay,t):
    im=Image.fromarray(a)
    if lay=='snes_music':
        block(im,(0,811,1079,947),("This video's music was composed by a",'55K-param RNN running in real time on SNES.'),43)
    elif lay=='arc_with_strip':
        lines=('A three-layer MinGRU builds a program','one grid operation at a time.') if t<.53 else ('On retries, it samples from the top 8 operations','based on what still differs in both grids.')
        block(im,(0,742,1079,947),lines,42)
    elif lay=='sketch':
        block(im,(0,721,1079,947),('A vision model generates','vector bytecode from your sketch.'),46)
    elif lay=='explainer_vmu':
        lines=('491 bytes used at peak','21 bytes free') if t<.45 else ('Each new token updates','the same 192 bytes.')
        block(im,(507,664,1068,828),lines,39)
    elif lay=='vmu_code_split':
        block(im,(6,844,492,939),('A language model writes','one program for both.'),33)
    elif lay=='vmu_tiles_split':
        block(im,(528,834,1032,906),('Streams 8×8 tiles to the LCD','without a framebuffer.'),26,(13,16,21))
    elif lay=='solo_386':
        block(im,(0,817,1079,947),('4-bit quantization packs two weights per byte.','5.55 MB model file  /  8 MB RAM  /  time-lapse'),38)
    return np.asarray(im)

layouts={'snes_music','arc_with_strip','sketch','explainer_vmu','vmu_code_split','vmu_tiles_split','solo_386'}
def render(seg,f0,n,shells,explainers):
    for i,a in enumerate(prev.render(seg,f0,n,shells,explainers)):
        yield revise(a,seg.layout,i/n) if seg.layout in layouts else a

if __name__=='__main__':
    prev.setup();e.DEFAULT_TIMELINE=e.ROOT/'timeline_v36.py';e.DEFAULT_OUT=e.ROOT/'out/anachronistic_v36.mp4'
    e.PROTECTED_OUTPUTS.add('anachronistic_v35.mp4');e.render_segment=render;e.main()
