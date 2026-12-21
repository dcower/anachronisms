"""Reproduce the published integer benchmark at all 12 search budgets."""
import csv,json,random,sys
from pathlib import Path
root=Path(__file__).resolve().parent
ml=root.parent/'snes/code-gen/arc/ml'
sys.path.insert(0,str(ml))
from ref_arc import ARCSModel,FastARCSModel,run_vm,TOP_K
from gen_corpus import build_composition_splits,sample_puzzle_for_ops

def main():
    saved=json.loads((ml/'out/ood_eval.json').read_text())['metrics']
    model=FastARCSModel(ARCSModel.unpack((ml/'out/arc_llm.bin').read_bytes()))
    split=build_composition_splits(seed=2026);rng=random.Random(2026+777)
    totals=[]
    # Match the RNG consumption of build_ood_eval_suite, including its seen controls.
    for key,reps,label in [('train_1op',1,'id_1op'),('held_out_2op',2,'ood_2op'),('held_out_3op',2,'ood_3op')]:
        correct=[0]*12;n=0
        for ops in split[key]:
            for _ in range(reps):
                puzzle=sample_puzzle_for_ops(rng,ops,max_attempts=100)
                if puzzle is None:continue
                n+=1;seed=rng.randint(1,0xfffe);*examples,test,target=puzzle
                r=model.solve_puzzle(*examples,test,seed,n_tries=12)
                # Search stops on a perfect demo fit; use the earliest max on ties.
                for k in range(1,13):
                    best=max(r['traces'][:k],key=lambda tr:tr['total_score'])
                    correct[k-1]+=int(run_vm(test,best['prog'])==target)
        print(label,n,correct,flush=True)
        assert n==saved[label]['n_puzzles'] and all(correct[int(k)-1]==v for k,v in saved[label]['test_counts'].items())
        if reps==2:totals.append(correct)
    with (root/'data/mini_arc_v35.csv').open('w',newline='') as f:
        writer=csv.writer(f);writer.writerow(['max_attempts','two_op_correct_of_240','three_op_correct_of_220','correct','puzzles','accuracy_percent'])
        for k,(a,b) in enumerate(zip(*totals),1):writer.writerow([k,a,b,a+b,460,f'{100*(a+b)/460:.4f}'])
    print('Top k',TOP_K)
if __name__=='__main__':main()
