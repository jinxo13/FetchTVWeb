"""Finding boxes on the home network: Tvheadend servers (a Phoenix box runs one) and Fetch boxes.

Tvheadend's HTSP port answers `hello` with its name and version before any login, so a search never sends one.
A Fetch box describes itself as a media server, also without a login.
"""
from __future__ import annotations

import contextlib
import ipaddress
import os
import re
import socket
import struct
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from backends import tvheadend

HTSP_PORT = 9982
TIMEOUT = 0.7
WORKERS = 64
MAX_REPLY = 65536
FETCH_PORT = 49152  # where a Fetch box's media server answers
FETCH_DESCRIPTION = 'MediaServer.xml'
IN_DOCKER = Path('/.dockerenv')
_MAP, _S64, _STR = 1, 2, 3


class SearchError(ValueError):
    pass


def _field(kind: int, name: str, value: bytes) -> bytes:
    return struct.pack('>BBI', kind, len(name), len(value)) + name.encode() + value


def _hello() -> bytes:
    body = (_field(_STR, 'method', b'hello') + _field(_S64, 'htspversion', bytes([25])) +
            _field(_STR, 'clientname', b'FetchTVWeb') + _field(_STR, 'clientversion', b'1'))
    return struct.pack('>I', len(body)) + body


def _text_fields(body: bytes) -> dict:
    fields, position = {}, 0
    while position + 6 <= len(body):
        kind, name_length, length = struct.unpack('>BBI', body[position:position + 6])
        start = position + 6 + name_length
        if kind == _STR:
            name = body[position + 6:start].decode('utf-8', 'replace')
            fields[name] = body[start:start + length].decode('utf-8', 'replace')
        position = start + length
    return fields


def _read(connection: socket.socket, length: int) -> bytes:
    data = b''
    while len(data) < length:
        more = connection.recv(length - len(data))
        if not more:
            raise OSError('The connection closed')
        data += more
    return data


def probe(address: str, port: int = HTSP_PORT, timeout: float = TIMEOUT) -> dict | None:
    """The Tvheadend server at `address`, or None"""
    try:
        with socket.create_connection((address, port), timeout) as connection:
            connection.sendall(_hello())
            length = struct.unpack('>I', _read(connection, 4))[0]
            if length > MAX_REPLY:
                return None
            fields = _text_fields(_read(connection, length))
    except OSError:
        return None
    if 'serverversion' not in fields:
        return None
    return {'address': address, 'port': tvheadend.DEFAULT_PORT, 'name': fields.get('servername', 'Tvheadend')[:80],
            'version': fields['serverversion'][:80]}


def _element(xml: str, name: str) -> str:
    found = re.search(rf'<{name}>([^<]{{0,200}})</{name}>', xml)
    return found.group(1).strip() if found else ''


def probe_fetch(address: str, port: int = FETCH_PORT, timeout: float = TIMEOUT) -> dict | None:
    """The Fetch box at `address`, or None"""
    url = f'http://{address}:{port}/{FETCH_DESCRIPTION}'
    try:
        with requests.get(url, timeout=timeout, stream=True, allow_redirects=False) as response:
            if response.status_code != 200:
                return None
            body = b''
            for part in response.iter_content(4096):
                body += part
                if len(body) >= MAX_REPLY:
                    break
    except requests.RequestException:
        return None
    xml = body.decode('utf-8', 'replace')
    if not _element(xml, 'manufacturer').startswith('Fetch'):
        return None
    return {'address': address, 'port': port, 'name': _element(xml, 'friendlyName')[:80] or 'Fetch box',
            'version': _element(xml, 'modelName')[:80]}


def network_of(text: str) -> ipaddress.IPv4Network:
    """The /24 (at most) of an address or network such as 192.168.1.0/24, if it is on a home network"""
    try:
        network = ipaddress.ip_network(str(text).strip() if '/' in str(text) else f'{str(text).strip()}/24',
                                       strict=False)
    except ValueError as error:
        raise SearchError('Give the network like 192.168.1.0/24') from error
    if network.version != 4 or not tvheadend.is_home_address(network.network_address):
        raise SearchError('Only a home network can be searched')
    if network.prefixlen < 24:
        raise SearchError('Search 256 addresses at most, such as 192.168.1.0/24')
    return network


def home_network(browser: str) -> ipaddress.IPv4Network | None:
    """Where to look when no network was given: HOME_NETWORK or BIND_ADDRESS from .env, else the network the browser is
    on. None when neither is a home network: a browser on the computer that runs Docker seems to be on Docker's own."""
    for known in (os.getenv('HOME_NETWORK'), os.getenv('BIND_ADDRESS')):
        if known:
            with contextlib.suppress(SearchError):
                return network_of(known)
    try:
        network = network_of(browser)
    except SearchError:
        return None
    return None if IN_DOCKER.exists() and _own_address() in network else network


def _own_address() -> ipaddress.IPv4Address:
    """This server's address, which in a container is on Docker's network"""
    try:
        return ipaddress.IPv4Address(socket.gethostbyname(socket.gethostname()))
    except (OSError, ValueError):
        return ipaddress.IPv4Address(0)


def find(addresses: list, port: int = HTSP_PORT, timeout: float = TIMEOUT, ask=None) -> list:
    """The boxes among `addresses` (Tvheadend servers unless `ask` looks for something else), in the order given"""
    addresses = list(dict.fromkeys(addresses))
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        found = pool.map(lambda address: (ask or probe)(address, port, timeout), addresses)
        return [server for server in found if server]


def find_type(addresses: list, kind: str) -> list:
    """The boxes of that type, 'fetch' or 'phoenix', among `addresses`"""
    return find(addresses, FETCH_PORT, ask=probe_fetch) if kind == 'fetch' else find(addresses)


def report(text: str) -> str:
    """The boxes on a network in words, for setup.sh"""
    try:
        addresses = [str(host) for host in network_of(text).hosts()]
    except SearchError as error:
        return str(error)
    lines = [f"Found a Fetch box at {box['address']}: {box['name']}"
             for box in find_type(addresses, 'fetch')]
    lines += [f"Found a Phoenix box (Tvheadend) at {box['address']}" for box in find_type(addresses, 'phoenix')]
    return '\n'.join(lines) or ('No box was found. Check that it is on. In Settings you can look again, '
                               'or type its address.')


if __name__ == '__main__':
    print(report(sys.argv[1] if len(sys.argv) > 1 else ''))
