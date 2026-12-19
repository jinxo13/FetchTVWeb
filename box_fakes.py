"""A stand-in for the Fetch box's DLNA server, with its quirks (see box_reader), for the tests"""
import http.server
import os
import threading

from box_reader import IN_PROGRESS_SIZE, PACKET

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
        try:
            handler.wfile.write(body)
        except OSError:
            pass
        handler.close_connection = True

    def url(self, name: str) -> str:
        return f'http://127.0.0.1:{self.server.server_address[1]}/{name}'

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
