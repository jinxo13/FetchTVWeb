import struct
import unittest
from unittest.mock import patch

import discovery
from box_fakes import FakeHtsp


class ProbeTests(unittest.TestCase):
    def test_a_tvheadend_server_is_recognised(self):
        with FakeHtsp() as fake:
            self.assertEqual(discovery.probe('127.0.0.1', fake.port),
                             {'address': '127.0.0.1', 'port': 9981, 'name': 'Tvheadend', 'version': '4.3-test'})
            self.assertEqual([s['address'] for s in discovery.find(['127.0.0.1', '127.0.0.1'], fake.port)],
                             ['127.0.0.1'])

    def test_other_servers_are_ignored(self):
        for reply in (b'', b'HTTP/1.1 400 Bad\r\n\r\n', struct.pack('>I', 10 ** 6), struct.pack('>I', 0)):
            with FakeHtsp(reply) as fake:
                self.assertIsNone(discovery.probe('127.0.0.1', fake.port), reply)

    def test_nothing_listening(self):
        self.assertEqual(discovery.find(['127.0.0.1'], 1), [])


class NetworkTests(unittest.TestCase):
    def test_the_network_of_an_address(self):
        self.assertEqual(str(discovery.network_of('192.168.1.77')), '192.168.1.0/24')
        self.assertEqual(str(discovery.network_of(' 10.1.2.0/28 ')), '10.1.2.0/28')

    def test_only_a_small_home_network(self):
        for bad in ('8.8.8.0/24', '192.168.0.0/16', '127.0.0.1', 'fd00::/120', 'kitchen', ''):
            with self.assertRaises(discovery.SearchError, msg=bad):
                discovery.network_of(bad)

    def test_the_search_sends_no_login(self):
        with patch.object(discovery, 'probe', return_value=None) as probe:
            discovery.find(['192.0.2.10'])
        probe.assert_called_once_with('192.0.2.10', discovery.HTSP_PORT, discovery.TIMEOUT)


if __name__ == '__main__':
    unittest.main()
