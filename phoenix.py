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

import requests
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.helpers.similarity import trigram_similarity
from pyfetchtv.api.json_objects.channel import Channel
from pyfetchtv.api.json_objects.epg import DEFAULT_PROGRAM_FIELDS, Program
from pyfetchtv.api.json_objects.epg_channel import EpgChannel
from pyfetchtv.api.json_objects.recording import Recording
from pyfetchtv.api.json_objects.series import Series
from pyfetchtv.api.json_objects.set_top_box import SetTopBox

import phoenix_release
import picture_scan
import tvheadend

logger = logging.getLogger(__name__)

PROBLEM = 'Phoenix --> %s'
NOT_AVAILABLE = 'Not available on a Phoenix box'
TERMINAL_ID = 'phoenix'
CHECK_SEC = 30
GUIDE_SEC = 3600
SOON_SEC = 3 * 60  # a recording about to start
RELEASE_SEC = 6 * 3600  # how often GitHub is asked for the latest Phoenix
MAX_MESSAGES = 100
GIGABYTE = 1024 ** 3
ALL = 100_000  # Tvheadend's lists give 50 entries unless asked for more
FIND_MIN_MATCH = 0.2
IMAGE_PATH = re.compile(r'imagecache/\d+')
# what a logo starts with; anything else is not passed on
IMAGE_TYPES = ((b'\x89PNG', 'image/png'), (b'\xff\xd8\xff', 'image/jpeg'), (b'GIF8', 'image/gif'),
               (b'<svg', 'image/svg+xml'), (b'<?xml', 'image/svg+xml'))
# the first half of a DVB content type
GENRES = {1: 'Movie', 2: 'News', 3: 'Entertainment', 4: 'Sport', 5: 'Children', 6: 'Music', 7: 'Arts',
          8: 'Current affairs', 9: 'Education', 10: 'Lifestyle'}
# what a title must have escaped to be matched as it is (Tvheadend rules are regular expressions)
SPECIAL = re.compile(r'[.^$*+?{}\[\]\\|()]')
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


def tuner_use(stream: str, subscriptions: list) -> dict:
    """What is using the tuner that receives `stream`: {channels, use}"""
    # an input calls it "<multiplex> in <network>"; a subscription's service is "<input>/<network>/<multiplex>/<channel>"
    mux, _, network = stream.rpartition(' in ')
    users = [item for item in subscriptions if f'/{network}/{mux}/' in str(item.get('service', ''))]
    use = WATCHING_USE if users else ''
    if any(str(item.get('title', '')).startswith('DVR') for item in users):
        use = RECORDING_USE
    return {'channels': sorted({str(item['channel']) for item in users if item.get('channel')}), 'use': use}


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


class PhoenixGuideChannel(EpgChannel):
    """A guide channel whose logo comes through the app, not from Fetch"""

    def __init__(self, json: dict, logo: str):
        super().__init__(json)
        self._logo = logo

    @property
    def image_url(self) -> str:
        return self._logo


class PhoenixRecording(Recording):
    """A recording, which also knows where its file is"""

    def __init__(self, box, json: dict, file_url):
        super().__init__(box, json)
        self._file_url = file_url


