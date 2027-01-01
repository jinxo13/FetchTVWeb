"""Starting a recording's picture and sound together.

A stream can be asked for from any time, which is rarely where a keyframe is. The picture cannot start before the next
one, while the sound starts at once, so the first frame hangs with the sound running. This drops what comes before the
first video keyframe, and the sound that belongs before it, from the MPEG-TS given to ffmpeg.
"""
from collections.abc import Iterator

PACKET = 188
SYNC = 0x47
PTS_WRAP = 1 << 33
SEARCH_BYTES = 12 * 1024 * 1024  # with no keyframe by here, the recording is passed on as it is
SETTLED_BYTES = 4 * 1024 * 1024  # past the keyframe by this much, there is nothing left to drop
# H.264 sequence parameter set and IDR slice, and the MPEG-2 sequence header: each begins a picture that stands alone
KEYFRAME_NALS = (0x27, 0x47, 0x67, 0x25, 0x45, 0x65, 0xB3)


def _payload(packet: bytes) -> bytes:
    if not packet[3] & 0x10:
        return b''
    return packet[5 + packet[4]:] if packet[3] & 0x20 else packet[4:]


def _pes(packet: bytes) -> bytes | None:
    """The PES header and what follows it, if this packet begins one"""
    if not packet[1] & 0x40:
        return None
    payload = _payload(packet)
    return payload if payload[:3] == b'\x00\x00\x01' and len(payload) > 8 else None


def _kind(stream_id: int) -> str:
    if 0xE0 <= stream_id <= 0xEF:
        return 'video'
    return 'audio' if 0xC0 <= stream_id <= 0xDF or stream_id == 0xBD else ''  # 0xBD: AC-3 among others


def _pts(pes: bytes) -> int | None:
    if not pes[7] & 0x80 or len(pes) < 14:
        return None
    b = pes[9:14]
    return (b[0] >> 1 & 7) << 30 | b[1] << 22 | b[2] >> 1 << 15 | b[3] << 7 | b[4] >> 1


def _is_keyframe(packet: bytes, pes: bytes) -> bool:
    if packet[3] & 0x20 and packet[4] and packet[5] & 0x40:  # the random access indicator
        return True
    at = pes.find(b'\x00\x00\x01', 9 + pes[8])
    while 0 <= at < len(pes) - 3:
        if pes[at + 3] in KEYFRAME_NALS:
            return True
        at = pes.find(b'\x00\x00\x01', at + 3)
    return False


class _Filter:
    def __init__(self):
        self.kinds = {}  # PID: 'video' or 'audio', as each is first seen to begin a PES
        self.tables = set()  # PIDs that carry tables, which any start needs
        self.begun = None  # the keyframe's PTS, once found
        self.open = set()  # the audio PIDs whose sound has reached the picture

    def note(self, packet: bytes) -> tuple[int, bytes | None]:
        """(PID, PES), learning what the PID carries"""
        pid = (packet[1] & 0x1F) << 8 | packet[2]
        pes = _pes(packet)
        if pes is not None and _kind(pes[3]):
            self.kinds[pid] = _kind(pes[3])
        elif packet[1] & 0x40 and pid not in self.kinds:
            self.tables.add(pid)
        return pid, pes

    def starts_picture(self, packet: bytes) -> bool:
        """Whether this is where a keyframe begins"""
        if packet[0] != SYNC:
            return False
        pid, pes = self.note(packet)
        if pes is None or self.kinds.get(pid) != 'video' or not _is_keyframe(packet, pes):
            return False
        self.begun = _pts(pes)
        return self.begun is not None

    def keep(self, packet: bytes, pictured: bool) -> bool:
        """Whether the packet is passed on. pictured: it is the keyframe's or comes after it."""
        if packet[0] != SYNC:
            return True
        pid, pes = self.note(packet)
        kind = self.kinds.get(pid)
        if kind == 'video':
            return pictured
        if kind != 'audio':
            return pid in self.tables  # not the end of a picture or sound whose start is gone
        # sound is judged by its time: that of the keyframe may come before it in the file
        if pid not in self.open and pes is not None:
            heard = _pts(pes)
            if heard is None or (heard - self.begun) % PTS_WRAP < PTS_WRAP // 2:
                self.open.add(pid)
        return pid in self.open


def _search(filtered: _Filter, chunks: Iterator[bytes]) -> tuple[bytearray, int | None]:
    """Reads until a keyframe is found: what was read, and where in it the keyframe is"""
    held, at = bytearray(), 0
    for chunk in chunks:
        held += chunk
        while at + PACKET <= len(held):
            if filtered.starts_picture(bytes(held[at:at + PACKET])):
                return held, at
            at += PACKET
        if at >= SEARCH_BYTES:
            break
    return held, None


def from_keyframe(chunks) -> Iterator[bytes]:
    """The stream in `chunks`, beginning at its first video keyframe. It must start at a packet boundary."""
    filtered, chunks = _Filter(), iter(chunks)
    data, keyframe = _search(filtered, chunks)
    if keyframe is None:
        if data:
            yield bytes(data)
        yield from chunks
        return
    data, seen = bytes(data), 0
    while seen < keyframe + SETTLED_BYTES:
        whole = len(data) - len(data) % PACKET
        kept = b''.join(data[i:i + PACKET] for i in range(0, whole, PACKET)
                        if filtered.keep(data[i:i + PACKET], seen + i >= keyframe))
        seen += whole
        data = data[whole:]
        if kept:
            yield kept
        chunk = next(chunks, None)
        if chunk is None:
            break
        data += chunk
    if data:
        yield data
    yield from chunks
