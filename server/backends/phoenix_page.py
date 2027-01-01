"""A Phoenix box's own web page (port 80), which alone knows the version of Phoenix installed and
what the TV is showing, and takes the buttons of its remote.
Build 62 was the first to have it.

The page answers only a paired device: the box shows a code on the TV, and gives a lasting token for it. As with
Tvheadend, only an address on a home network is used and redirects are not followed.
"""
from __future__ import annotations

import requests

from backends import tvheadend

PORT = 80
TIMEOUT = (4, 10)
COOKIE = 'phoenix_web'
DEVICE_NAME = 'FetchTVWeb'  # as listed on the box's Settings page
MAX_VERSION = 60


class PageError(Exception):
    """Why the page could not be used, in words for the user"""


class NotPaired(PageError):
    """The box does not know the token: never paired, or forgotten since"""


def page_url(ip: str) -> str:
    """The page at an IP address, for the app to ask or a browser to open"""
    host = f'[{ip}]' if ':' in ip else ip
    return f'http://{host}:{PORT}/'


def _ask(address: str, method: str, path: str, token: str = '', body: dict | None = None) -> tuple[dict, str]:
    """The page's answer, and the token it gave, if any"""
    try:
        url = page_url(tvheadend.resolve_home(address))
        with requests.Session() as session:
            session.trust_env = False  # never through a proxy
            # the page takes changes only with this header
            response = session.request(method, f'{url}api/{path}', json=body, timeout=TIMEOUT,
                                       headers={'X-Phoenix': '1'}, cookies={COOKIE: token} if token else None,
                                       allow_redirects=False)
        if response.status_code == 401:
            raise NotPaired('The box has not been paired with this app')
        answer = response.json() if response.status_code == 200 else None
    except (requests.RequestException, tvheadend.TvheadendError) as error:
        raise PageError('The box\'s own web page did not answer. It needs Phoenix build 62 or later.') from error
    if not isinstance(answer, dict):
        raise PageError(f'Unexpected answer from the box\'s web page ({response.status_code})')
    return answer, response.cookies.get(COOKIE, '')


def show_code(address: str) -> None:
    """Has the box show a pairing code on the TV"""
    answer, _ = _ask(address, 'POST', 'pair/start', body={})
    if not answer.get('ok'):
        raise PageError(str(answer.get('message') or 'The box did not show a code'))


def pair(address: str, code: str) -> str:
    """The token given for the code on the TV"""
    answer, token = _ask(address, 'POST', 'pair', body={'code': code, 'name': DEVICE_NAME})
    if not answer.get('ok') or not token:
        raise PageError(str(answer.get('message') or 'The box did not accept the code'))
    return token


def status(address: str, token: str) -> dict:
    """{version, tv, tuners}: the Phoenix version installed, written as phoenix_release writes the latest one, and
    what the TV is doing ({standby, playing: {title, live, channel, mode} or None}) and each tuner ({name, state, use,
    frequency in MHz, strength, quality}; none from a version that does not say)"""
    answer, _ = _ask(address, 'GET', 'status', token)
    tv, tuners = answer.get('tv'), answer.get('tuners')
    return {'version': str(answer.get('version') or '')[:MAX_VERSION].replace('-build', ' build '),
            'tv': tv if isinstance(tv, dict) else {},
            'tuners': [tuner for tuner in tuners if isinstance(tuner, dict)] if isinstance(tuners, list) else []}


def _tell(address: str, token: str, path: str, body: dict) -> None:
    answer, _ = _ask(address, 'POST', path, token, body)
    if not answer.get('ok'):
        raise PageError(str(answer.get('message') or 'The box did not do that'))


def press(address: str, token: str, key: str) -> None:
    """A button of the box's remote"""
    _tell(address, token, 'key', {'key': key})


def stop(address: str, token: str) -> None:
    """Stops what the TV is playing: a recording too, which the Stop button of `press` may not"""
    _tell(address, token, 'stop', {})


def watch(address: str, token: str, channel: str) -> None:
    """Shows a channel, by its Tvheadend id, on the TV"""
    _tell(address, token, 'watch', {'channel': channel})
