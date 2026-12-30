"""A Phoenix box (a Fetch box running Tvheadend) in the shape pyfetchtv gives a Fetch box, so the rest of the app
works with either. So far it connects and reports the box; its guide and recordings come next."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque

from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.json_objects.set_top_box import SetTopBox

import tvheadend

logger = logging.getLogger(__name__)

TERMINAL_ID = 'phoenix'
CHECK_SEC = 30
MAX_MESSAGES = 100
GIGABYTE = 1024 ** 3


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


class PhoenixBox(SetTopBox):
    def __init__(self, ip_address: str, version: str, space: tuple | None):
        free, total = space or (0, 0)
        super().__init__({
            'sysInfo': {'terminalId': TERMINAL_ID, 'label': 'Phoenix', 'hardwareName': 'Phoenix',
                        'hardwareType': 'Tvheadend'},
            'ipAddress': ip_address,
            'state': {'playBackState': 'IDLE'},
            # in GB, as a Fetch box gives them
            'storageInfo': {'freeSize': free / GIGABYTE, 'recordingsAllocation': total / GIGABYTE},
        })
        # these go to the pages with the rest of the box: what they should not offer
        self.capabilities = {'remote': False, 'recordings': False}
        self.server_version = version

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

    def get_epg(self, for_date=None) -> dict:
        return {}

    def find_program(self, name: str) -> list:
        return []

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
            try:
                space = self.server.disk_space()
            except tvheadend.NotAllowed:
                space = None
            box = PhoenixBox(tvheadend.resolve_home(self.server.address), str(info.get('sw_version', '')), space)
        except tvheadend.TvheadendError as error:
            self.login_error = error.code
            logger.warning('Phoenix --> not connected (%s): %s', error.code, error)
            return False
        self.login_error = None
        self._boxes = {TERMINAL_ID: box}
        logger.info('Phoenix --> connected, Tvheadend %s', box.server_version)
        return True

    def check(self) -> None:
        """Says the box is still there, as a Fetch box's messages do; connects if it has not yet"""
        if not self._boxes:
            self._connect()
            return
        try:
            self.server.server_info()
        except tvheadend.TvheadendError as error:
            logger.warning('Phoenix --> %s', error)
            return
        self._publish(MessageType.STATE, MessageTypeIn.I_AM_ALIVE, self._boxes[TERMINAL_ID].state.to_dict())

    def _publish(self, group, command, message) -> None:
        item = SubscriberMessage(int(time.time() * 1000), message, group, command, TERMINAL_ID)
        self._sequence += 1
        item.sequence = self._sequence
        self._messages.append(item)

    def _watch(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.check()
            except Exception:  # keep watching whatever the box sends
                logger.exception('Phoenix --> could not check the box')

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self.server.close()
