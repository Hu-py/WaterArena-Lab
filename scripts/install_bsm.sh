#!/usr/bin/env bash
set -euo pipefail
mkdir -p /tmp/bsm-wheel
python -m pip download --no-deps --only-binary=:all: bsm2-python==0.0.16 -d /tmp/bsm-wheel
echo "7e1900798caf0d3aed4acfdf81f2d5ea5e696179525e3adc460a82fa5d24f393  /tmp/bsm-wheel/bsm2_python-0.0.16-py3-none-any.whl" | sha256sum -c -
python -m pip install /tmp/bsm-wheel/*.whl
