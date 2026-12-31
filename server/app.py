import contextlib
import functools
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
import re
import secrets
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode

import flask
import requests
from dotenv import load_dotenv
from flask import Flask, Response, request, session, stream_with_context
from pyfetchtv.api.const.message_types import MessageType
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv import FetchTV, new_device_id
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters, RecordSeriesParameters
from waitress import serve
from werkzeug.exceptions import HTTPException

import app_release
import box_reader
import channel_scan
import channels
import connection
import discovery
import fetch_system
import phoenix
import phoenix_page
import picture_scan
import positions
import pvr_artwork
import tvheadend
from box_reader import BoxReadError
from live_buffer import LiveBuffer
from release_version import VERSION

MAX_FILENAME = 255
NO_SUCH_BOX = 'No such Box matching the provided terminal_id'
NO_BOX = 'No Box is available'
SWITCHING = 'The box is being changed. Try again in a moment.'
COULD_NOT_READ = 'Could not read %s: %s'
CANNOT_READ_BOX = 'The recording cannot be read from the box'
TOO_MANY_STREAMS = 'Too many streams are playing, close one and try again'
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
        logging.getLogger(__name__).error('%s must be a whole number, %d or more, not %r: using %d',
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
stream_slots = threading.BoundedSemaphore(MAX_STREAMS)
direct_slots = threading.BoundedSemaphore(MAX_DIRECT_STREAMS)
# Seeking starts a new stream before the server notices that the browser dropped the old one, so a new
# stream waits a little for a slot. Each stream holds a server thread while it plays: leave enough for the rest.
STREAM_WAIT_SEC = 5
SERVER_THREADS = MAX_STREAMS * 2 + MAX_DIRECT_STREAMS + 6
# A browser that can be trusted to tell (over HTTPS) says when a request was made by a page on another site. That must
# never change anything (any method but the safe ones), nor start one of these.
EXPENSIVE_ENDPOINTS = frozenset({'stream', 'stream_info', 'download', 'live', 'live_ts', 'live_info'})
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})
# These work with no box connected: they are how one is set up
SETTINGS_ENDPOINTS = frozenset({'get_settings', 'save_settings', 'test_settings', 'find_box', 'show_pairing_code',
                                'pair_box'})

MAX_ID_LENGTH = 64
MIN_AD_BREAK_SEC = 20  # anything shorter that is marked is noise, such as the last second of a recording

# Persistent Fetch identity and channel settings (DATA_DIR is /data in Docker)
DATA_DIR = Path(os.getenv('DATA_DIR', 'data'))
channel_settings: channels.ChannelSettings | None = None
box_address: tuple | None = None  # where the Fetch box is, when the Settings page says
scanner: channel_scan.ChannelScan | None = None
# Programme pictures from FetchTV-PVR (FETCHTV_PVR_URL in .env), or None for none
pictures: pvr_artwork.PvrArtwork | None = None

app = Flask(__name__)
# Logins last until the server restarts, unless SECRET_KEY is set
app.secret_key = os.getenv('SECRET_KEY') or secrets.token_bytes(32)
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.getenv('SECURE_COOKIES', '').lower() in ('1', 'true', 'yes'),
                  PERMANENT_SESSION_LIFETIME=timedelta(days=SESSION_DAYS))
fetchtv: FetchTV | None = None
startup_error = "NOT_STARTED"
switching = False  # while the Settings page changes the box: the connection comes and goes
release_check = app_release.ReleaseCheck(VERSION)


@app.get("/health")
def health():
    if not switching and fetchtv and fetchtv.is_connected:
        return {"status": "authenticated", "version": VERSION}
    return {"status": "unavailable", "error": "SWITCHING" if switching else startup_error, "version": VERSION}, 503


@app.get("/app_release")
def newest_app_release():
    return release_check.answer()


@app.before_request
def reject_cross_site_actions():
    changes = request.method not in SAFE_METHODS or request.endpoint in EXPENSIVE_ENDPOINTS
    if changes and request.headers.get('Sec-Fetch-Site') == 'cross-site':
        return __error_response('Cross-site requests are not allowed', 403)


class LoginGuard:
    """Counts wrong passwords, per address and in all, and refuses logins for a while after too many"""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.failures: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        now = self.clock()
        times = [t for t in self.failures.get(key, []) if now - t < LOGIN_LOCKOUT_SEC]
        self.failures[key] = times
        return times

    def locked(self, address: str) -> bool:
        with self.lock:
            return len(self._recent(address)) >= LOGIN_FAILURES_PER_ADDRESS or \
                len(self._recent('*')) >= LOGIN_FAILURES_IN_ALL

    def failed(self, address: str):
        with self.lock:
            for key in (address, '*'):
                self._recent(key).append(self.clock())

    def succeeded(self, address: str):
        with self.lock:
            self.failures.pop(address, None)


login_guard = LoginGuard()


def stream_token(terminal_id: str, recording_id: str, expires: int) -> str:
    message = f'{terminal_id}|{recording_id}|{expires}'.encode()
    key = app.secret_key
    key = key.encode() if isinstance(key, str) else key  # SECRET_KEY from .env is text
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def signed_stream_url(terminal_id: str, recording_id: str, path: str = 'stream') -> str:
    """A link to watch a recording that needs no login (a cast device or another player has none), for 12 hours.
    `path` is stream (converted for a browser) or ts (the recording itself, for a player such as VLC)."""
    expires = int(time.time()) + STREAM_TOKEN_SEC
    return path + '?' + urlencode({'terminal_id': terminal_id, 'recording_id': recording_id, 'expires': expires,
                                  'token': stream_token(terminal_id, recording_id, expires)})


def valid_stream_token(args) -> bool:
    try:
        expires = int(args.get('expires', ''))
    except ValueError:
        return False
    expected = stream_token(args.get('terminal_id', ''), args.get('recording_id', ''), expires)
    return expires >= time.time() and hmac.compare_digest(expected, args.get('token', ''))


def valid_live_token(args) -> bool:
    """As valid_stream_token, for a link to a live channel"""
    return valid_stream_token({**args.to_dict(), 'recording_id': 'live-' + args.get('channel_id', '')})


def public_request() -> bool:
    """The login page and what it needs, and the health check, are open to everyone"""
    if request.endpoint in (None, 'health', 'login', 'login_page', 'static'):
        return True
    if request.endpoint == 'serve_static':
        filename = (request.view_args or {}).get('filename', '')
        return not filename.endswith('.html')
    return False


@app.before_request
def require_user():
    if public_request() or session.get('user'):
        return None
    if request.endpoint in ('stream', 'transport_stream') and valid_stream_token(request.args):
        return None
    if request.endpoint in ('live', 'live_ts') and valid_live_token(request.args):
        return None
    if request.endpoint in ('serve_static', 'home'):
        return flask.redirect('login')
    return __error_response('Log in first', 401)


@app.get('/')
def home():
    return flask.redirect('index.html')


@app.get('/login')
def login_page():
    page = flask.send_from_directory(BASE_DIR, LOGIN_PAGE)
    page.headers['Cache-Control'] = 'no-store'
    return page


@app.post('/login')
def login():
    address = request.remote_addr or ''
    if login_guard.locked(address):
        logger.warning('Login refused from %s: too many wrong passwords', address)
        return flask.redirect('login?error=locked', 303)
    password = os.getenv('WEB_PASSWORD') or ''
    if not password:
        logger.error('Login refused: WEB_PASSWORD is not set in .env')
        return flask.redirect('login?error=unset', 303)
    given = request.form.get('password', '')
    if not hmac.compare_digest(given.encode(), password.encode()):
        login_guard.failed(address)
        logger.warning('Wrong password from %s', address)
        return flask.redirect('login?error=password', 303)
    login_guard.succeeded(address)
    session.clear()
    session['user'] = True
    session.permanent = True
    return flask.redirect('index.html', 303)


