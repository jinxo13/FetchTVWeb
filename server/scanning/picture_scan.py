"""The channel scan of a Phoenix box: each channel is opened as it is broadcast, just long enough to see that it
arrives and what picture it sends (1080i, 720p...), which the box does not say.

It is channel_scan.ChannelScan (the thread, the progress and the saved results are its), with only the test of one
channel its own: a Fetch box can only be tested through a recording. Nothing is opened while anything is being
recorded or is about to be, as a stream takes a tuner, or one of the internet connections, a recording may need.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import requests

from scanning import channel_scan, channels, stream_check
from scanning.channels import NO_ANSWER, SCRAMBLED, WORKING, Result
from streaming import box_reader

logger = logging.getLogger(__name__)

MAX_BYTES = 12 * 1024 * 1024  # a picture is read long before this, or not at all
SECONDS_PER_CHANNEL = 6  # what one takes, more or less
AUDIO_ONLY = 'audio only'


def measure(url: str, seconds: float, arrived=lambda: None) -> stream_check.StreamCheck:
    """What the stream at `url` carries, read until its picture is known, or for `seconds` at most;
    `arrived` is called while it is still open, if it carries anything"""
    response, _ = box_reader.open_at(url, 0)
    aligner, check, read, started = stream_check.PacketAligner(), stream_check.StreamCheck(None), 0, time.monotonic()
    try:
        for chunk in box_reader.raw_chunks(response):
            check.feed(aligner.feed(chunk))
            read += len(chunk)
            if check.picture or (check.streams and not check.video):
                break
            if read >= MAX_BYTES or time.monotonic() - started >= seconds:
                break
        if check.streams:
            arrived()
    finally:
        response.close()
    return check


def judge(result: Result, check: stream_check.StreamCheck) -> None:
    result.video, result.audio, result.errors = check.video, check.audio, check.errors
    if check.picture:
        result.status = WORKING
        result.width, result.height = check.picture.width, check.picture.height
        result.interlaced = check.picture.interlaced
    elif check.streams and not check.video:
        result.status, result.detail = WORKING, AUDIO_ONLY  # a radio station
    elif check.packets and check.scrambled > check.packets // 2:
        result.status = SCRAMBLED
    else:
        result.status = WORKING if check.video else NO_ANSWER


class LiveScan(channel_scan.ChannelScan):
    """Tests channels by opening them; `client` is the phoenix.PhoenixClient"""

    def _begin(self, box) -> None:
        """No recordings are made, so there is nothing to listen for or tidy away"""

    def _end(self) -> None:
        """Nothing was started"""

    def _estimate(self, count: int, seconds: float) -> str:
        return f'about {max(1, round(count * SECONDS_PER_CHANNEL / 60))} minutes'

    def _wait_until_idle(self, box, seconds: float) -> None:
        reported = None
        while reason := self.client.busy_reason():
            self._status['waiting'] = reason
            if reason != reported:
                self.say(f'Waiting: {reason}')
                reported = reason
            self._pause(channel_scan.IDLE_POLL_SEC)
        self._status['waiting'] = ''

    def test(self, box, channel, result: Result, seconds: float) -> Result:
        url = self.client.live_url(int(channel.id))
        try:
            if url is None:
                raise box_reader.BoxReadError('the box no longer has the channel')
            judge(result, measure(url, seconds, lambda: self.client.note_reception(int(channel.id))))
        except (requests.RequestException, box_reader.BoxReadError) as error:
            logger.info('No answer from channel %s: %s', result.channel_id, error)
            result.status = NO_ANSWER
        return result


def take_old_results(path: Path, box_channels: dict, names: dict, settings: channels.ChannelSettings) -> None:
    """Moves the pictures measured before the two boxes shared one scan (pictures.json) into the scan's results"""
    if not box_channels or not path.exists():
        return
    try:
        old = json.loads(path.read_text(encoding='utf-8'))
        known = {r.channel_id for r in settings.results}
        taken = []
        for result in channels.listed(box_channels, names):
            found = old.get(result.channel_id)
            if not found or result.channel_id in known:
                continue
            result.status = WORKING
            if found.get('audio'):
                result.detail = AUDIO_ONLY
            else:
                result.width, result.height, result.interlaced = found['width'], found['height'], found['interlaced']
            taken.append(result)
        if taken:
            settings.set_results(settings.results + taken, complete=False)
        path.unlink()
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        logger.warning('Could not take the measured pictures from %s: %s', path, error)
