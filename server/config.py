"""Settings from .env, and the fixed numbers and names."""
import logging
import os
import secrets
from pathlib import Path

logger = logging.getLogger('fetchtvweb')  # one for the whole server: the log names the module anyway
# Signs logins and stream links; they last until the server restarts, unless it is set
SECRET_KEY = os.getenv('SECRET_KEY') or secrets.token_bytes(32)
ROOT = Path(__file__).resolve().parent.parent  # holds server/, www/ and, outside Docker, .env
BASE_DIR = ROOT / 'www'
LOGIN_PAGE = 'login.html'
# Logging in: WEB_PASSWORD from .env (not the Fetch PIN). Wrong passwords from one address, or from
# everywhere, lock logins for a while.
WEB_PASSWORD_MIN = 12
LOGIN_FAILURES_PER_ADDRESS = 5
LOGIN_FAILURES_IN_ALL = 20
LOGIN_LOCKOUT_SEC = 300
SESSION_DAYS = 30
# Stream links carry a signed token, because a cast device fetches the video without the browser's login
STREAM_TOKEN_SEC = 12 * 3600
# A recording that has only just started is not on the box's DLNA server for a few seconds (it answers 404). A player
# of its own asks once, so /ts waits for it this long.
READY_WAIT_SEC = 20
READY_POLL_SEC = 1.0
PLAYLIST_TYPE = 'audio/x-mpegurl'
TS_TYPE = 'video/mp2t'
# Watching in the browser: ffmpeg turns the box's MPEG transport stream into fragmented MP4
# (H.264 video and AAC audio), which every browser can play. H.264 video is copied as it is, other
# video (standard definition is often MPEG-2) is re-encoded, and the audio is always re-encoded.
FFMPEG = os.getenv('FFMPEG', 'ffmpeg')
FFPROBE = os.getenv('FFPROBE', 'ffprobe')


def whole_number(name: str, default: int, least: int) -> int:
    """A setting from .env. One that is not a whole number, or is less than `least`, is reported and not used."""
    given = os.getenv(name, '').strip()
    if not given:
        return default
    try:
        value = int(given)
    except ValueError:
        value = None
    if value is None or value < least:
        logger.error('%s must be a whole number, %d or more, not %r: using %d',
                                          name, least, given, default)
        return default
    return value
MAX_STREAMS = whole_number('MAX_STREAMS', 2, 1)
# Recordings and channels played as they are, in a player such as VLC
MAX_DIRECT_STREAMS = whole_number('MAX_DIRECT_STREAMS', 4, 1)
# How much of a channel is held on disk for a browser that has paused it, about two hours of HD. 0 holds nothing.
LIVE_BUFFER_BYTES = whole_number('LIVE_BUFFER_MB', 4096, 0) * 1024 * 1024
PROBE_TIMEOUT_SEC = 20
STREAM_CHUNK_SIZE = 64 * 1024
# How much of a recording or channel ffprobe is given when it cannot fetch it itself (it needs a login)
PROBE_SIZE = 2 * 1024 * 1024
MAX_ENCODED_HEIGHT = 720  # converted video is scaled down to this many lines
DECODER_THREADS = 4  # the CPUs the compose file gives the container; more only take memory
# Seeking starts a new stream before the server notices that the browser dropped the old one, so a new
# stream waits a little for a slot. Each stream holds a server thread while it plays: leave enough for the rest.
STREAM_WAIT_SEC = 5
SERVER_THREADS = MAX_STREAMS * 2 + MAX_DIRECT_STREAMS + 6
MAX_ID_LENGTH = 64
MIN_AD_BREAK_SEC = 20  # anything shorter that is marked is noise, such as the last second of a recording
