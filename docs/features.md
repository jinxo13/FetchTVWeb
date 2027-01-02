# What it does

## Overview
Works with a FetchTV box, or one upgraded to Phoenix (see [Phoenix boxes](#phoenix-boxes)). Connects to the box
allowing:
- Sending commands to a Fetch Box
- Recording free-to-air (FTA) programs
- Listing and deleting recordings, with the space used and left on the box
- Favourite channels (star them on the Channels tab or in the guide), to show only those in the guide and the channel list
- Watching recordings and "live" TV in the browser (no VLC needed), with seeking and casting, or in your own player (VLC, Media Player...)
- A TV guide that can pick out movies, series, news or sport, or one genre, and watch anything that is on now
- An **In progress** row on the Recordings screen, of what you are part way through: press a card to play it, or its cross to take it off. Each recording has a bar
  showing how far it has been watched
- A password login, separate from the Fetch PIN
- A **Setup** page (**Connect my box**, or the gear at the top), laid out as a settings screen: a summary of what is set
  up, and a menu of areas (your box, artwork, TV guide, IPTV channels, channel check). Each area has its choice (Phoenix or
  Fetch, artwork Enhanced or Standard, TV guide Enhanced, Standard or Custom, IPTV None, Dispatcharr or Custom; a Fetch box
  cannot change the guide or IPTV, and the Standard guide rules out IPTV) and what that needs: it takes the
  TMDB key, sets up the guide, connects Dispatcharr (or, for Custom, reads your own playlist or Xtream login),
  adds a free Australian source or your own, and adds the channels to a Phoenix box with progress and **Stop**. It tests each
  part, and gives a report with no addresses or keys

The box card shows each box's serial number and the UI and API versions it reports. The account
release lists the software and firmware advertised by Fetch at login. The
firmware running on a particular box may differ. The tuners shown for a Fetch box are worked out from
what it is recording and what the TV shows, as the box says only how many it has.

## Phoenix boxes

[PhoenixDVR](https://github.com/smd81734/PhoenixDVR) is a project by
[smd81734](https://github.com/smd81734) that turns a Fetch box into a recorder of your own. All credit for Phoenix
goes to its author; FetchTVWeb is a separate project that connects to it. See the PhoenixDVR repository to install it.

A box upgraded to Phoenix no longer answers Fetch's service; it runs
[Tvheadend](https://tvheadend.org/) on the home network instead. Press the gear in the top bar (**Setup**), choose
**Phoenix (Tvheadend)**, and:

1. **Find my box** searches the home network for Tvheadend servers, without sending a login. In Docker the app may
   not be on that network itself: it searches the one in `HOME_NETWORK` (set by `setup.sh`), else the one your browser is
   on, or one you type, such as `192.168.1.0/24`. The address (a private one only) and port (9981) can also be typed in.
2. Give a Tvheadend username and password. Phoenix's installer makes one, usually `admin` with the password chosen then. A user of its own, allowed to watch, record and use the web interface,
   is enough; it need not be an administrator, though an administrator is told more (free space, what the tuners are
   doing).
3. **Test connection** shows what that login can do; **Save** switches the app to the box without a restart.

The same page finds, tests and saves a Fetch box, and keeps both logins, so changing back is one choice and Save.
They are stored in `DATA_DIR/connection.json`, readable only by the app, and take the place of any `ACTIVATION_CODE`
and `PIN` in `.env`. One box is used at a time.

The guide, search, favourites, recording, series, recordings, the player and the Channels tab work as with a Fetch
box. What differs:

- **Watch live** plays the channel as the box receives it, without recording it.
- A series is recorded on the channel it was booked on, by its title.
- A [channel scan](#channels) opens each channel for a few seconds instead of making test recordings, so it takes
  minutes. A channel that does not answer is listed, and still offered.
- The box card shows the tuners in use and the latest Phoenix release (once paired, whether the box is up to date).
  It links to Phoenix's own page (Phoenix build 62 or later), as the flame does, and to Tvheadend's own pages, which
  ask for the Tvheadend login.
- The remote control, standby, "Now on the TV", the version installed, each tuner by itself (with the one the box
  keeps for its own screen) and the signal and quality on the Channels tab need the app to be paired once with the box's own web page (port 80, Phoenix build 62 or later): on the Setup page, press **Show a code on the TV** and type the
  code. Everything else works without it, and the card then has a channel to choose and watch in the browser instead.
  The box gives the signal and quality of tuners in use only, so channels get theirs as they, or others on the same
  frequency, are watched, recorded or scanned. The box's page cannot pause a recording the TV is playing, only stop it. The
  token the box gives is kept with the login; the box lists the app as `FetchTVWeb` under its paired devices, where it
  can be forgotten.
- **Skip ad** appears where `DATA_DIR/adbreaks/<recording id>.edl`, a marker file made by
  [Comskip](https://github.com/erikkaashoek/Comskip), lists the breaks. The app does not run Comskip itself.

## Watching in the browser

The play button on a recording, and the TV button on a box ("Watch live"), open a player.
`/stream` has ffmpeg (installed in the Docker image) convert the box's MPEG transport stream to
fragmented MP4 for the browser. Progressive H.264 video is copied. Anything else is deinterlaced and
re-encoded to H.264: MPEG-2, and interlaced H.264, which is what HD channels broadcast (1080i) and which
browsers cannot decode (Chrome stops with an error, Firefox after a few frames). HD is scaled down to 720
lines so that it converts faster than it plays. Audio becomes AAC. At most 2 streams run at once
(`MAX_STREAMS`; a seek waits up to 5 seconds for the stream it replaces to finish), and at most 4 more in
players of your own such as VLC (`MAX_DIRECT_STREAMS`); the compose file
lets the container use up to 4 CPUs (one HD stream needs about 1.5) and 2 GiB for transcoding. Set `FFMPEG` / `FFPROBE` to override
the binaries.

- **Interruptions**: if the connection drops, such as while FetchTVWeb restarts, what is already loaded plays on, and the
  player carries on from the same place once the server answers. Only damaged video is skipped past, a few seconds.
  A stream begins at a keyframe, so that picture and sound start together.
- **The player window**: the player opens in a window on the page, in the bottom right corner,
  and works the same in every browser. Drag its title bar to move it and its bottom right corner to
  resize it; it opens where you left it next time. The title bar has Cast, Maximise (fills the
  browser tab; double-clicking the title bar does the same) and Full screen, which shows only
  the picture while it plays: move the mouse, tap the picture or press a key for the title bar and controls, which go
  again after three seconds. Below the picture are the player's own controls (play/pause, skip, seek bar and volume),
  in place of the browser's, whose progress bar would only count from the last seek. Click the picture to play or pause and double-click it for full screen. Keys: Space plays
  and pauses, left and right arrows skip 30 seconds, M mutes, F toggles full screen and Escape
  closes the player, which stops playing. On a phone it fills the screen. Safari on an iPhone can
  only show the video itself full screen, with Apple's controls. The browser's picture-in-picture
  is turned off: its window could not seek through the recording.
- **Phoenix live channels** play directly from Tvheadend without booking a recording. For browser playback,
  FetchTVWeb sends video in fragments of up to half a second, and spends less time analysing an aerial
  channel before it starts. Changing channels takes a few seconds. These settings leave recordings and direct
  transport streams unchanged.
- **Live TV on a Fetch box** uses a recording. Watch Live records the current program on the
  box's channel (or joins one already recording) and plays that recording as it grows. A recording
  that Watch Live started is stopped and deleted when you close the player; tick "Keep this
  recording" to keep it. A recording that was already running or booked is never touched. The stream ends
  when the recording does (the box records about a minute past the end of the program), it does not
  carry on into the next program. If the box is already recording as many programs as it can
  (five in testing), the player says so straight away.
- **Pausing and fast forward**: pause a channel watched live on a Phoenix box and the server keeps what is
  broadcast meanwhile, on its disk until it is watched (up to 4 GB for each viewer, about two hours; set
  `LIVE_BUFFER_MB` to change that, 0 to keep nothing, or `TMPDIR` to keep it in another folder). The player then shows how far behind you are, with **Go live** and a fast forward
  button: 2, 4 or 8 times the speed (right arrow). Play goes back to normal speed (so does the left arrow). It also returns to normal speed once you have
  caught up. A recording that is still being made has the same fast forward button.
- **Watch live from the guide** opens the channel directly on Phoenix. On a Fetch box, the Watch live
  button in the guide and search results books that programme on the box's best id for its channel and plays
  the recording as it grows, the same way, without changing the channel on the TV. A booking or
  recording of it that was already there is used as it is and left alone.
- **Which video is played**: a recording lists many services, but only the recorded service's
  streams are present. The player picks the first service that has video, with its own first audio.
  A recording that has only just started may not be readable for a few seconds, the player retries.
- **Resume**: how far you have watched a recording is saved on the server, so playing it again in any browser
  offers to resume or start from the beginning. Nothing is kept for less than a minute in, or once the last two
  minutes are reached. It does not apply to your own player.
- **Seeking**: a finished recording has a seek bar under the video, with buttons to skip back and
  forward 30 seconds. The browser cannot seek in a stream that is converted as it plays, so the
  server starts a new one from the chosen time: it finds that time in the recording from the
  broadcast's clock (PCR) in a few small reads, to within a second, and reads the box's file
  exactly from there. Playback restarts in about a second, at the keyframe at or just before that
  time. A recording that is still being made (including Watch Live) plays from its start.
- **Cast**: the Cast button uses the browser's Remote Playback (Chromecast in Chrome/Edge,
  AirPlay in Safari; not Firefox). The cast device must reach this page, so open it using the
  server's LAN address, not localhost or an SSH tunnel. Casting to the Fetch box itself is not supported.

## Watching in your own player

The <i>open in your own player</i> button at the top right (an arrow leaving a box) switches between the page's
player and the computer's own: VLC, Media Player, whatever opens playlists. The choice is kept in the browser.
Switch it off again to use the page's player.

- **Recordings**: the play button opens a playlist (`.m3u`). Firefox asks which program to open it with (choose
  VLC, say, and tick *Always*); Chrome saves it, and *Always open files of this type* in its download menu makes it
  open straight away after that.
- **Stream link**: the link button next to each recording's play button (and *Stream link* in the small window
  for live TV) is the recording's address on the box itself (its DLNA address with `.mpg`, which also plays one
  still being recorded). It needs no login and never expires, but works only on your home network, and over plain
  http, so the player asks nothing about certificates. Right-click it and copy the link, or click it to copy, then
  paste it into VLC (*Media*, *Open Network Stream*, Ctrl+N). Nothing is downloaded. Seeking works: when a seek
  does not land on a 188-byte packet the box starts with part of one, and VLC finds the next packet itself.
  Copying with a click needs the page on https (or localhost); otherwise the link is shown to copy by hand. To keep
  the play button's playlists out of Downloads, set `browser.download.start_downloads_in_tmp_dir` to true in
  Firefox's `about:config`: files it opens in another program then go to its temporary folder, cleared when it
  closes.
- **Live TV waits for the box**: Watch live plays only once the box is writing the recording (usually 3 to 7
  seconds). A box that takes the booking but writes nothing for 20 seconds is reported, and the recording is
  stopped and deleted; restarting the box clears that.
- **Nothing is converted**: the playlist links to the recording as the box holds it (`/ts`), and the player
  plays the broadcast's MPEG-2 and interlaced HD itself. The app passes it through, so that the player can seek
  in a finished recording: the box garbles any byte range that does not start on a packet, and the app reads it
  exactly from any byte.
- **Live TV**: Watch live opens the recording as it grows, from its start. A small window stays on the page;
  close it when you have finished, which stops and deletes the recording (unless you tick *Keep this
  recording*), as closing the page's player does.
  A Phoenix box needs no recording: its channel opens in your player as it is broadcast, and nothing stays on the
  page. Pausing and catching up are then up to your player.
- **The link** carries a token valid for 12 hours, as the player has no login. It must reach this app: behind an
  HTTPS proxy with its own certificate authority, VLC asks whether to trust the certificate and Media Player may
  refuse it, so use the app's plain LAN address or a certificate your computer trusts.

## The guide

Above the guide grid, *Find a programme* picks out programmes by name, and two lists by type and genre.
The others are dimmed, channels with none are hidden, and the arrows step through those that are left.
The genres are Fetch's own (News, Drama, Comedy, Kids & Family, Special Interest, Sports and a few more).
Fetch does not say what is a movie or a documentary, so the type is worked out:

- **News** and **Sport**: by genre.
- **Series**: anything with a season, an episode number or an episode title.
- **Movies**: anything else of 75 minutes or more, except News, Special Interest and Music.
- **Other**: the rest. Documentaries are mostly in the Special Interest genre, with lifestyle and reality shows.

Each search result, and the programme dialog the guide grid opens (the same view, with the title in its header and
the details open), shows the box's channels the programme is on, with the picture each gives as a badge on its logo:
what a channel scan measured (1080i, 720p, 576i), or HD when the box lists the channel as HD and it was not
measured. The best picture is chosen to start with; click another logo to record on that one instead.

- **Watch live** while it is on, **Record** or **Cancel recording**, **Record series** or **Cancel series**.
  Cancelling asks first. Once something is booked, its channel stays highlighted and cannot be changed.
- **About the show** opens more of what TMDB says about it, when EPG-Art-Enhancer is set up (see
  [Programme pictures](#programme-pictures)).

### Pictures from a Phoenix box's guide

[Set Phoenix to use the enhanced guide](guide.md#4-put-the-guide-on-the-tv) to have them on the box too.

A Phoenix box keeps the pictures of its guide with its listings and recordings, and FetchTVWeb shows those first:
posters and wide stills, each in a frame of its own shape. It needs no setting. Where a programme has none, or it
does not load, the poster below is shown instead, and recordings grouped by show and series rules always use it.
An old recording's picture lasts as long as the box keeps it.

## Programme pictures

Optionally, the recordings (on each show's heading when grouped by show), and the scheduled and series recordings
show a poster of the show or movie, and what is on the TV (on Home), the guide's search results and a programme's
own view (opened to record it) a larger one. The pictures come from
[EPG-Art-Enhancer](https://github.com/jinxo13/epg-art-enhancer), which looks titles up on TMDB: it starts with Docker Compose
and needs only a TMDB key, given on the Setup page (see [Turn on pictures](guide.md#3-turn-on-pictures)). To use one you run elsewhere:

```dotenv
EPG_ART_ENHANCER_URL=http://192.168.1.10:5006
```

It works with a Fetch box and with Phoenix. FetchTVWeb fetches each picture from the enhancer and passes it on, so
the browser never needs to reach it, and a page served over HTTPS still shows them. When it does not answer,
FetchTVWeb stops asking it for a minute and the pages show no pictures until it is back. News and sport get no
picture. A title's first lookup waits for TMDB, so a long list fills in gradually the first time. Correct a wrong
match on the enhancer's `/artwork` page.

A programme's own view and a search result show, under the picture, the show's or movie's TMDB user score, its genres
and a link to TMDB: to the episode's page when TMDB has it (found by its title, else its description,
else its season and episode numbers), otherwise to the show or movie. **About the show** (or **movie**) opens the years, seasons, episodes and
network, or the year and length, the leading cast with their photos (each opens the actor's IMDb page), and what TMDB's overview adds to the guide's synopsis. All of it comes from the enhancer's
`/artwork/details` (the episode's page needs its `episode_link`). A recording's or search result's own picture is the episode's where TMDB has it
(`/artwork/still`). The show's or movie's wide picture stands behind each search result and recording, faded. Across the
top of a programme's own view is the episode's picture, else that wide one. Where there is neither, the page looks as it does without one. A recording and a show in the recordings have the same score, genres, facts and overview, with a
movie's overview behind **More from TMDB**. News and sport get none. A show in the recordings keeps the cast under **More from TMDB**. **Wrong match?**, under **About the show** (or
**More from TMDB**), searches TMDB and keeps the show or movie you choose (on the enhancer, through
its `/artwork` page's requests); the title's pictures and details are then fetched again, and TMDB's replace the
guide's own picture for it in this browser. This product uses the TMDB API but is not
endorsed or certified by TMDB.

## Channels

The box lists most channels several times: the same station from other transmitters and regions, and in SD and HD.
Only some of these ids are received where the box is. The guide, the channel list and booking show one id for each
channel, and the **Channels** tab shows which one and why. The channel list on the Home tab (*Change channel*) shows
only those, each with what is on it now, as the **Channels** tab does, whose play button watches a channel (on a Fetch box by recording what is on it, as
**Watch live** does); its Radio button lists the radio stations. Switch off *Hide duplicate channels* on the Channels tab to see them
all there, in the guide and in the channel list.

Without a scan the choice comes from the box's list: ids for your region first, then HD, then the lowest number. The
region is worked out from the channels; pick it on the Channels tab if the guess is wrong.

**Scan channels** checks which ids actually work. For each id it records a programme for 20 seconds, reads the
recording from the box (does the picture arrive, at what bit rate, with how many stream errors, and what picture:
1080i, 720p, 576i and so on, read from the video itself), then cancels and deletes that test recording. A box with 80 ids takes about an hour. The scan:

- waits whenever the box is recording, or is about to start a scheduled recording, so the tuners are free for those;
- only ever cancels or deletes the test recordings it made itself. If a programme is already being recorded for you,
  it reads that recording and leaves it alone;
- never changes the channel on the TV;
- can be stopped at any time. A stopped scan removes its test recording, and the ids tested so far are used. If the
  app stops mid-test, the next scan removes the leftover recording first.

After a scan, ids that failed are left out (the tab says why: the box refused it, nothing arrived, scrambled, no
guide), working ones are preferred over untested ones, and of those, clean streams, HD (720 lines or more as measured; the
box's own HD flag only when there is no scan), more lines, then newer codecs win. The Channels tab shows each
channel's measured picture as a badge; the box's HD flag is not shown, as it is often wrong.
*Forget the scan* goes back to choosing from the list. Programmes are booked on the chosen id too. A Phoenix box has
no regions and is scanned differently (see [Phoenix boxes](#phoenix-boxes)).

## Downloads

`/download` streams a recording from the box to the browser as an `.mpeg` file, exactly as the
box holds it. A finished recording's size is sent, so the browser shows progress, and if the box
stops sending part way the download carries on from where it stopped (up to 3 times) before
failing. Actions (record, cancel, delete, change channel, download) refuse requests that a browser
reports as coming from another website.
