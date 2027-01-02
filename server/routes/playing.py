"""Watching: recordings and live channels, in the browser or a player of your own."""
import functools
import math
import shutil
import time
from pathlib import Path
from urllib.parse import urlencode

import requests
from flask import Blueprint, Response, request, stream_with_context

import config
import replies
import security
import state
from services import channel_logos
from storage import positions
from streaming import box_reader, ffmpeg, keyframes
from streaming.box_reader import BoxReadError
from streaming.live_buffer import LiveBuffer

bp = Blueprint('playing', __name__)

def _file_url(recording) -> str:
    """Where to read a recording's file from"""
    return state.backend.file_url(recording)


def _box_url(url: str) -> str:
    return state.backend.moved(url)


def _recording_arg():
    """The recording named by terminal_id and recording_id, or an error response"""
    terminal_id = request.args.get('terminal_id', default='')
    recording_id = request.args.get('recording_id', default='')
    if not recording_id or not terminal_id:
        return None, replies.error_response('recording_id and terminal_id are mandatory parameters', 400)
    return _recording(terminal_id, recording_id)


def _recording(terminal_id: str, recording_id: str):
    """A box's recording, or an error response"""
    box = state.backend.get_box(terminal_id)
    if not box:
        return None, replies.error_response(replies.NO_SUCH_BOX, 422)
    if not recording_id.isdigit():
        return None, replies.error_response('recording_id must be a number', 400)
    recording = box.recordings.items.get(int(recording_id))
    if not recording:
        return None, replies.error_response('Recording not found', 422)
    return recording, None


KEYFRAME_LEAD_SEC = 1.0  # about half the usual time between keyframes


@bp.get("/stream_info")
def stream_info():
    """How long a recording is and whether it can be played from any point, and a link to play it with
    (which also works for a cast device). A recording that is still being made plays from the start."""
    recording, error = _recording_arg()
    if error:
        return error
    try:
        timeline = box_reader.timeline(_file_url(recording))
    except (requests.RequestException, BoxReadError) as err:
        config.logger.warning(replies.COULD_NOT_READ, _file_url(recording), err)
        return replies.error_response(replies.CANNOT_READ_BOX, 502)
    return replies.valid_response({
        'url': security.signed_stream_url(request.args['terminal_id'], request.args['recording_id']),
        # the recording straight from the box, for a player of its own such as VLC: on the home network only, no
        # login and no expiry; .mpg plays one that is still being recorded too (see __file_url)
        # a Phoenix box asks for a login, so there the link is the app's own
        'box_url': request.host_url + security.signed_stream_url(
            request.args['terminal_id'], request.args['recording_id'], 'ts')
        if isinstance(_file_url(recording), box_reader.LoginUrl) else _file_url(recording),
        'duration': round(timeline.duration, 1) if timeline else None,
        'seekable': timeline is not None,
        'breaks': _ad_breaks(recording),
        'resume': positions.get(_positions_file(), _position_key(
            request.args['terminal_id'], request.args['recording_id'])),
    })


@bp.get("/positions")
def played_positions():
    """What has been played, the latest first, and how far"""
    played = []
    for key, entry in positions.played(_positions_file()):
        terminal_id, _, recording_id = key.partition('/')
        played.append({'terminal_id': terminal_id, 'recording_id': recording_id, 'position': entry['position'],
                       'duration': entry.get('duration'), 'hidden': bool(entry.get('hidden'))})
    return replies.valid_response({'played': played})


def _positions_file() -> Path:
    return state.DATA_DIR / 'positions.json'


def _position_key(terminal_id: str, recording_id: str) -> str:
    return f"{terminal_id}/{recording_id}"


@bp.put("/boxes/<terminal_id>/recordings/<recording_id>/position")
def save_position(terminal_id: str, recording_id: str):
    """How far a recording has been watched"""
    _, error = _recording(terminal_id, recording_id)
    if error:
        return error
    try:
        position, duration = map(float, replies.sent('position', 'duration'))
    except ValueError:
        position = duration = math.nan
    if not (math.isfinite(position) and math.isfinite(duration) and position >= 0):
        return replies.error_response('position and duration must be numbers of seconds', 400)
    try:
        positions.save(_positions_file(), _position_key(terminal_id, recording_id), position, duration)
    except OSError as err:
        config.logger.warning('Could not save %s: %s', _positions_file(), err)
        return replies.error_response('The position could not be saved', 500)
    return replies.valid_response({})


@bp.delete("/boxes/<terminal_id>/recordings/<recording_id>/played")
def unlist_played(terminal_id: str, recording_id: str):
    """Takes a recording off Last played"""
    _, error = _recording(terminal_id, recording_id)
    if error:
        return error
    try:
        positions.unlist(_positions_file(), _position_key(terminal_id, recording_id))
    except OSError as err:
        config.logger.warning('Could not save %s: %s', _positions_file(), err)
        return replies.error_response('The list could not be saved', 500)
    return replies.valid_response({})


