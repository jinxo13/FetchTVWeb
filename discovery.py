"""Finding Tvheadend servers (a Phoenix box runs one) on the home network.

Tvheadend's HTSP port answers `hello` with its name and version before any login, so a search never sends one.
"""
from __future__ import annotations

import ipaddress
import socket
import struct
from concurrent.futures import ThreadPoolExecutor

import tvheadend

HTSP_PORT = 9982
TIMEOUT = 0.7
WORKERS = 64
MAX_REPLY = 65536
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


def find(addresses: list, port: int = HTSP_PORT, timeout: float = TIMEOUT) -> list:
    """The servers among `addresses`, in the order given"""
    addresses = list(dict.fromkeys(addresses))
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        found = pool.map(lambda address: probe(address, port, timeout), addresses)
        return [server for server in found if server]
