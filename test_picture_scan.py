import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import box_reader
import picture_scan
import stream_check

HD = stream_check.Picture(1920, 1080, True)


class Response:
    closed = False

    def close(self):
        self.closed = True


class MeasureTests(unittest.TestCase):
    def test_reads_until_it_has_enough(self):
        response = Response()
        with patch.object(box_reader, 'open_at', return_value=(response, 0)), \
                patch.object(box_reader, 'raw_chunks', return_value=iter([b'x' * 1000] * 5)), \
                patch.object(picture_scan, 'MAX_BYTES', 2000):
            self.assertIsNone(picture_scan.measure('url'))
        self.assertTrue(response.closed)


    def test_a_radio_station_has_no_picture_to_wait_for(self):
        class Check:
            streams, video, picture = [(3, 100)], None, None

            def __init__(self, _service):
                pass

            def feed(self, _packets):
                pass

        with patch.object(box_reader, 'open_at', return_value=(Response(), 0)), \
                patch.object(box_reader, 'raw_chunks', return_value=iter([b'x' * 188] * 5)), \
                patch.object(stream_check, 'StreamCheck', Check):
            self.assertEqual(picture_scan.measure('url'), picture_scan.AUDIO_ONLY)


class ScanTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'pictures.json'
        self.opened = []

    def scan(self, found, busy=lambda: ''):
        def measure(url):
            self.opened.append(url)
            result = found.get(url)
            if isinstance(result, Exception):
                raise result
            return result
        return picture_scan.PictureScan(self.path, lambda c: None if c == 'gone' else c, busy, measure)

    def test_measures_and_keeps_what_it_finds_then_only_the_rest(self):
        found = {'a': HD, 'c': box_reader.BoxReadError('no')}
        scan = self.scan(found)
        self.assertTrue(scan.start(['a', 'b', 'c', 'gone']))
        scan.join()
        self.assertEqual(scan.results, {'a': {'width': 1920, 'height': 1080, 'interlaced': True}})
        self.assertEqual((scan.status()['running'], scan.status()['measured']), (False, 1))
        again = self.scan(found)
        self.assertEqual(again.results, scan.results)
        self.opened.clear()
        again.start(['a', 'b'])
        again.join()
        self.assertEqual(self.opened, ['b'])

    def test_audio_only_is_remembered_so_not_tried_again(self):
        scan = self.scan({'a': picture_scan.AUDIO_ONLY})
        scan.start(['a'])
        scan.join()
        self.assertEqual(scan.results, {'a': {'audio': True}})

    def test_waits_while_the_box_is_busy_and_can_be_stopped(self):
        scan = self.scan({}, busy=lambda: 'Recording')
        self.assertTrue(scan.start(['a']))
        self.assertFalse(scan.start(['a']), 'already running')
        for _ in range(100):
            if scan.status()['waiting']:
                break
            scan.join(0.01)
        self.assertEqual(scan.status()['waiting'], 'Recording')
        scan.stop()
        scan.join()
        self.assertEqual((self.opened, scan.status()['running']), ([], False))

    def test_a_bad_file_is_ignored_and_a_failed_save_reported(self):
        self.path.write_text('nonsense', encoding='utf-8')
        scan = self.scan({'a': HD})
        self.assertEqual(scan.results, {})
        with patch.object(Path, 'replace', side_effect=OSError('full')), \
                self.assertLogs(picture_scan.logger, 'WARNING'):
            scan.start(['a'])
            scan.join()


if __name__ == '__main__':
    unittest.main()
