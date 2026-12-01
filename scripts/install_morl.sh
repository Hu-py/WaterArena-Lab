#!/usr/bin/env bash
set -euo pipefail
git clone --quiet https://github.com/osikazuzanna/morl4water.git "$1"
git -C "$1" checkout --quiet 52945040e99ef6e4eb284ce43e0a99eb8580b819
python -m pip install -r requirements/reservoir.txt
