"""Offline Python 3.11+ verifier: py -3 verify_match.py
Checks full moves, terminal counters, color swaps, predeclared retries, score and paired intervals.
Optional: --xot openingslarge.txt --probe ./probe --book depth=40_book.dat
"""
from results import *
from arena import Book
def main():
    q=argparse.ArgumentParser()
    q.add_argument('--xot',type=Path);q.add_argument('--probe',type=Path);q.add_argument('--book',type=Path)
    args=q.parse_args()
    if bool(args.probe)!=bool(args.book):q.error('Provide both --probe and --book, or neither')
    op=pool(args.xot) if args.xot else None
    engine=Book(args.probe.resolve(),args.book.resolve()) if args.probe else None
    if not (D/'final'/'on'/'games.jsonl').exists():raise FileNotFoundError('Missing main data')
    try:
        for key,n in [('on',160),('off',96),('timing',32),('deep',40)]:
            base=D/'final'/key
            if not base.exists():continue
            out=json.loads((base/'summary.json').read_text())
            assert digest((base/'games.jsonl').read_bytes())==out['sha256']
            assert digest((base/'rejected.jsonl').read_bytes())==out['rejected_sha256']
            paired=load(base)
            if key=='deep':
                idxs=sorted(x['idx'] for x in json.loads((D/'horizon.json').read_text())['disjoint'])
                assert len(paired)==n and sorted(paired)==idxs and min(idxs)>160
                if engine:engine.tie='book-stress-v1'
            else:assert sorted(paired)==list(range(0 if key=='on' else 1,n+1))
            for i,pair in paired.items():
                assert not bad(pair)
                assert pair[0]['book']==(key!='off') and pair[0]['ed_ms']==150
                assert pair[0]['mx_ms']==(139 if key in ('timing','deep') else 150)
                assert pair[0]['hash']==19 and pair[0]['mpv']==10
                assert len(pair[0]['opening'])==(16 if i else 0)
                validate(pair,op,engine)
            rejected=collections.defaultdict(list)
            for x in read(base/'rejected.jsonl'):rejected[x['origin'],x['idx']].append(x)
            assert list(rejected.keys())==[tuple(k)for k in out['rejected']]
            for (_,i),pair in rejected.items():
                assert [x['mx'] for x in pair]==['B','W'] and bad(pair)
                assert paired[i][0]['opening']==pair[0]['opening']==pair[1]['opening']
            if key=='on':
                first={i:p for i,p in paired.items() if i}
                first.update({i:p for (src,i),p in rejected.items() if src=='primary' and i})
                assert stats(first)==out['initial_before_recheck']
                assert stats({0:paired[0]})==out['root']
            elif key=='off': assert delta(load(D/'final/on'),paired)==out['matched']
            s=stats({i:p for i,p in paired.items() if i})
            assert s==out['sample']
            print('PASS',key,n,'pairs, W/D/L',s['wdl'],'score',s['rate'],'95%',s['paired95'])
    finally:
        if engine:engine.close()
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Run without -O; assertions required.')
    main()
