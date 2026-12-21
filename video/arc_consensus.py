"""Compare first-match with whole-grid voting on the locked Mini-ARC test suite.
Run: uv run --with numpy python -B arc_consensus.py
"""
import csv,random
from collections import Counter
from arc_curve import root,ml,ARCSModel,FastARCSModel,build_composition_splits,sample_puzzle_for_ops,run_vm
from ref_arc import D_MODEL,N_LAYERS,MAX_OPS,TOK_BOS,OP_HALT,apply_op,grid_match_score
import numpy as np


def candidates(solver,examples,seed,limit):
    # Cache deterministic decoder results for common opcode prefixes. Sampling
    # still consumes the original RNG stream, including duplicate candidates.
    a,b,c,d=examples
    cache={};model=solver.model;rng=model.init_rng(seed)
    for i in range(limit):
        x,y=a,c;prev=TOK_BOS;prefix=();state=None
        for step in range(MAX_OPS):
            if prefix not in cache:
                h=[np.zeros(D_MODEL,dtype=np.int32) for _ in range(N_LAYERS)] if state is None else [v.copy() for v in state]
                logits=solver.step_decoder(prev,solver.encode_pair(x,b,y,d),h)
                if not step:logits[OP_HALT]=-128
                cache[prefix]=(logits,h)
            logits,state=cache[prefix]
            op,rng=model.select_token(logits,i,rng)
            if op==OP_HALT:break
            x,y=apply_op(op,x),apply_op(op,y);prefix+=op,;prev=op
            if x==b and y==d:break
        yield prefix+(OP_HALT,),grid_match_score(x,b)+grid_match_score(y,d),rng


def vote(votes,default):
    # Counter preserves insertion order: first grid seen wins a plurality tie.
    return max(votes,key=votes.get) if votes else default


def predict(solver,examples,test,seed,limit,check):
    baseline=solver.solve_puzzle(*examples,test,seed,n_tries=limit)['traces'] if check else []
    best=-1;fallback=None;seen=set();all_votes=Counter();unique=Counter();stops={}
    for k,(p,score,rng) in enumerate(candidates(solver,examples,seed,limit),1):
        if k<=len(baseline):
            tr=baseline[k-1];assert (tuple(tr['prog']),tr['total_score'],tr['rng_end'])==(p,score,rng)
        if score>best:
            best=score;fallback=tuple(run_vm(test,p))
        if score==72:
            out=tuple(run_vm(test,p));all_votes[out]+=1
            if p not in seen:
                seen.add(p);unique[out]+=1
            for threshold in (1,3,5):
                if threshold not in stops and all_votes[out]>=threshold:stops[threshold]=(out,k)
        yield {'first':stops.get(1,(fallback,k)), 'samples':(vote(all_votes,fallback),k), 'distinct':(vote(unique,fallback),k), 'race3':stops.get(3,(vote(all_votes,fallback),k)), 'race5':stops.get(5,(vote(all_votes,fallback),k))},len(all_votes)>1


def suite():
    splits=build_composition_splits(seed=2026);rng=random.Random(2803)
    for key,reps in [('train_1op',1),('held_out_2op',2),('held_out_3op',2)]:
        for ops in splits[key]:
            for _ in range(reps):
                p=sample_puzzle_for_ops(rng,ops,max_attempts=100)
                if p is None:continue
                seed=rng.randint(1,0xfffe)
                if reps==2:yield p,seed


def main():
    solver=FastARCSModel(ARCSModel.unpack((ml/'out/arc_llm.bin').read_bytes()))
    limit=1024;methods=('first','samples','distinct','race3','race5');stats={m:np.zeros((limit,4),dtype=int) for m in methods};conflict=np.zeros(limit,dtype=int)
    for j,(p,seed) in enumerate(suite()):
        *examples,test,target=p;truth=tuple(target)
        for i,(results,disagree) in enumerate(predict(solver,examples,test,seed,limit,j%20==0)):
            conflict[i]+=disagree;ref=results['first'][0]==truth
            for m,(answer,cost) in results.items():
                ok=answer==truth;stats[m][i]+=(ok,cost,ok and not ref,ref and not ok)
    assert j+1==460
    old=list(csv.DictReader((root/'data/mini_arc_1024.csv').open()));assert len(old)==limit
    with (root/'data/mini_arc_consensus.csv').open('w',newline='') as f:
        w=csv.writer(f);w.writerow(['cap','policy','correct_of_460','accuracy_pct','mean_attempts','wins_vs_first','losses_vs_first','conflicting_valid_grids_full_search'])
        for i,row in enumerate(old):
            ref,cost=stats['first'][i,:2];assert int(row['correct_of_460'])==ref and round(int(cost)/460,4)==float(row['mean_attempts'])
            for m in methods:
                ok,cost,gain,loss=stats[m][i].tolist();assert ok==ref+gain-loss
                r=[i+1,m,ok,round(100*ok/460,3),round(cost/460,4),gain,loss,int(conflict[i])];w.writerow(r)
                if i+1 in (12,32,128,285,1024):print(*r)
if __name__=='__main__':main()
