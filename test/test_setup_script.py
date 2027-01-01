"""setup.sh, run with stand-ins for docker, curl and ip, in a folder of its own"""
import os
import shutil
import socket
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

    def installed(self, **env):
        status, said = self.run_it(**env)
        self.assertEqual(status, 0, said)
        return said

    def test_a_new_user_is_asked_nothing(self):
        said = self.installed()
        found = self.settings()
        self.assertEqual(len(found.pop('SECRET_KEY')), 48)
        self.assertEqual(len(found.pop('SETUP_TOKEN')), 48)
        password = found.pop('WEB_PASSWORD')
        self.assertRegex(password, r'^[a-z2-9]{5}(-[a-z2-9]{5}){2}$')
        self.assertEqual(found, {'TMDB_API_KEY': '', 'BIND_ADDRESS': '192.168.1.10', 'HOME_NETWORK': '192.168.1.0/24',
                                 'COMPOSE_PROFILES': 'relay'})
        for text in ('Your password is: ' + password, 'Connect my box', 'Found a Fetch box', 'discovery 192.168.1.0/24',
                     'http://192.168.1.10:5002/'):
            self.assertIn(text, said)
        self.assertEqual((self.folder / '.env').stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.folder / 'started').exists())

        before = (self.folder / '.env').read_text()
        said = self.installed(RUNNING='yes')  # again: nothing changes, and the password is not said again
        self.assertEqual((self.folder / '.env').read_text(), before)
        self.assertNotIn(password, said)

    def test_ports_in_use_are_left_to_what_has_them(self):
        self.assertIn('Port 5002 is in use', self.installed(BUSY='5002'))
        self.assertEqual(self.settings()['FETCHTVWEB_PORT'], '5003')

    def test_no_two_parts_are_given_the_same_port(self):
        for busy, ports in (('5006', ('5007', '5008')), ('5007', (None, '5008'))):
            with self.subTest(busy=busy):
                (self.folder / '.env').unlink(missing_ok=True)
                self.installed(BUSY=busy)
                found = self.settings()
                self.assertEqual((found.get('EPG_PORT'), found.get('RELAY_PORT')), ports)

    def test_a_port_that_takes_connections_and_says_nothing_is_in_use(self):
        with socket.create_server(('127.0.0.1', 0)) as listening:  # accepted by the system, never answered
            port = listening.getsockname()[1]
            self.program('bin/curl', f'case "$*" in *127.0.0.1:{port}/*) exec {shutil.which("curl")} "$@" ;; *) exit 7 ;; esac')
            (self.folder / '.env').write_text(f'FETCHTVWEB_PORT={port}\n')
            self.assertIn(f'Port {port} is in use', self.installed())
        self.assertEqual(self.settings()['FETCHTVWEB_PORT'], str(port + 1))

    def test_ports_that_are_all_taken_end_the_search(self):
        self.program('bin/curl', 'printf 0.001; exit 28')
        status, said = self.run_it()
        self.assertEqual(status, 1)
        self.assertIn('No free port was found from 5002', said)
        self.assertFalse((self.folder / 'started').exists())

    def test_after_a_failed_start_the_ports_are_looked_at_again(self):
        self.program('restart.sh', 'echo "Bind for 192.168.1.10:5007 failed: port is already allocated"; exit 1')
        status, said = self.run_it()
        self.assertEqual(status, 1)
        for text in ('A port it needs is in use', '5007 failed', 'Run ./setup.sh again'):
            self.assertIn(text, said)
        self.assertNotIn('may not be this computer', said)
        password = self.settings()['WEB_PASSWORD']
        self.program('restart.sh', 'echo started > started')
        said = self.installed(BUSY='5007')
        self.assertEqual((self.settings()['RELAY_PORT'], self.settings()['WEB_PASSWORD']), ('5008', password))
        self.assertIn('Never saw it?', said)
        self.assertNotIn(password, said)

    def test_the_address_is_asked_for_only_when_it_cannot_be_told(self):
        self.program('bin/ip', 'exit 0')
        status, said = self.run_it('nonsense', '192.168.5.9')
        self.assertEqual(status, 0, said)
        self.assertEqual((self.settings()['BIND_ADDRESS'], self.settings()['HOME_NETWORK']),
                         ('192.168.5.9', '192.168.5.0/24'))

    def test_with_no_address_the_app_alone_is_started(self):
        self.program('bin/ip', 'exit 0')
        self.assertEqual(self.run_it('')[0], 0)
        self.assertFalse({'BIND_ADDRESS', 'COMPOSE_PROFILES'} & self.settings().keys())
        status, said = self.run_it('', args=['dispatcharr'], RUNNING='yes')
        self.assertEqual(status, 1)
        self.assertIn('needs this computer', said)
        self.assertNotIn('COMPOSE_PROFILES', self.settings())

    def test_dispatcharr_is_installed_when_asked_for(self):
        self.installed()
        status, said = self.run_it(args=['dispatcharr'], RUNNING='yes')
        self.assertEqual((status, self.settings()['COMPOSE_PROFILES']), (0, 'relay,dispatcharr'), said)
        self.assertIn('3 GB', said)
        before = self.settings()
        self.assertEqual(self.run_it('n', 'n', args=['change'], RUNNING='yes')[0], 0)
        self.assertEqual(self.settings(), before)  # changing an answer leaves it installed

    def test_a_relay_already_there_is_left_alone(self):
        self.program('bin/curl', 'case "$*" in */health*) printf ok ;; *) exit 7 ;; esac')
        self.assertIn('that one is used', self.installed())
        self.assertNotIn('COMPOSE_PROFILES', self.settings())

    def test_stops_before_changing_anything(self):
        for env, text in (({'DOCKER_OFF': '1'}, 'does not answer'), ({'INSTALLED': '/elsewhere'}, 'already installed')):
            status, said = self.run_it(**env)
            self.assertEqual(status, 1)
            self.assertIn(text, said)
            self.assertFalse((self.folder / '.env').exists())

    def test_an_address_that_does_not_start_is_not_kept(self):
        self.program('restart.sh', 'echo cannot assign requested address; exit 1')
        status, said = self.run_it()
        self.assertEqual(status, 1)
        for text in ('cannot assign requested address', 'may not be this computer', './setup.sh change'):
            self.assertIn(text, said)
        self.assertNotIn('BIND_ADDRESS', self.settings())

    def test_behind_a_reverse_proxy_there_is_no_port_to_open(self):
        self.assertIn('your reverse proxy', self.installed(PROXIED='yes'))

    def test_a_password_of_ones_own_and_another_address(self):
        self.installed()
        old = self.settings()
        refused = ('short', 'with a $dollar sign', ' starts with a space')
        status, said = self.run_it('y', *refused, 'another passphrase', 'n', args=['change'], RUNNING='yes')
        self.assertEqual((status, self.settings()), (0, {**old, 'WEB_PASSWORD': 'another passphrase'}), said)
        status, said = self.run_it('n', 'y', '192.168.5.9', args=['change'], RUNNING='yes')
        self.assertEqual(status, 0, said)
        self.assertEqual((self.settings()['BIND_ADDRESS'], self.settings()['HOME_NETWORK']),
                         ('192.168.5.9', '192.168.5.0/24'))

    def test_things_stay_as_they_were_when_a_change_is_not_finished_or_does_not_start(self):
        self.installed()
        before = (self.folder / '.env').read_text()
        self.assertEqual(self.run_it('y', args=['change'])[0], 1)  # no password is given
        self.assertEqual((self.folder / '.env').read_text(), before)
        self.program('restart.sh', 'grep -q "^BIND_ADDRESS=192.168.1.10$" .env')
        status, said = self.run_it('n', 'y', '192.168.5.9', args=['change'])
        self.assertEqual((status, (self.folder / '.env').read_text()), (1, before))
        self.assertIn('things are as they were', said)

    def test_an_option_it_does_not_know(self):
        status, said = self.run_it(args=['--help'])
        self.assertEqual(status, 1)
        self.assertIn('./setup.sh change', said)


if __name__ == '__main__':
    unittest.main()
