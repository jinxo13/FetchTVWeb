"""The Setup page's calls to the relay"""
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'server'))

import app
import state
from services import relay_setup, setup_checks

RELAY = 'http://192.168.1.10:5007'
BOX = {'type': 'phoenix', 'address': '192.168.1.20', 'port': 9981, 'username': 'admin', 'password': 'made-up'}


def answer(status, found=None):
    return Mock(status_code=status, json=Mock(return_value=found))


class Case(unittest.TestCase):
    def setUp(self):
        self.choices = {'relay_url': RELAY}
        for patcher in (patch.dict('os.environ', {'SETUP_TOKEN': 'made-up-token', 'BIND_ADDRESS': '192.168.1.10'}),
                        patch.object(setup_checks, 'choices', lambda: self.choices),
                        patch.object(relay_setup.saved_connection, 'load', return_value=BOX)):
            patcher.start()
            self.addCleanup(patcher.stop)


class CallTests(Case):
    def test_calls_the_relay_with_the_token(self):
        with patch.object(relay_setup.requests, 'request', return_value=answer(200, {'a': 1})) as request:
            self.assertEqual(relay_setup.call('/setup/settings'), {'a': 1})
            relay_setup.call('/setup/jobs', {'b': 2})
        self.assertEqual(request.call_args.args, ('POST', RELAY + '/setup/jobs'))
        self.assertEqual(request.call_args.kwargs['headers'], {'Authorization': 'Bearer made-up-token'})
        self.assertFalse(request.call_args.kwargs['allow_redirects'])

    def test_says_why_not(self):
        for given, words, status in ((answer(404), 'update it', 409), (answer(401), 'another SETUP_TOKEN', 409),
                                     (answer(403, {'error': 'Tvheadend refused'}), 'refused', 422),
                                     (answer(200, 5), 'does not answer', 502),
                                     (requests.ConnectionError(), 'does not answer', 502)):
            with patch.object(relay_setup.requests, 'request', side_effect=[given]), \
                    self.assertRaisesRegex(relay_setup.Refused, words) as caught:
                relay_setup.call('/setup/settings')
            self.assertEqual(caught.exception.status, status)

    def test_needs_a_token_an_address_and_one_at_home(self):
        with patch.dict('os.environ', {'SETUP_TOKEN': ''}), self.assertRaisesRegex(relay_setup.Refused, 'setup.sh'):
            relay_setup.call('/setup/settings')
        for relay, words in (('', 'addresses first'), ('http://8.8.8.8:1', 'home network'), ('http://[', 'Invalid|home')):
            self.choices = {'relay_url': relay}
            with self.subTest(relay), self.assertRaisesRegex((relay_setup.Refused, ValueError), words):
                relay_setup.call('/setup/settings')

    def test_the_box_login_saved_or_given_once(self):
        self.assertEqual(relay_setup.box({}), {'tvheadend': 'http://192.168.1.20:9981', 'user': 'admin',
                                               'password': 'made-up'})
        self.assertEqual(relay_setup.box({'user': 'root', 'password': 'x'})['user'], 'root')
        self.choices = {'relay_url': 'http://192.168.1.66:5007'}  # another computer
        with self.assertRaisesRegex(relay_setup.Refused, 'admin login'):
            relay_setup.box({})
        self.assertEqual(relay_setup.box({'user': 'root', 'password': 'x'})['password'], 'x')
        with patch.object(relay_setup.saved_connection, 'load', return_value={**BOX, 'address': '8.8.8.8'}), \
                self.assertRaisesRegex(relay_setup.Refused, 'home network'):
            relay_setup.box({'user': 'root', 'password': 'x'})
        with patch.object(relay_setup.saved_connection, 'load', return_value={}), \
                self.assertRaisesRegex(relay_setup.Refused, 'Phoenix box first'):
            relay_setup.box({})


