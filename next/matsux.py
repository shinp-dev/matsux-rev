#!/usr/bin/env python3
"""MatsuX Next analysis router. Uses no opening book."""
from __future__ import annotations
import argparse
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
from math import isfinite
import json
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
from time import perf_counter

BOARD = re.compile(r"[XO-]{64} [XO]")
DIRECTIONS = tuple((x, y) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y)
OTHER = str.maketrans("XO", "OX")
COORD = tuple(f"{chr(65 + i % 8)}{i // 8 + 1}" for i in range(64))
INDEX = {c:i for i,c in enumerate(COORD)}
PASS = "PS"
END = "--"


def transform(i, orientation):
    x, y = i % 8, i // 8
    if orientation >= 4:
        x = 7-x
    for _ in range(orientation % 4):
        x, y = 7-y, x
    return x+8*y


TRANS = tuple(tuple(transform(i,n) for i in range(64)) for n in range(8))
INV = tuple(tuple(t.index(i) for i in range(64)) for t in TRANS)


def normalize(board):
    a = board[:64] if board[-1]=="X" else board[:64].translate(OTHER)
    out, n = min(("".join(a[j] for j in inv), n) for n, inv in enumerate(INV))
    return out+" X", n


def coord(move, perm):
    return COORD[perm[INDEX[move]]] if move in INDEX else move


def legal(board, side="X"):
    other = "O" if side=="X" else "X"
    moves = set()
    for i, cell in enumerate(board[:64]):
        if cell!="-":
            continue
        for dx, dy in DIRECTIONS:
            x, y = i%8+dx, i//8+dy
            count = 0
            while 0<=x<8 and 0<=y<8 and board[y*8+x]==other:
                x += dx
                y += dy
                count += 1
            if count and 0<=x<8 and 0<=y<8 and board[y*8+x]==side:
                moves.add(COORD[i])
                break
    return moves


def terminal(board):
    p, o = board[:64].count("X"), board[:64].count("O")
    return p-o + (64-p-o) * ((p>o)-(p<o))


def load_board(board):
    if (not isinstance(board,str) or not BOARD.fullmatch(board) or
            any(board[i]=="-" for i in (27,28,35,36))):
        raise ValueError("board must be 64 X/O/- characters followed by space and X or O")
    return board


def exact_scores(r, moves):
    if not isinstance(r,dict) or r.get("exact") is not True:
        return False
    scores=r.get("scores")
    return (isinstance(scores,dict) and set(scores)==moves and r.get("move") in moves
            and all(type(v) in (int,float) and -64<=v<=64 and v%2==0 for v in scores.values())
            and r.get("score")==scores[r["move"]]==max(scores.values()))


