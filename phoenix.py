"""A Phoenix box (a Fetch box running Tvheadend) in the shape pyfetchtv gives a Fetch box, so the rest of the app
works with either.

It reads the guide, channels and recordings, and gives the recordings and live channels to play. Booking, cancelling
and deleting are not there yet: those calls send nothing.

The app and its pages use numbers for ids, Tvheadend 32-character ones: see number().
"""
from __future__ import annotations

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
import tvheadend

logger = logging.getLogger(__name__)

TERMINAL_ID = 'phoenix'
CHECK_SEC = 30
GUIDE_SEC = 3600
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
SEASON = re.compile(r'Season (\d+)')
EPISODE = re.compile(r'Episode (\d+)')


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


def recording_json(key: int, entry: dict) -> dict:
    episode = str(entry.get('episode_disp') or '')
    season, part = SEASON.search(episode), EPISODE.search(episode)
    start, stop = entry.get('start', 0), entry.get('stop', 0)
    channel = entry.get('channel')
    autorec = entry.get('autorec')
    return {
        'id': key, 'diskId': key, 'name': entry.get('disp_title', ''),
        'channelId': str(number(channel)) if channel else '', 'channelName': entry.get('channelname', ''),
        'programId': entry.get('broadcast', 0), 'epgProgramId': entry.get('broadcast', 0),
        'description': entry.get('disp_description', ''), 'episodeTitle': entry.get('disp_subtitle', ''),
        'seriesNumber': season[1] if season else '', 'episodeNumber': part[1] if part else '',
        'seriesLinkId': str(number(autorec)) if autorec else '',
        'programStartDate': start * 1000, 'programEndDate': stop * 1000,
        'startDate': entry.get('start_real', start) * 1000, 'endDate': entry.get('stop_real', stop) * 1000,
        # in KB, as a Fetch box gives it; one only just started counts, so that it is listed
        'size': max(1, entry.get('filesize', 0) // 1024),
    }


def series_json(key: int, rule: dict, channels: dict) -> dict:
    channel = channels.get(number(rule['channel'])) if rule.get('channel') else None
    return {'id': str(key), 'name': rule.get('title') or rule.get('name', ''),
            'channelId': str(number(rule['channel'])) if channel else '',
            'channelName': channel.get('name', '') if channel else '',
            'channelNumber': channel.get('number', 0) if channel else 0}


def guide_row(event: dict) -> list:
    """A listing as a row of Fetch's guide, in DEFAULT_PROGRAM_FIELDS order"""
    genres = event.get('genre') or []
    values = {
        'id': event['eventId'], 'program_id': event['eventId'], 'synopsis_id': event['eventId'],
        'title': event.get('title', ''), 'start': event['start'] * 1000, 'end': event['stop'] * 1000,
        'rating': str(event.get('ageRating') or ''), 'warnings': '', 'flags': 0,
        'genre': GENRES.get(genres[0] >> 4, '') if genres else '', 'series_link': '',
        'episode_title': event.get('subtitle', ''), 'series_no': str(event.get('seasonNumber') or ''),
        'episode_no': str(event.get('episodeNumber') or ''), 'series_id': '',
    }
    return [values.get(name, '') for name in DEFAULT_PROGRAM_FIELDS]


class PhoenixBox(SetTopBox):
    def __init__(self, ip_address: str, version: str):
        super().__init__({
            'sysInfo': {'terminalId': TERMINAL_ID, 'label': 'Phoenix', 'hardwareName': 'Phoenix',
                        'hardwareType': 'Tvheadend'},
            'ipAddress': ip_address,
            'state': {'playBackState': 'IDLE'},
        })
        # these go to the pages with the rest of the box: what they should not offer
        self.capabilities = {'remote': False, 'booking': False, 'delete': False, 'scan': False, 'live': True}
        self.server_version = version
        self.tuners = None  # {'total', 'in_use'}, when the box says
        self.web_url = ''  # Tvheadend's own pages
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

    # Nothing on the network controls a Phoenix box, and booking is not there yet: nothing is sent
    def send_key(self, *_args) -> bool:
        return False

    play_channel = record_program = record_series = cancel_recording = cancel_series = delete_recordings = send_key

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
        guide, synopses = self._guide, self._synopses
        results = {}
        for epg_id, rows in guide.items():
            for row in rows:
                program = Program(row, synopses)
                match = max(trigram_similarity(program.title or '', name),
                            trigram_similarity(program.episode_title or '', name))
                if match > FIND_MIN_MATCH:
                    found = results.setdefault(hash(program), {'match': match, 'program': program,
                                                               'program_ids': [], 'epg_channels': []})
                    found['epg_channels'].append(epg_id)
                    found['program_ids'].append(program.program_id)
        return sorted(results.values(), reverse=True, key=lambda item: item['match'])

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

    # ---- connecting and keeping up to date ----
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
            box = PhoenixBox(tvheadend.resolve_home(self.server.address), str(info.get('sw_version', '')))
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
        box.dvb_channels.clear()
        box.dvb_channels.update(boxes)
        self.epg_channels = guide

    def _read_recordings(self, box: PhoenixBox) -> bool:
        """Takes the recordings, scheduled ones and series rules. True if they differ from last time."""
        finished = numbered(self._list('dvr/entry/grid_finished'))
        upcoming = numbered(self._list('dvr/entry/grid_upcoming'))
        rules = numbered(self._list('dvr/autorec/grid'))

        def recording(key, entry):
            url = self.server.file_url(f"dvrfile/{entry['uuid']}", entry.get('sched_status') == 'recording')
            return PhoenixRecording(box, recording_json(key, entry), url)

        running = {key: entry for key, entry in upcoming.items() if entry.get('sched_status') == 'recording'}
        items = {key: recording(key, entry) for key, entry in {**finished, **running}.items()}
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
        changed, self._shown = shown != self._shown, shown
        return changed

    def _read_tuner_networks(self) -> None:
        """The networks that use a tuner. Phoenix gives Tvheadend its aerial multiplexes as streams from the box
        itself; a multiplex with no stream address is a tuner of Tvheadend's own. Internet channels use none."""
        local = {mux.get('network') for mux in self._list('mpegts/mux/grid')
                 if str(mux.get('iptv_url') or 'http://127.0.0.1').startswith('http://127.0.0.1')}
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
        except tvheadend.NotAllowed:
            return
        used = sum(str(item.get('stream', '')).endswith(suffixes) for item in inputs)
        total = sum(self._tuner_networks.values())
        box.tuners = {'total': total, 'in_use': min(used, total)}

    def read_guide(self) -> None:
        rows, synopses = {}, {}
        for event in self._list('epg/events/grid'):
            try:
                key = str(number(event['channelUuid']))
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
            changed = False
            if time.monotonic() - self._guide_read >= GUIDE_SEC or not self._guide_read:
                self._read_channels(box)
                self.read_guide()
                self.read_logos()
                self._read_tuner_networks()
                changed = True
            changed = self._read_recordings(box) or changed
            self._read_tuners(box)
        except (tvheadend.TvheadendError, requests.RequestException) as error:
            logger.warning('Phoenix --> %s', error)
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
