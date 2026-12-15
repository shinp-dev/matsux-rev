"""Paired JSONL benchmark. No external dependencies or book files."""
import argparse,hashlib,itertools,json,math,os,random,statistics,subprocess,time
from pathlib import Path
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from contextlib import ExitStack

def digest(b): return hashlib.sha256(b).hexdigest()
def read(p): return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
def move_str(i): return chr(65+i%8)+str(1+i//8)
def swapped(b): return b.translate(str.maketrans('XO','OX'))
def placed(board):
    """Independent 8-direction slow validator also used for forced-pass/move replay."""
    b=board[:64]; assert len(b)==64 and all(x in 'XO-' for x in b)
    if board.endswith(' O'): b=swapped(b)
    out={}
    for i,c in enumerate(b):
        if c!='-': continue
        flips=[]
        for dx,dy in itertools.product([-1,0,1],repeat=2):
            if not (dx or dy): continue
            x,y=i%8+dx,i//8+dy; ray=[]
            while 0<=x<8 and 0<=y<8 and b[y*8+x]=='O':
                ray.append(y*8+x);x+=dx;y+=dy
            if 0<=x<8 and 0<=y<8 and b[y*8+x]=='X': flips.extend(ray)
        if flips:
            t=list(b);t[i]='X'
            for j in flips:t[j]='X'
            out[move_str(i)]=swapped(''.join(t))+' X'
    return out
def legal(b):
    l=placed(b)
    if l:return l
    opp=swapped(b[:64])+' X'
    return {'PS':opp} if placed(opp) else {'--':None}
def valid(x):
    b=x['board']
    if len(b)!=66 or not b.endswith(' X') or b.count('-')!=x['empties']: raise ValueError(x)
    if set(legal(b))!=set(x['scores']):raise ValueError(('incomplete labels',x,legal(b).keys()))
    if any(not (-64<=n<=64) or n%2 for n in x['scores'].values()): raise ValueError(('not exact even scores',x))

class Engine:
    def __init__(self,cmd):
        self.p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1,encoding='utf-8')
        self.pool=ThreadPoolExecutor(max_workers=1)
    def close(self):
        if self.p.poll() is None:
            self.p.stdin.close()
            try:self.p.wait(timeout=3)
            except subprocess.TimeoutExpired:self.p.kill();self.p.wait()
        self.pool.shutdown(wait=False,cancel_futures=True)
    def ask(self,request,timeout=90):
        line=json.dumps(request,separators=(',',':'))+'\n'
        t=time.perf_counter_ns()
        self.p.stdin.write(line); self.p.stdin.flush()
        try:out=self.pool.submit(self.p.stdout.readline).result(timeout=timeout)
        except TimeoutError:
            self.p.kill();self.p.wait()
            raise RuntimeError(f'Engine timeout: {request}')
        ms=(time.perf_counter_ns()-t)/1e6
        if not out:raise RuntimeError(f'Engine exited on {request}')
        a=json.loads(out)
        if 'error'in a:raise ValueError((a,request))
        a['move']=str(a['move']).upper()
        if a['move'] in ('PA','PASS'):a['move']='PS'
        if not (-64<=float(a['score'])<=64):raise ValueError(('invalid score',a,request))
        return a,ms

