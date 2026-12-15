"""Secondary test only: run after (or alongside) verify_match.py."""
# SPDX-License-Identifier: GPL-3.0-or-later
import argparse,json,collections
from pathlib import Path
from results import D,load,stats,bad,validate,digest,read,delta
from arena import Book,pool
def main():
    p=argparse.ArgumentParser()
    p.add_argument('--book',type=Path);p.add_argument('--probe',type=Path);p.add_argument('--xot',type=Path)
    a=p.parse_args()
    if bool(a.book)!=bool(a.probe):p.error('provide both --book and --probe, or neither')
    meta=json.loads((D/'horizon.json').read_text())
    assert sum(meta['distribution'].values())==meta['n']==10784
    assert sum(v for k,v in meta['distribution'].items() if int(k)>=24)==41
    ids=sorted(x['idx']for x in meta['disjoint'])
    assert len(ids)==40 and min(ids)>160
    starts=pool(a.xot)if a.xot else None
    bk=Book(a.probe.resolve(),a.book.resolve(),'book-stress-v1')if a.book else None
    try:
        for key in ('deep','deepoff'):
            base=D/'final'/key
            if key=='deepoff' and not base.exists():continue
            t=json.loads((base/'summary.json').read_text())
            assert digest((base/'games.jsonl').read_bytes())==t['sha256']
            assert digest((base/'rejected.jsonl').read_bytes())==t['rejected_sha256']
            paired=load(base)
            assert sorted(paired)==ids
            for st in meta['disjoint']:
                pair=paired[st['idx']]
                assert not bad(pair)
                x=pair[0]
                assert x['opening']==st['xot'].upper() and x['line']==st['line']
                assert x['book']==(key=='deep')
                assert x['mx_ms']==139 and x['ed_ms']==150 and x['hash']==19 and x['mpv']==10
                validate(pair,starts,bk)
            failed=collections.defaultdict(list)
            for x in read(base/'rejected.jsonl'):failed[x['origin'],x['idx']].append(x)
            assert list(failed.keys())==[tuple(k)for k in t['rejected']]
            for (_,i),pair in failed.items():assert len(pair)==2 and bad(pair)
            s=stats(paired)
            assert t['sample']==s
            if key=='deepoff':assert delta(load(D/'final/deep'),paired)==t['matched']
            print('PASS',key,40,'pairs, W/D/L',s['wdl'],'score',s['rate'],'95%',s['paired95'])
    finally:
        if bk: bk.close()
if __name__=='__main__':
    if not __debug__:raise RuntimeError('Do not disable assertions with -O')
    main()
