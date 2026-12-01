#!/usr/bin/env bash
set -euo pipefail
python -m pip install -r requirements/ef5.txt
timeout 180 sudo apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=25 -o Acquire::https::Timeout=25 update -qq
timeout 180 sudo apt-get -o Acquire::Retries=2 -o Acquire::http::Timeout=25 -o Acquire::https::Timeout=25 install -y -qq gcc g++ make pkg-config libgeotiff-dev libgdal-dev dh-autoreconf autoconf automake autotools-dev libtool
git clone --quiet https://github.com/HyDROSLab/EF5.git "$1"
git -C "$1" checkout --quiet d71621b948c9e13c4d74c4cd69e11bdf6c09c50a
cd "$1"
autoreconf --force --install
./configure CXXFLAGS="-Wall -O2" CFLAGS="-Wall -O2"
sed -i 's/-Werror//g' Makefile
make -j2