def run(positions,commands,ms,out,seed=67356,depth=None,repeats=1,parameters=None):
    rows=read(positions);names=sorted(commands)
    for x in rows:valid(x)
    if len({x['id'] for x in rows})!=len(rows):raise ValueError('duplicate ids')
    rng=random.Random(seed); rng.shuffle(rows)
    manifest={'dataset':positions.name,'sha256':digest(positions.read_bytes()),'engines':commands,'budget_ms':ms,'depth':depth,'seed':seed,'repeats':repeats,'parameters':parameters}
    if out.exists(): raise FileExistsError(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.with_suffix('.meta.json').write_text(json.dumps(manifest,indent=2)+'\n')
    with ExitStack() as stack, out.open('x',encoding='utf-8',newline='\n') as f:
        engines={}
        # Warm-up is fixed, separate, never scored. Use two different boards through actual interface.
        warm='---------------------------OX------XO--------------------------- X'
        for k in names:
            e=engines[k]=Engine(commands[k]);stack.callback(e.close)
            for b in (warm,placed(warm)['D3']):
                a,t=e.ask(dict(id='warmup',board=b,ms=ms or 150))
                if a['move'] not in legal(b):raise RuntimeError(('invalid warmup',k,a))
        for rep in range(repeats):
            for j,x in enumerate(rows):
                order=names.copy()
                # Rotate the order of A/B once per case; reverse for the next repetition.
                i=(j+rep)%len(names); order=order[i:]+order[:i]
                for k in order:
                    rq={'board':x['board'],'ms':ms,'id':x['id']}
                    if depth is not None:rq['depth']=depth
                    if parameters:rq.update(parameters.get(k,{}))
                    a,t=engines[k].ask(rq,timeout=max(5,ms/1000*4) if ms else 300)
                    if a['move'] not in x['scores']:raise RuntimeError(('illegal',k,x,a))
                    best=max(x['scores'].values()); actual=x['scores'][a['move']]
                    if a.get('exact') is True and (best!=a['score'] or actual!=best): raise RuntimeError(('false exact',k,x,a))
                    row=dict(id=x['id'],empties=x['empties'],rep=rep,engine=k,reported=a,
                             best=best,chosen=actual,loss=best-actual,error=abs(best-a['score']),
                             wdl_drop=(best>0>=actual or best==0>actual),wall_ms=round(t,3),
                             late=bool(ms and t>ms))
                    print(json.dumps(row,separators=(',',':')),file=f,flush=True)
                if (j+1)%50==0:print(f'{out.name}: {j+1}/{len(rows)} complete, repeat {rep+1}',flush=True)
    return read(out)

def avg(L):return round(statistics.fmean(L),4)
def pct(L,p=.95):return round(sorted(L)[math.ceil(p*len(L))-1],4)
def summary(rows):
    ans={}
    for n in sorted({r['engine'] for r in rows}):
        ans[n]={}
        for k in [None]+sorted({r['empties'] for r in rows}):
            a=[r for r in rows if r['engine']==n and (k is None or r['empties']==k)]
            if not a:continue
            d=[r['reported']['depth'] for r in a if 'depth' in r['reported']]
            ans[n][str(k or 'all')]=dict(n=len(a),optimal=sum(r['loss']==0 for r in a),loss=avg([r['loss'] for r in a]),mae=avg([r['error'] for r in a]),wdl_drop=sum(r['wdl_drop'] for r in a),blunder6=sum(r['loss']>=6 for r in a),mean_ms=avg([r['wall_ms'] for r in a]),p95_ms=pct([r['wall_ms'] for r in a]),overruns=sum(r['late'] for r in a),mean_depth=avg(d) if d else None)
    return ans

def compare(rows,base,candidate,N=10000):
    """Paired percentile bootstrap resamples positions within empty-count strata. Positive favors candidate."""
    groups=defaultdict(lambda:defaultdict(list))
    for r in rows:
        if r['engine'] in (base,candidate):groups[r['empties'],r['id']][r['engine']].append(r)
    deltas=defaultdict(list)
    for (k,ident),g in sorted(groups.items()):
        if len(g[base])!=len(g[candidate]):raise ValueError(('mismatch',ident))
        deltas[k].append(statistics.fmean(x['loss'] for x in g[base])-statistics.fmean(x['loss'] for x in g[candidate]))
    out={}
    for k in [None]+sorted(deltas):
        groups=list(deltas.values()) if k is None else [deltas[k]]
        d=sum(groups,[])
        rng=random.Random(67696)
        boots=sorted(sum(sum(rng.choices(g,k=len(g))) for g in groups)/len(d) for _ in range(N))
        out[str(k or 'all')]=dict(n=len(d),loss_reduction=avg(d),paired_ci95=[round(boots[int(N*.025)],4),round(boots[int(N*.975)],4)],better=sum(x>0 for x in d),worse=sum(x<0 for x in d))
    return out

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--positions',type=Path)
    ap.add_argument('--engines',type=Path)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--ms',type=int,default=150)
    ap.add_argument('--depth',type=int)
    ap.add_argument('--seed',type=int,default=67356)
    ap.add_argument('--repeats',type=int,default=1)
    ap.add_argument('--compare',nargs=2)
    ap.add_argument('--summarize',action='store_true')
    a=ap.parse_args()
    if a.summarize: rows=read(a.out)
    else:
        if not a.engines or not a.positions:ap.error('--engines and --positions required without --summarize')
        if a.ms==0 and not a.depth:ap.error('--depth required for unlimited search')
        config=json.loads(a.engines.read_text())
        rows=run(a.positions,config['commands'],a.ms,a.out,a.seed,a.depth,a.repeats,config.get('parameters'))
    s={'engines':summary(rows)}
    if a.compare:s['paired']=compare(rows,*a.compare)
    print(json.dumps(s,indent=2))
if __name__=='__main__':main()
