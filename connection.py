"""Which box the app talks to, as chosen on the Settings page: DATA_DIR/connection.json.

It holds a login the app has to use again, so it is readable only by the app and is never sent back to a browser.
Without the file, the Fetch login in .env is used.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import discovery
import tvheadend

logger = logging.getLogger(__name__)

FETCH = 'fetch'
PHOENIX = 'phoenix'
MAX_TEXT = 200


class SettingsError(ValueError):
    """Something in the settings given needs putting right"""


def load(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        logger.warning('Ignoring %s: %s', path, error)
        return {}
    return data if isinstance(data, dict) else {}


def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.unlink(missing_ok=True)
    with os.fdopen(os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'w', encoding='utf-8') as file:
        file.write(json.dumps(data, indent=1) + '\n')
    temporary.replace(path)


def _text(given: dict, name: str) -> str:
    value = given.get(name, '')
    if not isinstance(value, str) or len(value) > MAX_TEXT:
        raise SettingsError(f'{name} is not right')
    return value


def phoenix_settings(given: dict, saved: dict) -> dict:
    """The Phoenix settings to use. The saved password is used only for the same address, port and user."""
    address = _text(given, 'address').strip()
    username = _text(given, 'username').strip()
    password = _text(given, 'password')
    if not address:
        raise SettingsError('Give the box\'s address')
    port = _port(given.get('port'), tvheadend.DEFAULT_PORT)
    if not username:
        raise SettingsError('Give the username')
    if not password:
        same = saved.get('type') == PHOENIX and (saved.get('address'), saved.get('port'), saved.get('username')) == (
            address, port, username)
        if not same:
            raise SettingsError('Type the password (needed again when the address, port or user changes)')
        password = saved.get('password', '')
    return {'type': PHOENIX, 'address': address, 'port': port, 'username': username, 'password': password}


def fetch_settings(given: dict, saved: dict) -> dict:
    """The Fetch settings to use: blank fields keep what was saved (or, with nothing saved, what is in .env)"""
    result = {'type': FETCH}
    for name in ('activation_code', 'pin'):
        value = _text(given, name).strip() or saved.get(name)
        if value:
            result[name] = value
    # the box's address is not secret and is shown, so a blank one means "as Fetch says" rather than "as before"
    if 'address' in given:
        address = _text(given, 'address').strip()
        port = given.get('port')
    else:
        address, port = (saved.get('address', ''), saved.get('port')) if saved.get('type') == FETCH else ('', None)
    if address:
        result.update(address=_home_address(address), port=_port(port, discovery.FETCH_PORT))
    return result


def _home_address(text: str) -> str:
    try:
        address = ipaddress.ip_address(text)
    except ValueError as error:
        raise SettingsError('The box\'s address is a number such as 192.168.1.10') from error
    if address.version != 4 or not tvheadend.is_home_address(address):
        raise SettingsError('The box\'s address has to be on a home network')
    return str(address)


def _port(value, default: int) -> int:
    try:
        port = int(value or default)
    except (TypeError, ValueError):
        port = 0
    if not 0 < port < 65536:
        raise SettingsError('The port is a number from 1 to 65535')
    return port


def relocate(url: str, address: str, port: int) -> str:
    """`url` with the box's address and port replaced: for a box that is not where Fetch says it is"""
    parts = urlsplit(url)
    return urlunsplit(parts._replace(netloc=f'{address}:{port}'))


def public(saved: dict, env=os.environ, seen: str = '') -> dict:
    """What a browser may see of the settings: never a password, PIN or activation code"""
    kind = saved.get('type') or FETCH
    mine, fetch = (saved, {}) if kind == PHOENIX else ({}, saved)
    return {
        'type': kind,
        'saved': bool(saved),
        'address': mine.get('address', ''),
        'port': mine.get('port', tvheadend.DEFAULT_PORT),
        'fetch_address': fetch.get('address', ''),
        'fetch_port': fetch.get('port', discovery.FETCH_PORT),
        'fetch_seen': seen,  # where Fetch last said the box was
        'username': saved.get('username', ''),
        'has_password': bool(saved.get('password')),
        'has_fetch_login': bool((saved.get('activation_code') or env.get('ACTIVATION_CODE')) and
                                (saved.get('pin') or env.get('PIN'))),
    }


def remember_box(path: Path, boxes) -> None:
    """Keeps the Fetch box's address: after an upgrade to Phoenix it is the first place to look"""
    for box in boxes:
        try:
            address = str(ipaddress.ip_address(box.ip_address))
        except (ValueError, TypeError, AttributeError):
            continue
        if last_box(path) != address:
            save(path, {'address': address})
        return


def last_box(path: Path) -> str:
    return str(load(path).get('address', ''))
