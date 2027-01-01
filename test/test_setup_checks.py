"""The Setup page's checks and choices."""
import logging
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import requests

import app
import state
from backends import phoenix, problems, tvheadend
from scanning import channels
from services import enhancer_artwork, relay_setup, setup_checks
from storage import saved_connection

PHOENIX = {'type': 'phoenix', 'address': '192.0.2.20', 'port': 9981, 'username': 'admin', 'password': 'box-secret'}


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def answer(status=200, body=b''):
    reply = MagicMock(status_code=status)
    reply.__enter__.return_value = reply
    reply.iter_content.return_value = iter([body] if body else [])
    return reply


class Case(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        box = SimpleNamespace(dvb_channels={str(i): SimpleNamespace(id=i) for i in (1, 2)})
        self.backend = Mock(is_connected=True)
        self.backend.get_boxes.return_value = {'a': box}
        self.pictures = Mock()
        self.pictures.has_artwork.return_value = True
        self.pictures.guide.return_value = {'guide': 'Anywhere', 'can_change': True, 'changing': False}
        self.pictures.guide_built.return_value = True
        self.settings = SimpleNamespace(results=[])
        self.enterContext(patch.object(channels, 'candidates', lambda found: list(found.values())))
        for name, value in (('DATA_DIR', Path(folder.name)), ('backend', self.backend), ('pictures', self.pictures),
                            ('scanner', None), ('channel_settings', self.settings), ('switching', False),
                            ('startup_error', 'DISCONNECTED')):
            self.enterContext(patch.object(state, name, value))

    def save(self, settings):
        saved_connection.save(state.DATA_DIR / 'connection.json', settings)

    def steps(self, status=None):
        return {step['id']: step for step in (status or setup_checks.status())['steps']}


class BoxTests(Case):
    def probe(self, **more):
        result = {'ok': True, 'error': None, 'message': '', 'version': '4.3', 'channels': 30, **more}
        return patch.object(phoenix, 'probe_settings', return_value=result)

    def test_a_fetch_box_is_looked_at_without_logging_in_again(self):
        setup_checks.choose({'epg': 'setup', 'pictures': 'enhanced'})
        self.save({'type': 'fetch'})
        found = setup_checks.status()
        self.assertEqual(found['path'], 'fetch')
        self.assertEqual(list(self.steps(found)), ['box', 'pictures', 'channels'])  # no guide on its TV to set up
        self.assertIn('2 channels', self.steps(found)['box']['checks'][0]['message'])

    def test_a_fetch_login_in_env_counts_too(self):
        self.assertEqual(setup_checks.status()['path'], 'fetch')

    def test_no_box_yet(self):
        self.backend.is_connected = False
        with patch.object(state, 'startup_error', problems.NO_BOX):
            found = setup_checks.status()
        self.assertEqual(found['path'], '')
        self.assertEqual(self.steps(found)['box']['state'], 'todo')
        self.assertNotIn('channels', self.steps(found))

    def test_fetch_problems(self):
        self.backend.is_connected = False
        with patch.object(state, 'startup_error', 'TIMEOUT'):
            self.assertIn('in time', self.steps()['box']['checks'][0]['message'])
        self.backend.is_connected = True
        self.backend.get_boxes.return_value = {}
        self.assertEqual(self.steps()['box']['state'], 'problem')
        with patch.object(state, 'switching', True):
            self.assertEqual(self.steps()['box']['state'], 'todo')

    def test_a_phoenix_box_is_tried_now(self):
        setup_checks.choose({'epg': 'setup', 'pictures': 'enhanced'})
        self.save(PHOENIX)
        with self.probe():
            found = setup_checks.status()
        self.assertEqual(list(self.steps(found)), ['box', 'pictures', 'guide', 'channels'])
        self.assertEqual(self.steps(found)['box']['state'], 'ok')
        with self.probe(message='This user can watch but is not allowed to record'):
            self.assertEqual(self.steps()['box']['state'], 'problem')
        with self.probe(ok=False, error='WRONG_LOGIN', message='Not that password'):
            found = setup_checks.status()
        self.assertEqual(self.steps(found)['box']['state'], 'problem')
        self.assertIn('box: problem WRONG_LOGIN', found['report'])

    def test_the_report_holds_no_address_name_or_password(self):
        self.save(PHOENIX)
        setup_checks.choose({'dispatcharr_url': 'dispatch.example.lan:9191'})
        with self.probe(), patch.object(requests, 'get', return_value=answer(body=b'{"version": "0.35.0"}')):
            report = setup_checks.status()['report']
        self.assertIn('iptv: ok 0.35.0', report)
        for secret in ('192.0.2.20', 'box-secret', 'admin', 'example', 'Anywhere'):
            self.assertNotIn(secret, report)

    def test_a_check_that_breaks_does_not_hide_the_others(self):
        setup_checks.choose({'epg': 'setup', 'pictures': 'enhanced'})
        self.pictures.has_artwork.side_effect = RuntimeError('broken')
        found = self.steps()
        self.assertEqual(found['pictures']['state'], 'problem')
        self.assertEqual(found['box']['state'], 'ok')


class PartTests(Case):
    def test_pictures(self):
        for found, expected in ((True, 'ok'), (False, 'todo'), (None, 'problem')):
            self.pictures.has_artwork.return_value = found
            self.assertEqual(setup_checks.pictures()['state'], expected)
        with patch.object(state, 'pictures', None):
            self.assertEqual(setup_checks.pictures()['state'], 'todo')
            self.assertEqual(setup_checks.guide()['state'], 'todo')

    def test_guide(self):
        self.pictures.guide.return_value = {'guide': 'Anywhere', 'can_change': True, 'readers': {'192.0.2.20': 5}}
        self.assertEqual(setup_checks.guide('192.0.2.20')['state'], 'ok')
        cases = (({'guide': 'Anywhere', 'can_change': True, 'changing': True}, True, 'todo', True),
                 ({'guide': 'Anywhere', 'can_change': True}, False, 'todo', True),
                 ({'guide': 'Anywhere', 'can_change': True}, None, 'problem', False),
                 ({'guide': '', 'can_change': True}, True, 'todo', False),
                 ({'can_change': False}, True, 'todo', False), (None, True, 'problem', False))
        for found, built, expected, building in cases:
            self.pictures.guide.return_value, self.pictures.guide_built.return_value = found, built
            with self.subTest(found=found, built=built):
                check = setup_checks.guide()
                self.assertEqual(check['state'], expected)
                self.assertEqual(check['progress'] is not None, building)

    def test_channel_scan(self):
        self.assertEqual(setup_checks.channel_scan()['state'], 'todo')
        self.settings.results = [SimpleNamespace(channel_id=str(i)) for i in (1, 9)]  # 9 is no longer on the box
        self.assertEqual(setup_checks.channel_scan()['message'], '1 of 2 channels have been tested')
        self.settings.results.append(SimpleNamespace(channel_id='2'))
        self.assertEqual(setup_checks.channel_scan()['message'], 'All 2 channels have been tested')
        status = {'total': 8, 'index': 3, 'current': {'name': 'News'}, 'waiting': 'Recording now', 'error': ''}
        scanner = Mock(running=True)
        scanner.status.return_value = status
        with patch.object(state, 'scanner', scanner):
            check = setup_checks.channel_scan()
            self.assertEqual(check['progress'], {'done': 2, 'total': 8})
            self.assertEqual(check['message'], 'Testing channel 3 of 8: News. Recording now')
            status.update(total=0, index=0, current=None, waiting='')
            self.assertEqual(setup_checks.channel_scan()['message'], 'Starting the scan')
            scanner.running = False
            status['error'] = 'no tuner'
            self.assertEqual(setup_checks.channel_scan()['state'], 'problem')

    def test_dispatcharr_and_relay(self):
        self.assertEqual(setup_checks.dispatcharr('')['state'], 'todo')
        self.assertEqual(setup_checks.relay('')['state'], 'todo')
        address = 'http://192.0.2.10:5007'
        cases = ((answer(body=b'ok\n'), 'ok'), (answer(404), 'problem'), (answer(body=b'<html>'), 'problem'))
        for reply, expected in cases:
            with patch.object(requests, 'get', return_value=reply) as get:
                self.assertEqual(setup_checks.relay(address)['state'], expected)
            self.assertFalse(get.call_args.kwargs['allow_redirects'])
        for body in (b'<html>', b'{"version": "<script>"}', b'[]'):
            with patch.object(requests, 'get', return_value=answer(body=body)):
                self.assertEqual(setup_checks.dispatcharr(address)['state'], 'problem')
        with patch.object(requests, 'get', side_effect=requests.ConnectionError):
            self.assertEqual(setup_checks.dispatcharr(address)['state'], 'problem')


class HaveTests(Case):
    def test_a_source_of_the_users_own_counts_only_its_channels(self):
        relay_url = 'http://192.0.2.10:5007'
        muxes = [{'num_chn': 1, 'iptv_url': f'{relay_url}/{n * 8}-{n * 4}-{n * 4}-{n * 4}-{n * 12}'} for n in 'ab']
        client = MagicMock()
        client.get.return_value = {'entries': muxes}
        box = {'address': '192.0.2.20'}
        with patch.object(setup_checks.tvheadend, 'Tvheadend', return_value=client), \
                patch.object(relay_setup, 'call') as call:
            call.return_value = {'ids': []}
            found = setup_checks.own_source(box, relay_url, True)
            self.assertEqual((found['detail'], 'count' in found), ('no source', False))
            call.return_value = {'ids': [muxes[0]['iptv_url'].rpartition('/')[2]]}
            self.assertEqual(setup_checks.own_source(box, relay_url, True)['count'], 1)
            # given without listings, the box is not said to be short of them
            call.return_value = {'ids': [muxes[0]['iptv_url'].rpartition('/')[2]], 'playlist': 'x', 'guide': ''}
            with patch.object(setup_checks, '_unlisted') as unlisted:
                setup_checks.own_source(box, relay_url, True, guided=True)
            unlisted.assert_not_called()
            call.return_value = {}
            self.assertEqual(setup_checks.own_source(box, relay_url, True)['detail'], 'no source')
            call.side_effect = relay_setup.Refused('Update the relay')
            self.assertEqual(setup_checks.own_source(box, relay_url, True)['state'], setup_checks.PROBLEM)

    def test_the_choices_decide_the_steps(self):
        self.save(PHOENIX)
        probe = patch.object(phoenix, 'probe_settings', return_value={'ok': True, 'message': '', 'channels': 3, 'version': '4'})
        self.pictures.has_artwork.return_value = False
        with probe:
            have = setup_checks.status()['have']
            self.assertEqual(have, {'box': 'phoenix', 'epg': 'standard', 'pictures': 'normal', 'iptv': 'none'})
            self.assertEqual(list(self.steps()), ['box', 'pictures', 'channels'])  # the simplest: nothing more to set up
            setup_checks.choose({'epg': 'setup', 'pictures': 'enhanced'})
            self.assertEqual(list(self.steps()), ['box', 'pictures', 'guide', 'channels'])
            setup_checks.choose({'pictures': 'normal', 'iptv': 'existing'})
            self.assertEqual(list(self.steps()), ['box', 'pictures', 'guide', 'iptv', 'channels'])
            setup_checks.choose({'iptv': 'build'})
            self.assertEqual(len(self.steps()['iptv']['checks']), 4)
            setup_checks.choose({'epg': 'own', 'iptv': 'none'})
            # their own guide is asked for, with or without pictures or IPTV
            self.assertEqual(list(self.steps()), ['box', 'pictures', 'guide', 'channels'])
            self.assertEqual(self.steps()['guide']['title'], 'TV Guide (Custom)')
            setup_checks.choose({'epg': 'standard', 'pictures': 'enhanced'})
            self.assertEqual(list(self.steps()), ['box', 'pictures', 'channels'])  # the box's own guide
            setup_checks.choose({'iptv': 'existing'})
            have = setup_checks.status()['have']  # the box's own guide lacks IPTV channels: the guide's choice leads
            self.assertEqual((have['epg'], have['iptv']), ('standard', 'none'))
            setup_checks.choose({'epg': 'setup'})  # what was said of IPTV comes back
            self.assertEqual(setup_checks.status()['have']['iptv'], 'existing')
            self.assertEqual(self.steps()['guide']['title'], 'TV Guide (Enhanced)')
            setup_checks.choose({'box': 'fetch'})
            found = setup_checks.status()
        self.assertEqual(list(self.steps(found)), ['box', 'pictures'])
        self.assertEqual(self.steps(found)['box']['checks'][0]['message'], 'Connect your Fetch box')
        with probe:
            setup_checks.choose({'epg': 'setup', 'iptv': 'build'})  # only Phoenix can have these: locked for Fetch
            status = setup_checks.status()
            self.assertEqual((status['have']['epg'], status['have']['iptv']), ('standard', 'none'))
            self.assertNotIn('guide', self.steps(status))
            setup_checks.choose({'box': 'phoenix'})  # and back again, as they were
            self.assertEqual(setup_checks.status()['have']['iptv'], 'build')
        for bad in ({'box': 'other'}, {'iptv': 5}):
            with self.assertRaises(ValueError):
                setup_checks.choose(bad)

    def test_a_guide_of_your_own_is_not_one_of_those_offered(self):
        self.pictures.guide.return_value = {'guide': 'Anywhere', 'guides': ['Anywhere'], 'can_change': True}
        self.assertEqual(setup_checks.guide(own=True)['message'], 'Enter the address of your own guide')
        self.pictures.guide.return_value.update(guide='guide.example.lan', readers={'192.0.2.20': 5})
        self.assertEqual(setup_checks.guide('192.0.2.20', own=True)['state'], 'ok')

    def test_listings_of_channels_already_there(self):
        for found, state_ in ((None, 'problem'), ({}, 'todo'), ({'iptv': ''}, 'todo'), ({'iptv': 'tv.example.lan'}, 'ok')):
            self.pictures.guide.return_value = found
            self.assertEqual(setup_checks.listings()['state'], state_)


class KeyFixTests(Case):
    def test_says_where_to_give_the_key(self):
        self.pictures.has_artwork.return_value = False
        self.pictures.token = ''
        self.assertEqual(setup_checks.pictures()['fix'], './setup.sh')
        self.pictures.token = 'made-up'
        self.assertIsNone(setup_checks.pictures()['fix'])


class ReadTests(Case):
    def test_says_when_the_box_last_read_the_guide(self):
        guide = self.pictures.guide.return_value
        for seconds, words in ((30, 'just now'), (600, '10 minutes ago'), (7500, '2 hours ago')):
            guide['readers'] = {'192.0.2.20': seconds}
            self.assertIn(words, setup_checks.guide('192.0.2.20')['message'])

    def test_the_guide_is_not_done_until_the_box_has_read_it(self):
        guide = self.pictures.guide.return_value
        guide['readers'] = {'192.0.2.30': 5}  # something else has
        for address, words in (('192.0.2.20', 'has not been seen to read it'), ('', 'Connect your box')):
            check = setup_checks.guide(address)
            self.assertEqual(check['state'], 'todo')
            self.assertIn(words, check['message'])
        with patch.object(setup_checks.socket, 'gethostbyname', side_effect=OSError):
            self.assertEqual(setup_checks.guide('box.example.lan')['state'], 'todo')
        del guide['readers']  # the enhancer does not say
        self.assertIn('cannot be told', setup_checks.guide('192.0.2.20')['message'])


    def test_one_who_sees_the_guide_on_the_tv_need_not_wait(self):
        self.pictures.guide.return_value['readers'] = {}
        self.assertEqual(setup_checks.guide(PHOENIX['address'])['confirm'], 'guide_seen')
        self.save(PHOENIX)
        setup_checks.choose({'guide_seen': True})
        self.assertEqual(setup_checks.guide(PHOENIX['address'])['state'], 'ok')
        self.assertEqual(setup_checks.guide('192.0.2.99')['state'], 'todo')  # another box: its TV was not seen
        setup_checks.choose({'guide_seen': False})
        self.assertEqual(setup_checks.guide(PHOENIX['address'])['state'], 'todo')


class ImportedTests(Case):
    RELAY = 'http://192.0.2.10:5008'
    ID = '00000000-0000-4000-8000-000000000001'

    def asked(self, muxes=None, error=None):
        client = Mock()
        client.get.side_effect = error
        client.get.return_value = {'entries': muxes}
        with patch.object(tvheadend, 'Tvheadend', return_value=client):
            found = setup_checks.imported({'address': '192.0.2.20', 'port': 9981}, self.RELAY)
        client.close.assert_called_once()
        return found

    def test_parts_that_answer_are_not_done_without_channels(self):
        self.save(PHOENIX)
        setup_checks.choose({'iptv': 'build', 'dispatcharr_url': 'http://192.0.2.10:9191', 'relay_url': self.RELAY})
        self.pictures.guide.return_value['iptv'] = '192.0.2.10'
        with patch.object(setup_checks, 'dispatcharr', return_value=setup_checks.result('ok', 'answers')), \
                patch.object(setup_checks, 'relay', return_value=setup_checks.result('ok', 'answers')), \
                patch.object(phoenix, 'probe_settings', return_value={'ok': False, 'message': 'x', 'error': 'X'}), \
                patch.object(tvheadend, 'Tvheadend') as made:
            made.return_value.get.return_value = {'entries': []}
            self.assertEqual(self.steps()['iptv']['state'], 'todo')
            made.return_value.get.return_value = {'entries': [{'iptv_url': f'{self.RELAY}/{self.ID}', 'num_chn': 1}]}
            self.assertEqual(self.steps()['iptv']['state'], 'todo')  # the one to try, not yet seen to work
            self.assertEqual(setup_checks.status()['iptv'], {'on_box': 1, 'listings': True, 'no_listings': False, 'confirmed': False})
            setup_checks.choose({'iptv_confirmed': True})
            self.assertEqual(self.steps()['iptv']['state'], 'ok')
            self.pictures.guide.return_value['iptv'] = ''  # channels, but no listings for them
            self.assertEqual(self.steps()['iptv']['state'], 'todo')

    def test_counts_only_channels_made_from_the_relay(self):
        mux = {'iptv_url': f'http://relay.example.lan:5008/{self.ID}', 'num_chn': 1}  # the host written another way
        others = [{**mux, 'num_chn': 0}, {'num_chn': 1}, {**mux, 'iptv_url': f'http://192.0.2.10:9191/proxy/ts/stream/{self.ID}'},
                  {**mux, 'iptv_url': f'http://192.0.2.10:8000/{self.ID}'}, {**mux, 'iptv_url': 'http://x:port/y'}]
        self.assertEqual(self.asked(others)['state'], 'todo')
        self.assertIn('Play it on the TV', self.asked([mux, *others])['message'])
        self.assertEqual(self.asked([mux, mux])['message'], '2 IPTV channels are on your box')
        self.assertEqual(setup_checks.imported({}, self.RELAY)['state'], 'todo')
        self.assertIn('admin login', self.asked(error=tvheadend.NotAllowed('no'))['message'])
        self.assertEqual(self.asked(error=tvheadend.Unreachable('no answer'))['state'], 'problem')


class LeftoverTests(Case):
    def test_channels_left_on_the_box_are_offered_for_removal(self):
        self.save(PHOENIX)
        setup_checks.choose({'relay_url': 'http://192.0.2.10:5007', 'iptv': 'none'})
        mux = {'num_chn': 1, 'iptv_url': 'http://192.0.2.10:5007/00000000-0000-4000-8000-000000000001'}
        probe = patch.object(phoenix, 'probe_settings', return_value={'ok': True, 'message': '', 'channels': 3, 'version': '4'})
        with probe, patch.object(tvheadend, 'Tvheadend') as made:
            made.return_value.get.return_value = {'entries': [mux]}
            found = {step['id']: step for step in setup_checks.status()['steps']}
            self.assertEqual(found['iptv']['title'], 'IPTV channels still on your box')
            self.assertIn('Remove them below', found['iptv']['checks'][0]['message'])
            made.return_value.get.return_value = {'entries': []}
            self.assertNotIn('iptv', [step['id'] for step in setup_checks.status()['steps']])


class RestoreTests(Case):
    def test_offers_the_boxs_own_guide_back_once_standard_is_chosen(self):
        self.save(PHOENIX)
        guide = self.pictures.guide.return_value
        guide['readers'] = {}  # it never had the enhanced one
        self.assertEqual(setup_checks.restore(PHOENIX['address'])['detail'], 'idle')
        guide['readers'] = {PHOENIX['address']: 60}
        check = setup_checks.restore(PHOENIX['address'])
        self.assertEqual((check['state'], check['confirm']), ('todo', 'guide_restored'))
        self.assertIn('Guide restored', check['command'])
        setup_checks.choose({'guide_restored': True})
        self.assertEqual(setup_checks.restore(PHOENIX['address'])['detail'], 'idle')
        setup_checks.choose({'epg': 'setup'})  # wanted again
        self.assertEqual(setup_checks.restore(PHOENIX['address'])['detail'], 'restore')
        self.assertEqual(setup_checks.restore_command("a'; rm"), '')


class AddingTests(Case):
    def test_says_how_far_the_adding_has_got(self):
        job = {'running': True, 'done': 9, 'total': 107}
        with patch.object(relay_setup, 'call', return_value=job):
            check = setup_checks.adding()
        self.assertEqual(check['progress'], {'done': 9, 'total': 107})
        self.assertIn('come back', check['message'])
        for answer in ({**job, 'running': False}, {**job, 'total': 1}, {}):
            with patch.object(relay_setup, 'call', return_value=answer):
                self.assertEqual(setup_checks.adding()['detail'], 'idle')
        with patch.object(relay_setup, 'call', side_effect=relay_setup.Refused('no')):
            self.assertEqual(setup_checks.adding()['detail'], 'idle')


class GuideStepTests(Case):
    def test_says_when_the_guide_is_built_and_only_left_to_show(self):
        self.save(PHOENIX)
        self.pictures.guide_built.return_value = False
        self.assertNotIn('built', setup_checks.guide(PHOENIX['address']))
        self.pictures.guide_built.return_value = True
        found = setup_checks.guide(PHOENIX['address'])
        self.assertEqual((found['built'], found['state'] == 'ok'), (True, False))


class DefaultsTests(Case):
    def test_the_forms_start_from_the_ports_that_setup_chose(self):
        given = {'BIND_ADDRESS': '192.0.2.10', 'DISPATCHARR_PORT': '9192', 'RELAY_PORT': '5008'}
        with patch.dict('os.environ', given):
            self.assertEqual(setup_checks.status()['defaults'],
                             {'host': '192.0.2.10', 'dispatcharr_port': 9192, 'relay_port': 5008})
        with patch.dict('os.environ', {'RELAY_PORT': 'x'}, clear=True):
            self.assertEqual(setup_checks.defaults(), {'host': '', 'dispatcharr_port': 9191, 'relay_port': 5007})


class ChoiceTests(Case):
    def test_only_the_server_of_an_address_is_kept(self):
        self.assertEqual(setup_checks.origin(' 192.168.1.10:9191/dashboard?key=1 '), 'http://192.168.1.10:9191')
        self.assertEqual(setup_checks.origin('https://tv.example.lan/'), 'https://tv.example.lan')
        self.assertEqual(setup_checks.origin(''), '')
        for bad in ('ftp://192.0.2.1', 'http://user:secret@192.0.2.1', 'http://192.0.2.1:port', 'http://a b', 'http://'):
            with self.subTest(bad), self.assertRaises(ValueError):
                setup_checks.origin(bad)

    def test_choices_are_kept_beside_each_other(self):
        setup_checks.choose({'skipped': ['iptv', 'box', 'nonsense']})
        setup_checks.choose({'relay_url': '192.0.2.10:5007'})
        self.assertEqual(setup_checks.choices(), {'skipped': ['iptv'], 'box': '', 'epg': '', 'pictures': '', 'iptv': '',
                                                  'dispatcharr_url': '',
                                                  'relay_url': 'http://192.0.2.10:5007', 'iptv_confirmed': False, 'guide_seen': '',
                                                  'guide_restored': '', 'iptv_no_listings': False,
                                                  'iptv_verified': 0, 'listings_for': '', 'profile': '', 'name_ending': '', 'iptv_unlisted': 0})
        for bad in ({'skipped': 'iptv'}, {'relay_url': 'ftp://x'}):
            with self.assertRaises(ValueError):
                setup_checks.choose(bad)

    def test_a_skipped_step_says_so_until_it_works(self):
        setup_checks.choose({'epg': 'setup', 'pictures': 'enhanced'})
        setup_checks.choose({'skipped': ['pictures']})
        self.assertEqual(self.steps()['pictures']['state'], 'ok')
        self.pictures.has_artwork.return_value = False
        self.assertEqual(self.steps()['pictures']['state'], 'skipped')


class RouteTests(Case):
    def setUp(self):
        super().setUp()
        self.http = app.app.test_client()
        with self.http.session_transaction() as session:
            session['user'] = True

    def test_status_needs_a_login_and_is_not_shared(self):
        self.assertEqual(app.app.test_client().get('/setup/status').status_code, 401)
        reply = self.http.get('/setup/status')
        self.assertEqual(reply.status_code, 200)
        self.assertEqual(reply.headers['Cache-Control'], 'no-store')
        self.assertNotIn('Access-Control-Allow-Origin', reply.headers)

    def test_choices(self):
        reply = self.http.post('/setup/choices', json={'skipped': ['guide']})
        self.assertEqual(reply.get_json()['skipped'], ['guide'])
        self.assertEqual(self.http.post('/setup/choices', data='skipped').status_code, 400)
        reply = self.http.post('/setup/choices', json={'relay_url': 'ftp://x'})
        self.assertEqual((reply.status_code, 'address' in reply.get_json()['error']), (400, True))


class TurnedOffTests(Case):
    def test_turning_iptv_off_leaves_the_guide_as_it_was(self):
        setup_checks.choose({'relay_url': 'http://192.0.2.10:5007'})  # IPTV set up, nothing said of the guide
        setup_checks.choose({'iptv': 'none'})
        self.assertEqual(setup_checks.choices()['epg'], 'setup')
        setup_checks.choose({'epg': 'standard'})
        setup_checks.choose({'iptv': 'none'})
        self.assertEqual(setup_checks.choices()['epg'], 'standard')  # one chosen is left alone


class NoListingsTests(Case):
    def test_video_without_listings_is_said_as_it_is(self):
        self.pictures.guide.return_value['iptv'] = ''
        self.assertEqual(setup_checks.listings()['state'], 'todo')  # a failed or missing download is not a choice
        setup_checks.choose({'iptv_no_listings': True})
        found = setup_checks.listings()
        self.assertEqual((found['state'], found['detail'] in setup_checks.NOT_LISTED), ('ok', True))
        self.assertIn('Video only', found['message'])
        self.assertTrue(found['note'])  # shown on the closed card too

    def test_a_source_of_the_users_own_given_without_listings(self):
        self.pictures.guide.return_value['iptv'] = ''
        with patch.object(relay_setup, 'call', return_value={'playlist': 'tv.example.lan', 'guide': ''}) as call:
            self.assertEqual(setup_checks.listings('existing')['detail'], 'listings omitted')
            call.return_value['guide'] = 'tv.example.lan'
            self.assertEqual(setup_checks.listings('existing')['state'], 'todo')
            call.side_effect = relay_setup.Refused('does not answer')
            self.assertEqual(setup_checks.listings('existing')['state'], 'todo')


class StaleListingsTests(Case):
    DISPATCHARR = 'http://192.0.2.10:9191'

    def state_of(self, mode='build'):
        self.pictures.guide.return_value['iptv'] = 'tv.example.lan'
        with patch.object(relay_setup, 'call', return_value={'playlist': 'x', 'guide': 'x'}):
            return setup_checks.listings(mode)['state']

    def test_another_sources_listings_are_not_this_ones(self):
        setup_checks.choose({'iptv': 'build', 'dispatcharr_url': self.DISPATCHARR})
        for kept, mode, expected in (('', 'build', 'ok'), ('manual', 'build', 'ok'), ('own', 'existing', 'ok'), ('failed', 'existing', 'todo'),
                                     ('own', 'build', 'todo'), (self.DISPATCHARR + '/output/epg', 'build', 'ok'),
                                     (self.DISPATCHARR + '/output/epg', 'existing', 'todo'),
                                     ('http://192.0.2.11:9191/output/epg', 'build', 'todo')):
            setup_checks.choose({'listings_for': kept})
            with self.subTest(kept=kept, mode=mode):
                self.assertEqual(self.state_of(mode), expected)

    def test_a_channel_profile_has_listings_of_its_own(self):
        setup_checks.choose({'dispatcharr_url': self.DISPATCHARR, 'profile': 'My TV',
                             'listings_for': self.DISPATCHARR + '/output/epg'})
        self.assertEqual(self.state_of(), 'todo')
        added = self.DISPATCHARR + '/output/epg/My%20TV?tvg_id_source=tvg_id'
        setup_checks.choose({'listings_for': setup_checks.listings_source(added, setup_checks.choices())})
        self.assertEqual(self.state_of(), 'ok')
        self.assertEqual(setup_checks.listings_source('http://tv.example.lan/a.xml', setup_checks.choices()), 'manual')

    def test_what_was_seen_to_work_is_of_the_source_as_it_was(self):
        setup_checks.choose({'iptv': 'build', 'dispatcharr_url': self.DISPATCHARR})
        seen = {'iptv_confirmed': True, 'iptv_no_listings': True, 'iptv_verified': 3}
        setup_checks.choose(seen)
        setup_checks.choose({'iptv': 'build', 'dispatcharr_url': self.DISPATCHARR})  # the same again
        self.assertTrue(setup_checks.choices()['iptv_confirmed'])
        for change in ({'dispatcharr_url': 'http://192.0.2.11:9191'}, {'iptv': 'existing'}, {'profile': 'News'}):
            setup_checks.choose(seen)
            setup_checks.choose(change)
            with self.subTest(change):
                kept = setup_checks.choices()
                self.assertEqual((kept['iptv_confirmed'], kept['iptv_no_listings'], kept['iptv_verified']), (False, False, 0))
        with self.assertRaises(ValueError):
            setup_checks.choose({'profile': 'x' * 201})


class LinkedTests(Case):
    RELAY = 'http://192.0.2.10:5008'

    def asked(self, linked, guided=True):
        muxes = [{'uuid': f'm{n}', 'num_chn': 1, 'iptv_url': f'{self.RELAY}/00000000-0000-4000-8000-00000000000{n}'} for n in range(3)]
        grids = {'mpegts/mux/grid': muxes,
                 'mpegts/service/grid': [{'uuid': f's{n}', 'multiplex_uuid': f'm{n}'} for n in range(3)],
                 'channel/grid': [{'services': [f's{n}'], 'epggrab': ['x'] if n < linked else []} for n in range(3)]}
        client = Mock()
        client.get.side_effect = lambda name, **_: {'entries': grids[name]}
        with patch.object(tvheadend, 'Tvheadend', return_value=client):
            return setup_checks.imported({'address': '192.0.2.20'}, self.RELAY, guided=guided)

    def test_says_what_the_box_has_yet_to_link(self):
        found = self.asked(0)
        self.assertEqual(found['state'], 'todo')
        self.assertIn('every 12 hours', found['message'])
        found = self.asked(2)
        self.assertEqual(found['state'], 'ok')
        self.assertIn('1 have no guide', found['message'])
        self.assertTrue(found['note'])  # shown on the IPTV page too, beside steps that all look finished
        for found in (self.asked(3), self.asked(0, guided=False)):
            self.assertEqual((found['state'], found['message']), ('ok', '3 IPTV channels are on your box'))


class VerifyTests(Case):
    RELAY = 'http://192.0.2.10:5008'

    def setUp(self):
        super().setUp()
        self.save(PHOENIX)
        setup_checks.choose({'iptv': 'build', 'relay_url': self.RELAY})

    def box(self, entries=None, error=None):
        client = Mock()
        client.get.side_effect = error
        client.get.return_value = {'entries': entries or []}
        return patch.object(tvheadend, 'Tvheadend', return_value=client)

    def test_one_look_with_an_admin_login_which_is_not_kept(self):
        with self.box([{'num_chn': 1, 'iptv_url': f'{self.RELAY}/00000000-0000-4000-8000-000000000001'}]) as made:
            setup_checks.verify('root', 'made-up-admin')
        self.assertEqual(made.call_args.args[2:4], ('root', 'made-up-admin'))
        self.assertEqual(setup_checks.choices()['iptv_verified'], 1)
        self.assertNotIn('made-up-admin', setup_checks.choices_file().read_text())
        self.assertEqual(saved_connection.load(state.DATA_DIR / 'connection.json')['password'], 'box-secret')
        with self.box(error=tvheadend.NotAllowed('no')):
            found = setup_checks.imported(PHOENIX, self.RELAY, True, verified=1)
        self.assertEqual((found['state'], found['count'], found['confirm']), ('ok', 1, 'verify'))
        self.assertIn('1 IPTV channel was', found['message'])
        with self.box(error=tvheadend.NotAllowed('no')):  # the one to try is not done until it is seen to work
            self.assertEqual(setup_checks.imported(PHOENIX, self.RELAY, verified=1)['state'], 'todo')

    def test_an_admin_look_keeps_what_the_box_has_yet_to_link(self):
        uuid = '00000000-0000-4000-8000-00000000000'
        grids = {'mpegts/mux/grid': [{'uuid': f'm{n}', 'num_chn': 1, 'iptv_url': f'{self.RELAY}/{uuid}{n}'} for n in range(2)],
                 'mpegts/service/grid': [{'uuid': f's{n}', 'multiplex_uuid': f'm{n}'} for n in range(2)],
                 'channel/grid': [{'services': [f's{n}'], 'epggrab': []} for n in range(2)]}
        client = Mock()
        client.get.side_effect = lambda name, **_: {'entries': grids[name]}
        with patch.object(tvheadend, 'Tvheadend', return_value=client):
            setup_checks.verify('root', 'made-up-admin')
        with self.box(error=tvheadend.NotAllowed('no')):
            found = setup_checks.imported(PHOENIX, self.RELAY, True, verified=2, guided=True)
            self.assertEqual((found['state'], found['confirm']), ('todo', 'verify'))
            self.assertIn('no guide for any of them', found['message'])
            found = setup_checks.imported(PHOENIX, self.RELAY, True, verified=2)  # video only, as chosen
        self.assertEqual(found['state'], 'ok')

    def test_a_login_that_cannot_look_either(self):
        for error, words in ((tvheadend.NotAllowed('no'), 'admin'), (tvheadend.Unreachable('no answer'), 'could not')):
            with self.box(error=error), self.assertRaisesRegex(ValueError, words):
                setup_checks.verify('viewer', 'x')
        with self.box(error=tvheadend.NotAllowed('no')):
            found = setup_checks.imported(PHOENIX, self.RELAY)
        self.assertIn('does not mean adding them failed', found['message'])

    def test_nothing_there_is_said_not_kept(self):
        with self.box(), self.assertRaisesRegex(ValueError, 'No IPTV channels'):
            setup_checks.verify('root', 'x')

    def test_the_route(self):
        http = app.app.test_client()
        with http.session_transaction() as session:
            session['user'] = True
        with patch.object(setup_checks, 'verify') as verify, patch.object(setup_checks, 'status', return_value={'a': 1}):
            self.assertEqual(http.post('/setup/iptv/verify', json={'user': 'root'}).status_code, 400)
            self.assertEqual(http.post('/setup/iptv/verify', json={'user': 'root', 'password': 'p'}).get_json(), {'a': 1})
            verify.side_effect = ValueError('That login cannot')
            self.assertEqual(http.post('/setup/iptv/verify', json={'user': 'r', 'password': 'p'}).status_code, 422)


class ProbeSettingsTests(unittest.TestCase):
    def test_the_client_is_closed_afterwards(self):
        with patch.object(phoenix.tvheadend, 'Tvheadend') as client, \
                patch.object(phoenix, 'probe', return_value={'ok': True}):
            self.assertEqual(phoenix.probe_settings(PHOENIX), {'ok': True})
        client.return_value.close.assert_called_once()


class GuideBuiltTests(unittest.TestCase):
    def test_says_whether_the_guide_can_be_read(self):
        for status, expected in ((200, True), (503, False), (404, None)):
            get = Mock(return_value=answer(status))
            enhancer = enhancer_artwork.EnhancerArtwork('http://192.0.2.10:8080', get=get)
            self.assertIs(enhancer.guide_built(), expected)
        enhancer = enhancer_artwork.EnhancerArtwork('http://192.0.2.10:8080', get=Mock(side_effect=OSError))
        self.assertIsNone(enhancer.guide_built())


if __name__ == '__main__':
    unittest.main()
