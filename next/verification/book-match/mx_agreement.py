# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare moves from no-book MatsuX logs to epsilon3 stored alternatives. No engine is involved."""
import sys, argparse, json, hashlib, struct, collections
from pathlib import Path
from verify_hits import BOOK_DIGEST, START, turn, SYM, pos, games
def decisions(data):
    for g in data:
        b=START
        for i in range(0,len(g["opening"]),2):b=turn(b,g["opening"][i:i+2])
        for s in g["game"]:
            if s["p"]=="M" and s["via"]!="forced" and s["e"]>=20:
                if s["via"]=="epsilon3":raise ValueError("MatsuX used opening book")
                yield dict(idx=g["idx"],color=g["mx"],ply=61-s["e"],move=s["m"],via=s["via"]),b
            b=turn(b,s["m"])
        if b!=g["final"][:64]:raise ValueError("bad game")
def analyze(path,gs):
    requests=list(decisions(gs))
    targets=collections.defaultdict(list)
    for k,(r,b) in enumerate(requests):
        x=[i for i,c in enumerate(b)if c=="X"]
        y=[i for i,c in enumerate(b)if c=="O"]
        for sy in SYM:
            key=(sum(1<<sy[i]for i in x),sum(1<<sy[i]for i in y))
            targets[key].append((k,sy[pos(r["move"])]))
    digest=hashlib.sha256()
    with path.open("rb")as stream:
        hdr=stream.read(42);digest.update(hdr)
        n=struct.unpack_from("<I",hdr,38)[0]
        unpack=struct.Struct("<QQ16xh4xBB").unpack_from
        buf=b"";a=0;seen=0
        while True:
            chunk=stream.read(1<<20);digest.update(chunk)
            if not chunk:break
            buf=buf[a:]+chunk;a=0
            while len(buf)-a>=42:
                p,o,val,nlinks,level=unpack(buf,a)
                end=a+42+2*nlinks
                if end>len(buf):break
                seen+=1
                matches=targets.get((p,o))
                if matches:
                    scores=list(struct.iter_unpack("<bB",buf[a+40:end]))
                    moves={m:s for s,m in scores if m<64}
                    if not moves or max(moves.values())!=val:raise ValueError("unexpected moves")
                    for k,m in matches:
                        r=requests[k][0]
                        if r.setdefault("best",val)!=val:raise ValueError("symmetric value mismatch")
                        r["ties"]=sum(s==val for s in moves.values())
                        if m in moves:
                            if r.setdefault("played",moves[m])!=moves[m]:raise ValueError("symmetric move mismatch")
                            r["leaf"]=m==scores[-1][1]
                a=end
        if seen!=n or a!=len(buf) or digest.hexdigest()!=BOOK_DIGEST:raise ValueError("incorrect book")
    for r,b in requests:
        if "best" not in r: r["route"]="outside"
        elif "played" not in r:r["route"]="candidate_not_listed"
        elif r["played"]==r["best"]:r["route"]="top"
        else:r["route"]="listed_lower"
    return [r for r,_ in requests]
def summarize(data):
    count=collections.Counter(x["route"] for x in data)
    supported=[r for r in data if r["route"]!="outside"]
    return dict(decisions_through_ply_41=len(data),covered=len(supported),matches_top=count["top"],including_leaf=sum(r["route"]=="top" and r["leaf"] for r in supported),tied_top=sum(r["route"]=="top" and r["ties"]>1 for r in supported),
                listed_lower=count["listed_lower"],unlisted_move=count["candidate_not_listed"],outside=count["outside"],games_with_book_node=len(set((r["idx"],r["color"]) for r in supported)),
                listed_deficit_histogram=dict(collections.Counter(r["best"]-r["played"]for r in supported if r["route"]=="listed_lower")))
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("book",type=Path);p.add_argument("logs",type=Path)
    args=p.parse_args()
    rows=analyze(args.book,games([args.logs],0))
    root=[r for r in rows if r["idx"]==0]; xot=[r for r in rows if r["idx"]!=0]
    out=dict(games_sha256=hashlib.sha256(args.logs.read_bytes()).hexdigest(),book_sha256=BOOK_DIGEST,
           normal_B=summarize([r for r in root if r["color"]=="B"]),normal_W=summarize([r for r in root if r["color"]=="W"]),
           xot=summarize(xot),xot_9_12=summarize([r for r in xot if r["ply"]<=12]),xot_13_20=summarize([r for r in xot if 13<=r["ply"]<=20]),
           xot_21_41=summarize([r for r in xot if r["ply"]>20]))
    print(json.dumps(out,indent=2))
