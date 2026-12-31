"""Connecting to a box, and changing to another."""
from pathlib import Path

from pyfetchtv.api.fetchtv import FetchTV, new_device_id

import config
import state
from backends import phoenix
from backends.base import Backend
from backends.fetch import FetchBackend
from storage import saved_connection


def connection_file() -> Path:
    return state.DATA_DIR / 'connection.json'


def last_box_file() -> Path:
    return state.DATA_DIR / 'last-box.json'


def connect(settings: dict) -> None:
    """Closes the box connection in use and makes the one `settings` asks for"""
    old, state.backend = state.backend, None
    if state.scanner is not None:
        state.scanner.stop()
    state.scanner = None
    if old is not None:
        old.close()
    if settings.get('type') == saved_connection.PHOENIX:
        client = phoenix.PhoenixClient(settings['address'], settings['port'], settings['username'],
                                       settings['password'], web_token=settings.get('web_token', ''),
                                       reception_file=state.DATA_DIR / 'reception.json')
    else:
        client = FetchBackend(create_client())
    start_client(client, settings)


def create_client():
    """Keep one Fetch device ID per Web installation across logins and rebuilds."""
    path = state.DATA_DIR / 'device-id'
    try:
        device_id = path.read_text(encoding='utf-8').strip()
    except FileNotFoundError:
        device_id = ''
    if not device_id:
        state.DATA_DIR.mkdir(parents=True, exist_ok=True)
        device_id = new_device_id()
        path.write_text(device_id + '\n', encoding='utf-8')
        config.logger.info('Created FetchTVWeb device ID in %s', path)
    return FetchTV(ping_sec=30, device_id=device_id)


def start_client(client: Backend, settings: dict | None = None):
    """Makes `client` the box connection, with the login in `settings`, or else the Fetch login in .env"""
    state.backend = client
    state.startup_error = state.backend.connect(settings)
    if state.startup_error != "DISCONNECTED":
        config.logger.error("Box unavailable (%s). Check the Settings page or .env.", state.startup_error)
