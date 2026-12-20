#!/bin/sh
set -e
docker compose build --build-arg FETCHTVWEB_VERSION="$(git describe --tags --match 'v[0-9]*' 2>/dev/null || true)"
docker compose down
docker compose up -d
