import unittest
from unittest.mock import patch

from backends import phoenix_page, tvheadend
from box_fakes import FakePhoenixPage

ADDRESS = '127.0.0.1'


class PageTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(tvheadend, 'is_home_address', return_value=True))
        self.fake = self.enterContext(FakePhoenixPage())
        self.enterContext(patch.object(phoenix_page, 'PORT', self.fake.port))

    def test_pairing_then_the_version(self):
        phoenix_page.show_code(ADDRESS)
        token = phoenix_page.pair(ADDRESS, self.fake.CODE)
        self.assertEqual(token, self.fake.TOKEN)
        self.assertEqual(phoenix_page.status(ADDRESS, token),
                         {'version': '2026.01.31 build 7', 'tv': {'standby': False, 'playing': None}, 'tuners': []})

    def test_the_link_to_the_page(self):
        with patch.object(phoenix_page, 'PORT', 80):
            self.assertEqual(phoenix_page.page_url('192.0.2.10'), 'http://192.0.2.10:80/')
            self.assertEqual(phoenix_page.page_url('fd00::10'), 'http://[fd00::10]:80/')

    def test_the_remote(self):
        self.fake.tokens.add('token')
        phoenix_page.press(ADDRESS, 'token', 'OK')
        phoenix_page.watch(ADDRESS, 'token', 'a' * 32)
        phoenix_page.stop(ADDRESS, 'token')
        self.assertEqual(self.fake.done, [('key', {'key': 'OK'}), ('watch', {'channel': 'a' * 32}), ('stop', {})])
        with self.assertRaisesRegex(phoenix_page.PageError, 'Nothing is playing'):
            phoenix_page.stop(ADDRESS, 'token')

    def test_what_the_box_says_is_passed_on(self):
        self.fake.awake = False
        with self.assertRaisesRegex(phoenix_page.PageError, 'standby'):
            phoenix_page.show_code(ADDRESS)
        with self.assertRaisesRegex(phoenix_page.PageError, 'not right'):
            phoenix_page.pair(ADDRESS, '000000')

    def test_a_device_not_paired(self):
        with self.assertRaises(phoenix_page.NotPaired):
            phoenix_page.status(ADDRESS, 'forgotten')

    def test_answers_that_are_not_the_pages(self):
        for raw in ((200, b'<html>'), (200, b'[]'), (404, b'')):
            self.fake.raw = raw
            with self.assertRaises(phoenix_page.PageError, msg=raw):
                phoenix_page.show_code(ADDRESS)

    def test_only_a_home_address(self):
        with patch.object(tvheadend, 'is_home_address', return_value=False), \
                self.assertRaises(phoenix_page.PageError):
            phoenix_page.status(ADDRESS, 'token')
