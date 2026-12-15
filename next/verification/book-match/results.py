"""Combine complete opening pairs. First clean pair only; reject a whole round on contamination.
Only Python 3.11+ standard library; no engine, book or internet required for score verification.
"""
import argparse, json, math, random, statistics, collections, itertools
from pathlib import Path
from arena import ROOT,pre,legal,digest,read,terminal,seed,split,pool,Book,D
def load(folder):
    grouped=collections.defaultdict(dict)
    for f in sorted(folder.glob('games*.jsonl')):
        for l in f.read_text().splitlines(keepends=True):
            if not l.endswith('\n'): continue
            x=json.loads(l);p=grouped[x['idx']]
            assert x['mx'] not in p
            p[x['mx']]=x
    return {i:[g['B'],g['W']] for i,g in sorted(grouped.items()) if set(g)=={'B','W'}}
def bad(pair,ms=300):
    return any(y.get('fallback') or y['t']>ms for x in pair for y in x['game'])
def collect(locations,lim=300):
    selected={};rejected=[];source={};seen=set()
    for f in locations:
        for i,pair in load(f).items():
            seen.add(i)
            if i in selected:raise ValueError(('reran a clean pair!',i,f))
            if bad(pair,lim):rejected.append((f.name,i))
            else:selected[i]=pair;source[i]=f.name
    return dict(sorted(selected.items())),sorted(seen-set(selected)),rejected,source
def validate(pair,xot=None,book=None):
    assert [x['mx'] for x in pair]==['B','W']
    for key in ('idx','line','opening','book','mx_ms','ed_ms','mpv','hash'):
        assert pair[0][key]==pair[1][key]
    for x in pair:
        if xot is not None:
            line,opening=xot[x['idx']]
            assert x['line']==line and x['opening']==opening.upper()
        b,black=pre(x['opening'])
        assert x['sequence']==x['opening']+''.join(y['m'] for y in x['game'])
        for y in x['game']:
            choices=legal(b);m=y['m'];via=y['via']
            assert m in choices and '--' not in choices and y['e']==b.count('-')
            assert ((x['mx']=='B')==black)==(y['p']=='M')
            assert (len(choices)==1)==(via=='forced')
            assert y['t']>=0 and 0<=y['bt']<=y['t']
            if via!='forced':
                if y['p']=='E':
                    assert via in ('epsilon3','edax') and (x['book'] or via=='edax')
                    if x['book'] and book is not None:
                        bm,bs,_=book.get(b)
                        assert (bm is not None)==(via=='epsilon3')
                        if bm:assert m==bm and y['s']==bs
                else:
                    assert y['p']=='M' and via==('edax-4.6-fallback' if y['e']<=8 else 'neural-reversi-6.4.0')
                    if y['e']<=8:assert y['x']
                assert -64<=y['s']<=64
            b=choices[m];black=not black
        assert b==x['final'] and black==x['black_turn'] and '--' in legal(b)
        d=terminal(b,black)*(1 if x['mx']=='B' else -1)
        assert x['diff']==d and x['pts']==((d>0)+.5*(d==0))
def mean(a):return round(statistics.fmean(a),6) if a else None
def ci(vals):
    if len(vals)<2:return None
    r=random.Random(1215);n=len(vals)
    dist=sorted(sum(r.choices(vals,k=n))/n for _ in range(15000))
    def quant(p):
        i=p*(len(dist)-1); j=math.floor(i)
        return round(dist[j]+(i-j)*(dist[j+1]-dist[j]),6)
    return [quant(.025),quant(.975)]
def score(gg):return mean([x['pts'] for x in gg])
def diff(gg):return mean([x['diff'] for x in gg])
def wdl(gg):
    wdlm=[sum(x['pts']==p for x in gg) for p in [1,.5,0]]
    return dict(wdl=wdlm,rate=score(gg),disc=diff(gg))
def clock(t):
    if not t:return {'count':0}
    return dict(count=len(t),mean_ms=mean(t),median_ms=round(statistics.median(t),5),p95_ms=sorted(t)[math.ceil(.95*len(t))-1],max_ms=max(t))