class Engine:
    def __init__(self, command, name, dialect, startup_timeout=14, required_files=(), quick_depth=None, review_depth=None):
        if (not isinstance(command,list) or not command or not all(isinstance(x,str) and x for x in command)
                or dialect not in {"edax","native","gpu"}):
            raise ValueError("invalid engine configuration")
        self.command,self.name,self.dialect = command,name,dialect
        self.startup_timeout=max(1,min(60,float(startup_timeout)))
        self.required_files=tuple(Path(x) for x in required_files)
        self.quick_depth=quick_depth
        self.review_depth=review_depth
        self.process = None
        self.replies = None

    def open(self):
        if any(not p.is_file() for p in self.required_files):
            raise RuntimeError(f"{self.name}: required model files not ready")
        self.process = p = subprocess.Popen(self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding="utf8",text=True,bufsize=1)
        self.replies = q = queue.Queue(maxsize=4)
        def reader():
            try:
                for line in p.stdout:
                    q.put_nowait(json.loads(line))
                q.put_nowait(None)
            except (ValueError, OSError, queue.Full):
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass
        threading.Thread(target=reader,daemon=True).start()
        if self.dialect=="gpu":
            r = self.ask({"warmup":True},self.startup_timeout)
            if r.get("backend")!="gpu":
                self.close()
                raise RuntimeError("physical OpenCL GPU not confirmed")

    def ask(self, q, wait):
        if not self.process:
            self.open()
        p = self.process
        try:
            p.stdin.write(json.dumps(q,separators=(",",":"))+"\n")
            p.stdin.flush()
            r = self.replies.get(timeout=wait)
            if not isinstance(r,dict):
                self.close()
                raise RuntimeError(f"{self.name} failed")
            return r
        except (OSError, ValueError, queue.Empty) as ex:
            self.close()
            raise RuntimeError(f"{self.name}: request timed out or failed") from ex

    def close(self):
        if (p:=self.process):
            self.process=None
            if p.poll() is None:
                p.kill()
            p.wait(timeout=3)
            p.stdin.close()
            p.stdout.close()

    def query(self, board, mode, ms, depth, exact, cold=False):
        a = dict(board=board,ms=ms)
        if self.dialect=="edax":
            if exact or mode=="review":
                a.update(ms=0,all=1,depth=60 if exact else (depth or 13),
                         selectivity=5 if exact else 0,mpv=3)
            else:
                a.update(ms=ms if ms>=110 else 0, depth=depth or (12 if ms<110 else 60),
                         selectivity=0 if ms<110 else 5,mpv=3)
        elif self.dialect=="gpu":
            a["ms"]=0
        else:
            a.update(mode=mode,exact=exact,cold=cold)
            if depth: a["depth"]=depth
        if not self.process:
            self.open()
            timeout = self.startup_timeout+ms/1000
        else:
            timeout = max(2,ms/1000+.15) if mode=="review" or exact else ms/1000+.080
        r = self.ask(a,timeout)
        if "error" in r:
            raise RuntimeError(f"{self.name}: {r['error']}")
        if self.dialect=="gpu" and r.get("backend")!="gpu":
            raise RuntimeError("GPU did not return a GPU result")
        if mode=="quick" and self.dialect=="edax" and ms<110:
            r["budget_kind"]="fixed-depth (stock Edax cannot target <110ms)"
        return r


class ExactCache:
    def __init__(self, limit):
        self.limit=limit
        self.data=OrderedDict()
        self.lock=threading.Lock()

    def get(self,k):
        with self.lock:
            r=self.data.get(k)
            if r is not None:
                self.data.move_to_end(k)
                return dict(r)
        return None

    def put(self,k,r):
        if not self.limit:
            return
        with self.lock:
            self.data[k]=dict(r)
            self.data.move_to_end(k)
            if len(self.data)>self.limit:
                self.data.popitem(last=False)


