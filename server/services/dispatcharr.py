"""Sets Dispatcharr up for the Setup page: its first login, and a source of channels with their listings.

It only adds. What is in Dispatcharr already is neither changed nor removed, and its API key is kept, not a password.
"""
import json
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit

import requests

import state
from backends import tvheadend
from storage import saved_connection

logger = logging.getLogger(__name__)
TIMEOUT_SEC = 30
POLL_SEC, POLLS = 3, 100  # how often, and how many times, to ask whether Dispatcharr has read a list
STALE = 5  # looks for which an entry that failed before may still say so
PAGE = 1000
SOURCES_FILE = Path(__file__).resolve().parent.parent / 'data' / 'iptv_sources.json'
NAME = 'FetchTVWeb'  # what is added to Dispatcharr is called after this


class Problem(Exception):
    """What could not be done, in words for the user"""


def sources() -> list:
    return json.loads(SOURCES_FILE.read_text(encoding='utf-8'))


def _said(message) -> str:
    """What Dispatcharr says went wrong, fit to show: it repeats addresses, whose login or query can hold a password,
    and a web page that it was answered with"""
    text = str(message or 'no reason given').split(' Server message:')[0]
    text = re.sub(r'//[^/\s@]+@', '//', text)
    return re.sub(r'(https?://[^\s?]+)\?\S*', r'\1', text)[:300]


def key_file() -> Path:
    return Path(state.DATA_DIR) / 'dispatcharr.json'


def saved_key(address: str) -> str:
    """The API key kept for the Dispatcharr at that address, or ''"""
    saved = saved_connection.load(key_file())
    return str(saved.get('key') or '') if saved.get('address') == address else ''


class Client:
    def __init__(self, address: str, key: str = '', session=None):
        try:
            tvheadend.resolve_home(urlsplit(address).hostname or '')
        except (tvheadend.TvheadendError, ValueError) as err:
            raise Problem('Dispatcharr must be at an address on your home network') from err
        self.address, self.session = address, session or requests.Session()
        self.session.trust_env = False
        self.headers = {'X-API-Key': key} if key else {}

    def call(self, method: str, path: str, body: dict | None = None, token: str = ''):
        headers = {'Authorization': f'Bearer {token}'} if token else self.headers
        try:
            answer = self.session.request(method, self.address + path, json=body, headers=headers,
                                          timeout=TIMEOUT_SEC, allow_redirects=False)
        except requests.RequestException as err:
            raise Problem('Dispatcharr does not answer at that address') from err
        if answer.status_code in (401, 403):
            raise Problem('Dispatcharr refused the login')
        try:
            found = answer.json()
        except ValueError:
            found = None
        if not 200 <= answer.status_code < 300 or found is None:
            logger.warning('Dispatcharr answered %s %s with %s', method, path, answer.status_code)
            raise Problem(f'Dispatcharr could not do that (HTTP {answer.status_code}): see its log')
        return found

    def rows(self, path: str) -> list:
        """Every entry of a list, which Dispatcharr may give a page at a time"""
        found, page = [], 1
        while True:
            answer = self.call('GET', f'{path}{"&" if "?" in path else "?"}page={page}&page_size={PAGE}')
            if isinstance(answer, list):
                return answer
            found += answer.get('results') or []
            if not answer.get('next'):
                return found
            page += 1

    def has_login(self) -> bool:
        return bool(self.call('GET', '/api/accounts/initialize-superuser/').get('superuser_exists'))

    def log_in(self, user: str, password: str) -> None:
        """Makes the first login if there is none, then keeps the account's API key"""
        login = {'username': user, 'password': password}
        if not self.has_login():
            self.call('POST', '/api/accounts/initialize-superuser/', login)
        token = self.call('POST', '/api/accounts/token/', login).get('access')
        if not token:
            raise Problem('Dispatcharr refused the login')
        # the key it has already may be in use elsewhere, so a new one is made only if there is none
        key = self.call('GET', '/api/accounts/api-keys/', token=token).get('key') \
            or self.call('POST', '/api/accounts/api-keys/generate/', {}, token=token).get('key')
        if not key:
            raise Problem('Dispatcharr gave no API key: log in with an admin account')
        self.headers = {'X-API-Key': key}
        saved_connection.save(key_file(), {'address': self.address, 'key': key})

    def added(self, kind: str, url_field: str, url: str, body: dict) -> tuple[int, bool]:
        """The id of the entry for that address, made if there is none, and whether it was there already. One made here
        gets the Xtream login given now: the last may have been mistyped."""
        entries = self.rows(kind)
        for entry in entries:
            if entry.get(url_field) == url:
                login = {name: body[name] for name in ('username', 'password') if name in body}
                if login and str(entry.get('name', '')).startswith(NAME):
                    self.call('PATCH', f"{kind}{entry['id']}/", login)
                return entry['id'], True
        names = {entry.get('name') for entry in entries}
        name = next(name for name in (NAME, *(f'{NAME} {n}' for n in range(2, 100))) if name not in names)
        made = self.call('POST', kind, {**body, url_field: url, 'name': name, 'is_active': True})
        return made['id'], False

    def wait(self, path: str, until: tuple, sleep=time.sleep, stale: int = 0) -> dict:
        """The entry once its status is one of `until`. An error seen in the first `stale` looks is from before."""
        for look in range(POLLS):
            entry = self.call('GET', path)
            if entry.get('status') == 'error' and look >= stale:
                raise Problem('Dispatcharr could not read it: ' + _said(entry.get('last_message')))
            if entry.get('status') in until:
                return entry
            sleep(POLL_SEC)
        raise Problem('Dispatcharr is still reading it. Try again in a few minutes')

    def add_source(self, source: dict, sleep=time.sleep) -> dict:
        """Adds a playlist and, if given, its listings. Gives what was found, before any channel is made."""
        account = {'account_type': 'STD'}
        if source.get('user'):  # an Xtream login
            account = {'account_type': 'XC', 'username': source['user'], 'password': source['password']}
        number, there = self.added('/api/m3u/accounts/', 'server_url', source['playlist'], account)
        path = f'/api/m3u/accounts/{number}/'
        if not there:
            self.wait(path, ('pending_setup', 'success'), sleep)
        self.call('POST', f'/api/m3u/refresh/{number}/', {})
        sleep(POLL_SEC)  # until it has started, the status is still the last one
        self.wait(path, ('success',), sleep, STALE if there else 0)
        guide, listings = None, 0
        if source.get('guide'):
            guide, there = self.added('/api/epg/sources/', 'url', source['guide'], {'source_type': 'xmltv'})
            if there:  # read it again: the last time may have failed
                self.call('POST', '/api/epg/import/', {'id': guide})
                sleep(POLL_SEC)
            found = self.wait(f'/api/epg/sources/{guide}/', ('success',), sleep, STALE if there else 0)
            listings = found.get('epg_data_count', 0)
        return {'account': number, 'guide': guide, 'streams': len(self.streams(number)), 'listings': listings}

    def streams(self, account: int) -> list:
        return self.rows(f'/api/channels/streams/?m3u_account={account}')

    def unused(self, account: int) -> list:
        """The streams of the account that are in no channel"""
        used = set()
        for channel in self.rows('/api/channels/channels/'):
            used.update(entry['id'] if isinstance(entry, dict) else entry for entry in channel.get('streams') or [])
        return [stream['id'] for stream in self.streams(account) if stream['id'] not in used]

    def make_channels(self, account: int, guide: int | None = None, sleep=time.sleep) -> int:
        """A channel for each stream of the account that is in none yet. Gives how many."""
        new = self.unused(account)
        if new:
            self.call('POST', '/api/channels/channels/from-stream/bulk/', {'stream_ids': new})
            for _ in range(POLLS):  # Dispatcharr makes them in its own time
                sleep(POLL_SEC)
                if not self.unused(account):
                    break
        if guide:  # it reads programmes only for channels there are, so the listings are read again
            self.call('POST', '/api/epg/import/', {'id': guide})
            sleep(POLL_SEC)
            self.wait(f'/api/epg/sources/{guide}/', ('success',), sleep)
        return len(new)


