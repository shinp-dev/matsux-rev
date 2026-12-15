"""Book-free best-move analyzer; JSONL/OBF in, JSONL out."""
from pathlib import Path
import argparse, json, re, subprocess, sys, time

ROOT = Path(__file__).resolve().parent
BOARD = re.compile(r"[XO-]{64} [XO]")
MOVE = re.compile(r"(?:[A-H][1-8]|PS|--)")

class Engine:
    def __init__(self, cmd):
        self.p = subprocess.Popen(
            [str(x) for x in cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            encoding="utf-8", text=True, bufsize=1,
        )

    def ask(self, obj):
        self.p.stdin.write(json.dumps(obj, separators=(",",":"))+"\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError("engine did not return a result")
        return json.loads(line)

    def close(self):
        self.p.stdin.close()
        try:
            self.p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait()

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("best", "all-moves"), default="best")
    parser.add_argument("--gpu", action="store_true",
                        help="use Intel Arc/OpenCL in all-moves mode at <=8 empties")
    parser.add_argument("--baseline", action="store_true",
                        help="use former depth 7 search profile (exact still <=8 empties)")
    args = parser.parse_args()
    if args.gpu and args.mode != "all-moves":
        parser.error("--gpu is for --mode all-moves")
    cpu = Engine([ROOT/'edax46-bench.exe', ROOT/'official-eval.dat', '1',
                  '19' if args.baseline else '16'])
    gpu = None
    try:
        if args.gpu:
            try:
                gpu=Engine([ROOT/'deepgpu.exe','--device','gpu'])
                probe=gpu.ask({"warmup":True})
                if probe.get("backend")!="gpu":
                    raise RuntimeError("no OpenCL GPU")
            except (OSError, ValueError, RuntimeError):
                if gpu: gpu.close()
                gpu=None
                print("GPU unavailable; using Edax CPU",file=sys.stderr)
        for raw in sys.stdin:
            raw=raw.strip()
            if not raw:
                continue
            inp={}
            t=time.perf_counter()
            try:
                inp=json.loads(raw) if raw.startswith('{') else {'board':raw}
                b=inp.get("board","") if isinstance(inp,dict) else ""
                if not isinstance(inp,dict) or not isinstance(b,str) or not BOARD.fullmatch(b) or any(b[i]=="-" for i in (27,28,35,36)):
                    raise ValueError("board needs 64 X/O/- characters + space + X or O")
                e=b.count('-')
                all_moves=args.mode=="all-moves"
                r=None
                if gpu and all_moves and 0<e<=8:
                    try:
                        g=gpu.ask({"board":b,"ms":0})
                        scores=g.get("scores")
                        if (g.get("backend")=="gpu" and g.get("exact") is True and
                                isinstance(scores,dict) and bool(scores) and
                                MOVE.fullmatch(g.get("move","")) and scores.get(g["move"])==g.get("score") and
                                all(type(x) is int and x%2==0 and -64<=x<=64 for x in scores.values()) and
                                scores[g["move"]]==max(scores.values())):
                            r=g
                    except (OSError, ValueError, RuntimeError):
                        gpu.close()
                        gpu=None
                if r is None:
                    if e<=8:
                        query=dict(board=b,ms=0,depth=max(1,e),selectivity=5,all=int(all_moves))
                    elif args.baseline:
                        query=dict(board=b,ms=0,depth=8 if all_moves else 7,selectivity=5,mpv=10,all=int(all_moves))
                    elif all_moves:
                        query=dict(board=b,ms=0,depth=13,selectivity=0,mpv=3,all=1)
                    else:
                        query=dict(board=b,ms=150,depth=12,selectivity=0,mpv=3,all=0)
                    r=cpu.ask(query)
                    r.setdefault("backend","edax46-cpu")
                r["wall_ms"]=round((time.perf_counter()-t)*1000,3)
                if "id" in inp: r["id"]=inp["id"]
                print(json.dumps(r,separators=(",",":")),flush=True)
            except (ValueError, RuntimeError, OSError) as err:
                r={"error":str(err)}
                if isinstance(inp,dict) and "id" in inp: r["id"]=inp["id"]
                print(json.dumps(r,separators=(",",":")),flush=True)
    finally:
        cpu.close()
        if gpu: gpu.close()

if __name__ == "__main__":
    main()

