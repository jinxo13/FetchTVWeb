"""Setting Dispatcharr up from the Setup page, against a stand-in that answers as 0.35 does"""
import logging
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'server'))

import app
import state
from services import dispatcharr, setup_checks

ADDRESS = 'http://192.168.1.10:9191'
PLAYLIST = 'http://list.example.lan/list.m3u'
GUIDE = 'http://list.example.lan/guide.xml'


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class FakeDispatcharr:
    """Stands in for the session: Dispatcharr's API as far as it is used"""

    def __init__(self):
        self.login, self.key, self.calls = None, '', []
        self.accounts = [{'id': 1, 'name': 'custom', 'server_url': None}]
        self.guides, self.channels = [], []
        self.status = ['pending_setup', 'success']

    def request(self, method, url, json=None, headers=None, **_):
        parts = urlsplit(url)
        path, query = parts.path, parse_qs(parts.query)
        self.calls.append((method, path, headers))
        status, found = self.answer(method, path, json, query)
        return Mock(status_code=status, json=Mock(return_value=found))

    def answer(self, method, path, body, query):
        if path == '/api/accounts/initialize-superuser/':
            if method == 'GET':
                return 200, {'superuser_exists': self.login is not None}
            self.login = body
            return 200, {}
        if path == '/api/accounts/token/':
            return (200, {'access': 't'}) if body == self.login else (401, {})
        if path == '/api/accounts/api-keys/':
            return 200, {'key': self.key}
        if path == '/api/accounts/api-keys/generate/':
            self.key = 'made-up-api-key'
            return 201, {'key': self.key}
        if path in ('/api/m3u/accounts/', '/api/epg/sources/'):
            entries = self.accounts if 'm3u' in path else self.guides
            if method == 'POST':
                entries.append({**body, 'id': len(entries) + 1})
                return 201, entries[-1]
            return 200, entries
        if method == 'PATCH':
            self.accounts[int(path.rstrip('/').rsplit('/', 1)[1]) - 1].update(body)
            return 200, {}
        if path.startswith('/api/m3u/accounts/'):
            return 200, {'status': self.status.pop(0) if self.status else 'success'}
        if path.startswith('/api/epg/sources/'):
            return 200, {'status': 'success', 'epg_data_count': 2}
        if path.startswith(('/api/m3u/refresh/', '/api/epg/import/')):
            return 202, {}
        if path == '/api/channels/streams/':
            page = int(query['page'][0])
            return 200, {'results': [{'id': page}], 'next': 'more' if page < 3 else None}
        if path == '/api/channels/channels/':
            return 200, self.channels
        if path == '/api/channels/channels/from-stream/bulk/':
            self.channels += [{'streams': [number]} for number in body['stream_ids']]
            return 202, {}
        return 500, None


class Case(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(state, 'DATA_DIR', Path(folder)))
        self.fake = FakeDispatcharr()

    def client(self, key=''):
        return dispatcharr.Client(ADDRESS, key, self.fake)


