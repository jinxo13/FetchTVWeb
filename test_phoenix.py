import logging
import unittest
from unittest.mock import patch

import phoenix
import tvheadend
from box_fakes import FakeTvheadend


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class PhoenixTestCase(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tvheadend, 'is_home_address', return_value=True))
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


class ClientTests(PhoenixTestCase):
    def test_the_box_in_pyfetchtvs_shape(self):
        client = self.client()
        self.assertTrue(client.login())
        self.assertTrue(client.is_connected)
        box = client.get_box(phoenix.TERMINAL_ID)
        data = box.to_dict()
        self.assertEqual((data['terminal_id'], data['ip_address'], data['server_version']),
                         ('phoenix', '127.0.0.1', '4.3-test'))
        self.assertEqual(data['capabilities'], {'remote': False, 'recordings': False})
        self.assertEqual((box.storage.free_space, box.storage.recordings_space), (3, 4))
        self.assertEqual((client.get_epg(), client.find_program('x'), client.messages), ({}, [], []))
        self.assertIsNone(box.get_current_program())
        self.assertFalse(box.send_key('Power') or box.record_program(None) or box.is_alive())

    def test_each_check_says_the_box_is_there(self):
        client = self.client()
        client.login()
        client.check()
        client.check()
        self.assertEqual([(m.sequence, m.group.name) for m in client.messages], [(1, 'STATE'), (2, 'STATE')])
        self.fake.password = 'changed'
        client.check()
        self.assertEqual(len(client.messages), 2)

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


if __name__ == '__main__':
    unittest.main()
