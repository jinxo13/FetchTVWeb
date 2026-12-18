"""Checking a transport stream: whole packets from arbitrary chunks, and the quality of a recording (transport
and continuity errors, scrambling, and the codecs of its service). Used by the channel scan.

Taken from FetchTV-PVR's ts.py, so both judge a channel the same way.
"""
from __future__ import annotations

from collections.abc import Iterator

PACKET_SIZE = 188
SYNC_BYTE = 0x47
PAT_PID = 0x0000
NULL_PID = 0x1FFF


def _crc32_table() -> list[int]:
    table = []
    for byte in range(256):
        crc = byte << 24
        for _ in range(8):
            crc = ((crc << 1) ^ 0x04C11DB7) if crc & 0x80000000 else (crc << 1)
        table.append(crc & 0xFFFFFFFF)
    return table


_CRC_TABLE = _crc32_table()


def crc32_mpeg(data: bytes) -> int:
    """The CRC-32/MPEG-2 used by PSI sections"""
    crc = 0xFFFFFFFF
    for byte in data:
        crc = ((crc << 8) & 0xFFFFFFFF) ^ _CRC_TABLE[((crc >> 24) ^ byte) & 0xFF]
    return crc


def packet_pid(packet: bytes | memoryview) -> int:
    return ((packet[1] & 0x1F) << 8) | packet[2]


def iter_packets(data: bytes | memoryview) -> Iterator[memoryview]:
    """The packets of sync-aligned data (whole packets only)"""
    view = memoryview(data)
    for pos in range(0, len(view) - PACKET_SIZE + 1, PACKET_SIZE):
        yield view[pos:pos + PACKET_SIZE]


class PacketAligner:
    """Turns arbitrary byte chunks into whole, sync-aligned transport stream packets."""

    def __init__(self):
        self._buffer = bytearray()
        self.dropped_bytes = 0

    def reset(self) -> None:
        """Forget any partial packet (when switching to another source)"""
        self._buffer.clear()

    def feed(self, data: bytes) -> bytes:
        """Add data and return the whole packets now available (possibly empty)"""
        buffer = self._buffer
        buffer.extend(data)
        out = bytearray()
        pos = 0
        while len(buffer) - pos >= PACKET_SIZE:
            follower = pos + PACKET_SIZE
            if buffer[pos] == SYNC_BYTE and (follower >= len(buffer) or buffer[follower] == SYNC_BYTE):
                out += buffer[pos:pos + PACKET_SIZE]
                pos += PACKET_SIZE
                continue
            resync = self._find_sync(buffer, pos + 1)
            if resync is None:
                break
            self.dropped_bytes += resync - pos
            pos = resync
        del buffer[:pos]
        return bytes(out)

    @staticmethod
    def _find_sync(buffer: bytearray, start: int) -> int | None:
        """The next position that starts a packet whose successor also starts with a sync byte"""
        pos = buffer.find(SYNC_BYTE, start)
        while pos != -1:
            follower = pos + PACKET_SIZE
            if follower >= len(buffer) or buffer[follower] == SYNC_BYTE:
                return pos
            pos = buffer.find(SYNC_BYTE, pos + 1)
        return None


class Pat:
    """A parsed program association table section"""

    def __init__(self, transport_stream_id: int, version: int, programs: list[tuple[int, int]]):
        self.transport_stream_id = transport_stream_id
        self.version = version
        self.programs = programs  # (program_number, pmt_pid); program 0 points at the NIT

    @classmethod
    def parse(cls, packet: bytes | memoryview) -> Pat | None:
        """The PAT carried by a single packet, or None if it is not a complete, valid PAT section"""
        if packet_pid(packet) != PAT_PID or not packet[1] & 0x40:
            return None
        payload = _payload(packet)
        if not payload:
            return None
        start = 1 + payload[0]  # skip the pointer field
        section = payload[start:]
        if len(section) < 12 or section[0] != 0x00:
            return None
        length = ((section[1] & 0x0F) << 8) | section[2]
        if 3 + length > len(section) or length < 9:
            return None
        section = bytes(section[:3 + length])
        if crc32_mpeg(section) != 0:  # the CRC over a section including its own CRC is 0
            return None
        body = section[8:-4]
        programs = [(int.from_bytes(body[i:i + 2], 'big'), int.from_bytes(body[i + 2:i + 4], 'big') & 0x1FFF)
                    for i in range(0, len(body) - 3, 4)]
        return cls(int.from_bytes(section[3:5], 'big'), (section[5] >> 1) & 0x1F, programs)


