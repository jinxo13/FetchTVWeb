"""Programme pictures from EPG-Art-Enhancer (https://github.com/jinxo13/epg-art-enhancer).

EPG-Art-Enhancer looks titles up on TMDB and serves their pictures at /artwork/poster and /artwork/landscape. This
server passes them on, so the browser needs neither the enhancer's address nor a way to reach it, and an HTTPS page does
not load pictures over plain HTTP. When the enhancer does not answer, it is not asked again for a while, so pages stay
quick while it is off.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import dataclass
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

KINDS = ('poster', 'landscape', 'still')  # 'still' is a picture from an episode
TIMEOUT_SEC = (2, 15)  # connecting, then each read: a first lookup waits for TMDB
GUIDE_TIMEOUT_SEC = (2, 90)  # a newly chosen guide is downloaded before the enhancer answers
RETRY_SEC = 60  # after the enhancer failed to answer, do not ask it again for this long
MAX_BYTES = 5 * 1024 * 1024
MAX_DETAILS_BYTES = 64 * 1024
IMAGE_TYPES = ('image/jpeg', 'image/png', 'image/webp')
CACHE_CONTROL = 'max-age=86400'


@dataclass(frozen=True)
class Picture:
    body: bytes
    content_type: str


class EnhancerArtwork:
    """Asks an EPG-Art-Enhancer at base_url for programme pictures"""

    token = ''  # SETUP_TOKEN: what lets the Setup page change the enhancer's settings

    def __init__(self, base_url: str, get=requests.get, clock=time.monotonic, post=requests.post, token: str = ''):
        self.base_url = base_url.rstrip('/')
        self.token = token
        self._get = get
        self._post = post
        self._clock = clock
        self._lock = threading.Lock()
        self._down_until = 0.0

    @staticmethod
    def from_setting(value: str | None, token: str | None = None) -> EnhancerArtwork | None:
        """The enhancer named by EPG_ART_ENHANCER_URL, or None when it is not set (or is not an http(s) address)"""
        value = (value or '').strip()
        if not value:
            return None
        if urlsplit(value).scheme not in ('http', 'https') or not urlsplit(value).netloc:
            logger.error('EPG_ART_ENHANCER_URL is not an http(s) address, so there are no programme pictures')
            return None
        return EnhancerArtwork(value, token=(token or '').strip())

    def picture(self, kind: str, title: str, episode: dict | None = None) -> Picture | None:
        """The picture of a title ('poster' or 'landscape'), or with an episode's numbers, title and description its
        'still'; None when there is none or the enhancer is unavailable"""
        title = (title or '').strip()
        if kind not in KINDS or not title or self._resting():
            return None
        try:
            with self._get(f'{self.base_url}/artwork/{kind}', params={'title': title, **(episode or {})},
                           timeout=TIMEOUT_SEC, stream=True) as answer:
                if answer.status_code == 404:
                    return None  # no picture for this title, or the enhancer has no TMDB key
                if answer.status_code != 200:
                    raise requests.HTTPError(f'answered {answer.status_code}')
                content_type = answer.headers.get('Content-Type', '').split(';')[0].strip().lower()
                if content_type not in IMAGE_TYPES:
                    raise requests.HTTPError(f'sent {content_type or "no type"}, not a picture')
                body = self._read(answer)
        except OSError as err:  # requests' own errors are OSErrors too
            self._rest(err)
            return None
        return Picture(body, content_type) if body else None

    def details(self, title: str, episode: dict | None = None) -> dict | None:
        """What TMDB says about a title's show or movie (EPG-Art-Enhancer's /artwork/details), or None when there is
        nothing or the enhancer is unavailable. With an episode's numbers, title and description, a server that can tell
        also gives the episode's own page (episode_link)."""
        title = (title or '').strip()
        if not title or self._resting():
            return None
        try:
            with self._get(f'{self.base_url}/artwork/details', params={'title': title, **(episode or {})},
                           timeout=TIMEOUT_SEC, stream=True) as answer:
                if answer.status_code == 404:
                    return None  # no match, or an enhancer without TMDB or too old to have details
                if answer.status_code != 200:
                    raise requests.HTTPError(f'answered {answer.status_code}')
                body = self._read(answer, MAX_DETAILS_BYTES)
            details = json.loads(body) if body else None
        except OSError as err:  # requests' own errors are OSErrors too
            self._rest(err)
            return None
        except ValueError:
            logger.warning('EPG-Art-Enhancer sent details of %s that are not JSON', title)
            return None
        return details if isinstance(details, dict) else None

    def matches(self, title: str, query: str) -> list | None:
        """TMDB's shows and movies for `query`, from which the right one for `title` can be chosen; None when the
        enhancer cannot say"""
        try:
            with self._get(f'{self.base_url}/artwork/search.json', params={'title': title, 'q': query},
                           timeout=TIMEOUT_SEC, stream=True) as answer:
                if answer.status_code != 200:
                    logger.warning('EPG-Art-Enhancer could not search TMDB: it answered %s', answer.status_code)
                    return None
                body = self._read(answer, MAX_DETAILS_BYTES)
            results = json.loads(body)['results'] if body else None
        except (OSError, ValueError, KeyError, TypeError) as err:
            logger.warning('EPG-Art-Enhancer could not search TMDB: %s', err)
            return None
        return results if isinstance(results, list) else None

    def choose(self, title: str, action: str, reference: str = '') -> bool:
        """Keeps a title's match on the enhancer: 'set' to a TMDB show or movie, or back to 'automatic'"""
        try:
            answer = self._post(f'{self.base_url}/artwork', data={'title': title, 'action': action,
                                                                 'reference': reference},
                                timeout=TIMEOUT_SEC, allow_redirects=False)
        except OSError as err:
            logger.warning('EPG-Art-Enhancer did not take the match: %s', err)
            return False
        if answer.status_code != 303:  # it sends the browser back to its page when the change is made
            logger.warning('EPG-Art-Enhancer did not take the match: it answered %s', answer.status_code)
            return False
        return True

    def person(self, person: int) -> str:
        """An actor's IMDb page, as the enhancer knows it; TMDB's page of them when it cannot say"""
        try:
            with self._get(f'{self.base_url}/artwork/person', params={'id': person}, timeout=TIMEOUT_SEC,
                           stream=True) as answer:
                body = self._read(answer, MAX_DETAILS_BYTES) if answer.status_code == 200 else None
            link = str(json.loads(body)['link']) if body else ''
        except (OSError, ValueError, KeyError, TypeError) as err:
            logger.warning('EPG-Art-Enhancer could not say where to read about an actor: %s', err)
            link = ''
        if link.startswith(('https://www.imdb.com/name/', 'https://www.themoviedb.org/person/')):
            return link
        return f'https://www.themoviedb.org/person/{person}'

    def guide(self) -> dict | None:
        """The TV guide the enhancer builds on ('' for none yet) and those it offers; None when it cannot say, as
        when it is off or too old to have a choice"""
        try:
            with self._get(f'{self.base_url}/guide.json', timeout=TIMEOUT_SEC, stream=True, **self._auth()) as answer:
                body = self._read(answer, MAX_DETAILS_BYTES) if answer.status_code == 200 else None
            found = json.loads(body) if body else None
        except (OSError, ValueError) as err:
            logger.warning('EPG-Art-Enhancer could not say which guide it uses: %s', err)
            return None
        return found if isinstance(found, dict) else None

    def guide_built(self) -> bool | None:
        """Whether the TV guide is ready to be read; None when that cannot be told"""
        try:
            with self._get(f'{self.base_url}/guide.xml', timeout=TIMEOUT_SEC, stream=True) as answer:
                return {200: True, 503: False}.get(answer.status_code)  # the guide itself is not read
        except OSError as err:
            logger.warning('EPG-Art-Enhancer did not give its guide: %s', err)
            return None

    def has_artwork(self) -> bool | None:
        """Whether the enhancer has a TMDB key, which it needs for pictures; None when it does not answer, or cannot say
        as it has a guide it has yet to build"""
        try:
            with self._get(f'{self.base_url}/health', timeout=TIMEOUT_SEC, stream=True) as answer:
                found = json.loads(self._read(answer, MAX_DETAILS_BYTES) or b'null')
        except (OSError, ValueError) as err:
            logger.warning('EPG-Art-Enhancer could not say whether it has pictures: %s', err)
            return None
        if not isinstance(found, dict):
            return None
        if 'artwork' in found:  # a newer enhancer says so
            return bool(found['artwork'])
        if 'artwork_titles' in found:
            return True
        return False if 'built' in found or found.get('guide') is False else None

    def choose_guide(self, choice: dict) -> dict:
        """Has the enhancer build on another guide. Gives what guide() does, or why not as 'error'."""
        try:
            answer = self._post(f'{self.base_url}/guide.json', json=choice, timeout=GUIDE_TIMEOUT_SEC,
                                allow_redirects=False)
            found = answer.json()
        except (OSError, ValueError) as err:
            logger.warning('EPG-Art-Enhancer did not take the guide: %s', err)
            found = None
        if isinstance(found, dict) and (answer.status_code == 200 or found.get('error')):
            return found
        return {'error': 'EPG-Art-Enhancer did not answer'}

    def set_key(self, key: str) -> str:
        """Gives the enhancer a TMDB key: '' once it is in use, else why not"""
        try:
            answer = self._post(f'{self.base_url}/setup/tmdb.json', json={'key': key}, timeout=TIMEOUT_SEC,
                                allow_redirects=False, **self._auth())
            if answer.status_code == 200:
                return ''
            if answer.status_code == 404:
                return 'This EPG-Art-Enhancer cannot take a key: update it, and give it the same SETUP_TOKEN'
            if answer.status_code == 401:
                return 'EPG-Art-Enhancer has another SETUP_TOKEN: run ./setup.sh, then ./restart.sh'
            return str(answer.json()['error'])
        except (OSError, ValueError, KeyError, TypeError) as err:
            logger.warning('EPG-Art-Enhancer did not take the key: %s', type(err).__name__)
            return 'EPG-Art-Enhancer did not answer'

    def _auth(self) -> dict:
        return {'headers': {'Authorization': f'Bearer {self.token}'}} if self.token else {}

    @staticmethod
    def _read(answer, limit: int = MAX_BYTES) -> bytes | None:
        body = bytearray()
        for chunk in answer.iter_content(64 * 1024):
            body += chunk
            if len(body) > limit:
                logger.warning('An answer from EPG-Art-Enhancer is over %d bytes: not used', limit)
                return None
        return bytes(body)

    def _resting(self) -> bool:
        with self._lock:
            return self._clock() < self._down_until

    def _rest(self, err: Exception) -> None:
        with self._lock:
            self._down_until = self._clock() + RETRY_SEC
        logger.warning('EPG-Art-Enhancer did not give a picture (%s): not asking again for %d seconds', err, RETRY_SEC)
