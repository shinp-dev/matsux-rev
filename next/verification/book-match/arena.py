#!/usr/bin/env python3
"""Published MatsuX engine router vs Edax 4.6 +/- ε3. One matched opening per two complete games."""
from pathlib import Path
import subprocess,sys,os,time,json,hashlib,argparse,random
from quality import Engine,legal,digest,read
from contextlib import ExitStack
D=Path(__file__).resolve().parent
ROOT='---------------------------OX------XO--------------------------- X'
XOT=D/'openingslarge.txt'
BOOK=D/'depth=40_book.dat'
BOOKHASH='322045f3de8ddcd7f84a944bf9b750c6c439ede340f15b78255f8118183897df'
XOTHASH='ccbeb0ed7b7ae23de20013a3992b9a6ede77610bbb5cacda82ccbaedaab72530'
MXHASH='3f46df5079af17ed23e5f808373eff7a8c994513031d4cd19d3fc351abc58412'
def checkhash(f,h):
    with f.open('rb') as stream:
        v=hashlib.file_digest(stream,'sha256').hexdigest()
    if v!=h:raise RuntimeError((f,h,v))
def seed(*xs):
    return int.from_bytes(hashlib.sha256('|'.join(map(str,('matsux-e3-match.v1',)+xs)).encode()).digest()[:8],'little') or 1
def split(moves):return [moves[i:i+2].upper() for i in range(0,len(moves),2)]
def pre(moves):
    b=ROOT;black=True
    for m in split(moves):b=legal(b)[m];black=not black
    return b,black
def pool(file):
    checkhash(file,XOTHASH)
    ordered=sorted(enumerate(file.read_text().splitlines(),1),key=lambda z:seed('pool',z[1]))
    return [(0,'')]+ordered
class Book:
    def __init__(self,exe,path,tie='book'):
        self.tie=tie
        checkhash(path,BOOKHASH)
        self.p=subprocess.Popen([str(Path(exe).resolve()),str(Path(path).resolve())],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True,bufsize=1)
        if not self.get(ROOT)[0]: raise RuntimeError('Missing book root')
    def get(self,b):
        s=seed(self.tie,b)
        t=time.perf_counter_ns()
        self.p.stdin.write(f'{b} {s}\n');self.p.stdin.flush()
        m,score=self.p.stdout.readline().split()
        return (m if m!='--' else None,int(score),(time.perf_counter_ns()-t)/1e6)
    def close(self):
        self.p.stdin.close();self.p.wait(timeout=10)
def terminal(b,black):
    diff=(b[:64].count('X')-b[:64].count('O'))*(1 if black else -1)
    return diff+((diff>0)-(diff<0))*b.count('-')
def play(q,idx,line,opening,book,mx,ed,mxblack):
    b,black=pre(opening);game=[];seq=opening.upper()
    while True:
        moves=legal(b);emp=b.count('-')
        if '--' in moves:break
        who='M' if (black==mxblack) else 'E'
        tick=time.perf_counter_ns()
        mark='';bt=0.;dep=None;ex=False;note=None;score=None
        if len(moves)==1:
            mark='forced';m=next(iter(moves))
        else:
            if who=='E' and not q.off:
                m,score,bt=book.get(b)
                if m:mark='epsilon3'
            if not mark:
                if who=='E':
                    req=dict(board=b,ms=q.edms,mpv=q.mpv,selectivity=5 if q.edms else 0,depth=60 if q.edms else 12)
                    r,tt=ed.ask(req)
                    mark='edax'
                else:
                    req=dict(board=b,mode='quick')
                    if q.ms:req['ms']=q.ms
                    r,tt=mx.ask(req)
                    mark=r['engine'];note=r.get('fallback_from')
                    if r.get('cache_hit'):raise RuntimeError('cache used')
                m=r['move'];score=r['score'];dep=r.get('depth');ex=r.get('exact',False)
        wall=(time.perf_counter_ns()-tick)/1e6
        if m not in moves:raise RuntimeError((idx,b,m,moves))
        step=dict(e=emp,p=who,m=m,via=mark,s=score,d=dep,x=ex,t=round(wall,4),bt=round(bt,4))
        if note:step['fallback']=note
        game.append(step);seq+=m;b=moves[m];black=not black
        if len(game)>120:raise RuntimeError('loop')
    diff=terminal(b,black)*(1 if mxblack else -1)
    return dict(idx=idx,line=line,opening=opening.upper(),mx='B' if mxblack else 'W',book=not q.off,
        mx_ms=q.ms,ed_ms=q.edms,mpv=q.mpv,hash=q.hash,diff=diff,pts=1 if diff>0 else 0 if diff<0 else .5,
        final=b,black_turn=black,sequence=seq,game=game)