def source_of(given: dict) -> dict:
    """The playlist and listings chosen from the list, or typed. Problem says what is not right."""
    if given.get('agree') is not True:
        raise Problem('Tick the box to say that you may use these channels')
    if given.get('source'):
        entry = next((entry for entry in sources() if entry['id'] == given['source']), None)
        if entry is None or given.get('area') not in entry['areas']:
            raise Problem('Choose a source and your nearest city')
        return {name: entry[name].format(area=quote(given['area'])) for name in ('playlist', 'guide')}
    found = {name: str(given.get(name) or '').strip() for name in ('playlist', 'guide', 'user', 'password')}
    for name in ('playlist', 'guide'):
        parts = urlsplit(found[name])
        web = parts.scheme in ('http', 'https') and parts.netloc
        if not web and (found[name] or name == 'playlist'):  # the listings may be left out
            raise Problem('Give addresses that start with http:// or https://')
    return found


class Job:
    """One long piece of work at a time, which the page asks about"""

    def __init__(self):
        self.lock = threading.Lock()
        self.state = {'running': False, 'doing': '', 'error': '', 'found': None, 'made': None}
        self.thread = None

    def status(self) -> dict:
        with self.lock:
            return dict(self.state)

    def start(self, doing: str, work, fresh: dict | None = None) -> dict:
        """work() gives what to add to the status. fresh: what of an earlier request no longer holds"""
        with self.lock:
            if self.state['running']:
                raise Problem('Dispatcharr is still busy with the last request')
            self.state = {**self.state, **(fresh or {}), 'running': True, 'doing': doing, 'error': ''}
            self.thread = threading.Thread(target=self._run, args=(work,), daemon=True)
        self.thread.start()
        return self.status()

    def _run(self, work) -> None:
        done = {}
        try:
            done = work()
        except Problem as err:
            done = {'error': str(err)}
        except Exception:  # the page must not wait for ever
            logger.exception('Setting Dispatcharr up failed')
            done = {'error': 'That did not work: see the log'}
        with self.lock:
            self.state.update(done, running=False)


job = Job()
