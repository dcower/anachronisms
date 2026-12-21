"""Evaluate every search cap using the cartridge's integer reference policy."""
import csv,random,sys
from pathlib import Path
from arc_curve import root,ml,ARCSModel,FastARCSModel,build_composition_splits,sample_puzzle_for_ops,run_vm
import numpy as np

limit=1024
model=FastARCSModel(ARCSModel.unpack((ml/'out/arc_llm.bin').read_bytes()))
split=build_composition_splits(seed=2026);rng=random.Random(2803)
counts=np.zeros((limit,5),dtype=np.int64)
for key,reps in [('train_1op',1),('held_out_2op',2),('held_out_3op',2)]:
    for ops in split[key]:
        for _ in range(reps):
            p=sample_puzzle_for_ops(rng,ops,max_attempts=100)
            if p is None:continue
            seed=rng.randint(1,0xfffe)
            if reps==1: continue
            *examples,test,target=p
            tr=model.solve_puzzle(*examples,test,seed,n_tries=limit)['traces']
            best=-1; correct=False
            for i,item in enumerate(tr):
                if item['total_score']>best:
                    best=item['total_score'];correct=run_vm(test,item['prog'])==target
                # Selection depends only on the two examples. Freeze after early stop.
                sl=slice(i,None) if i==len(tr)-1 else i
                counts[sl]+=[int(correct),i+1,int(best==72),int(correct and best==72),1]
assert (counts[:,4]==460).all()
with (root/'data/mini_arc_extended.csv').open() as f:
    old=list(csv.DictReader(f));assert len(old)==128
    for i,r in enumerate(old):
        assert counts[i,0]==int(r['correct_of_460']) and counts[i,2]==int(r['demo_matches']) and round(int(counts[i,1])/460,2)==float(r['mean_tries'])
with (root/'data/mini_arc_1024.csv').open('w',newline='') as f:
    w=csv.writer(f);w.writerow(['limit','correct_of_460','accuracy_percent','mean_attempts','both_examples_matched','matched_examples_but_wrong_test'])
    for k,(correct,used,matched,both,n) in enumerate(counts.tolist(),1):
        row=[k,correct,round(correct*100/n,4),round(used/n,4),matched,matched-both];w.writerow(row)
        if k in (1,4,12,32,64,128,256,512,768,1024):print(row)
print('Peak first at',1+counts[:,0].argmax(),counts[:,0].max(),'last change at',np.flatnonzero(np.diff(counts[:,0]))[-1]+2)