def main():
    p=argparse.ArgumentParser()
    for k,v in [('ms',150),('edms',150),('mpv',10),('hash',19),('start',0),('end',160),('shard',0),('n',1)]:
        p.add_argument('--'+k,type=int,default=v)
    for k,v in [('mx',D/'matsux.py'),('config',D/'mx.local.json'),('ed',D/'final46'),('eval',D/'official-eval.dat'),('book',BOOK),('xot',XOT),('probe',D/'probe'),('out',D/'primary')]:
        p.add_argument('--'+k,type=Path,default=v)
    p.add_argument('--off',action='store_true')
    p.add_argument('--tie',default='book')
    p.add_argument('--only',default='')
    p.add_argument('--experimental',action='store_true')
    q=p.parse_args();q.out.mkdir(exist_ok=True,parents=True)
    if not q.experimental:checkhash(q.mx,MXHASH)
    mainpool=pool(q.xot);outfile=q.out/f'games{q.shard}.jsonl'
    todo=[i for i in range(q.start,q.end+1) if i%q.n==q.shard]
    if q.only:todo=[i for i in todo if i in set(map(int,q.only.split(',')))]
    seen=set()
    if outfile.exists():
        for x in read(outfile): 
            if (x['book'],x['mx_ms'],x['ed_ms'],x['mpv'],x['hash'])!=(not q.off,q.ms,q.edms,q.mpv,q.hash):raise RuntimeError('metadata mismatch')
            seen.add((x['idx'],x['mx']))
    with ExitStack() as stack:
        mx=Engine([sys.executable,str(q.mx),'--bench','--config',str(q.config)])
        stack.callback(mx.close)
        ed=Engine([str(q.ed.resolve()),str(q.eval), '1', str(q.hash)])
        stack.callback(ed.close)
        book=None if q.off else Book(q.probe,q.book,q.tie)
        if book:stack.callback(book.close)
        for e in (mx,ed):
            r,w=e.ask(dict(board=ROOT,ms=150))
            if r['move'] not in legal(ROOT) or (e is mx and 'neural' not in r.get('engine','')):raise RuntimeError(('invalid warmup',r))
            print('warmup',r['move'],r['score'],round(w,2),flush=True)
        # Also warm up MatsuX's automatic exact solver to avoid spawn cost.
        b=ROOT
        while b.count('-')>8:b=next(iter(legal(b).values()))
        assert mx.ask(dict(board=b,ms=150))[0]['exact']
        f=stack.enter_context(outfile.open('a',encoding='utf-8',newline='\n'))
        for idx in todo:
            line,opening=mainpool[idx]
            first=bool(seed('color',opening)&1)
            for mxblack in (first,not first):
                if (idx,'B' if mxblack else 'W') in seen:continue
                x=play(q,idx,line,opening,book,mx,ed,mxblack)
                print(json.dumps(x,separators=(',',':')),file=f,flush=True)
                print('done',idx,x['mx'],x['diff'],sum(y['via']=='epsilon3' for y in x['game']),round(sum(y['t'] for y in x['game'])),flush=True)
if __name__=='__main__':main()