class ClientTests(Case):
    def test_makes_the_first_login_and_keeps_the_key_only(self):
        self.client().log_in('admin', 'made-up-passphrase')
        self.assertEqual(dispatcharr.saved_key(ADDRESS), 'made-up-api-key')
        self.assertNotIn('passphrase', dispatcharr.key_file().read_text())
        self.assertEqual(dispatcharr.key_file().stat().st_mode & 0o777, 0o600)
        self.assertEqual(dispatcharr.saved_key('http://192.168.1.11:9191'), '')

    def test_uses_the_key_it_has_already(self):
        self.fake.login, self.fake.key = {'username': 'admin', 'password': 'x'}, 'kept'
        self.client().log_in('admin', 'x')
        self.assertEqual(dispatcharr.saved_key(ADDRESS), 'kept')
        with self.assertRaisesRegex(dispatcharr.Problem, 'refused'):
            self.client().log_in('admin', 'wrong')

    def test_adds_a_source_once_and_channels_once(self):
        source = {'playlist': PLAYLIST, 'guide': GUIDE}
        for _ in range(2):
            found = self.client('k').add_source(source, sleep=lambda _: None)
            self.assertEqual(found, {'account': 2, 'guide': 1, 'streams': 3, 'listings': 2})
        self.assertEqual([a['name'] for a in self.fake.accounts], ['custom', 'FetchTVWeb'])
        self.assertEqual(len(self.fake.guides), 1)
        self.assertEqual(self.client('k').make_channels(2, 1, sleep=lambda _: None), 3)
        self.assertEqual(self.client('k').make_channels(2, sleep=lambda _: None), 0)
        self.assertEqual([path for _, path, _ in self.fake.calls].count('/api/epg/import/'), 2)  # read again, then for the channels

    def test_an_xtream_login_and_another_name(self):
        self.fake.accounts.append({'id': 2, 'name': 'FetchTVWeb', 'server_url': 'x'})
        self.client('k').add_source({'playlist': PLAYLIST, 'guide': '', 'user': 'u', 'password': 'p'}, sleep=lambda _: None)
        made = self.fake.accounts[-1]
        self.assertEqual((made['name'], made['account_type'], made['username']), ('FetchTVWeb 2', 'XC', 'u'))

    def test_a_source_that_failed_can_be_tried_again(self):
        source = {'playlist': PLAYLIST, 'guide': GUIDE, 'user': 'u', 'password': 'wrong'}
        self.client('k').add_source(source, sleep=lambda _: None)
        self.fake.status = ['error', 'error', 'success']  # still the old answer until it has started
        self.fake.calls.clear()
        self.client('k').add_source({**source, 'password': 'right'}, sleep=lambda _: None)
        self.assertEqual(self.fake.accounts[-1]['password'], 'right')
        self.assertEqual(len(self.fake.accounts), 2)
        paths = [path for _, path, _ in self.fake.calls]
        self.assertIn('/api/m3u/refresh/2/', paths)
        self.assertIn('/api/epg/import/', paths)
        self.fake.status = ['error'] * (dispatcharr.STALE + 1)
        with self.assertRaisesRegex(dispatcharr.Problem, 'could not read it'):
            self.client('k').add_source(source, sleep=lambda _: None)

    def test_someone_elses_entry_keeps_its_login(self):
        self.fake.accounts.append({'id': 2, 'name': 'mine', 'server_url': PLAYLIST, 'password': 'theirs'})
        self.client('k').add_source({'playlist': PLAYLIST, 'guide': '', 'user': 'u', 'password': 'p'}, sleep=lambda _: None)
        self.assertEqual(self.fake.accounts[-1]['password'], 'theirs')

    def test_says_when_a_list_cannot_be_read(self):
        self.fake.status = ['error']
        with self.assertRaisesRegex(dispatcharr.Problem, 'could not read it'):
            self.client('k').wait('/api/m3u/accounts/1/', ('success',))
        self.fake.status = ['fetching'] * dispatcharr.POLLS
        with self.assertRaisesRegex(dispatcharr.Problem, 'still reading'):
            self.client('k').wait('/api/m3u/accounts/1/', ('success',), sleep=lambda _: None)

    def test_what_dispatcharr_says_is_shown_without_passwords(self):
        said = ('Failed for url: http://u:secret1@tv.example.lan/player_api.php?username=u&password=secret2 '
                'Server message: <!DOCTYPE HTML>')
        self.assertEqual(dispatcharr._said(said), 'Failed for url: http://tv.example.lan/player_api.php')
        self.assertEqual(dispatcharr._said(None), 'no reason given')

    def test_says_what_went_wrong(self):
        with self.assertRaisesRegex(dispatcharr.Problem, 'HTTP 500'):
            self.client('k').call('GET', '/nothing')
        self.fake.request = Mock(side_effect=requests.ConnectionError)
        with self.assertRaisesRegex(dispatcharr.Problem, 'does not answer'):
            self.client('k').has_login()
        self.fake.request = Mock(return_value=Mock(status_code=200, json=Mock(side_effect=ValueError)))
        with self.assertRaises(dispatcharr.Problem):
            self.client('k').has_login()
        with self.assertRaisesRegex(dispatcharr.Problem, 'home network'):
            dispatcharr.Client('http://8.8.8.8:9191')


