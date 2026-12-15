"""Characterize every XOT opening solely by deterministic best-line ε3 coverage, before engine play."""
from arena import *
from verify_hits import turn
from collections import Counter
if __name__=='__main__':
    bk=Book(D/'probe',BOOK);dist=Counter();starts=[]
    for i,(line,moves) in enumerate(pool(XOT)):
        b=ROOT[:64]; seq=split(moves)
        for m in seq:b=turn(b,m)
        while len(seq)<60:
            m,s,t=bk.get(b+' X')
            if not m:break
            b=turn(b,m);seq.append(m)
        if i==0:print('root',len(seq),''.join(seq),flush=True);continue
        dist[len(seq)]+=1
        if len(seq)>=24 and i>160:starts.append(dict(idx=i,line=line,xot=moves,book_last=len(seq)))
    bk.close()
    print('all',sum(dist.values()),sorted(dist.items()),'additional',len(starts))
    (D/'horizon.json').write_text(json.dumps(dict(n=10784,distribution=dist,disjoint=starts),indent=2)+'\n')
