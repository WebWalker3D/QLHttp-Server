#!/bin/bash
# SPDX-License-Identifier: CPAL-1.0
set -euxo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y --no-install-recommends python3-venv python3-dev gcc libc6-dev binutils ca-certificates
python3 -m venv /tmp/qcs-build
p=/tmp/qcs-build/bin/python
"$p" -m pip install cryptography==51.0.1 pyinstaller==6.19.0 pyinstaller-hooks-contrib==2026.11
"$p" -m pip install --no-deps /data/ql /data/qcs
cd /data/qcs
"$p" scripts/build_bundle.py --php-cgi /data/input/runtimes/php/bin/php-cgi.real \
    --php-license /data/input/licenses/php/LICENSE \
    --php-source-manifest /data/input/php-source/source.json \
    --node /data/input/runtimes/node/bin/node.real --node-license /data/input/licenses/node/LICENSE \
    --library-path /data/input/runtimes/lib --license-dir /data/input/licenses/debian \
    --output /data/output/qcs-bundle