class Router:
    def __init__(self, config, cache, bench):
        self.cache=cache
        self.bench=bench
        self.cpu=[Engine(x["command"],x["name"],x["dialect"],x.get("startup_timeout",14),x.get("required_files",()),x.get("quick_depth"),x.get("review_depth")) for x in config["cpu"]]
        self.routes={k:config.get(k) for k in ("quick_order","review_order","exact_order","near_end_order")}
        names={e.name for e in self.cpu}
        if any(order is not None and (not order or set(order)-names) for order in self.routes.values()):
            raise ValueError("invalid CPU engine routing list")
        g=config.get("gpu")
        self.gpu=Engine(g["command"],g["name"],"gpu",g.get("startup_timeout",14)) if g else None
        self.gpu_batch=bool(g and g.get("batch"))
        self.gpu_max=config.get("gpu_max",8)
        self.exact_max=config.get("exact_max",8)
        self.single_gpu=bool(config.get("single_gpu",False))
        self.exact_limit=config.get("exact_limit",16)
        self.near_end_max=config.get("near_end_max",16)
        if not self.cpu or not 0<=self.exact_max<=self.exact_limit<=16 or not 0<=self.gpu_max<=min(14,self.exact_limit):
            raise ValueError("invalid engine or exact threshold")
        self.gpu_bad=False

    def close(self):
        for e in self.cpu + ([self.gpu] if self.gpu else []):
            e.close()

    def query(self, q):
        if not isinstance(q,dict):
            raise ValueError("request must be an object")
        if "boards" in q:
            return self.batch(q)
        requested=load_board(q.get("board"))
        mode=q.get("mode","quick")
        ms=q.get("ms",30 if mode=="quick" else 150)
        depth=q.get("depth")
        if mode not in {"quick","review"} or type(ms) is not int or not 1 <= ms <= 30_000:
            raise ValueError("mode=quick|review, ms must be 1..30000")
        if depth is not None and (type(depth) is not int or not 1<=depth<=60):
            raise ValueError("depth must be 1..60")
        n_empty=requested[:64].count("-")
        explicit=q.get("exact",False)
        if type(explicit) is not bool or (explicit and n_empty>self.exact_limit):
            raise ValueError(f"explicit exact is limited to {self.exact_limit} empties")
        exact=explicit or (n_empty<=self.exact_max and (depth is None or depth>=n_empty))
        if exact:
            b,n=normalize(requested)
        else:
            # Keep orientation for heuristic evaluation. Some models round
            # asymmetric patterns differently. Share proven results only.
            b=(requested[:64] if requested[-1]=="X" else requested[:64].translate(OTHER))+" X"
            n=0
        m=legal(b)
        if not m:
            m={PASS if legal(b,side="O") else END}
        t=perf_counter()
        cache_hit=False
        cache_key=(b,mode)
        r=None if self.bench or not exact else self.cache.get(cache_key)
        if r is not None:
            cache_hit=True
        elif m=={END}:
            r=dict(move=END,score=terminal(b),scores={END:terminal(b)},exact=True,engine="terminal",backend="cpu")
        else:
            order=self.routes["exact_order" if exact else mode+"_order"]
            if not exact and n_empty<=self.near_end_max and self.routes["near_end_order"]:
                order=self.routes["near_end_order"]
            first=sorted(self.cpu,key=lambda e:order.index(e.name) if e.name in order else len(order)) if order else self.cpu
            candidates=([] if (not self.gpu or self.gpu_bad or not self.single_gpu or not exact or mode!="review" or
                            n_empty>self.gpu_max) else [self.gpu])+first
            notes=[]
            for engine in candidates:
                try:
                    fixed=None
                    if "ms" not in q and not exact:
                        fixed=engine.quick_depth if mode=="quick" else engine.review_depth
                        if isinstance(fixed,list):
                            fixed=next((pair[1] for pair in fixed if n_empty<=pair[0]),None)
                    r=engine.query(b,mode,ms,depth or fixed,exact,self.bench)
                    score=r.get("score")
                    if r.get("move") not in m or type(score) not in (int,float) or not isfinite(score) or abs(score)>64:
                        raise RuntimeError(f"{engine.name}: invalid move or value")
                    scores=r.get("scores")
                    if (mode=="review" or exact) and (not isinstance(scores,dict) or set(scores)!=m or
                        any(type(s) not in (int,float) or abs(s)>64 or not isfinite(s) for s in scores.values()) or
                        score!=scores.get(r["move"]) or max(scores.values())!=score):
                        raise RuntimeError(f"{engine.name}: incomplete or inconsistent candidate scores")
                    if exact and not exact_scores(r,m):
                        raise RuntimeError(f"{engine.name}: missing exact proof")
                    r["engine"]=engine.name
                    if notes:
                        r["fallback_from"]=notes
                    if exact and r.get("exact") is True and not self.bench:
                        self.cache.put(cache_key,r)
                    break
                except (OSError,RuntimeError) as ex:
                    r=None; notes.append(str(ex))
                    if engine.dialect=="gpu":
                        engine.close()
                        self.gpu_bad=True
            if r is None:
                raise RuntimeError("; ".join(notes))
        r=dict(r)
        if isinstance(r.get("scores"),dict):
            r["scores"]={coord(k,INV[n]):v for k,v in r["scores"].items()}
        if isinstance(r.get("pv"),list):
            r["pv"]=[coord(k,INV[n]) if isinstance(k,str) else k for k in r["pv"]]
        r["move"]=coord(r["move"],INV[n])
        r["cache_hit"]=cache_hit
        if cache_hit:
            r.pop("fallback_from",None)
        r["wall_ms"]=round((perf_counter()-t)*1000,4)
        if "id" in q:
            r["id"]=q["id"]
        return r

    def batch(self,q):
        boards=q["boards"]
        if not isinstance(boards,list) or not 1<=len(boards)<=256:
            raise ValueError("boards must be a list of 1..256 positions")
        boards=[load_board(b) for b in boards]
        opts={k:q[k] for k in ("mode","ms","depth","exact") if k in q}
        opts.setdefault("mode","review")
        if opts["mode"] not in {"quick","review"} or ("ms" in opts and
            (type(opts["ms"]) is not int or not 1<=opts["ms"]<=30000)):
            raise ValueError("mode=quick|review, ms must be 1..30000")
        t=perf_counter()
        candidates={}
        if self.gpu and not self.gpu_bad and self.gpu_batch and opts["mode"]=="review" and "depth" not in opts:
            for b in boards:
                if b.count("-")>self.gpu_max:
                    continue
                canon,_=normalize(b)
                key=(canon,"review")
                if canon not in candidates and (self.bench or self.cache.get(key) is None):
                    allowed=legal(canon)
                    if not allowed:
                        allowed={PASS} if legal(canon,"O") else {END}
                    if allowed!={END}:
                        candidates[canon]=allowed
        direct={}
        meta={}
        if len(candidates)>=2:
            try:
                if not self.gpu.process:
                    self.gpu.open()
                result=self.gpu.ask({"boards":list(candidates),"ms":0},12)
                answers=result.get("answers")
                if (result.get("backend")!="gpu" or not isinstance(answers,list)
                        or len(answers)!=len(candidates)):
                    raise RuntimeError("GPU batch returned an incomplete result")
                for (b,m),r in zip(candidates.items(),answers):
                    if not exact_scores(r,m):
                        raise RuntimeError("GPU batch returned an invalid exact result")
                    direct[b]=dict(r,engine=self.gpu.name,backend="gpu")
                meta={k:result[k] for k in ("dispatches","lanes","ms") if k in result}
                meta["unique_positions"]=len(direct)
                if not self.bench:
                    for b,r in direct.items():self.cache.put((b,"review"),r)
            except (OSError,RuntimeError):
                direct.clear()
                self.gpu_bad=True
                self.gpu.close()
        out=[]
        for b in boards:
            canon,i=normalize(b)
            if canon in direct:
                r=dict(direct[canon])
                r["move"]=coord(r["move"],INV[i])
                r["scores"]={coord(k,INV[i]):v for k,v in r["scores"].items()}
                if isinstance(r.get("pv"),list):
                    r["pv"]=[coord(k,INV[i]) if isinstance(k,str) else k for k in r["pv"]]
                r["batch"]=True
            else:
                p=dict(opts,board=b)
                if (self.gpu_batch and opts["mode"]=="review" and "depth" not in opts
                        and b.count("-")<=self.gpu_max):
                    p["exact"]=True
                try:r=self.query(p)
                except (OSError,RuntimeError,ValueError) as e:r={"error":str(e)}
            out.append(r)
        r=dict(answers=out,count=len(out),wall_ms=round((perf_counter()-t)*1000,4))
        if meta:r["gpu_batch"]=meta
        if "id" in q:r["id"]=q["id"]
        return r


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--config",type=Path,required=True)
    p.add_argument("--jobs",type=int,choices=range(1,9),default=1)
    p.add_argument("--bench",action="store_true",help="disable replay cache")
    args=p.parse_args()
    config=json.loads(args.config.read_text(encoding="utf-8"))
    if args.jobs>1 and config.get("gpu"):
        # Do not multiply independent Arc contexts; a native batch path will
        # use a single GPU queue. The existing exact engine is one-board.
        p.error("GPU with --jobs > 1 is not supported")
    cache=ExactCache(2048)
    with ExitStack() as clean:
        local=threading.local()
        lock=threading.Lock()
        def act(raw):
            q=None
            try:
                q=json.loads(raw) if raw.startswith("{") else {"board":raw}
                if not hasattr(local,"router"):
                    local.router=Router(config,cache,args.bench)
                    with lock:
                        clean.callback(local.router.close)
                return local.router.query(q)
            except (ValueError,RuntimeError,OSError) as e:
                r={"error":str(e)}
                if isinstance(q,dict) and "id" in q:
                    r["id"]=q["id"]
                return r
        def emit(x):
            print(json.dumps(x,ensure_ascii=False,separators=(",",":")),flush=True)
        if args.jobs==1:
            for line in sys.stdin:
                if line.strip(): emit(act(line.strip()))
        else:
            with ThreadPoolExecutor(max_workers=args.jobs) as pool:
                todo=queue.Queue()
                for line in sys.stdin:
                    if not line.strip():continue
                    todo.put(pool.submit(act,line.strip()))
                    if todo.qsize()>=args.jobs*2:
                        emit(todo.get().result())
                while not todo.empty():
                    emit(todo.get().result())

if __name__=="__main__":
    main()
