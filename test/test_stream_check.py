"""The picture a channel sends (size and interlacing), as the channel scan measures it from the video stream"""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from scanning import stream_check
from scanning.stream_check import PACKET_SIZE, PacketAligner, Picture, StreamCheck, crc32_mpeg


class BitWriter:
    """Builds an H.264 RBSP: plain bits and Exp-Golomb codes"""

    def __init__(self):
        self.bits = []

    def u(self, value, count):
        self.bits += [(value >> (count - 1 - i)) & 1 for i in range(count)]
        return self

    def ue(self, value):
        code = value + 1
        length = code.bit_length()
        return self.u(0, length - 1).u(code, length)

    def se(self, value):
        return self.ue(2 * value - 1 if value > 0 else -2 * value)

    def rbsp(self):
        bits = self.bits + [1]  # the stop bit
        bits += [0] * (-len(bits) % 8)
        return bytes(int(''.join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8))


def sps(profile=100, width_mbs=120, height_units=34, frames_only=0, crop_bottom=2, scaling=False, order_type=0):
    """An H.264 sequence parameter set (after the NAL header). The defaults are 1080i: 34 rows of field macroblocks
    (1088 lines), less 8 cropped (crop units are 4 lines in an interlaced 4:2:0 picture)"""
    w = BitWriter().u(profile, 8).u(0, 8).u(40, 8).ue(0)
    if profile in stream_check.H264_HIGH_PROFILES:
        w.ue(1).ue(0).ue(0).u(0, 1).u(1 if scaling else 0, 1)
        if scaling:
            w.u(1, 1)  # the first list is present: delta 0 throughout, then the rest absent
            for _ in range(16):
                w.se(0)
            w.u(0, 7)
    w.ue(0).ue(order_type)
    if order_type == 0:
        w.ue(2)
    elif order_type == 1:
        w.u(0, 1).se(1).se(-1).ue(1).se(2)
    w.ue(4).u(0, 1).ue(width_mbs - 1).ue(height_units - 1).u(frames_only, 1)
    if not frames_only:
        w.u(1, 1)
    w.u(1, 1)
    if crop_bottom:
        w.u(1, 1).ue(0).ue(0).ue(0).ue(crop_bottom)
    else:
        w.u(0, 1)
    return w.rbsp()


def escape(rbsp):
    """Adds the emulation prevention bytes an encoder puts in a NAL unit"""
    out, zeros = bytearray(), 0
    for byte in rbsp:
        if zeros >= 2 and byte <= 3:
            out.append(3)
            zeros = 0
        out.append(byte)
        zeros = zeros + 1 if byte == 0 else 0
    return bytes(out)


def h264_stream(sps_rbsp):
    """An access unit: delimiter, sequence parameter set, picture parameter set and the start of a slice"""
    return (b'\x00\x00\x00\x01\x09\xf0' + b'\x00\x00\x00\x01\x67' + escape(sps_rbsp) +
            b'\x00\x00\x00\x01\x68\xce\x38\x80' + b'\x00\x00\x01\x65\x88\x84' + bytes(300))


def mpeg2_stream(width=720, height=576, progressive=False, extension=True):
    header = b'\x00\x00\x01\xb3' + bytes([width >> 4, ((width & 0x0F) << 4) | height >> 8, height & 0xFF, 0x33])
    header += b'\xff\xff\xe0\x18'
    if extension:  # sequence extension: id 1, main profile and level, then progressive_sequence
        header += b'\x00\x00\x01\xb5' + bytes([0x14, 0x82 | (0x08 if progressive else 0), 0x01, 0x8a, 0x00, 0x01])
    return header + b'\x00\x00\x01\xb8' + bytes(4) + b'\x00\x00\x01\x00' + bytes(300)


# ---- a small transport stream: PAT, PMT and a video PES ----

def section(table_id, body, extension=1):
    length = 5 + len(body) + 4
    data = bytes([table_id, 0xB0 | length >> 8, length & 0xFF, extension >> 8, extension & 0xFF, 0xC1, 0, 0]) + body
    return data + crc32_mpeg(data).to_bytes(4, 'big')


