"""Reading recordings from the Fetch box's DLNA server exactly, and finding times in them.

What the box does (tested on a Fetch Mighty, M616T):

- every answer starts with a null packet (PID 0x1FFF), and an answer to a request without a Range
  header has one more;
- while a file is still being recorded, it puts a null packet before each block it sends;
- a Range that does not start on a 188-byte packet boundary gives garbled data;
- the final partial packet is never sent; the size it reports counts it, and the first null packet.

Broadcasts contain no null packets, so asking for a Range from a packet boundary and dropping every
null packet gives the file's bytes exactly, from any position.
"""
import logging
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Iterator, Optional

import requests
from urllib3.exceptions import HTTPError as Urllib3Error

PACKET = 188
SYNC = 0x47
NULL_PID = 0x1FFF
# The size the box reports for a recording that is still being made
IN_PROGRESS_SIZE = 4398046510080
CHUNK_SIZE = 64 * 1024
TIMEOUT = (5, 60)
RESUMES = 3
# A recording a Phoenix box is still making is asked for again this often, and given up after this many empty answers
FOLLOW_SEC = 2.0
FOLLOW_TRIES = 8
# Programme clock reference: 33 bits at 90 kHz
PCR_HZ = 90_000
PCR_WRAP = 2 ** 33
# How much to read at the start and end of a recording to find its first and last clock readings
EDGE_BYTES = 1024 * 1024
# How much to read at a position to find the time there (broadcasters send the clock 10+ times a second)
PROBE_BYTES = 256 * 1024
SEEK_PROBES = 6
SEEK_TOLERANCE_SEC = 1.0
TIMELINE_CACHE = 32
CONTENT_RANGE = re.compile(r'bytes \d+-\d+/(\d+)')

logger = logging.getLogger(__name__)


class BoxReadError(Exception):
    """The box did not give the recording. `status` is its HTTP answer when it refused (404: not there, or not yet)"""

    def __init__(self, message: str, status: Optional[int] = None):
        super().__init__(message)
        self.status = status


class LoginUrl(str):
    """A recording or channel on a server that asks for a login (Tvheadend on a Phoenix box). Unlike a Fetch box,
    it gives the file's bytes exactly: there are no null packets to drop, and the size it reports is right.
    `growing` marks a recording still being made: its size is only where it has got to."""

    def __new__(cls, url: str, auth, growing: bool = False):
        self = super().__new__(cls, url)
        self.auth = auth
        self.growing = growing
        return self


def fetch(url: str, headers: dict):
    """Asks for `url`, signing in if it needs it (then no redirect is followed, so the login goes nowhere else)"""
    if isinstance(url, LoginUrl):
        return requests.get(url, headers=headers, stream=True, timeout=TIMEOUT, auth=url.auth, allow_redirects=False)
    return requests.get(url, headers=headers, stream=True, timeout=TIMEOUT)


def open_at(url: str, offset: int):
    """Ask the box for the file from offset. Returns the response and how many bytes of clean data to skip
    to reach offset (the request starts at the packet boundary before it)."""
    aligned = offset if isinstance(url, LoginUrl) else offset - offset % PACKET
    response = fetch(url, {'Range': f'bytes={aligned}-'})
    if response.status_code == 206 or (response.status_code == 200 and aligned == 0):
        return response, offset - aligned
    response.close()
    raise BoxReadError(f'The box answered {response.status_code} for {url}', response.status_code)


def is_growing(url: str) -> bool:
    return getattr(url, 'growing', False)


def data_size(response, exact: bool = False) -> Optional[int]:
    """The file's size in bytes as it will be read, or None while it is still being recorded"""
    match = CONTENT_RANGE.match(response.headers.get('Content-Range', ''))
    if not match:
        return None
    total = int(match.group(1))
    if exact:
        return total
    if total == IN_PROGRESS_SIZE:
        return None
    return max(0, total - total % PACKET - PACKET)


def is_null(packet: bytes) -> bool:
    return packet[0] == SYNC and ((packet[1] & 0x1F) << 8 | packet[2]) == NULL_PID


