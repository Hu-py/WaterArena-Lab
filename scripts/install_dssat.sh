#!/usr/bin/env bash
set -euo pipefail
sudo apt-get update -qq
sudo apt-get install -y -qq libgfortran5
mkdir -p /tmp/dssat-wheel
python -m pip download --no-deps --only-binary=:all: DSSATTools==2.1.6 -d /tmp/dssat-wheel
python - <<'PY'
import hashlib
from pathlib import Path
p,=Path('/tmp/dssat-wheel').glob('*.whl')
assert hashlib.sha256(p.read_bytes()).hexdigest()=='78d87b35ec2d395f7e369903152a5144acdc73a576013f79a60f6a28bf2a5563'
PY
python -m pip install numpy==1.26.4 pandas==2.2.3 /tmp/dssat-wheel/*.whl
