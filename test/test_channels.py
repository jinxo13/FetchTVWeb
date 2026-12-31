"""Choosing one id per channel, and the channel scan against a fake box"""
import dataclasses
import json
import logging
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.fetchtv_interface import SubscriberMessage

from box_fakes import PACKET, FakeBox
from scanning import channel_scan, channels
from scanning.channels import LISTED, NO_GUIDE, NO_SIGNAL, REFUSED, WORKING, Result
from scanning.stream_check import Picture

HOME, OTHER = 'Adelaide SA', 'Sydney NSW'
NAMES = {1: HOME, 2: OTHER, 9: 'FetchTV NSW'}
TID = '100|AA:BB'


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def channel(cid, number, name, epg_id, hd=False, regions=(1,), **over):
    values = {'id': cid, 'number': number, 'name': name, 'epg_id': epg_id, 'high_definition': hd, 'regions': list(regions),
                  'multiplex': f'mux{number}', 'service_id': None, 'channel_type': 'Television', 'is_recordable': True,
                  'is_visible': True}
    values.update(over)
    return SimpleNamespace(**values)


def result(cid, number, name, epg_id=0, hd=False, regions=(HOME,), status=LISTED, errors=0, video=None):
    return Result(cid, str(number), name, epg_id, hd, list(regions), status=status, errors=errors, video=video)


class ChoosingTests(unittest.TestCase):
    def test_ids_of_a_channel_are_grouped_by_guide_id_and_by_name(self):
        groups = channels.group([result('1', 7, 'Seven', 70), result('2', 70, '7', 71), result('3', 71, '7 HD', 71),
                                 result('4', 2, 'ABC', 20)])
        self.assertEqual(sorted(sorted(r.channel_id for r in g) for g in groups), [['1', '2', '3'], ['4']])

    def test_without_a_scan_the_region_then_hd_then_the_lowest_number_wins(self):
        listed = [result('a', 6, '7', 70), result('b', 60, '7', 70), result('c', 7, '7', 70, regions=(OTHER,)),
                  result('d', 2, 'ABC TV', 20), result('e', 20, 'ABC TV HD', 21, hd=True)]
        choices = channels.choose(listed, HOME)
        self.assertEqual([(c.chosen.channel_id, [a.channel_id for a in c.alternatives]) for c in choices],
                         [('a', ['b', 'c']), ('e', ['d'])])

    def test_after_a_scan_failed_ids_are_dropped_and_working_ones_come_before_untested(self):
        results = [result('a', 6, '7', 70, status=REFUSED), result('b', 60, '7', 70, status=WORKING),
                   result('c', 1, '7', 70, status=LISTED), result('d', 9, 'Nine', 90, status=NO_SIGNAL)]
        choices = channels.choose(results, HOME)
        self.assertEqual([(c.chosen.channel_id, [a.channel_id for a in c.alternatives]) for c in choices],
                         [('b', ['c'])])

    def test_a_clean_stream_beats_an_hd_one_with_errors(self):
        results = [result('a', 1, 'Ten HD', 10, hd=True, status=WORKING, errors=3),
                   result('b', 10, 'Ten', 10, status=WORKING)]
        self.assertEqual(channels.choose(results, HOME)[0].chosen.channel_id, 'b')

    def test_the_measured_picture_beats_the_boxs_hd_flag(self):
        # listed as HD but measured standard definition, against one measured 1080i
        listed_hd = result('a', 1, 'Ten HD', 10, hd=True, status=WORKING)
        listed_hd.height, listed_hd.interlaced = 576, True
        measured = result('b', 10, 'Ten', 10, status=WORKING)
        measured.height, measured.interlaced = 1080, True
        self.assertEqual(channels.choose([listed_hd, measured], HOME)[0].chosen.channel_id, 'b')
        self.assertEqual((listed_hd.picture, measured.picture), ('576i', '1080i'))
        self.assertFalse(listed_hd.high_definition)
        self.assertEqual(result('c', 1, 'C', hd=True).picture, '', 'not measured')
        self.assertTrue(result('c', 1, 'C', hd=True).high_definition, "not measured: the box's flag")

    def test_more_lines_win_between_hd_ids(self):
        p720 = result('a', 1, 'Ten HD', 10, hd=True, status=WORKING)
        p720.height, p720.interlaced = 720, False
        i1080 = result('b', 10, 'Ten HD', 10, hd=True, status=WORKING)
        i1080.height, i1080.interlaced = 1080, True
        self.assertEqual(channels.choose([p720, i1080], HOME)[0].chosen.channel_id, 'b')

    def test_the_region_comes_from_the_working_ids_and_ignores_fetch_tags(self):
        results = [result('a', 1, 'A', regions=(OTHER, 'FetchTV NSW'), status=REFUSED),
                   result('b', 2, 'B', regions=(HOME, 'FetchTV NSW'), status=WORKING),
                   result('c', 3, 'C', regions=(OTHER,), status=REFUSED)]
        self.assertEqual(channels.infer_region(results), HOME)
        self.assertEqual(channels.infer_region([result('a', 1, 'A', regions=(OTHER,))]), OTHER)

    def test_only_recordable_visible_numbered_tv_is_offered(self):
        box = {'1': channel('1', 5, 'A', 1), '2': channel('2', 3, 'B', 2, channel_type='Radio'),
               '3': channel('3', 4, 'C', 3, is_visible=False), '4': channel('4', None, 'D', 4),
               '5': channel('5', 1, 'E', 5, channel_type=SimpleNamespace(name='Television'))}
        self.assertEqual([c.id for c in channels.candidates(box)], ['5', '1'])

    def test_name_keys(self):
        self.assertEqual([channels.name_key(n) for n in ('9HD', 'Nine', 'ABC TV HD', 'HD')],
                         ['9', '9', 'abctv', 'hd'])


