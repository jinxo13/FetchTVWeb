"""Both kinds of box give everything the app may ask of one (backends/base.py)"""
import unittest
from unittest.mock import Mock

from backends import phoenix
from backends.base import Backend
from backends.fetch import FetchBackend

ASKED = sorted({name for name in (*vars(Backend), *Backend.__annotations__) if not name.startswith('_')})


class BackendTests(unittest.TestCase):
    def test_both_kinds_give_everything(self):
        for backend in (FetchBackend(Mock()), phoenix.PhoenixClient('192.0.2.10', 9981, 'viewer', 'example-password')):
            with self.subTest(type(backend).__name__):
                self.assertIsInstance(backend, Backend)
                self.assertEqual([name for name in ASKED if not hasattr(backend, name)], [])

    def test_what_a_kind_does_not_do(self):
        backend = FetchBackend(Mock())
        self.assertIsNone(backend.picture(1), 'a Fetch box\'s pictures are looked up by title')
        self.assertEqual((backend.live_url(1), backend.logo(1), backend.sources(None), backend.reception(None),
                          backend.channel_name(5), backend.use_web_token('token')), (None, None, {}, {}, '5', ''))