@app.post('/logout')
def logout():
    session.clear()
    return flask.redirect('login', 303)


@app.before_request
def require_login():
    if request.endpoint not in (None, "health", "serve_static", "static", "login", "login_page", "logout", "home",
                                "newest_app_release"):
        flask.g.fetchtv = fetchtv
        if request.endpoint in SETTINGS_ENDPOINTS:
            return None
        if switching:
            return __error_response(SWITCHING, 503)
        if not fetchtv or not fetchtv.is_connected:
            return health()
    return None


@app.errorhandler(Exception)
def failed(err: Exception):
    """A request that fails because the box was changed while it was being answered is to be tried again"""
    if isinstance(err, HTTPException):
        return err
    if flask.g.get('fetchtv') is not fetchtv and request.endpoint not in SETTINGS_ENDPOINTS:
        logger.warning('%s failed as the box was changed: %r', request.path, err)
        return __error_response(SWITCHING, 503)
    raise err


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s.%(msecs)03d %(levelname)s %(module)s - %(funcName)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)
# logger.setLevel('INFO')


def create_valid_filename(filename):
    result = filename.strip()
    # Remove special characters
    for c in '<>:"/\\|?*':
        result = result.replace(c, '')
    # Remove whitespace
    for c in '\t ':
        result = result.replace(c, '_')
    return result[:MAX_FILENAME]


def __error_response(err: str, status_code: int):
    response = flask.jsonify({'error': err})
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.status_code = status_code
    logger.warning('Bad request: %s', err)
    return response


def __system():
    """What answers the questions that differ between the kinds of box, for the one connected"""
    if isinstance(fetchtv, phoenix.PhoenixClient):
        return fetchtv
    return fetch_system.FetchSystem(fetchtv, box_address)


def __not_sent():
    return __error_response(*__system().not_sent())


def __valid_response(vals):
    response = flask.jsonify(vals)
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.status_code = 200
    return response


def __int_arg(name: str, default=None):
    """An integer query parameter, or None when it is not a valid integer"""
    try:
        return int(request.args.get(name, default=default))
    except (TypeError, ValueError):
        return None


def __posted() -> dict | None:
    """The JSON sent. Requiring JSON means another site's page cannot send it without asking first."""
    given = request.get_json(silent=True) if request.is_json else None
    return given if isinstance(given, dict) else None


def __sent(*names: str) -> list[str]:
    """These values from the JSON sent, as text: true and false for yes and no, '' for one that was not sent"""
    given = __posted() or {}
    return [str(value).lower() if isinstance(value, bool) else '' if value is None else str(value)
            for value in map(given.get, names)]


def __first_box():
    boxes = list(fetchtv.get_boxes().values())
    return boxes[0] if boxes else None


@app.get('/messages')
def messages():
    """The messages published after sequence number `after` (without it, all that are kept: the newest 100).
    Each has a sequence one more than the one before; numbering starts again at 1 when the app restarts."""
    after = __int_arg('after', 0)
    if after is None:
        return __error_response('after must be a number', 400)
    kept = fetchtv.messages
    if after > max((v.sequence for v in kept), default=0):
        after = 0  # the numbering began again (the app restarted): all of them, so the page sees the gap
    result = [v.to_dict() for v in kept if v.sequence > after]
    return __valid_response(result)


@app.get("/boxes")
def boxes():
    result = {}
    account = fetchtv.account
    release = {}
    if account:
        release = {key: value for key, value in (
            ("software_version", account.software_version),
            ("firmware_version", account.firmware_version),
        ) if value}
    for box in fetchtv.get_boxes().values():
        data = dict(box.to_dict(), **__system().about(box))
        serial, separator, _ = box.terminal_id.partition('|')  # a terminal id is "serial|MAC address"
        if separator and serial:
            data["serial_number"] = serial
        if release:
            data["account_release"] = release
        silent_for = __system().silent_for(box.terminal_id)
        if silent_for is not None:
            data["silent_for"] = silent_for
        result[box.terminal_id] = data
    return __valid_response(result)


@app.get("/epg")
def epg():
    for_date = request.args.get('for_date', default='') or datetime.now()
    if isinstance(for_date, str):
        try:
            for_date = datetime.fromisoformat(for_date)
        except ValueError:
            return __error_response('for_date must be an ISO date, e.g. 2026-12-17T18:00:00', 400)
    my_epg = fetchtv.get_epg(for_date)
    results = []
    epg_channels = sorted(fetchtv.epg_channels.values(), key=lambda x: x.name)
    for epg_channel in epg_channels:
        if str(epg_channel.id) not in my_epg:
            continue
        results.append({
            'channel': epg_channel.to_dict(),
            'regionIds': epg_channel.regions,
            'regions': [region.to_dict() for region in fetchtv.epg_regions.values()
                        if int(region.id) in epg_channel.regions],
            'programs': [{**prog.to_dict(), 'epg_channel_id': str(epg_channel.id)}
                         for prog in my_epg[str(epg_channel.id)]]
        })
    return __valid_response(results)


@app.get("/on_now")
def on_now():
    """What is on each guide channel now: {guide channel id: programme}. Channels with nothing on are left out."""
    now_msec = int(time.time() * 1000)
    result = {}
    for epg_id, programs in fetchtv.get_epg(datetime.now()).items():
        current = next((p for p in programs if p.start <= now_msec < p.end), None)
        if current:
            result[str(epg_id)] = {**current.to_dict(), 'epg_channel_id': str(epg_id)}
    return __valid_response(result)


@app.get("/epg_regions")
def epg_regions():
    result = [region.to_dict() for region in fetchtv.epg_regions.values()]
    return __valid_response(result)


@app.get("/current_program")
def current_program():
    box_id = request.args.get('box_id', default='')
    if not box_id:
        return __error_response('box_id is a mandatory parameter', 400)
    response = flask.jsonify({})
    response.headers.add('Access-Control-Allow-Origin', '*')
    my_boxes = [box for box in fetchtv.get_boxes().values() if box.terminal_id == box_id]
    if len(my_boxes) == 0:
        return response
    box = my_boxes[0]
    result = box.get_current_program()
    return __valid_response(result.to_dict() if result else {})


@app.get("/find_program")
def find_program():
    program_name = request.args.get('name', default='')
    if not program_name:
        return __error_response('name is a mandatory parameter', 400)
    response = flask.jsonify({})
    response.headers.add('Access-Control-Allow-Origin', '*')
    matches = fetchtv.find_program(program_name)
    for match in matches:
        match['program'] = match['program'].to_dict()
    return __valid_response(matches if matches else {})


@app.get('/<path:filename>')
def serve_static(filename):
    # send_from_directory refuses paths that escape the directory (404) and unknown files (404)
    return flask.send_from_directory(BASE_DIR, filename)


