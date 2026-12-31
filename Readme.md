# FetchTV Web UI

A web page for your FetchTV box, or one upgraded to [Phoenix](docs/features.md#phoenix-boxes): browse the TV guide,
book recordings, and watch live TV and recordings in your browser.

![Home, with a Fetch box](screenshots/home_fetch.png)

## Quick start

You need Docker, on the same network as the box.

1. Create a file named `.env` next to `docker-compose.yaml`:

   ```dotenv
   WEB_PASSWORD=a long passphrase of your own
   ```

2. Build and start it. With Docker Compose:

   ```sh
   ./restart.sh
   ```

   Without Compose, use `./start.sh`, which also fetches the latest code first. Run the same script again after
   updating.

3. Open `http://<docker-host>:5002/`, log in, press the gear (**Settings**) and enter your Fetch activation code and
   PIN, or choose your Phoenix box.

Keep it on your home network: it controls your box, so do not forward the port to the internet.

## Optional: posters and show details

Point it at a [FetchTV-PVR](https://github.com/jinxo13/FetchTV-PVR) with a TMDB key, then restart:

```dotenv
FETCHTV_PVR_URL=http://192.168.1.10:5004
```

## More

- [Setting up](docs/setup.md): other ways to run it, logins, HTTPS and updating
- [What it does](docs/features.md): the guide, watching, channels, pictures and Phoenix boxes
- [Screenshots](docs/screenshots.md)
- [For scripts and developers](docs/technical.md): the API, the code and the tests
