"""setup.sh, run with stand-ins for docker, curl and ip, in a folder of its own"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKER = """case "$*" in
  info*) exit "${DOCKER_OFF:-0}" ;;
  "container inspect"*) echo "$INSTALLED"; [ -n "$INSTALLED" ] ;;  # a blank line when there is none, as docker does
  "compose ps"*) echo "$RUNNING" ;;
  "compose port"*) [ -n "$PROXIED" ] || echo "0.0.0.0:$(sed -n 's/^FETCHTVWEB_PORT=//p' .env | grep . || echo 5002)" ;;
  *backends.discovery*) echo "Found a Fetch box"; echo "searched $*" ;;
esac"""
# nothing answers on a port unless it is in $BUSY; TMDB knows one key
CURL = """case "$*" in
  *"-K -"*) grep -q goodkey && printf 200 || printf 401 ;;
  *"--noproxy *"*:"$BUSY"/*) exit 0 ;;
  *://192.168.9.9:*) exit 28 ;;
  *) exit 7 ;;
esac"""
IP = 'echo "1.1.1.1 via 192.168.1.1 dev eth0 src 192.168.1.10 uid 1000"'


@unittest.skipUnless(shutil.which('sh') and os.name == 'posix', 'needs a POSIX shell')
class SetupScriptTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in ('setup.sh', '.env.example'):
            shutil.copy(ROOT / name, self.folder)
        self.program('restart.sh', 'echo started > started')
        for name, body in (('docker', DOCKER), ('curl', CURL), ('ip', IP), ('grep', self.real_grep())):
            self.program('bin/' + name, body)

    def program(self, name, body):
        path = self.folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(f'#!/bin/sh\n{body}\n')
        path.chmod(0o755)

    @staticmethod
    def real_grep():
        """Not on Windows, whatever computer the tests run on"""
        return f'case "$*" in *microsoft*) exit 1 ;; esac\nexec {shutil.which("grep")} "$@"'

    def run_it(self, *answers, args=(), **env):
        done = subprocess.run(['sh', 'setup.sh', *args], cwd=self.folder, input=''.join(a + '\n' for a in answers), text=True,
                              capture_output=True, timeout=30, check=False,
                              env={'PATH': f"{self.folder / 'bin'}:{os.environ['PATH']}", 'BUSY': 'none', **env})
        return done.returncode, done.stdout + done.stderr

    def settings(self):
        lines = (self.folder / '.env').read_text().splitlines()
        return dict(line.split('=', 1) for line in lines if line and not line.startswith('#'))

    def test_a_new_user_with_a_fetch_box(self):
        status, said = self.run_it('a long passphrase', '', '')
        self.assertEqual(status, 0, said)
        found = self.settings()
        self.assertEqual(len(found.pop('SECRET_KEY')), 48)
        self.assertEqual(len(found.pop('SETUP_TOKEN')), 48)
        self.assertEqual(found, {'WEB_PASSWORD': 'a long passphrase', 'TMDB_API_KEY': '', 'HOME_NETWORK': '192.168.1.0/24'})
        for text in ('open Setup', 'Found a Fetch box', 'discovery 192.168.1.0/24', 'http://192.168.1.10:5002/'):
            self.assertIn(text, said)
        self.assertNotIn('guide.xml', said)
        self.assertNotIn('a long passphrase', said)
        self.assertEqual((self.folder / '.env').stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.folder / 'started').exists())

        before = (self.folder / '.env').read_text()
        status, said = self.run_it('', 'n')  # again: it asks only for what is missing
        self.assertEqual((status, (self.folder / '.env').read_text()), (0, before), said)

    def test_a_made_password_and_the_guide_for_phoenix(self):
        status, said = self.run_it('', '192.168.5.9', 'y', 'n', BUSY='5002')
        self.assertEqual(status, 0, said)
        found = self.settings()
        self.assertRegex(found['WEB_PASSWORD'], r'^[a-z2-9]{5}(-[a-z2-9]{5}){2}$')
        self.assertIn('Your password is: ' + found['WEB_PASSWORD'], said)
        self.assertEqual((found['BIND_ADDRESS'], found['HOME_NETWORK'], found['FETCHTVWEB_PORT']),
                         ('192.168.5.9', '192.168.5.0/24', '5003'))
        self.assertNotIn('COMPOSE_PROFILES', found)
        self.assertEqual(found['PHOENIX_GUIDE'], 'yes')
        self.assertIn('http://192.168.5.9:5003/', said)
        self.assertIn('http://192.168.5.9:5006/guide.xml', said)

    def test_the_guide_added_later_at_an_address_given_before(self):
        self.assertEqual(self.run_it('', '192.168.5.9', 'n')[0], 0)
        status, said = self.run_it('y', '192.168.5.9', 'n', RUNNING='yes', BUSY='5006')
        self.assertEqual(status, 0, said)
        found = self.settings()
        self.assertEqual((found['BIND_ADDRESS'], found['EPG_PORT'], found.get('FETCHTVWEB_PORT')), ('192.168.5.9', '5007', None))
        self.assertIn('http://192.168.5.9:5007/guide.xml', said)

    def test_passwords_that_cannot_be_used_are_asked_for_again(self):
        status, said = self.run_it('short', 'with a $dollar sign', ' starts with a space', 'good enough now', '', '')
        self.assertEqual((status, self.settings()['WEB_PASSWORD']), (0, 'good enough now'), said)

    def test_stops_before_changing_anything(self):
        for env, text in (({'DOCKER_OFF': '1'}, 'does not answer'), ({'INSTALLED': '/elsewhere'}, 'already installed')):
            status, said = self.run_it(**env)
            self.assertEqual(status, 1)
            self.assertIn(text, said)
            self.assertFalse((self.folder / '.env').exists())

    def test_shows_why_it_did_not_start(self):
        self.program('restart.sh', 'echo the build failed; exit 1')
        status, said = self.run_it('', '', '')
        self.assertEqual(status, 1)
        self.assertIn('the build failed', said)

    def test_a_guide_address_that_does_not_start_is_asked_for_again(self):
        self.program('restart.sh', 'echo cannot assign requested address; exit 1')
        status, said = self.run_it('', '192.168.9.9', 'y', 'n')
        self.assertEqual(status, 1)
        self.assertIn('may not be this computer', said)
        self.assertFalse({'BIND_ADDRESS', 'EPG_PORT'} & self.settings().keys())
        self.program('restart.sh', 'true')
        self.assertEqual(self.run_it('y', '192.168.1.10', 'n')[0], 0)
        self.assertEqual(self.settings()['BIND_ADDRESS'], '192.168.1.10')

    def test_behind_a_reverse_proxy_there_is_no_port_to_open(self):
        status, said = self.run_it('', '', '', PROXIED='yes')
        self.assertEqual(status, 0, said)
        self.assertIn('your reverse proxy', said)


    def test_answers_can_be_changed(self):
        self.assertEqual(self.run_it('a long passphrase', '', 'y', 'n')[0], 0)
        old = self.settings()
        status, said = self.run_it('n', 'n', 'n', args=['change'], RUNNING='yes', BUSY='5006')
        self.assertEqual((status, self.settings()), (0, old), said)
        # the same address again keeps its port, though something answers there: itself
        status, said = self.run_it('y', 'y', 'another passphrase', '', 'y', 'n', args=['change'], RUNNING='yes',
                                   BUSY='5006')
        self.assertEqual((status, self.settings()), (0, {**old, 'WEB_PASSWORD': 'another passphrase'}), said)
        status, said = self.run_it('n', 'y', '192.168.5.9', 'n', args=['change'], RUNNING='yes')
        self.assertEqual(status, 0, said)
        self.assertEqual((self.settings()['HOME_NETWORK'], self.settings().get('BIND_ADDRESS')), ('192.168.5.0/24', None))

    def test_the_earlier_answers_come_back_when_a_change_is_not_finished(self):
        self.assertEqual(self.run_it('a long passphrase', '', 'y', 'n')[0], 0)
        before = (self.folder / '.env').read_text()
        self.assertEqual(self.run_it('y', 'n', args=['change'])[0], 1)  # no password is given
        self.assertEqual((self.folder / '.env').read_text(), before)
        self.program('restart.sh', 'grep -q "^BIND_ADDRESS=192.168.1.10$" .env')
        status, said = self.run_it('n', 'y', '192.168.5.9', 'y', 'n', args=['change'])
        self.assertEqual((status, (self.folder / '.env').read_text()), (1, before))
        self.assertIn('your earlier answers are back', said)

    def test_iptv_for_a_phoenix_box(self):
        status, said = self.run_it('', '', 'y', '4')
        self.assertEqual(status, 0, said)
        self.assertEqual((self.settings()['COMPOSE_PROFILES'], self.settings()['IPTV_SOURCE']),
                         ('relay,dispatcharr', 'dispatcharr'))
        self.assertIn('3 GB', said)
        status, said = self.run_it('n', 'n', 'y', '3', args=['change'], RUNNING='yes')  # Dispatcharr of their own now
        self.assertEqual((status, self.settings()['COMPOSE_PROFILES'], self.settings()['IPTV_SOURCE']),
                         (0, 'relay', 'own-dispatcharr'), said)

    def test_a_playlist_of_ones_own_needs_only_the_relay(self):
        status, said = self.run_it('', '', 'y', 'what', '2')
        self.assertEqual(status, 0, said)
        self.assertIn('Type 1, 2, 3 or 4.', said)
        self.assertEqual((self.settings()['COMPOSE_PROFILES'], self.settings()['IPTV_SOURCE']), ('relay', 'playlist'))
        self.assertNotIn('DISPATCHARR_PORT', self.settings())

    def test_iptv_turned_off_is_stopped(self):
        self.assertEqual(self.run_it('', '', 'y', '4')[0], 0)
        self.program('bin/docker', 'echo "$*" >> docker.log\n' + DOCKER)
        status, said = self.run_it('n', 'n', 'y', '1', args=['change'], RUNNING='yes')
        self.assertEqual(status, 0, said)
        self.assertNotIn('COMPOSE_PROFILES', self.settings())
        self.assertNotIn('IPTV_SOURCE', self.settings())
        log = (self.folder / 'docker.log').read_text()
        self.assertIn('compose --profile relay rm -sf relay', log)
        self.assertIn('compose --profile dispatcharr rm -sf dispatcharr', log)

    def test_iptv_kept_on_a_change_keeps_its_services_and_ports(self):
        self.assertEqual(self.run_it('', '', 'y', '4')[0], 0)
        before = self.settings()
        self.program('bin/docker', 'echo "$*" >> docker.log\n' + DOCKER)
        # the relay that answers is this setup's own, and its port is in use by it
        self.program('bin/curl', 'case "$*" in */health*) printf ok ;; *) exit 0 ;; esac')
        status, said = self.run_it('n', 'n', 'y', '4', args=['change'], RUNNING='yes')
        self.assertEqual(status, 0, said)
        for name in ('COMPOSE_PROFILES', 'RELAY_PORT', 'DISPATCHARR_PORT'):
            self.assertEqual(self.settings().get(name), before.get(name), name)
        self.assertNotIn('rm -sf', (self.folder / 'docker.log').read_text())

    def test_a_relay_and_dispatcharr_already_there_are_left_alone(self):
        self.program('bin/curl', 'case "$*" in */health*) printf ok ;; *) exit 7 ;; esac')
        status, said = self.run_it('', '', 'y', '3')
        self.assertEqual(status, 0, said)
        self.assertIn('that one is used', said)
        self.assertNotIn('COMPOSE_PROFILES', self.settings())

    def test_an_option_it_does_not_know(self):
        status, said = self.run_it(args=['--help'])
        self.assertEqual(status, 1)
        self.assertIn('./setup.sh change', said)


if __name__ == '__main__':
    unittest.main()
