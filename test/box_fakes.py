"""A stand-in for the Fetch box's DLNA server, with its quirks (see box_reader), for the tests"""
import contextlib
import hashlib
import http.server
import json
import os
import re
import socketserver
import struct
import threading
import urllib.parse

from streaming.box_reader import IN_PROGRESS_SIZE, PACKET

NULL_PACKET = bytes([0x47, 0x1F, 0xFF, 0x10]) + bytes(PACKET - 4)
PARTIAL = 92  # the size the box reports counts a partial packet at the end that it never sends


def packet(pid: int, payload: bytes = b'', pcr: int | None = None) -> bytes:
    """A transport stream packet, with a programme clock reference (in 90 kHz ticks) if pcr is given"""
    if pcr is None:
        head = bytes([0x47, pid >> 8 & 0x1F, pid & 0xFF, 0x10])
        return (head + payload).ljust(PACKET, b'\xff')
    field = bytes([7, 0x10, pcr >> 25 & 0xFF, pcr >> 17 & 0xFF, pcr >> 9 & 0xFF, pcr >> 1 & 0xFF,
                   (pcr & 1) << 7 | 0x7E, 0])
    head = bytes([0x47, pid >> 8 & 0x1F, pid & 0xFF, 0x30])
    return (head + field + payload).ljust(PACKET, b'\xff')


def clocked_stream(seconds: int, packets_per_second: int = 50, pid: int = 0x100, start: int = 900_000) -> bytes:
    """Numbered packets with a clock reading every 10th packet, `seconds` long"""
    out = []
    for i in range(seconds * packets_per_second):
        clock = start + i * 90_000 // packets_per_second if i % 10 == 0 else None
        out.append(packet(pid, i.to_bytes(4, 'big'), clock))
    return b''.join(out)


class FakeBox:
    """Serves the files in a folder like the box: a Range from a packet boundary, null packets added,
    a size that counts packets it never sends. Files named in `growing` are still being recorded."""

    def __init__(self, folder: str, block_packets: int = 7):
        self.folder = folder
        self.block_packets = block_packets
        self.growing: set[str] = set()
        self.requests: list[tuple[str, str | None]] = []
        self.break_after: int | None = None  # bytes; the next answer stops there, once
        self.break_always: int | None = None  # bytes; every answer stops there
        self.status: int | None = None
        box = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, *args):
                pass

            def do_GET(self):
                box.answer(self)

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def body(self, data: bytes, start: int, growing: bool) -> bytes:
        rest = data[start:]
        if not growing:
            return NULL_PACKET + rest
        block = self.block_packets * PACKET
        return b''.join(NULL_PACKET + rest[i:i + block] for i in range(0, len(rest), block)) or NULL_PACKET

    def answer(self, handler):
        name = handler.path.lstrip('/')
        header = handler.headers.get('Range')
        self.requests.append((name, header))
        # The box serves a recording at <disk id>.mpg, and at <disk id> too once it has finished: a recording that
        # is still being made is only at .mpg (404 without it)
        file = name if os.path.isfile(os.path.join(self.folder, name)) else name.removesuffix('.mpg')
        path = os.path.join(self.folder, file)
        if file in self.growing and not name.endswith('.mpg'):
            path = ''
        name = file
        if self.status or not os.path.isfile(path):
            handler.send_response(self.status or 404)
            handler.send_header('Content-Length', '0')
            handler.end_headers()
            return
        with open(path, 'rb') as file:
            data = file.read()
        growing = name in self.growing
        total = IN_PROGRESS_SIZE if growing else len(data) + PACKET + PARTIAL
        start = int(header[6:].split('-')[0]) if header else 0
        if start % PACKET:
            body = bytes(range(256)) * 8  # the box garbles a Range that is not on a packet boundary
        else:
            body = self.body(data, start, growing)
        if not header:
            body = NULL_PACKET + body
        if self.break_after is not None:
            body, self.break_after = body[:self.break_after], None
        if self.break_always is not None:
            body = body[:self.break_always]
        handler.send_response(206 if header else 200)
        handler.send_header('Content-Type', 'video/mpeg')
        if header:
            handler.send_header('Content-Range', f'bytes {start}-{total - 1}/{total}')
        handler.send_header('Content-Length', str(total - start))  # more than it sends: it never sends it all
        handler.send_header('Connection', 'close')
        handler.end_headers()
        with contextlib.suppress(OSError):
            handler.wfile.write(body)
        handler.close_connection = True

    def url(self, name: str) -> str:
        return f'http://127.0.0.1:{self.server.server_address[1]}/{name}'

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


