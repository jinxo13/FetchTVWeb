# For scripts and developers

## Changing things from a script

The page talks to the server with plain HTTP, and so can a script that logs in first (`POST /login` with `password`, then
its cookie). Reading is a GET, such as `/boxes` or `/recordings`. Everything that changes something is one of these. What
POST and PUT need is sent as JSON; the page's own list is `www/js/api.js`.

| Request | What it does | Needs |
|---|---|---|
| `POST /bookings` | Books a programme, on the first box | `epg_program_id`, `program_id`, `epg_channel_id` |
| `DELETE /boxes/<box>/bookings/<program>` | Cancels a booking, or stops a recording | |
| `POST /series` | Records a series, on the first box | as a booking, and `series_link` |
| `DELETE /boxes/<box>/series?series_link=` | Stops recording a series | |
| `DELETE /boxes/<box>/recordings/<recording>` | Deletes a recording | |
| `DELETE /boxes/<box>/recordings?recording_ids=1,2` | Deletes several | |
| `PUT /boxes/<box>/recordings/<recording>/position` | How far it has been watched, in seconds | `position`, `duration` |
| `POST /boxes/<box>/keys` | Presses a key of the remote | `remote_key` |
| `PUT /boxes/<box>/channel` | Changes the channel | `channel_id` |
| `PUT /boxes/<box>/standby` | Standby, or awake | `standby`: true or false |
| `PUT /channels/<guide id>/favourite` | Makes a channel a favourite, or not | `favourite`: true or false |
| `PUT /channels/region` | Chooses the region, or none for automatic | `region` |
| `POST /channel_scan` | Starts a channel scan | `seconds`, `untested` (both optional) |
| `DELETE /channel_scan` | Stops it | |
| `DELETE /channel_scan/results` | Forgets what it found | |

`<box>` is the box's `terminal_id`, percent-encoded (`100|AA:BB` is `100%7CAA%3ABB`). Up to v2.1.3 these were GET requests
with other addresses, which no longer work.

## Where things are

`server/app.py` is what runs: it puts the app together and serves it. The rest of `server/`:

| Where | What is in it |
|---|---|
| `routes/` | What each address does, a file for each part of the page: logging in, boxes, the guide, recordings, watching, channels and settings |
| `backends/` | The two kinds of box. `base.py` lists what the app may ask of one; `fetch.py` and `phoenix.py` answer it |
| `streaming/` | Video from the box to the player |
| `scanning/` | Which of a box's channel ids work, and the channel scan |
| `storage/` | What is kept between runs |
| `services/` | Releases and programme pictures, asked of places other than the box |
| `security.py` | Logins, signed links, other sites, a reverse proxy |
| `connections.py` | Connecting to a box, and changing to another |
| `config.py`, `state.py` | Settings, and what changes while it runs |
| `replies.py` | How answers are written |

## Reading recordings from the box

The box's DLNA server has some quirks (tested on a Fetch Mighty): every answer starts with a
blank (null) transport stream packet, a recording that is still being made gets one more before
each block it sends, a request that does not start on a 188-byte packet boundary returns garbled
data, and the final partial packet is never sent although the size it reports counts it.
Broadcasts contain no null packets, so `server/streaming/box_reader.py` always asks for a range from a packet
boundary and drops the null packets, which gives the file's bytes exactly from any point.

## Authentication and health

FetchTVWeb generates its own client ID on first startup and reuses it for every Fetch login.
It stores the ID in `DATA_DIR/device-id` (`/data/device-id` in Docker). Keep the data volume across
rebuilds. Give each Web installation its own data directory, separate from FetchTV-PVR, so that
Fetch can distinguish the clients and one login does not disconnect another.

The server makes one login attempt at startup. On failure the UI shows an
error code and the API returns HTTP 503. Resolve the cause before restarting.
Recreate the container if the environment file changed. Do not configure an
automatic restart on unhealthy status. The image checks `/health` for a
successful login. This does not verify that a physical box is reachable.
