import struct
import unittest
from unittest.mock import MagicMock, Mock, patch

from backends import discovery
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

    def test_where_to_look_when_no_network_is_given(self):
        def look(browser='192.0.2.7', docker=False, own='172.18.0.2', **env):
            with patch.dict(discovery.os.environ, env, clear=True), \
                    patch.object(discovery, 'IN_DOCKER', Mock(exists=Mock(return_value=docker))), \
                    patch.object(discovery.socket, 'gethostbyname', side_effect=[own]):
                return str(discovery.home_network(browser))
        self.assertEqual(look('192.168.1.7'), '192.168.1.0/24')
        self.assertEqual(look('192.168.1.7', docker=True), '192.168.1.0/24')
        self.assertEqual(look('172.18.0.1', docker=True), 'None', "the browser is on Docker's own computer")
        self.assertEqual(look('172.18.0.1', docker=True, own='nothing'), '172.18.0.0/24')
        self.assertEqual(look('172.18.0.1', docker=True, HOME_NETWORK='192.168.1.0/24'), '192.168.1.0/24')
        self.assertEqual(look('172.18.0.1', HOME_NETWORK='mine', BIND_ADDRESS='192.168.1.10'), '192.168.1.0/24')
        self.assertEqual(look('8.8.8.8', BIND_ADDRESS='127.0.0.1'), 'None')

    def test_the_report_for_the_setup_script(self):
        box = {'address': '192.168.1.20', 'name': 'Lounge'}
        with patch.object(discovery, 'find', side_effect=[[box], [box], [], []]):
            self.assertEqual(discovery.report('192.168.1.0/24').splitlines(), [
                'Found a Fetch box at 192.168.1.20: Lounge', 'Found a Phoenix box (Tvheadend) at 192.168.1.20'])
            self.assertIn('No box was found', discovery.report('192.168.1.10'))
        self.assertIn('home network', discovery.report('8.8.8.8'))

    def test_the_search_sends_no_login(self):
        with patch.object(discovery, 'probe', return_value=None) as probe:
            discovery.find(['192.0.2.10'])
        probe.assert_called_once_with('192.0.2.10', discovery.HTSP_PORT, discovery.TIMEOUT)



class FetchBoxTests(unittest.TestCase):
    def answer(self, status, body):
        response = MagicMock(status_code=status)
        response.__enter__.return_value = response
        response.iter_content.return_value = [body.encode()]
        return response

    def test_a_fetch_box_is_known_by_its_maker(self):
        described = ('<root><friendlyName>STB 192.0.2.20</friendlyName><manufacturer>Fetch Technologies</manufacturer>'
                     '<modelName>DMS</modelName></root>')
        with patch.object(discovery.requests, 'get', return_value=self.answer(200, described)):
            self.assertEqual(discovery.find(['192.0.2.20'], 49152, ask=discovery.probe_fetch),
                             [{'address': '192.0.2.20', 'port': 49152, 'name': 'STB 192.0.2.20', 'version': 'DMS'}])
        for status, body in ((404, described), (200, '<manufacturer>Another</manufacturer>')):
            with patch.object(discovery.requests, 'get', return_value=self.answer(status, body)):
                self.assertIsNone(discovery.probe_fetch('192.0.2.20'))
        with patch.object(discovery.requests, 'get', side_effect=discovery.requests.ConnectionError()):
            self.assertIsNone(discovery.probe_fetch('192.0.2.20'))


if __name__ == '__main__':
    unittest.main()
