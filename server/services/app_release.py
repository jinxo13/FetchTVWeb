"""Whether a newer release of this app is out."""
from __future__ import annotations

import re
import threading
import time

from services import github_release

REPOSITORY = 'jinxo13/FetchTVWeb'
PAGE = github_release.page(REPOSITORY)
CHECK_SEC = 6 * 3600  # how long an answer stands
RETRY_SEC = 15 * 60  # and how long GitHub is left alone when it had none


def numbers(version: str) -> tuple | None:
    """(2, 1, 0) for 2.1.0, v2.1.0 or 2.1.0-3-gabc1234 (three commits after it)"""
    found = re.match(r'v?(\d+)\.(\d+)\.(\d+)(?=-|$)', version)
    return tuple(int(part) for part in found.groups()) if found else None


class ReleaseCheck:
    """Asks GitHub when a page wants to know, and keeps the answer for a while"""

    def __init__(self, installed: str, clock=time.monotonic):
        self.installed = numbers(installed)
        self.clock = clock
        self._lock = threading.Lock()
        self._latest = None
        self._due = None

    def _newest(self) -> tuple | None:
        with self._lock:  # pages opened together ask once
            if self._due is None or self.clock() >= self._due:
                found = numbers(str(github_release.newest(REPOSITORY).get('tag_name', '')))
                self._latest = found or self._latest
                self._due = self.clock() + (CHECK_SEC if found else RETRY_SEC)
            return self._latest

    def answer(self) -> dict:
        """{latest, url, update}, or {} while either version is not known"""
        latest = self._newest() if self.installed else None
        if not latest:
            return {}
        return {'latest': '.'.join(map(str, latest)), 'url': PAGE, 'update': latest > self.installed}
