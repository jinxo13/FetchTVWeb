"""Calls to the relay's setup part, which adds Dispatcharr's channels to Tvheadend for the Setup page."""
import logging
import os
from urllib.parse import urlsplit

import requests

import connections
from backends import tvheadend
from services import setup_checks
from storage import saved_connection

logger = logging.getLogger(__name__)
TIMEOUT_SEC = 180  # listing the channels reads Dispatcharr's whole guide
UPDATE = 'This relay cannot be set up from here: update it, and give it the same SETUP_TOKEN'


class Refused(Exception):
    """What cannot be done, with the HTTP status and words for the user"""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def token() -> str:
    return (os.getenv('SETUP_TOKEN') or '').strip()


def _at_home(address: str) -> bool:
    """The saved box password goes only to a relay on the home network"""
    try:
        tvheadend.resolve_home(urlsplit(address).hostname or '')
    except (tvheadend.TvheadendError, ValueError):
        return False
    return True


def call(path: str, body: dict | None = None, relay: str = '') -> dict:
    """The relay's answer to a setup call, as the relay at the address given or chosen before"""
    if not token():
        raise Refused('Run ./setup.sh on the server first, then ./restart.sh')
    relay = relay or setup_checks.choices()['relay_url']
    if not relay:
        raise Refused("Give Dispatcharr's and the relay's addresses first")
    if not _at_home(relay):
        raise Refused('The relay must be at an address on your home network', 400)
    try:
        answer = requests.request('GET' if body is None else 'POST', relay + path, json=body, timeout=TIMEOUT_SEC,
                                  headers={'Authorization': f'Bearer {token()}'}, allow_redirects=False)
        if answer.status_code == 404:
            raise Refused(UPDATE)
        if answer.status_code == 401:
            raise Refused('The relay has another SETUP_TOKEN: run ./setup.sh, then ./restart.sh')
        found = answer.json()
        if answer.status_code != 200:
            # a refused box login is not a refused login here, which a 403 would say
            raise Refused(str(found['error']), 422)
        return dict(found)
    except (requests.RequestException, ValueError, KeyError, TypeError) as err:
        logger.warning('The relay did not answer %s: %s', path, type(err).__name__)
        raise Refused('The relay does not answer at that address', 502) from err


def _on_this_computer(relay: str) -> bool:
    """Whether the relay is on FetchTVWeb's own computer, at the address ./setup.sh gave it"""
    own = (os.getenv('BIND_ADDRESS') or '').strip()
    return bool(own) and urlsplit(relay).hostname == own


def box(given: dict) -> dict:
    """How the relay reaches Tvheadend: the saved box, or an admin login given for this once. The saved password goes
    only to a relay on this computer, so that another address cannot be typed in to collect it."""
    saved = saved_connection.of_type(saved_connection.load(connections.connection_file()), saved_connection.PHOENIX)
    if not saved.get('address'):
        raise Refused('Connect your Phoenix box first')
    user, password = given.get('user'), given.get('password')
    if not (isinstance(user, str) and user.strip() and isinstance(password, str)):
        if not _on_this_computer(setup_checks.choices()['relay_url']):
            raise Refused('Give the Tvheadend admin login: the saved one is sent only to a relay on this computer', 422)
        user, password = saved.get('username') or '', saved.get('password') or ''
    box_client = tvheadend.Tvheadend(saved['address'], saved.get('port') or 9981, user, password)
    try:
        address = box_client.url('').rstrip('/')
    except tvheadend.TvheadendError as err:
        raise Refused(str(err), 422) from err
    return {'tvheadend': address, 'user': user, 'password': password}
