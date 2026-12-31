"""A small client for Tvheadend's HTTP API, which is how a Phoenix box is reached.

Tvheadend asks for a Digest login. Only addresses on a home network are used, and redirects are not followed, so the
saved login cannot be sent anywhere else.
"""
from __future__ import annotations

import ipaddress
import re
import socket

import requests
from requests.auth import HTTPDigestAuth

from streaming.box_reader import LoginUrl

DEFAULT_PORT = 9981
TIMEOUT = (4, 30)
NOT_AS_TVHEADEND = 'The server did not answer as Tvheadend does'
HOST_NAME = re.compile(r'[A-Za-z0-9.\-]{1,253}|[0-9A-Fa-f:]{2,45}')


class TvheadendError(Exception):
    """Why the server could not be used: `code` is shown by the pages"""
    code = 'TVHEADEND_ERROR'


class Unreachable(TvheadendError):
    code = 'UNREACHABLE'


class NotTvheadend(TvheadendError):
    code = 'NOT_TVHEADEND'


class WrongLogin(TvheadendError):
    code = 'WRONG_LOGIN'


class NotAllowed(TvheadendError):
    code = 'NOT_ALLOWED'


class BadAddress(TvheadendError):
    code = 'BAD_ADDRESS'


def is_home_address(ip) -> bool:
    """A private address of a home network: not public, this computer, link-local or multicast"""
    return ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified)


def resolve_home(address: str) -> str:
    """The IP address to connect to for `address` (an IP address or a host name), if it is on a home network"""
    address = str(address).strip()
    if not HOST_NAME.fullmatch(address):
        raise BadAddress('That is not an IP address or host name')
    try:
        found = [item[4][0] for item in socket.getaddrinfo(address, None, type=socket.SOCK_STREAM)]
    except (OSError, UnicodeError) as error:
        raise Unreachable(f'The name {address} is not known') from error
    if not found or not all(is_home_address(ipaddress.ip_address(ip.split('%')[0])) for ip in found):
        raise BadAddress('Only an address on your home network can be used')
    return found[0]


class Tvheadend:
    def __init__(self, address: str, port: int, username: str, password: str):
        self.address = address
        self.port = port
        self.session = requests.Session()
        self.session.trust_env = False  # never through a proxy
        self.session.auth = HTTPDigestAuth(username, password)

    def url(self, path: str) -> str:
        ip = resolve_home(self.address)
        host = f'[{ip}]' if ':' in ip else ip
        return f'http://{host}:{self.port}/{path}'

    def file_url(self, path: str, growing: bool = False) -> LoginUrl:
        """A file or stream to read with box_reader. The login goes with it, never in the link."""
        return LoginUrl(self.url(path), self.session.auth, growing)

    def content(self, path: str) -> bytes:
        """A small file, such as a logo"""
        try:
            response = self.session.get(self.url(path), timeout=TIMEOUT, allow_redirects=False)
        except requests.RequestException as error:
            raise Unreachable(f'No answer from {self.address} port {self.port}') from error
        if response.status_code != 200:
            raise NotAllowed(f'The server answered {response.status_code}')
        return response.content

    def request(self, method: str, path: str, params: dict | None = None, signing_in: bool = False,
                data: dict | None = None) -> dict:
        """A JSON answer. With signing_in, a refusal means the login is wrong, not that it is not allowed."""
        url = self.url(path)
        try:
            response = self.session.request(method, url, params=params, data=data, timeout=TIMEOUT,
                                            allow_redirects=False)
        except requests.RequestException as error:
            raise Unreachable(f'No answer from {self.address} port {self.port}') from error
        if response.status_code in (401, 403):
            if signing_in:
                raise WrongLogin('The username or password is not right')
            raise NotAllowed('This user is not allowed to do that')
        if response.status_code != 200:
            raise NotTvheadend(f'Unexpected answer from the server ({response.status_code})')
        try:
            # Tvheadend's guide can hold bytes that are not UTF-8, from the broadcast
            answer = requests.models.complexjson.loads(response.content.decode('utf-8', 'replace'), strict=False)
        except ValueError as error:
            raise NotTvheadend(NOT_AS_TVHEADEND) from error
        if not isinstance(answer, dict):
            raise NotTvheadend(NOT_AS_TVHEADEND)
        return answer

    def get(self, path: str, **params) -> dict:
        return self.request('GET', 'api/' + path, params or None)

    def post(self, path: str, **data) -> dict:
        """Asks Tvheadend to change something"""
        return self.request('POST', 'api/' + path, data=data)

    def server_info(self) -> dict:
        info = self.request('GET', 'api/serverinfo', signing_in=True)
        if 'sw_version' not in info:
            raise NotTvheadend(NOT_AS_TVHEADEND)
        return info

    def disk_space(self) -> tuple[int, int] | None:
        """(free, total) bytes for recordings, or None when this user is not told"""
        for message in self.request('POST', 'comet/poll').get('messages', []):
            if 'freediskspace' in message and 'totaldiskspace' in message:
                return int(message['freediskspace']), int(message['totaldiskspace'])
        return None

    def close(self) -> None:
        self.session.close()
