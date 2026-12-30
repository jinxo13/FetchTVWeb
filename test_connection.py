import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import connection


class FileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / 'data' / 'connection.json'

    def test_saved_for_the_app_only(self):
        self.assertEqual(connection.load(self.path), {})
        connection.save(self.path, {'type': 'phoenix'})
        connection.save(self.path, {'type': 'fetch'})
        self.assertEqual(connection.load(self.path), {'type': 'fetch'})
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_damaged_file_is_ignored(self):
        self.path.parent.mkdir()
        for text in ('{', '[1]'):
            self.path.write_text(text)
            self.assertEqual(connection.load(self.path), {})

    def test_the_fetch_box_address_is_kept(self):
        boxes = [SimpleNamespace(ip_address=''), SimpleNamespace(ip_address='192.0.2.10')]
        connection.remember_box(self.path, boxes)
        connection.remember_box(self.path, boxes)
        self.assertEqual(connection.last_box(self.path), '192.0.2.10')


class SettingsTests(unittest.TestCase):
    SAVED = {'type': 'phoenix', 'address': '192.0.2.10', 'port': 9981, 'username': 'viewer', 'password': 'secret'}

    def given(self, **changes):
        return {'address': '192.0.2.10', 'port': '9981', 'username': 'viewer', 'password': '', **changes}

    def test_the_saved_password_is_kept_for_the_same_box(self):
        self.assertEqual(connection.phoenix_settings(self.given(), self.SAVED), self.SAVED)

    def test_and_asked_for_again_when_the_box_or_user_changes(self):
        for change in ({'address': '192.0.2.11'}, {'port': 9000}, {'username': 'other'}):
            with self.assertRaises(connection.SettingsError, msg=change):
                connection.phoenix_settings(self.given(**change), self.SAVED)
        self.assertEqual(connection.phoenix_settings(self.given(address='192.0.2.11', password='new'), self.SAVED)
                         ['password'], 'new')

    def test_what_is_missing_or_wrong(self):
        for change in ({'address': ''}, {'port': 'x'}, {'port': 70000}, {'username': ''}, {'password': 5},
                       {'address': 'a' * 300}):
            with self.assertRaises(connection.SettingsError, msg=change):
                connection.phoenix_settings(self.given(**change), {})

    def test_fetch_keeps_what_was_saved(self):
        saved = {'type': 'fetch', 'activation_code': 'code', 'pin': '1'}
        self.assertEqual(connection.fetch_settings({}, saved), saved)
        self.assertEqual(connection.fetch_settings({'pin': '2'}, saved)['pin'], '2')
        self.assertEqual(connection.fetch_settings({}, {}), {'type': 'fetch'})

    def test_nothing_secret_goes_to_the_browser(self):
        shown = connection.public(self.SAVED, env={})
        self.assertTrue(shown['has_password'])
        self.assertNotIn('secret', str(shown))
        shown = connection.public({}, env={'ACTIVATION_CODE': 'code-1', 'PIN': 'pin-1'})
        self.assertEqual((shown['type'], shown['has_fetch_login'], shown['saved']), ('fetch', True, False))
        self.assertNotIn('code-1', str(shown))


if __name__ == '__main__':
    unittest.main()