def without_nulls(chunks) -> Iterator[bytes]:
    """Whole packets from the box's answer, without its null packets"""
    rest = b''
    for chunk in chunks:
        data = rest + chunk
        end = len(data) - len(data) % PACKET
        rest = data[end:]
        kept = [data[i:i + PACKET] for i in range(0, end, PACKET) if not is_null(data[i:i + PACKET])]
        if kept:
            yield b''.join(kept)


def raw_chunks(response) -> Iterator[bytes]:
    """What arrives from the box. The box never sends all the bytes its headers promise, so a
    connection that ends early is a normal end here; the reader checks how much arrived."""
    while True:
        try:
            chunk = response.raw.read1(CHUNK_SIZE)
        except (Urllib3Error, OSError) as err:
            logger.debug('The box stopped sending: %s', err)
            return
        if not chunk:
            return
        yield chunk


def read_from(url: str, offset: int = 0, size: Optional[int] = None, first=None,
              resumes: int = RESUMES) -> Iterator[bytes]:
    """Yield the recording's bytes from offset to its end.

    `size` is the file's size (see data_size); None for a recording that is still being made, which is
    read until the box stops sending. A finished recording that stops early is resumed from where it
    stopped, up to `resumes` times. `first` is (answer, skip) from open_at(url, offset), already opened.
    """
    if size is None and is_growing(url):
        yield from _follow(url, offset, first)
        return
    position = offset
    attempts = 0
    while size is None or position < size:
        response, skip = first if first is not None else open_at(url, position)
        first = None
        try:
            for data in _answer_data(response, skip, None if size is None else size - position,
                                     isinstance(url, LoginUrl)):
                position += len(data)
                yield data
        finally:
            response.close()
        if size is None or position >= size:
            return
        attempts += 1
        if attempts > resumes:
            raise BoxReadError(f'The recording ended early, at {position} of {size} bytes')
        logger.info('The box stopped sending %s at %d of %d bytes, resuming', url, position, size)


def _follow(url: str, position: int, first=None) -> Iterator[bytes]:
    """A recording a Phoenix box is still making: each answer ends where the file did when asked, so ask again for
    what has been added since, until nothing has been for a while"""
    empty = 0
    while empty < FOLLOW_TRIES:
        before = position
        for data in _added(url, position, first):
            position += len(data)
            yield data
        first = None
        empty = 0 if position > before else empty + 1
        if position == before:
            time.sleep(FOLLOW_SEC)


def _added(url: str, position: int, first=None) -> Iterator[bytes]:
    """What the file has from `position` on, possibly nothing"""
    try:
        response, skip = first if first is not None else open_at(url, position)
    except BoxReadError as err:
        # "nothing from there yet": Tvheadend ignores a range that starts at the end and answers 200
        if err.status not in (200, 416):
            raise
        return
    try:
        yield from _answer_data(response, skip, None, True)
    finally:
        response.close()


def _answer_data(response, skip: int, room: Optional[int], exact: bool = False) -> Iterator[bytes]:
    """The clean data of one answer: `skip` bytes dropped, and no more than `room` bytes (None: no limit)"""
    chunks = raw_chunks(response)
    for data in chunks if exact else without_nulls(chunks):
        if skip:
            data, skip = data[skip:], max(0, skip - len(data))
        if room is not None:
            data = data[:room]
            room -= len(data)
        if data:
            yield data
        if room == 0:
            return


def open_recording(url: str, offset: int = 0) -> tuple[Optional[int], Iterator[bytes]]:
    """Start reading a recording at offset: its size (None while it is being recorded) and its bytes.
    The box is asked straight away, so an error is raised here rather than part way through."""
    response, skip = open_at(url, offset)
    size = None if is_growing(url) else data_size(response, isinstance(url, LoginUrl))
    if size is not None and offset >= size:
        response.close()
        return size, iter(())
    return size, read_from(url, offset, size, first=(response, skip))


def read_block(url: str, offset: int, length: int) -> bytes:
    """Up to `length` bytes of the file from offset. Of one still being made, only what there is now."""
    size = current_size(url) if is_growing(url) else None
    data = bytearray()
    for chunk in read_from(url, offset, size, resumes=0):
        data += chunk
        if len(data) >= length:
            break
    return bytes(data[:length])