def _payload(packet: bytes | memoryview) -> bytes:
    control = (packet[3] >> 4) & 0x03
    if not control & 0x01:
        return b''
    start = 4
    if control & 0x02:
        start += 1 + packet[4]
    return bytes(packet[start:PACKET_SIZE]) if start < PACKET_SIZE else b''


STREAM_TYPES = {0x01: 'MPEG-1 video', 0x02: 'MPEG-2 video', 0x1B: 'H.264', 0x24: 'HEVC',
                0x03: 'MPEG-1 audio', 0x04: 'MPEG-2 audio', 0x0F: 'AAC', 0x11: 'AAC-LATM', 0x81: 'AC-3',
                0x87: 'E-AC-3'}
VIDEO_STREAM_TYPES = {0x01, 0x02, 0x1B, 0x24}


def _psi_section(packet: bytes | memoryview, table_id: int) -> bytes | None:
    """A complete PSI section that starts in this packet and fits in it, with a valid CRC"""
    if not packet[1] & 0x40:
        return None
    payload = _payload(packet)
    if not payload:
        return None
    section = payload[1 + payload[0]:]
    if len(section) < 12 or section[0] != table_id:
        return None
    length = ((section[1] & 0x0F) << 8) | section[2]
    if 3 + length > len(section):
        return None
    section = section[:3 + length]
    return section if crc32_mpeg(section) == 0 else None


def parse_pmt(packet: bytes | memoryview) -> list[tuple[int, int]] | None:
    """The (stream_type, pid) list of a PMT carried in one packet, or None if it is not one"""
    section = _psi_section(packet, 0x02)
    if section is None:
        return None
    position = 12 + (((section[10] & 0x0F) << 8) | section[11])
    streams = []
    while position + 5 <= len(section) - 4:
        stream_type = section[position]
        pid = ((section[position + 1] & 0x1F) << 8) | section[position + 2]
        streams.append((stream_type, pid))
        position += 5 + (((section[position + 3] & 0x0F) << 8) | section[position + 4])
    return streams


class StreamCheck:
    """
    Quality figures for a recording, from its packets: transport errors, continuity errors, scrambling, and
    the codecs of the service.
    """

    def __init__(self, service_id: int | None):
        self.service_id = service_id
        self.packets = 0
        self.transport_errors = 0
        self.continuity_errors = 0
        self.scrambled = 0
        self.services: list[int] = []
        self.streams: list[tuple[int, int]] = []
        self._pmt_pid: int | None = None
        self._last_counter: dict[int, int] = {}
        self._repeated: set[int] = set()

    def feed(self, packets: bytes) -> None:
        for packet in iter_packets(packets):
            self.packets += 1
            if packet[1] & 0x80:
                self.transport_errors += 1
                continue
            if packet[3] & 0xC0:
                self.scrambled += 1
            pid = packet_pid(packet)
            self._continuity(packet, pid)
            if pid == PAT_PID and not self.services:
                self._pat(packet)
            elif pid == self._pmt_pid and not self.streams:
                self.streams = parse_pmt(packet) or []

    def _pat(self, packet: memoryview) -> None:
        pat = Pat.parse(packet)
        if pat is None:
            return
        self.services = [number for number, _ in pat.programs if number]
        wanted = [pid for number, pid in pat.programs if number and number == self.service_id]
        others = [pid for number, pid in pat.programs if number]
        if wanted:
            self._pmt_pid = wanted[0]
        elif len(others) == 1:  # a single-service stream: its service id need not be known
            self._pmt_pid = others[0]

    def _continuity(self, packet: memoryview, pid: int) -> None:
        if pid == NULL_PID or not packet[3] & 0x10:
            return
        counter = packet[3] & 0x0F
        discontinuity = packet[3] & 0x20 and packet[4] and packet[5] & 0x80
        last = self._last_counter.get(pid)
        if last is not None and not discontinuity and counter != (last + 1) % 16:
            if counter == last and pid not in self._repeated:
                self._repeated.add(pid)  # one repeated packet is allowed
                return
            self.continuity_errors += 1
        self._repeated.discard(pid)
        self._last_counter[pid] = counter

    @property
    def errors(self) -> int:
        return self.transport_errors + self.continuity_errors

    @property
    def video(self) -> str | None:
        types = [stream_type for stream_type, _ in self.streams if stream_type in VIDEO_STREAM_TYPES]
        return STREAM_TYPES.get(types[0], hex(types[0])) if types else None

    @property
    def audio(self) -> list[str]:
        return [STREAM_TYPES[t] for t, _ in self.streams if t in STREAM_TYPES and t not in VIDEO_STREAM_TYPES]
