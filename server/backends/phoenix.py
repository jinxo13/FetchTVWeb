"""A Phoenix box (a Fetch box running Tvheadend) in the shape pyfetchtv gives a Fetch box, so the rest of the app
works with either.

It reads the guide, channels and recordings, gives the recordings and live channels to play, and books, cancels and
deletes recordings. A series is a Tvheadend rule for one title on one channel.

The app and its pages use numbers for ids, Tvheadend 32-character ones: see number().
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

import requests
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.helpers.similarity import trigram_similarity
from pyfetchtv.api.json_objects.channel import Channel
from pyfetchtv.api.json_objects.epg import DEFAULT_PROGRAM_FIELDS, Program
from pyfetchtv.api.json_objects.epg_channel import EpgChannel
from pyfetchtv.api.json_objects.recording import Recording, Recordings
from pyfetchtv.api.json_objects.series import Series
from pyfetchtv.api.json_objects.set_top_box import SetTopBox

from backends import phoenix_page, tvheadend
from backends.base import Backend
from scanning import picture_scan
from services import phoenix_release

logger = logging.getLogger(__name__)

PROBLEM = 'Phoenix --> %s'
NOT_AVAILABLE = 'Not available on a Phoenix box'
FORGOTTEN = 'The box has forgotten this app: pair it again on the Setup page'
TERMINAL_ID = 'phoenix'
CHECK_SEC = 30
RECEPTION_SEC = 10 * 60  # how long a reading of a frequency stands before the same one is taken again
TV_SEC = 1.5  # how long the TV is given to do as told before it is looked at
GUIDE_SEC = 3600
SOON_SEC = 3 * 60  # a recording about to start
RELEASE_SEC = 6 * 3600  # how often GitHub is asked for the latest Phoenix
MAX_MESSAGES = 100
GIGABYTE = 1024 ** 3
ALL = 100_000  # Tvheadend's lists give 50 entries unless asked for more
FIND_MIN_MATCH = 0.2
UUID = re.compile(r'[0-9a-f]{32}')
IMAGE_PATH = re.compile(r'imagecache/\d+')
MAX_PICTURE_BYTES = 5 * 1024 * 1024  # a programme's picture over this is not passed on
# what a logo starts with; anything else is not passed on
IMAGE_TYPES = ((b'\x89PNG', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'), (b'GIF8', 'image/gif'),
               (b'<svg', 'image/svg+xml'), (b'<?xml', 'image/svg+xml'))
# the first half of a DVB content type
GENRES = {1: 'Movie', 2: 'News', 3: 'Entertainment', 4: 'Sport', 5: 'Children', 6: 'Music', 7: 'Arts',
          8: 'Current affairs', 9: 'Education', 10: 'Lifestyle'}
# what a title must have escaped to be matched as it is (Tvheadend rules are regular expressions)
SPECIAL = re.compile(r'[.^$*+?{}\[\]\\|()]')
# the buttons of a Fetch remote that the box's own page has too, by its names for them; Stop is asked for differently.
# (Its Pause and Play buttons each do either.)
BUTTONS = {RemoteKey.Back: 'BACK', RemoteKey.Down: 'DOWN', RemoteKey.Left: 'LEFT', RemoteKey.Menu: 'MENU',
           RemoteKey.PlayPause: 'PAUSE', RemoteKey.Power: 'POWER', RemoteKey.Right: 'RIGHT', RemoteKey.Select: 'OK',
           RemoteKey.Text: 'TEXT', RemoteKey.Up: 'UP'}
LIVE_ONLY = ' (live TV)'  # ends the name of the tuner the box keeps for its own screen
MUX_ADDRESS = re.compile(r'/mux/(\d+)')  # the frequency, in Hz, in the address of an aerial multiplex
# who is using a tuner, by what its subscription is called
RECORDING_USE, WATCHING_USE = 'Recording', 'Watching'
NOT_BOOKED = 'That recording is not booked'
NOT_ON_BOX = 'That is no longer on the box'
SEASON = re.compile(r'Season (\d+)')
EPISODE = re.compile(r'Episode (\d+)')
# some guides end the title with the episode: "Name S3 Ep. 4" or "Name: Season 3 Episode 4"
NUMBERED = (re.compile(r' S(\d{1,4}) Ep\. (\d{1,5})$'), re.compile(r': Season (\d{1,4}) Episode (\d{1,5})$'))
# the same two, as the end of a Tvheadend rule's pattern
ANY_EPISODE = '( S[0-9]+ Ep[.] [0-9]+|: Season [0-9]+ Episode [0-9]+)?'


def number(uuid: str) -> int:
    """The number the app uses for a Tvheadend id: its first 52 bits, which JavaScript holds exactly"""
    return int(str(uuid)[:13], 16)


def numbered(entries: list) -> dict:
    """Entries by their number. A second one with the same number is left out, never mixed up with the first."""
    result = {}
    for entry in entries:
        try:
            key = number(entry['uuid'])
        except (KeyError, ValueError):
            continue
        if result.setdefault(key, entry) is not entry:
            logger.warning('Phoenix --> two ids start the same way, leaving out %s', entry['uuid'])
    return result


def split_title(title: str) -> tuple:
    """(the programme's name, season, episode): the last two are '' when the title does not end with them"""
    for pattern in NUMBERED:
        found = pattern.search(title)
        if found and found.start():
            return title[:found.start()], found[1], found[2]
    return title, '', ''


def title_pattern(title: str) -> str:
    """Matches that programme, whichever episode its title names"""
    return '^' + SPECIAL.sub(lambda found: '\\' + found[0], title) + ANY_EPISODE + '$'


def series_link(title: str) -> str:
    """What ties a programme to the series rule for its title"""
    return 'T:' + title


def rule_link(key: int, rule: dict) -> str:
    """The series link of a rule, made here or on the box; its number when it has no title to go by"""
    pattern = str(rule.get('title') or '').removeprefix('^').removesuffix('$').removesuffix(ANY_EPISODE)
    title = re.sub(r'\\(.)', r'\1', pattern)
    return series_link(title) if title else str(key)


def probe(client: tvheadend.Tvheadend) -> dict:
    """Tries the connection a step at a time: {ok, error, message, steps: {...}, version, channels, listings}"""
    steps = {'reached': False, 'login': False, 'channels': False, 'record': False}
    result = {'ok': False, 'error': None, 'message': '', 'steps': steps}
    try:
        try:
            info = client.server_info()
        except tvheadend.WrongLogin:
            steps['reached'] = True
            raise
        steps['reached'] = steps['login'] = True
        result['version'] = str(info.get('sw_version', ''))
        result['channels'] = int(client.get('channel/grid', limit=1).get('total', 0))
        steps['channels'] = True
        result['listings'] = int(client.get('epg/events/grid', limit=1).get('totalCount', 0))
        result['ok'] = True
        try:
            client.get('dvr/config/grid')
            steps['record'] = True
        except tvheadend.NotAllowed:
            result['message'] = 'This user can watch but is not allowed to record'
    except tvheadend.TvheadendError as error:
        result['error'] = error.code
        result['message'] = str(error)
    return result


def probe_settings(settings: dict) -> dict:
    """probe() of the box these settings are for, with a client of its own"""
    client = tvheadend.Tvheadend(settings['address'], settings['port'], settings['username'], settings['password'])
    try:
        return probe(client)
    finally:
        client.close()


def tuner_use(stream: str, subscriptions: list) -> dict:
    """What is using the tuner that receives `stream`: {channels, use}"""
    # an input calls it "<multiplex> in <network>"; a subscription's service is
    # "<input>/<network>/<multiplex>/<channel>"
    mux, _, network = stream.rpartition(' in ')
    users = [item for item in subscriptions if f'/{network}/{mux}/' in str(item.get('service', ''))]
    use = WATCHING_USE if users else ''
    if any(str(item.get('title', '')).startswith('DVR') for item in users):
        use = RECORDING_USE
    return {'channels': sorted({str(item['channel']) for item in users if item.get('channel')}), 'use': use}


def tuner_slot(tuner: dict, uses: dict, tv_channel: str) -> dict:
    """A tuner for the box card, from the box's own page. `uses` has what Tvheadend says of each frequency in use (its
    tuner_use, by MHz), which is closer than the page's "Recording or streaming"."""
    name, reserved, _ = str(tuner.get('name') or '').partition(LIVE_ONLY)
    slot = {'name': name, 'tv': bool(reserved), 'free': tuner.get('state') == 'idle'}
    if slot['free']:
        return slot
    if tuner.get('state') == 'quarantined':
        return {**slot, 'use': 'Unavailable until the box restarts', 'channels': []}
    use, frequency = str(tuner.get('use') or ''), tuner.get('frequency')
    known = {'use': use, 'channels': [tv_channel] if tv_channel else []}
    if not use.startswith('Live TV'):
        found = uses.get(frequency) or {}
        known = {'use': found.get('use') or use, 'channels': found.get('channels') or []}
    return {**slot, **known}


def add_listing(results: dict, match: float, program: Program, epg_id: str, channel_name: str) -> None:
    """Joins a listing to the result for its programme and time, one for each channel name (a box may have a
    channel twice)"""
    key = (str(program.title).casefold(), str(program.episode_title).casefold(), program.series_no,
           program.episode_no, program.start)
    found = results.setdefault(key, {'match': match, 'program': program, 'program_ids': [], 'epg_channels': [],
                                     'names': set()})
    if channel_name not in found['names']:
        found['names'].add(channel_name)
        found['epg_channels'].append(epg_id)
        found['program_ids'].append(program.program_id)


class Reception:
    """How well each frequency was last received. The box tells only of tuners in use, so this fills in as channels are
    watched, recorded or scanned, and is kept in a file. Every channel on a frequency is received alike."""

    def __init__(self, path: Path | None):
        self.path = path
        self.known: dict = {}  # by MHz: {strength, quality (both %), time}
        try:
            saved = json.loads(path.read_text(encoding='utf-8')) if path else {}
            self.known = {float(key): {name: value[name] for name in ('strength', 'quality', 'time')}
                          for key, value in saved.items()}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            logger.warning('Ignoring %s: %s', path, error)

    def recent(self, frequency: float) -> bool:
        return time.time() - self.known.get(frequency, {}).get('time', 0) < RECEPTION_SEC

    def take(self, tuners: list) -> None:
        changed = False
        for tuner in tuners:
            frequency, reading = tuner.get('frequency'), {key: tuner.get(key) for key in ('strength', 'quality')}
            if tuner.get('state') != 'streaming' or not frequency or None in reading.values():
                continue
            before = self.known.get(frequency, {})
            if self.recent(frequency) and all(before[key] == value for key, value in reading.items()):
                continue  # nothing new to write
            self.known[frequency] = {**reading, 'time': int(time.time())}
            changed = True
        if changed and self.path:
            try:
                temporary = self.path.with_suffix('.tmp')
                temporary.write_text(json.dumps(self.known), encoding='utf-8')
                temporary.replace(self.path)
            except OSError as error:
                logger.warning('Could not save %s: %s', self.path, error)


class PhoenixGuideChannel(EpgChannel):
    """A guide channel whose logo comes through the app, not from Fetch"""

    def __init__(self, json: dict, logo: str):
        super().__init__(json)
        self._logo = logo

    @property
    def image_url(self) -> str:
        return self._logo


def picture_link(image) -> str:
    """The app's link for a listing's or recording's picture, '' when the box keeps none"""
    image = str(image or '')
    return 'guide_picture?id=' + image.rpartition('/')[2] if IMAGE_PATH.fullmatch(image) else ''


def image_type(body: bytes) -> str | None:
    return next((kind for start, kind in IMAGE_TYPES if body.startswith(start)), None)


class PhoenixProgram(Program):
    """A listing, which also has the guide's picture of it (to_dict gives public properties to the pages)"""

    def __init__(self, row: list, synopses: dict, pictures: dict):
        super().__init__(row, synopses)
        self._picture = pictures.get(str(self.synopsis_id), '')

    @property
    def picture(self) -> str:
        return self._picture


class PhoenixRecording(Recording):
    """A recording, which also knows where its file is and has the guide's picture of it"""

    def __init__(self, box, json: dict, file_url):
        super().__init__(box, json)
        self._file_url = file_url
        self._picture = json.get('picture', '')

    @property
    def picture(self) -> str:
        return self._picture


def channel_json(key: int, channel: dict, radio: bool, elsewhere: bool = False) -> dict:
    logo = f'logo?channel_id={key}' if channel.get('icon_public_url') or elsewhere else ''
    return {'id': str(key), 'epg_id': key, 'name': channel.get('name', ''), 'number': channel.get('number') or 0,
            'image': logo, 'isRecordable': True,
            'isAudio': radio, 'isVideo': not radio}


def recording_json(key: int, entry: dict, links: dict) -> dict:
    """`links` are the series links of the rules, by number"""
    episode = str(entry.get('episode_disp') or '')
    season, part = SEASON.search(episode), EPISODE.search(episode)
    name, title_season, title_part = split_title(entry.get('disp_title', ''))
    start, stop = entry.get('start', 0), entry.get('stop', 0)
    channel = entry.get('channel')
    autorec = entry.get('autorec')
    return {
        'id': key, 'diskId': key, 'name': name,
        'channelId': str(number(channel)) if channel else '', 'channelName': entry.get('channelname', ''),
        # one booked by time alone has no listing: its own number stands for it
        'programId': entry.get('broadcast') or key, 'epgProgramId': entry.get('broadcast') or key,
        'description': entry.get('disp_description', ''), 'episodeTitle': entry.get('disp_subtitle', ''),
        'seriesNumber': season[1] if season else title_season, 'episodeNumber': part[1] if part else title_part,
        'seriesLinkId': links.get(number(autorec), '') if autorec else '',
        'programStartDate': start * 1000, 'programEndDate': stop * 1000,
        'startDate': entry.get('start_real', start) * 1000, 'endDate': entry.get('stop_real', stop) * 1000,
        # in KB, as a Fetch box gives it; one only just started counts, so that it is listed
        'size': max(1, entry.get('filesize', 0) // 1024),
        'picture': picture_link(entry.get('image')),
    }


def series_json(key: int, rule: dict, channels: dict) -> dict:
    channel = channels.get(number(rule['channel'])) if rule.get('channel') else None
    link = rule_link(key, rule)
    return {'id': link, 'name': link[2:] if link.startswith('T:') else rule.get('name', ''),
            'channelId': str(number(rule['channel'])) if channel else '',
            'channelName': channel.get('name', '') if channel else '',
            'channelNumber': channel.get('number', 0) if channel else 0}


def guide_row(event: dict) -> list:
    """A listing as a row of Fetch's guide, in DEFAULT_PROGRAM_FIELDS order"""
    genres = event.get('genre') or []
    name, season, part = split_title(event.get('title', ''))
    season, part = str(event.get('seasonNumber') or season), str(event.get('episodeNumber') or part)
    episode = season or part or event.get('subtitle')
    values = {
        'id': event['eventId'], 'program_id': event['eventId'], 'synopsis_id': event['eventId'],
        'title': name, 'start': event['start'] * 1000, 'end': event['stop'] * 1000,
        'rating': str(event.get('ageRating') or ''), 'warnings': '', 'flags': 0,
        'genre': GENRES.get(genres[0] >> 4, '') if genres else '',
        'series_link': series_link(name) if episode and name else '',
        'episode_title': event.get('subtitle', ''), 'series_no': season, 'episode_no': part, 'series_id': '',
    }
    return [values.get(name, '') for name in DEFAULT_PROGRAM_FIELDS]


class PhoenixRecordings(Recordings):
    """Recordings replaced as a whole, so that a page asking meanwhile gets the old ones or the new, never none"""

    def __init__(self, box):
        super().__init__(box, {})
        self._made, self._booked = {}, {}

    def replace(self, made: dict, booked: dict) -> None:
        self._made, self._booked = made, booked

    @property
    def items(self) -> dict:
        return self._made

    @property
    def future(self) -> dict:
        return self._booked


class PhoenixBox(SetTopBox):
    def __init__(self, client: PhoenixClient, ip_address: str, version: str):
        super().__init__({
            'sysInfo': {'terminalId': TERMINAL_ID, 'label': 'Phoenix', 'hardwareName': 'Phoenix',
                        'hardwareType': 'Tvheadend'},
            'ipAddress': ip_address,
            'state': {'playBackState': 'IDLE'},
        })
        self._client = client
        self._recordings = PhoenixRecordings(self)
        # these go to the pages with the rest of the box: what they should not offer
        self.capabilities = PhoenixClient.capabilities
        self.server_version = version
        # {'total', 'in_use', 'busy': [{'channels', 'use'}]}, when the box says; once paired with its own web page also
        # 'slots', each tuner by itself (see tuner_slot). The one kept for the TV is not in the total.
        self.tuners = None
        self.web_url = ''  # Tvheadend's own pages
        self.heard = time.monotonic()  # when it last answered
        self.pausable = None  # whether Pause and Play work, when the play state does not tell
        self.phoenix_version = ''  # what is installed, once the app is paired with the box's own web page
        self.latest_release = None  # {'version', 'url'} of the newest Phoenix

    def set_channels(self, found: dict) -> None:
        self._dvb_channels = found

    def state_message(self) -> dict:
        """What the pages are told of the box every so often"""
        state = self.state.to_dict()
        if self.tuners:
            state['tuners'] = self.tuners
        state['pausable'] = self.pausable
        return state

    def set_tv(self, tv: dict) -> None:
        """Takes what the TV is doing, as the box's own web page gives it"""
        playing = tv.get('playing') or {}
        live, mode = bool(playing.get('live')), playing.get('mode')
        channel = str(playing.get('channel') or '')
        self.pausable = None
        state = 'IDLE'
        if live:
            state = {'frozen': 'PAUSED', 'buffer': 'PLAYING'}.get(mode, 'LIVE')
            if mode == 'buffer':
                self.pausable = True  # behind the broadcast: playing or paused, which it does not say
        elif playing:
            state, self.pausable = 'PLAYING', False  # its page cannot pause a recording
        self.set_value('standby', bool(tv.get('standby')))
        self.state.set_value('playBackState', state)
        self.state.set_value('mediaTitle', str(playing.get('title') or ''))
        self.state.set_value('channelId', str(number(channel)) if live and UUID.fullmatch(channel) else '')

    def set_space(self, space: tuple | None) -> None:
        free, total = space or (0, 0)
        # in GB, as a Fetch box gives them
        self.storage.set_value('$.freeSize', free / GIGABYTE)
        self.storage.set_value('$.recordingsAllocation', total / GIGABYTE)

    def get_current_program(self):
        """What the TV is showing, if that is a channel"""
        return self._client.program_on(self.state.channel_id)

    # these need the box to be paired with (see phoenix_page)
    def send_key(self, key) -> bool:
        return self._client.press(key)

    def play_channel(self, channel_id: str) -> bool:
        return self._client.show_channel(channel_id)

    def record_program(self, params) -> bool:
        return self._client.record(params.program_id)

    def record_series(self, params) -> bool:
        return self._client.record_series(params.series_link, params.channel_id)

    def cancel_recording(self, program_id) -> bool:
        return self._client.cancel(program_id)

    def cancel_series(self, _program_id, link: str) -> bool:
        return self._client.cancel_series(link)

    def delete_recordings(self, recording_ids: list) -> bool:
        return self._client.delete(recording_ids)

    def is_alive(self) -> bool:
        return self._client.ask_state()


class PhoenixClient(Backend):
    """A Phoenix box, through its Tvheadend (and its own web page once paired): see backends/base.py"""

    @staticmethod
    def logo_elsewhere(_name: str) -> bool:
        """Whether there is a logo for a channel the box reports no icon for: app.py says where to look"""
        return False

    def __init__(self, address: str, port: int, username: str, password: str, interval: float = CHECK_SEC,
                 web_token: str = '', reception_file: Path | None = None):
        self.server = tvheadend.Tvheadend(address, port, username, password)
        self.interval = interval
        self.web_token = web_token  # from pairing with the box's own web page
        self.login_error: str | None = None
        self.epg_channels: dict = {}
        self.epg_regions: dict = {}
        self._boxes: dict = {}
        self._channels: dict = {}  # by number
        self._guide: dict = {}  # guide channel id: rows, in time order
        self._synopses: dict = {}
        self._pictures: dict = {}  # event id: the app's link for its picture
        self._guide_read = 0.0
        self._shown = None  # what the recordings looked like last time
        self._upcoming: dict = {}  # Tvheadend's entries and rules, by number
        self._finished: dict = {}
        self._rules: dict = {}
        self._lock = threading.RLock()  # reading and changing the recordings
        self.last_error = ''  # why the box did not do the last thing asked
        self._logos: dict = {}
        self._tuner_networks: dict = {}  # name: how many of its multiplexes can be received at once
        self._reception = Reception(reception_file)
        self._channel_frequencies: dict = {}  # by channel number, in MHz
        self._frequencies: dict = {}  # aerial multiplex name: MHz
        self._tuner_uses: dict = {}  # MHz: what is using it (tuner_use)
        self._messages: deque = deque(maxlen=MAX_MESSAGES)
        self._sequence = 0
        self._stop = threading.Event()
        self._thread = None

    @property
    def is_connected(self) -> bool:
        return bool(self._boxes)

    @property
    def messages(self) -> list:
        return list(self._messages)

    def get_boxes(self) -> dict:
        return dict(self._boxes)

    def get_box(self, terminal_id: str):
        return self._boxes.get(terminal_id)

    # ---- the guide, as pyfetchtv gives it ----
    def get_epg(self, for_date=None) -> dict:
        for_date = for_date or datetime.now()
        start = int(for_date.timestamp() * 1000)
        end = int((for_date + timedelta(days=2)).timestamp() * 1000)
        begin, finish = DEFAULT_PROGRAM_FIELDS.index('start'), DEFAULT_PROGRAM_FIELDS.index('end')
        guide, synopses, pictures = self._guide, self._synopses, self._pictures
        return {key: [PhoenixProgram(row, synopses, pictures) for row in rows
                      if row[finish] >= start and row[begin] <= end]
                for key, rows in guide.items()}

    def find_program(self, name: str) -> list:
        """One result for each time a programme is on, with each channel showing it then. A repeat is another
        listing to record, not another channel; feeds differ in their capitals."""
        guide, synopses, pictures = self._guide, self._synopses, self._pictures
        recorded = {number(rule['channel']) for rule in self._rules.values() if rule.get('channel')}

        def preferred(item):
            """Of two channels of one name, the one with a series recording, else the first on the box"""
            key = int(item[0])
            return key not in recorded, self._channels.get(key, {}).get('number') or 0

        results: dict = {}
        for epg_id, rows in sorted(guide.items(), key=preferred):
            channel_name = self._channels.get(int(epg_id), {}).get('name') or epg_id
            for program in (PhoenixProgram(row, synopses, pictures) for row in rows):
                match = max(trigram_similarity(program.title or '', name),
                            trigram_similarity(program.episode_title or '', name))
                if match > FIND_MIN_MATCH:
                    add_listing(results, match, program, epg_id, channel_name)
        for found in results.values():
            del found['names']
        return sorted(results.values(), key=lambda item: (-item['match'], item['program'].start))

    # ---- logos and live channels ----
    def logo(self, channel_id: int) -> tuple | None:
        """(bytes, content type) of a channel's logo, or None"""
        path = str(self._channels.get(channel_id, {}).get('icon_public_url') or '')
        if not IMAGE_PATH.fullmatch(path):
            return None
        if path not in self._logos:
            try:
                body = self.server.content(path)
            except tvheadend.TvheadendError as error:
                logger.info('Phoenix --> no logo at %s: %s', path, error)
                return None
            kind = image_type(body)
            self._logos[path] = (body, kind) if kind else None
        return self._logos[path]

    def live_url(self, channel_id: int):
        """Where to read a channel as it is broadcast, or None for a channel the box does not have"""
        channel = self._channels.get(channel_id)
        if channel is None:
            return None
        return self.server.file_url(f"stream/channel/{channel['uuid']}?profile=pass")

    def channel_name(self, channel_id: int) -> str:
        return self._channels.get(channel_id, {}).get('name') or str(channel_id)

    def busy_reason(self) -> str:
        """Why a channel should not be opened just for a look: something is recording, or about to"""
        for entry in self._upcoming.values():
            if entry.get('sched_status') == 'recording' or \
                    0 <= (entry.get('start_real') or entry.get('start') or 0) - time.time() < SOON_SEC:
                return f"Recording {entry.get('disp_title', '')}".strip()
        return ''

    # ---- connecting and keeping up to date ----
    # ---- what differs from a Fetch box (see backends/base.py) ----
    terminal_id = TERMINAL_ID
    # ('remote' once paired with the box's own web page)
    capabilities = {'remote': False, 'live': True, 'pending_delete': False, 'storage': False,
                    'series_one_channel': True, 'regions': False, 'scan_records': False, 'channel_from_menu': True}

    def scanner(self, settings, data_dir):
        """The channel scan for this kind of box"""
        return picture_scan.LiveScan(self, settings, data_dir)

    def about(self, box) -> dict:
        """What the pages show of the box, and may offer for it"""
        page = {'url': phoenix_page.page_url(box.ip_address), 'title': "Open the box's Phoenix page"}
        return {'kind': 'phoenix', 'capabilities': self.capabilities,
                'link': page,
                'links': [
                    {**page, 'label': 'Phoenix UI', 'icon': 'bi-fire'},
                    {'url': box.web_url, 'label': 'Tvheadend UI', 'icon': 'bi-broadcast',
                     'title': "Open the box's Tvheadend page"}],
                'about': f'Tvheadend on {box.ip_address}'}

    @staticmethod
    def sources(box) -> dict:
        return box.sources

    def connect(self, _settings=None) -> str:
        """Logs in; DISCONNECTED once connected or still trying, else why it could not"""
        return 'DISCONNECTED' if self.login() else self.login_error

    def not_sent(self) -> tuple:
        """Why a request was not sent, and the status to answer with"""
        return (self.last_error, 502) if self.last_error else (NOT_AVAILABLE, 501)

    def silent_for(self, terminal_id: str) -> int | None:
        """Seconds since the box last answered; None for a box not known"""
        box = self._boxes.get(terminal_id)
        return None if box is None else int(time.monotonic() - box.heard)

    @staticmethod
    def moved(url: str) -> str:
        return url

    @staticmethod
    def file_url(recording):
        return recording._file_url

    def remember_address(self, _path) -> None:
        """Nothing to keep: the address is in the settings"""

    def login(self) -> bool:
        """Connects. While the box cannot be reached (it may be starting), keeps trying in the background."""
        connected = self._connect()
        if connected or self.login_error == tvheadend.Unreachable.code:
            self._thread = threading.Thread(target=self._watch, name='phoenix', daemon=True)
            self._thread.start()
        return connected

    def _connect(self) -> bool:
        try:
            info = self.server.server_info()
            box = PhoenixBox(self, tvheadend.resolve_home(self.server.address), str(info.get('sw_version', '')))
            box.web_url = self.server.url('')
            self._read_channels(box)
            self._read_recordings(box)
            self._read_tuner_networks()
            self._read_tuners(box)
        except (tvheadend.TvheadendError, requests.RequestException) as error:
            self.login_error = getattr(error, 'code', tvheadend.Unreachable.code)
            logger.warning('Phoenix --> not connected (%s): %s', self.login_error, error)
            return False
        self.login_error = None
        self._boxes = {TERMINAL_ID: box}
        logger.info('Phoenix --> connected, Tvheadend %s, %d channels', box.server_version, len(self._channels))
        return True

    def picture(self, image_id: int) -> tuple | None:
        """(bytes, content type) of a programme's picture, or None. Not kept here: there are thousands, and the
        browser keeps those it shows."""
        try:
            body = self.server.content(f'imagecache/{int(image_id)}')
        except tvheadend.TvheadendError as error:
            logger.debug('Phoenix --> no picture %s: %s', image_id, error)
            return None
        kind = image_type(body)
        return (body, kind) if kind and len(body) <= MAX_PICTURE_BYTES else None

    def _list(self, path: str) -> list:
        """A list from Tvheadend; empty when this user may not see it"""
        try:
            return self.server.get(path, limit=ALL).get('entries', [])
        except tvheadend.NotAllowed:
            return []

    def _read_channels(self, box: PhoenixBox) -> None:
        radio = {tag['uuid'] for tag in self._list('channeltag/grid') if 'radio' in tag.get('name', '').lower()}
        channels = numbered([c for c in self._list('channel/grid') if c.get('enabled', True)])
        boxes, guide = {}, {}
        for key, channel in channels.items():
            is_radio = bool(radio.intersection(channel.get('tags') or []))
            elsewhere = not channel.get('icon_public_url') and self.logo_elsewhere(channel.get('name', ''))
            item = channel_json(key, channel, is_radio, elsewhere)
            boxes[item['id']] = Channel(item)
            guide[item['id']] = PhoenixGuideChannel(
                {'epg_id': key, 'name': item['name'], 'regions': [], 'flags': 4 if is_radio else 0}, item['image'])
        self._channels = channels
        box.sources = self._sources(channels)
        box.set_channels(boxes)
        self.epg_channels = guide

    def _read_recordings(self, box: PhoenixBox) -> None:
        """Takes the recordings, scheduled ones and series rules, and tells the pages what changed"""
        finished = numbered(self._list('dvr/entry/grid_finished'))
        upcoming = numbered(self._list('dvr/entry/grid_upcoming'))
        rules = numbered(self._list('dvr/autorec/grid'))
        links = {key: rule_link(key, rule) for key, rule in rules.items()}

        def recording(key, entry):
            url = self.server.file_url(f"dvrfile/{entry['uuid']}", entry.get('sched_status') == 'recording')
            return PhoenixRecording(box, recording_json(key, entry, links), url)

        running = {key: entry for key, entry in upcoming.items() if entry.get('sched_status') == 'recording'}
        items = {key: recording(key, entry) for key, entry in {**finished, **running}.items()}
        self._finished, self._upcoming, self._rules = finished, upcoming, rules
        before = set(box.recordings.items)
        box.recordings.replace(items, {key: recording(key, entry) for key, entry in upcoming.items()})
        box.recordings.set_series([Series(series_json(key, rule, self._channels)) for key, rule in rules.items()])
        try:
            box.set_space(self.server.disk_space())
        except tvheadend.NotAllowed:
            box.set_space(None)
        shown = (sorted(items), sorted((key, e.get('sched_status'), e.get('start')) for key, e in upcoming.items()),
                 sorted(rules))
        if self._shown not in (None, shown):
            self._publish_recordings(box, before)
        self._shown = shown

    def _publish_recordings(self, box: PhoenixBox, before: set) -> None:
        """The messages a Fetch box sends when its recordings change"""
        items = box.recordings.items
        gone = [{'id': key} for key in before - set(items)]
        if gone:
            self._publish(MessageType.RECORDINGS, MessageTypeIn.RECORDINGS_DELETE, gone)
        for key in set(items) - before:
            self._publish(MessageType.RECORDING, MessageTypeIn.RECORDING_UPDATED, items[key].to_dict())
        self._publish(MessageType.FUTURE_RECORDINGS, MessageTypeIn.FUTURE_RECORDINGS_LIST,
                      [item.to_dict() for item in box.recordings.future.values()])
        self._publish(MessageType.SERIES, MessageTypeIn.SERIES_TAG_LIST, {})

    # ---- changing what is recorded ----
    def _change(self, work) -> bool:
        """Does `work`, which returns why it cannot be done or None, then reads the recordings again"""
        with self._lock:
            self.last_error = ''
            try:
                self.last_error = work() or ''
                if not self.last_error:
                    self._read_recordings(self._boxes[TERMINAL_ID])
            except (tvheadend.TvheadendError, requests.RequestException) as error:
                logger.warning(PROBLEM, error)
                self.last_error = str(error)
            return not self.last_error

    def _recording_config(self) -> str:
        """The box's own recording settings (folder, padding): its unnamed ones, else the first"""
        configs = [c for c in self._list('dvr/config/grid') if c.get('enabled', True)]
        if not configs:
            raise tvheadend.NotAllowed('This user is not allowed to record')
        return next((c for c in configs if not c.get('name')), configs[0])['uuid']

    def record(self, program_id) -> bool:
        def work():
            if any(str(entry.get('broadcast')) == str(program_id) for entry in self._upcoming.values()):
                return None  # booked already
            self.server.post('dvr/entry/create_by_event', event_id=int(program_id),
                             config_uuid=self._recording_config())
        return self._change(work)

    def cancel(self, program_id) -> bool:
        """Stops a recording being made (keeping what there is of it), or removes a booking"""
        def work():
            found = [entry for key, entry in self._upcoming.items()
                     if str(program_id) in (str(entry.get('broadcast')), str(key))]
            for entry in found:
                action = 'stop' if entry.get('sched_status') == 'recording' else 'cancel'
                self.server.post('dvr/entry/' + action, uuid=entry['uuid'])
            return None if found else NOT_BOOKED
        return self._change(work)

    def record_series(self, link: str, channel_id) -> bool:
        def work():
            channel = self._channels.get(int(channel_id))
            rules = [rule for key, rule in self._rules.items() if rule_link(key, rule) == link]
            if rules:
                return self._recorded_elsewhere(rules[0], channel)
            if not channel or not link.startswith('T:'):
                return 'That series cannot be recorded'
            title = link[2:]
            self.server.post('dvr/autorec/create', conf=json.dumps({
                'enabled': True, 'name': title, 'title': title_pattern(title), 'channel': channel['uuid'],
                'config_name': self._recording_config(), 'record': 15,  # repeats as the recording settings say
                'comment': 'Made by FetchTVWeb'}))
        return self._change(work)

    def _recorded_elsewhere(self, rule: dict, channel: dict | None) -> str | None:
        """Why a series with a rule cannot be recorded on `channel`; None when that rule already does"""
        on = self._channels.get(number(rule['channel'])) if rule.get('channel') else None
        if not on or on is channel:
            return None
        return f"That series is already being recorded on {on.get('name', 'another channel')}"

    def cancel_series(self, link: str) -> bool:
        """Removes the rule; recordings already made stay"""
        def work():
            found = [rule for key, rule in self._rules.items() if rule_link(key, rule) == link]
            for rule in found:
                self.server.post('idnode/delete', uuid=rule['uuid'])
            return None if found else 'That series is not being recorded'
        return self._change(work)

    def delete(self, recording_ids: list) -> bool:
        """Deletes recordings and their files: only ones the box lists as made or being made"""
        def work():
            items = self._boxes[TERMINAL_ID].recordings.items
            if not all(key in items for key in recording_ids):
                return NOT_ON_BOX
            for key in recording_ids:
                entry = self._finished.get(key) or self._upcoming[key]
                self.server.post('dvr/entry/remove', uuid=entry['uuid'])
        return self._change(work)

    def _local_networks(self) -> set:
        """The networks received by a tuner: Phoenix gives Tvheadend its aerial multiplexes as streams from the box
        itself; a multiplex with no stream address is a tuner of Tvheadend's own"""
        muxes = [mux for mux in self._list('mpegts/mux/grid')
                 if str(mux.get('iptv_url') or 'http://127.0.0.1').startswith('http://127.0.0.1')]
        found = {mux.get('name'): MUX_ADDRESS.search(str(mux.get('iptv_url'))) for mux in muxes}
        self._frequencies = {name: int(match[1]) / 1_000_000 for name, match in found.items() if match}
        return {mux.get('network') for mux in muxes}

    def broadcast_names(self) -> list[tuple[str, list[str]]]:
        try:
            local = self._local_networks()
            named: dict = {}
            for mux in self._list('mpegts/mux/grid'):
                if mux.get('network') in local:
                    named[mux.get('name')] = ({str(mux.get('pnetwork_name') or '')}, [])
            for service in self._list('mpegts/service/grid'):
                if service.get('multiplex') in named:
                    broadcasters, names = named[service['multiplex']]
                    broadcasters.add(str(service.get('provider') or ''))
                    names.append(str(service.get('svcname') or ''))
        except tvheadend.TvheadendError as error:
            logger.info('The box did not say what its channels are called: %s', error)
            return []
        return [(' | '.join(sorted(broadcasters)), names) for broadcasters, names in named.values()]

    def _sources(self, channels: dict) -> dict:
        """Where each channel comes from, 'Aerial' or 'IPTV', by id; none when this user may not be told"""
        services = self._list('mpegts/service/grid')
        networks = {service['uuid']: service.get('network') for service in services}
        local = self._local_networks() if networks else set()
        frequencies = {service['uuid']: self._frequencies.get(service.get('multiplex')) for service in services}
        self._channel_frequencies = {}
        result = {}
        for key, channel in channels.items():
            network = next((networks[s] for s in channel.get('services') or [] if s in networks), None)
            frequency = next((frequencies[s] for s in channel.get('services') or [] if frequencies.get(s)), None)
            if frequency:
                self._channel_frequencies[key] = frequency
            if network and local:
                result[str(key)] = 'Aerial' if network in local else 'IPTV'
        return result

    # ---- the box's own web page, once paired with it: the version installed, the TV and the remote ----
    def use_web_token(self, token: str) -> str:
        self.web_token = token
        self.read_page()
        return next((box.phoenix_version for box in self.get_boxes().values()), '')

    def read_page(self) -> str | None:
        """Takes the version installed and what the TV is doing. The pages load the box again when what it offers, or
        whether it is in standby, has changed. Returns why it could not be read, '' when it was, or None when the
        app is not paired."""
        problem = ''
        box = self._boxes.get(TERMINAL_ID)
        if box is None or not self.web_token:
            return None
        before = box.capabilities, box.is_in_standby, box.phoenix_version
        try:
            status = phoenix_page.status(self.server.address, self.web_token)
            box.phoenix_version = status['version']
            box.set_tv(status['tv'])
            self._set_slots(box, status['tuners'])
            self._reception.take(status['tuners'])
            self._offer_remote(box, True)
        except phoenix_page.NotPaired:
            problem = FORGOTTEN
            box.phoenix_version = ''
            self._offer_remote(box, False)
            logger.warning(PROBLEM, FORGOTTEN)
        except phoenix_page.PageError as error:
            problem = str(error)  # what was read before still stands
            logger.info(PROBLEM, error)
        if before != (box.capabilities, box.is_in_standby, box.phoenix_version):
            self._publish(MessageType.BOX, MessageTypeIn.I_AM_ALIVE, {})
        return problem

    def reception(self, _box) -> dict:
        """How each aerial channel was last received, by channel id: {frequency, strength, quality, time}"""
        return {str(key): {'frequency': frequency, **self._reception.known[frequency]}
                for key, frequency in self._channel_frequencies.items() if frequency in self._reception.known}

    def note_reception(self, channel_id: int) -> None:
        """Reads how a channel being received now comes in, unless its frequency was read a short while ago"""
        frequency = self._channel_frequencies.get(channel_id)
        if frequency and not self._reception.recent(frequency):
            self.read_page()

    def _offer_remote(self, box: PhoenixBox, offered: bool) -> None:
        self.capabilities = box.capabilities = {**PhoenixClient.capabilities, 'remote': offered}

    def ask_state(self) -> bool:
        """Reads what the TV is doing now, and says so to the pages even if nothing has changed"""
        read = self._read_for_request()
        if read:
            self._publish(MessageType.BOX, MessageTypeIn.I_AM_ALIVE, {})
        return read

    def _read_for_request(self) -> bool:
        """As read_page, keeping why it failed for the answer to the request"""
        problem = self.read_page()
        self.last_error = problem or ''
        return problem == ''

    def _tell(self, action, *args) -> bool:
        """Has the box's page do something, and looks a little later at what the TV then does"""
        self.last_error = ''
        if not self.web_token:
            return False
        try:
            action(self.server.address, self.web_token, *args)
        except phoenix_page.PageError as error:
            self.last_error = FORGOTTEN if isinstance(error, phoenix_page.NotPaired) else str(error)
            logger.warning(PROBLEM, error)
            return False
        timer = threading.Timer(TV_SEC, self._say_state)
        timer.daemon = True
        timer.start()
        return True

    def _say_state(self) -> None:
        box = self._boxes.get(TERMINAL_ID)
        if box is not None and not self._stop.is_set() and self.read_page() == '':
            self._publish(MessageType.STATE, MessageTypeIn.I_AM_ALIVE, box.state_message())

    def press(self, key) -> bool:
        if key == RemoteKey.Stop:
            return self._tell(phoenix_page.stop)
        button = BUTTONS.get(key)
        if button is None:
            self.last_error = ''  # not available, rather than failed
            return False
        return self._tell(phoenix_page.press, button)

    def show_channel(self, channel_id) -> bool:
        """Shows a channel on the TV. In standby the box says yes and does nothing, so that is asked first."""
        channel = self._channels.get(int(channel_id)) if str(channel_id).isdecimal() else None
        if self.web_token and channel is None:
            self.last_error = 'The box does not have that channel'
            return False
        if not self._read_for_request():
            return False
        if self._boxes[TERMINAL_ID].is_in_standby:
            self.last_error = 'The box is in standby. Wake it first.'
            return False
        return self._tell(phoenix_page.watch, channel['uuid'])

    def program_on(self, channel_id: str) -> Program | None:
        """What the guide has on a channel now"""
        now = time.time() * 1000
        begin, finish = DEFAULT_PROGRAM_FIELDS.index('start'), DEFAULT_PROGRAM_FIELDS.index('end')
        guide, synopses, pictures = self._guide, self._synopses, self._pictures
        row = next((row for row in guide.get(channel_id, []) if row[begin] <= now < row[finish]), None)
        return None if row is None else PhoenixProgram(row, synopses, pictures)

    def _read_tuner_networks(self) -> None:
        """The networks that use a tuner; internet channels use none"""
        local = self._local_networks()
        self._tuner_networks = {
            network['networkname']: network['max_streams'] for network in self._list('mpegts/network/grid')
            if network.get('networkname') in local and network.get('max_streams')}

    def _read_tuners(self, box: PhoenixBox) -> None:
        """How many tuners are busy; nothing when this user may not be told"""
        box.tuners, self._tuner_uses = None, {}
        if not self._tuner_networks:
            return
        suffixes = tuple(f' in {name}' for name in self._tuner_networks)
        try:
            inputs = self.server.get('status/inputs').get('entries', [])
            subscriptions = self.server.get('status/subscriptions').get('entries', [])
        except tvheadend.NotAllowed:
            return
        streams = [stream for stream in (str(item.get('stream', '')) for item in inputs) if stream.endswith(suffixes)]
        total = sum(self._tuner_networks.values())
        busy = [tuner_use(stream, subscriptions) for stream in streams[:total]]
        box.tuners = {'total': total, 'in_use': len(busy), 'busy': busy}
        self._tuner_uses = {self._frequencies.get(stream.rpartition(' in ')[0]): use
                            for stream, use in zip(streams, busy, strict=False)}

    def _set_slots(self, box: PhoenixBox, tuners: list) -> None:
        """Takes each tuner as the box's own page gives it, the one kept for the TV as well"""
        if not tuners:
            return
        channel = box.dvb_channels.get(box.state.channel_id)
        slots = [tuner_slot(tuner, self._tuner_uses, channel.name if channel else '') for tuner in tuners]
        shared = [slot for slot in slots if not slot['tv']]
        box.tuners = {'busy': [], **(box.tuners or {}), 'total': len(shared),
                      'in_use': sum(not slot['free'] for slot in shared), 'slots': slots}

    def read_guide(self) -> None:
        rows, synopses, pictures = {}, {}, {}
        for event in self._list('epg/events/grid'):
            try:
                key = str(number(event['channelUuid']))
                if number(event['channelUuid']) not in self._channels:
                    continue  # a channel switched off on the box
                rows.setdefault(key, []).append(guide_row(event))
            except (KeyError, ValueError, TypeError):
                continue
            synopses[str(event['eventId'])] = event.get('description') or event.get('summary') or ''
            pictures[str(event['eventId'])] = picture_link(event.get('image'))
        start = DEFAULT_PROGRAM_FIELDS.index('start')
        for programmes in rows.values():
            programmes.sort(key=lambda row: row[start])
        self._guide, self._synopses, self._pictures = rows, synopses, pictures
        self._guide_read = time.monotonic()
        logger.info('Phoenix --> guide read, %d listings', len(synopses))

    def read_logos(self) -> None:
        """Fetches the logos ahead of the pages, which ask for all of them at once"""
        for key in self._channels:  # replaced, never changed, when read again
            if self._stop.is_set():
                return
            self.logo(key)

    def check(self) -> None:
        """Keeps up with the box, saying it is still there as a Fetch box's messages do; connects if it has not yet.
        A BOX message makes the pages load everything again."""
        if not self._boxes and not self._connect():
            return
        box = self._boxes[TERMINAL_ID]
        try:
            self.server.server_info()
            box.heard = time.monotonic()  # nothing is said while it does not answer, as with a Fetch box
            changed = False
            if time.monotonic() - self._guide_read >= GUIDE_SEC or not self._guide_read:
                self._read_channels(box)
                self.read_guide()
                self.read_logos()
                self._read_tuner_networks()
                changed = True
            with self._lock:
                self._read_recordings(box)
            self._read_tuners(box)
            self.read_page()
        except (tvheadend.TvheadendError, requests.RequestException) as error:
            logger.warning(PROBLEM, error)
            return
        if changed:
            self._publish(MessageType.BOX, MessageTypeIn.I_AM_ALIVE, {})
        else:
            self._publish(MessageType.STATE, MessageTypeIn.I_AM_ALIVE, box.state_message())

    def _publish(self, group, command, message) -> None:
        item = SubscriberMessage(int(time.time() * 1000), message, group, command, TERMINAL_ID)
        with self._lock:
            self._sequence += 1
            item.sequence = self._sequence
            self._messages.append(item)

    def _watch(self) -> None:
        wait, release_due = 0, 0.0  # the guide is read at once
        while not self._stop.wait(wait):
            wait = self.interval
            try:
                box = self._boxes.get(TERMINAL_ID)
                if box and time.monotonic() >= release_due:
                    release_due = time.monotonic() + RELEASE_SEC
                    box.latest_release = phoenix_release.latest() or box.latest_release
                self.check()
            except Exception:  # keep watching whatever the box sends
                logger.exception('Phoenix --> could not check the box')

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self.server.close()
