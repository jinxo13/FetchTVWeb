"""The picture each channel of a Phoenix box actually sends (1080i, 720p...), which the box does not say. Each
channel is opened just long enough to read it, one at a time, and only while nothing is being recorded or is about
to be: a stream takes a tuner, or one of the internet connections, that a recording may need."""
import json
import logging
import threading
import time
from pathlib import Path
from typing import Callable, Optional

import requests

import box_reader
import stream_check

logger = logging.getLogger(__name__)

MAX_BYTES = 12 * 1024 * 1024  # a picture is read long before this, or not at all
MAX_SEC = 20
AUDIO_ONLY = 'audio'  # what measure() finds on a radio station
WAIT_SEC = 10  # between looks at whether the box is still busy


def measure(url: str):
    """The picture of the stream at `url`, AUDIO_ONLY if it has no video, or None if none can be read"""
    response, _ = box_reader.open_at(url, 0)
    aligner, check, read, started = stream_check.PacketAligner(), stream_check.StreamCheck(None), 0, time.monotonic()
    try:
        for chunk in box_reader.raw_chunks(response):
            check.feed(aligner.feed(chunk))
            read += len(chunk)
            if check.streams and not check.video:
                return AUDIO_ONLY
            if check.picture or read >= MAX_BYTES or time.monotonic() - started >= MAX_SEC:
                break
    finally:
        response.close()
    return check.picture


class PictureScan:
    """Measures channels in the background, and keeps what it found in `path`"""

    def __init__(self, path: Path, url_of: Callable, busy: Callable[[], str], measure_url: Callable = measure):
        self.path = Path(path)
        self._url_of = url_of  # a channel's id: where to read it, or None
        self._busy = busy  # why nothing should be opened just now, '' if it may
        self._measure = measure_url
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._status = {'running': False, 'index': 0, 'total': 0, 'waiting': ''}
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            saved = {}
        except (OSError, ValueError) as err:
            logger.warning('Ignoring %s: %s', self.path, err)
            saved = {}
        self.results: dict = saved if isinstance(saved, dict) else {}

    def status(self) -> dict:
        with self._lock:
            return dict(self._status, measured=len(self.results))

    def start(self, channel_ids: list) -> bool:
        """Measures those of `channel_ids` not yet measured; all of them again if none are left. False if running."""
        with self._lock:
            if self._status['running']:
                return False
            wanted = [c for c in channel_ids if c not in self.results] or list(channel_ids)
            self._status = {'running': True, 'index': 0, 'total': len(wanted), 'waiting': ''}
            self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(wanted, self._stop), name='picture-scan', daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout: float = 30) -> None:
        if self._thread:
            self._thread.join(timeout)

    def _set(self, **values) -> None:
        with self._lock:
            self._status.update(values)

    def _run(self, wanted: list, stop: threading.Event) -> None:
        try:
            for index, channel_id in enumerate(wanted, 1):
                while not stop.is_set() and (reason := self._busy()):
                    self._set(waiting=reason)
                    stop.wait(WAIT_SEC)
                if stop.is_set():
                    break
                self._set(index=index, waiting='')
                self._one(channel_id)
        finally:
            self._set(running=False, waiting='')

    def _one(self, channel_id: str) -> None:
        url = self._url_of(channel_id)
        if url is None:
            return
        try:
            picture = self._measure(url)
        except (requests.RequestException, box_reader.BoxReadError) as err:
            logger.info('No picture from channel %s: %s', channel_id, err)
            return
        if not picture:
            return
        with self._lock:
            self.results[channel_id] = {'audio': True} if picture == AUDIO_ONLY else \
                {'width': picture.width, 'height': picture.height, 'interlaced': picture.interlaced}
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temporary = self.path.with_suffix('.tmp')
                temporary.write_text(json.dumps(self.results), encoding='utf-8')
                temporary.replace(self.path)
            except OSError as err:
                logger.warning('Could not save %s: %s', self.path, err)