class RouteTests(Case):
    def setUp(self):
        super().setUp()
        self.http = app.app.test_client()
        with self.http.session_transaction() as session:
            session['user'] = True

    def test_another_channel_to_try_has_yet_to_be_seen_to_work(self):
        with patch.object(relay_setup, 'call', return_value={}), patch.object(setup_checks, 'choose') as choose:
            self.http.post('/setup/iptv/jobs', json={'uuids': ['a', 'b']})
            choose.assert_not_called()
            self.http.post('/setup/iptv/jobs', json={'uuids': ['a']})
        choose.assert_called_once_with({'iptv_confirmed': False})

    def test_gives_the_relay_a_source_of_the_users_own_and_adds_its_listings(self):
        pictures = MagicMock()
        pictures.choose_guide.return_value = {'iptv': 'tv.example.lan'}
        with patch.object(relay_setup, 'call', return_value={'channels': 3}) as call, \
                patch.object(setup_checks, 'choose') as choose, patch.object(state, 'pictures', pictures):
            given = {'relay_url': RELAY, 'playlist': 'http://tv.example.lan/', 'user': 'a b', 'password': 'p&q', 'streams': 2}
            self.assertEqual(self.http.post('/setup/iptv/playlist', json=given).get_json(), {'channels': 3})
            sent = call.call_args.args[1]
            self.assertEqual(sent['playlist'], 'http://tv.example.lan/get.php?username=a+b&password=p%26q&type=m3u_plus&output=ts')
            self.assertEqual((sent['guide'], sent['streams']),
                             ('http://tv.example.lan/xmltv.php?username=a+b&password=p%26q', 2))
            choose.assert_any_call({'iptv_confirmed': False, 'iptv_no_listings': False, 'iptv_verified': 0})
            choose.assert_called_with({'listings_for': 'own'})  # whose listings the guide has now
            pictures.choose_guide.assert_called_with({'action': 'iptv', 'url': sent['guide']})
            pictures.choose_guide.return_value = {'error': 'Not a guide'}
            answer = self.http.post('/setup/iptv/playlist', json={'relay_url': RELAY, 'playlist': 'http://tv.example.lan/a.m3u'})
            self.assertEqual(answer.get_json()['listings_error'], 'Not a guide')
            choose.assert_called_with({'listings_for': 'failed'})  # what the guide has is another source's
            pictures.choose_guide.assert_called_with({'action': 'iptv-none'})
        for given in ({'relay_url': 'nonsense'}, {}):
            self.assertEqual(self.http.post('/setup/iptv/playlist', json=given).status_code, 400)

    def test_removes_the_channels_only_when_agreed(self):
        pictures = MagicMock()
        with patch.object(relay_setup, 'call', return_value={'channels': 2, 'kept': 0}) as call, \
                patch.object(setup_checks, 'choose') as choose, patch.object(state, 'pictures', pictures):
            self.http.post('/setup/iptv/remove', json={})  # nothing said: only the count
            self.assertIs(call.call_args.args[1]['preview'], True)
            choose.assert_not_called()
            self.http.post('/setup/iptv/remove', json={'preview': False})
            self.assertIs(call.call_args.args[1]['preview'], False)
        pictures.choose_guide.assert_called_once_with({'action': 'iptv-none'})

    def test_passes_the_requests_on(self):
        with patch.object(relay_setup, 'call', return_value={'done': 1}) as call:
            self.assertEqual(self.http.get('/setup/iptv').get_json(), {'settings': {'done': 1}, 'job': {'done': 1}})
            self.http.post('/setup/iptv/channels', json={'add_to_name': 'none', 'other': 1})
            self.assertEqual(call.call_args.args[1]['add_to_name'], 'none')
            self.assertNotIn('other', call.call_args.args[1])
            self.http.post('/setup/iptv/jobs', json={'uuids': ['a', 'b']})
            self.assertEqual(call.call_args.args[1]['uuids'], ['a', 'b'])
            self.http.post('/setup/iptv/stop', json={})
            self.assertEqual(call.call_args.args, ('/setup/jobs/stop', {}))
        for path in ('/setup/iptv/channels', '/setup/iptv/jobs', '/setup/iptv/settings'):
            self.assertEqual(self.http.post(path, data='x').status_code, 400)

    def test_saves_the_addresses_and_tries_them(self):
        good = {'dispatcharr_url': '192.168.1.10:9191/output', 'relay_url': RELAY}
        with patch.object(relay_setup, 'call', return_value={'channels': 2}) as call, \
                patch.object(setup_checks, 'choose') as choose:
            self.assertEqual(self.http.post('/setup/iptv/settings', json=good).get_json(), {'channels': 2})
            for bad in ({'dispatcharr_url': 'a b', 'relay_url': RELAY}, {'relay_url': RELAY}):
                self.assertEqual(self.http.post('/setup/iptv/settings', json=bad).status_code, 400)
        choose.assert_called_once_with({'dispatcharr_url': 'http://192.168.1.10:9191', 'relay_url': RELAY})
        call.assert_called_once_with('/setup/settings', {'source': 'http://192.168.1.10:9191', 'relay': RELAY}, RELAY)


if __name__ == '__main__':
    unittest.main()
