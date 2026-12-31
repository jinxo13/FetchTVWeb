import os
import tempfile
import unittest
from unittest.mock import patch

from box_fakes import NULL_PACKET, FakeBox, clocked_stream, packet
from streaming import box_reader
from streaming.box_reader import PACKET, BoxReadError


class ReaderTestCase(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.box = self.enterContext(FakeBox(self.folder.name))
        self.data = clocked_stream(60)  # 3000 packets, a minute long
        self.add('rec', self.data)
        box_reader._timelines.clear()

    def add(self, name, data):
        with open(os.path.join(self.folder.name, name), 'wb') as file:
            file.write(data)

    def read(self, name='rec', offset=0):
        size, body = box_reader.open_recording(self.box.url(name), offset)
        return size, b''.join(body)


class ReadTests(ReaderTestCase):
    def test_the_whole_file_exactly(self):
        size, data = self.read()
        self.assertEqual((size, data), (len(self.data), self.data))
        self.assertEqual(self.box.requests, [('rec', 'bytes=0-')])

    def test_from_inside_a_packet(self):
        for offset in (1, 187, 188, 5000, len(self.data) - 1):
            with self.subTest(offset=offset):
                self.assertEqual(self.read(offset=offset)[1], self.data[offset:])
        self.assertTrue(all(int(r[6:-1]) % PACKET == 0 for _, r in self.box.requests))

    def test_past_the_end(self):
        self.assertEqual(self.read(offset=len(self.data)), (len(self.data), b''))

    def test_a_growing_recording_has_no_size_and_its_padding_is_dropped(self):
        self.box.growing.add('rec')  # served at rec.mpg only
        self.assertEqual(self.read('rec.mpg'), (None, self.data))
        self.assertEqual(self.read('rec.mpg', offset=1000)[1], self.data[1000:])
        with self.assertRaises(box_reader.BoxReadError):
            self.read('rec')  # as the box: without .mpg, 404 until it has finished

    def test_a_recording_that_stops_early_is_resumed_where_it_stopped(self):
        self.box.break_after = 100_000
        self.assertEqual(self.read()[1], self.data)
        self.assertEqual(len(self.box.requests), 2)
        resumed = int(self.box.requests[1][1][6:-1])
        self.assertEqual(resumed % PACKET, 0)
        self.assertLessEqual(resumed, 100_000)

    def test_giving_up_after_repeated_early_ends(self):
        self.box.break_always = 50_000
        with self.assertRaisesRegex(BoxReadError, 'ended early'):
            self.read()
        self.assertEqual(len(self.box.requests), box_reader.RESUMES + 1)

    def test_box_errors(self):
        with self.assertRaisesRegex(BoxReadError, '404'):
            self.read('missing')
        self.box.status = 500
        with self.assertRaisesRegex(BoxReadError, '500'):
            box_reader.recording_size(self.box.url('rec'))

    def test_null_packets_are_dropped_but_other_data_is_kept(self):
        chunks = [NULL_PACKET + packet(5)[:100], packet(5)[100:] + NULL_PACKET[:50], NULL_PACKET[50:]]
        self.assertEqual(b''.join(box_reader.without_nulls(chunks)), packet(5))


class TimelineTests(ReaderTestCase):
    def test_duration_and_seeking(self):
        timeline = box_reader.timeline(self.box.url('rec'))
        self.assertAlmostEqual(timeline.duration, 59.8, delta=0.1)
        for seconds in (0, 1, 12.5, 30, 59):
            with self.subTest(seconds=seconds):
                offset = timeline.offset_for(seconds)
                self.assertEqual(offset % PACKET, 0)
                found = timeline.time_at(offset)
                self.assertLessEqual(abs(found - seconds), box_reader.SEEK_TOLERANCE_SEC + 0.2)
        self.assertEqual(timeline.offset_for(-5), 0)
        self.assertGreater(timeline.offset_for(999), 0)

    def test_the_timeline_is_remembered(self):
        first = box_reader.timeline(self.box.url('rec'))
        asked = len(self.box.requests)
        self.assertIs(box_reader.timeline(self.box.url('rec')), first)
        self.assertEqual(len(self.box.requests), asked)

    def test_the_clock_wrapping_round(self):
        self.add('wrap', clocked_stream(20, start=2 ** 33 - 90_000 * 5))
        timeline = box_reader.timeline(self.box.url('wrap'))
        self.assertAlmostEqual(timeline.duration, 19.8, delta=0.1)
        self.assertAlmostEqual(timeline.time_at(timeline.offset_for(10)), 10, delta=1.2)

    def test_recordings_that_cannot_be_seeked(self):
        self.box.growing.add('rec')  # served at rec.mpg only
        self.assertIsNone(box_reader.timeline(self.box.url('rec.mpg')))
        self.add('noclock', b''.join(packet(0x100, bytes([i % 256])) for i in range(500)))
        self.assertIsNone(box_reader.timeline(self.box.url('noclock')))
        self.add('empty', b'')
        self.assertIsNone(box_reader.timeline(self.box.url('empty')))

    def test_only_the_first_clocks_stream_is_used(self):
        mixed = b''.join(packet(0x200, b'', 5) + chunk for chunk in
                         (self.data[i:i + PACKET] for i in range(0, len(self.data), PACKET)))
        self.add('mixed', mixed)
        timeline = box_reader.timeline(self.box.url('mixed'))
        self.assertEqual(timeline.pid, 0x200)
        self.assertEqual(timeline.duration, 0)
        self.assertEqual(timeline.offset_for(30), 0)

    def test_the_cache_is_bounded(self):
        with patch.object(box_reader, 'TIMELINE_CACHE', 2):
            for name in ('a', 'b', 'c'):
                self.add(name, clocked_stream(2))
                box_reader.timeline(self.box.url(name))
        self.assertEqual(list(box_reader._timelines), [self.box.url('b'), self.box.url('c')])


if __name__ == '__main__':
    unittest.main()
