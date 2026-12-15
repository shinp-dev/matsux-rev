import json, subprocess, sys
from pathlib import Path
from matsux import TRANS, INV, normalize, COORD, coord, legal
HERE=Path(__file__).resolve().parent
OBF="--XOXXO--OOOXXXXXOOXOOXXOOXOOXOXOOOXOOXXOXOOOXOXOOXXOO--OOOOOO-- X"
KNOWN={"A1":-16,"B1":-18,"H1":0,"A2":-20,"G7":-20,"H7":-16,"G8":-16}
START="---------------------------OX------XO--------------------------- X"
def rot(b,t):return "".join(b[j] for j in INV[t])+b[64:]
assert legal(OBF)==set(KNOWN)
for i in range(8):assert normalize(rot(OBF,i))[0]==normalize(OBF)[0]
requests=[{"id":"first","board":OBF,"mode":"review"}]
for t in range(8):requests.append({"id":t,"board":rot(OBF,t),"mode":"review"})
requests.append({"id":"quick","board":START,"ms":25})
requests.append({"id":"review","board":START,"ms":12,"mode":"review"})
requests.append({"id":"batch","boards":[rot(OBF,i) for i in range(8)]})
requests.append({"id":"invalid","board":"bad"})
def run(*args):
    p=subprocess.run([sys.executable,str(HERE/'matsux.py'),"--config",args[0],*args[1:]], cwd=HERE, input="".join(json.dumps(q)+"\n" for q in requests),
      text=True,encoding="utf-8",capture_output=True,check=True,timeout=35)
    out={z['id']:z for z in map(json.loads,p.stdout.splitlines())}
    assert len(out)==len(requests),(p.stdout,p.stderr)
    assert out['first']['scores']==KNOWN and out['first']['exact']
    for t in range(8):
        assert out[t]['scores']=={coord(k,TRANS[t]):v for k,v in KNOWN.items()},(t,out[t])
        assert out['batch']['answers'][t]['scores']==out[t]['scores']
    assert out['quick']['move'] in legal(START),(out,p.stderr)
    assert set(out['review']['scores'])==legal(START),(out,p.stderr)
    assert 'error' in out['invalid']
    return out
out=run(sys.argv[1])
assert all(out[i]['cache_hit'] for i in range(8))
print(json.dumps({"test":"native CPU+exact symmetry replay","quick":out['quick'],"review":out['review'],"solved":out['first'],"exact_cache_hits":8},ensure_ascii=False))
out=run(sys.argv[1],"--jobs","2","--bench")
assert all(not out[i]['cache_hit'] for i in range(8))
print("parallel CPU dispatch: no request-order or cache-contamination errors")
