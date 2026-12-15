# SPDX-License-Identifier: GPL-3.0-or-later
"""Re-check every logged Edax book hit and miss. Does not use Edax or its probe."""
import sys, argparse, json, hashlib, struct, collections
from pathlib import Path
BOOK_DIGEST="322045f3de8ddcd7f84a944bf9b750c6c439ede340f15b78255f8118183897df"
START="-"*27+"OX"+"-"*6+"XO"+"-"*27
SWAP=str.maketrans("XO","OX")
def pos(m):return (ord(m[0])-65)+8*(int(m[1])-1)
def turn(b,m):
    if m=="PS":return b.translate(SWAP)
    i=pos(m)
    if b[i]!="-":raise ValueError("occupied square")
    result=list(b.translate(SWAP))
    result[i]="O"
    changed=0
    for dx in (-1,0,1):
        for dy in (-1,0,1):
            if dx==dy==0:continue
            acc=[]
            x=i%8+dx;y=i//8+dy
            while 0<=x<=7 and 0<=y<=7:
                j=y*8+x
                if b[j]=="X":
                    for t in acc:result[t]="O"
                    changed+=len(acc)
                    break
                if b[j]!="O":break
                acc.append(j)
                x+=dx;y+=dy
    if changed==0:raise ValueError("no discs flipped")
    return "".join(result)
def transform(i,j):
    x,y=i%8,i//8
    if j&1:x=7-x
    if j&2:y=7-y
    if j&4:x,y=y,x
    return y*8+x
SYM=[[transform(i,j)for i in range(64)] for j in range(8)]
def games(paths,threshold):
    chosen={}
    for origin in paths:
        parts=collections.defaultdict(dict)
        for fn in sorted(origin.glob("games*.jsonl")) if origin.is_dir() else [origin]:
            for l in fn.read_text(encoding="utf-8").splitlines(keepends=True):
                if not l.endswith("\n"):continue
                game=json.loads(l);k=game["idx"];color=game["mx"]
                if not game["book"]:raise ValueError("expected book-on logs")
                if color in parts[k]:raise ValueError("duplicate game")
                parts[k][color]=game
        for idx,pair in parts.items():
            if set(pair)!={"B","W"}:continue
            if threshold and any(r.get("fallback") or r["t"]>threshold for g in pair.values() for r in g["game"]):continue
            if idx in chosen:raise ValueError("duplicate pair")
            chosen[idx]=pair
    if not chosen:raise ValueError("no complete pairs")
    return [chosen[idx][c]for idx in sorted(chosen)for c in ("B","W")]
def rows(games):
    for g in games:
        b=START
        for i in range(0,len(g["opening"]),2):b=turn(b,g["opening"][i:i+2])
        for step in g["game"]:
            if step["p"]=="E" and step["via"]!="forced":
                if step["e"]!=b.count("-"):raise ValueError("bad ply")
                yield b,step["m"],step["via"],step["s"],g["idx"],g["mx"]
            elif step["via"]=="epsilon3":raise ValueError("wrong player used book")
            b=turn(b,step["m"])
        if b!=g["final"][:64]:raise ValueError("bad replay")
def check(path,gs):
    queries=list(rows(gs));targets=collections.defaultdict(list);found=set()
    for k,(b,m,via,*_) in enumerate(queries):
        if b.count("-")<20:continue # all entries checked below
        x=[i for i,c in enumerate(b)if c=="X"]
        y=[i for i,c in enumerate(b)if c=="O"]
        for sy in SYM:
            key=(sum(1<<sy[i] for i in x), sum(1<<sy[i] for i in y))
            targets[key].append((k,sy[pos(m)]))
    digest=hashlib.sha256()
    with path.open("rb")as stream:
        hdr=stream.read(42);digest.update(hdr)
        if not hdr.startswith(b'XADEKOOB\x04'):raise ValueError("not v4 Edax")
        n=struct.unpack_from("<I",hdr,38)[0]
        unpack=struct.Struct("<QQ16xh4xBB").unpack_from
        buf=b"";a=0;seen=0;matched_rows=0
        while True:
            chunk=stream.read(1<<20);digest.update(chunk)
            if not chunk:break
            buf=buf[a:]+chunk;a=0
            while len(buf)-a>=42:
                p,o,val,nlinks,level=unpack(buf,a)
                end=a+42+2*nlinks
                if end>len(buf):break
                if (p|o).bit_count()>44:raise ValueError("depth exceeds 40")
                seen+=1
                matches=targets.get((p,o))
                if matches:
                    matched_rows+=1
                    moves={m:s for s,m in struct.iter_unpack("<bB",buf[a+40:end]) if m<64}
                    if not moves or max(moves.values())!=val:raise ValueError("unexpected moves")
                    for k,want in matches:
                        b,m,via,score,idx,color=queries[k]
                        if via!="epsilon3":raise ValueError(("false negative",idx,color,b,m))
                        if want in moves and moves[want]==val==score:found.add(k)
                a=end
        if seen!=n or a!=len(buf) or digest.hexdigest()!=BOOK_DIGEST:raise ValueError("incorrect file or hash")
    hits=[q for q in queries if q[2]=="epsilon3"]
    missed=[q for k,q in enumerate(queries) if q[2]=="epsilon3" and k not in found]
    if missed:raise ValueError(("missing hit or wrong move or score",missed[:2]))
    if not all(q[2] in ("edax","epsilon3") for q in queries):raise ValueError("unknown route")
    subsets={}
    for label,filter_game in [("standard_start",lambda i:i==0),("xot",lambda i:i!=0)]:
        part=[q for q in queries if filter_game(q[4])]
        hit=[q for q in part if q[2]=="epsilon3"]
        if part:
            subsets[label]=dict(games=sum(filter_game(g["idx"]) for g in gs),book_hits=len(hit),confirmed_misses=len(part)-len(hit),
                games_with_hit=len({(q[4],q[5]) for q in hit}),deepest_hit_placement=max((61-q[0].count("-")for q in hit),default=0))
    return dict(book_sha256=BOOK_DIGEST,pairs=len(gs)//2,games=len(gs),rows_scanned=seen,decisions=len(queries),
                confirmed_top_book_moves=len(hits),confirmed_misses=len(queries)-len(hits),unique_matched_book_nodes=matched_rows,
                deepest_hit_placement=max((61-q[0].count("-")for q in hits),default=0),mismatches=0,subsets=subsets)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("book",type=Path);p.add_argument("logs",type=Path,nargs="+")
    p.add_argument("--threshold",type=float,default=0,help="If set, reject a pair if any wall time exceeded this threshold in ms or fallback flagged")
    a=p.parse_args()
    out=check(a.book,games(a.logs,a.threshold))
    if len(a.logs)==1 and a.logs[0].is_file():out["games_sha256"]=hashlib.sha256(a.logs[0].read_bytes()).hexdigest()
    print(json.dumps(out,indent=2))
