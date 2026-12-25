#!/usr/bin/env bash
set -euo pipefail

sudo apt-get update
sudo apt-get install -y ffmpeg age python3-venv
sudo rm -rf /var/lib/apt/lists/* && sudo apt-get clean

python3 -m venv .venv
.venv/bin/pip install --no-cache-dir -r requirements-web.txt
.venv/bin/playwright install --only-shell chromium --with-deps
sudo rm -rf /var/lib/apt/lists/* && sudo apt-get clean

df -h .
echo ""
echo "Selesai. Langkah berikutnya: generate hash password dengan:"
echo "  .venv/bin/python -m Web.auth"