def stats(paired,boot=True):
    allgames=[x for p in paired.values() for x in p]
    if not allgames:return {}
    per=[score(p) for p in paired.values()]
    med=[diff(p) for p in paired.values()]
    out=dict(pairs=len(paired),games=len(allgames),**wdl(allgames),pairs_wdl=[sum(v>.5 for v in per),per.count(.5),sum(v<.5 for v in per)])
    if boot:
        out['paired95']=c=ci(per);out['disc95']=ci(med)
        out['parity_within_5pp']=bool(c and c[0]>=.45 and c[1]<=.55)
    sets=set((x['book'],x['mx_ms'],x['ed_ms'],x['mpv'],x['hash']) for x in allgames)
    assert len(sets)==1
    out['book'],out['mx_ms'],out['ed_ms'],out['mpv'],out['hash']=next(iter(sets))
    for c in ('B','W'):out['as_'+c]=wdl([x for x in allgames if x['mx']==c])
    for pl in ('M','E'):
        selected=[y for x in allgames for y in x['game'] if y['p']==pl and y['via'] not in ('epsilon3','forced')]
        out['timing_'+pl]=dict(searched=clock([y['t'] for y in selected]),early_mid_E25up=clock([y['t'] for y in selected if y['e']>=25]),game_mean_ms=mean([sum(y['t'] for y in x['game'] if y['p']==pl) for x in allgames]))
    def bookturns(x):
        return [61-y['e'] for y in x['game'] if y['via']=='epsilon3']
    hits=[bookturns(x) for x in allgames]
    firstmiss=[];reentry=0
    for x,m in zip(allgames,hits):
        missed=next((61-y['e'] for y in x['game'] if y['via']=='edax'),None)
        if missed is not None:
            firstmiss.append(missed)
            if m and max(m)>missed:reentry+=1
    out['book_info']=dict(count=sum(map(len,hits)),games_with_hit=sum(bool(m) for m in hits),max_hits=max(map(len,hits)),
            mean_hits=mean(list(map(len,hits))),last_hit_ply_median=statistics.median([max(m) for m in hits if m]) if any(hits) else None,
            first_search_ply_median=statistics.median(firstmiss) if firstmiss else None,reentry_games=reentry)
    out['passes']=sum(y['m']=='PS' for x in allgames for y in x['game'])
    out['hits_game_wdl']={k:wdl([x for x,m in zip(allgames,hits) if a<=len(m)<=z]) for k,a,z in [('no_hits',0,0),('1_3',1,3),('4up',4,60)]}
    return out
def delta(on,off):
    joint=sorted(set(on)&set(off)-{0})
    assert joint
    for i in joint:
        for a,b in zip(on[i],off[i]):
            assert a['opening']==b['opening'] and a['mx']==b['mx'] and a['book'] and not b['book']
            assert (a['mx_ms'],a['ed_ms'],a['hash'],a['mpv'])==(b['mx_ms'],b['ed_ms'],b['hash'],b['mpv'])
    d=[score(on[i])-score(off[i]) for i in joint]
    diff_disc=[diff(on[i])-diff(off[i]) for i in joint]
    return dict(n=len(joint),mx_score_on_minus_off=mean(d),paired95=ci(d),disc_delta=mean(diff_disc),disc95=ci(diff_disc),
        on=wdl([x for i in joint for x in on[i]]),off=wdl([x for i in joint for x in off[i]]))
def run():
    p=argparse.ArgumentParser()
    p.add_argument('dirs',type=Path,nargs='+')
    p.add_argument('--limit',type=int,default=300);p.add_argument('--end',type=int,default=160)
    p.add_argument('--save',type=Path);p.add_argument('--xot',type=Path);p.add_argument('--probe',type=Path);p.add_argument('--book',type=Path)
    p.add_argument('--off',type=Path,nargs='+');p.add_argument('--short',action='store_true');p.add_argument('--check',action='store_true')
    q=p.parse_args()
    ok,badids,failed,source=collect(q.dirs,q.limit)
    clean={i:p for i,p in ok.items() if 1<=i<=q.end}
    if q.check:
        engine=Book(q.probe,q.book) if q.probe else None
        xot=pool(q.xot) if q.xot else None
        try:
            for p in ok.values(): validate(p,xot,engine)
        finally:
            if engine:engine.close()
    out={'results':stats(clean),'unresolved':badids,'rejected':failed,'missing':sorted(set(range(1,q.end+1))-set(clean)),'root':stats({0:ok[0]}) if 0 in ok else None}
    if q.off:out['matched']=delta(clean,collect(q.off,q.limit)[0])
    if q.short:
        s=out['results']
        print('summary',{k:s.get(k) for k in ('pairs','games','wdl','rate','paired95','disc','book_info')},'retry',badids)
    else:print(json.dumps(out,indent=2))
    if q.save:
        if out['missing']:raise RuntimeError('Cannot publish incomplete sample')
        q.save.mkdir(parents=True,exist_ok=True)
        fn=q.save/'games.jsonl'
        fn.write_text(''.join(json.dumps(dict(x,origin=source[i]),separators=(',',':'))+'\n' for i in sorted(ok) if i<=q.end for x in ok[i]),encoding='utf-8')
        out['sha256']=digest(fn.read_bytes())
        (q.save/'summary.json').write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__':run()
