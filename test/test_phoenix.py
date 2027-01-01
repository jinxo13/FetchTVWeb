import json
import logging
import re
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pyfetchtv.api.const.remote_keys import RemoteKey

from backends import phoenix, phoenix_page, tvheadend
from box_fakes import FakePhoenixPage, FakeTvheadend, clocked_stream
from services import phoenix_release
from streaming import box_reader


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


NEWS, SPORT, FILM, SPECIAL = 'aaaa000000001' + '0' * 19, 'bbbb000000002' + '0' * 19, 'cccc000000003' + '0' * 19, 'dddd1' * 6


def library(fake: FakeTvheadend) -> None:
    """Two channels, a listing on each, a finished recording, one being made, one booked and a series rule"""
    now = int(time.time())
    fake.answers['api/channeltag/grid'] = {'entries': [{'uuid': 'r1', 'name': 'Radio channels'}]}
    fake.answers['api/channel/grid'] = {'total': 3, 'entries': [
        {'uuid': NEWS, 'name': 'Example One HD', 'number': 2, 'icon_public_url': 'imagecache/1', 'tags': []},
        {'uuid': SPORT, 'name': 'Example Radio', 'number': 200, 'tags': ['r1']},
        {'uuid': FILM, 'name': 'Off', 'number': 3, 'enabled': False}]}

    def event(number, channel, title, **more):
        return {'eventId': number, 'channelUuid': channel, 'title': title, 'start': now - 600, 'stop': now + 1200, **more}
    fake.answers['api/epg/events/grid'] = {'totalCount': 3, 'entries': [
        event(11, NEWS, 'Evening Bulletin', subtitle='Late', description='What happened', genre=[0x20],
              seasonNumber=2, episodeNumber=5),
        event(12, SPORT, 'Breakfast'), {'eventId': 13, 'title': 'No channel'}]}

    def entry(uuid, title, status, **more):
        return {'uuid': uuid, 'disp_title': title, 'sched_status': status, 'channel': NEWS, 'start': now - 600,
                'stop': now + 1200, 'filesize': 188 * 100, **more}
    fake.answers['api/dvr/entry/grid_finished'] = {'entries': [
        entry(FILM, 'A Film', 'completed', episode_disp='Season 3.Episode 7', autorec=SPECIAL, broadcast=99)]}
    fake.answers['api/dvr/entry/grid_upcoming'] = {'entries': [
        entry(NEWS, 'Evening Bulletin', 'recording', broadcast=11), entry(SPORT, 'Later', 'scheduled')]}
    fake.answers['api/dvr/autorec/grid'] = {'entries': [{'uuid': SPECIAL, 'title': 'A Film', 'channel': NEWS}]}
    fake.answers['api/dvr/config/grid'] = {'entries': [{'uuid': 'config1', 'name': ''}]}
    for path in ('entry/create_by_event', 'entry/stop', 'entry/cancel', 'entry/remove', 'autorec/create'):
        fake.answers['api/dvr/' + path] = {}
    fake.answers['api/idnode/delete'] = {}


class PhoenixTestCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tvheadend, 'is_home_address', return_value=True))
        self.enterContext(patch.object(phoenix_release, 'latest', return_value=None))
        self.fake = self.enterContext(FakeTvheadend())

    def client(self, password='example-password', **options):
        client = phoenix.PhoenixClient('127.0.0.1', self.fake.port, 'viewer', password, **options)
        self.addCleanup(client.close)
        return client


class ProbeTests(PhoenixTestCase):
    def probe(self, password='example-password'):
        client = tvheadend.Tvheadend('127.0.0.1', self.fake.port, 'viewer', password)
        self.addCleanup(client.close)
        return phoenix.probe(client)

    def test_all_steps(self):
        result = self.probe()
        self.assertEqual(result['steps'], {'reached': True, 'login': True, 'channels': True, 'record': True})
        self.assertEqual((result['ok'], result['version'], result['channels'], result['listings']),
                         (True, '4.3-test', 3, 40))

    def test_wrong_password(self):
        result = self.probe('nope')
        self.assertEqual((result['ok'], result['error']), (False, 'WRONG_LOGIN'))
        self.assertEqual(result['steps'], {'reached': True, 'login': False, 'channels': False, 'record': False})

    def test_a_user_who_may_not_record(self):
        self.fake.forbidden.add('api/dvr/config/grid')
        result = self.probe()
        self.assertTrue(result['ok'])
        self.assertFalse(result['steps']['record'])
        self.assertIn('not allowed to record', result['message'])

    def test_a_user_who_may_not_see_channels(self):
        self.fake.forbidden.add('api/channel/grid')
        result = self.probe()
        self.assertEqual((result['ok'], result['error']), (False, 'NOT_ALLOWED'))