def ts_packets(pid, payload, counter=0):
    """The payload split into packets, the first marked as the start of a unit"""
    packets, first = [], True
    while payload or first:
        chunk, payload = payload[:PACKET_SIZE - 4], payload[PACKET_SIZE - 4:]
        head = bytes([0x47, (0x40 if first else 0) | pid >> 8, pid & 0xFF, 0x10 | counter % 16])
        if len(chunk) < PACKET_SIZE - 4:  # pad with an adaptation field
            pad = PACKET_SIZE - 4 - len(chunk) - 1
            head = head[:3] + bytes([0x30 | counter % 16, pad]) + (b'\x00' + b'\xff' * (pad - 1) if pad else b'')
        packets.append(head + chunk)
        counter, first = counter + 1, False
    return b''.join(packets), counter


PMT_PID, VIDEO_PID = 0x100, 0x110


def transport_stream(stream_type, elementary, service=5, units=6):
    """A service (PMT on PMT_PID) with one video stream (VIDEO_PID) and AAC audio, and `units` video PES packets"""
    pat, _ = ts_packets(0, b'\x00' + section(0x00, bytes([0, service, 0xE0 | PMT_PID >> 8, PMT_PID & 0xFF])))
    pmt_body = bytes([0xE0 | VIDEO_PID >> 8, VIDEO_PID & 0xFF, 0xF0, 0x00,
                      stream_type, 0xE0 | VIDEO_PID >> 8, VIDEO_PID & 0xFF, 0xF0, 0x00,
                      0x0F, 0xE0 | VIDEO_PID >> 8, (VIDEO_PID + 1) & 0xFF, 0xF0, 0x00])
    pmt, _ = ts_packets(PMT_PID, b'\x00' + section(0x02, pmt_body, service))
    video, counter = b'', 0
    for _ in range(units):
        data, counter = ts_packets(VIDEO_PID, b'\x00\x00\x01\xe0\x00\x00\x80\x00\x00' + elementary, counter)
        video += data
    return pat + pmt + video


def measure(data, service=5, chunk=1000):
    check, aligner = StreamCheck(service), PacketAligner()
    for i in range(0, len(data), chunk):
        check.feed(aligner.feed(data[i:i + chunk]))
    return check


class H264Tests(unittest.TestCase):
    def test_broadcast_hd_is_1080i(self):
        self.assertEqual(stream_check.h264_sps_picture(escape(sps())), Picture(1920, 1080, True))
        self.assertEqual(Picture(1920, 1080, True).label, '1080i')

    def test_progressive_baseline_720p(self):
        picture = stream_check.h264_sps_picture(escape(sps(profile=66, width_mbs=80, height_units=45, frames_only=1,
                                                           crop_bottom=0)))
        self.assertEqual(picture, Picture(1280, 720, False))
        self.assertEqual(picture.label, '720p')

    def test_scaling_lists_and_other_picture_orders_are_skipped(self):
        for order_type in (1, 2):
            with self.subTest(order_type=order_type):
                data = escape(sps(scaling=True, order_type=order_type))
                self.assertEqual(stream_check.h264_sps_picture(data), Picture(1920, 1080, True))

    def test_emulation_prevention_bytes_are_removed(self):
        self.assertEqual(stream_check._unescape(b'\x00\x00\x03\x01\x00\x00\x03\x00'), b'\x00\x00\x01\x00\x00\x00')

    def test_a_cut_off_parameter_set_gives_nothing(self):
        self.assertIsNone(stream_check.h264_sps_picture(sps()[:6]))
        self.assertIsNone(stream_check.h264_sps_picture(b'\x64\x00\x28\x00\x00\x00\x00\x00\x00'))

    def test_the_parameter_set_is_found_among_other_units(self):
        self.assertEqual(stream_check.h264_picture(h264_stream(sps())), Picture(1920, 1080, True))
        self.assertIsNone(stream_check.h264_picture(b'\x00\x00\x01\x09\xf0' + bytes(100)))
        # the last unit may be incomplete, so a parameter set at the very end waits for more
        self.assertIsNone(stream_check.h264_picture(b'\x00\x00\x01\x67' + escape(sps())))


