"""A Fetch box, through pyfetchtv: see base.py for what each method is for."""
from __future__ import annotations

import logging
import os
import time
from pathlib import Path

from backends import discovery, problems
from backends.base import Backend
from scanning import channel_scan
from storage import saved_connection

logger = logging.getLogger(__name__)

NOT_SENT = 'Not connected to FetchTV just now, so nothing was sent to the box. Try again in a moment.'
TEST_SEC = 15  # how long a connection test waits for a box's channels
LOGIN_NAMES = ('activation_code', 'pin')


def login_of(settings: dict | None) -> list:
    """The activation code and PIN that `settings` come to: their own, or else those in .env"""
    return [((settings or {}).get(name) or os.getenv(name.upper()) or '') for name in LOGIN_NAMES]


class FetchBackend(Backend):
    """A pyfetchtv client, with the box's address as the Settings page gives it, if it does"""

    # 'regions': its ids are tagged by region; 'scan_records': its channel scan tests by recording;
    # 'channel_from_menu': can be told to show a channel while the TV shows none
    capabilities = {'remote': True, 'live': False, 'pending_delete': True, 'storage': True,
                    'series_one_channel': False, 'regions': True, 'scan_records': True,
                    'channel_from_menu': False}

    def __init__(self, client, address: tuple | None = None):
        self.client = client
        self.address = address  # (address, port), or None to go where Fetch says

    def connect(self, settings: dict | None) -> str:
        """Logs in, with the login in `settings` or else in .env"""
        if (settings or {}).get('address') and settings.get('type') == saved_connection.FETCH:
            self.address = (settings['address'], settings['port'])
        code, pin = login_of(settings)
        if not code or not pin:
            return problems.NO_BOX
        if self.client.login(code, pin):
            return 'DISCONNECTED'
        return self.client.login_error or 'LOGIN_FAILED'

    def close(self) -> None:
        self.client.close()

    # ---- as pyfetchtv has them ----
    @property
    def is_connected(self) -> bool:
        return self.client.is_connected

    def get_boxes(self) -> dict:
        return self.client.get_boxes()

    def get_box(self, terminal_id: str):
        return self.client.get_box(terminal_id)

    def get_epg(self, for_date=None) -> dict:
        return self.client.get_epg(for_date)

    def find_program(self, name: str) -> list:
        return self.client.find_program(name)

    @property
    def epg_channels(self) -> dict:
        return self.client.epg_channels

    @property
    def epg_regions(self) -> dict:
        return self.client.epg_regions

    @property
    def messages(self) -> list:
        return self.client.messages

    @property
    def account(self):
        return self.client.account

    # ---- what differs from a Phoenix box ----
    def not_sent(self) -> tuple:
        """Why a request was not sent, and the status to answer with. pyfetchtv sends nothing while its connection
        to Fetch is down, and does not send it later."""
        return NOT_SENT, 503

    def silent_for(self, terminal_id: str) -> int | None:
        """Seconds since a box last sent anything, if that is known. pyfetchtv keeps a box that has gone quiet."""
        heard = [m.time for m in self.client.messages if m.terminal_id == terminal_id]
        return max(0, int(time.time()) - max(heard)) if heard else None

    def about(self, box) -> dict:
        """What the pages show of a box, and may offer for it"""
        return {'kind': saved_connection.FETCH, 'capabilities': self.capabilities,
                'link': {'url': 'https://www.fetchtv.com.au/', 'title': "Open Fetch's website"},
                'about': f'{box.hardware.name} ({box.hardware.type}) - {box.ip_address}'}

    def scanner(self, settings, data_dir: Path):
        """The channel scan for this kind of box"""
        return channel_scan.ChannelScan(self.client, settings, data_dir, url_of=self.moved)

    def moved(self, url: str) -> str:
        """`url` at the address given on the Settings page, if one was; only with one box, as one address was
        given"""
        if self.address is None or len(self.client.get_boxes()) > 1:
            return url
        return saved_connection.relocate(url, *self.address)

    def file_url(self, recording) -> str:
        """Where the box serves a recording's file. The .mpg is needed while it is still being recorded: without it
        the box answers 404 until the recording has finished (as FetchTV-PVR and the channel scan found)."""
        return self.moved(recording.dlna_url + '.mpg')

    def remember_address(self, path: Path) -> None:
        saved_connection.remember_box(path, self.client.get_boxes().values())


# ---- trying a connection, a step at a time, as phoenix.probe does ----
def probe(settings: dict, saved: dict, current, create_client, last_address: str) -> dict:
    """`current` is the FetchBackend in use, or None; `create_client` makes a client to try a login with"""
    result = {'ok': False, 'message': '', 'name': '', 'channels': 0, 'steps': {}}
    boxes = _try_login(login_of(settings), login_of(saved), current, create_client, result)
    address = settings.get('address') or next((box.ip_address for box in boxes if box.ip_address), '') \
        or last_address
    if address:
        found = discovery.probe_fetch(address, settings.get('port') or discovery.FETCH_PORT)
        result['steps']['reached'] = bool(found)
        result['name'] = found['name'] if found else ''
        if not found and not result['message']:
            result['message'] = f'No Fetch box answered at {address}'
    return result


def _try_login(login: list, in_use: list, current, create_client, result: dict) -> list:
    """Notes in `result` whether the login works and has channels, and returns its boxes. A second login would
    disconnect the one in use, so while connected only that one can be tried."""
    connected = current is not None and current.client.is_connected
    if connected and login != in_use:
        result['message'] = 'Save to try a different login while FetchTV is connected'
        return list(current.client.get_boxes().values())
    client = current.client if connected else create_client()
    try:
        result['ok'] = result['steps']['login'] = connected or bool(all(login) and client.login(*login))
        if not result['ok']:
            result['message'] = problems.explain(client.login_error if all(login) else problems.NO_LOGIN)
            return []
        boxes = _wait_for_channels(client)
        result['channels'] = max((len(box.dvb_channels) for box in boxes), default=0)
        result['steps']['channels'] = result['channels'] > 0
        return boxes
    finally:
        if not connected:
            client.close()


def _wait_for_channels(client) -> list:
    """The boxes of a login, once their channels have arrived, or when they have had long enough"""
    deadline = time.monotonic() + TEST_SEC
    while True:
        boxes = list(client.get_boxes().values())
        if any(box.dvb_channels for box in boxes) or time.monotonic() > deadline:
            return boxes
        time.sleep(0.5)