class RemoteTests(PhoenixTestCase):
    """A box paired with its own web page"""

    def setUp(self):
        super().setUp()
        library(self.fake)
        self.page = self.enterContext(FakePhoenixPage())
        self.page.tokens.add('token')
        self.enterContext(patch.object(phoenix_page, 'PORT', self.page.port))
        self.enterContext(patch.object(phoenix, 'TV_SEC', 0))
        self.box_client = self.client(web_token='token')
        with patch.object(self.box_client, '_watch'):
            self.box_client.login()
        self.box = self.box_client.get_box(phoenix.TERMINAL_ID)
        self.box_client.check()

    def show(self, **playing):
        self.page.playing = playing
        self.assertEqual(self.box_client.read_page(), '')
        return self.box.state.play_state.name, self.box.pausable

    def test_what_is_offered_and_the_version(self):
        self.assertTrue(self.box.capabilities['remote'])
        self.assertTrue(self.box_client.about(self.box)['capabilities']['remote'])
        self.assertFalse(phoenix.PhoenixClient.capabilities['remote'], 'not for a box that is not paired')
        self.assertEqual(self.box.to_dict()['phoenix_version'], '2026.01.31 build 7')

    def test_what_the_tv_is_doing(self):
        self.assertEqual((self.box.state.play_state.name, self.box.pausable), ('IDLE', None))
        self.assertEqual(self.show(title='Example One', live=True, channel=NEWS, mode='relay'), ('LIVE', None))
        self.assertEqual(self.box.state.channel_id, str(phoenix.number(NEWS)))
        self.assertEqual(self.box.get_current_program().title, 'Evening Bulletin')
        self.assertEqual(self.show(live=True, channel=NEWS, mode='frozen'), ('PAUSED', None))
        self.assertEqual(self.show(live=True, channel=NEWS, mode='buffer'), ('PLAYING', True))
        self.assertEqual(self.show(title='A Film', live=False), ('PLAYING', False))
        self.assertEqual((self.box.state.media_title, self.box.state.channel_id), ('A Film', ''))
        self.assertIsNone(self.box.get_current_program())
        self.assertIs(self.box.state_message()['pausable'], False)

    def test_each_tuner(self):
        self.fake.answers['api/mpegts/mux/grid'] = {'entries': [
            {'name': 'UHF 41', 'network': 'Aerial', 'iptv_url': 'http://127.0.0.1:9990/mux/620500000/7'}]}
        self.fake.answers['api/mpegts/network/grid'] = {'entries': [{'networkname': 'Aerial', 'max_streams': 3}]}
        self.fake.answers['api/status/inputs'] = {'entries': [{'stream': 'UHF 41 in Aerial'}]}
        self.fake.answers['api/status/subscriptions'] = {'entries': [
            {'service': 'IPTV #1/Aerial/UHF 41/Example', 'channel': 'Example Two', 'title': 'DVR: A Film'}]}

        def tuner(name, state, use='Recording or streaming', *reading):
            return {'name': name, 'state': state, 'use': use,
                    **dict(zip(('frequency', 'strength', 'quality'), reading or (None,) * 3, strict=False))}
        self.page.tuners = [
            tuner('Tuner 1', 'streaming', 'Recording or streaming', 620.5, 65, 98), tuner('Tuner 2', 'idle'),
            tuner('Tuner 3', 'quarantined'), tuner('Tuner 4 (live TV)', 'streaming', 'Live TV', 620.5, 71, 100)]
        self.page.playing = {'title': 'x', 'live': True, 'channel': NEWS, 'mode': 'relay'}
        self.box_client._guide_read = 0.0
        self.box_client.check()
        tuners = self.box.tuners
        self.assertEqual((tuners['total'], tuners['in_use']), (3, 2), 'the TV\'s own is not counted')
        one, two, three, four = tuners['slots']
        self.assertEqual(one, {'name': 'Tuner 1', 'tv': False, 'free': False, 'use': 'Recording',
                               'channels': ['Example Two']})
        self.assertEqual(two, {'name': 'Tuner 2', 'tv': False, 'free': True})
        self.assertIn('Unavailable', three['use'])
        self.assertEqual((four['name'], four['tv'], four['use'], four['channels']),
                         ('Tuner 4', True, 'Live TV', ['Example One HD']))
        self.fake.forbidden.add('api/status/inputs')
        self.box_client.check()
        self.assertEqual(self.box.tuners['slots'][0]['use'], 'Recording or streaming', 'as the page says')
        self.page.tuners = None
        self.box_client.check()
        self.assertIsNone(self.box.tuners)

    def test_how_channels_are_received(self):
        self.fake.answers['api/mpegts/mux/grid'] = {'entries': [
            {'name': 'UHF 41', 'network': 'Aerial', 'iptv_url': 'http://127.0.0.1:9990/mux/620500000/7'}]}
        self.fake.answers['api/mpegts/service/grid'] = {'entries': [
            {'uuid': 's1', 'network': 'Aerial', 'multiplex': 'UHF 41'}, {'uuid': 's2', 'network': 'Internet'}]}
        for channel, service in zip(self.fake.answers['api/channel/grid']['entries'], ('s1', 's2'), strict=False):
            channel['services'] = [service]
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / 'reception.json'
        self.box_client._reception = phoenix.Reception(path)
        self.box_client._guide_read = 0.0
        self.box_client.check()
        self.assertEqual(self.box_client.reception(self.box), {}, 'not received yet')
        reading = {'name': 'Tuner 1', 'state': 'streaming', 'frequency': 620.5, 'strength': 65, 'quality': 98}
        self.page.tuners = [reading, {**reading, 'frequency': 600.5, 'quality': None}, {'state': 'idle'}]
        news = phoenix.number(NEWS)
        self.box_client.note_reception(phoenix.number(SPORT))
        self.assertEqual(self.box_client.reception(self.box), {}, 'an internet channel has none')
        self.box_client.note_reception(news)
        found = self.box_client.reception(self.box)
        self.assertEqual(list(found), [str(news)])
        self.assertEqual({k: v for k, v in found[str(news)].items() if k != 'time'},
                         {'frequency': 620.5, 'strength': 65, 'quality': 98})
        self.assertEqual(phoenix.Reception(path).known, self.box_client._reception.known, 'kept')
        with patch.object(self.box_client, 'read_page') as read:
            self.box_client.note_reception(news)
            read.assert_not_called()
        written = path.stat().st_mtime_ns
        self.box_client.read_page()
        self.assertEqual(path.stat().st_mtime_ns, written, 'the same again is not written')
        for text in ('{', '{"620.5": {}}', '[1]'):
            path.write_text(text)
            self.assertEqual(phoenix.Reception(path).known, {})
        unwritable = phoenix.Reception(path.parent / 'missing' / 'reception.json')
        unwritable.take([reading])
        self.assertEqual(list(unwritable.known), [620.5])

    def test_buttons(self):
        self.show(title='A Film', live=False)
        for key in (RemoteKey.PlayPause, RemoteKey.Select, RemoteKey.Stop):
            self.assertTrue(self.box.send_key(key))
        self.assertEqual(self.page.done, [('key', {'key': 'PAUSE'}), ('key', {'key': 'OK'}), ('stop', {})])
        self.assertFalse(self.box.send_key(RemoteKey.Stop))
        self.assertEqual(self.box_client.not_sent(), ('Nothing is playing.', 502))
        self.assertFalse(self.box.send_key(RemoteKey.Rewind))
        self.assertEqual(self.box_client.not_sent()[1], 501)

    def test_the_pages_are_told_what_the_tv_then_does(self):
        before = len(self.box_client.messages)
        self.assertTrue(self.box.play_channel(str(phoenix.number(NEWS))))
        for _ in range(500):
            if len(self.box_client.messages) > before:
                break
            time.sleep(0.01)
        self.assertEqual(self.box_client.messages[-1].message['channel_id'], str(phoenix.number(NEWS)))

    def test_channels_that_cannot_be_shown(self):
        self.assertFalse(self.box.play_channel('5'))
        self.assertIn('does not have that channel', self.box_client.last_error)
        self.page.awake = False
        self.assertFalse(self.box.play_channel(str(phoenix.number(NEWS))))
        self.assertIn('standby', self.box_client.last_error)
        self.assertEqual(self.page.done, [])

    def test_standby_is_said_to_the_pages_at_once(self):
        before = len(self.box_client.messages)
        self.page.awake = False
        self.box_client.read_page()
        self.assertTrue(self.box.is_in_standby)
        self.assertEqual([m.group.name for m in self.box_client.messages[before:]], ['BOX'])
        self.box_client.read_page()
        self.assertEqual(len(self.box_client.messages), before + 1, 'only when it changes')
        self.assertTrue(self.box.is_alive())
        self.assertEqual(len(self.box_client.messages), before + 2, 'or when asked')

    def test_a_page_that_does_not_answer_changes_nothing(self):
        self.page.raw = (500, b'')
        self.assertFalse(self.box.is_alive())
        self.assertFalse(self.box.play_channel(str(phoenix.number(NEWS))))
        self.assertEqual(self.box_client.not_sent()[1], 502)
        self.assertTrue(self.box.capabilities['remote'])
        self.assertEqual(self.box.phoenix_version, '2026.01.31 build 7')

    def test_a_box_that_has_forgotten_the_app(self):
        self.page.tokens.clear()
        self.assertFalse(self.box.send_key(RemoteKey.Menu))
        self.assertEqual(self.box_client.not_sent(), (phoenix.FORGOTTEN, 502))
        self.assertEqual(self.box_client.read_page(), phoenix.FORGOTTEN)
        self.assertFalse(self.box.capabilities['remote'])
        self.assertEqual(self.box.phoenix_version, '')


