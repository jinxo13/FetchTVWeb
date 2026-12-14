#!/bin/sh
set -eu
cd "$(dirname "$0")"
repo=${1:-../../pyfetchtv}
commit=$(git -C "$repo" rev-parse HEAD)
git -C "$repo" archive --prefix=pyfetchtv/ --format=tar.gz "$commit" -- README.md pyproject.toml pyfetchtv ':!pyfetchtv/tests' > pyfetchtv.tar.gz.tmp
mv pyfetchtv.tar.gz.tmp pyfetchtv.tar.gz
echo "$commit" > revision
sha256sum pyfetchtv.tar.gz > SHA256SUMS
