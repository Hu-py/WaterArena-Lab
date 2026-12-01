from __future__ import annotations
import hashlib
import json
import math
from pathlib import Path

DAY=86400

def require(ok,msg):
    if not ok: raise ValueError(msg)
def read(p):return json.loads(Path(p).read_text(encoding="utf-8"))
def dump(p,x):
    Path(p).write_text(json.dumps(x,indent=2,allow_nan=False,sort_keys=True)+"\n",encoding="utf-8")
def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def finite(x):return type(x) in (int,float) and math.isfinite(x)
def close(a,b,tol=1e-5):return abs(a-b)<=tol*max(1,abs(a),abs(b))
