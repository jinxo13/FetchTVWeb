import ipaddress
import unittest
from unittest.mock import patch

from backends import tvheadend
from box_fakes import FakeTvheadend


class HomeAddressTests(unittest.TestCase):
    def test_only_addresses_of_a_home_network(self):
        for ip in ('192.168.1.10', '10.0.0.5', '172.16.4.4', 'fd00::1'):
            self.assertTrue(tvheadend.is_home_address(ipaddress.ip_address(ip)), ip)
        for ip in ('8.8.8.8', '127.0.0.1', '169.254.1.1', '0.0.0.0', '224.0.0.1', '::1'):
            self.assertFalse(tvheadend.is_home_address(ipaddress.ip_address(ip)), ip)

    def test_resolve(self):
        self.assertEqual(tvheadend.resolve_home(' 192.168.1.10 '), '192.168.1.10')
        for bad in ('8.8.8.8', 'user@192.168.1.10', '192.168.1.10/x', ''):
            with self.assertRaises(tvheadend.BadAddress, msg=bad):
                tvheadend.resolve_home(bad)
        with patch('socket.getaddrinfo', side_effect=OSError), self.assertRaises(tvheadend.Unreachable):
            tvheadend.resolve_home('box.example.lan')
        both = [(None, None, None, None, ('192.168.1.10', 0)), (None, None, None, None, ('8.8.8.8', 0))]
        with patch('socket.getaddrinfo', return_value=both), self.assertRaises(tvheadend.BadAddress):
            tvheadend.resolve_home('box.example.lan')

    def test_an_ipv6_address_is_bracketed(self):
        client = tvheadend.Tvheadend('fd00::1', 9981, 'a', 'b')
        self.assertEqual(client.url('api/serverinfo'), 'http://[fd00::1]:9981/api/serverinfo')
        client.close()


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tvheadend, 'is_home_address', return_value=True))
        self.fake = self.enterContext(FakeTvheadend())

    def client(self, password='example-password'):
        client = tvheadend.Tvheadend('127.0.0.1', self.fake.port, 'viewer', password)
        self.addCleanup(client.close)
        return client

    def test_signs_in_with_digest(self):
        self.assertEqual(self.client().server_info()['sw_version'], '4.3-test')
        self.assertEqual(self.client().get('channel/grid', limit=1)['total'], 3)

    def test_a_wrong_password(self):
        with self.assertRaises(tvheadend.WrongLogin):
            self.client('nope').server_info()

    def test_not_allowed(self):
        self.fake.forbidden.add('api/dvr/config/grid')
        with self.assertRaises(tvheadend.NotAllowed):
            self.client().get('dvr/config/grid')

    def test_something_else_on_that_port(self):
        for answer in (b'<html>', b'[1]', {'other': 1}):
            self.fake.answers['api/serverinfo'] = answer
            with self.assertRaises(tvheadend.NotTvheadend, msg=answer):
                self.client().server_info()
        del self.fake.answers['api/serverinfo']
        with self.assertRaises(tvheadend.NotTvheadend):
            self.client().server_info()

    def test_text_that_is_not_utf8(self):
        self.fake.answers['api/serverinfo'] = b'{"sw_version": "4\xff"}'
        self.assertTrue(self.client().server_info()['sw_version'].startswith('4'))

    def test_nothing_listening(self):
        client = tvheadend.Tvheadend('127.0.0.1', 1, 'viewer', 'x')
        self.addCleanup(client.close)
        with self.assertRaises(tvheadend.Unreachable):
            client.server_info()

    def test_disk_space(self):
        self.assertEqual(self.client().disk_space(), (3 * 1024 ** 3, 4 * 1024 ** 3))
        self.fake.answers['comet/poll'] = {'messages': [{}]}
        self.assertIsNone(self.client().disk_space())


if __name__ == '__main__':
    unittest.main()