class SourceTests(unittest.TestCase):
    def test_a_listed_source_needs_a_city_and_agreement(self):
        entry = dispatcharr.sources()[0]
        found = dispatcharr.source_of({'agree': True, 'source': entry['id'], 'area': 'Sydney'})
        self.assertIn('/Sydney/', found['playlist'])
        for given, words in (({'source': entry['id'], 'area': 'Sydney'}, 'Tick'),
                             ({'agree': True, 'source': entry['id'], 'area': 'Nowhere'}, 'city'),
                             ({'agree': True, 'source': 'none'}, 'city'),
                             ({'agree': True, 'playlist': 'file:///x'}, 'http'),
                             ({'agree': True}, 'http'),
                             ({'agree': True, 'playlist': PLAYLIST, 'guide': 'x'}, 'http')):
            with self.subTest(given), self.assertRaisesRegex(dispatcharr.Problem, words):
                dispatcharr.source_of(given)
        self.assertEqual(dispatcharr.source_of({'agree': True, 'playlist': PLAYLIST})['guide'], '')


class JobTests(unittest.TestCase):
    def finish(self, job):
        job.thread.join(5)
        return job.status()

    def test_one_at_a_time_with_what_it_gave(self):
        job = dispatcharr.Job()
        job.start('Working', lambda: {'made': 2})
        self.assertEqual(self.finish(job)['made'], 2)
        job.state['running'] = True
        with self.assertRaisesRegex(dispatcharr.Problem, 'busy'):
            job.start('More', dict)

    def test_keeps_why_it_failed(self):
        for error, words in ((dispatcharr.Problem('said why'), 'said why'), (RuntimeError('broken'), 'see the log')):
            job = dispatcharr.Job()
            job.start('Working', Mock(side_effect=error))
            found = self.finish(job)
            self.assertFalse(found['running'])
            self.assertIn(words, found['error'])


class RouteTests(Case):
    def setUp(self):
        super().setUp()
        self.choices = {'dispatcharr_url': ''}
        self.enterContext(patch.object(setup_checks, 'choices', lambda: self.choices))
        self.enterContext(patch.object(setup_checks, 'choose', self.choices.update))
        self.enterContext(patch.object(dispatcharr.requests, 'Session', lambda: self.fake))
        self.enterContext(patch.object(dispatcharr, 'job', dispatcharr.Job()))
        self.enterContext(patch.object(dispatcharr, 'POLL_SEC', 0))
        self.fake.trust_env = False
        self.http = app.app.test_client()
        with self.http.session_transaction() as session:
            session['user'] = True

    def post(self, path, **given):
        reply = self.http.post('/setup/dispatcharr/' + path, json=given)
        return reply.status_code, reply.get_json()

    def get(self):
        return self.http.get('/setup/dispatcharr').get_json()

    def test_logs_in_adds_a_source_and_makes_channels(self):
        self.assertEqual((self.get()['connected'], self.get()['has_login']), (False, None))
        self.assertIn('address first', self.post('source', agree=True, playlist=PLAYLIST)[1]['error'])
        for given, words in (({'user': 'admin', 'password': 'x'}, 'Give the address'),
                             ({'address': ADDRESS, 'user': 'admin', 'password': 'short'}, '8 characters'),
                             ({'address': 'http://[', 'user': 'a', 'password': 'b'}, 'Give the address')):
            self.assertIn(words, self.post('login', **given)[1]['error'])
        self.assertEqual(self.post('login', address=ADDRESS, user='admin', password='made-up-passphrase')[0], 200)
        self.assertTrue(self.get()['connected'])
        self.assertIn('source first', self.post('channels')[1]['error'])
        self.assertEqual(self.post('source', agree=True, playlist=PLAYLIST, guide=GUIDE)[0], 200)
        dispatcharr.job.thread.join(5)
        self.assertEqual(self.get()['job']['found']['streams'], 3)
        self.assertEqual(self.post('channels')[0], 200)
        dispatcharr.job.thread.join(5)
        self.assertEqual(self.get()['job']['made'], 3)
        self.assertEqual(self.get()['channels'], 3)  # what the page's step 3 goes by

    def test_says_whether_dispatcharr_has_a_login(self):
        self.choices['dispatcharr_url'] = ADDRESS
        self.assertIs(self.get()['has_login'], False)


if __name__ == '__main__':
    unittest.main()
