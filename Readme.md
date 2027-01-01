# FetchTV Web UI

A web page for your FetchTV box, or one upgraded to [Phoenix](docs/features.md#phoenix-boxes): browse the TV guide,
book recordings, and watch live TV and recordings in your browser.

![Home, with a Fetch box](screenshots/home_fetch.png)

## Start here

**New to FetchTVWeb? Follow the [step-by-step guide](docs/guide.md).** It is one page, with pictures, from installing to
watching. You need a computer with Docker on your home network.

| You have | You get | Go to |
|---|---|---|
| A Fetch box | The guide, recordings and live TV in your browser, with pictures | [Install](docs/guide.md#1-install) |
| A Phoenix box | The same, and if you like, pictures on the TV and IPTV channels | [Install](docs/guide.md#1-install) |
| A Fetch box moving to Phoenix | What to do before and after | [Moving to Phoenix](docs/guide.md#moving-from-fetch-to-phoenix) |

A Fetch box works as it is: Phoenix is optional. Only IPTV channels and pictures on the TV need Phoenix.

## Quick start

If you know Docker:

```sh
git clone https://github.com/jinxo13/FetchTVWeb.git
cd FetchTVWeb
./setup.sh
```

Open the address it shows, log in and press **Connect my box**.

Keep it on your home network: it controls your box, so do not forward the port to the internet.

## Pictures and show details

![A search result without and with EPG-Art-Enhancer: the poster, rating and cast appear](screenshots/enhancer_compare.png)

[EPG-Art-Enhancer](https://github.com/jinxo13/epg-art-enhancer) starts with FetchTVWeb and adds these. It needs only a free
TMDB key: see [Turn on pictures](docs/guide.md#3-turn-on-pictures).

## More

- [Step by step](docs/guide.md): install, connect, pictures, Phoenix and IPTV
- [Setting up](docs/setup.md): other ways to run it, logins, HTTPS and updating
- [What it does](docs/features.md): the guide, watching, channels, pictures and Phoenix boxes
- [Screenshots](docs/screenshots.md)
- [For scripts and developers](docs/technical.md): the API, the code and the tests