class Mpeg2Tests(unittest.TestCase):
    def test_interlaced_and_progressive(self):
        self.assertEqual(stream_check.mpeg2_picture(mpeg2_stream()), Picture(720, 576, True))
        self.assertEqual(stream_check.mpeg2_picture(mpeg2_stream(progressive=True)), Picture(720, 576, False))
        self.assertEqual(stream_check.mpeg2_picture(mpeg2_stream(1920, 1080)), Picture(1920, 1080, True))

    def test_mpeg1_has_no_extension_and_is_progressive(self):
        self.assertEqual(stream_check.mpeg2_picture(mpeg2_stream(352, 288, extension=False)), Picture(352, 288, False))

    def test_no_or_incomplete_header(self):
        self.assertIsNone(stream_check.mpeg2_picture(bytes(100)))
        self.assertIsNone(stream_check.mpeg2_picture(b'\x00\x00\x01\xb3\x2d'))
        self.assertIsNone(stream_check.mpeg2_picture(b'\x00\x00\x01\xb3' + bytes(8)), 'no size')
        self.assertIsNone(stream_check.mpeg2_picture(mpeg2_stream(extension=False)[:12]), 'more may follow')


class StreamCheckTests(unittest.TestCase):
    def test_the_picture_of_the_service_is_measured(self):
        check = measure(transport_stream(0x1B, h264_stream(sps())))
        self.assertEqual(check.video, 'H.264')
        self.assertEqual(check.picture, Picture(1920, 1080, True))
        check = measure(transport_stream(0x02, mpeg2_stream()))
        self.assertEqual((check.video, check.picture), ('MPEG-2 video', Picture(720, 576, True)))

    def test_a_video_the_scan_cannot_read_has_no_picture(self):
        self.assertIsNone(measure(transport_stream(0x24, bytes(400))).picture, 'HEVC is not read')
        self.assertIsNone(measure(transport_stream(0x1B, bytes(400))).picture)

    def test_no_more_than_needed_is_kept(self):
        check = measure(transport_stream(0x1B, bytes(1000), units=8))
        self.assertIsNone(check.picture)
        stream_check.PICTURE_SEARCH_BYTES, saved = 2000, stream_check.PICTURE_SEARCH_BYTES
        try:
            self.assertLessEqual(len(measure(transport_stream(0x1B, bytes(1000), units=8))._video), 2000 + PACKET_SIZE)
        finally:
            stream_check.PICTURE_SEARCH_BYTES = saved


@unittest.skipUnless(shutil.which('ffmpeg'), 'needs ffmpeg')
class EncodedStreamTests(unittest.TestCase):
    """Streams from a real encoder"""

    def encode(self, *args):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / 'out.ts'
            subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', *args, '-f', 'mpegts', str(out)],
                           check=True, timeout=60)
            return measure(out.read_bytes(), service=1, chunk=65536).picture

    def test_mpeg2_interlaced(self):
        self.assertEqual(self.encode('testsrc=s=720x576:r=25:d=1', '-c:v', 'mpeg2video', '-flags', '+ildct+ilme'),
                         Picture(720, 576, True))

    def test_h264_progressive_and_interlaced(self):
        self.assertEqual(self.encode('testsrc=s=1280x720:r=50:d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p'),
                         Picture(1280, 720, False))
        self.assertEqual(self.encode('testsrc=s=1920x1080:r=25:d=1', '-c:v', 'libx264', '-pix_fmt', 'yuv420p',
                                     '-flags', '+ildct+ilme', '-x264-params', 'tff=1'), Picture(1920, 1080, True))


if __name__ == '__main__':
    unittest.main()
