# Step by step

Follow this from the top. It is the only page you need, unless you use a [reverse proxy](setup.md#behind-a-reverse-proxy).

| You have | Do steps |
|---|---|
| A Fetch box | [1](#1-install), [2](#2-connect-your-box) and [3](#3-turn-on-pictures) |
| A box that already runs Phoenix | 1, 2 and 3. Then [4](#4-put-the-guide-on-the-tv) for pictures on the TV, and [5](#5-add-iptv-channels) for IPTV channels, if you want them |
| A Fetch box that you are moving to Phoenix | 1, 2 and 3 now, then [Moving to Phoenix](#moving-from-fetch-to-phoenix) |

You do not need Phoenix to use FetchTVWeb. Only IPTV channels and pictures on the TV need it: a Fetch box cannot have those.

The examples use these addresses. Use your own in their place:

- `192.168.1.10`: the computer that runs FetchTVWeb
- `192.168.1.20`: your box

### How it fits together

**With a Fetch box:**

```mermaid
flowchart LR
    box["Fetch box"] <-->|"guide, bookings, remote"| fetch["Fetch's service"]
    fetch <--> web["FetchTVWeb"]
    box -->|"recordings, live TV"| web
    tmdb["TMDB"] -->|"pictures"| art["EPG-Art-Enhancer"] --> web
    web --> browser["Your browser"]
```

**With a Phoenix box:**

```mermaid
flowchart LR
    box["Phoenix box"] <-->|"guide, bookings, video"| web["FetchTVWeb"] --> browser["Your browser"]
    tmdb["TMDB"] -->|"pictures"| art["EPG-Art-Enhancer"] -->|"pictures"| web
    area["TV guide for your area"] --> art
    art -->|"guide with pictures (step 4)"| box
    box --> tv["Your TV"]
```

EPG-Art-Enhancer comes with FetchTVWeb: there is nothing more to install for it.

## 1. Install

You need a computer that stays on, on the same network as the box, with [Docker](https://docs.docker.com/get-docker/)
and Git. Linux, a Mac, or Windows with WSL will do.

Open a terminal on that computer. On Windows, open the one of WSL, such as **Ubuntu** in the Start menu. Check that each of
these shows a version:

```sh
docker --version
docker compose version
git --version
```

Then run:

```sh
git clone https://github.com/jinxo13/FetchTVWeb.git
cd FetchTVWeb
./setup.sh
```

![The setup script in a terminal: its four questions, the box it found and the address to open](../screenshots/guide_setup.png)

It asks for:

1. **A password** for FetchTVWeb. Press Enter to have one made. What you type is not shown.
2. **A TMDB key**, for pictures. Press Enter to leave it for step 3.
3. **This computer's address.** Press Enter if the one shown is right.
4. **Whether a Phoenix box should get a TV guide with pictures.** Say `n` for a Fetch box. With Phoenix, say `y` if you want
   step 4 or 5.

At the end it shows the address to open.

**Made a mistake?** In the `FetchTVWeb` folder, run `./setup.sh change`. It asks which answers to give again, and keeps the
others. If you stopped part way, run `./setup.sh` again: it asks only for what is missing.

## 2. Connect your box

Open the address, log in with the password from step 1, and press **Connect my box**. It opens the **Setup** page, which
checks each part and shows the form for your box. The form is the same as in **Settings**, as pictured below.

![The first page, with the button Connect my box](../screenshots/guide_welcome.png)

### A Fetch box

![Settings for a Fetch box, numbered as the steps below](../screenshots/guide_connect_fetch.png)

1. Choose **Fetch**.
2. Press **Find my box**. If it is not found, leave the address blank.
3. Enter the activation code. It is on the box, under **Settings › Device Info › Options**.
4. Enter the box's PIN.
5. Press **Save**.

### A Phoenix box

![Settings for a Phoenix box, numbered as the steps below](../screenshots/guide_connect_phoenix.png)

1. Choose **Phoenix (Tvheadend)**.
2. Press **Find my box**.
3. Enter the Tvheadend username made when Phoenix was installed, usually `admin`.
4. Enter its password.
5. Press **Test connection**. Each line should say yes.
6. Press **Save**.

If you like, then press **Show a code on the TV** and type the code. That adds the remote control and shows what the TV is
doing. It needs Phoenix build 62 or later.

### Check that it works

If something is wrong, Settings says what, and your earlier settings stay. When it is saved, try these:

- **Guide** shows your channels.
- **Recordings** lists your recordings, and one plays.
- **Watch live** plays a channel.

With a Fetch box, **Watch live** works by recording the programme. The recording is deleted when you close the player, unless
you tick **Keep this recording**. It stops when the programme ends. Recordings you booked yourself are left alone.

The app now works. The rest is optional.

## 3. Turn on pictures

This adds posters, ratings and cast to FetchTVWeb in your browser, for either type of box. **Did you give a TMDB key in
step 1?** Then it is done already.

![A search result without and with pictures](../screenshots/enhancer_compare.png)

1. Make a free account at [TMDB](https://www.themoviedb.org/signup), then get a key from its
   [API settings](https://www.themoviedb.org/settings/api). Either the **API Key** or the **API Read Access Token** will do.
2. In the `FetchTVWeb` folder, run `./setup.sh` again and paste it. The script checks it.

To check, search for a well-known film or series. Pictures fill in gradually the first time, and news and sport have none.
For a wrong one, open the programme and use **Wrong match?**

**Finish here** if you have a Fetch box, or if you have Phoenix and only want pictures in your browser.

## 4. Put the guide on the TV

*Phoenix only, and optional.* This gives the guide on the TV pictures too.

In FetchTVWeb, open **Settings**, choose the **Pictures and TV guide** tab and go to **Enhanced TV guide**. If it asks you to run `./setup.sh`, do that and say `y` to
the guide.

![The enhanced TV guide in Settings, numbered as the steps below](../screenshots/guide_tv_guide.png)

1. Check the area. It is picked for you when your channels make it clear. If it is wrong or empty, choose yours and press
   **Use this guide**.
2. Open the address of the guide. It can take several minutes to be ready the first time.
3. Press **Copy**, and Ctrl+C if it says so, then paste the command in a terminal. Phoenix's TV menu only offers built-in guides, so this is how it gets
   yours. Settings has filled in both addresses.
   - The first time, it asks whether to trust the box. Check that the address is your box's, and type `yes`.
   - The password is the one for Phoenix's `root` user, chosen when you set up Phoenix. What you type is not shown.
   - It says `Guide saved` when it worked.

Then, on the TV, open **Settings › EPG settings** to see the result. Use **Channel mapping** there for any channel without a
guide. (Number 4 in the picture is for the next step.)

<details>
<summary>What the command does, and how to undo it</summary>

It looks like this, with your addresses:

```bash
ssh root@192.168.1.20 'cd /data/native-frontend && python3 -B -c "import xmltv; s = xmltv.Store(); c = s.config(); c.update(url=\"http://192.168.1.10:5006/guide.xml\", mode=\"supplement\"); s.save(c); print(\"Guide saved\")"'
```

It changes two of Phoenix's guide settings: the address, and how the guide is used. `supplement` keeps the aerial's guide as a
fallback. Use `only` in its place for this guide alone.

To undo it, pick a built-in guide on the TV, under **Settings › EPG settings › Feed**.

This uses Phoenix's own settings code, checked with build 70. A later Phoenix could change it.

</details>

## 5. Add IPTV channels

*Phoenix only, and optional.* The box then shows and records IPTV channels like its other channels, and so does FetchTVWeb.

```mermaid
flowchart LR
    dis["Dispatcharr"] -->|"video"| relay["Relay"] -->|"video"| box["Phoenix box"]
    dis -->|"listings"| art["EPG-Art-Enhancer"] -->|"guide with pictures"| box
    box --> web["FetchTVWeb"] --> browser["Your browser"]
    box --> tv["Your TV"]
```

An IPTV channel has two parts: its **listings** and its **video**. You set up each one, and Phoenix pairs them by name.
Listings alone do not give you a channel to watch.

### Before you start

- Do [step 4](#4-put-the-guide-on-the-tv) first.
- You need [Dispatcharr](https://github.com/Dispatcharr/Dispatcharr), which manages IPTV channels. If you do not have it, set it
  up with its own guide and add your provider's channels and TV guide there. In these examples it is at `192.168.1.10:9191`.
- Check that one channel plays in Dispatcharr, and that it has real programmes in Dispatcharr's guide.
- Decide whether to use all its channels, or only those of a Dispatcharr **channel profile**. Use the same choice for both
  parts.

### The listings

In FetchTVWeb, open **Settings › Pictures and TV guide** and press **Add their listings** (number 4 in the picture of step 4).

![Adding the listings of IPTV channels, numbered as the steps below](../screenshots/guide_iptv_listings.png)

1. Under **Add IPTV channels**, enter one of these:
   - for all channels: `http://192.168.1.10:9191/output/epg?tvg_id_source=tvg_id`
   - for a profile named `My TV`: `http://192.168.1.10:9191/output/epg/My%20TV?tvg_id_source=tvg_id`
2. Press **Add**.

Each of these channels now has "IPTV" after its name in the guide, such as `News 24 IPTV`.

### The video

The [relay](https://github.com/jinxo13/dispatcharr-tvheadend-relay) passes the channels from Dispatcharr to Phoenix, and its
setup adds them for you. It needs Python 3.12 or later. Do this while nothing is recording. Starting in the `FetchTVWeb`
folder:

```sh
cd ..
git clone https://github.com/jinxo13/dispatcharr-tvheadend-relay.git
cd dispatcharr-tvheadend-relay
./setup.sh
```

This is a different `setup.sh` from FetchTVWeb's. Start with one channel:

![The relay's setup in a terminal, adding one channel](../screenshots/guide_relay.png)

1. **Dispatcharr address:** give `http://192.168.1.10:9191`. It is tested.
2. **Add to the names:** press Enter for `IPTV`, so that the names match the listings.
3. **Relay:** press Enter for its address, and say `y` to start it.
4. **Channel profile:** press Enter for every channel, or give the name of your profile.
5. **Tvheadend address:** check that it found your box, and press Enter.
6. **Tvheadend user:** this one must have admin rights, such as `admin` from step 2. It is used only now. If FetchTVWeb logs in
   as a user with fewer rights, leave that as it is.
7. **What to do:** choose `2`, then give the name or number of one channel.

### Check that one, then add the rest

1. In FetchTVWeb, find the channel under **Channels** and play it.
2. Look for its programmes in the guide. They show after Phoenix next reads the guide. If they stay away, pair the channel on
   the TV, under **Settings › EPG settings › Channel mapping**.
3. In the `dispatcharr-tvheadend-relay` folder, run `./setup.sh` again. This time press Enter for `1`, to add every channel
   that plays. Each takes about 10 seconds, so 100 channels take about 17 minutes. Those already there are left alone.

Some channels can be left out. The script says which and why:

- it has no real programmes in Dispatcharr's guide
- it has the same name or number as another channel
- it sent no video

Put that right in Dispatcharr, then run it again. There is more in
[the relay's guide](https://github.com/jinxo13/dispatcharr-tvheadend-relay#readme).

## Moving from Fetch to Phoenix

Keep FetchTVWeb as it is. Its address, password and TMDB key stay the same.

**Before**

1. Download the recordings you want to keep from FetchTVWeb, and check that they play. Recordings made by Fetch do not show in
   Phoenix.
2. Write down your booked recordings, series and favourite channels. They do not move across.
3. Read the warning at the top of [Phoenix's own guide](https://github.com/smd81734/PhoenixDVR), then install it with that
   guide. Note the passwords you choose.

**After**

1. Check that Phoenix works on the TV.
2. Open FetchTVWeb at the same address, and go to **Settings**.
3. Choose **Phoenix (Tvheadend)** and press **Find my box**.
4. Enter the Tvheadend username, usually `admin`, and its password. Press **Test connection**, then **Save**.
5. Check that a channel plays, then book your recordings and series and choose your favourites again.

That is all you need. If you also want them:

- **The remote control:** in Settings, press **Show a code on the TV** and type the code.
- **Pictures on the TV:** in the `FetchTVWeb` folder, run `./setup.sh` and say `y` to the TV guide. Then do
  [step 4](#4-put-the-guide-on-the-tv).
- **IPTV channels:** do [step 5](#5-add-iptv-channels) after that.

**To go back,** remove the Phoenix USB stick and restart the box. Then choose **Fetch** in **Settings** and press **Save**: your
Fetch login is still there.

## If something goes wrong

First open **Settings › Check my setup**. It tests each part and says what is wrong. **Copy report** there gives a summary
with no addresses, names or keys, to send with a question.

**Which password?**

| It asks for | Use |
|---|---|
| FetchTVWeb's login page | The one from step 1. It is `WEB_PASSWORD` in the file `.env`. To change it, run `./setup.sh change` |
| Tvheadend, in Settings or the relay's setup | The Tvheadend login made when Phoenix was installed |
| `root@192.168.1.20's password` | The one for Phoenix's `root` user, chosen when you set up Phoenix |
| PIN | The Fetch box's own |

**FetchTVWeb** (run commands in the `FetchTVWeb` folder)

| What you see | What to do |
|---|---|
| `Docker does not answer` | Start Docker. On Linux, check that you may use it, as the message says |
| `FetchTVWeb is already installed` | Use the folder it names |
| A wrong TMDB key, address or password | Run `./setup.sh change` |
| `No box found` | Check that the box is on. If it is on another network, type that network and press **Search** |
| A box of the other type was found | Press the button to use it |
| `did not accept the login` | Fetch: check the activation code and PIN. Phoenix: use the Tvheadend login, not the one for `root` |
| No pictures | See **Settings**: it says so if the TMDB key is missing. Behind a reverse proxy, check that FetchTVWeb is on [both networks](setup.md#behind-a-reverse-proxy) |
| The guide's address does not open | Wait a few minutes. Then use the address in **Settings**: its port is not 5006 if that was in use |
| The command for the TV says `Permission denied` | It is the password for Phoenix's `root` user |
| The command for the TV says something else | Copy it again from **Settings**, all of it. If it still fails, your Phoenix may be too new for it |

**IPTV** (run commands in the `dispatcharr-tvheadend-relay` folder)

| What you see | What to do |
|---|---|
| The script stopped part way | Run `./setup.sh` again. It carries on |
| `Tvheadend refused the login` | Use a Tvheadend user with admin rights |
| A channel was not added | The script says why. Put that right in Dispatcharr, then run `./setup.sh` again |
| A channel plays but has no listings | Check that you used the same profile for the listings. Its name on the box must be the guide's, with ` IPTV` at the end. Or pair it on the TV, under **Channel mapping** |
| Listings, but no channel to watch | That is the other part: do [The video](#the-video) |

For anything else, run `docker compose logs --tail=100 fetchtvweb` in the `FetchTVWeb` folder.

## Updating

In the `FetchTVWeb` folder:

```sh
git pull
./restart.sh
```

Your settings are kept.
