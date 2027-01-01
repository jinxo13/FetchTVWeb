# FetchTV Web UI

A web page for your FetchTV box, or one upgraded to [Phoenix](docs/features.md#phoenix-boxes): browse the TV guide,
book recordings, and watch live TV and recordings in your browser.

![Home, with a Fetch box](screenshots/home_fetch.png)

## Quick start

You need Docker, on the same network as the box.

1. Get the code, and run the setup script. It checks Docker, asks for a password and an optional key for pictures,
   starts FetchTVWeb and looks for your box:

   ```sh
   git clone https://github.com/jinxo13/FetchTVWeb.git
   cd FetchTVWeb
   ./setup.sh
   ```

2. Open the address it shows, log in, press **Connect my box**, and enter your Fetch activation code and PIN, or choose
   your Phoenix box.

After updating the code, run `./restart.sh`. To set it up by hand, or without Compose, see
[Setting up](docs/setup.md).

Keep it on your home network: it controls your box, so do not forward the port to the internet.

## Pictures and show details

![A search result without and with EPG-Art-Enhancer: the poster, rating and cast appear](screenshots/enhancer_compare.png)

[EPG-Art-Enhancer](https://github.com/jinxo13/epg-art-enhancer) starts with FetchTVWeb. Add a free
[TMDB API key](https://www.themoviedb.org/settings/api) by running `./setup.sh` again, or put it in `.env` and run
`./restart.sh`:

```dotenv
TMDB_API_KEY=your-key
```

That is all a Fetch box needs. It can also make a TV guide with pictures for Phoenix or another player, from a guide for
your area:

1. Say yes to it in `./setup.sh`, or add this computer's address to `.env` yourself (change `192.168.1.10`), so that your
   player can reach the guide and its pictures, and run `./restart.sh`:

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
