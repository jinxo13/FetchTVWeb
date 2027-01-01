# Step by step

Install FetchTVWeb, open its **Setup** page, and follow it: it shows only the steps your answers need, checks each one, and
says what is wrong. This page says what each step needs. You only need another if you use a
[reverse proxy](setup.md#behind-a-reverse-proxy).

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

Nearly everything is done in the app. Two optional things need a terminal: installing Dispatcharr here (`./setup.sh
dispatcharr`), and putting the enhanced guide on a Phoenix box, which uses SSH ([step 4](#4-put-the-guide-on-the-tv)).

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

It asks nothing, unless it cannot tell this computer's address on your network. At the end it shows the address to open
and **your password**, made for you: write it down. Open the address shown to continue setup.

**Want your own password, or the wrong address shown?** In the `FetchTVWeb` folder, run `./setup.sh change`.

## 2. Connect your box

Open the address, log in with the password from step 1, and press **Connect my box**. It opens the **Setup** page, a menu
of areas down the side: **Your box**, then **Artwork**, **TV guide**, **IPTV channels** and **Channel check** once the box
is chosen. At the top of each area is its choice, and what is needed for it follows.
The first of each is chosen to start with, and needs the least setting up:

| Choice | Options |
|---|---|
| Artwork | **Standard**, only what your box gives · **Enhanced**, posters, ratings and cast from TMDB |
| TV guide | **Standard**, the one your box has already · **Enhanced**, a guide for your area with pictures · **Custom**, your own |
| IPTV | **None** · **Dispatcharr**, build it here with Dispatcharr · **Custom**, you have your own |

With a Fetch box, **TV guide** and **IPTV** are fixed at Standard and None: they need Phoenix.

IPTV channels are not in your box's own guide, so with IPTV the TV guide is **Enhanced** or **Custom**, and needs
[step 4](#4-put-the-guide-on-the-tv). Later, open the same page with the gear at the top of FetchTVWeb.

![The Setup page: the menu of areas, and the summary of what is set up](../screenshots/guide_setup_page.png)

**Summary**, the first page, shows what is chosen in each area and how it stands: **Done**, **To do** or what is wrong. **Done** means it works, not only that it is set up: the guide is done once your box has read it, or you press **My TV shows it**, and IPTV once channels are on your box and their listings are added. Three cases differ:

- **Video only:** a source with no listings is done once its channels are on your box and one plays.
- **Some channels with no guide:** it is done, and says how many have none. Nothing is needed unless you want them listed.
- **A login that is not an admin's:** it says what was seen when last checked with an admin login. Press the check again
  after changing channels.

So a finished IPTV looks like: *120 IPTV channels are on your box*, and programmes show for them in the TV guide. **Set up** or **Change** there opens the area, and **Skip** on its page leaves out an optional one. The form for your box is under **Your box**, as pictured below.

![The first page, with the button Connect my box](../screenshots/guide_welcome.png)

### A Fetch box

![The Your box form for a Fetch box, numbered as the steps below](../screenshots/guide_connect_fetch.png)

1. Open **Your box** and choose **Fetch**.
2. Press **Find my box**. If it is not found, leave the address blank.
3. Enter the activation code. It is on the box, under **Settings › Device Info › Options**.
4. Enter the box's PIN.
5. Press **Save**.

### A Phoenix box

![The Your box form for a Phoenix box, numbered as the steps below](../screenshots/guide_connect_phoenix.png)

1. Open **Your box** and choose **Phoenix**.
2. Press **Find my box**.
3. Enter the Tvheadend username made when Phoenix was installed, usually `admin`.
4. Enter its password.
5. Press **Test connection**. Each line should say yes.
6. Press **Save**.

If you like, then press **Show a code on the TV** and type the code. That adds the remote control and shows what the TV is
doing. It needs Phoenix build 62 or later.

### Check that it works

If something is wrong, the page says what, and your earlier settings stay. When it is saved, try these:

- **Guide** shows your channels.
- **Recordings** lists your recordings, and one plays.
- **Watch live** plays a channel.

With a Fetch box, **Watch live** works by recording the programme. The recording is deleted when you close the player, unless
you tick **Keep this recording**. It stops when the programme ends. Recordings you booked yourself are left alone.

The app now works. The rest is optional.

## 3. Turn on pictures

This adds posters, ratings and cast to FetchTVWeb in your browser, for either type of box.

![A search result without and with pictures](../screenshots/enhancer_compare.png)

1. Make a free account at [TMDB](https://www.themoviedb.org/signup), then get a key from its
   [API settings](https://www.themoviedb.org/settings/api). Either the **API Key** or the **API Read Access Token** will do.
2. On the Setup page, open **Artwork**, choose **Enhanced**, paste it and press **Save key**. It is tried before it is saved.

To check, search for a well-known film or series. Artwork fills in gradually the first time, and news and sport have none.
For a wrong one, open the programme and use **Wrong match?**

**Finish here** if you have a Fetch box, or if you have Phoenix and only want pictures in your browser.

## 4. Put the guide on the TV

*Phoenix only, and optional.* This gives the guide on the TV pictures too.

On the Setup page, open **TV guide** and choose **Enhanced**. It is two steps: **Choose the guide for your area**,
then **Show it on your TV**. A finished step can be opened again. If it asks you to run `./setup.sh change`, do that and give the address.

![The enhanced TV guide on the Setup page, numbered as the steps below](../screenshots/guide_tv_guide.png)

1. Check the area. It is picked for you when your channels make it clear. If it is wrong or empty, choose yours and press
   **Use this guide**.
2. Open the address of the guide. It can take several minutes to be ready the first time.
3. Press **Copy**, and Ctrl+C if it says so, then paste the command in a terminal. Phoenix's TV menu only offers built-in guides, so this is how it gets
   yours. The page has filled in both addresses.
   - The first time, it asks whether to trust the box. Check that the address is your box's, and type `yes`.
   - The password is the one for Phoenix's `root` user, chosen when you set up Phoenix. What you type is not shown.
   - It says `Guide saved` when it worked.

Then, on the TV, open **Settings › EPG settings** to see the result. Use **Channel mapping** there for any channel without a
guide. Once the box has read the guide, the Setup page says when it last did. (Number 4 in
the picture is for IPTV.)

<details>
<summary>What the command does, and how to undo it</summary>

It looks like this, with your addresses:

```bash
ssh root@192.168.1.20 'cd /data/native-frontend && python3 -B -c "import json, xmltv; s = xmltv.Store(); c = s.config(); b = s.base/\"xmltv-before.json\"; b.exists() or c.get(\"url\") == \"http://192.168.1.10:5006/guide.xml\" or b.write_text(json.dumps({k: c[k] for k in (\"url\", \"mode\", \"hours\") if k in c})); c.update(url=\"http://192.168.1.10:5006/guide.xml\", mode=\"supplement\"); s.save(c); print(\"Guide saved\")"'
```

It keeps what was there, then changes two of Phoenix's guide settings: the address, and how the guide is used. `supplement` keeps the aerial's guide as a
fallback. Use `only` in its place for this guide alone.

To undo it, choose the **Standard** TV guide on the Setup page (with no IPTV channels): it gives the command that puts your
box's own guide back. Or pick a guide on the TV, under **Settings › EPG settings › Feed**.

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

- Do [step 4](#4-put-the-guide-on-the-tv) first. The IPTV choices need the **Enhanced** or **Custom** TV guide, also for a
  source with no listings (XMLTV).
- The [relay](https://github.com/jinxo13/dispatcharr-tvheadend-relay), which passes the video to Phoenix, is already
  running: `./setup.sh` started it.
- [Dispatcharr](https://github.com/Dispatcharr/Dispatcharr), which gathers the channels, is needed only for the
  **Dispatcharr** choice. If you have none, run `./setup.sh dispatcharr` to install it.
- Dispatcharr is a large program: about 3 GB to download, and more than 1 GB of memory while it runs.
- Do it while nothing is being recorded.

### Channels into Dispatcharr

On the Setup page, open **IPTV channels** and choose **Dispatcharr**. It is eight steps, one open at a time. A finished
step can be opened again.

![The IPTV steps, at checking the first channel on the TV](../screenshots/guide_iptv.png)

1. **Connect Dispatcharr:** give its address and an admin login. A new Dispatcharr has none yet, so this one is made.
   FetchTVWeb keeps its API key, not the password. If your Dispatcharr has your channels already, you can carry on
   without logging in.
2. **Choose where the channels come from:** the free Australian channels and your nearest city, or your own playlist or
   Xtream login with its listings. Tick that you may use them, and press **Read the channels**.
3. **Make the channels.**
4. **Their listings in the TV guide** are added for you. Each of these channels has "IPTV" after its name there, such as
   `News 24 IPTV`.
5. **Test the relay:** check the two addresses, and press **Save and test**.
6. **Add one channel** to your box.
7. **Check it on the TV**, then say whether it plays and shows programmes.
8. **Add the rest.** Those your box has by aerial, and those with no listings, are not ticked. Each is tried, added and
   scanned, which takes about half a minute. Four are done at a time (fewer if the relay allows under 8
   streams), so 100 take well under an hour. You can **Stop**, and carry on later: those already there are left alone.

To take them off your box again, press **Remove IPTV channels** under **IPTV channels**. It says how many first. Those
with a recording booked stay, as do recordings already made, and nothing in Dispatcharr changes.

The free list is run by a volunteer, not by the broadcasters, and channels in it can stop working. Check that you may use it.
Nothing you have in Dispatcharr is changed or removed.

If Tvheadend refuses the login, the page asks for an admin one, such as `admin`. It is used only for this.

Programmes show after Phoenix next reads the guide. If they stay away, pair the channel on the TV, under **Settings › EPG
settings › Channel mapping**.

### Your own IPTV source (Custom)

If you have an IPTV source already, open **IPTV channels** and choose **Custom**. Dispatcharr is not needed, and the steps are shorter:

1. **Your IPTV source:** the address of your playlist (M3U), or your Xtream server with its user and password; the
   address of its listings (XMLTV), which an Xtream server gives itself; how many streams your provider allows at once;
   and the relay's address. Press **Read the channels**.
2. **Their listings in the TV guide** are added for you.
3. **Add one channel** to your box. In a long playlist, search by name or group.
4. **Check it on the TV.**
5. **Add the rest:** tick the ones you want. Of more than 150, none are ticked to start with.

The relay keeps your playlist's address, with any login in it, on your own computer, and reads the playlist again every
few hours. Films and series in it are left out. A channel with no listings is only added if you tick **Include channels
with no listings**.

**No listings at all?** Leave that address empty. The channels play, the page says **Video only**, and it asks only whether
a channel plays. To add listings later, give their address in step 1.

Only one source is used at a time: to change to Dispatcharr, or back, go through its first steps again.

If you added IPTV channels to your box some other way, choose **None** for IPTV and add the address of their listings
under **TV Guide**, step 1. **None** means FetchTVWeb does not look after those channels.

### A Dispatcharr channel profile

Step 4 takes all your Dispatcharr channels. For only those of a profile, type its name there, such as `My TV`, and
press **Use it**: its listings and its channels are the ones then used.

To add channels in a terminal instead, see [the relay's guide](https://github.com/jinxo13/dispatcharr-tvheadend-relay#readme).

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
2. Open FetchTVWeb at the same address, and press the gear for the Setup page.
3. Open **Your box**, choose **Phoenix** and press **Find my box**.
4. Enter the Tvheadend username, usually `admin`, and its password. Press **Test connection**, then **Save**.
5. Check that a channel plays, then book your recordings and series and choose your favourites again.

That is all you need. If you also want them:

- **The remote control:** under **Your box** on the Setup page, press **Show a code on the TV** and type the code.
- **Artwork on the TV:** do [step 4](#4-put-the-guide-on-the-tv).
- **IPTV channels:** do [step 5](#5-add-iptv-channels) after that.

**To go back,** remove the Phoenix USB stick and restart the box. Then on the Setup page open **Your box**, choose **Fetch** and press **Save**: your
Fetch login is still there.

## If something goes wrong

First open the Setup page (the gear). It tests each part and says what is wrong. **Copy report** on its **Summary** gives a summary
with no addresses, names or keys, to send with a question.

**Which password?**

| It asks for | Use |
|---|---|
| FetchTVWeb's login page | The one shown in step 1. It is `WEB_PASSWORD` in the file `.env`. To change it, run `./setup.sh change` |
| Tvheadend, on the Setup page or when adding channels | The Tvheadend login made when Phoenix was installed |
| `root@192.168.1.20's password` | The one for Phoenix's `root` user, chosen when you set up Phoenix |
| PIN | The Fetch box's own |

**FetchTVWeb** (run commands in the `FetchTVWeb` folder)

| What you see | What to do |
|---|---|
| `Docker does not answer` | Start Docker. On Linux, check that you may use it, as the message says |
| `FetchTVWeb is already installed` | Use the folder it names |
| A wrong address or password | Run `./setup.sh change` |
| A wrong TMDB key | Enter it again under **Setup › Artwork** |
| `No box found` | Check that the box is on. If it is on another network, type that network and press **Search** |
| A box of the other type was found | Press the button to use it |
| `did not accept the login` | Fetch: check the activation code and PIN. Phoenix: use the Tvheadend login, not the one for `root` |
| No pictures | See the Setup page: it says so if the TMDB key is missing. Behind a reverse proxy, check that FetchTVWeb is on [both networks](setup.md#behind-a-reverse-proxy) |
| The guide's address does not open | Wait a few minutes. Then use the address under **TV Guide** on the Setup page: its port is not 5006 if that was in use |
| The command for the TV says `Permission denied` | It is the password for Phoenix's `root` user |
| The command for the TV says something else | Copy it again from the Setup page, all of it. If it still fails, your Phoenix may be too new for it |

**IPTV**

| What you see | What to do |
|---|---|
| The relay cannot be set up from here | In the `FetchTVWeb` folder run `./setup.sh`, then `./restart.sh`. A relay installed on its own needs updating, and the same `SETUP_TOKEN` in its `.env` |
| `Tvheadend refused the login` | Use a Tvheadend user with admin rights |
| Channels are not added while recording | Wait until the recording is over |
| A channel was not added | The page says why. Put that right in Dispatcharr, then add it again |
| A channel plays but has no listings | Phoenix picks up listings every 12 hours. Some channels have none. Or pair it on the TV, under **Channel mapping** |
| Listings, but no channel to watch | That is the other part: add the channels, on the Setup page under **IPTV channels** |
| Your own playlist: no video | Open the channel in another player. Check that the playlist's address still works, and that your provider's stream limit is not reached |
| Your own playlist: channels skipped, or no listings | The channel has no entry in your XMLTV file. Check its address opens, or tick **Include channels with no listings** |
| It cannot be checked with the saved login | Adding did not fail. Give an admin login under **IPTV channels** on the Setup page: it is used once, and not saved |

**Undoing things** These are separate, and none does another's work:

| To | Do |
|---|---|
| Stop setting up IPTV here | Choose **None** for IPTV. The channels stay on your box |
| Take the channels off the box | Press **Remove IPTV channels**. Those with a recording booked stay |
| Have your box's own guide again | Choose the **Standard** TV guide, then run the command it gives |
| Go back to Fetch | See [Moving from Fetch to Phoenix](#moving-from-fetch-to-phoenix), and Phoenix's own guide |

Choosing **Enhanced** again after Standard brings back your IPTV choice.

For anything else, run `docker compose logs --tail=100 fetchtvweb` in the `FetchTVWeb` folder.

## Updating

In the `FetchTVWeb` folder:

```sh
git pull
./restart.sh
```

Your settings are kept.

**From 2.2 or earlier,** run `./setup.sh` in place of `./restart.sh`, once. It keeps your settings, makes the key that lets
the Setup page set up the other parts, and starts the IPTV relay.
