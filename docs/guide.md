# Step by step

Follow this from the top. It is the only page you need, unless you use a [reverse proxy](setup.md#behind-a-reverse-proxy).

| You have | Do steps |
|---|---|
| A Fetch box | 1, 2 and 3 |
| A box that already runs Phoenix | 1 to 4, and 5 for IPTV channels |
| A Fetch box that you are moving to Phoenix | 1 to 3 now, then [Moving to Phoenix](#moving-from-fetch-to-phoenix) |

IPTV channels need Phoenix. A Fetch box cannot take them.

The examples use these addresses. Use your own in their place:

- `192.168.1.10`: the computer that runs FetchTVWeb
- `192.168.1.20`: your box

## 1. Install

You need a computer that stays on, on the same network as the box, with [Docker](https://docs.docker.com/get-docker/)
and Git. Linux, a Mac, or Windows with WSL will do.

```sh
git clone https://github.com/jinxo13/FetchTVWeb.git
cd FetchTVWeb
./setup.sh
```

It asks for:

1. **A password** for FetchTVWeb. Press Enter to have one made.
2. **A TMDB key**, for pictures. Press Enter to leave it for step 3.
3. **This computer's address.** Press Enter if the one shown is right.
4. **Whether a Phoenix box should get a TV guide with pictures.** Say `y` if you have Phoenix, or `n` for a Fetch box.

At the end it shows the address to open. With a guide for Phoenix, it shows that address too: keep it for step 4.

**Made a mistake?** Run `./setup.sh` again. It keeps your answers and asks only for what is missing. To change an
answer, edit it in the file `.env`, then run `./restart.sh`.

## 2. Connect your box

Open the address, log in and press **Connect my box**. Choose the type of box and press **Find my box**. Then:

- **Fetch:** enter your activation code and PIN. The code is on the box, under **Settings › Device Info › Options**.
  You can leave the address blank.
- **Phoenix:** enter the Tvheadend login made when Phoenix was installed. The username is usually `admin`.

Press **Save**. If something is wrong, it says what, and nothing is changed.

On Phoenix, also press **Show a code on the TV** and type the code. That adds the remote control and shows what the TV is
doing. It needs Phoenix build 62 or later.

The app now works. The rest is optional.

## 3. Turn on pictures

This adds posters, ratings and cast to FetchTVWeb, for either type of box.

1. Get a free [TMDB API key](https://www.themoviedb.org/settings/api).
2. Run `./setup.sh` again and paste it. The script checks it.

Pictures fill in gradually the first time. For a wrong one, open the programme and use **Wrong match?**

**With a Fetch box, you are finished.**

## 4. Put the guide on the TV

*Phoenix only.* This gives the guide on the TV pictures too.

1. In FetchTVWeb, open **Settings** and look under **Enhanced TV guide**. If it asks you to run `./setup.sh`, do that and
   say `y` to the guide.
2. Check the area. It is picked for you when your channels make it clear. If it is wrong or empty, choose yours and press
   **Use this guide**.
3. Open the **Address of this guide** shown there. It can take several minutes to be ready the first time.
4. Give Phoenix that address. Its TV menu only offers built-in guides, so this is done with a command. Change both
   addresses in it: the box's on the first line, and the guide's, as Settings shows it, after `url=`. It asks for the
   password you chose when you set up Phoenix.

   ```bash
   ssh root@192.168.1.20 'cd /data/native-frontend && python3 -B -c "
   import xmltv
   store = xmltv.Store()
   settings = store.config()
   settings.update(url=\"http://192.168.1.10:5006/guide.xml\", mode=\"supplement\")
   store.save(settings)"'
   ```

5. On the TV, open **Settings › EPG settings** to see the result. Use **Channel mapping** there for any channel without a
   guide.

`supplement` keeps the aerial's guide as a fallback. Use `only` for this guide alone. To undo it, pick a built-in guide
under **Settings › EPG settings › Feed**.

This uses Phoenix's own settings code, checked with build 70. A later Phoenix could change it.

## 5. Add IPTV channels

*Phoenix only.* The box then shows and records them like its other channels, and so does FetchTVWeb. This needs
[Dispatcharr](https://github.com/Dispatcharr/Dispatcharr) running, with your channels in it. Here it is at
`192.168.1.10:9191`.

An IPTV channel comes in two parts: its **listings** and the **channel** itself. They are paired by name.

**Listings**

1. In FetchTVWeb, open **Settings › Enhanced TV guide** and press **Add their listings**.
2. Under **Add IPTV channels**, enter `http://192.168.1.10:9191/output/epg?tvg_id_source=tvg_id` and press **Add**.

Each channel in the guide now has "IPTV" after its name, such as `News 24 IPTV`.

**Channels**

The [relay](https://github.com/jinxo13/dispatcharr-tvheadend-relay) passes the channels from Dispatcharr to Phoenix, and its
setup adds them for you. It needs Python 3.12 or later. Do this while nothing is recording, in a folder outside
FetchTVWeb's:

```sh
git clone https://github.com/jinxo13/dispatcharr-tvheadend-relay.git
cd dispatcharr-tvheadend-relay
./setup.sh
```

1. Give Dispatcharr's address, `http://192.168.1.10:9191`. It is tested.
2. For **Add to the names**, press Enter for `IPTV`. The names then match the guide from step 4.
3. Press Enter for the relay's address, and say `y` to start it.
4. It looks for Tvheadend on your network. Check that it found your box, `http://192.168.1.20:9981`, and press Enter.
5. Press Enter to use every channel, or give the name of a Dispatcharr channel profile to use only those.
6. Give the Tvheadend login from step 2.
7. Press Enter to scan for channels that play and add them, or choose `2` to pick some from a list. To begin with, pick one
   and check that it plays.

Each channel takes about 10 seconds. Only channels with programmes in Dispatcharr's own guide are added. To add more
later, or if you stopped part way, run `./setup.sh` again: channels already there are left alone.

The listings show after Phoenix next reads the guide. To add channels by hand instead, or if the script reports a problem,
see [the relay's guide](https://github.com/jinxo13/dispatcharr-tvheadend-relay#readme).

## Moving from Fetch to Phoenix

FetchTVWeb stays installed, with the same address and password.

1. **Before you start**, watch what you want to keep, or download it from FetchTVWeb. Recordings made by Fetch do not show
   in Phoenix. Write down your booked recordings, series and favourites too, as you will choose them again.
2. Install Phoenix with [its own guide](https://github.com/smd81734/PhoenixDVR), and read the warning at its top. Note the
   passwords you choose.
3. Run `./setup.sh` again, and say `y` to the TV guide with pictures.
4. In FetchTVWeb, open **Settings**, choose **Phoenix (Tvheadend)** and carry on from [step 2](#2-connect-your-box). Your
   TMDB key is kept, so then go to [step 4](#4-put-the-guide-on-the-tv).

To go back, remove the Phoenix USB stick and restart the box. Then choose **Fetch** in **Settings** and press **Save**:
your Fetch login is still there.

## If something goes wrong

| What you see | What to do |
|---|---|
| `Docker does not answer` | Start Docker. On Linux, check that you may use it, as the message says |
| `FetchTVWeb is already installed` | Use the folder it names |
| `No box found` | Check that the box is on. If it is on another network, type that network and press **Search** |
| A box of the other type was found | Press the button to use it |
| `did not accept the login` | Fetch: check the activation code and PIN. Phoenix: use the Tvheadend login, not the one for SSH |
| Forgotten FetchTVWeb password | It is `WEB_PASSWORD` in `.env` |
| No pictures | See **Settings**: it says so if the TMDB key is missing. Behind a reverse proxy, check that FetchTVWeb is on [both networks](setup.md#behind-a-reverse-proxy) |
| The guide's address does not open | Wait a few minutes. Then check the address in **Settings**: its port is not 5006 if that was in use |
| An IPTV channel has no listings | Its name in Tvheadend must be the guide's, with ` IPTV` at the end. Or pair it on the TV, under **Channel mapping** |
| An IPTV channel was not added | The script says why. Check that it plays in Dispatcharr and has a guide there, then run `./setup.sh` again |

For anything else, run `docker compose logs --tail=100 fetchtvweb` in the FetchTVWeb folder.

## Updating

```sh
git pull
./restart.sh
```

Your settings are kept.
