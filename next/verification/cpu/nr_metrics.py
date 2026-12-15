"""Per-position metrics for neural comparisons. Positive paired intervals favor the candidate."""
from quality import *
from sys import argv
def paired_deltas(rows,base,cand,field='loss',N=10000):
    data=[dict(r,loss=r[field])for r in rows if r['engine']in(base,cand)]
    return compare(data,base,cand,N)['all']
def add_metrics(rows,src):
    labels={r['id']:r for r in read(src)}
    for row in rows:
        x=labels[row['id']]
        v=row['reported']; vals=x['scores'];move=v['move']
        assert move in vals and max(vals.values())==row['best'] and vals[move]==row['chosen'] and row['best']-row['chosen']==row['loss']
        if v.get('exact'): assert v['score']==row['best']==row['chosen']
        if 'scores' in v:
            out=v['scores']
            assert set(vals)==set(out) and max(out.values())==v['score']==out[move]
            if v.get('exact'):assert out==vals
            row['mae_all']=statistics.fmean(abs(out[m]-vals[m])for m in vals)
    return rows
def show(rows,base,candidates):
    s=summary(rows)
    for k in [base]+list(candidates):
        vals=[x for x in rows if x['engine']==k]
        print(k,s[k]['all'],flush=True)
        if 'mae_all'in vals[0]:
            print('All legal MAE',avg([x['mae_all'] for x in vals]),{stage:avg([x['mae_all']for x in vals if x['empties']==stage])for stage in sorted({x['empties']for x in vals})},flush=True)
        if k!=base:
            print('Regret CI',paired_deltas(rows,base,k),flush=True)
            if 'mae_all'in vals[0]:print('Legal MAE CI',paired_deltas(rows,base,k,'mae_all'),flush=True)
            print('Best-score MAE CI',paired_deltas(rows,base,k,'error'),flush=True)
def adapt(rows):
    return [dict(x,engine='NR_adaptive')for x in rows if x['engine']==('NR11' if x['empties']<=17 else 'NR8')]
if __name__=='__main__':
    fn=Path('runs/'+argv[1]+'.jsonl'); rows=add_metrics(read(fn),Path('sets/'+argv[2]+'.jsonl'))
    if 'NR_adaptive'in argv: rows+=adapt(rows)
    show(rows,argv[3],argv[4:])
