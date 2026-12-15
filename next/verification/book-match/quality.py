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

