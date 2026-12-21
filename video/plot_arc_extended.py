"""Draw all measured search budgets; ticks double along the x axis."""
import csv,math
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont
root=Path(__file__).resolve().parent
rows=list(csv.DictReader((root/'data/mini_arc_1024.csv').open()))
assert len(rows)==1024
im=Image.new('RGB',(2800,1640),'#0B1018');d=ImageDraw.Draw(im)
fg='#f5f7fa';dim='#adbcd0';green='#62ddb6';amber='#ffca75'
def text(x,y,s,size=25,c=fg,anchor='lm'):
    f=ImageFont.truetype('/System/Library/Fonts/Supplemental/DIN Alternate Bold.ttf',size*2)
    d.text((2*x,2*y),s,font=f,fill=c,anchor=anchor)
def x(k):return 118+118*math.log2(k)
def y(rate):return 663-(rate-40)*9.5
text(62,63,'Mini-ARC accuracy by search budget',47)
text(62,120,'Integer reference solver   /   460 held-out puzzles   /   exact output grid required',27,dim)
for v in range(40,91,10):
    d.line((220,2*y(v),2630,2*y(v)),fill='#293748',width=2);text(93,y(v),str(v)+'%',23,dim,'rm')
for i in range(11):text(x(2**i),698,f'{2**i:,}',24,dim,'mm')
text(708,761,'Maximum programs tried per puzzle (log scale)',28,fg,'mm')
pts=[(round(2*x(i)),round(2*y(float(r['accuracy_percent'])))) for i,r in enumerate(rows,1)]
d.line(pts[:12],fill=amber,width=7);d.line(pts[11:],fill=green,width=7)
for k in (1,12,128,1024):
    px,py=pts[k-1];c=amber if k<=12 else green
    if k==12:
        for yi in range(py+24,1326,24):d.line((px,yi,px,yi+11),fill=amber,width=2)
        text(px/2+18,551,'ROM limit: 12',24,amber)
    d.ellipse((px-10,py-10,px+10,py+10),fill=c)
    text(px/2+(30 if k==1 else 0),py/2-(68 if k==1 else 34),"%.1f%%"%float(rows[k-1]['accuracy_percent']),30,c,'mm')
im.resize((1400,820),Image.Resampling.LANCZOS).save(root/'critique/mini_arc_1024.png')