class ClientTests(PhoenixTestCase):
    def test_the_box_in_pyfetchtvs_shape(self):
        client = self.client()
        self.assertTrue(client.login())
        self.assertTrue(client.is_connected)
        box = client.get_box(phoenix.TERMINAL_ID)
        data = box.to_dict()
        self.assertEqual((data['terminal_id'], data['ip_address'], data['server_version']),
                         ('phoenix', '127.0.0.1', '4.3-test'))
        self.assertEqual(data['capabilities'], phoenix.PhoenixClient.capabilities)
        self.assertEqual((box.storage.free_space, box.storage.recordings_space), (3, 4))
        self.assertEqual((client.get_epg(), client.find_program('x'), client.messages), ({}, [], []))
        self.assertIsNone(box.get_current_program())
        self.assertFalse(box.send_key('Power') or box.play_channel('1') or box.is_alive())

    def test_each_check_says_the_box_is_there(self):
        client = self.client()
        with patch.object(client, '_watch'):
            client.login()
        client.check()  # reads the guide: the pages load everything again
        client.check()
        self.assertEqual([(m.sequence, m.group.name) for m in client.messages], [(1, 'BOX'), (2, 'STATE')])
        self.fake.password = 'changed'
        client.check()
        self.assertEqual(len(client.messages), 2, 'not said to be there')

    def test_disk_space_that_is_not_told(self):
        self.fake.forbidden.add('comet/poll')
        client = self.client()
        self.assertTrue(client.login())
        self.assertEqual(client.get_box(phoenix.TERMINAL_ID).storage.recordings_space, 0)

    def test_a_wrong_password_is_not_tried_again(self):
        client = self.client('nope')
        self.assertFalse(client.login())
        self.assertEqual(client.login_error, 'WRONG_LOGIN')
        self.assertIsNone(client._thread)

    def test_the_latest_release_and_tvheadends_pages_are_given(self):
        release = {'version': '2026.01.31 build 7', 'url': 'https://example.com'}
        with patch.object(phoenix_release, 'latest', return_value=release):
            client = self.client(interval=0.01)
            client.login()
            box = client.get_box(phoenix.TERMINAL_ID)
            for _ in range(500):
                if box.latest_release:
                    break
                client._stop.wait(0.01)
        self.assertEqual(box.to_dict()['latest_release'], release)
        self.assertEqual(box.web_url, f'http://127.0.0.1:{self.fake.port}/')

    def test_a_box_that_is_starting_is_tried_again(self):
        answer = self.fake.answers.pop('api/serverinfo')
        with patch.object(tvheadend.Tvheadend, 'server_info', side_effect=tvheadend.Unreachable('starting')):
            client = self.client(interval=0.01)
            self.assertFalse(client.login())
        self.fake.answers['api/serverinfo'] = answer
        for _ in range(500):
            if client.is_connected:
                break
            client._stop.wait(0.01)
        self.assertTrue(client.is_connected)


