#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Cross-check all siblings vs independent Edax vectors, then compare warmed complete requests."""
from pathlib import Path
import argparse, subprocess, json, time, statistics, random, os
here=Path(__file__).resolve().parent
p=argparse.ArgumentParser()
p.add_argument('--cpu',required=True)
p.add_argument('--weights',required=True)
p.add_argument('--exe',default=str(here.parent/'deepgpu.exe'))
p.add_argument('--waves',type=int,default=-1)
p.add_argument('--tail',type=int,default=6)
p.add_argument('--cpu-small',type=int,default=0)
p.add_argument('--chunk',type=int,default=0)
p.add_argument('--rounds',type=int,default=5)
p.add_argument('--empties',default='6,7,8,9,10,11,12')
p.add_argument('--out',type=Path)
p.add_argument('--extra',type=Path)
p.add_argument('--device',default='gpu')
a=p.parse_args()
cmd=[a.exe,'--device',a.device,'--waves',str(a.waves),'--tail',str(a.tail),'--cpu-small',str(a.cpu_small),'--chunk',str(a.chunk),'--profile']
def spawn(cmd):
    return subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,bufsize=1,encoding='ascii',text=True)
cpu=spawn([a.cpu,a.weights])
gpu=spawn(cmd)
def send(worker, q):
    worker.stdin.write(q)
    worker.stdin.flush()
def read(worker):
    line=worker.stdout.readline()
    if not line:raise RuntimeError('Worker closed, code='+str(worker.poll()))
    out=json.loads(line)
    if 'error' in out:raise RuntimeError(out)
    return out
def fmt(q):
    return json.dumps(q,separators=(',',':'))+'\n'
def run(mode,rows):
    boards=[r['board'] for r in rows]
    n=len(rows)
    cpu_req=''.join(b+'\n' for b in boards)
    gpu_req=''.join(fmt({'board':b,'ms':0}) for b in boards)
    batch_req=fmt({'boards':boards,'ms':0})
    if mode=='cpu':
        send(cpu,'RESET\n')
        if cpu.stdout.readline().strip()!='OK':raise RuntimeError('CPU reset failed')
    tick=time.perf_counter_ns()
    if mode=='cpu':
        send(cpu,cpu_req)
        responses=[read(cpu) for _ in boards]
        answers=responses
    elif mode=='serial':
        send(gpu,gpu_req)
        responses=[read(gpu) for _ in boards]
        answers=responses
    else:
        send(gpu,batch_req)
        responses=[read(gpu)]
        answers=responses[0]['answers']
    dt=(time.perf_counter_ns()-tick)/1e6
    if len(answers)!=n:raise ValueError('batch size')
    if mode!='cpu' and any(r['backend']!=a.device for r in responses):raise ValueError('unexpected fallback')
    for ref,r in zip(rows,answers):
        g=ref['scores']
        if (r.get('scores')!=g or not r.get('exact') or r['move'] not in g or
            r.get('score')!=max(g.values()) or g[r['move']]!=r['score']):
            raise ValueError((mode,ref,r))
    launches=sum([r.get('launch_sizes',[]) for r in responses],[])
    return dict(mode=mode,n=n,scores=sum(len(r['scores']) for r in rows),wall_ms=round(dt,4),
        per_board_ms=round(dt/n,4),engine_ms=round(sum(r['ms'] for r in responses),3),
        launch_count=len(launches),lanes=sum(launches),small256=sum(x<=256 for x in launches),
        cpu_lanes=sum(r.get('cpu_lanes',0) for r in responses),
        opencl_wall_ms=round(sum(r.get('opencl_wall_ms',0) for r in responses),3))

def scalar(p,o):
    good={}
    for i in range(64):
        if (p|o) & (1<<i): continue
        x,y=i%8,i//8
        f=0
        for dx,dy in ((1,0),(-1,0),(0,1),(0,-1),(1,-1),(1,1),(-1,-1),(-1,1)):
            u,v=x+dx,y+dy;q=0
            while 0<=u<8 and 0<=v<8 and ((o>>(8*v+u))&1):
                q |= 1<<(8*v+u)
                u+=dx;v+=dy
            if 0<=u<8 and 0<=v<8 and ((p>>(8*v+u))&1):f|=q
        if f:good[i]=f
    return good
def generate(stages,count):
    rng=random.Random(9284419); samples={e:{} for e in stages}
    while any(len(v)<count for v in samples.values()):
        p,o=(1<<28)|(1<<35),(1<<27)|(1<<36)
        while True:
            e=64-(p|o).bit_count()
            if e<min(stages):break
            m=scalar(p,o)
            if not m:
                if not scalar(o,p):break
                p,o=o,p;continue
            if e in samples and len(samples[e])<count:
                b=''.join('X' if p>>i&1 else 'O' if o>>i&1 else '-' for i in range(64))+' X'
                samples[e][b]={}
            i=rng.choice(list(m)); f=m[i];p,o=o^f,p|f|(1<<i)
    return samples
try:
    t=time.perf_counter()
    send(gpu,fmt({'warmup':True}))
    warm=read(gpu)
    print(json.dumps(dict(warmup_ms=round(1000*(time.perf_counter()-t),3),info=warm)),flush=True)
    stages=list(map(int,a.empties.split(',')))
    size=10
    fixture=a.extra or (here/'arc-heldout.jsonl')
    if not fixture.exists():
        pools=generate(stages,(a.rounds+1)*size)
        print('generated',sum(len(v) for v in pools.values()),flush=True)
        with fixture.open('w',encoding='ascii') as out:
            for k,v in pools.items():
                for b in v:
                    send(cpu,b+'\n');r=read(cpu)
                    assert r['exact'] and set(r['scores']).isdisjoint({'PS','--'})
                    out.write(fmt(dict(board=b,scores=r['scores'])))
    vec=[json.loads(line) for line in fixture.read_text('ascii').splitlines()]
    groups={k:[r for r in vec if r['board'].count('-')==k] for k in stages}
    assert all(len(v)>=(a.rounds+1)*size for v in groups.values())
    assert all(len(set(r['board'] for r in v))==len(v) for v in groups.values())
    results=[]; rng=random.Random(8880)
    for k in stages:
        for mode in ['cpu','serial','batch']:run(mode,groups[k][:size])
    for rep in range(a.rounds):
        rng.shuffle(stages)
        for k in stages:
            rows=groups[k][size*(rep+1):size*(rep+2)]
            off=rep%3;modes=['cpu','serial','batch']
            for mode in modes[off:]+modes[:off]:
                results.append(dict(empties=k,rep=rep,**run(mode,rows)))
        if a.out:a.out.write_text(''.join(fmt(x) for x in results),'ascii')
    for k in sorted(stages):
        rows=[r for r in results if r['empties']==k]
        def series(m):return [r['wall_ms'] for r in rows if r['mode']==m]
        c,s,b=map(series,('cpu','serial','batch'))
        print(json.dumps(dict(empties=k,unique=size*a.rounds,scores=sum(r['scores'] for r in rows if r['mode']=='cpu'),
            cpu_ms=round(statistics.median(c),4),serial_ms=round(statistics.median(s),4),batch_ms=round(statistics.median(b),4),
            median_paired_ratio=round(statistics.median(x/y for x,y in zip(c,b)),3),aggregate_ratio=round(sum(c)/sum(b),3),
            beat_cpu=sum(x<y for x,y in zip(b,c)),beat_serial=sum(x<y for x,y in zip(b,s)))),flush=True)
finally:
    for p in (gpu,cpu):
        p.stdin.close()
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:p.kill();p.wait()
