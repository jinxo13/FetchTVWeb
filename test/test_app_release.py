import unittest
from unittest.mock import patch

from services import app_release


class NumbersTests(unittest.TestCase):
    def test_versions(self):
        for version, expected in (('2.1.0', (2, 1, 0)), ('v2.10.3', (2, 10, 3)), ('2.1.0-3-gabc1234', (2, 1, 0)),
                                  ('unknown', None), ('', None), ('2.1', None), ('2.1.0.4', None)):
            self.assertEqual(app_release.numbers(version), expected, version)


class ReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.newest = self.enterContext(patch('services.github_release.newest', return_value={'tag_name': 'v2.10.0'}))

    def check(self, installed):
        return app_release.ReleaseCheck(installed, clock=lambda: self.now)

    def test_whether_a_newer_release_is_out(self):
        for installed, update in (('2.9.0', True), ('2.10.0', False), ('2.10.0-2-gabc1234', False), ('3.0.0', False)):
            self.assertEqual(self.check(installed).answer(),
                             {'latest': '2.10.0', 'url': app_release.PAGE, 'update': update}, installed)

    def test_an_unknown_version_asks_nothing(self):
        self.assertEqual(self.check('unknown').answer(), {})
        self.newest.assert_not_called()

    def test_an_answer_is_kept_for_a_while(self):
        check = self.check('2.9.0')
        check.answer()
        self.now = app_release.CHECK_SEC - 1
        check.answer()
        self.assertEqual(self.newest.call_count, 1)
        self.now += 1
        self.newest.return_value = {}  # GitHub cannot say: the last answer stands
        self.assertEqual(check.answer()['latest'], '2.10.0')
        self.assertEqual(self.newest.call_count, 2)

    def test_github_is_asked_again_sooner_when_it_had_no_answer(self):
        self.newest.return_value = {}
        check = self.check('2.9.0')
        self.assertEqual(check.answer(), {})
        self.assertEqual(check.answer(), {})
        self.assertEqual(self.newest.call_count, 1)
        self.now = app_release.RETRY_SEC
        self.newest.return_value = {'tag_name': 'v2.10.0'}
        self.assertTrue(check.answer()['update'])


if __name__ == '__main__':
    unittest.main()
