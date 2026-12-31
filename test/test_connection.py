import stat
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from storage import saved_connection


class FileTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.folder / 'data' / 'connection.json'

    def test_saved_for_the_app_only(self):
        self.assertEqual(saved_connection.load(self.path), {})
        saved_connection.save(self.path, {'type': 'phoenix'})
        saved_connection.save(self.path, {'type': 'fetch'})
        self.assertEqual(saved_connection.load(self.path), {'type': 'fetch'})
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_damaged_file_is_ignored(self):
        self.path.parent.mkdir()
        for text in ('{', '[1]'):
            self.path.write_text(text)
            self.assertEqual(saved_connection.load(self.path), {})

    def test_the_fetch_box_address_is_kept(self):
        boxes = [SimpleNamespace(ip_address=''), SimpleNamespace(ip_address='192.0.2.10')]
        saved_connection.remember_box(self.path, boxes)
        saved_connection.remember_box(self.path, boxes)
        self.assertEqual(saved_connection.last_box(self.path), '192.0.2.10')


class SettingsTests(unittest.TestCase):
    SAVED = {'type': 'phoenix', 'address': '192.0.2.10', 'port': 9981, 'username': 'viewer', 'password': 'secret'}

    def given(self, **changes):
        return {'address': '192.0.2.10', 'port': '9981', 'username': 'viewer', 'password': '', **changes}

    def test_the_saved_password_is_kept_for_the_same_box(self):
        self.assertEqual(saved_connection.phoenix_settings(self.given(), self.SAVED), self.SAVED)

    def test_and_asked_for_again_when_the_box_or_user_changes(self):
        for change in ({'address': '192.0.2.11'}, {'port': 9000}, {'username': 'other'}):
            with self.assertRaises(saved_connection.SettingsError, msg=change):
                saved_connection.phoenix_settings(self.given(**change), self.SAVED)
        self.assertEqual(saved_connection.phoenix_settings(self.given(address='192.0.2.11', password='new'), self.SAVED)
                         ['password'], 'new')

    def test_pairing_lasts_while_the_address_is_the_same(self):
        paired = {**self.SAVED, 'web_token': 'token-1'}
        self.assertEqual(saved_connection.phoenix_settings(self.given(username='other', password='new'), paired)
                         ['web_token'], 'token-1')
        self.assertNotIn('web_token', saved_connection.phoenix_settings(
            self.given(address='192.0.2.11', password='new'), paired))
        shown = saved_connection.public(paired, env={})
        self.assertTrue(shown['paired'])
        self.assertNotIn('token-1', str(shown))

    def test_what_is_missing_or_wrong(self):
        for change in ({'address': ''}, {'port': 'x'}, {'port': 70000}, {'username': ''}, {'password': 5},
                       {'address': 'a' * 300}):
            with self.assertRaises(saved_connection.SettingsError, msg=change):
                saved_connection.phoenix_settings(self.given(**change), {})

    def test_fetch_keeps_what_was_saved(self):
        saved = {'type': 'fetch', 'activation_code': 'code', 'pin': '1'}
        self.assertEqual(saved_connection.fetch_settings({}, saved), saved)
        self.assertEqual(saved_connection.fetch_settings({'pin': '2'}, saved)['pin'], '2')
        self.assertEqual(saved_connection.fetch_settings({}, {}), {'type': 'fetch'})

    def test_nothing_secret_goes_to_the_browser(self):
        shown = saved_connection.public(self.SAVED, env={})
        self.assertTrue(shown['has_password'])
        self.assertNotIn('secret', str(shown))
        shown = saved_connection.public({}, env={'ACTIVATION_CODE': 'code-1', 'PIN': 'pin-1'})
        self.assertEqual((shown['type'], shown['has_fetch_login'], shown['saved']), ('fetch', True, False))
        self.assertNotIn('code-1', str(shown))



class FetchAddressTests(unittest.TestCase):
    def test_the_box_address_is_kept_cleared_and_checked(self):
        given = saved_connection.fetch_settings({'address': ' 192.168.1.10 ', 'port': ''}, {})
        self.assertEqual((given['address'], given['port']), ('192.168.1.10', 49152))
        self.assertEqual(saved_connection.fetch_settings({}, given), given, 'not sent: as before')
        self.assertNotIn('address', saved_connection.fetch_settings({'address': ''}, given), 'blank: as Fetch says')
        self.assertNotIn('address', saved_connection.fetch_settings({}, {'type': 'phoenix', 'address': '192.168.1.10'}))
        for wrong in ({'address': 'box'}, {'address': '8.8.8.8'}, {'address': '192.168.1.10', 'port': 70000}):
            with self.assertRaises(saved_connection.SettingsError):
                saved_connection.fetch_settings(wrong, {})

    def test_each_type_of_box_is_shown_its_own_address(self):
        fetch = saved_connection.public({'type': 'fetch', 'address': '192.168.1.10', 'port': 49152}, {}, '192.168.1.9')
        self.assertEqual((fetch['address'], fetch['fetch_address'], fetch['fetch_seen']),
                         ('', '192.168.1.10', '192.168.1.9'))

    def test_a_link_is_moved_to_the_address_given(self):
        self.assertEqual(saved_connection.relocate('http://192.0.2.1:49152/web/7.mpg', '192.168.1.10', 8000),
                         'http://192.168.1.10:8000/web/7.mpg')



class BothBoxesTests(unittest.TestCase):
    def test_changing_type_and_back_keeps_each_login(self):
        phoenix_box = {'type': 'phoenix', 'address': '192.168.1.10', 'port': 9981, 'username': 'viewer',
                       'password': 'secret'}
        saved = saved_connection.keep_both({'type': 'fetch', 'activation_code': 'code', 'pin': '1'}, phoenix_box)
        self.assertEqual(saved['other'], phoenix_box)
        seen = saved_connection.public(saved, {})
        self.assertEqual((seen['type'], seen['address'], seen['username'], seen['has_password'],
                          seen['has_fetch_login']), ('fetch', '192.168.1.10', 'viewer', True, True))
        self.assertNotIn('secret', str(seen))
        again = saved_connection.phoenix_settings({'address': '192.168.1.10', 'username': 'viewer'},
                                            saved_connection.of_type(saved, 'phoenix'))
        self.assertEqual(again['password'], 'secret', 'not typed again')
        back = saved_connection.keep_both(again, saved)
        self.assertEqual(back['other'], {'type': 'fetch', 'activation_code': 'code', 'pin': '1'})
        self.assertNotIn('other', back['other'], 'does not nest')
        self.assertEqual(saved_connection.keep_both(again, {}), again)
        self.assertEqual(saved_connection.of_type({}, 'fetch'), {})


if __name__ == '__main__':
    unittest.main()