def channel_json(key: int, channel: dict, radio: bool) -> dict:
    return {'id': str(key), 'epg_id': key, 'name': channel.get('name', ''), 'number': channel.get('number') or 0,
            'image': f'logo?channel_id={key}' if channel.get('icon_public_url') else '', 'isRecordable': True,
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


class PhoenixBox(SetTopBox):
    def __init__(self, client: 'PhoenixClient', ip_address: str, version: str):
        super().__init__({
            'sysInfo': {'terminalId': TERMINAL_ID, 'label': 'Phoenix', 'hardwareName': 'Phoenix',
                        'hardwareType': 'Tvheadend'},
            'ipAddress': ip_address,
            'state': {'playBackState': 'IDLE'},
        })
        self._client = client
        # these go to the pages with the rest of the box: what they should not offer
        self.capabilities = PhoenixClient.capabilities
        self.server_version = version
        self.tuners = None  # {'total', 'in_use', 'busy': [{'channels', 'use'}]}, when the box says
        self.web_url = ''  # Tvheadend's own pages
        self.heard = time.monotonic()  # when it last answered
        self.latest_release = None  # {'version', 'url'} of the newest Phoenix

    def state_message(self) -> dict:
        """What the pages are told of the box every so often"""
        state = self.state.to_dict()
        if self.tuners:
            state['tuners'] = self.tuners
        return state

    def set_space(self, space: tuple | None) -> None:
        free, total = space or (0, 0)
        # in GB, as a Fetch box gives them
        self.storage.set_value('$.freeSize', free / GIGABYTE)
        self.storage.set_value('$.recordingsAllocation', total / GIGABYTE)

    def get_current_program(self):
        return None

    # Nothing on the network works a Phoenix box's remote: nothing is sent
    def send_key(self, *_args) -> bool:
        return False

    play_channel = send_key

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
        return False


class PhoenixClient:
    """Stands where pyfetchtv's FetchTV does"""
    account = None

    def __init__(self, address: str, port: int, username: str, password: str, interval: float = CHECK_SEC):
        self.server = tvheadend.Tvheadend(address, port, username, password)
        self.interval = interval
        self.login_error: str | None = None
        self.epg_channels: dict = {}
        self.epg_regions: dict = {}
        self._boxes: dict = {}
        self._channels: dict = {}  # by number
        self._guide: dict = {}  # guide channel id: rows, in time order
        self._synopses: dict = {}
        self._guide_read = 0.0
        self._shown = None  # what the recordings looked like last time
        self._upcoming: dict = {}  # Tvheadend's entries and rules, by number
        self._finished: dict = {}
        self._rules: dict = {}
        self._lock = threading.RLock()  # reading and changing the recordings
        self.last_error = ''  # why the box did not do the last thing asked
        self._logos: dict = {}
        self._tuner_networks: dict = {}  # name: how many of its multiplexes can be received at once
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
        guide, synopses = self._guide, self._synopses
        return {key: [Program(row, synopses) for row in rows if row[finish] >= start and row[begin] <= end]
                for key, rows in guide.items()}

    def find_program(self, name: str) -> list:
        """One result for each time a programme is on, with each channel showing it then. A repeat is another
        listing to record, not another channel; feeds differ in their capitals."""
        guide, synopses = self._guide, self._synopses
        recorded = {number(rule['channel']) for rule in self._rules.values() if rule.get('channel')}

        def preferred(item):
            """Of two channels of one name, the one with a series recording, else the first on the box"""
            key = int(item[0])
            return key not in recorded, self._channels.get(key, {}).get('number') or 0

        results: dict = {}
        for epg_id, rows in sorted(guide.items(), key=preferred):
            channel_name = self._channels.get(int(epg_id), {}).get('name') or epg_id
            for program in (Program(row, synopses) for row in rows):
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
            kind = next((kind for start, kind in IMAGE_TYPES if body.startswith(start)), None)
            self._logos[path] = (body, kind) if kind else None
        return self._logos[path]

    def channel_name(self, channel_id: int) -> str | None:
        channel = self._channels.get(channel_id)
        return None if channel is None else channel.get('name', '')

    def live_url(self, channel_id: int):
        """Where to read a channel as it is broadcast, or None for a channel the box does not have"""
        channel = self._channels.get(channel_id)
        if channel is None:
            return None
        return self.server.file_url(f"stream/channel/{channel['uuid']}?profile=pass")

    def busy_reason(self) -> str:
        """Why a channel should not be opened just for a look: something is recording, or about to"""
        for entry in self._upcoming.values():
            if entry.get('sched_status') == 'recording' or \
                    0 <= (entry.get('start_real') or entry.get('start') or 0) - time.time() < SOON_SEC:
                return f"Recording {entry.get('disp_title', '')}".strip()
        return ''

    # ---- connecting and keeping up to date ----
    # ---- what the app asks of either kind of box (see fetch_system.py) ----
    terminal_id = TERMINAL_ID
    capabilities = {'remote': False, 'live': True, 'pending_delete': False, 'storage': False,
                    'series_one_channel': True, 'regions': False, 'scan_records': False}

    def scanner(self, settings, data_dir):
        """The channel scan for this kind of box"""
        return picture_scan.LiveScan(self, settings, data_dir)

    def about(self, box) -> dict:
        """What the pages show of the box, and may offer for it"""
        return {'kind': 'phoenix', 'capabilities': self.capabilities,
                'link': {'url': box.web_url, 'title': "Open the box's Tvheadend page"},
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
            item = channel_json(key, channel, is_radio)
            boxes[item['id']] = Channel(item)
            guide[item['id']] = PhoenixGuideChannel(
                {'epg_id': key, 'name': item['name'], 'regions': [], 'flags': 4 if is_radio else 0}, item['image'])
        self._channels = channels
        box.sources = self._sources(channels)
        box.dvb_channels.clear()
        box.dvb_channels.update(boxes)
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
        box.recordings.items.clear()
        box.recordings.items.update(items)
        box.recordings.future.clear()
        box.recordings.future.update({key: recording(key, entry) for key, entry in upcoming.items()})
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
        return {mux.get('network') for mux in self._list('mpegts/mux/grid')
                if str(mux.get('iptv_url') or 'http://127.0.0.1').startswith('http://127.0.0.1')}

    def _sources(self, channels: dict) -> dict:
        """Where each channel comes from, 'Aerial' or 'IPTV', by id; none when this user may not be told"""
        networks = {service['uuid']: service.get('network') for service in self._list('mpegts/service/grid')}
        local = self._local_networks() if networks else set()
        result = {}
        for key, channel in channels.items():
            network = next((networks[s] for s in channel.get('services') or [] if s in networks), None)
            if network and local:
                result[str(key)] = 'Aerial' if network in local else 'IPTV'
        return result

    def _read_tuner_networks(self) -> None:
        """The networks that use a tuner; internet channels use none"""
        local = self._local_networks()
        self._tuner_networks = {
            network['networkname']: network['max_streams'] for network in self._list('mpegts/network/grid')
            if network.get('networkname') in local and network.get('max_streams')}

    def _read_tuners(self, box: PhoenixBox) -> None:
        """How many tuners are busy; nothing when this user may not be told"""
        box.tuners = None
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

    def read_guide(self) -> None:
        rows, synopses = {}, {}
        for event in self._list('epg/events/grid'):
            try:
                key = str(number(event['channelUuid']))
                if number(event['channelUuid']) not in self._channels:
                    continue  # a channel switched off on the box
                rows.setdefault(key, []).append(guide_row(event))
            except (KeyError, ValueError, TypeError):
                continue
            synopses[str(event['eventId'])] = event.get('description') or event.get('summary') or ''
        start = DEFAULT_PROGRAM_FIELDS.index('start')
        for programmes in rows.values():
            programmes.sort(key=lambda row: row[start])
        self._guide, self._synopses = rows, synopses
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
        except (tvheadend.TvheadendError, requests.RequestException) as error:
            logger.warning(PROBLEM, error)
            return
        if changed:
            self._publish(MessageType.BOX, MessageTypeIn.I_AM_ALIVE, {})
        else:
            self._publish(MessageType.STATE, MessageTypeIn.I_AM_ALIVE, box.state_message())

    def _publish(self, group, command, message) -> None:
        item = SubscriberMessage(int(time.time() * 1000), message, group, command, TERMINAL_ID)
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
