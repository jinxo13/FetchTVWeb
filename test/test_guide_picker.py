import logging
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import state
from backends import tvheadend
from backends.phoenix import PhoenixClient
from services import enhancer_artwork, guide_picker

GUIDES = ['Australia: Albury / Wodonga', 'Australia: Melbourne', 'Australia: Central Coast NSW', 'Australia: Geelong',
          'Australia: VIC Regional', 'Australia: Sydney']
NEAR_A_CAPITAL = [('Seven Network', ['7HD Geelong', '7twoHD GEELONG']), ('Local TV Geelong', ['Extra']),
                  ('Nine', ['9HD Geelong', '9Life Geelong']), ('Ten Melbourne', ['10']), ('SBS Melbourne', ['SBS']),
                  ('ABC Victoria', ['ABC MELBOURNE', 'ABC TV'])]


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class GuidePickerTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(state, 'DATA_DIR', Path(folder) / 'data'))
        self.box = Mock(is_connected=True, epg_regions={})
        self.box.broadcast_names.return_value = NEAR_A_CAPITAL
        self.box.get_boxes.return_value = {}
        self.enterContext(patch.object(state, 'backend', self.box))
        self.enhancer = Mock(spec=enhancer_artwork.EnhancerArtwork)
        self.enhancer.guide.return_value = {'guide': '', 'can_change': True, 'guides': GUIDES}
        self.enhancer.choose_guide.return_value = {'guide': 'Australia: Geelong'}
        self.enterContext(patch.object(state, 'pictures', self.enhancer))

    def suggested(self, *names):
        self.box.broadcast_names.return_value = [(name, []) for name in names]
        return guide_picker.suggest(GUIDES)

    def test_the_area_the_broadcasts_name(self):
        self.assertEqual(guide_picker.suggest(GUIDES), ('Australia: Geelong', True))
        self.assertEqual(self.suggested('Prime Wodonga', 'WIN Albury'), ('Australia: Albury / Wodonga', True))
        self.assertEqual(self.suggested('Local TV Central Coast', '9 Central Coast'), ('Australia: Central Coast NSW', True))

    def test_only_a_clear_lead_is_sure(self):
        self.assertEqual(self.suggested('ABC Melbourne'), ('Australia: Melbourne', False))
        self.assertEqual(self.suggested('Ten Melbourne', '7 Melbourne', '9 Geelong'), ('Australia: Melbourne', False))
        self.box.broadcast_names.return_value = [('', ['7 Geelong', '9 Geelong']), ('', ['7mate Geelong']),
                                                 ('', ['7 Melbourne', '9 Melbourne'])]
        self.assertEqual(guide_picker.suggest(GUIDES), ('Australia: Geelong', False), 'too many are the others')
        for names in ((), ('Ten',), ('Ten Melbourne', '9 Geelong'), ('VIC Regional',), ('Sydneyside',)):
            self.assertEqual(self.suggested(*names), ('', False), names)

    def test_a_fetch_boxs_region(self):
        region = Mock(location='Geelong', state='VIC')
        self.box.epg_regions = {'1': region}
        channel = Mock(id=1, number=7, epg_id=5, high_definition=True, regions=[1], multiplex=None, channel_type='TV',
                       is_recordable=True, is_visible=True)
        channel.name = 'Seven'
        self.box.get_boxes.return_value = {'a': Mock(dvb_channels={'1': channel})}
        settings = Mock(region=None, results=[])
        with patch('scanning.for_box.channel_settings', return_value=settings), \
                patch('scanning.channels.TELEVISION', 'TV'):
            self.assertEqual(guide_picker.suggest(GUIDES), ('Australia: Geelong', False), 'no scan yet')
            settings.region = 'Sydney NSW'
            self.assertEqual(guide_picker.suggest(GUIDES), ('Australia: Sydney', True))
            settings.region = 'Elsewhere NSW'
            self.assertEqual(guide_picker.suggest(GUIDES), ('', False))

    def test_picks_only_when_there_is_none(self):
        self.assertTrue(guide_picker.pick())
        self.enhancer.choose_guide.assert_called_once_with({'action': 'select', 'guide': 'Australia: Geelong'})
        self.assertEqual(guide_picker.picked(), 'Australia: Geelong')
        self.enhancer.guide.return_value = {'guide': 'guide.example.lan', 'can_change': True, 'guides': GUIDES}
        self.assertTrue(guide_picker.pick())
        self.enhancer.choose_guide.assert_called_once()

    def test_tries_again_until_it_can(self):
        ready = self.enhancer.guide.return_value
        for answer in (None, {**ready, 'can_change': False}):
            self.enhancer.guide.return_value = answer
            self.assertFalse(guide_picker.pick())
        self.enhancer.guide.return_value = ready
        self.enhancer.choose_guide.return_value = {'error': 'No'}
        self.assertFalse(guide_picker.pick())
        self.box.is_connected = False
        self.assertFalse(guide_picker.pick())
        self.assertEqual(guide_picker.picked(), '')
        self.enterContext(patch.object(state, 'pictures', None))
        self.assertTrue(guide_picker.pick())

    def test_the_watch_ends_once_picked(self):
        with patch.object(guide_picker, 'pick', side_effect=[False, ValueError(), True]) as pick:
            guide_picker.watch(every=0.001).join(5)
        self.assertEqual(pick.call_count, 3)
        stop = threading.Event()
        stop.set()
        with patch.object(guide_picker, 'pick', return_value=False):
            thread = guide_picker.watch(stop)
            thread.join(5)
        self.assertFalse(thread.is_alive())


class BroadcastNameTests(unittest.TestCase):
    def test_only_the_aerial_multiplexes(self):
        answers = {'mpegts/mux/grid': [
                       {'name': 'A', 'network': 'Aerial', 'pnetwork_name': 'Seven', 'iptv_url': 'http://127.0.0.1/1'},
                       {'name': 'B', 'network': 'IPTV', 'iptv_url': 'http://192.0.2.5/2'}],
                   'mpegts/service/grid': [{'multiplex': 'A', 'svcname': '7HD Geelong', 'provider': 'Seven'},
                                           {'multiplex': 'B', 'svcname': 'Melbourne'}]}
        client = PhoenixClient('192.0.2.10', 9981, 'user', 'password')
        client.server = Mock()
        client.server.get.side_effect = lambda path, **_: {'entries': answers[path]}
        self.assertEqual(client.broadcast_names(), [('Seven', ['7HD Geelong'])])
        client.server.get.side_effect = tvheadend.TvheadendError('off')
        self.assertEqual(client.broadcast_names(), [])
