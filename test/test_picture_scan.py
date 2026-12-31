import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from scanning import channel_scan, channels, picture_scan, stream_check
from streaming import box_reader

HD = stream_check.Picture(1920, 1080, True)


class Response:
    closed = False

    def close(self):
        self.closed = True


def carrying(picture=None, streams=(), video=None, packets=0, scrambled=0):
    """What measure() finds in a stream"""
    return SimpleNamespace(picture=picture, streams=list(streams), video=video, audio=[], errors=0, packets=packets,
                           scrambled=scrambled)


class MeasureTests(unittest.TestCase):
    def read(self, check, chunks=5, **patches):
        response = Response()

        class Check:
            def __init__(self, _service):
                self.__dict__.update(vars(check))
                self.fed = 0

            def feed(self, _packets):
                self.fed += 1

        with patch.object(box_reader, 'open_at', return_value=(response, 0)), \
                patch.object(box_reader, 'raw_chunks', return_value=iter([b'x' * 1000] * chunks)), \
                patch.object(stream_check, 'StreamCheck', Check), patch.multiple(picture_scan, **patches):
            found = picture_scan.measure('url', 5)
        self.assertTrue(response.closed)
        return found.fed

    def test_reads_until_it_knows_or_has_had_enough(self):
        self.assertEqual(self.read(carrying(picture=HD), MAX_BYTES=99_000), 1)
        self.assertEqual(self.read(carrying(streams=[(3, 100)]), MAX_BYTES=99_000), 1, 'a radio station')
        self.assertEqual(self.read(carrying(), MAX_BYTES=2000), 2)

    def test_what_is_found_is_judged(self):
        def judged(check):
            result = channels.Result('1', '1', 'One', 1, False)
            picture_scan.judge(result, check)
            return result.status, result.picture, result.detail

        self.assertEqual(judged(carrying(picture=HD)), ('working', '1080i', ''))
        self.assertEqual(judged(carrying(streams=[(3, 100)])), ('working', '', 'audio only'))
        self.assertEqual(judged(carrying(video='H.264', packets=10, streams=[(27, 100)])), ('working', '', ''))
        self.assertEqual(judged(carrying(packets=10, scrambled=9))[0], 'scrambled')
        self.assertEqual(judged(carrying())[0], 'no answer')


class Client:
    epg_regions = {}
    reason = ''

    def busy_reason(self):
        return self.reason

    def live_url(self, channel_id):
        return None if channel_id == 3 else str(channel_id)

    def note_reception(self, channel_id):
        self.noted = [*getattr(self, 'noted', []), channel_id]


def channel(number):
    return SimpleNamespace(id=str(number), number=number, name=f'Channel {number}', epg_id=number, regions=[],
                           high_definition=False, channel_type='Television', is_recordable=True, is_visible=True,
                           service_id=None, multiplex=None)


class LiveScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.settings = channels.ChannelSettings(self.folder / 'channels.json')
        self.client = Client()
        self.box = SimpleNamespace(dvb_channels={n: channel(n) for n in (1, 2, 3)})

    def scan(self):
        return picture_scan.LiveScan(self.client, self.settings, self.folder)

    def test_each_channel_is_opened_and_what_was_found_is_kept(self):
        def measure(url, _seconds, arrived):
            if url == '2':
                raise box_reader.BoxReadError('no')
            arrived()
            return carrying(picture=HD)

        scan = self.scan()
        with patch.object(picture_scan, 'measure', measure):
            self.assertTrue(scan.start(self.box, 5))
            scan.join()
        self.assertEqual({r.channel_id: r.status for r in self.settings.results},
                         {'1': 'working', '2': 'no answer', '3': 'no answer'})
        self.assertEqual(self.client.noted, [1], 'its reception is read while it is open')
        self.assertTrue(self.settings.scan_complete)

    def test_waits_while_the_box_is_busy_and_can_be_stopped(self):
        self.client.reason = 'Recording'
        scan = self.scan()
        with patch.object(channel_scan, 'IDLE_POLL_SEC', 0.01):
            self.assertTrue(scan.start(self.box, 5))
            for _ in range(100):
                if scan.status()['waiting']:
                    break
                scan.join(0.01)
            self.assertEqual(scan.status()['waiting'], 'Recording')
            scan.stop()
            scan.join()
        self.assertEqual((self.settings.results, scan.running), ([], False))


class OldResultsTests(unittest.TestCase):
    def test_pictures_measured_before_are_not_measured_again(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder) / 'pictures.json'
            old.write_text('{"1": {"width": 1920, "height": 1080, "interlaced": true}, "2": {"audio": true}}',
                           encoding='utf-8')
            settings = channels.ChannelSettings(Path(folder) / 'channels.json')
            box_channels = {n: channel(n) for n in (1, 2, 3)}
            picture_scan.take_old_results(old, {}, {}, settings)
            self.assertTrue(old.exists(), 'the box has not sent its channels yet')
            picture_scan.take_old_results(old, box_channels, {}, settings)
            self.assertEqual([(r.channel_id, r.picture, r.detail) for r in settings.results],
                             [('1', '1080i', ''), ('2', '', 'audio only')])
            self.assertFalse(old.exists())
            old.write_text('nonsense', encoding='utf-8')
            with self.assertLogs(picture_scan.logger, 'WARNING'):
                picture_scan.take_old_results(old, box_channels, {}, settings)


if __name__ == '__main__':
    unittest.main()