class _FakeServer:
    """Runs a server on this computer for the life of a `with` block"""
    server: socketserver.BaseServer

    @property
    def port(self) -> int:
        return self.server.server_address[1]

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


class FakeTvheadend(_FakeServer):
    """Tvheadend's API with its Digest login: 401 without one, 403 for a wrong one or a path not allowed"""

    def __init__(self, username: str = 'viewer', password: str = 'example-password'):
        self.username, self.password = username, password
        self.files: dict[str, bytes] = {}  # recordings, channels and logos, served as they are
        self.ranges: list = []
        self.posts: list = []  # (path, form sent)
        self.forbidden: set[str] = set()
        self.paths: list[str] = []
        self.answers = {
            'api/serverinfo': {'sw_version': '4.3-test', 'api_version': 19, 'name': 'Tvheadend'},
            'api/channel/grid': {'total': 3, 'entries': []},
            'api/epg/events/grid': {'totalCount': 40, 'entries': []},
            'api/dvr/config/grid': {'entries': []},
            **{f'api/{path}': {'entries': []} for path in (
                'channeltag/grid', 'dvr/entry/grid_finished', 'dvr/entry/grid_upcoming', 'dvr/autorec/grid',
                'mpegts/mux/grid', 'mpegts/network/grid', 'mpegts/service/grid', 'status/inputs', 'status/subscriptions')},
            'comet/poll': {'messages': [{'notificationClass': 'accessUpdate', 'freediskspace': 3 * 1024 ** 3,
                                         'totaldiskspace': 4 * 1024 ** 3}]},
        }
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                fake.answer(self)

            def do_POST(self):
                fake.answer(self)

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)

    def _login_is_right(self, method: str, header: str) -> bool:
        given = {key: quoted or bare for key, quoted, bare in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]*))', header)}

        def md5(text):
            return hashlib.md5(text.encode()).hexdigest()
        first = md5(f'{self.username}:tvheadend:{self.password}')
        second = md5(f'{method}:{given.get("uri")}')
        expected = md5(f'{first}:abc:{given.get("nc")}:{given.get("cnonce")}:auth:{second}')
        return given.get('username') == self.username and given.get('response') == expected

    def _send_file(self, handler, data: bytes):
        """With byte ranges, as /dvrfile answers them"""
        wanted = re.match(r'bytes=(\d+)-', handler.headers.get('Range', ''))
        self.ranges.append(handler.headers.get('Range'))
        start = int(wanted[1]) if wanted else 0
        if start >= len(data):
            wanted, start = None, 0  # as Tvheadend: a range from the end on is ignored
        handler.send_response(206 if wanted else 200)
        if wanted:
            handler.send_header('Content-Range', f'bytes {start}-{len(data) - 1}/{len(data)}')
        handler.send_header('Content-Length', str(len(data) - start))
        handler.end_headers()
        handler.wfile.write(data[start:])

    def answer(self, handler):
        path = handler.path.split('?')[0].lstrip('/')
        header = handler.headers.get('Authorization', '')
        if not header:
            status, body = 401, b''
        elif not self._login_is_right(handler.command, header) or path in self.forbidden:
            status, body = 403, b''
        elif path in self.files:
            return self._send_file(handler, self.files[path])
        elif path not in self.answers:
            status, body = 404, b''
        else:
            self.paths.append(path)
            sent = handler.rfile.read(int(handler.headers.get('Content-Length') or 0)).decode()
            if sent:
                self.posts.append((path, dict(urllib.parse.parse_qsl(sent))))
            answer = self.answers[path]
            status, body = 200, answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        handler.send_response(status)
        if status == 401:
            handler.send_header('WWW-Authenticate', 'Digest realm="tvheadend", qop=auth, nonce="abc"')
        handler.send_header('Content-Length', str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)


