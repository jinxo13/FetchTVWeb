"""Checking a transport stream: whole packets from arbitrary chunks, and the quality of a recording (transport
and continuity errors, scrambling, the codecs of its service, and its picture: size and interlacing, read from
the video's MPEG-2 sequence header or H.264 sequence parameter set). Used by the channel scan.

Taken from FetchTV-PVR's ts.py, so both judge a channel the same way.
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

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


# ---- the picture: size and interlacing ----

# How much of the video stream to look through for its sequence header (sent at least every second or so)
PICTURE_SEARCH_BYTES = 2 * 1024 * 1024
MPEG2_SEQUENCE_HEADER = b'\x00\x00\x01\xb3'
MPEG2_EXTENSION = b'\x00\x00\x01\xb5'
# H.264 profiles whose sequence parameter set carries chroma format, bit depths and scaling lists
H264_HIGH_PROFILES = {100, 110, 122, 244, 44, 83, 86, 118, 128, 138, 139, 134, 135}


@dataclass(frozen=True)
class Picture:
    width: int
    height: int
    interlaced: bool

    @property
    def label(self) -> str:
        """'1080i', '720p', '576i'"""
        return f'{self.height}{"i" if self.interlaced else "p"}'


def mpeg2_picture(data: bytes) -> Picture | None:
    """From an MPEG-1/2 video stream: its sequence header, and its sequence extension (MPEG-2) for interlacing"""
    start = data.find(MPEG2_SEQUENCE_HEADER)
    if start < 0 or start + 7 > len(data):
        return None
    size = data[start + 4:start + 7]
    width, height = (size[0] << 4) | (size[1] >> 4), ((size[1] & 0x0F) << 8) | size[2]
    if not width or not height:
        return None
    extension = data.find(MPEG2_EXTENSION, start + 7)
    while extension >= 0 and extension + 6 <= len(data):
        if data[extension + 4] >> 4 == 1:  # the sequence extension
            return Picture(width, height, not (data[extension + 5] >> 3) & 1)
        extension = data.find(MPEG2_EXTENSION, extension + 4)
    if extension < 0 and data.find(b'\x00\x00\x01\x00', start) >= 0:
        return Picture(width, height, False)  # a picture and no extension: MPEG-1, which is progressive
    return None


class _Bits:
    """Reads an H.264 RBSP bit by bit, with Exp-Golomb codes"""

    def __init__(self, data: bytes):
        self.data = data
        self.position = 0

    def bit(self) -> int:
        byte = self.position >> 3
        if byte >= len(self.data):
            raise ValueError('out of data')
        value = (self.data[byte] >> (7 - (self.position & 7))) & 1
        self.position += 1
        return value

    def bits(self, count: int) -> int:
        value = 0
        for _ in range(count):
            value = (value << 1) | self.bit()
        return value

    def ue(self) -> int:
        zeros = 0
        while not self.bit():
            zeros += 1
            if zeros > 31:
                raise ValueError('bad Exp-Golomb code')
        return (1 << zeros) - 1 + self.bits(zeros)

    def se(self) -> int:
        value = self.ue()
        return (value + 1) // 2 if value & 1 else -(value // 2)


def _unescape(nal: bytes) -> bytes:
    """A NAL unit's payload without its emulation prevention bytes (00 00 03 -> 00 00)"""
    out, zeros = bytearray(), 0
    for byte in nal:
        if zeros >= 2 and byte == 3:
            zeros = 0
            continue
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def _skip_scaling_list(bits: _Bits, size: int) -> None:
    last, following = 8, 8
    for _ in range(size):
        if following:
            following = (last + bits.se() + 256) % 256
        last = following or last


def _chroma_format(bits: _Bits, profile: int) -> int:
    """The chroma format, which only the high profiles say, reading past the rest of what they add"""
    if profile not in H264_HIGH_PROFILES:
        return 1
    chroma_format = bits.ue()
    if chroma_format == 3:
        bits.bit()  # separate_colour_plane_flag
    bits.ue()
    bits.ue()  # bit depths
    bits.bit()  # qpprime_y_zero_transform_bypass_flag
    if bits.bit():  # seq_scaling_matrix_present_flag
        _skip_scaling_matrix(bits, 12 if chroma_format == 3 else 8)
    return chroma_format


def _skip_scaling_matrix(bits: _Bits, lists: int) -> None:
    for index in range(lists):
        if bits.bit():
            _skip_scaling_list(bits, 16 if index < 6 else 64)


def _skip_picture_order(bits: _Bits) -> None:
    bits.ue()  # log2_max_frame_num_minus4
    order_type = bits.ue()
    if order_type == 0:
        bits.ue()
    elif order_type == 1:
        bits.bit()
        bits.se()
        bits.se()
        for _ in range(bits.ue()):
            bits.se()


def h264_sps_picture(sps: bytes) -> Picture | None:
    """The picture of an H.264 sequence parameter set (the NAL unit after its header byte, still escaped)"""
    bits = _Bits(_unescape(sps))
    try:
        profile = bits.bits(8)
        bits.bits(16)  # constraint flags, level
        bits.ue()  # seq_parameter_set_id
        chroma_format = _chroma_format(bits, profile)
        _skip_picture_order(bits)
        bits.ue()  # max_num_ref_frames
        bits.bit()  # gaps_in_frame_num_value_allowed_flag
        width_mbs, height_units = bits.ue() + 1, bits.ue() + 1
        frames_only = bits.bit()
        if not frames_only:
            bits.bit()  # mb_adaptive_frame_field_flag
        bits.bit()  # direct_8x8_inference_flag
        crop = [bits.ue() for _ in range(4)] if bits.bit() else [0, 0, 0, 0]
    except ValueError:
        return None
    crop_x = 2 if chroma_format in (1, 2) else 1
    crop_y = (2 if chroma_format == 1 else 1) * (2 - frames_only)
    width = width_mbs * 16 - crop_x * (crop[0] + crop[1])
    height = (2 - frames_only) * height_units * 16 - crop_y * (crop[2] + crop[3])
    if width <= 0 or height <= 0:
        return None
    return Picture(width, height, not frames_only)


def h264_picture(data: bytes) -> Picture | None:
    """From an H.264 elementary stream: its first sequence parameter set that can be read"""
    position = data.find(b'\x00\x00\x01')
    while 0 <= position < len(data) - 4:
        following = data.find(b'\x00\x00\x01', position + 3)
        if data[position + 3] & 0x1F == 7:  # a sequence parameter set
            end = following if following >= 0 else len(data)
            if following >= 0:
                picture = h264_sps_picture(data[position + 4:end])
                if picture:
                    return picture
        position = following
    return None


PICTURE_READERS = {0x01: mpeg2_picture, 0x02: mpeg2_picture, 0x1B: h264_picture}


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
        self.picture: Picture | None = None
        self._video: bytearray = bytearray()
        self._video_pid: int | None = None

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
                self._video_pid = next((p for t, p in self.streams if t in PICTURE_READERS), None)
            elif pid == self._video_pid and self.picture is None and not packet[3] & 0xC0:
                self._picture(packet)

    def _picture(self, packet: memoryview) -> None:
        """Collects the video stream until its picture can be read (or enough has been looked through)"""
        if len(self._video) >= PICTURE_SEARCH_BYTES:
            return
        self._video += _payload(packet)
        if packet[1] & 0x40 and len(self._video) > 1024:  # a new PES packet: try what has arrived
            stream_type = next(t for t, p in self.streams if p == self._video_pid)
            self.picture = PICTURE_READERS[stream_type](bytes(self._video))
            if self.picture:
                self._video = bytearray()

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
