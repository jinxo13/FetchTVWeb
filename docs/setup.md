# Setting up

New here? Follow [Step by step](guide.md). This page is for other ways to run it, reverse proxies and details.

## Running the web client

[`./setup.sh`](../setup.sh) does all of this for Docker Compose, on Linux, a Mac or Windows with WSL. It checks Docker,
fills in `.env`, builds and starts the app with the enhancer and the IPTV relay, and looks for your box. It asks nothing
unless it cannot tell this computer's address; the rest is set up on the app's Setup page. It keeps what is set already.

| Command | Does |
|---|---|
| `./setup.sh` | Sets up, with a password made for you |
| `./setup.sh change` | Asks for your own password, or another address |
| `./setup.sh dispatcharr` | Installs Dispatcharr too, which the app cannot do |

To remove a Dispatcharr installed that way, run `docker compose --profile dispatcharr rm -sf dispatcharr` and take
`dispatcharr` out of `COMPOSE_PROFILES` in `.env`. Its data is kept.

To do it by hand, run these commands from the repository root. Copy [.env.example](../.env.example) to `.env`
and set a password for the web client in it; the rest of the file is optional. Keep `.env` out of version control.

```dotenv
WEB_PASSWORD=a long passphrase of your own
```

Then start the app, log in, press the gear (**Setup**), and give your Fetch activation code and PIN, or choose a
[Phoenix box](features.md#phoenix-boxes). They are kept in the app's data folder, so they need not be in `.env`. Until a box is
saved, `/health` answers 503 and Docker shows the container as unhealthy.

To set a Fetch login without the Setup page, add it to `.env` instead, keeping any leading zeroes:

```dotenv
ACTIVATION_CODE=your_activation_code
PIN=your_pin
```

A login saved on the Setup page is used in place of this one.

The startup log and `/health` show the checked-out release (for example,
`v2.1.3` becomes `2.1.3`). Between releases Git adds the commit count and
short hash. The Docker commands below pass this information into the image.
For source copies without Git metadata, supply `--build-arg FETCHTVWEB_VERSION=2.1.3`
using the actual release number. If no version is available the app shows `unknown`.

Beside its version the app says whether it is up to date, or links to the newer release. For that it asks GitHub for
the latest release when a page is opened, at most every six hours; nothing about you or the box is sent.

### Docker Compose

With Docker and Compose installed, build the image and start the service.

```sh
docker compose build --build-arg FETCHTVWEB_VERSION="$(git describe --tags --match 'v[0-9]*' 2>/dev/null || true)"
docker compose up -d
docker compose ps
```

Open `http://<docker-host>:5002/` in a browser. Compose maps port 5002 on the host to port 5001 in
the container; set `FETCHTVWEB_PORT` in `.env` to use another port. To serve it over HTTPS with a
name, see [Behind a reverse proxy](#behind-a-reverse-proxy).

Only allow trusted users to reach the app because its routes control the box. It asks for the
password (`WEB_PASSWORD` in `.env`) before showing anything; see [Logging in](#logging-in). Do not
forward the port to the internet.

- View logs with `docker compose logs --tail=100 fetchtvweb`.
- After editing `.env`, run `docker compose up -d --force-recreate fetchtvweb`.
- After updating the code, run [`./restart.sh`](../restart.sh) to rebuild the image, take the Compose project down and start it again.
- Updating from 2.2 or earlier, run [`./setup.sh`](../setup.sh) once instead: the Setup page needs a key it makes.
- Without Compose, [`./start.sh`](../start.sh) pulls the latest code, rebuilds and replaces the container. It keeps the
  saved settings in its own `fetchtvweb-data` volume. Use one script or the other, as both use port 5002.
- Stop and remove the container with `docker compose down`.
- The Fetch client ID, channel choice and scan results are kept in the `fetchtvweb-data` volume (mounted at `/data`), so they survive
  rebuilds. `docker compose down -v` removes it too.

### Standalone Docker

```sh
docker build --build-arg FETCHTVWEB_VERSION="$(git describe --tags --match 'v[0-9]*' 2>/dev/null || true)" -t fetchtvweb .
docker run --rm --env-file .env -p 5002:5001 -v fetchtvweb-data:/data fetchtvweb
```

Open http://localhost:5002/index.html.

### Python virtual environment

In an activated Python 3.15 virtual environment, run `python -m pip install -r requirements.txt`
and then `python server/app.py`. Waitress listens on all interfaces on port 5001. The Fetch client ID and channel choice are kept in `data/`
(set `DATA_DIR` to put it elsewhere).
Restrict network access to trusted users and open http://127.0.0.1:5001/index.html locally.
Run `python -m unittest` for the offline tests (no box or account needed: `test/box_fakes.py`
stands in for the box's DLNA server, quirks included; the streaming tests use `ffmpeg` if it is installed).
For coverage and the code checks: `python -m pip install -r requirements-dev.txt`, then `ruff check server test`,
`coverage run --branch --source=server -m unittest` and `coverage report -m`.

### JavaScript tests

The front end has `node:test` + jsdom tests (Node 20 or later): `npm install`, then `npm test`
(or `npm run test:coverage`). They run offline against the files in `www/`.

GitHub runs both sets of tests and Ruff on every push to `main` and every pull request
(`.github/workflows/checks.yml`).

## Logging in

Every page and request needs a login, except the login page and `/health`. The password is
`WEB_PASSWORD` from `.env`: use a long passphrase (the server warns about one shorter than 12
characters). It is deliberately not the Fetch PIN: four digits are quick to guess, and the PIN
also approves things on the box. Without `WEB_PASSWORD` nobody can log in. Five wrong passwords
from one address, or twenty in all, refuse logins for five minutes. A login lasts 30 days, or until the server restarts unless `SECRET_KEY` is set
in `.env` to a long random value (for example the output of `python -c "import secrets;
print(secrets.token_hex(32))"`). Behind an HTTPS reverse proxy, set `SECURE_COOKIES=true`. The Log
out link is at the right of the tabs. Video links carry a token valid for 12 hours, because a
cast device fetches the video without the browser's login.

## Behind a reverse proxy

To reach the app through a reverse proxy (Caddy, Traefik, nginx) on the same Docker host, put the
container on the proxy's Docker network and stop publishing the port, so the proxy is the only way
in. Create `docker-compose.override.yaml` next to `docker-compose.yaml`; Compose reads it
automatically, and git ignores it. Replace `caddy` with the name of your proxy's network
(`docker network ls`):

```yaml
services:
  fetchtvweb:
    ports: !reset []        # reachable only through the proxy
    networks: [default, proxy]  # default: to reach EPG-Art-Enhancer, for pictures
networks:
  proxy:
    name: caddy
    external: true
```

Point the proxy at the container by name, for example in a Caddyfile:

```
fetchtv.example.lan {
  reverse_proxy fetchtvweb:5001
}
```

and add to `.env`:

```dotenv
TRUSTED_PROXIES=172.16.0.0/12
SECURE_COOKIES=true
```

`TRUSTED_PROXIES` lists the proxy's addresses or networks (`172.16.0.0/12` covers Docker's usual
networks). From those addresses only, the app takes the client's address from `X-Forwarded-For`, so
that login lockouts count each client and not the proxy. `SECURE_COOKIES=true` keeps the login
cookie to HTTPS. Then run `docker compose up -d`.

## Updating dependencies

EPG-Art-Enhancer is built from the [release](https://github.com/jinxo13/epg-art-enhancer/releases) named on its `build:`
line in `docker-compose.yaml`. To upgrade it, change the version there and run `./restart.sh`.

To upgrade [pyfetchtv](https://pypi.org/project/pyfetchtv/), update the pin in
`requirements.txt`, rebuild the image and run the tests.

To test a local pyfetchtv build, put one `pyfetchtv-*.whl` in `local-wheels/` and rebuild.
Docker installs that wheel over the PyPI version, even when their version numbers match.
The wheel is ignored by Git and stays in effect on subsequent local builds, including
`--no-cache` builds. Move it out of the directory and rebuild to return to PyPI.

The web client serves Bootstrap 5.3.9, Bootstrap Icons 1.13.2 and Vue 3.5.47
from `www/js/ext/`.

## Better pictures and show details

With Docker Compose, [EPG-Art-Enhancer](https://github.com/jinxo13/epg-art-enhancer) starts beside FetchTVWeb. For
posters, show details and cast it needs only a free [TMDB API key](https://www.themoviedb.org/settings/api) in `.env`:

```dotenv
TMDB_API_KEY=your-key
```

To have it also make an enhanced TV guide, for Phoenix or another player, add this computer's address (change
`192.168.1.10`):

```dotenv
BIND_ADDRESS=192.168.1.10
```

Run `./restart.sh`, then follow [Put the guide on the TV](guide.md#4-put-the-guide-on-the-tv), and for IPTV channels
[Add IPTV channels](guide.md#5-add-iptv-channels). The port is 5006, unless `EPG_PORT` in `.env` says otherwise: `setup.sh`
sets that when 5006 is in use. The Setup page shows the address.

If players reach EPG-Art-Enhancer some other way than `BIND_ADDRESS`, such as through a reverse proxy, set `PUBLIC_URL`
to that address: the guide's picture links start with it.

Run `./restart.sh` after changing `.env`. Wrong pictures can be corrected on the programme in FetchTVWeb, or at
`http://192.168.1.10:5006/artwork`.

If you already run it elsewhere, or use `start.sh`, set `EPG_ART_ENHANCER_URL` to its address. To leave it out
altogether, run `docker compose up -d fetchtvweb`.
