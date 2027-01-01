"""Starting a recording's picture and sound together."""
import unittest

import app  # noqa: F401  (puts server/ on the path)
from streaming import keyframes

VIDEO, AUDIO, TABLE = 0x100, 0x101, 0


def packet(pid, body=b'', start=False, random_access=False):
    head = bytes([0x47, (0x40 if start else 0) | pid >> 8, pid & 0xFF])
    field = bytes([1, 0x40]) if random_access else b''
    return (head + bytes([0x30 if field else 0x10]) + field + body).ljust(188, b'\xff')


def pes(stream_id, seconds, data=b'', stamped=True):
    ticks = int(seconds * 90000) % (1 << 33)
    stamp = bytes([0x21 | (ticks >> 29 & 0x0E), ticks >> 22 & 0xFF, ticks >> 14 & 0xFE | 1, ticks >> 7 & 0xFF,
                   ticks << 1 & 0xFE | 1])
    return bytes([0, 0, 1, stream_id, 0, 0, 0x80, 0x80 if stamped else 0, 5]) + stamp + data


def video(seconds, nal=0x41, **given):
    return packet(VIDEO, pes(0xE0, seconds, b'\x00\x00\x01' + bytes([nal])), start=True, **given)


def audio(seconds, **given):
    return packet(AUDIO, pes(0xC0, seconds, **given), start=True)


def run(packets, size=500):
    data = b''.join(packets)
    out = b''.join(keyframes.from_keyframe(data[i:i + size] for i in range(0, len(data), size)))
    return [out[i:i + 188] for i in range(0, len(out), 188)]


class KeyframeTests(unittest.TestCase):
    def test_picture_and_sound_begin_at_the_first_keyframe(self):
        table, tail = packet(TABLE, b'\x00table', start=True), packet(AUDIO, b'more sound')
        stray = packet(AUDIO, b'the end of an earlier sound')
        key, after, heard = video(10.0, nal=0x67), packet(VIDEO, b'rest of it'), audio(10.1)
        early = audio(10.05)  # written ahead of its picture
        got = run([stray, table, video(9.9), audio(9.5), audio(9.8), early, key, after, heard, tail])
        self.assertEqual(got, [table, early, key, after, heard, tail])

    def test_the_mark_of_a_keyframe_and_a_clock_that_wraps(self):
        top = (1 << 33) / 90000
        key = video(top - 0.1, random_access=True)  # no NAL that says so
        early, later = audio(top - 0.2), audio(0.05)
        self.assertEqual(run([video(top - 0.2), key, early, later]), [key, later])

    def test_sound_with_no_time_is_passed_on(self):
        key, heard = video(1.0, nal=0x65), audio(0, stamped=False)
        self.assertEqual(run([key, heard]), [key, heard])

    def test_with_no_keyframe_the_stream_is_left_as_it_is(self):
        packets = [video(1.0), audio(1.0), b'\x00' * 188]
        self.assertEqual(run(packets), packets)
        data = b''.join(packets) + b'part'
        self.assertEqual(b''.join(keyframes.from_keyframe([data])), data)

    def test_stops_looking_in_a_long_stream(self):
        many = [video(1.0)] * ((keyframes.SEARCH_BYTES + (2 << 20)) // 188)
        late = video(2.0, nal=0x67)
        got = run(many + [late], size=1 << 20)
        self.assertEqual((len(got), got[-1]), (len(many) + 1, late))

    def test_stops_dropping_once_well_past_the_keyframe(self):
        key, filler = video(1.0, nal=0x67), packet(VIDEO, b'x')
        late = audio(0.5)  # would be dropped just after the keyframe
        got = run([key] + [filler] * ((keyframes.SETTLED_BYTES + (2 << 20)) // 188) + [late], size=1 << 20)
        self.assertEqual(got[-1], late)


if __name__ == '__main__':
    unittest.main()
