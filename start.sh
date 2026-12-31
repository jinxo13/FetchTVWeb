#!/bin/sh
git pull
docker build --build-arg FETCHTVWEB_VERSION="$(git describe --tags --match 'v[0-9]*' 2>/dev/null || true)" . -t fetchtvweb
docker stop fetchtvweb
docker rm fetchtvweb
docker run -p 5002:5001 --env-file .env -v fetchtvweb-data:/data --name fetchtvweb --restart=always --detach fetchtvweb
