"""The channel scan: which of the box's channel ids work here.

Each id is tested with a short recording of the programme on now, which is then cancelled and deleted. The box
lists ids it cannot receive (other transmitters and regions): it refuses to record some, and others start but
never play. The scan only tests while nothing else is recording and no scheduled recording is about to start, so
a busy tuner is not mistaken for poor reception and the box's own recordings always get a tuner. It never cancels
or deletes a recording it did not make. A test recording left behind (the server stopped mid-test) is noted in
scan-state.json and removed at the next scan.

Works like FetchTV-PVR's scan, in a thread, for the web page.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import requests
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters

from scanning import channels
from scanning.channels import NO_DATA, NO_GUIDE, NO_SIGNAL, REFUSED, SCRAMBLED, WORKING, Result
from scanning.stream_check import PacketAligner, StreamCheck
from streaming import box_reader

logger = logging.getLogger(__name__)

DEFAULT_SECONDS = 20
MIN_SECONDS = 5
MAX_SECONDS = 120
MIN_BYTES_PER_SECOND = 50_000  # far below any real channel (about 0.4 Mb/s)
MIN_REMAINING_MS = 90_000  # a programme ending sooner is not used for a test
MAX_WAIT_FOR_NEXT_MS = 10 * 60_000  # longer than this until the next programme: not tested
IDLE_POLL_SEC = 10.0
SCHEDULE_MARGIN_MS = 3 * 60_000  # do not test when the box's own recording starts this soon
BOOK_TIMEOUT_SEC = 10.0
PLAYABLE_TIMEOUT_SEC = 15.0  # a new recording's URL returns 404 for a few seconds; one never recorded stays 404
STOP_TIMEOUT_SEC = 5.0
LOG_LINES = 200
BOOKED = (MessageTypeIn.RECORD_PROGRAM_SUCCESS, MessageTypeIn.RECORD_PROGRAM_START)
SUBSCRIBER = 'fetchtvweb-channel-scan'


def now_ms() -> int:
    return int(time.time() * 1000)


class Stopped(Exception):
    """The scan was asked to stop"""


class _Waiter:
    def __init__(self, predicate: Callable):
        self.predicate = predicate
        self.event = threading.Event()
        self.message = None



def active_ids(recordings) -> set[int]:
    """The ids of the recordings the box is making now. The box has been seen to list an empty entry (just after it
    restarted), which is skipped."""
    ids = set()
    for item in recordings.active or []:
        try:
            ids.add(int(item))
        except (TypeError, ValueError):
            continue
    return ids

class ChannelScan:
    """One scan at a time, run in a thread; status() says how it is going"""

    def __init__(self, client, settings: channels.ChannelSettings, data_dir: Path,
                 sleep: Callable[[float], None] = time.sleep, url_of: Callable[[str], str] = str):
        self.client = client
        self.settings = settings
        self.state_file = Path(data_dir) / 'scan-state.json'
        self._sleep = sleep
        self._url_of = url_of  # where the box really is, when the Settings page says so
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._waiters: list = []
        self._made: set = set()
        self._status = {'running': False, 'stopping': False, 'started': None, 'finished': None, 'seconds': 0,
                        'index': 0, 'total': 0, 'current': None, 'waiting': '', 'error': '', 'stopped': False}
        self._log: deque = deque(maxlen=LOG_LINES)

    # ---- control ----
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, box, seconds: float = DEFAULT_SECONDS, only: set | None = None) -> bool:
        """Start a scan of the box's channels (or of the ids in `only`); False if one is running"""
        with self._lock:
            if self.running:
                return False
            self._stop.clear()
            self._log.clear()
            self._made.clear()
            self._status.update(running=True, stopping=False, started=datetime.now().isoformat(timespec='seconds'),
                                finished=None, seconds=seconds, index=0, total=0, current=None, waiting='',
                                error='', stopped=False)
            self._thread = threading.Thread(target=self._run, args=(box, seconds, only), name='channel-scan',
                                            daemon=True)
            self._thread.start()
            return True

    def stop(self) -> bool:
        """Ask a running scan to stop: it removes its test recording first. False if none is running."""
        if not self.running:
            return False
        self._status['stopping'] = True
        self._stop.set()
        return True

    def join(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def status(self) -> dict:
        return dict(self._status, running=self.running, log=list(self._log))

    def say(self, text: str) -> None:
        logger.info('Channel scan: %s', text)
        self._log.append({'time': datetime.now().isoformat(timespec='seconds'), 'text': text})

    def _pause(self, seconds: float) -> None:
        """Wait, or stop the scan if it was asked to (raises Stopped)"""
        if self._sleep is time.sleep:
            stopped = self._stop.wait(seconds)
        else:
            self._sleep(seconds)
            stopped = self._stop.is_set()
        if stopped:
            raise Stopped()

    # ---- the run ----
    def _run(self, box, seconds: float, only: set | None) -> None:
        names = channels.region_names(self.client.epg_regions)
        results = []
        complete = False
        try:
            self._begin(box)
            to_test = channels.candidates(box.dvb_channels, only)
            self._status['total'] = len(to_test)
            self.say(f'Testing {len(to_test)} channel ids, {self._estimate(len(to_test), seconds)}.')
            for index, channel in enumerate(to_test, 1):
                result = channels.result_for(channel, names)
                self._status.update(index=index, current={'id': result.channel_id, 'number': result.number,
                                                          'name': result.name})
                self._wait_until_idle(box, seconds)
                self.test(box, channel, result, seconds)
                results.append(result)
                self.settings.set_results(self._merged(results), complete=False)
                self.say(f'[{index}/{len(to_test)}] {result.name} (no. {result.number}): {_found(result)}')
            complete = True
            self.say('Finished.')
        except Stopped:
            self._status['stopped'] = True
            self.say('Stopped. The results so far are kept; the test recording was removed.')
        except Exception as error:  # noqa: BLE001 - the page shows what went wrong
            logger.exception('The channel scan failed')
            self._status['error'] = str(error) or error.__class__.__name__
            self.say(f'The scan failed: {self._status["error"]}')
        finally:
            self._end()
            if results:
                self.settings.set_results(self._merged(results), complete=complete and not only)
            self._status.update(running=False, stopping=False, current=None, waiting='',
                                finished=datetime.now().isoformat(timespec='seconds'))

    # ---- what a test through a recording needs around it (picture_scan.LiveScan needs none of it) ----
    def _begin(self, box) -> None:
        self.client.add_subscriber(SUBSCRIBER, self._on_message)
        self._remove_leftover(box)

    def _end(self) -> None:
        self.client.remove_subscriber(SUBSCRIBER)

    def _estimate(self, count: int, seconds: float) -> str:
        return f'about {count * (seconds + 20) / 60:.0f} minutes'

    def _merged(self, results: list) -> list:
        """New results replace the earlier scan's for the same ids; the rest of the earlier scan is kept"""
        tested = {r.channel_id for r in results}
        return [r for r in self.settings.results if r.channel_id not in tested] + results

    # ---- waiting for the box to be idle ----
    def busy_reason(self, box, seconds: float) -> str | None:
        """Why a test should wait: another recording is running or about to start"""
        recordings = box.recordings
        active = [i for i in active_ids(recordings) if i not in self._made]
        if active:
            return f'{len(active)} recording(s) in progress'
        soon = now_ms() + seconds * 1000 + SCHEDULE_MARGIN_MS
        starting = [r for r in recordings.future.values()
                    if r.id not in self._made and r.record_start and now_ms() - 60_000 < r.record_start < soon]
        if starting:
            return f'a scheduled recording starts soon ({starting[0].name})'
        return None

    def _wait_until_idle(self, box, seconds: float) -> None:
        reported = None
        while True:
            box.refresh_future_recordings(BOOK_TIMEOUT_SEC)
            reason = self.busy_reason(box, seconds)
            self._status['waiting'] = reason or ''
            if reason is None:
                return
            if reason != reported:
                self.say(f'Waiting: {reason}')
                reported = reason
            self._pause(IDLE_POLL_SEC)

    # ---- one test ----
    def _programme(self, epg_id: int):
        """The programme on now with time left for a test, or the next one (waiting for it to start)"""
        programmes = sorted(self.client.get_epg(datetime.now()).get(str(epg_id), []), key=lambda p: p.start)
        now = now_ms()
        on_now = next((p for p in programmes if p.start <= now < p.end), None)
        if on_now is not None and on_now.end - now >= MIN_REMAINING_MS:
            return on_now
        following = next((p for p in programmes if p.start >= (on_now.end if on_now else now)), None)
        if following is None or following.start - now > MAX_WAIT_FOR_NEXT_MS:
            return None
        self._status['waiting'] = f'the next programme ({following.title}) to start'
        self._pause(max(0.0, (following.start - now) / 1000 + 2))
        self._status['waiting'] = ''
        return following

    def test(self, box, channel, result: Result, seconds: float) -> Result:
        programme = self._programme(result.epg_id)
        if programme is None:
            result.status = NO_GUIDE
            return result
        existing = self._existing(box, programme)
        if existing is not None:
            # the user's own recording of it: read it, and never cancel or delete it
            self._read(box, existing, channel.service_id, result, seconds)
            return result
        recording_id = self._book(box, channel, programme, result)
        if recording_id is None:
            return result
        try:
            self._read(box, recording_id, channel.service_id, result, seconds)
        finally:
            self._release(box, recording_id, str(programme.program_id))
        return result

    @staticmethod
    def _existing(box, programme) -> int | None:
        """A recording of the programme the box already has (the user's own, or still running)"""
        program_id = str(programme.program_id)
        active = active_ids(box.recordings)
        for recording in list(box.recordings.future.values()) + list(box.recordings.items.values()):
            if recording.id is None:
                continue  # the box has reported a recording without an id: it cannot be this one
            current = recording.id in box.recordings.future or int(recording.id) in active
            if str(recording.program_id) == program_id and not recording.pending_delete and current:
                return recording.id
        return None

    def _book(self, box, channel, programme, result: Result) -> int | None:
        program_id = str(programme.program_id)

        def answered(message) -> bool:
            if message.command == MessageTypeIn.RECORD_PROGRAM_FAILURE:
                return True
            return (message.command in BOOKED and message.group == MessageType.RECORDING
                    and isinstance(message.message, dict) and str(message.message.get('program_id')) == program_id)

        waiter = self._waiter(answered)
        try:
            box.record_program(RecordProgramParameters(channel_id=str(channel.id), program_id=program_id,
                                                       epg_program_id=programme.epg_program_id))
            waiter.event.wait(BOOK_TIMEOUT_SEC)
        finally:
            self._waiters.remove(waiter)
        reply = waiter.message
        if reply is not None and reply.command == MessageTypeIn.RECORD_PROGRAM_FAILURE:
            result.status, result.detail = REFUSED, f'The box refused to record {programme.title}'
            return None
        recording_id = reply.message.get('id') if reply is not None else None
        if recording_id is None:
            # no confirmation, or one without an id: look for it in the box's list
            box.refresh_future_recordings(BOOK_TIMEOUT_SEC)
            recording_id = next((r.id for r in box.recordings.future.values() if str(r.program_id) == program_id),
                                None)
            if recording_id is None:
                result.status, result.detail = REFUSED, 'The box did not confirm the test recording'
                return None
        self._made.add(int(recording_id))
        self._note(recording_id, program_id)
        return int(recording_id)

    def _url(self, box, recording_id: int) -> str | None:
        deadline = time.monotonic() + STOP_TIMEOUT_SEC
        while True:
            recording = box.recordings.items.get(recording_id) or box.recordings.future.get(recording_id)
            if recording is not None and recording.dlna_url:
                return self._url_of(recording.dlna_url + '.mpg')
            if time.monotonic() > deadline:
                return None
            self._pause(0.5)

    def _wait_playable(self, url: str) -> bool:
        deadline = time.monotonic() + PLAYABLE_TIMEOUT_SEC
        while time.monotonic() < deadline:
            try:
                with requests.get(url, stream=True, timeout=10) as response:
                    if response.status_code != 404:
                        return True
            except requests.RequestException as error:
                logger.debug('Waiting for %s: %s', url, error)
            self._pause(1)
        return False

    def _read(self, box, recording_id: int, service_id, result: Result, seconds: float) -> None:
        url = self._url(box, recording_id)
        if url is None or not self._wait_playable(url):
            result.status = NO_SIGNAL
            return
        check, aligner = StreamCheck(service_id), PacketAligner()
        received, started = 0, time.monotonic()
        while time.monotonic() - started < seconds:
            try:
                for chunk in box_reader.read_from(url, received):
                    received += len(chunk)
                    check.feed(aligner.feed(chunk))
                    if time.monotonic() - started >= seconds or self._stop.is_set():
                        break
            except (box_reader.BoxReadError, requests.RequestException) as error:
                logger.debug('Reading %s at %d: %s', url, received, error)
            self._pause(0.5)  # the end of the file so far: let it grow
        judge(result, check, received, time.monotonic() - started)

    def _release(self, box, recording_id: int, program_id: str) -> None:
        """Cancel and delete a test recording this scan made"""
        if int(recording_id) not in self._made:
            return
        box.cancel_recording(program_id)
        deadline = time.monotonic() + STOP_TIMEOUT_SEC
        while int(recording_id) in active_ids(box.recordings) and time.monotonic() < deadline:
            time.sleep(0.5)
        box.delete_recordings([int(recording_id)])
        self._note(None, None)

    # ---- a test recording left behind ----
    def _note(self, recording_id, program_id) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        data = {'recording_id': recording_id, 'program_id': program_id} if recording_id is not None else {}
        self.state_file.write_text(json.dumps(data) + '\n', encoding='utf-8')

    def _remove_leftover(self, box) -> None:
        try:
            data = json.loads(self.state_file.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        recording_id, program_id = data.get('recording_id'), data.get('program_id')
        if recording_id is None:
            return
        known = recording_id in box.recordings.items or recording_id in box.recordings.future
        if known:
            self.say(f'Removing the test recording {recording_id} left by an earlier scan')
            self._made.add(int(recording_id))
            self._release(box, int(recording_id), str(program_id))
        else:
            self._note(None, None)

    # ---- messages from the box (on pyfetchtv's thread) ----
    def _waiter(self, predicate) -> _Waiter:
        waiter = _Waiter(predicate)
        self._waiters.append(waiter)
        return waiter

    def _on_message(self, message) -> None:
        for waiter in self._waiters.copy():  # a copy: the scan adds and removes them meanwhile
            if not waiter.event.is_set() and waiter.predicate(message):
                waiter.message = message
                waiter.event.set()


def _found(result: Result) -> str:
    """What a test found, for the scan's log"""
    if not result.working:
        return result.status
    rate = f'{result.megabits} Mb/s' if result.megabits else ''  # not measured by a test as broadcast
    return ', '.join(filter(None, [result.status, result.video, result.picture, rate, result.detail]))


def judge(result: Result, check: StreamCheck, received: int, seconds: float) -> None:
    result.seconds = round(seconds, 1)
    result.megabits = round(received * 8 / seconds / 1e6, 2) if seconds else 0.0
    result.errors = check.errors
    result.video, result.audio = check.video, check.audio
    if check.picture:
        result.width, result.height = check.picture.width, check.picture.height
        result.interlaced = check.picture.interlaced
    if received < MIN_BYTES_PER_SECOND * seconds or not check.packets:
        result.status = NO_DATA
    elif check.scrambled > check.packets // 2:
        result.status = SCRAMBLED
    else:
        result.status = WORKING
        result.detail = (f'{check.transport_errors} transport and {check.continuity_errors} continuity errors'
                         if check.errors else 'clean')