def _ad_breaks(recording):
    """The advertisement breaks in a recording as [start, end] in seconds, from the marker file Comskip made for
    it (DATA_DIR/adbreaks/<recording id>.edl), if there is one. A line is "start end type"."""
    path = state.DATA_DIR / 'adbreaks' / f'{int(recording.id)}.edl'
    try:
        lines = path.read_text(encoding='utf-8', errors='replace').splitlines()
    except FileNotFoundError:
        return []
    except OSError as err:
        config.logger.warning('Could not read %s: %s', path, err)
        return []
    breaks = []
    for line in lines:
        try:
            start, end = (float(value) for value in line.split()[:2])
        except ValueError:
            continue
        if math.isfinite(end) and 0 <= start <= end - config.MIN_AD_BREAK_SEC:
            breaks.append([start, end])
    return sorted(breaks)


def _start_arg():
    """The start= time in seconds (0 if not given), or None if it is not a valid time"""
    try:
        start = float(request.args.get('start', '0') or 0)
    except ValueError:
        return None
    return start if math.isfinite(start) and start >= 0 else None


@bp.get("/stream")
def stream():
    """Play a recording in a browser, from the start or from start= seconds into it. A recording that
    is still being recorded can be played too (from the start), which is how live TV works: record the
    current program and watch the recording."""
    recording, error = _recording_arg()
    if error:
        return error
    start = _start_arg()
    if start is None:
        return replies.error_response('start must be a number of seconds', 400)
    if not shutil.which(config.FFMPEG):
        return replies.error_response('Watching in the browser needs ffmpeg, which is not installed', 501)
    if not state.stream_slots.acquire(timeout=config.STREAM_WAIT_SEC):
        return replies.error_response(replies.TOO_MANY_STREAMS, 429)
    release = ffmpeg.release_once(state.stream_slots.release)
    try:
        chosen = ffmpeg.probe_streams(_file_url(recording))
        if not chosen:
            # Typical for a recording that has only just started: the box has no data to show yet
            release()
            return replies.error_response('The recording cannot be read from the box yet', 502)
        offset = 0
        if start:
            timeline = box_reader.timeline(_file_url(recording))
            # a little early, as the picture waits for a keyframe: then it begins at about the time asked for
            offset = timeline.offset_for(start - KEYFRAME_LEAD_SEC) if timeline else 0
        _, source = box_reader.open_recording(_file_url(recording), offset)
        source = keyframes.from_keyframe(source)
        command = ffmpeg.ffmpeg_command(chosen)
        response = Response(stream_with_context(ffmpeg.run_ffmpeg(command, release, source)), mimetype='video/mp4')
    except (requests.RequestException, BoxReadError) as err:
        release()
        config.logger.warning(replies.COULD_NOT_READ, _file_url(recording), err)
        return replies.error_response(replies.CANNOT_READ_BOX, 502)
    except BaseException:
        release()
        raise
    # A generator that was never started cannot release the slot itself
    response.call_on_close(release)
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.get("/logo")
def logo():
    """A Phoenix box's channel logo: the box asks for a login, so it comes through the app. Dispatcharr's is used for
    a channel the box has none of."""
    channel_id = replies.int_arg('channel_id')
    picture = state.backend.logo(channel_id) or channel_logos.find(state.backend.channel_name(channel_id))
    if not picture:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    return Response(picture[0], mimetype=picture[1], headers={
        'Cache-Control': 'private, max-age=86400', 'X-Content-Type-Options': 'nosniff',
        # nothing in a picture may run, even opened on its own
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


def _live_channel():
    """(address of the channel named by channel_id, None), or (None, an error response)"""
    channel_id = replies.int_arg('channel_id')
    url = None if channel_id is None else state.backend.live_url(channel_id)
    if url is None:
        return None, replies.error_response('No such channel to watch live', 422)
    return url, None


def _live_link(path: str) -> str:
    """A link to the channel named by channel_id that needs no login"""
    channel_id = request.args['channel_id']
    terminal_id = state.backend.terminal_id
    expires = int(time.time()) + config.STREAM_TOKEN_SEC
    return path + '?' + urlencode({'terminal_id': terminal_id, 'channel_id': channel_id, 'expires': expires,
                                   'token': security.stream_token(terminal_id, 'live-' + channel_id, expires)})


@bp.get("/live_info")
def live_info():
    """A link to watch a channel with, which also works for a cast device"""
    _, error = _live_channel()
    if error:
        return error
    return replies.valid_response({'url': _live_link('live'), 'source': _channel_source()})


def _channel_source():
    box = replies.first_box()
    return state.backend.sources(box).get(request.args['channel_id']) if box else None


def _open_live(url: str):
    """Phoenix may disconnect while a previous viewer's tuner is being released. Retry once before sending data."""
    try:
        return box_reader.open_at(url, 0)[0]
    except requests.ConnectionError:
        time.sleep(1)
        return box_reader.open_at(url, 0)[0]


def _live_error():
    box = replies.first_box()
    channel = request.args.get('channel_id')
    source = state.backend.sources(box).get(channel) if box else None
    if source == 'Aerial':
        box.is_alive()  # Refresh Phoenix's shared tuner slots after the failed tune.
        tuners = box.tuners or {}
        if tuners.get('total') and tuners.get('in_use') == tuners['total']:
            response = replies.error_response(
                'All shared aerial tuners appear busy. Try IPTV or wait for a tuner to become free.', 503)
            response.headers['Retry-After'] = '5'
            return response
        return replies.error_response('The aerial channel did not start. Check reception and tuner availability.', 502)
    if source == 'IPTV':
        return replies.error_response('The IPTV channel did not start. Check its source and try again.', 502)
    return replies.error_response('The channel did not start. Check its source and tuner availability.', 502)


def _live_source(url: str):
    """Probe a short sample first. Keep reading the same connection if we still need video or audio details."""
    response = _open_live(url)
    chunks = box_reader.raw_chunks(response)
    start = bytearray()
    chosen = None
    try:
        for chunk in chunks:
            previous = len(start)
            start += chunk
            if len(start) >= config.PROBE_SIZE:
                break
            if previous < 512 * 1024 <= len(start):
                sample = ffmpeg.probe_streams(url, bytes(start))
                if sample and sample.get('height') and sample.get('audio') is not None and sample.get('codec'):
                    chosen = sample
                    break
        if start and not chosen:
            chosen = ffmpeg.probe_streams(url, bytes(start))
    except BaseException:
        response.close()
        raise

    def everything():
        try:
            yield bytes(start)
            yield from chunks
        finally:
            response.close()
    return response, chosen, everything()


@bp.get("/live")
def live():
    """Watch a channel of a Phoenix box as it is broadcast"""
    url, error = _live_channel()
    if error:
        return error
    if not shutil.which(config.FFMPEG):
        return replies.error_response('Watching in the browser needs ffmpeg, which is not installed', 501)
    if not state.stream_slots.acquire(timeout=config.STREAM_WAIT_SEC):
        return replies.error_response(replies.TOO_MANY_STREAMS, 429)
    release = ffmpeg.release_once(state.stream_slots.release)
    try:
        opened, chosen, source = _live_source(url)
        if not chosen:
            opened.close()
            release()
            return _live_error()
        held = LiveBuffer(config.LIVE_BUFFER_BYTES) if config.LIVE_BUFFER_BYTES else None
        command = ffmpeg.ffmpeg_command(chosen, live=True, aerial=_channel_source() == 'Aerial')
        converted = ffmpeg.run_ffmpeg(command, release, source, held)
        response = Response(stream_with_context(converted),
                            mimetype='video/mp4')
    except (requests.RequestException, BoxReadError) as err:
        release()
        config.logger.warning(replies.COULD_NOT_READ, url, err)
        return _live_error()
    except BaseException:
        release()
        raise
    response.call_on_close(release)
    response.call_on_close(opened.close)
    response.headers['Cache-Control'] = 'no-store'
    return response


def direct_stream(view):
    """Holds one of the MAX_DIRECT_STREAMS slots for as long as the route's answer is being sent"""
    @functools.wraps(view)
    def limited():
        # a player that seeks asks again before the server notices that it dropped the last answer
        if not state.direct_slots.acquire(timeout=config.STREAM_WAIT_SEC):
            return replies.error_response(replies.TOO_MANY_STREAMS, 429)
        release = ffmpeg.release_once(state.direct_slots.release)
        try:
            response = view()
        except BaseException:
            release()
            raise
        response.call_on_close(release)
        return response
    return limited


@bp.get("/live.m3u")
def live_playlist():
    """A playlist that opens a channel in the computer's own player, as /play.m3u does a recording"""
    _, error = _live_channel()
    if error:
        return error
    return _playlist_response(state.backend.channel_name(replies.int_arg('channel_id')), _live_link('live_ts'))


@bp.get("/live_ts")
@direct_stream
def live_ts():
    """A channel's transport stream as the box broadcasts it, not converted, for a player of its own"""
    url, error = _live_channel()
    if error:
        return error
    try:
        opened = _open_live(url)
    except (requests.RequestException, BoxReadError) as err:
        config.logger.warning(replies.COULD_NOT_READ, url, err)
        return _live_error()
    response = Response(stream_with_context(box_reader.raw_chunks(opened)), content_type=config.TS_TYPE)
    response.call_on_close(opened.close)
    response.headers['Accept-Ranges'] = 'none'
    response.headers['Cache-Control'] = 'no-store'
    return response


def _recording_title(recording) -> str:
    title = str(recording.name)
    if recording.episode:
        title += f" - S{recording.season}E{recording.episode}"
    elif recording.season:
        title += f" ({recording.season})"
    if recording.episode_title:
        title += f" - {recording.episode_title}"
    return title


def _playlist_response(title: str, link: str):
    body = f'#EXTM3U\n#EXTINF:-1,{" ".join(title.split())}\n{request.host_url}{link}\n'
    response = Response(body, mimetype=config.PLAYLIST_TYPE)
    filename = replies.create_valid_filename(title) + '.m3u'
    response.headers.set('Content-Disposition', 'inline', filename=filename.encode('ascii', 'replace').decode())
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.get("/play.m3u")
def playlist():
    """A playlist that opens the recording in the computer's own player (VLC, Media Player...). Its link needs no
    login, and is the recording itself, not converted: such players play the broadcast's MPEG-2 and interlaced
    H.264, and seek in a finished recording through /ts."""
    recording, error = _recording_arg()
    if error:
        return error
    return _playlist_response(_recording_title(recording), security.signed_stream_url(
        request.args['terminal_id'], request.args['recording_id'], 'ts'))


def _limited(body, length: int):
    """The first `length` bytes of a stream of chunks, closing it after"""
    try:
        for chunk in body:
            chunk = chunk[:length]
            length -= len(chunk)
            if chunk:
                yield chunk
            if length <= 0:
                return
    finally:
        getattr(body, 'close', lambda: None)()


def _wait_until_readable(url: str) -> None:
    """Waits while the box says it does not have the recording (yet): see READY_WAIT_SEC. Raises if it never does."""
    deadline = time.monotonic() + config.READY_WAIT_SEC
    while True:
        try:
            box_reader.recording_size(url)
            return
        except BoxReadError as err:
            if err.status != 404 or time.monotonic() >= deadline:
                raise
        time.sleep(config.READY_POLL_SEC)


@bp.get("/ts")
@direct_stream
def transport_stream():
    """The recording's transport stream as the box holds it, for a player of its own (see /play.m3u). A finished
    recording answers byte ranges, which is how such a player seeks; one still being recorded plays from its start
    and follows it as it grows."""
    recording, error = _recording_arg()
    if error:
        return error
    url = _file_url(recording)
    wanted = request.range.ranges[0] if request.range and len(request.range.ranges) == 1 else None
    try:
        _wait_until_readable(url)
        size = box_reader.recording_size(url) if wanted else None
        start, stop = 0, None
        if wanted and size is not None:
            bounds = request.range.range_for_length(size)
            if bounds is None:
                response = Response(status=416)
                response.headers['Content-Range'] = f'bytes */{size}'
                return response
            start, stop = bounds
        size, body = box_reader.open_recording(url, start)
    except (requests.RequestException, BoxReadError) as err:
        config.logger.warning(replies.COULD_NOT_READ, url, err)
        return replies.error_response(replies.CANNOT_READ_BOX, 502)
    if size is not None and stop is not None:
        body = _limited(body, stop - start)
        response = Response(stream_with_context(body), status=206, content_type=config.TS_TYPE)
        response.content_length = stop - start
        response.headers['Content-Range'] = f'bytes {start}-{stop - 1}/{size}'
    else:
        response = Response(stream_with_context(body), content_type=config.TS_TYPE)
        if size is not None:
            response.content_length = size
    response.headers['Accept-Ranges'] = 'bytes' if size is not None else 'none'
    response.headers['Cache-Control'] = 'no-store'
    response.call_on_close(getattr(body, 'close', lambda: None))
    return response


@bp.get("/download")
def download():
    """The recording's transport stream, exactly as the box holds it (the box's padding removed).
    A finished recording has a known size, and is resumed if the box stops sending part way."""
    recording, error = _recording_arg()
    if error:
        return error
    url = _file_url(recording)
    filename = replies.create_valid_filename(_recording_title(recording)) + '.mpeg'

    try:
        size, body = box_reader.open_recording(url)
    except (requests.RequestException, BoxReadError) as err:
        config.logger.warning(replies.COULD_NOT_READ, url, err)
        return replies.error_response("Recording unavailable", 502)

    response = Response(stream_with_context(body), content_type='video/mpeg')
    if size is not None:
        response.content_length = size
    response.headers.set("Content-Disposition", "attachment", filename=filename.encode("ascii", "replace").decode())
    response.call_on_close(getattr(body, 'close', lambda: None))
    return response