@app.post("/boxes/<terminal_id>/keys")
def send_remote_key(terminal_id: str):
    remote_key, = __sent('remote_key')
    if not remote_key:
        return __error_response('remote_key is needed', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    if remote_key not in {item.name for item in RemoteKey}:
        return __error_response('Remote key is not recognised', 422)
    if remote_key == RemoteKey.Record.name:
        program = box.get_current_program()
        if not program:
            return __error_response('There is no current program to record', 422)
        sent = box.record_program(RecordProgramParameters(
            channel_id=box.state.channel_id,
            program_id=program.program_id,
            epg_program_id=program.epg_program_id))
    else:
        sent = box.send_key(RemoteKey[remote_key])
    if not sent:
        return __not_sent()
    return __valid_response({'result': 'key sent'})


# How long to wait for the box to say whether it is in standby, and when to ask again after the power key
STANDBY_ANSWER_SEC = 5.0
STANDBY_RECHECK_SEC = (3.0, 10.0)
# How often each box's standby flag, idle flag and play state are looked at, to log changes. Only what pyfetchtv
# already holds is read: nothing is sent to the box.
BOX_STATE_LOG_SEC = 5.0


def __newest_sequence() -> int:
    """The sequence number of the newest message published, 0 if there is none"""
    return max((m.sequence for m in fetchtv.messages), default=0)


def __state_arrived(terminal_id: str, after: int, timeout: float) -> bool:
    """Waits for the box's whole state: a BOX message for it (BOX_FOUND, which pyfetchtv publishes once it has
    taken the state in, updating the same box) newer than sequence `after`. False if none comes in time."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if any(m.sequence > after and m.group == MessageType.BOX and m.terminal_id == terminal_id
               for m in fetchtv.messages):
            return True
        time.sleep(0.1)
    return False


def power_state(box) -> str:
    """What a box says about being asleep, for the log: its standby and idle flags and its play state"""
    play_state = getattr(box.state, 'play_state', None)
    play_state = getattr(play_state, 'name', play_state)
    return f'standby={bool(box.is_in_standby)} idle={bool(box.is_idle)} play_state={play_state}'


class BoxStateLog:
    """Logs a box's power_state whenever it changes.

    A box has been seen asleep while saying it was not in standby (play state IDLE), so these values are logged
    to learn which of them tells that it is asleep.
    """

    def __init__(self):
        self.seen: dict[str, str] = {}

    def check(self, boxes) -> None:
        for box in boxes:
            state = power_state(box)
            if self.seen.get(box.terminal_id) != state:
                self.seen[box.terminal_id] = state
                logger.info('Box %s: %s', box.label or box.terminal_id, state)

    def watch(self, get_boxes, interval: float = BOX_STATE_LOG_SEC,
              stop: threading.Event | None = None) -> threading.Thread:
        """Checks the boxes every interval seconds, in a daemon thread, until stop is set"""
        stop = stop or threading.Event()

        def run():
            while not stop.is_set():
                try:
                    self.check(list(get_boxes().values()))
                except Exception:  # a box being replaced as it is read: try again next time
                    logger.exception('Could not read the boxes\' state')
                stop.wait(interval)
        thread = threading.Thread(target=run, name='box-state-log', daemon=True)
        thread.start()
        return thread


def __ask_state_later(terminal_id: str) -> None:
    """Asks the box for its state again a little later, so pages learn that it went to standby or woke"""
    def ask():
        box = fetchtv.get_box(terminal_id)
        if box is not None:
            box.is_alive()
    for delay in STANDBY_RECHECK_SEC:
        timer = threading.Timer(delay, ask)
        timer.daemon = True
        timer.start()


@app.put("/boxes/<terminal_id>/standby")
def set_standby(terminal_id: str):
    """Puts the box in standby (standby=true) or wakes it (standby=false).

    The box only has a power key, which toggles. So it is asked whether it is in standby first, and the key is
    pressed only when it is not already as asked: it can never be toggled the wrong way by a stale state.
    """
    standby, = __sent('standby')
    if standby not in ('true', 'false'):
        return __error_response('standby (true or false) is needed', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    want = standby == 'true'
    after = __newest_sequence()
    if not box.is_alive():
        return __not_sent()
    if not __state_arrived(terminal_id, after, STANDBY_ANSWER_SEC):
        return __error_response('The box did not say whether it is in standby. Try again.', 504)
    logger.info('%s asked; the box says %s', 'Standby' if want else 'Wake', power_state(box))
    if bool(box.is_in_standby) == want:
        return __valid_response({'result': 'unchanged', 'standby': want})
    if not box.send_key(RemoteKey.Power):
        return __not_sent()
    __ask_state_later(terminal_id)
    return __valid_response({'result': 'key sent', 'standby': want})


@app.get("/dvb_channels")
def dvb_channels():
    result = {}
    for box in fetchtv.get_boxes().values():
        result = {k: v.to_dict() for k, v in box.dvb_channels.items()}
        break
    response = Response(
        response=json.dumps(result),
        status=200,
        mimetype='application/json'
    )
    response.headers.add('Access-Control-Allow-Origin', '*')
    return response


@app.put("/boxes/<terminal_id>/channel")
def change_channel(terminal_id: str):
    channel_id, = __sent('channel_id')
    if not channel_id:
        return __error_response('channel_id is needed', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    if not box.play_channel(channel_id):
        return __not_sent()
    return __valid_response({'result': 'channel changed'})


@app.delete("/boxes/<terminal_id>/bookings/<program_id>")
def cancel_recording(terminal_id: str, program_id: str):
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    if not box.cancel_recording(program_id):
        return __not_sent()
    return __valid_response({'result': 'recording cancelled'})


@app.delete("/boxes/<terminal_id>/series")
def cancel_series(terminal_id: str):
    program_id = request.args.get('program_id', default='')
    series_link = request.args.get('series_link', default='')
    if not series_link:
        return __error_response('series_link is needed', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    if not box.cancel_series(program_id, series_link):
        return __not_sent()
    return __valid_response({'result': 'series cancelled'})


@app.post("/series")
def record_series():
    """Records a series, on the first box"""
    program_id, series_link, epg_program_id, epg_channel_id = __sent(
        'program_id', 'series_link', 'epg_program_id', 'epg_channel_id')
    if not series_link or not program_id or not epg_program_id:
        return __error_response('series_link, program_id, epg_program_id are mandatory parameters', 400)
    box = __first_box()
    if not box:
        return __error_response(NO_BOX, 422)

    channel_id = __channel_for(box, epg_channel_id)
    if channel_id is None:
        return __error_response('Unable to determine channel for epg_channel_id: ' + epg_channel_id, 422)
    if not box.record_series(
            RecordSeriesParameters(
                series_link=series_link,
                channel_id=channel_id,
                epg_program_id=epg_program_id,
                program_id=program_id)):
        return __not_sent()
    return __valid_response({'result': 'series linked'})


@app.post("/bookings")
def record_program():
    """Books a programme, on the first box"""
    epg_program_id, program_id, epg_channel_id = __sent('epg_program_id', 'program_id', 'epg_channel_id')
    if not epg_channel_id or not epg_program_id or not program_id:
        return __error_response('epg_channel_id, epg_program_id and program_id are mandatory parameters', 400)
    box = __first_box()
    if not box:
        return __error_response(NO_BOX, 422)
    channel_id = __channel_for(box, epg_channel_id)
    if channel_id is None:
        return __error_response('Unable to determine channel for epg_channel_id: ' + epg_channel_id, 422)
    if not box.record_program(RecordProgramParameters(
            channel_id=channel_id,
            program_id=program_id,
            epg_program_id=epg_program_id)):
        return __not_sent()
    return __valid_response({'result': 'program recording'})


@app.delete("/boxes/<terminal_id>/recordings/<recording_id>")
def delete_recording(terminal_id: str, recording_id: str):
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    if not recording_id.isdigit():
        return __error_response('recording_id must be a number', 400)
    if not box.delete_recordings([int(recording_id)]):
        return __not_sent()
    return __valid_response({'result': 'recording deleted'})


# The most recordings one request may delete (a long-running series can have a few hundred)
MAX_DELETE = 1000


@app.delete("/boxes/<terminal_id>/recordings")
def delete_recordings(terminal_id: str):
    """Deletes several recordings on one box at once: recording_ids is a comma-separated list"""
    ids = [part.strip() for part in request.args.get('recording_ids', default='').split(',') if part.strip()]
    if not ids:
        return __error_response('recording_ids is needed', 400)
    if not all(part.isdigit() for part in ids):
        return __error_response('recording_ids must be numbers', 400)
    if len(ids) > MAX_DELETE:
        return __error_response(f'At most {MAX_DELETE} recordings can be deleted at once', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response(NO_SUCH_BOX, 422)
    recording_ids = list(dict.fromkeys(int(part) for part in ids))
    if not box.delete_recordings(recording_ids):
        return __not_sent()
    return __valid_response({'result': 'recordings deleted', 'count': len(recording_ids)})


def tail(text, size: int = 600) -> str:
    """The end of a tool's error output, for the log"""
    return text[-size:].decode('utf-8', 'replace').strip() if isinstance(text, bytes) else ''


def pick_streams(info: dict) -> dict | None:
    """Choose what to play from ffprobe's description of a recording.

    A recording is an MPEG transport stream that can list several services (programs). The first
    service that has video is played, using its own video and audio, so that another service's
    audio can never be mixed in. Returns {'codec', 'video', 'audio', 'services', 'progressive', 'height'}
    or None if there is no video. `audio` is None when the service has none, `services` counts services
    with video, `progressive` is True only when ffprobe says the picture is not interlaced.
    """
    groups = [program.get('streams') or [] for program in info.get('programs') or []]
    if not any(groups):
        groups = [info.get('streams') or []]
    playable = [g for g in groups if any(st.get('codec_type') == 'video' for st in g)]
    if not playable:
        return None
    video = next(st for st in playable[0] if st.get('codec_type') == 'video')
    audio = next((st for st in playable[0] if st.get('codec_type') == 'audio'), None)
    return {'codec': video.get('codec_name'), 'video': video['index'],
            'audio': audio['index'] if audio else None, 'services': len(playable),
            'progressive': video.get('field_order') == 'progressive', 'height': video.get('height')}


def probe_streams(url: str, data: bytes | None = None) -> dict | None:
    """What to play from a recording (see pick_streams), or None if it cannot be read yet. `data` is the start of
    it, for ffprobe to read instead of fetching `url`: so the login a Phoenix box asks for is never on its
    command line."""
    if data is None and isinstance(url, box_reader.LoginUrl):
        data = box_reader.read_block(url, 0, PROBE_SIZE)
    source = ['-protocol_whitelist', 'http,tcp', '-seekable', '0'] if data is None else \
        ['-protocol_whitelist', 'pipe', '-f', 'mpegts']
    command = [FFPROBE, '-v', 'error', *source, '-show_programs', '-show_streams', '-of', 'json',
               url if data is None else 'pipe:0']
    result = None
    try:
        result = subprocess.run(command, input=data, capture_output=True, timeout=PROBE_TIMEOUT_SEC)
        chosen = pick_streams(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as err:
        detail = tail(getattr(result, 'stderr', b'')) or err
        logger.warning('ffprobe could not read %s: %s', url, detail)
        return None
    if not chosen:
        logger.warning('ffprobe found no video in %s: %s', url, tail(result.stderr))
    if chosen and chosen['services'] > 1:
        logger.warning('%s has %d services with video, playing the first', url, chosen['services'])
    return chosen


def ffmpeg_command(chosen: dict) -> list:
    """Ffmpeg reading the recording's transport stream on its input and writing MP4 to its output.

    Progressive H.264 is copied. Anything else is converted to progressive H.264: MPEG-2, and also interlaced
    H.264 (HD broadcasts are 1080i), which browsers cannot decode (Chrome stops with a decode error, Firefox
    after a few frames). To keep up on a couple of CPUs, a picture taller than 720 lines is scaled down to 720.
    """
    command = [FFMPEG, '-v', 'warning', '-protocol_whitelist', 'pipe', '-f', 'mpegts', '-i', 'pipe:0',
               '-map', f"0:{chosen['video']}"]
    if chosen.get('audio') is not None:
        command += ['-map', f"0:{chosen['audio']}"]
    if chosen.get('codec') == 'h264' and chosen.get('progressive'):
        command += ['-c:v', 'copy']
    else:
        height = chosen.get('height') or 0
        large = height > MAX_ENCODED_HEIGHT
        filters = 'yadif=0:-1:1' + (f',scale=-2:{MAX_ENCODED_HEIGHT}' if large else '')
        command += ['-c:v', 'libx264', '-preset', 'superfast' if large or not height else 'veryfast', '-crf', '23',
                    '-pix_fmt', 'yuv420p', '-vf', filters, '-g', '50']
    command += ['-c:a', 'aac', '-ac', '2', '-b:a', '128k',
                '-movflags', 'frag_keyframe+empty_moov+default_base_moof', '-flush_packets', '1',
                '-f', 'mp4', 'pipe:1']
    return command


def release_once(release):
    """Wrap `release` so that calling it more than once has no further effect"""
    lock = threading.Lock()
    released = []

    def once():
        with lock:
            if released:
                return
            released.append(True)
        release()
    return once


def feed(source, pipe):
    """Copy the recording into ffmpeg. Ends when the recording does or ffmpeg stops."""
    try:
        for data in source:
            pipe.write(data)
    except (BrokenPipeError, ValueError):
        pass  # ffmpeg was stopped: the browser went away
    except (BoxReadError, OSError) as err:  # requests' errors are OSErrors
        logger.warning('Reading the recording from the box failed: %s', err)
    finally:
        close = getattr(source, 'close', None)
        if close:
            close()
        with contextlib.suppress(OSError):
            pipe.close()


def fill(held: LiveBuffer, output):
    """Copy ffmpeg's output into the buffer as it is made, however slowly the browser reads it"""
    try:
        while chunk := output.read(STREAM_CHUNK_SIZE):
            if not held.write(chunk):
                return
    except (OSError, ValueError) as err:  # the disk is full, say
        logger.warning('Holding the channel for the browser failed: %s', err)
    finally:
        held.finish()


def run_ffmpeg(command: list, release, source=(), held: LiveBuffer | None = None):
    """Yield ffmpeg's output, feeding it `source` (the recording's bytes) from another thread.
    Ffmpeg is stopped when the browser goes away or the stream ends. With `held`, ffmpeg does not wait for the
    browser: what it has not read yet is kept there."""
    errors = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
    threading.Thread(target=feed, args=(source, process.stdin), daemon=True).start()
    filler = None
    if held:
        filler = threading.Thread(target=fill, args=(held, process.stdout), daemon=True)
        filler.start()
    output = held or process.stdout
    sent = 0
    try:
        while True:
            chunk = output.read(STREAM_CHUNK_SIZE)
            if not chunk:
                return
            sent += len(chunk)
            yield chunk
    finally:
        process.kill()
        process.wait()
        if filler:
            held.close()
            filler.join()
        process.stdout.close()
        try:
            errors.seek(0)
            message = tail(errors.read())
            if message and not sent:
                logger.warning('ffmpeg produced no video: %s', message)
        finally:
            errors.close()
            release()


def __file_url(recording) -> str:
    """Where to read a recording's file from"""
    return __system().file_url(recording)


def __box_url(url: str) -> str:
    return __system().moved(url)


def __recording_arg():
    """The recording named by terminal_id and recording_id, or an error response"""
    terminal_id = request.args.get('terminal_id', default='')
    recording_id = request.args.get('recording_id', default='')
    if not recording_id or not terminal_id:
        return None, __error_response('recording_id and terminal_id are mandatory parameters', 400)
    return __recording(terminal_id, recording_id)


def __recording(terminal_id: str, recording_id: str):
    """A box's recording, or an error response"""
    box = fetchtv.get_box(terminal_id)
    if not box:
        return None, __error_response(NO_SUCH_BOX, 422)
    if not recording_id.isdigit():
        return None, __error_response('recording_id must be a number', 400)
    recording = box.recordings.items.get(int(recording_id))
    if not recording:
        return None, __error_response('Recording not found', 422)
    return recording, None


@app.get("/stream_info")
def stream_info():
    """How long a recording is and whether it can be played from any point, and a link to play it with
    (which also works for a cast device). A recording that is still being made plays from the start."""
    recording, error = __recording_arg()
    if error:
        return error
    try:
        timeline = box_reader.timeline(__file_url(recording))
    except (requests.RequestException, BoxReadError) as err:
        logger.warning(COULD_NOT_READ, __file_url(recording), err)
        return __error_response(CANNOT_READ_BOX, 502)
    return __valid_response({
        'url': signed_stream_url(request.args['terminal_id'], request.args['recording_id']),
        # the recording straight from the box, for a player of its own such as VLC: on the home network only, no
        # login and no expiry; .mpg plays one that is still being recorded too (see __file_url)
        # a Phoenix box asks for a login, so there the link is the app's own
        'box_url': request.host_url + signed_stream_url(request.args['terminal_id'], request.args['recording_id'], 'ts')
        if isinstance(__file_url(recording), box_reader.LoginUrl) else __file_url(recording),
        'duration': round(timeline.duration, 1) if timeline else None,
        'seekable': timeline is not None,
        'breaks': __ad_breaks(recording),
        'resume': positions.get(__positions_file(), __position_key(
            request.args['terminal_id'], request.args['recording_id'])),
    })


def __positions_file() -> Path:
    return DATA_DIR / 'positions.json'


def __position_key(terminal_id: str, recording_id: str) -> str:
    return f"{terminal_id}/{recording_id}"


@app.put("/boxes/<terminal_id>/recordings/<recording_id>/position")
def save_position(terminal_id: str, recording_id: str):
    """How far a recording has been watched"""
    _, error = __recording(terminal_id, recording_id)
    if error:
        return error
    try:
        position, duration = map(float, __sent('position', 'duration'))
    except ValueError:
        position = duration = math.nan
    if not (math.isfinite(position) and math.isfinite(duration) and position >= 0):
        return __error_response('position and duration must be numbers of seconds', 400)
    try:
        positions.save(__positions_file(), __position_key(terminal_id, recording_id), position, duration)
    except OSError as err:
        logger.warning('Could not save %s: %s', __positions_file(), err)
        return __error_response('The position could not be saved', 500)
    return __valid_response({})


def __ad_breaks(recording):
    """The advertisement breaks in a recording as [start, end] in seconds, from the marker file Comskip made for
    it (DATA_DIR/adbreaks/<recording id>.edl), if there is one. A line is "start end type"."""
    path = DATA_DIR / 'adbreaks' / f'{int(recording.id)}.edl'
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except FileNotFoundError:
        return []
    except OSError as err:
        logger.warning('Could not read %s: %s', path, err)
        return []
    breaks = []
    for line in lines:
        try:
            start, end = (float(value) for value in line.split()[:2])
        except ValueError:
            continue
        if math.isfinite(end) and 0 <= start <= end - MIN_AD_BREAK_SEC:
            breaks.append([start, end])
    return sorted(breaks)


def __start_arg():
    """The start= time in seconds (0 if not given), or None if it is not a valid time"""
    try:
        start = float(request.args.get('start', '0') or 0)
    except ValueError:
        return None
    return start if math.isfinite(start) and start >= 0 else None


@app.get("/stream")
def stream():
    """Play a recording in a browser, from the start or from start= seconds into it. A recording that
    is still being recorded can be played too (from the start), which is how live TV works: record the
    current program and watch the recording."""
    recording, error = __recording_arg()
    if error:
        return error
    start = __start_arg()
    if start is None:
        return __error_response('start must be a number of seconds', 400)
    if not shutil.which(FFMPEG):
        return __error_response('Watching in the browser needs ffmpeg, which is not installed', 501)
    if not stream_slots.acquire(timeout=STREAM_WAIT_SEC):
        return __error_response(TOO_MANY_STREAMS, 429)
    release = release_once(stream_slots.release)
    try:
        chosen = probe_streams(__file_url(recording))
        if not chosen:
            # Typical for a recording that has only just started: the box has no data to show yet
            release()
            return __error_response('The recording cannot be read from the box yet', 502)
        offset = 0
        if start:
            timeline = box_reader.timeline(__file_url(recording))
            offset = timeline.offset_for(start) if timeline else 0
        _, source = box_reader.open_recording(__file_url(recording), offset)
        command = ffmpeg_command(chosen)
        response = Response(stream_with_context(run_ffmpeg(command, release, source)), mimetype='video/mp4')
    except (requests.RequestException, BoxReadError) as err:
        release()
        logger.warning(COULD_NOT_READ, __file_url(recording), err)
        return __error_response(CANNOT_READ_BOX, 502)
    except BaseException:
        release()
        raise
    # A generator that was never started cannot release the slot itself
    response.call_on_close(release)
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.get("/logo")
def logo():
    """A Phoenix box's channel logo: the box asks for a login, so it comes through the app"""
    channel_id = __int_arg('channel_id')
    picture = __system().logo(channel_id)
    if not picture:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    return Response(picture[0], mimetype=picture[1], headers={
        'Cache-Control': 'private, max-age=86400', 'X-Content-Type-Options': 'nosniff',
        # nothing in a picture may run, even opened on its own
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


def __live_channel():
    """(address of the channel named by channel_id, None), or (None, an error response)"""
    channel_id = __int_arg('channel_id')
    url = None if channel_id is None else __system().live_url(channel_id)
    if url is None:
        return None, __error_response('No such channel to watch live', 422)
    return url, None


def __live_link(path: str) -> str:
    """A link to the channel named by channel_id that needs no login"""
    channel_id = request.args['channel_id']
    terminal_id = __system().terminal_id
    expires = int(time.time()) + STREAM_TOKEN_SEC
    return path + '?' + urlencode({'terminal_id': terminal_id, 'channel_id': channel_id, 'expires': expires,
                                   'token': stream_token(terminal_id, 'live-' + channel_id, expires)})


@app.get("/live_info")
def live_info():
    """A link to watch a channel with, which also works for a cast device"""
    _, error = __live_channel()
    if error:
        return error
    return __valid_response({'url': __live_link('live')})


def __live_source(url: str):
    """The first PROBE_SIZE bytes of a channel, and all of it from the start (one tuner for both)"""
    response, _ = box_reader.open_at(url, 0)
    chunks = box_reader.raw_chunks(response)
    start = bytearray()
    for chunk in chunks:
        start += chunk
        if len(start) >= PROBE_SIZE:
            break

    def everything():
        try:
            yield bytes(start)
            yield from chunks
        finally:
            response.close()
    return response, bytes(start), everything()


@app.get("/live")
def live():
    """Watch a channel of a Phoenix box as it is broadcast"""
    url, error = __live_channel()
    if error:
        return error
    if not shutil.which(FFMPEG):
        return __error_response('Watching in the browser needs ffmpeg, which is not installed', 501)
    if not stream_slots.acquire(timeout=STREAM_WAIT_SEC):
        return __error_response(TOO_MANY_STREAMS, 429)
    release = release_once(stream_slots.release)
    try:
        opened, start, source = __live_source(url)
        chosen = probe_streams(url, start) if start else None
        if not chosen:
            opened.close()
            release()
            return __error_response('The box sent no picture for this channel. Its tuners may all be busy.', 502)
        held = LiveBuffer(LIVE_BUFFER_BYTES) if LIVE_BUFFER_BYTES else None
        response = Response(stream_with_context(run_ffmpeg(ffmpeg_command(chosen), release, source, held)),
                            mimetype='video/mp4')
    except (requests.RequestException, BoxReadError) as err:
        release()
        logger.warning(COULD_NOT_READ, url, err)
        return __error_response(CANNOT_READ_BOX, 502)
    except BaseException:
        release()
        raise
    response.call_on_close(release)
    response.call_on_close(opened.close)
    response.headers['Cache-Control'] = 'no-store'
    return response


def direct_stream(view):
    """Holds one of the MAX_DIRECT_STREAMS slots for as long as the route's answer is being sent"""
    @functools.wraps(view)
    def limited():
        # a player that seeks asks again before the server notices that it dropped the last answer
        if not direct_slots.acquire(timeout=STREAM_WAIT_SEC):
            return __error_response(TOO_MANY_STREAMS, 429)
        release = release_once(direct_slots.release)
        try:
            response = view()
        except BaseException:
            release()
            raise
        response.call_on_close(release)
        return response
    return limited


@app.get("/live.m3u")
def live_playlist():
    """A playlist that opens a channel in the computer's own player, as /play.m3u does a recording"""
    _, error = __live_channel()
    if error:
        return error
    return __playlist_response(__system().channel_name(__int_arg('channel_id')), __live_link('live_ts'))


@app.get("/live_ts")
@direct_stream
def live_ts():
    """A channel's transport stream as the box broadcasts it, not converted, for a player of its own"""
    url, error = __live_channel()
    if error:
        return error
    try:
        opened, _ = box_reader.open_at(url, 0)
    except (requests.RequestException, BoxReadError) as err:
        logger.warning(COULD_NOT_READ, url, err)
        return __error_response(CANNOT_READ_BOX, 502)
    response = Response(stream_with_context(box_reader.raw_chunks(opened)), content_type=TS_TYPE)
    response.call_on_close(opened.close)
    response.headers['Accept-Ranges'] = 'none'
    response.headers['Cache-Control'] = 'no-store'
    return response


def __recording_title(recording) -> str:
    title = str(recording.name)
    if recording.episode:
        title += f" - S{recording.season}E{recording.episode}"
    elif recording.season:
        title += f" ({recording.season})"
    if recording.episode_title:
        title += f" - {recording.episode_title}"
    return title


def __playlist_response(title: str, link: str):
    body = f'#EXTM3U\n#EXTINF:-1,{" ".join(title.split())}\n{request.host_url}{link}\n'
    response = Response(body, mimetype=PLAYLIST_TYPE)
    filename = create_valid_filename(title) + '.m3u'
    response.headers.set('Content-Disposition', 'inline', filename=filename.encode('ascii', 'replace').decode())
    response.headers['Cache-Control'] = 'no-store'
    return response


@app.get("/play.m3u")
def playlist():
    """A playlist that opens the recording in the computer's own player (VLC, Media Player...). Its link needs no
    login, and is the recording itself, not converted: such players play the broadcast's MPEG-2 and interlaced
    H.264, and seek in a finished recording through /ts."""
    recording, error = __recording_arg()
    if error:
        return error
    return __playlist_response(__recording_title(recording), signed_stream_url(
        request.args['terminal_id'], request.args['recording_id'], 'ts'))


def __limited(body, length: int):
    """The first `length` bytes of a stream of chunks, closing it after"""
    try:
        for chunk in body:
            chunk = chunk[:length]
            length -= len(chunk)
            if chunk:
                yield chunk
            if length <= 0:
                return
    finally:
        getattr(body, 'close', lambda: None)()


def __wait_until_readable(url: str) -> None:
    """Waits while the box says it does not have the recording (yet): see READY_WAIT_SEC. Raises if it never does."""
    deadline = time.monotonic() + READY_WAIT_SEC
    while True:
        try:
            box_reader.recording_size(url)
            return
        except BoxReadError as err:
            if err.status != 404 or time.monotonic() >= deadline:
                raise
        time.sleep(READY_POLL_SEC)


@app.get("/ts")
@direct_stream
def transport_stream():
    """The recording's transport stream as the box holds it, for a player of its own (see /play.m3u). A finished
    recording answers byte ranges, which is how such a player seeks; one still being recorded plays from its start
    and follows it as it grows."""
    recording, error = __recording_arg()
    if error:
        return error
    url = __file_url(recording)
    wanted = request.range.ranges[0] if request.range and len(request.range.ranges) == 1 else None
    try:
        __wait_until_readable(url)
        size = box_reader.recording_size(url) if wanted else None
        start, stop = 0, None
        if wanted and size is not None:
            bounds = request.range.range_for_length(size)
            if bounds is None:
                response = Response(status=416)
                response.headers['Content-Range'] = f'bytes */{size}'
                return response
            start, stop = bounds
        size, body = box_reader.open_recording(url, start)
    except (requests.RequestException, BoxReadError) as err:
        logger.warning(COULD_NOT_READ, url, err)
        return __error_response(CANNOT_READ_BOX, 502)
    if size is not None and stop is not None:
        body = __limited(body, stop - start)
        response = Response(stream_with_context(body), status=206, content_type=TS_TYPE)
        response.content_length = stop - start
        response.headers['Content-Range'] = f'bytes {start}-{stop - 1}/{size}'
    else:
        response = Response(stream_with_context(body), content_type=TS_TYPE)
        if size is not None:
            response.content_length = size
    response.headers['Accept-Ranges'] = 'bytes' if size is not None else 'none'
    response.headers['Cache-Control'] = 'no-store'
    response.call_on_close(getattr(body, 'close', lambda: None))
    return response


@app.get("/download")
def download():
    """The recording's transport stream, exactly as the box holds it (the box's padding removed).
    A finished recording has a known size, and is resumed if the box stops sending part way."""
    recording, error = __recording_arg()
    if error:
        return error
    url = __file_url(recording)
    filename = create_valid_filename(__recording_title(recording)) + '.mpeg'

    try:
        size, body = box_reader.open_recording(url)
    except (requests.RequestException, BoxReadError) as err:
        logger.warning(COULD_NOT_READ, url, err)
        return __error_response("Recording unavailable", 502)

    response = Response(stream_with_context(body), content_type='video/mpeg')
    if size is not None:
        response.content_length = size
    response.headers.set("Content-Disposition", "attachment", filename=filename.encode("ascii", "replace").decode())
    response.call_on_close(getattr(body, 'close', lambda: None))
    return response


def __channel_for(box, epg_channel_id: str):
    """The box's channel to record a guide channel on: the best of its ids for it (see channels.py)"""
    return channels.best_for(box.dvb_channels, channels.region_names(fetchtv.epg_regions), __channel_settings(),
                             epg_channel_id)


def __channel_settings() -> channels.ChannelSettings:
    global channel_settings
    if channel_settings is None:
        channel_settings = channels.ChannelSettings(DATA_DIR / 'channels.json')
    return channel_settings


def __scanner() -> channel_scan.ChannelScan:
    global scanner
    if scanner is None:
        scanner = __system().scanner(__channel_settings(), DATA_DIR)
    return scanner


def __take_old_results(box, names: dict) -> None:
    """A Phoenix box's channels measured by an earlier version are kept (see picture_scan.take_old_results)"""
    if __system().capabilities['live']:
        picture_scan.take_old_results(DATA_DIR / 'pictures.json', box.dvb_channels, names, __channel_settings())


def __untested_ids(box) -> set:
    """The ids a scan has not tested, or that did not answer when it did"""
    tested = {r.channel_id for r in __channel_settings().results if r.status != channels.NO_ANSWER}
    return {str(c.id) for c in channels.candidates(box.dvb_channels)} - tested


@app.get("/channels")
def best_channels():
    """One id per channel (the best), how they were chosen, and the ids a scan found do not work"""
    box = __first_box()
    if not box:
        return __error_response(NO_BOX, 422)
    names = channels.region_names(fetchtv.epg_regions)
    guide_ids = {str(key) for key in (fetchtv.epg_channels or {})}
    __take_old_results(box, names)
    result = channels.summary(box.dvb_channels, names, __channel_settings(), guide_ids)
    result['scanning'] = __scanner().running
    result['favourites'] = __channel_settings().favourites
    result['sources'] = __system().sources(box)
    result['reception'] = __system().reception(box)
    return __valid_response(result)


@app.put("/channels/region")
def set_channel_region():
    region = __sent('region')[0].strip()
    names = set(channels.region_names(fetchtv.epg_regions).values())
    if region and region not in names:
        return __error_response('Unknown region: ' + region, 400)
    __channel_settings().set_region(region or None)
    return __valid_response({'result': 'region set', 'region': region})


@app.put("/channels/<epg_id>/favourite")
def set_favourite(epg_id: str):
    """Makes a channel, by its guide id, a favourite or not one"""
    favourite, = __sent('favourite')
    if len(epg_id) > MAX_ID_LENGTH or favourite not in ('true', 'false'):
        return __error_response('A channel id and favourite (true or false) are needed', 400)
    try:
        favourites = __channel_settings().set_favourite(epg_id, favourite == 'true')
    except OSError as err:
        logger.warning('Could not save the favourite channels: %s', err)
        return __error_response('The favourite could not be saved', 500)
    return __valid_response({'favourites': favourites})


@app.get("/channel_scan")
def channel_scan_status():
    return __valid_response(__scanner().status())


@app.post("/channel_scan")
def start_channel_scan():
    seconds, untested = __sent('seconds', 'untested')
    try:
        seconds = int(seconds or channel_scan.DEFAULT_SECONDS)
    except ValueError:
        seconds = 0
    if not channel_scan.MIN_SECONDS <= seconds <= channel_scan.MAX_SECONDS:
        return __error_response(f'seconds must be a number from {channel_scan.MIN_SECONDS} to '
                                f'{channel_scan.MAX_SECONDS}', 400)
    box = __first_box()
    if not box:
        return __error_response(NO_BOX, 422)
    only = None
    if untested == 'true':
        __take_old_results(box, channels.region_names(fetchtv.epg_regions))
        only = __untested_ids(box) or None  # none left: all of them again
    if not __scanner().start(box, seconds, only):
        return __error_response('A channel scan is already running', 409)
    return __valid_response({'result': 'scan started'})


@app.delete("/channel_scan")
def stop_channel_scan():
    if not __scanner().stop():
        return __error_response('No channel scan is running', 409)
    return __valid_response({'result': 'stopping'})


@app.delete("/channel_scan/results")
def forget_channel_scan():
    if __scanner().running:
        return __error_response('Stop the channel scan first', 409)
    box = __first_box()
    __channel_settings().forget_scan({str(c.id) for c in box.dvb_channels.values()} if box else None)
    return __valid_response({'result': 'scan results forgotten'})


@app.get("/active_recordings")
def active_recordings():
    terminal_id = request.args.get('terminal_id', default='')
    result = []
    for box in fetchtv.get_boxes().values():
        if terminal_id and terminal_id != box.terminal_id:
            continue
        for recording in box.recordings.future.values():
            result.append(recording.to_dict())
    return __valid_response(result)


@app.get("/series_recordings")
def series_recordings():
    terminal_id = request.args.get('terminal_id', default='')
    result = []
    for box in fetchtv.get_boxes().values():
        if terminal_id and terminal_id != box.terminal_id:
            continue
        for series in box.recordings.series:
            item = series.to_dict()
            item['terminal_id'] = box.terminal_id
            result.append(item)
    return __valid_response(result)


@app.get("/recordings")
def recordings():
    result = []
    for box in fetchtv.get_boxes().values():
        for recording in box.recordings.items.values():
            if recording.size != 0:
                result.append(recording.to_dict())
    return __valid_response(result)


@app.get("/artwork_status")
def artwork_status():
    """Whether programme pictures can be asked for: FETCHTV_PVR_URL is set"""
    return __valid_response({'enabled': pictures is not None})


@app.get("/artwork")
def artwork():
    """A programme's picture from FetchTV-PVR: kind 'poster' (portrait) or 'landscape', by title"""
    kind = request.args.get('kind', 'poster')
    if kind not in pvr_artwork.KINDS:
        return __error_response('kind must be poster or landscape', 400)
    picture = pictures.picture(kind, request.args.get('title', '')) if pictures else None
    if picture is None:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    return Response(picture.body, mimetype=picture.content_type,
                    headers={'Cache-Control': 'private, ' + pvr_artwork.CACHE_CONTROL})


@app.get("/artwork_details")
def artwork_details():
    """What TMDB says about a programme's show or movie, from FetchTV-PVR, by title"""
    details = pictures.details(request.args.get('title', '')) if pictures else None
    if details is None:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    response = __valid_response(details)
    response.headers['Cache-Control'] = 'private, max-age=3600'
    return response


# One change of box at a time, and one search of the network
switch_lock = threading.Lock()
find_lock = threading.Lock()
SAVE_FIRST = 'Save the Phoenix box\'s settings first'


def __connection_file() -> Path:
    return DATA_DIR / 'connection.json'


def __last_box_file() -> Path:
    return DATA_DIR / 'last-box.json'


def __settings_response(body: dict, status: int = 200):
    """As __valid_response, but with no permission for other sites to read it"""
    response = flask.jsonify(body)
    response.status_code = status
    response.headers['Cache-Control'] = 'no-store'
    return response


def __phoenix_test(settings: dict) -> dict:
    server = tvheadend.Tvheadend(settings['address'], settings['port'], settings['username'], settings['password'])
    try:
        return phoenix.probe(server)
    finally:
        server.close()


@app.get("/settings")
def get_settings():
    return __settings_response(connection.public(connection.load(__connection_file()),
                                                 seen=connection.last_box(__last_box_file())))


@app.post("/settings/test")
def test_settings():
    given = __posted()
    if given is None:
        return __settings_response({'error': 'Send the settings as JSON'}, 400)
    saved = connection.load(__connection_file())
    try:
        if given.get('type') != connection.FETCH:
            settings = connection.phoenix_settings(given, connection.of_type(saved, connection.PHOENIX))
            return __settings_response(__phoenix_test(settings))
        kept = connection.of_type(saved, connection.FETCH)
        settings = connection.fetch_settings(given, kept)
    except connection.SettingsError as err:
        return __settings_response({'error': str(err)}, 400)
    if not switch_lock.acquire(blocking=False):
        return __settings_response({'error': 'The settings are being changed'}, 409)
    try:
        current = __system() if fetchtv is not None and __system().capabilities['scan_records'] else None
        return __settings_response(fetch_system.probe(settings, kept, current, create_client,
                                                      connection.last_box(__last_box_file())))
    finally:
        switch_lock.release()


@app.post("/settings/find")
def find_box():
    """Looks for boxes of the type given (Tvheadend servers unless it is fetch): the Fetch box's last address, then
    the network given, or else the one the browser is on"""
    given = __posted()
    if given is None:
        return __settings_response({'error': 'Send the request as JSON'}, 400)
    asked = given.get('network') or ''
    try:
        network = discovery.network_of(asked or request.remote_addr or '')
    except discovery.SearchError as err:
        if asked:
            return __settings_response({'error': str(err)}, 400)
        network = None
    last = connection.last_box(__last_box_file())
    addresses = [last] if last and not asked else []
    addresses += [str(host) for host in network.hosts()] if network else []
    if not addresses:
        return __settings_response({'found': [], 'network': ''})
    if not find_lock.acquire(blocking=False):
        return __settings_response({'error': 'A search is already running'}, 409)
    try:
        if given.get('type') == connection.FETCH:
            found = discovery.find(addresses, discovery.FETCH_PORT, ask=discovery.probe_fetch)
        else:
            found = discovery.find(addresses)
    finally:
        find_lock.release()
    return __settings_response({'found': found, 'network': str(network) if network else ''})


def __connect(settings: dict) -> None:
    """Closes the box connection in use and makes the one `settings` asks for"""
    global fetchtv, scanner
    old, fetchtv = fetchtv, None
    if scanner is not None:
        scanner.stop()
    scanner = None
    if old is not None:
        old.close()
    if settings.get('type') == connection.PHOENIX:
        client = phoenix.PhoenixClient(settings['address'], settings['port'], settings['username'],
                                       settings['password'], web_token=settings.get('web_token', ''),
                                       reception_file=DATA_DIR / 'reception.json')
    else:
        client = create_client()
    start_client(client, settings)


@app.post("/settings")
def save_settings():
    """Tests the settings, keeps them and switches to that box. Settings that do not work are not kept."""
    global switching
    given = __posted()
    if given is None or given.get('type') not in (connection.FETCH, connection.PHOENIX):
        return __settings_response({'error': 'Send the settings as JSON, with type fetch or phoenix'}, 400)
    if not switch_lock.acquire(blocking=False):
        return __settings_response({'error': 'The settings are already being changed'}, 409)
    try:
        if scanner is not None and scanner.running:
            return __settings_response({'error': 'Stop the channel scan first'}, 409)
        saved = connection.load(__connection_file())
        if given['type'] == connection.PHOENIX:
            settings = connection.phoenix_settings(given, connection.of_type(saved, connection.PHOENIX))
            test = __phoenix_test(settings)
            if not test['ok']:
                return __settings_response({'error': test['message'], 'test': test}, 422)
            keep = connection.keep_both(settings, saved)
            connection.save(__connection_file(), keep)
            switching = True
            __connect(settings)
        else:
            # Fetch cannot be tried without logging in, so the box in use comes back if the login fails
            settings = connection.fetch_settings(given, connection.of_type(saved, connection.FETCH))
            switching = True
            __connect(settings)
            if not fetchtv.is_connected:
                error = startup_error
                __connect(saved)
                return __settings_response({'error': 'Fetch login failed: ' + error}, 422)
            keep = connection.keep_both(settings, saved)
            connection.save(__connection_file(), keep)
        return __settings_response({'result': 'saved',
                                    **connection.public(keep, seen=connection.last_box(__last_box_file()))})
    except connection.SettingsError as err:
        return __settings_response({'error': str(err)}, 400)
    finally:
        switching = False
        switch_lock.release()


@app.post("/settings/pair/start")
def show_pairing_code():
    """Has the saved Phoenix box show a code on the TV, to pair with its own web page"""
    if __posted() is None:
        return __settings_response({'error': 'Send the request as JSON'}, 400)
    settings = connection.of_type(connection.load(__connection_file()), connection.PHOENIX)
    if not settings:
        return __settings_response({'error': SAVE_FIRST}, 409)
    try:
        phoenix_page.show_code(settings['address'])
    except phoenix_page.PageError as err:
        return __settings_response({'error': str(err)}, 502)
    return __settings_response({'result': 'shown'})


@app.post("/settings/pair")
def pair_box():
    """Pairs with the saved Phoenix box, given the code on the TV, and keeps the token the box gives"""
    given = __posted()
    code = (given or {}).get('code')
    if not isinstance(code, str) or not re.fullmatch(r'\d{6}', code.strip(), re.ASCII):
        return __settings_response({'error': 'Type the six digits shown on the TV'}, 400)
    if not switch_lock.acquire(blocking=False):
        return __settings_response({'error': 'The settings are being changed'}, 409)
    try:
        saved = connection.load(__connection_file())
        settings = connection.of_type(saved, connection.PHOENIX)
        if not settings:
            return __settings_response({'error': SAVE_FIRST}, 409)
        token = phoenix_page.pair(settings['address'], code.strip())
        kept = saved if saved.get('type') == connection.PHOENIX else saved['other']
        kept['web_token'] = token
        connection.save(__connection_file(), saved)
        version = ''
        if isinstance(fetchtv, phoenix.PhoenixClient):
            fetchtv.web_token = token
            fetchtv.read_page()
            version = next((box.phoenix_version for box in fetchtv.get_boxes().values()), '')
        return __settings_response({'result': 'paired', 'version': version})
    except phoenix_page.PageError as err:
        return __settings_response({'error': str(err)}, 502)
    finally:
        switch_lock.release()


def check_web_password():
    password = os.getenv('WEB_PASSWORD') or ''
    if not password:
        logger.error('WEB_PASSWORD is not set in .env: nobody can log in until it is')
    elif len(password) < WEB_PASSWORD_MIN:
        logger.warning('WEB_PASSWORD is short: use at least %d characters', WEB_PASSWORD_MIN)


def create_client():
    """Keep one Fetch device ID per Web installation across logins and rebuilds."""
    path = DATA_DIR / 'device-id'
    try:
        device_id = path.read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        device_id = ''
    if not device_id:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        device_id = new_device_id()
        path.write_text(device_id + '\n', encoding='utf-8')
        logger.info('Created FetchTVWeb device ID in %s', path)
    return FetchTV(ping_sec=30, device_id=device_id)


def start_client(client, settings: dict | None = None):
    """Makes `client` the box connection, with the login in `settings`, or else the Fetch login in .env"""
    global fetchtv, startup_error, box_address
    fetchtv = client
    box_address = None
    if (settings or {}).get("address") and settings.get("type") == connection.FETCH:
        box_address = (settings["address"], settings["port"])
    startup_error = __system().connect(settings)
    if startup_error != "DISCONNECTED":
        logger.error("Box unavailable (%s). Check the Settings page or .env.", startup_error)


def trusted_networks(setting: str) -> list:
    """TRUSTED_PROXIES: comma-separated addresses or networks of reverse proxies, such as 172.16.0.0/12"""
    networks = []
    for item in setting.split(','):
        if item.strip():
            try:
                networks.append(ipaddress.ip_network(item.strip(), strict=False))
            except ValueError:
                logger.error('TRUSTED_PROXIES: %r is not an address or network, ignored', item.strip())
    return networks


class ForwardedFor:
    """Behind a trusted reverse proxy, takes the client's address (and http or https) from the headers the
    proxy adds, so that login lockouts count each client and not the proxy. Anyone else's headers are ignored."""

    def __init__(self, wsgi_app, networks: list):
        self.wsgi_app = wsgi_app
        self.networks = networks

    def trusted(self, address: str) -> bool:
        try:
            ip = ipaddress.ip_address(address.strip())
        except ValueError:
            return False
        return any(ip in network for network in self.networks)

    def __call__(self, environ, start_response):
        if self.networks and self.trusted(environ.get('REMOTE_ADDR', '')):
            # Proxies append the address they received from, so the client is the last one not a proxy
            chain = [a.strip() for a in environ.get('HTTP_X_FORWARDED_FOR', '').split(',') if a.strip()]
            while chain and self.trusted(chain[-1]):
                chain.pop()
            if chain:
                environ['REMOTE_ADDR'] = chain[-1]
            scheme = environ.get('HTTP_X_FORWARDED_PROTO', '').split(',')[0].strip().lower()
            if scheme in ('http', 'https'):
                environ['wsgi.url_scheme'] = scheme
        return self.wsgi_app(environ, start_response)


def shutdown(signum, frame):
    raise SystemExit(0)


if __name__ == "__main__":
    load_dotenv(ROOT / ".env")
    DATA_DIR = Path(os.getenv('DATA_DIR', DATA_DIR))
    signal.signal(signal.SIGTERM, shutdown)
    check_web_password()
    logger.info('FetchTV Web %s starting', VERSION)
    pictures = pvr_artwork.PvrArtwork.from_setting(os.getenv('FETCHTV_PVR_URL'))
    app.wsgi_app = ForwardedFor(app.wsgi_app, trusted_networks(os.getenv('TRUSTED_PROXIES', '')))
    __connect(connection.load(__connection_file()))

    def current_boxes() -> dict:
        boxes = fetchtv.get_boxes() if fetchtv else {}
        if fetchtv:
            __system().remember_address(__last_box_file())
        return boxes

    BoxStateLog().watch(current_boxes)
    try:
        # Waitress would drop X-Forwarded-For before the app sees it; ForwardedFor decides whom to believe
        serve(app, host="0.0.0.0", port=5001, threads=SERVER_THREADS, clear_untrusted_proxy_headers=False)
    finally:
        if fetchtv:
            fetchtv.close()