class RecordingOnTheBestIdTests(unittest.TestCase):
    def test_a_guide_channel_is_recorded_on_its_best_id(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        settings = channels.ChannelSettings(Path(folder) / 'channels.json')
        box = {'a': channel('a', 6, '7', 70), 'b': channel('b', 7, '7', 70, regions=(2,)),
               'r': channel('r', 200, 'Radio', 99, channel_type='Radio')}
        self.assertEqual(channels.best_for(box, NAMES, settings, '70'), 'a', 'the region, then the lowest number')
        settings.set_results([result('a', 6, '7', 70, status=NO_SIGNAL), result('b', 7, '7', 70, status=WORKING)], True)
        self.assertEqual(channels.best_for(box, NAMES, settings, 70), 'b', 'the one that works here')
        self.assertEqual(channels.best_for(box, NAMES, settings, '99'), 'r', 'not offered: its own id')
        self.assertIsNone(channels.best_for(box, NAMES, settings, '1'))


class SettingsTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(self.folder) / 'channels.json'

    def test_the_region_and_results_are_kept(self):
        settings = channels.ChannelSettings(self.path)
        settings.set_region(HOME)
        settings.set_results([result('a', 1, 'A', status=WORKING, video='H.264')], complete=True)
        again = channels.ChannelSettings(self.path)
        self.assertEqual((again.region, again.scan_complete, again.results[0].video), (HOME, True, 'H.264'))
        again.forget_scan()
        self.assertEqual((channels.ChannelSettings(self.path).results, channels.ChannelSettings(self.path).region),
                         ([], HOME))

    def test_a_damaged_file_is_ignored(self):
        self.path.write_text('{not json', encoding='utf-8')
        self.assertEqual(channels.ChannelSettings(self.path).results, [])
        self.path.write_text(json.dumps({'scan': {'results': [{'nonsense': 1}]}}), encoding='utf-8')
        self.assertEqual(channels.ChannelSettings(self.path).results, [])

    def test_the_summary_without_and_with_a_scan(self):
        box = {'a': channel('a', 6, '7', 70), 'b': channel('b', 60, '7', 70), 'c': channel('c', 2, 'ABC', 20),
               'x': channel('x', 36, 'Unknown', 0)}
        settings = channels.ChannelSettings(self.path)
        summary = channels.summary(box, NAMES, settings, guide_ids={'70', '20'})
        self.assertEqual((summary['source'], summary['region'], summary['ids']), ('listing', HOME, 3))
        self.assertEqual([c['channel_id'] for c in summary['channels']], ['c', 'a'])
        self.assertEqual(summary['regions'], [HOME, OTHER], 'Fetch\'s own tags are not regions to choose')
        self.assertEqual(summary['considered'], {'channel_ids': ['c', 'a', 'b'], 'epg_ids': [20, 70]})

        settings.set_results([result('a', 6, '7', 70, status=NO_SIGNAL), result('b', 60, '7', 70, status=WORKING)],
                             complete=False)
        summary = channels.summary(box, NAMES, settings, guide_ids={'70', '20'})
        self.assertEqual(summary['source'], 'scan')
        self.assertEqual([c['channel_id'] for c in summary['channels']], ['c', 'b'], 'untested ids still count')
        self.assertEqual(summary['untested'], ['c'])
        self.assertEqual([(r['channel_id'], r['status']) for r in summary['not_working']], [('a', NO_SIGNAL)])
        self.assertIn('never played', summary['not_working'][0]['reason'])
        self.assertIn('its multiplex is received', channels.explain(
            result('z', 1, 'Z', status=NO_SIGNAL), {None}))


# ---- the scan ----
class FakeFetch:
    """The parts of pyfetchtv's client and box the scan uses. Recordings are files served by a FakeBox."""

    def __init__(self, server: FakeBox, folder: str, box_channels: dict, guide: dict):
        self.server, self.folder = server, folder
        self.epg_regions = {str(k): SimpleNamespace(location=v.rsplit(' ', 1)[0], state=v.rsplit(' ', 1)[1])
                            for k, v in NAMES.items()}
        self.dvb_channels = box_channels
        self.guide = guide
        self.subscribers = {}
        self.recordings = SimpleNamespace(active=[], future={}, items={})
        self.refuse: set = set()
        self.silent: set = set()  # booked, but nothing is ever recorded
        self.calls: list = []
        self.next_id = 500

    # client
    def get_epg(self, for_date=None):
        return self.guide

    def add_subscriber(self, name, callback):
        self.subscribers[name] = callback

    def remove_subscriber(self, name):
        self.subscribers.pop(name, None)

    def _send(self, command, message):
        for callback in list(self.subscribers.values()):
            callback(SubscriberMessage(int(time.time() * 1000), message, MessageType.RECORDING, command, TID))

    # box
    def refresh_future_recordings(self, timeout=20.0):
        self.calls.append(('refresh',))
        return True

    def record_program(self, params):
        self.calls.append(('record', params.channel_id, str(params.program_id)))
        if params.channel_id in self.refuse:
            self._send(MessageTypeIn.RECORD_PROGRAM_FAILURE, {})
            return
        recording_id = self.next_id
        self.next_id += 1
        name = f'{recording_id}.mpg'
        recording = SimpleNamespace(id=recording_id, program_id=str(params.program_id), pending_delete=False,
                                    dlna_url=self.server.url(str(recording_id)), record_start=0, name='Test')
        self.recordings.items[recording_id] = recording
        self.recordings.active.append(recording_id)
        if params.channel_id not in self.silent:
            Path(self.folder, name).write_bytes(broadcast())
            self.server.growing.add(name)
        self._send(MessageTypeIn.RECORD_PROGRAM_SUCCESS, {'id': recording_id, 'program_id': str(params.program_id)})

    def cancel_recording(self, program_id):
        self.calls.append(('cancel', str(program_id)))
        for recording in self.recordings.items.values():
            if recording.program_id == str(program_id) and recording.id in self.recordings.active:
                self.recordings.active.remove(recording.id)

    def delete_recordings(self, recording_ids):
        self.calls.append(('delete', list(recording_ids)))
        for recording_id in recording_ids:
            self.recordings.items.pop(recording_id, None)


def broadcast(packets=600, pid=0x100) -> bytes:
    """Packets as a broadcast sends them: each one's continuity counter one more than the last"""
    def one(i):
        return (bytes([0x47, pid >> 8 & 0x1F, pid & 0xFF, 0x10 | i % 16]) + i.to_bytes(4, 'big')).ljust(PACKET, b'\xff')
    return b''.join(one(i) for i in range(packets))


def programme(pid, start_offset_ms=-60_000, length_ms=3_600_000):
    now = int(time.time() * 1000)
    return SimpleNamespace(program_id=pid, epg_program_id=f'E{pid}', title=f'Show {pid}',
                           start=now + start_offset_ms, end=now + start_offset_ms + length_ms)


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.folder = self.enterContext(tempfile.TemporaryDirectory())
        self.server = self.enterContext(FakeBox(self.folder))
        box_channels = {'a': channel('a', 1, 'Ten HD', 10, hd=True), 'b': channel('b', 2, 'ABC', 20),
                        'c': channel('c', 3, 'Seven', 30), 'd': channel('d', 4, 'Nine', 40)}
        guide = {'10': [programme('p10')], '20': [programme('p20')], '30': [programme('p30')]}
        self.fetch = FakeFetch(self.server, self.folder, box_channels, guide)
        self.settings = channels.ChannelSettings(Path(self.folder) / 'channels.json')
        self.scan = channel_scan.ChannelScan(self.fetch, self.settings, Path(self.folder))
        self.enterContext(patch.object(channel_scan, 'PLAYABLE_TIMEOUT_SEC', 1.0))
        self.enterContext(patch.object(channel_scan, 'BOOK_TIMEOUT_SEC', 1.0))

    def run_scan(self, seconds=0.5, only=None):
        self.assertTrue(self.scan.start(self.fetch, seconds, only))
        self.scan.join(30)
        self.assertFalse(self.scan.running)
        return {r.channel_id: r for r in self.settings.results}

    def test_a_recording_without_an_id_is_skipped(self):
        # the box has reported one; the scan failed on it before testing anything
        self.fetch.recordings.items[None] = SimpleNamespace(id=None, program_id="1", pending_delete=False)
        self.fetch.recordings.future[None] = SimpleNamespace(id=None, program_id="1", pending_delete=False)
        programme = SimpleNamespace(program_id="1")
        self.assertIsNone(channel_scan.ChannelScan._existing(self.fetch, programme))

    def test_an_empty_entry_in_the_active_list_is_skipped(self):
        # the box has listed one (just after a restart); the scan failed on it
        self.assertEqual(channel_scan.active_ids(SimpleNamespace(active=[None, "12", 7, "x"])), {12, 7})
        self.assertEqual(channel_scan.active_ids(SimpleNamespace(active=None)), set())

    def test_each_id_is_recorded_read_judged_and_its_test_recording_removed(self):
        self.fetch.refuse.add('c')
        results = self.run_scan()
        self.assertEqual({k: r.status for k, r in results.items()},
                         {'a': WORKING, 'b': WORKING, 'c': REFUSED, 'd': NO_GUIDE})
        self.assertGreater(results['a'].megabits, 0)
        self.assertEqual(results['a'].detail, 'clean')
        self.assertEqual(self.fetch.recordings.items, {}, 'every test recording was deleted')
        made = [c for c in self.fetch.calls if c[0] in ('cancel', 'delete')]
        self.assertEqual(made, [('cancel', 'p10'), ('delete', [500]), ('cancel', 'p20'), ('delete', [501])])
        self.assertTrue(self.settings.scan_complete)
        status = self.scan.status()
        self.assertEqual((status['index'], status['total'], status['running']), (4, 4, False))
        self.assertIn('Finished.', [line['text'] for line in status['log']])
        self.assertEqual(json.loads((Path(self.folder) / 'scan-state.json').read_text()), {})

    def test_an_id_that_never_plays_has_no_signal(self):
        self.fetch.silent.add('a')
        results = self.run_scan(only={'a'})
        self.assertEqual(results['a'].status, NO_SIGNAL)
        self.assertNotIn(500, self.fetch.recordings.items)
        self.assertFalse(self.settings.scan_complete, 'testing a few ids is not a complete scan')

    def test_the_users_own_recording_is_read_but_never_cancelled_or_deleted(self):
        own = SimpleNamespace(id=42, program_id='p10', pending_delete=False, record_start=0, name='Mine',
                              dlna_url=self.server.url('42'))
        Path(self.folder, '42.mpg').write_bytes(broadcast())
        self.fetch.recordings.future[42] = own
        self.fetch.recordings.items[42] = own
        with patch.object(channel_scan.ChannelScan, 'busy_reason', return_value=None):
            results = self.run_scan(only={'a'})
        self.assertEqual(results['a'].status, WORKING)
        self.assertFalse([c for c in self.fetch.calls if c[0] in ('record', 'cancel', 'delete')])
        self.assertIn(42, self.fetch.recordings.items)

    def test_it_waits_while_another_recording_is_running(self):
        self.fetch.recordings.active.append(7)
        pauses = []

        def pause(seconds):
            pauses.append(seconds)
            if 7 in self.fetch.recordings.active:
                self.fetch.recordings.active.remove(7)

        self.scan._sleep = pause
        results = self.run_scan(only={'b'})
        self.assertEqual(results['b'].status, WORKING)
        self.assertEqual(pauses[0], channel_scan.IDLE_POLL_SEC)
        self.assertIn('Waiting: 1 recording(s) in progress', [line['text'] for line in self.scan.status()['log']])

    def test_a_scheduled_recording_about_to_start_is_waited_for(self):
        soon = SimpleNamespace(id=9, program_id='x', record_start=int(time.time() * 1000) + 60_000, name='Soon')
        self.fetch.recordings.future[9] = soon
        self.assertEqual(self.scan.busy_reason(self.fetch, 20), 'a scheduled recording starts soon (Soon)')
        soon.record_start += 3600_000
        self.assertIsNone(self.scan.busy_reason(self.fetch, 20))

    def test_stopping_removes_the_test_recording_and_keeps_the_results_so_far(self):
        started = threading.Event()
        real_read = self.scan._read

        def slow_read(*args):
            started.set()
            self.scan._stop.wait(10)
            return real_read(*args)

        self.scan._read = slow_read
        self.assertTrue(self.scan.start(self.fetch, 0.5))
        self.assertTrue(started.wait(10))
        self.assertFalse(self.scan.start(self.fetch, 0.5), 'one scan at a time')
        self.assertTrue(self.scan.stop())
        self.scan.join(30)
        self.assertTrue(self.scan.status()['stopped'])
        self.assertEqual(self.fetch.recordings.items, {})
        self.assertIn(('delete', [500]), self.fetch.calls)
        self.assertFalse(self.scan.stop(), 'nothing left to stop')

    def test_a_test_recording_left_by_an_earlier_scan_is_removed_first(self):
        left = SimpleNamespace(id=77, program_id='old', pending_delete=False, record_start=0, name='Left',
                               dlna_url='')
        self.fetch.recordings.items[77] = left
        (Path(self.folder) / 'scan-state.json').write_text(json.dumps({'recording_id': 77, 'program_id': 'old'}))
        self.run_scan(only={'d'})
        self.assertEqual(self.fetch.calls[:3], [('cancel', 'old'), ('delete', [77]), ('refresh',)])

    def test_new_results_replace_only_the_ids_tested_again(self):
        self.settings.set_results([result('b', 2, 'ABC', 20, status=REFUSED), result('z', 9, 'Z', status=WORKING)],
                                  complete=True)
        results = self.run_scan(only={'b'})
        self.assertEqual({k: r.status for k, r in results.items()}, {'z': WORKING, 'b': WORKING})

    def test_a_scan_runs_while_the_box_lists_a_recording_without_an_id(self):
        # it failed at once, on the first channel, with int(None)
        self.fetch.recordings.items[None] = SimpleNamespace(id=None, program_id='x', pending_delete=False, size=0)
        self.fetch.recordings.active.append(None)
        results = self.run_scan(only={'b'})
        self.assertEqual(results['b'].status, WORKING)

    def test_a_programme_about_to_end_is_not_used(self):
        ending = programme('old', start_offset_ms=-3_590_000)
        following = programme('next', start_offset_ms=ending.end - int(time.time() * 1000))
        self.fetch.guide = {'20': [ending, following]}
        self.scan._sleep = lambda seconds: None
        results = self.run_scan(only={'b'})
        self.assertEqual(results['b'].status, WORKING)
        self.assertIn(('record', 'b', 'next'), self.fetch.calls)

    def test_a_failure_is_reported(self):
        with patch.object(channels, 'candidates', side_effect=RuntimeError('box gone')):
            self.run_scan()
        self.assertEqual(self.scan.status()['error'], 'box gone')
        self.assertEqual(self.fetch.subscribers, {}, 'it stops listening to the box')


class JudgeTests(unittest.TestCase):
    def test_too_little_data_or_scrambling(self):
        check = SimpleNamespace(errors=0, video=None, audio=[], packets=10, scrambled=0, transport_errors=0,
                                continuity_errors=0, picture=None)
        judged = result('a', 1, 'A')
        channel_scan.judge(judged, check, 1000, 10)
        self.assertEqual(judged.status, channels.NO_DATA)
        check.scrambled = 8
        channel_scan.judge(judged, check, 10_000_000, 10)
        self.assertEqual(judged.status, channels.SCRAMBLED)
        check.scrambled, check.errors, check.continuity_errors = 0, 2, 2
        channel_scan.judge(judged, check, 10_000_000, 10)
        self.assertEqual((judged.status, judged.detail, judged.megabits),
                         (WORKING, '0 transport and 2 continuity errors', 8.0))
        self.assertEqual(judged.picture, '')

    def test_the_picture_is_kept(self):
        check = SimpleNamespace(errors=0, video='H.264', audio=['AAC'], packets=10, scrambled=0, transport_errors=0,
                                continuity_errors=0, picture=Picture(1920, 1080, True))
        judged = result('a', 1, 'A')
        channel_scan.judge(judged, check, 10_000_000, 10)
        self.assertEqual((judged.width, judged.height, judged.interlaced, judged.picture), (1920, 1080, True, '1080i'))
        saved = Result.from_dict(json.loads(json.dumps(dataclasses.asdict(judged))))
        self.assertEqual(saved.picture, '1080i')
        self.assertEqual(Result.from_dict({'channel_id': 'x', 'number': '1', 'name': 'X', 'epg_id': 1, 'hd': True}).picture,
                         '', 'results saved before pictures were measured')



class MeasuredPictureTests(unittest.TestCase):
    def test_the_higher_resolution_is_the_better_of_two_listings(self):
        def measured(channel_id, interlaced=None, status=channels.WORKING):
            found = channels.Result(channel_id, channel_id, 'News', 0, False, [], None, status=status)
            if interlaced is not None:
                found.width, found.height, found.interlaced = 1920, 1080, interlaced
            return found

        results = [measured('1', status=channels.NO_ANSWER), measured('2', True), measured('3', False),
                   measured('4', status=channels.LISTED), measured('5', status=channels.NO_SIGNAL)]
        choice = channels.choose(results, None)[0]
        self.assertEqual([choice.chosen.channel_id] + [r.channel_id for r in choice.alternatives],
                         ['3', '2', '4', '1'], 'one that did not answer is kept, after those that might')

    def test_one_boxs_results_are_forgotten_without_the_others(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = channels.ChannelSettings(Path(folder) / 'channels.json')
            settings.set_results([channels.Result(c, c, c, 0, False) for c in '12'], True)
            settings.forget_scan({'1'})
            self.assertEqual(([r.channel_id for r in settings.results], settings.scan_time is None), (['2'], False))
            settings.forget_scan({'2'})
            self.assertEqual((settings.results, settings.scan_time), ([], None))


if __name__ == '__main__':
    unittest.main()
