"""Logos from Dispatcharr, for IPTV channels the box has none of: it looks for a file by the channel's name, which
few of them have."""
import ipaddress
import logging
import re
import socket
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
MAX_MOVES = 3  # times a logo's address may send on to another

_session = requests.Session()
_session.trust_env = False  # never through a proxy

_listing = threading.Lock()
_list: dict = {'address': '', 'until': 0.0, 'logos': {}}
_pictures: dict = {}  # by where they came from: (picture, type), or None, and until when


def _public(host: str) -> bool:
    """Whether every address of a host is on the internet, not this computer or the home network"""
    try:
        found = [item[4][0] for item in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        return False
    return bool(found) and all(ipaddress.ip_address(ip.split('%')[0]).is_global for ip in found)


def _may_ask(url: str, home: str) -> bool:
    where = urlsplit(url)
    return where.scheme in ('http', 'https') and (where.netloc == home or _public(where.hostname or ''))


def _body(answer, limit: int) -> bytes | None:
    if answer.status_code != 200:
        return None
    body = b''
    for part in answer.iter_content(65536):
        body += part
        if len(body) > limit:
            return None
    return body


def _read(url: str, limit: int, home: str) -> bytes | None:
    """What is at an address: Dispatcharr's own (home), or one on the internet. A playlist can name any address, so
    nothing else on the home network is asked."""
    try:
        for _ in range(MAX_MOVES + 1):
            if not _may_ask(url, home):
                return None
            with _session.get(url, timeout=TIMEOUT_SEC, stream=True, allow_redirects=False) as answer:
                if not answer.is_redirect:
                    return _body(answer, limit)
                url = urljoin(url, answer.headers['location'])
    except (requests.RequestException, ValueError) as error:  # ValueError: an address that makes no sense
        logger.info('No logo: %s', type(error).__name__)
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
                body = _read(address + '/output/m3u', MAX_LIST, urlsplit(address).netloc)
            except (TvheadendError, ValueError):
                body = None
            _list.update(address=address, until=time.monotonic() + (KEPT_SEC if body else RETRY_SEC),
                         logos=_names(body.decode('utf-8', 'replace')) if body else {})
        return _list['logos']


def _url(channel_name: str) -> tuple:
    """(Dispatcharr's address, the address of the logo it has for a channel of that name), '' where there is none"""
    chosen = setup_checks.choices()
    address = chosen['dispatcharr_url']
    if not address:
        return '', ''
    name = channel_name.strip().casefold()
    logos = _logos(address)
    # the name as it is on the box, then without what Setup added to it
    endings = (ENDING, ' ' + chosen['name_ending'].casefold())
    names = (name, *(name.removesuffix(ending) for ending in endings))
    url = next((logos[each] for each in names if each in logos), '')
    try:
        return address, urljoin(address + '/', url) if url else ''
    except ValueError:
        return address, ''


def has(channel_name: str) -> bool:
    return bool(_url(channel_name)[1])


def find(channel_name: str) -> tuple | None:
    """(picture, type) of the logo Dispatcharr has for a channel of that name, or None"""
    address, url = _url(channel_name)
    if not url:
        return None
    picture, until = _pictures.get(url, (None, 0.0))
    if time.monotonic() >= until:
        body = _read(url, MAX_PICTURE, urlsplit(address).netloc)
        kind = image_type(body) if body else None
        picture = (body, kind) if kind else None
        _pictures[url] = picture, time.monotonic() + (KEPT_SEC if picture else RETRY_SEC)
    return picture
