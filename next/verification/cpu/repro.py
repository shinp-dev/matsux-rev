"""Cold search, side-to-move scores, fixed CPU budgets: direct Edax against deployed distribution."""
from nr_metrics import *
import sys
def make_cmd(args):
    home=args.home.resolve()
    if args.native is not None:
        nr,weights,ed,ev=map(lambda p:Path(p).resolve(),args.native)
    else:
        nr,weights,ed,ev=home/'nrwrap.exe',home/'models',home/'edax46-bench.exe',home/'official-eval.dat'
    for p in (nr,ed,ev,weights/'eval-e6bbc4f6.zst',weights/'eval_sm-e6bbc4f6.zst'):
        if not p.is_file():raise ValueError('Missing local file (run prepare-models first): '+str(p))
    cfg=json.loads((home/'config.json').read_text(encoding='utf-8-sig'))
    c1=next(x for x in cfg['cpu']if x['dialect']=='native'); c2=next(x for x in cfg['cpu']if x['dialect']=='edax')
    c1['command']=[str(nr),str(weights),'1','1']
    c1['required_files']=[str(weights/p)for p in ('eval-e6bbc4f6.zst','eval_sm-e6bbc4f6.zst')]
    c2['command']=[str(ed),str(ev),'1','16']
    if args.mode in ('quick','review'):
        assert c1.get('quick_depth')==[[17,11],[64,8]] and c1.get('review_depth')==10,'unexpected policy: change package/config'
    outcfg=args.out.with_suffix('.local.json')
    outcfg.write_text(json.dumps(cfg,indent=2),encoding='utf-8')
    z={p.name:digest(p.read_bytes()) for p in [nr,ed,ev,weights/'eval-e6bbc4f6.zst',weights/'eval_sm-e6bbc4f6.zst',home/'matsux.py',home/'config.json']}
    return c2['command'], [sys.executable,str(home/'matsux.py'),'--config',str(outcfg.resolve()),'--bench'] if not args.direct else c1['command'],z,c1['name']
def once(args):
    src=args.positions or Path(__file__).resolve().parent/'sets'/('heldout-400.jsonl' if args.mode=='review'else'heldout-1000.jsonl')
    rows=read(src)
    if len({x['id']for x in rows})!=len(rows):raise ValueError('duplicate labels')
    for x in rows:valid(x)
    random.Random(args.seed).shuffle(rows)
    if args.limit:rows=rows[:args.limit]
    args.out.parent.mkdir(exist_ok=True,parents=True)
    if args.out.exists():raise FileExistsError(args.out)
    ed,nr,digests,name=make_cmd(args)
    meta=dict(src=src.name,sha256=digest(src.read_bytes()),mode=args.mode,seed=args.seed,limit=args.limit,hashes=digests,direct=args.direct)
    mode='review' if args.mode=='review' else 'quick'
    cmp='NR' if args.direct else 'MatsuX'
    with ExitStack()as stack,args.out.open('x',newline='\n')as f:
        engine={};meta['cold_first_ms']={}
        for k,cmd in [('ED12',ed),(cmp,nr)]:
            e=engine[k]=Engine(cmd);stack.callback(e.close)
            a,t=e.ask(dict(board='---------------------------OX------XO--------------------------- X',depth=5))
            meta['cold_first_ms'][k]=t
        args.out.with_suffix('.meta.json').write_text(json.dumps(meta,indent=2)+'\n')
        for i,x in enumerate(rows):
            n=x['empties']
            ed_request=dict(board=x['board'],depth=13 if mode=='review' else 12,mpv=3,selectivity=0,ms=0,all=int(mode=='review'))
            nr_request=dict(board=x['board'],mode=mode)
            if args.direct:nr_request['depth']=10 if mode=='review'else (11 if n<=17 else 8)
            requests=[('ED12',ed_request),(cmp,nr_request)]
            if i%2:requests.reverse()
            for k,req in requests:
                v,t=engine[k].ask(req)
                if k==cmp:
                    if not args.direct:assert v.get('engine')==name and not v.get('cache_hit'),(x,v)
                    if n>11: assert v['depth']==(10 if mode=='review'else 11 if n<=17 else 8),(x,v)
                    assert not v.get('fallback') and not v.get('fallback_from'),(x,v)
                best=max(x['scores'].values()); actual=x['scores'][v['move']]
                if mode=='review':assert set(v.get('scores',{}))==set(x['scores']),(x,v)
                row=dict(id=x['id'],empties=n,engine=k,reported=v,best=best,chosen=actual,loss=best-actual,error=abs(best-v['score']),wdl_drop=(best>0>=actual or best==0>actual),wall_ms=round(t,3),late=False)
                print(json.dumps(row,separators=(',',':')),file=f,flush=True)
            if i%100==99: print(i+1,'/',len(rows),flush=True)
    result=add_metrics(read(args.out),src)
    show(result,'ED12',[cmp])
    print('Measured wall-time delta',paired_deltas(result,'ED12',cmp,'wall_ms'))
    print('First request (excluded, ms):',meta['cold_first_ms'])
    for n,v in summary(result).items():
        print(n,{s:(v[s]['optimal'],v[s]['loss'],v[s]['mean_ms'])for s in v if s!='all'})
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('home',type=Path,help='MatsuX package directory')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--mode',choices=['quick','review'],default='quick')
    p.add_argument('--positions',type=Path)
    p.add_argument('--native',nargs=4,metavar=('NR_BIN','MODEL_DIR','EDAX_BIN','EVAL_FILE'))
    p.add_argument('--seed',type=int,default=80602)
    p.add_argument('--limit',type=int)
    p.add_argument('--direct',action='store_true',help='skip router; strict same fixed budgets')
    if not __debug__:raise SystemExit('Validation requires asserts; omit -O')
    once(p.parse_args())
if __name__=='__main__':main()
