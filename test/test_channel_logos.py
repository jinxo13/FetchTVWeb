"""Logos from Dispatcharr for channels the box has none of."""
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch

import requests

import app
import state
from services import channel_logos, setup_checks

DISPATCHARR = 'http://192.0.2.10:9191'
PNG = b'\x89PNG made up'
PLAYLIST = '\n'.join((
    '#EXTM3U',
    f'#EXTINF:-1 tvg-id="1" tvg-name="Harbour News" tvg-logo="{DISPATCHARR}/logos/1",Harbour News', 'http://x/1',
    '#EXTINF:-1 tvg-logo="/logos/2",Valley, One', 'http://x/2',
    '#EXTINF:-1 tvg-name="Coast" tvg-logo="file:///etc/hostname",Coast', 'http://x/3',
    '#EXTINF:-1 tvg-name="Bare",Bare', 'http://x/4'))


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


def reply(body=b'', status=200):
    answer = MagicMock(status_code=status)
    answer.__enter__.return_value = answer
    answer.iter_content.return_value = iter([body])
    return answer


class LogoTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(state, 'DATA_DIR', Path(folder)))
        self.enterContext(patch.dict(channel_logos._list, {'address': '', 'until': 0.0, 'logos': {}}))
        self.enterContext(patch.dict(channel_logos._pictures, clear=True))
        self.enterContext(patch.object(channel_logos, 'resolve_home'))
        self.files = {f'{DISPATCHARR}/output/m3u': PLAYLIST.encode(), f'{DISPATCHARR}/logos/1': PNG,
                      f'{DISPATCHARR}/logos/2': b'<html>'}
        self.get = self.enterContext(patch.object(requests, 'get', side_effect=lambda url, **_:
                                                  reply(self.files[url]) if url in self.files else reply(status=404)))
        setup_checks.choose({'dispatcharr_url': DISPATCHARR})

    def test_by_name_with_or_without_the_ending_setup_added(self):
        for name in ('Harbour News', 'harbour news IPTV'):
            self.assertEqual(channel_logos.find(name), (PNG, 'image/png'))
        self.assertEqual(self.get.call_count, 2)  # the list and the picture are each read once

    def test_only_pictures_from_web_addresses_are_passed_on(self):
        for name in ('Valley, One', 'Coast', 'Bare', 'Another IPTV'):
            with self.subTest(name):
                self.assertIsNone(channel_logos.find(name))
        self.assertNotIn('file:', str(self.get.call_args_list))

    def test_nothing_without_dispatcharr_or_when_it_does_not_answer(self):
        self.get.side_effect = requests.ConnectionError
        self.assertIsNone(channel_logos.find('Harbour News'))
        self.assertIsNone(channel_logos.find('Harbour News'))
        self.assertEqual(self.get.call_count, 1)  # not asked again straight away
        setup_checks.choose({'dispatcharr_url': ''})
        self.assertIsNone(channel_logos.find('Harbour News'))

    def test_too_big_a_picture_is_left(self):
        self.files[f'{DISPATCHARR}/logos/1'] = PNG + b'x' * channel_logos.MAX_PICTURE
        self.assertIsNone(channel_logos.find('Harbour News'))

    def test_the_logo_route_falls_back_to_it(self):
        backend = Mock()
        backend.logo.return_value = None
        backend.channel_name.return_value = 'Harbour News IPTV'
        http = app.app.test_client()
        with http.session_transaction() as session:
            session['user'] = True
        with patch.object(state, 'backend', backend):
            answer = http.get('/logo?channel_id=5')
            self.assertEqual((answer.status_code, answer.data, answer.mimetype), (200, PNG, 'image/png'))
            backend.channel_name.return_value = 'Nobody'
            self.assertEqual(http.get('/logo?channel_id=5').status_code, 404)


if __name__ == '__main__':
    unittest.main()
