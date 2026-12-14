FetchTV Web UI
Python 3.15 • Waitress • Flask

## Description
Connects to the FetchTV ecosystem allowing:
- Sending commands to a Fetch Box
- Recording free-to-air (FTA) programs
- Listing and deleting recordings
- Watching recordings (using VLC plugin/mobile app)

## Running the web client

Create a private, untracked `.env` in this directory with `ACTIVATION_CODE` and
`PIN` on separate lines in KEY=value format. Keep leading zeroes. Only expose
the app to trusted users because its routes control the box.

For Docker Compose, run `docker compose up -d --build`. To rebuild and restart the service, run `./restart.sh`.

For standalone Docker, run

```sh
docker build -t fetchtvweb .
docker run --rm --env-file .env -p 127.0.0.1:5002:5001 fetchtvweb
```

Open http://localhost:5002/index.html.

For a Python virtual environment, run `python -m pip install -r requirements.txt`
from this directory, then `python app.py`. The service listens on port 5001.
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