def recording_size(url: str) -> Optional[int]:
    """The file's size (see data_size), or None while it is still being recorded"""
    response, _ = open_at(url, 0)
    response.close()
    return None if is_growing(url) else data_size(response, isinstance(url, LoginUrl))


def current_size(url: str) -> int:
    """How far a recording a Phoenix box is still making has got"""
    response, _ = open_at(url, 0)
    response.close()
    return data_size(response, True) or 0


def clock_readings(data: bytes, pid: Optional[int] = None) -> Iterator[tuple[int, int]]:
    """(pid, clock in 90 kHz ticks) for each packet of packet-aligned data that carries a PCR"""
    for i in range(0, len(data) - PACKET + 1, PACKET):
        packet = data[i:i + PACKET]
        if packet[0] != SYNC or not packet[3] & 0x20 or packet[4] < 7 or not packet[5] & 0x10:
            continue
        packet_pid = (packet[1] & 0x1F) << 8 | packet[2]
        if pid is not None and packet_pid != pid:
            continue
        yield packet_pid, packet[6] << 25 | packet[7] << 17 | packet[8] << 9 | packet[9] << 1 | packet[10] >> 7


@dataclass(frozen=True)
class Timeline:
    """Where times are in a finished recording"""
    url: str
    size: int
    pid: int
    first: int  # clock at the start, in ticks
    duration: float  # seconds

    def seconds(self, clock: int) -> float:
        return ((clock - self.first) % PCR_WRAP) / PCR_HZ

    def time_at(self, offset: int) -> Optional[float]:
        """The time at a position, in seconds from the start"""
        block = read_block(self.url, offset, PROBE_BYTES)
        reading = next(clock_readings(block, self.pid), None)
        return None if reading is None else self.seconds(reading[1])

    def offset_for(self, seconds: float) -> int:
        """A packet boundary at, or a little before, a time"""
        if seconds <= 0 or self.duration <= 0:
            return 0
        seconds = min(seconds, max(0.0, self.duration - 1))
        low, high = (0, 0.0), (self.size, self.duration)
        for _ in range(SEEK_PROBES):
            if high[1] <= low[1] or high[0] - low[0] <= PACKET:
                break
            share = (seconds - low[1]) / (high[1] - low[1])
            guess = low[0] + int(share * (high[0] - low[0]))
            guess = min(guess - guess % PACKET, self.size - PACKET)
            if guess <= low[0]:
                break
            found = self.time_at(guess)
            if found is None:
                return guess  # no clock there to check against: the estimate is the best there is
            if abs(found - seconds) <= SEEK_TOLERANCE_SEC:
                return guess
            if found < seconds:
                low = (guess, found)
            else:
                high = (guess, found)
        return low[0]


_timelines: OrderedDict = OrderedDict()
_timelines_lock = threading.Lock()


def timeline(url: str) -> Optional[Timeline]:
    """The timeline of a recording, or None if it has no clock, or a Fetch box is still recording it. One a
    Phoenix box is still making has the length it has reached, so is measured each time."""
    growing = is_growing(url)
    with _timelines_lock:
        if url in _timelines and not growing:
            _timelines.move_to_end(url)
            return _timelines[url]
    size = current_size(url) if growing else recording_size(url)
    if not size:
        return None
    start = next(clock_readings(read_block(url, 0, EDGE_BYTES)), None)
    if start is None:
        return None
    pid, first = start
    tail_offset = max(0, size - EDGE_BYTES)
    readings = list(clock_readings(read_block(url, tail_offset - tail_offset % PACKET, EDGE_BYTES), pid))
    if not readings:
        return None
    result = Timeline(url, size, pid, first, ((readings[-1][1] - first) % PCR_WRAP) / PCR_HZ)
    if growing:
        return result
    with _timelines_lock:
        _timelines[url] = result
        while len(_timelines) > TIMELINE_CACHE:
            _timelines.popitem(last=False)
    return result