class FakeHtsp(_FakeServer):
    """Answers an HTSP hello as Tvheadend does, without asking who is there"""

    def __init__(self, reply: bytes | None = None):
        def field(name: str, value: str) -> bytes:
            return struct.pack('>BBI', 3, len(name), len(value)) + name.encode() + value.encode()
        body = field('servername', 'Tvheadend') + field('serverversion', '4.3-test')
        self.reply = struct.pack('>I', len(body)) + body if reply is None else reply
        fake = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.recv(4096)
                self.request.sendall(fake.reply)

        self.server = socketserver.ThreadingTCPServer(('127.0.0.1', 0), Handler)


class FakePhoenixPage(_FakeServer):
    """A Phoenix box's own web page: pairs with the code on the TV, and only then tells its version and what the TV
    shows, and takes the remote's buttons"""
    CODE, TOKEN = '123456', 'example-token'

    def __init__(self):
        self.awake = True
        self.playing: dict | None = None  # what the TV shows
        self.tuners: list | None = None
        self.done: list = []  # (path, what was sent) by a paired device
        self.shown = False
        self.tokens: set[str] = set()
        self.version = '2026.01.31-build7'
        self.raw: tuple[int, bytes] | None = None  # answered to everything, when set
        fake = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                fake.answer(self)

            def do_POST(self):
                fake.answer(self)

        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)

    def reply(self, handler) -> tuple[int, dict, str]:
        """(status, answer, token to set)"""
        sent = json.loads(handler.rfile.read(int(handler.headers.get('Content-Length') or 0)) or b'{}')
        if handler.command == 'POST' and handler.headers.get('X-Phoenix') != '1':
            return 403, {}, ''
        if handler.path == '/api/pair/start':
            self.shown = self.awake
            return 200, {'ok': self.awake, 'message': '' if self.awake else 'The box is in standby.'}, ''
        if handler.path == '/api/pair':
            if not self.shown or sent.get('code') != self.CODE:
                return 200, {'ok': False, 'message': 'That code is not right.'}, ''
            self.tokens.add(self.TOKEN)
            return 200, {'ok': True, 'name': sent['name']}, self.TOKEN
        if handler.headers.get('Cookie', '').removeprefix('phoenix_web=') not in self.tokens:
            return 401, {'ok': False, 'message': 'Pair this device first.'}, ''
        if handler.command == 'POST':
            return 200, self.act(handler.path.removeprefix('/api/'), sent), ''
        return 200, {'version': self.version, 'tv': {'standby': not self.awake, 'playing': self.playing},
                     'tuners': self.tuners}, ''

    def act(self, path: str, sent: dict) -> dict:
        self.done.append((path, sent))
        if path == 'stop':
            stopped, self.playing = self.playing is not None, None
            return {'ok': stopped, 'message': 'Stopped' if stopped else 'Nothing is playing.'}
        if path == 'watch':
            self.playing = {'title': 'Example', 'live': True, 'channel': sent['channel'], 'mode': ''}
        elif sent.get('key') == 'POWER':
            self.awake, self.playing = not self.awake, None
        return {'ok': True}

    def answer(self, handler):
        status, answer, token = self.reply(handler)
        body = json.dumps(answer).encode()
        if self.raw:
            status, body = self.raw
        handler.send_response(status)
        if token:
            handler.send_header('Set-Cookie', f'phoenix_web={token}; Path=/; HttpOnly; SameSite=Strict')
        handler.send_header('Content-Length', str(len(body)))
        handler.end_headers()
        handler.wfile.write(body)
