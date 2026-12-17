# FetchTV Web UI

Python 3.15 • Waitress • Flask • pyfetchtv 0.6.0

## Description
Connects to the FetchTV ecosystem allowing:
- Sending commands to a Fetch Box
- Recording free-to-air (FTA) programs
- Listing and deleting recordings
- Watching recordings and "live" TV in the browser (no VLC needed), with casting; VLC links remain available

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
Run `python -m unittest` for the offline tests (about 75, no box or account needed; the
streaming tests use `ffmpeg` if it is installed).
For coverage: `python -m pip install coverage`, then
`coverage run --branch --include=app.py -m unittest` and `coverage report -m`.

### JavaScript tests

The front end has `node:test` + jsdom tests (Node 20 or later): `npm install`, then `npm test`
(or `npm run test:coverage`). They run offline against the files in `www/`.

## Watching in the browser

The play button on a recording, and the TV button on a box ("Watch live"), open a player.
`/stream` has ffmpeg (installed in the Docker image) convert the box's MPEG transport stream to
fragmented MP4 for the browser: H.264 video is copied, anything else (MPEG-2) is re-encoded to
H.264, and audio becomes AAC. At most 2 streams run at once (`MAX_STREAMS`); the compose file
gives the container 2 CPUs and 768 MB for transcoding. Set `FFMPEG` / `FFPROBE` to override
the binaries.

- **Live TV**: the box cannot stream live TV, so Watch Live records the current program on the
  box's channel (or joins one already recording) and plays that recording as it grows. A recording
  that Watch Live started is stopped and deleted when you close the player; tick "Keep this
  recording" to keep it. A recording that was already running is never touched. The stream ends
  when the recording does (the box records about a minute past the end of the program), it does not
  carry on into the next program. If the box is already recording as many programs as it can
  (five in testing), the player says so straight away.
- **Which video is played**: a recording lists many services, but only the recorded service's
  streams are present. The player picks the first service that has video, with its own first audio.
  A recording that has only just started may not be readable for a few seconds, the player retries.
- **No seek bar**: the stream is progressive, so you can't scrub.
- **Cast**: the Cast button uses the browser's Remote Playback (Chromecast in Chrome/Edge,
  AirPlay in Safari; not Firefox). The cast device must reach this page, so open it using the
  server's LAN address, not localhost or an SSH tunnel. Casting to the Fetch box itself is not supported.

## Downloads

`/download` streams a recording from the box to the browser as an `.mpeg` file.
The box advertises a length rounded up to a multiple of 1024, so a complete
recording always ends a few bytes short of it. The app treats that as a normal
end of file and delivers every byte; any other early end fails the download
instead of producing a silently truncated file. Actions (record, cancel, delete,
change channel, download) refuse requests that a browser reports as coming from
another website.

## Authentication and health

The server makes one login attempt at startup. On failure the UI shows an
error code and the API returns HTTP 503. Resolve the cause before restarting.
Recreate the container if the environment file changed. Do not configure an
automatic restart on unhealthy status. The image checks `/health` for a
successful login. This does not verify that a physical box is reachable.

## Updating dependencies

pyfetchtv 0.6.0 is installed from GitHub, pinned to an exact commit in the first
line of `requirements.txt`. To upgrade, tag a release in the pyfetchtv repository,
change that line to the new tag or commit (for example `@v0.6.1`), run the tests
and rebuild the image. The image build needs network access to GitHub; it installs
`git` temporarily and removes it again. Review the other pins when you rebuild.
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
