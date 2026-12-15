#!/usr/bin/env python3
"""Download the official Neural Reversi weights and verify their pinned bytes."""
import argparse
import hashlib
from pathlib import Path
import os
import tempfile
import urllib.request

BASE="https://github.com/natsutteatsuiyone/neural-reversi-weights/releases/download/v7.0.0-wasm/"
FILES={
    "eval-e6bbc4f6.zst": (173837083,"bfc7e581500bc20d6fbe77d0155f988e6c010d407470bb1cfca4ceb3ffe95c41"),
    "eval_sm-e6bbc4f6.zst": (84130534,"af43393d3c0b92132a3f422e7c40f75089fa8aa96725c108dc3e50fcc9dd5041"),
}

def verify(path,size,want):
    if path.stat().st_size!=size:
        return False
    h=hashlib.sha256()
    with path.open("rb") as f:
        while b:=f.read(1024*1024):h.update(b)
    return h.hexdigest()==want

def install(root,name,size,want):
    dst=root/name
    if dst.exists():
        if not verify(dst,size,want):
            raise ValueError(f"{name}: existing file failed SHA-256 verification; not overwritten")
        print(f"OK {name} (already present)",flush=True)
        return
    fd,temp=tempfile.mkstemp(prefix=name+".",suffix=".partial",dir=root)
    tmp=Path(temp)
    try:
        h=hashlib.sha256()
        n=0
        mark=0
        req=urllib.request.Request(BASE+name,headers={"User-Agent":"MatsuX-Next/preview"})
        with os.fdopen(fd,"wb") as out:
            with urllib.request.urlopen(req,timeout=50) as source:
                if not source.geturl().startswith("https://"):
                    raise ValueError("refusing an insecure download")
                while b:=source.read(1024*1024):
                    n+=len(b)
                    if n>size:
                        raise ValueError(f"{name}: download exceeds expected size")
                    h.update(b);out.write(b)
                    if n//(25*1024**2)>mark:
                        mark=n//(25*1024**2)
                        print(f"{name}: {100*n/size:.0f}%",flush=True)
        if n!=size or h.hexdigest()!=want:
            raise ValueError(f"{name}: size or SHA-256 mismatch")
        # os.link avoids replacing an independently installed file.
        try:os.link(tmp,dst)
        except FileExistsError:
            if not verify(dst,size,want):raise
        print(f"OK {name}",flush=True)
    finally:
        tmp.unlink(missing_ok=True)
def main():
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--directory",type=Path,default=Path(__file__).resolve().parent/"models")
    opts=a.parse_args()
    opts.directory.mkdir(parents=True,exist_ok=True)
    for name,(size,want) in FILES.items():
        install(opts.directory,name,size,want)
if __name__=="__main__":
    main()
