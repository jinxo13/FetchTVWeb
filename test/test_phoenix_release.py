import unittest
from unittest.mock import Mock, patch

import requests

from services import phoenix_release


class LatestTests(unittest.TestCase):
    def ask(self, **answer):
        with patch('requests.get', **answer) as get:
            return phoenix_release.latest(), get

    def test_the_version_of_the_update_package(self):
        body = {'assets': [{'name': 'phoenix-dvr-2026-01-31-build7.zip'},
                           {'name': 'phoenix-update-2026-01-31-build7.tar.gz'}]}
        found, get = self.ask(return_value=Mock(json=Mock(return_value=body)))
        self.assertEqual(found, {'version': '2026.01.31 build 7', 'url': phoenix_release.PAGE})
        self.assertEqual(get.call_args.kwargs['headers']['User-Agent'], 'FetchTVWeb')

    def test_nothing_when_github_cannot_say(self):
        self.assertIsNone(self.ask(side_effect=requests.ConnectionError)[0])
        for body in ({'assets': []}, [], {'assets': [None]}):
            self.assertIsNone(self.ask(return_value=Mock(json=Mock(return_value=body)))[0], body)


if __name__ == '__main__':
    unittest.main()
