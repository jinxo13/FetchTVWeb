"""Logos from Dispatcharr, for IPTV channels the box has none of: it looks for a file by the channel's name, which
few of them have."""
import logging
import re
import threading
import time
from urllib.parse import urljoin, urlsplit

import requests

from backends.phoenix import image_type
from backends.tvheadend import TvheadendError, resolve_home
from services import setup_checks

logger = logging.getLogger(__name__)

ENDING = ' iptv'  # what Setup adds to a channel's name, unless told otherwise
KEPT_SEC, RETRY_SEC = 3600, 300
TIMEOUT_SEC = 10
MAX_LIST, MAX_PICTURE = 20_000_000, 2_000_000

_listing = threading.Lock()
_list: dict = {'address': '', 'until': 0.0, 'logos': {}}
_pictures: dict = {}  # by where they came from: (picture, type), or None, and until when


def _read(url: str, limit: int) -> bytes | None:
    try:
        with requests.get(url, timeout=TIMEOUT_SEC, stream=True) as answer:
            if answer.status_code != 200:
                return None
            body = b''
            for part in answer.iter_content(65536):
                body += part
                if len(body) > limit:
                    return None
            return body
    except requests.RequestException as error:
        logger.info('No logo from %s: %s', urlsplit(url).hostname, type(error).__name__)
        return None


def _names(playlist: str) -> dict:
    """Each channel's logo in an M3U playlist, by its name"""
    found = {}
    for line in playlist.splitlines():
        logo = re.search(r'tvg-logo="([^"]+)"', line)
        if not line.startswith('#EXTINF') or not logo:
            continue
        name = re.search(r'tvg-name="([^"]*)"', line)
        for each in (name[1] if name else '', line.rpartition('",')[2]):
            if each.strip():
                found.setdefault(each.strip().casefold(), logo[1])
    return found


def _logos(address: str) -> dict:
    with _listing:  # a page asks for many logos at once: the list is read once
        if _list['address'] != address or time.monotonic() >= _list['until']:
            try:
                resolve_home(urlsplit(address).hostname or '')
                body = _read(address + '/output/m3u', MAX_LIST)
            except (TvheadendError, ValueError):
                body = None
            _list.update(address=address, until=time.monotonic() + (KEPT_SEC if body else RETRY_SEC),
                         logos=_names(body.decode('utf-8', 'replace')) if body else {})
        return _list['logos']


def find(channel_name: str) -> tuple | None:
    """(picture, type) of the logo Dispatcharr has for a channel of that name, or None"""
    address = setup_checks.choices()['dispatcharr_url']
    if not address:
        return None
    name = channel_name.strip().casefold()
    logos = _logos(address)
    url = logos.get(name) or logos.get(name.removesuffix(ENDING))
    if not url:
        return None
    url = urljoin(address + '/', url)
    if urlsplit(url).scheme not in ('http', 'https'):
        return None
    picture, until = _pictures.get(url, (None, 0.0))
    if time.monotonic() >= until:
        body = _read(url, MAX_PICTURE)
        kind = image_type(body) if body else None
        picture = (body, kind) if kind else None
        _pictures[url] = picture, time.monotonic() + (KEPT_SEC if picture else RETRY_SEC)
    return picture
