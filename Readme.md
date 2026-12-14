# FetchTV Web UI

Python 3.15 • Waitress • Flask • pyfetchtv 0.5.0

## Description
Connects to the FetchTV ecosystem allowing:
- Sending commands to a Fetch Box
- Recording free-to-air (FTA) programs
- Listing and deleting recordings
- Watching recordings (using VLC plugin/mobile app)

## Running the web client

Run these commands from the repository root. Create a private file named
`.env` alongside [docker-compose.yaml](docker-compose.yaml). Replace the
example values with your Fetch activation code and PIN, keeping any leading
zeroes. Keep this file out of version control.

```dotenv
ACTIVATION_CODE=your_activation_code
PIN=your_pin
```

### Docker Compose

With Docker and Compose installed, build the image and start the service.

```sh
docker compose up -d --build
docker compose ps
```

Open [FetchTV Web](http://127.0.0.1:5002/index.html) on the Docker host.
Compose maps port 5002 on the host to port 5001 in the container and binds
only to the host’s loopback address. To use a browser on another computer,
run this SSH tunnel there, replacing `user@docker-host` with your SSH login.
Keep the tunnel open and use the same link.

```sh
ssh -N -L 5002:127.0.0.1:5002 user@docker-host
```

Only allow trusted users to reach the app because its routes control the box.

- View logs with `docker compose logs --tail=100 fetchtvweb`.
- After editing `.env`, run `docker compose up -d --force-recreate fetchtvweb`.
- After updating the code, run [`./restart.sh`](restart.sh) to rebuild the image, take the Compose project down and start it again.
- Stop and remove the container with `docker compose down`.

### Standalone Docker

```sh
docker build -t fetchtvweb .
docker run --rm --env-file .env -p 127.0.0.1:5002:5001 fetchtvweb
```

Open http://localhost:5002/index.html.

### Python virtual environment

In an activated Python 3.15 virtual environment, run `python -m pip install -r requirements.txt`
and then `python app.py`. Waitress listens on all interfaces on port 5001.
Restrict network access to trusted users and open http://127.0.0.1:5001/index.html locally.
Run `python -m unittest test_app` for offline tests.

## Authentication and health

The server makes one login attempt at startup. On failure the UI shows an
error code and the API returns HTTP 503. Resolve the cause before restarting.
Recreate the container if the environment file changed. Do not configure an
automatic restart on unhealthy status. The image checks `/health` for a
successful login. This does not verify that a physical box is reachable.

## Updating dependencies

The source archive in `vendor/` contains pyfetchtv v0.5.0 from the revision
listed in `vendor/revision`. After testing and committing library changes,
run `sh vendor/update.sh` with the library in a sibling directory. Review
the revision and SHA256SUMS, refresh package pins and rebuild the image.
The web client serves Bootstrap 5.3.9, Bootstrap Icons 1.13.2 and Vue 3.5.47
from `www/js/ext/`.

## Screenshots
### FetchTV Box control/info
![](https://raw.githubusercontent.com/jinxo13/FetchTVWeb/main/screenshots/box.png "FetchTV Box")

### TV Guide
![](https://raw.githubusercontent.com/jinxo13/FetchTVWeb/main/screenshots/tv_guide.png "TV Guide")

### Search Guide
![](https://raw.githubusercontent.com/jinxo13/FetchTVWeb/main/screenshots/search_guide.png "Search Guide")

### List Recordings
![](https://raw.githubusercontent.com/jinxo13/FetchTVWeb/main/screenshots/recordings.png "Recordings")

### Record Program/Series
![](https://raw.githubusercontent.com/jinxo13/FetchTVWeb/main/screenshots/record.png "Record")
