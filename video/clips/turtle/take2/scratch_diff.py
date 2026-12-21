import subprocess,numpy as np,sys
for take in ['take1','take2']:
    raw=subprocess.run(['ffmpeg','-loglevel','error','-i',f'{take}/video.mkv','-f','rawvideo','-pix_fmt','rgb24','-'],capture_output=True).stdout
    v=np.frombuffer(raw,np.uint8).reshape(-1,224,256,3)[:,30:160,48:208].astype(int)
    d=np.abs(np.diff(v,axis=0)).sum(axis=(1,2,3))
    act=np.where(d>0)[0]
    # group
    segs=[];s=act[0];p=act[0]
    for a in act[1:]:
        if a-p>30: segs.append((s,p));s=a
        p=a
    segs.append((s,p))
    print(take,len(v),[(round(a/60.1,2),round(b/60.1,2)) for a,b in segs])