class LibraryTests(PhoenixTestCase):
    def setUp(self):
        super().setUp()
        library(self.fake)
        self.box_client = self.client()
        with patch.object(self.box_client, '_watch'):
            self.box_client.login()
        self.box_client.read_guide()
        self.box = self.box_client.get_box(phoenix.TERMINAL_ID)
        self.news, self.radio = str(phoenix.number(NEWS)), str(phoenix.number(SPORT))

    def test_channels(self):
        channels = self.box.dvb_channels
        self.assertEqual(sorted(channels), sorted([self.news, self.radio]))
        self.assertEqual(channels[self.news].channel_type.name, 'Television')
        self.assertEqual(channels[self.radio].channel_type.name, 'Radio')
        self.assertEqual(channels[self.news].image_url, 'logo?channel_id=' + self.news)
        guide = self.box_client.epg_channels
        self.assertEqual((guide[self.news].image_url, guide[self.radio].type), ('logo?channel_id=' + self.news, 'radio'))
        self.assertEqual(guide[self.news].to_dict()['name'], 'Example One HD')

    def test_the_guide_and_search(self):
        programme = self.box_client.get_epg(datetime.now())[self.news][0]
        self.assertEqual((programme.title, programme.synopsis, programme.genre, programme.series_no, programme.program_id),
                         ('Evening Bulletin', 'What happened', 'News', '2', 11))
        found = self.box_client.find_program('evening bulletin')
        self.assertEqual((found[0]['program_ids'], found[0]['epg_channels']), ([11], [self.news]))

    def test_recordings_scheduled_and_series(self):
        items = self.box.recordings.items
        film = items[phoenix.number(FILM)]
        self.assertEqual(sorted(items), sorted([phoenix.number(FILM), phoenix.number(NEWS)]))
        self.assertEqual((film.name, film.season, film.episode, film.channel_id, film.size),
                         ('A Film', '3', '7', self.news, 18))
        self.assertNotIn('_file_url', film.to_dict())
        self.assertEqual(len(self.box.recordings.future), 2)
        series = self.box.recordings.series[0]
        self.assertEqual((series.name, series.channel_name, series.id), ('A Film', 'Example One HD', film.series_id))

    def test_a_page_reading_during_a_refresh_sees_the_old_or_the_new(self):
        recordings = self.box.recordings
        items, future, channels = recordings.items, recordings.future, self.box.dvb_channels
        held = [dict(items), dict(future), dict(channels)]
        self.fake.answers['api/dvr/entry/grid_finished'] = {'entries': []}
        self.fake.answers['api/dvr/entry/grid_upcoming'] = {'entries': []}
        self.box_client._read_recordings(self.box)
        self.box_client._read_channels(self.box)
        self.assertEqual([items, future, channels], held, 'what a page is going through is not changed under it')
        self.assertEqual((recordings.items, recordings.future), ({}, {}))
        self.assertEqual(sorted(self.box.dvb_channels), sorted(channels))

    def test_a_channel_name_is_never_empty(self):
        self.assertEqual(self.box_client.channel_name(phoenix.number(NEWS)), 'Example One HD')
        self.assertEqual(self.box_client.channel_name(1), '1')

    def test_a_change_is_told_as_a_fetch_box_tells_it(self):
        self.box_client.check()
        self.box_client.check()
        self.fake.answers['api/dvr/entry/grid_finished'] = {'entries': []}
        before = len(self.box_client.messages)
        self.box_client.check()
        told = self.box_client.messages[before:]
        self.assertEqual([m.command.name for m in told],
                         ['RECORDINGS_DELETE', 'FUTURE_RECORDINGS_LIST', 'SERIES_TAG_LIST', 'I_AM_ALIVE'])
        self.assertEqual(told[0].message, [{'id': phoenix.number(FILM)}])
        self.fake.answers['api/dvr/entry/grid_finished'] = {'entries': [{'uuid': FILM, 'disp_title': 'A Film'}]}
        self.box_client.check()
        self.assertIn('RECORDING_UPDATED', [m.command.name for m in self.box_client.messages])

    def test_the_box_says_what_it_offers(self):
        about = self.box_client.about(self.box)
        self.assertEqual((about['kind'], about['link']['url']), ('phoenix', phoenix_page.page_url(self.box.ip_address)))
        self.assertEqual([(link['label'], link['url']) for link in about['links']], [
            ('Phoenix UI', phoenix_page.page_url(self.box.ip_address)),
            ('Tvheadend UI', self.box.web_url)])
        self.assertEqual((about['capabilities']['live'], about['capabilities']['remote']), (True, False))
        self.assertIn(self.box.ip_address, about['about'])

    def test_how_long_a_box_has_not_answered(self):
        self.box_client.check()
        self.box.heard -= 100
        answer = self.fake.answers.pop('api/serverinfo')
        self.box_client.check()
        self.assertGreaterEqual(self.box_client.silent_for(phoenix.TERMINAL_ID), 100)
        self.fake.answers['api/serverinfo'] = answer
        self.box_client.check()
        self.assertLess(self.box_client.silent_for(phoenix.TERMINAL_ID), 5)
        self.assertIsNone(self.box_client.silent_for('another'))

    def test_booking_and_cancelling(self):
        box, posts = self.box, self.fake.posts
        self.assertTrue(box.record_program(SimpleNamespace(program_id='11')))  # booked already
        self.assertEqual(posts, [])
        self.assertTrue(box.record_program(SimpleNamespace(program_id='12')))
        self.assertEqual(posts[-1], ('api/dvr/entry/create_by_event', {'event_id': '12', 'config_uuid': 'config1'}))
        self.assertTrue(box.cancel_recording('11'))  # being recorded: stopped, not thrown away
        self.assertEqual(posts[-1], ('api/dvr/entry/stop', {'uuid': NEWS}))
        self.assertTrue(box.cancel_recording(str(phoenix.number(SPORT))))  # booked by time, so by its number
        self.assertEqual(posts[-1], ('api/dvr/entry/cancel', {'uuid': SPORT}))
        self.assertFalse(box.cancel_recording('999'))
        self.assertEqual(self.box_client.last_error, phoenix.NOT_BOOKED)

    def test_each_time_a_programme_is_on_is_a_result_of_its_own(self):
        later = int(time.time()) + 7200
        events = self.fake.answers['api/epg/events/grid']['entries']
        events.append({**events[0], 'eventId': 21, 'start': later, 'stop': later + 600})
        events.append({**events[0], 'eventId': 22, 'channelUuid': '0' * 32})  # a channel switched off
        self.box_client.read_guide()
        found = self.box_client.find_program('Evening Bulletin')
        self.assertEqual([result['program_ids'] for result in found], [[11], [21]])
        # the same listing in other capitals on another channel joins it; a second channel of one name does not
        channels = self.fake.answers['api/channel/grid']['entries']
        channels.append({**channels[0], 'uuid': 'e' * 32, 'number': 90})
        events.append({**events[0], 'eventId': 23, 'channelUuid': 'e' * 32})
        events.append({**events[0], 'eventId': 24, 'channelUuid': SPORT, 'title': 'EVENING BULLETIN'})
        self.box_client._guide_read = 0.0
        self.box_client.check()
        now_on = self.box_client.find_program('Evening Bulletin')[0]
        self.assertEqual(sorted(now_on['program_ids']), [11, 24])

    def test_an_episode_named_in_the_title(self):
        self.assertEqual(phoenix.split_title('The Team S3 Ep. 304'), ('The Team', '3', '304'))
        self.assertEqual(phoenix.split_title('A Show: Season 11 Episode 7'), ('A Show', '11', '7'))
        for title in ('Episode 18', 'Channel S4', ''):
            self.assertEqual(phoenix.split_title(title), (title, '', ''))
        row = phoenix.guide_row({'eventId': 1, 'title': 'The Team S3 Ep. 304', 'start': 1, 'stop': 2})
        for value in ('The Team', 'T:The Team', '3', '304'):
            self.assertIn(value, row)
        recorded = phoenix.recording_json(1, {'disp_title': 'The Team S3 Ep. 305'}, {})
        self.assertEqual((recorded['name'], recorded['seriesNumber'], recorded['episodeNumber']), ('The Team', '3', '305'))
        pattern = phoenix.title_pattern('The Team')
        for title, matched in (('The Team', True), ('The Team S3 Ep. 4', True), ('A Show', False),
                               ('The Team: Season 1 Episode 2', True), ('The Team Reunion', False)):
            self.assertEqual(bool(re.match(pattern, title)), matched, title)
        self.assertEqual(phoenix.rule_link(1, {'title': pattern}), 'T:The Team')

    def test_series(self):
        box, posts = self.box, self.fake.posts
        link = 'T:What? (Part 2)'
        self.assertTrue(box.record_series(SimpleNamespace(series_link=link, channel_id=self.news)))
        path, data = posts[-1]
        rule = json.loads(data['conf'])
        self.assertEqual((path, rule['title'], rule['channel'], rule['config_name']),
                         ('api/dvr/autorec/create', r'^What\? \(Part 2\)' + phoenix.ANY_EPISODE + '$', NEWS, 'config1'))
        self.assertEqual(phoenix.rule_link(1, rule), link)
        self.assertTrue(box.record_series(SimpleNamespace(series_link='T:A Film', channel_id=self.news)))
        self.assertFalse(box.record_series(SimpleNamespace(series_link='T:A Film', channel_id='1')))
        self.assertEqual(self.box_client.last_error, 'That series is already being recorded on Example One HD')
        self.assertFalse(box.record_series(SimpleNamespace(series_link=link, channel_id='1')))
        self.assertTrue(box.cancel_series('', 'T:A Film'))
        self.assertEqual(posts[-1], ('api/idnode/delete', {'uuid': SPECIAL}))
        self.assertFalse(box.cancel_series('', 'T:Nothing'))
        self.assertEqual(phoenix.rule_link(7, {'name': 'by time'}), '7')

    def test_deleting(self):
        self.assertFalse(self.box.delete_recordings([123]))
        self.assertEqual((self.box_client.last_error, self.fake.posts), (phoenix.NOT_ON_BOX, []))
        self.assertTrue(self.box.delete_recordings([phoenix.number(FILM), phoenix.number(NEWS)]))
        self.assertEqual(self.fake.posts, [('api/dvr/entry/remove', {'uuid': FILM}),
                                           ('api/dvr/entry/remove', {'uuid': NEWS})])

    def test_a_user_who_may_not_record_is_told_so(self):
        self.fake.forbidden.add('api/dvr/config/grid')
        self.assertFalse(self.box.record_program(SimpleNamespace(program_id='12')))
        self.assertIn('not allowed', self.box_client.last_error)
        self.fake.forbidden.add('api/dvr/entry/remove')
        self.assertFalse(self.box.delete_recordings([phoenix.number(FILM)]))

    def test_two_ids_with_one_number(self):
        first, second = {'uuid': 'a' * 32}, {'uuid': 'a' * 13 + 'b' * 19}
        self.assertEqual(list(phoenix.numbered([first, second, {'uuid': 'zz'}, {}]).values()), [first])

    def test_a_recordings_bytes_are_read_exactly_with_the_login(self):
        data = clocked_stream(4)
        self.fake.files['dvrfile/' + FILM] = data
        url = self.box.recordings.items[phoenix.number(FILM)]._file_url
        self.assertNotIn('example-password', url)
        size, body = box_reader.open_recording(url)
        self.assertEqual((size, b''.join(body)), (len(data), data))
        self.assertEqual(box_reader.read_block(url, 1000, 50), data[1000:1050])
        self.assertAlmostEqual(box_reader.timeline(url).duration, 3.8, delta=0.1)

    def test_a_recording_still_being_made_is_followed_as_it_grows(self):
        data = clocked_stream(4)
        path, half = 'dvrfile/' + NEWS, len(data) // 2
        self.fake.files[path] = data[:half]
        url = self.box.recordings.items[phoenix.number(NEWS)]._file_url
        with patch.object(box_reader, 'FOLLOW_SEC', 0.01):
            size, body = box_reader.open_recording(url)
            self.assertIsNone(size)
            self.assertIsNone(box_reader.recording_size(url))
            read = next(body)
            while len(read) < half:
                read += next(body)
            self.fake.files[path] = data  # recorded since
            read += b''.join(body)
        self.assertEqual(read, data)
        del self.fake.files[path]
        with self.assertRaises(box_reader.BoxReadError):
            list(box_reader.read_from(url))

    def test_a_recording_still_being_made_can_be_gone_back_in(self):
        data = clocked_stream(20)
        path = 'dvrfile/' + NEWS
        self.fake.files[path] = data[:len(data) // 2]
        url = self.box.recordings.items[phoenix.number(NEWS)]._file_url
        with patch.object(box_reader, 'FOLLOW_SEC', 30):  # nothing here may wait for more to be recorded
            first = box_reader.timeline(url)
            self.assertAlmostEqual(first.duration, 10, delta=1)
            self.assertTrue(0 < first.offset_for(5) < len(data) // 2)
            self.assertEqual(box_reader.read_block(url, 0, len(data) * 2), data[:len(data) // 2])
            self.fake.files[path] = data
            self.assertAlmostEqual(box_reader.timeline(url).duration, 20, delta=1)

    def test_where_each_channel_comes_from(self):
        self.fake.answers['api/mpegts/mux/grid'] = {'entries': [
            {'network': 'Aerial', 'iptv_url': 'http://127.0.0.1:9990/mux/1'},
            {'network': 'Internet', 'iptv_url': 'http://192.0.2.20/stream'}]}
        self.fake.answers['api/mpegts/service/grid'] = {'entries': [
            {'uuid': 'air', 'network': 'Aerial'}, {'uuid': 'net', 'network': 'Internet'}]}
        channels = {1: {'services': ['air']}, 2: {'services': ['gone', 'net']}, 3: {'services': []}, 4: {}}
        self.assertEqual(self.box._client._sources(channels), {'1': 'Aerial', '2': 'IPTV'})
        self.fake.answers['api/mpegts/service/grid'] = {'entries': []}
        self.assertEqual(self.box._client._sources(channels), {})

    def test_busy_while_something_is_recording_or_about_to(self):
        client = self.box._client
        client._upcoming = {1: {'sched_status': 'scheduled', 'start_real': time.time() + 3600}}
        self.assertEqual(client.busy_reason(), '')
        client._upcoming[2] = {'sched_status': 'scheduled', 'start': time.time() + 30, 'disp_title': 'News'}
        self.assertEqual(client.busy_reason(), 'Recording News')
        client._upcoming = {3: {'sched_status': 'recording'}}
        self.assertEqual(client.busy_reason(), 'Recording')

    def test_tuners(self):
        self.assertIsNone(self.box.tuners)
        self.fake.answers['api/mpegts/mux/grid'] = {'entries': [
            {'network': 'Aerial', 'iptv_url': 'http://127.0.0.1:9990/mux/1'},
            {'network': 'Internet', 'iptv_url': 'http://192.0.2.20/stream'}]}
        self.fake.answers['api/mpegts/network/grid'] = {'entries': [
            {'networkname': 'Aerial', 'max_streams': 3}, {'networkname': 'Internet', 'max_streams': 4}]}
        self.fake.answers['api/status/inputs'] = {'entries': [
            {'stream': 'UHF 41 in Aerial'}, {'stream': 'Channel 7 in Internet'}]}
        self.fake.answers['api/status/subscriptions'] = {'entries': [
            {'service': 'IPTV #1/Aerial/UHF 41/Example', 'channel': 'Example One', 'title': 'DVR: A Film'}]}
        self.box_client._guide_read = 0.0
        self.box_client.check()
        busy = [{'channels': ['Example One'], 'use': 'Recording'}]
        self.assertEqual(self.box.tuners, {'total': 3, 'in_use': 1, 'busy': busy})
        self.assertEqual(self.box.to_dict()['tuners']['busy'], busy)
        self.box_client.check()
        self.assertEqual(self.box_client.messages[-1].message['tuners']['in_use'], 1)
        self.fake.forbidden.add('api/status/inputs')
        self.box_client.check()
        self.assertIsNone(self.box.tuners)
        self.fake.forbidden.add('api/mpegts/network/grid')
        self.box_client._guide_read = 0.0
        self.box_client.check()
        self.assertIsNone(self.box.tuners)

    def test_pictures_of_listings_and_recordings(self):
        for path, image in (('api/epg/events/grid', 'imagecache/21'), ('api/dvr/entry/grid_finished', 'imagecache/22'),
                            ('api/dvr/entry/grid_upcoming', 'https://elsewhere.example.com/a.jpg')):
            self.fake.answers[path]['entries'][0]['image'] = image
        self.box_client.read_guide()
        self.box_client._read_recordings(self.box)
        listing, = self.box_client.get_epg()[self.news]
        self.assertEqual(listing.to_dict()['picture'], 'guide_picture?id=21')
        self.assertEqual(self.box_client.program_on(self.news).picture, 'guide_picture?id=21')
        self.assertEqual(self.box_client.find_program('Evening Bulletin')[0]['program'].picture, 'guide_picture?id=21')
        self.assertEqual(self.box_client.program_on(self.radio).picture, '')
        film = self.box.recordings.items[phoenix.number(FILM)]
        self.assertEqual(film.to_dict()['picture'], 'guide_picture?id=22')
        running = self.box.recordings.items[phoenix.number(NEWS)]
        self.assertEqual(running.picture, '', 'an address of somewhere else is not the box\'s picture')

    def test_a_picture_that_is_not_one_or_too_large_is_not_passed_on(self):
        self.fake.files['imagecache/5'] = b'\x89PNG...'
        self.fake.files['imagecache/6'] = b'<html>'
        self.assertEqual(self.box_client.picture(5), (b'\x89PNG...', 'image/png'))
        self.assertIsNone(self.box_client.picture(6))
        self.assertIsNone(self.box_client.picture(404))
        with patch.object(phoenix, 'MAX_PICTURE_BYTES', 3):
            self.assertIsNone(self.box_client.picture(5))

    def test_logos(self):
        self.fake.files['imagecache/1'] = b'\x89PNG...'
        self.assertEqual(self.box_client.logo(int(self.news)), (b'\x89PNG...', 'image/png'))
        self.assertIsNone(self.box_client.logo(int(self.radio)))
        self.assertIsNone(self.box_client.logo(1))

    def test_logos_are_fetched_ahead(self):
        self.fake.files['imagecache/1'] = b'\x89PNG...'
        self.box_client.read_logos()
        del self.fake.files['imagecache/1']
        self.assertIsNotNone(self.box_client.logo(int(self.news)))
        self.box_client.close()
        self.box_client.read_logos()

    def test_live_channels(self):
        url = self.box_client.live_url(int(self.news))
        self.assertTrue(url.endswith('stream/channel/' + NEWS + '?profile=pass'))
        self.assertIsNone(self.box_client.live_url(1))


if __name__ == '__main__':
    unittest.main()
