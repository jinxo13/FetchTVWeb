# FetchTV Web UI

A web page for your FetchTV box, or one upgraded to [Phoenix](docs/features.md#phoenix-boxes): browse the TV guide,
book recordings, and watch live TV and recordings in your browser.

![Home, with a Fetch box](screenshots/home_fetch.png)

## Quick start

You need Docker, on the same network as the box.

1. Copy [`.env.example`](.env.example) to `.env`, and set `WEB_PASSWORD` in it to a long passphrase of your own:

   ```sh
   cp .env.example .env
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

## Pictures and show details

![A search result without and with EPG-Art-Enhancer: the poster, rating and cast appear](screenshots/enhancer_compare.png)

[EPG-Art-Enhancer](https://github.com/jinxo13/epg-art-enhancer) starts with FetchTVWeb. Add a free
[TMDB API key](https://www.themoviedb.org/settings/api) to `.env`, then run `./restart.sh`:

```dotenv
TMDB_API_KEY=your-key
```

It can also make a TV guide with pictures for Phoenix or another player. It needs a guide for your
area:

1. Add this computer's address to `.env` (change `192.168.1.10`), so that your player can reach the guide and its
   pictures. Then run `./restart.sh`:

   ```dotenv
   BIND_ADDRESS=192.168.1.10
   ```

2. FetchTVWeb picks the guide for your area when your box's channels make that clear. Check it in **Settings**, under
   **Enhanced TV guide**: if it isn't right, or none was picked, choose your area in Australia or enter the address of
   any other XMLTV guide.
3. If you have IPTV channels, for example from Dispatcharr, add their guide at `http://192.168.1.10:5006/guide`
   ([how it works](https://github.com/jinxo13/epg-art-enhancer#iptv-channels)).

Then [use it on Phoenix](docs/phoenix.md). FetchTVWeb's own guide comes from your box and needs none of this.

## More

- [Setting up](docs/setup.md): other ways to run it, logins, HTTPS and updating
- [What it does](docs/features.md): the guide, watching, channels, pictures and Phoenix boxes
- [Screenshots](docs/screenshots.md)
- [For scripts and developers](docs/technical.md): the API, the code and the tests
