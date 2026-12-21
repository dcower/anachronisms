"""Cut actual emulated music ROM captures to picture, without changing pitch or tempo."""
from pathlib import Path
import numpy as np, subprocess, wave
from edit_v23 import ROOT,Seg,Shot,load_wav_stereo
from launch_cuts import build

def score(v):
    segs=build(v,Seg,Shot);sr=48000
    if v in (35,37,38):
        ns=dict(Seg=Seg,Shot=Shot)
        exec((ROOT/f'timeline_v{v}.py').read_text(),ns)
        segs=ns['TIMELINE']
    pos=np.rint(np.cumsum([0]+[s.bars for s in segs])*102400).astype(int)
    out=np.zeros((pos[-1],2));ends={s.layout:pos[i] for i,s in enumerate(segs)}
    t=ends['snes_music']; u=ends['explainer_vmu']; outro=ends['outro_wall']
    spans=[(0,'overworld',5.4)]
    if v in (32,35,37,38):spans.extend([(pos[3],'boss',8.1),(pos[5],'forest',4.2),(pos[8],'overworld',24.1 if v==38 else 31.8)])
    else:spans.append((pos[2],'forest',12.1))
    spans.extend([(t,'take1',17.5),(u,'starlight',8.3)])
    if v in (32,35,37,38):
        synth=ends['vmu_code_split']+51200
        spans.extend([(synth+61440,'piezo',1.28),(ends['vmu_rack'],'starlight',24.1)])
    spans.append((len(out),None,0))
    for (start,name,offset),(end,nxt,_) in zip(spans,spans[1:]):
        path=ROOT/'data/vmu_bytebeat_riser_v18.wav' if name=='piezo' else ROOT/'clips/music'/name/'audio.wav'
        wav,r=load_wav_stereo(str(path));assert r==sr
        a=int(offset*r);m=end-start;chunk=wav[a:a+m].copy();assert len(chunk)==m,(name,m,len(chunk))
        chunk*=min(3,.16/(np.mean(chunk**2)**.5+1e-9)) if name!='piezo' else .62
        k=round(sr*(.008 if not start else .025));chunk[:k]*=np.linspace(0,1,k)[:,None]
        k=round(sr*(.033 if nxt else 1.65));chunk[-k:]*=np.linspace(1,0,k)[:,None]
        out[start:end]=chunk
    out[outro:]*=np.linspace(1,.45,len(out)-outro)[:,None]
    path=ROOT/f'out/soundtrack_v{v}.wav';assert not path.exists()
    subprocess.run(['ffmpeg','-v','error','-f','f32le','-ar','48000','-ac','2','-i','-','-af','loudnorm=I=-14:TP=-2:LRA=9,aresample=48000,apad,atrim=end_sample='+str(len(out)),'-c:a','pcm_s16le',str(path)],input=out.astype('<f4').tobytes(),check=True)
    print(v,len(out)/sr,[(s.layout,round(pos[i]/sr,2)) for i,s in enumerate(segs)])
if __name__=='__main__':
    for v in (33,32):score(v)
