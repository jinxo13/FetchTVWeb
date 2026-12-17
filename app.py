import json
import logging
import shutil
import signal
import subprocess
import tempfile
import threading
from waitress import serve
import os
from datetime import datetime

import flask
import requests
from dotenv import load_dotenv
from flask import Flask, request, Response, stream_with_context
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv import FetchTV
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters, RecordSeriesParameters
from urllib3.exceptions import HTTPError as Urllib3Error, IncompleteRead, ProtocolError

MAX_FILENAME = 255
BASE_DIR = 'www'
CHUNK_SIZE = 64 * 1024
# The box advertises a Content-Length rounded up to a multiple of 1024, so a complete stream
# ends 1 to 1023 bytes short of it. That is not an error.
LENGTH_QUIRK_TOLERANCE = 1024
# The box advertises this length for a recording that is still in progress
STILL_RECORDING_LENGTH = 4398046510080
# Routes that change something on the box (or are expensive). A browser tells us when a request
# was made by a page on another site, which must never trigger these.
# Watching in the browser: ffmpeg turns the box's MPEG transport stream into fragmented MP4
# (H.264 video and AAC audio), which every browser can play. H.264 video is copied as it is, other
# video (standard definition is often MPEG-2) is re-encoded, and the audio is always re-encoded.
FFMPEG = os.getenv('FFMPEG', 'ffmpeg')
FFPROBE = os.getenv('FFPROBE', 'ffprobe')
MAX_STREAMS = int(os.getenv('MAX_STREAMS', '2'))
PROBE_TIMEOUT_SEC = 20
STREAM_CHUNK_SIZE = 64 * 1024
stream_slots = threading.BoundedSemaphore(MAX_STREAMS)
ACTION_ENDPOINTS = frozenset({
    'stream',
    'send_remote_key', 'change_channel', 'cancel_recording', 'cancel_series', 'record_series',
    'record_program', 'delete_recording', 'download',
})

app = Flask(__name__)
fetchtv: FetchTV | None = None
startup_error = "NOT_STARTED"


@app.get("/health")
def health():
    if fetchtv and fetchtv.is_connected:
        return {"status": "authenticated"}
    return {"status": "unavailable", "error": startup_error}, 503


@app.before_request
def reject_cross_site_actions():
    if request.endpoint in ACTION_ENDPOINTS and request.headers.get('Sec-Fetch-Site') == 'cross-site':
        return __error_response('Cross-site requests are not allowed', 403)


@app.before_request
def require_login():
    if request.endpoint not in (None, "health", "serve_static", "static"):
        if not fetchtv or not fetchtv.is_connected:
            return health()


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s.%(msecs)03d %(levelname)s %(module)s - %(funcName)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)
# logger.setLevel('INFO')


def create_valid_filename(filename):
    result = filename.strip()
    # Remove special characters
    for c in '<>:"/\\|?*':
        result = result.replace(c, '')
    # Remove whitespace
    for c in '\t ':
        result = result.replace(c, '_')
    return result[:MAX_FILENAME]


def __error_response(err: str, status_code: int):
    response = flask.jsonify({'error': err})
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.status_code = status_code
    logger.warning('Bad request: %s', err)
    return response


def __valid_response(vals):
    response = flask.jsonify(vals)
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.status_code = 200
    return response


def __int_arg(name: str, default=None):
    """An integer query parameter, or None when it is not a valid integer"""
    try:
        return int(request.args.get(name, default=default))
    except (TypeError, ValueError):
        return None


def __first_box():
    boxes = list(fetchtv.get_boxes().values())
    return boxes[0] if boxes else None


@app.route('/messages')
def messages():
    time = __int_arg('time', 0)
    if time is None:
        return __error_response('time must be a number', 400)
    result = [v.to_dict() for v in fetchtv.messages if v.time > time]
    return __valid_response(result)


@app.route("/boxes")
def boxes():
    result = {}
    for v in fetchtv.get_boxes().values():
        result[v.terminal_id] = v.to_dict()
    return __valid_response(result)


@app.route("/epg")
def epg():
    for_date = request.args.get('for_date', default='') or datetime.now()
    if isinstance(for_date, str):
        try:
            for_date = datetime.fromisoformat(for_date)
        except ValueError:
            return __error_response('for_date must be an ISO date, e.g. 2026-12-17T18:00:00', 400)
    my_epg = fetchtv.get_epg(for_date)
    results = []
    epg_channels = sorted(fetchtv.epg_channels.values(), key=lambda x: x.name)
    for epg_channel in epg_channels:
        if str(epg_channel.id) not in my_epg.keys():
            continue
        results.append({
            'channel': epg_channel.to_dict(),
            'regionIds': epg_channel.regions,
            'regions': [region.to_dict() for region in fetchtv.epg_regions.values()
                        if int(region.id) in epg_channel.regions],
            'programs': [{**prog.to_dict(), **{'epg_channel_id': str(epg_channel.id)}}
                         for prog in my_epg[str(epg_channel.id)]]
        })
    return __valid_response(results)


@app.route("/epg_regions")
def epg_regions():
    result = [region.to_dict() for region in fetchtv.epg_regions.values()]
    return __valid_response(result)


@app.route("/current_program")
def current_program():
    box_id = request.args.get('box_id', default='')
    if not box_id:
        return __error_response('box_id is a mandatory parameter', 400)
    response = flask.jsonify({})
    response.headers.add('Access-Control-Allow-Origin', '*')
    my_boxes = [box for box in fetchtv.get_boxes().values() if box.terminal_id == box_id]
    if len(my_boxes) == 0:
        return response
    box = my_boxes[0]
    result = box.get_current_program()
    return __valid_response(result.to_dict() if result else {})


@app.route("/find_program")
def find_program():
    program_name = request.args.get('name', default='')
    if not program_name:
        return __error_response('name is a mandatory parameter', 400)
    response = flask.jsonify({})
    response.headers.add('Access-Control-Allow-Origin', '*')
    matches = fetchtv.find_program(program_name)
    for match in matches:
        match['program'] = match['program'].to_dict()
    return __valid_response(matches if matches else {})


@app.route('/<path:filename>')
def serve_static(filename):
    # send_from_directory refuses paths that escape the directory (404) and unknown files (404)
    return flask.send_from_directory(os.path.join(app.root_path, BASE_DIR), filename)


@app.route("/send_remote_key")
def send_remote_key():
    remote_key = request.args.get('remote_key', default='')
    terminal_id = request.args.get('terminal_id', default='')
    if not remote_key or not terminal_id:
        return __error_response('remote_key and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)
    if remote_key not in set(item.name for item in RemoteKey):
        return __error_response('Remote key is not recognised', 422)
    if remote_key == RemoteKey.Record.name:
        program = box.get_current_program()
        if not program:
            return __error_response('There is no current program to record', 422)
        box.record_program(RecordProgramParameters(
            channel_id=box.state.channel_id,
            program_id=program.program_id,
            epg_program_id=program.epg_program_id))
    else:
        box.send_key(RemoteKey[remote_key])
    return __valid_response({'result': 'key sent'})


@app.route("/dvb_channels")
def dvb_channels():
    result = {}
    for box in fetchtv.get_boxes().values():
        result = {k: v.to_dict() for k, v in box.dvb_channels.items()}
        break
    response = Response(
        response=json.dumps(result),
        status=200,
        mimetype='application/json'
    )
    response.headers.add('Access-Control-Allow-Origin', '*')
    return response
    

@app.route("/change_channel")
def change_channel():
    terminal_id = request.args.get('terminal_id', default='')
    channel_id = request.args.get('channel_id', default='')
    if not channel_id or not terminal_id:
        return __error_response('channel_id and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)
    box.play_channel(channel_id)
    return __valid_response({'result': 'channel changed'})


@app.route("/cancel_recording")
def cancel_recording():
    terminal_id = request.args.get('terminal_id', default='')
    program_id = request.args.get('program_id', default='')
    if not program_id or not terminal_id:
        return __error_response('program_id and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)
    box.cancel_recording(program_id)
    return __valid_response({'result': 'recording cancelled'})


@app.route("/cancel_series")
def cancel_series():
    terminal_id = request.args.get('terminal_id', default='')
    program_id = request.args.get('program_id', default='')
    series_link = request.args.get('series_link', default='')
    if not terminal_id or not series_link:
        return __error_response('series_link and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)
    box.cancel_series(program_id, series_link)
    return __valid_response({'result': 'series cancelled'})


@app.route("/record_series")
def record_series():
    program_id = request.args.get('program_id', default='')
    series_link = request.args.get('series_link', default='')
    epg_program_id = request.args.get('epg_program_id', default='')
    epg_channel_id = request.args.get('epg_channel_id', default='')

    if not series_link or not program_id or not epg_program_id:
        return __error_response('series_link, program_id, epg_program_id are mandatory parameters', 400)
    box = __first_box()
    if not box:
        return __error_response('No Box is available', 422)

    # find matching dvb channel
    channels = [channel for channel in box.dvb_channels.values() if str(channel.epg_id) == epg_channel_id]
    if len(channels) == 0:
        return __error_response('Unable to determine channel for epg_channel_id: ' + epg_channel_id, 422)
    channel_id = str(channels[0].id)
    box.record_series(
        RecordSeriesParameters(
            series_link=series_link,
            channel_id=channel_id,
            epg_program_id=epg_program_id,
            program_id=program_id))
    return __valid_response({'result': 'series linked'})


@app.route("/record_program")
def record_program():
    epg_program_id = request.args.get('epg_program_id', default='')
    program_id = request.args.get('program_id', default='')
    epg_channel_id = request.args.get('epg_channel_id', default='')
    if not epg_channel_id or not epg_program_id or not program_id:
        return __error_response('epg_channel_id, epg_program_id and program_id are mandatory parameters', 400)
    box = __first_box()
    if not box:
        return __error_response('No Box is available', 422)
    channel_ids = [channel.id for channel in box.dvb_channels.values()
                   if str(channel.epg_id) == epg_channel_id]
    if not channel_ids:
        return __error_response('Unable to determine channel for epg_channel_id: ' + epg_channel_id, 422)
    box.record_program(RecordProgramParameters(
        channel_id=channel_ids[0],
        program_id=program_id,
        epg_program_id=epg_program_id))
    return __valid_response({'result': 'program recording'})


@app.route("/delete_recording")
def delete_recording():
    terminal_id = request.args.get('terminal_id', default='')
    recording_id = request.args.get('recording_id', default='')
    if not recording_id or not terminal_id:
        return __error_response('recording_id and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)
    if not recording_id.isdigit():
        return __error_response('recording_id must be a number', 400)
    box.delete_recordings([int(recording_id)])
    return __valid_response({'result': 'recording deleted'})


def tail(text, size: int = 600) -> str:
    """The end of a tool's error output, for the log"""
    return text[-size:].decode('utf-8', 'replace').strip() if isinstance(text, bytes) else ''


def pick_streams(info: dict) -> dict | None:
    """Choose what to play from ffprobe's description of a recording.

    A recording is an MPEG transport stream that can list several services (programs). The first
    service that has video is played, using its own video and audio, so that another service's
    audio can never be mixed in. Returns {'codec', 'video', 'audio', 'services'} or None if there
    is no video. `audio` is None when the service has none, `services` counts services with video.
    """
    groups = [program.get('streams') or [] for program in info.get('programs') or []]
    if not any(groups):
        groups = [info.get('streams') or []]
    playable = [g for g in groups if any(st.get('codec_type') == 'video' for st in g)]
    if not playable:
        return None
    video = next(st for st in playable[0] if st.get('codec_type') == 'video')
    audio = next((st for st in playable[0] if st.get('codec_type') == 'audio'), None)
    return {'codec': video.get('codec_name'), 'video': video['index'],
            'audio': audio['index'] if audio else None, 'services': len(playable)}


def probe_streams(url: str) -> dict | None:
    """What to play from a recording (see pick_streams), or None if it cannot be read yet"""
    command = [FFPROBE, '-v', 'error', '-protocol_whitelist', 'http,tcp', '-seekable', '0', '-show_programs',
               '-show_streams', '-of', 'json', url]
    result = None
    try:
        result = subprocess.run(command, capture_output=True, timeout=PROBE_TIMEOUT_SEC)
        chosen = pick_streams(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as err:
        detail = tail(getattr(result, 'stderr', b'')) or err
        logger.warning('ffprobe could not read %s: %s', url, detail)
        return None
    if not chosen:
        logger.warning('ffprobe found no video in %s: %s', url, tail(result.stderr))
    if chosen and chosen['services'] > 1:
        logger.warning('%s has %d services with video, playing the first', url, chosen['services'])
    return chosen


def ffmpeg_command(url: str, chosen: dict) -> list:
    # -seekable 0: a recording that is still being made advertises a huge length, so never seek in it
    command = [FFMPEG, '-v', 'warning', '-nostdin', '-protocol_whitelist', 'http,tcp', '-seekable', '0', '-i', url,
               '-map', f"0:{chosen['video']}"]
    if chosen.get('audio') is not None:
        command += ['-map', f"0:{chosen['audio']}"]
    if chosen.get('codec') == 'h264':
        command += ['-c:v', 'copy']
    else:
        command += ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-pix_fmt', 'yuv420p',
                    '-vf', 'yadif=0:-1:1', '-g', '50']
    command += ['-c:a', 'aac', '-ac', '2', '-b:a', '128k',
                '-movflags', 'frag_keyframe+empty_moov+default_base_moof', '-flush_packets', '1',
                '-f', 'mp4', 'pipe:1']
    return command


def release_once(release):
    """Wrap `release` so that calling it more than once has no further effect"""
    lock = threading.Lock()
    released = []

    def once():
        with lock:
            if released:
                return
            released.append(True)
        release()
    return once


def run_ffmpeg(command: list, release):
    """Yield ffmpeg's output. Ffmpeg is stopped when the browser goes away or the stream ends."""
    errors = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors)
    sent = 0
    try:
        while True:
            chunk = process.stdout.read(STREAM_CHUNK_SIZE)
            if not chunk:
                return
            sent += len(chunk)
            yield chunk
    finally:
        process.kill()
        process.wait()
        process.stdout.close()
        try:
            errors.seek(0)
            message = tail(errors.read())
            if message and not sent:
                logger.warning('ffmpeg produced no video: %s', message)
        finally:
            errors.close()
            release()


@app.route("/stream")
def stream():
    """Play a recording in a browser. A recording that is still being recorded can be played too,
    which is how live TV works: record the current program and watch the recording."""
    terminal_id = request.args.get('terminal_id', default='')
    recording_id = request.args.get('recording_id', default='')
    if not recording_id or not terminal_id:
        return __error_response('recording_id and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)
    if not recording_id.isdigit():
        return __error_response('recording_id must be a number', 400)
    recording = box.recordings.items.get(int(recording_id))
    if not recording:
        return __error_response('Recording not found', 422)
    if not shutil.which(FFMPEG):
        return __error_response('Watching in the browser needs ffmpeg, which is not installed', 501)
    if not stream_slots.acquire(blocking=False):
        return __error_response('Too many streams are playing, close one and try again', 429)
    release = release_once(stream_slots.release)
    try:
        chosen = probe_streams(recording.dlna_url)
        if not chosen:
            # Typical for a recording that has only just started: the box has no data to show yet
            release()
            return __error_response('The recording cannot be read from the box yet', 502)
        command = ffmpeg_command(recording.dlna_url, chosen)
        response = Response(stream_with_context(run_ffmpeg(command, release)), mimetype='video/mp4')
    except BaseException:
        release()
        raise
    # A generator that was never started cannot release the slot itself
    response.call_on_close(release)
    response.headers['Cache-Control'] = 'no-store'
    return response


def stream_recording(req):
    """Yield the body of a recording as it arrives from the box.

    iter_content() loses the last read when the stream ends short of its Content-Length, which a
    complete download always does (see LENGTH_QUIRK_TOLERANCE). read1() hands over everything
    that arrived, and a shortfall of less than LENGTH_QUIRK_TOLERANCE is a normal end. Any other
    failure is raised so the browser sees a failed download rather than a truncated "good" one.
    """
    expected = int(req.headers.get('content-length') or 0)
    received = 0
    try:
        while True:
            try:
                chunk = req.raw.read1(CHUNK_SIZE)
            except ProtocolError as err:
                missing = expected - received
                if any(isinstance(arg, IncompleteRead) for arg in getattr(err, 'args', ())) \
                        and 0 < missing < LENGTH_QUIRK_TOLERANCE:
                    return
                raise
            except Urllib3Error as err:
                raise requests.ConnectionError(err) from err
            if not chunk:
                break
            received += len(chunk)
            yield chunk
        if expected and expected != STILL_RECORDING_LENGTH and expected - received >= LENGTH_QUIRK_TOLERANCE:
            raise requests.exceptions.ChunkedEncodingError(
                f'Recording ended early: received {received} of {expected} bytes')
    finally:
        req.close()


@app.route("/download")
def download():
    terminal_id = request.args.get('terminal_id', default='')
    recording_id = request.args.get('recording_id', default='')
    if not recording_id or not terminal_id:
        return __error_response('recording_id and terminal_id are mandatory parameters', 400)
    box = fetchtv.get_box(terminal_id)
    if not box:
        return __error_response('No such Box matching the provided terminal_id', 422)

    if not recording_id.isdigit():
        return __error_response('recording_id must be a number', 400)
    recording = box.recordings.items.get(int(recording_id))
    if not recording:
        return __error_response('Recording not found', 422)

    url = recording.dlna_url
    filename = str(recording.name)
    if recording.episode:
        filename += f" - S{recording.season}E{recording.episode}"
    elif recording.season:
        filename += f" ({recording.season})"
    if recording.episode_title:
        filename += f" - {recording.episode_title}"
    filename = create_valid_filename(filename) + '.mpeg'

    try:
        req = requests.get(url, stream=True, timeout=(5, 60))
    except requests.RequestException:
        return __error_response("Recording unavailable", 502)
    if not req.ok:
        req.close()
        return __error_response("Recording unavailable", 502)

    response = Response(stream_with_context(stream_recording(req)),
                        content_type=req.headers.get("content-type", "application/octet-stream"))
    response.headers.set("Content-Disposition", "attachment", filename=filename.encode("ascii", "replace").decode())
    response.call_on_close(req.close)
    return response


@app.route("/active_recordings")
def active_recordings():
    terminal_id = request.args.get('terminal_id', default='')
    result = []
    for box in fetchtv.get_boxes().values():
        if terminal_id and terminal_id != box.terminal_id:
            continue
        for recording in box.recordings.future.values():
            result.append(recording.to_dict())
    return __valid_response(result)


@app.route("/series_recordings")
def series_recordings():
    terminal_id = request.args.get('terminal_id', default='')
    result = []
    for box in fetchtv.get_boxes().values():
        if terminal_id and terminal_id != box.terminal_id:
            continue
        for series in box.recordings.series:
            item = series.to_dict()
            item['terminal_id'] = box.terminal_id
            result.append(item)
    return __valid_response(result)


@app.route("/recordings")
def recordings():
    result = []
    for box in fetchtv.get_boxes().values():
        for recording in box.recordings.items.values():
            if recording.size != 0:
                result.append(recording.to_dict())
    return __valid_response(result)


def start_client(client):
    global fetchtv, startup_error
    fetchtv = client
    code = os.getenv("ACTIVATION_CODE")
    pin = os.getenv("PIN")
    if not code or not pin:
        startup_error = "MISSING_CONFIGURATION"
    elif client.login(code, pin):
        startup_error = "DISCONNECTED"
        return
    else:
        startup_error = client.login_error or "LOGIN_FAILED"
    logger.error("FetchTV unavailable (%s). Restart after resolving the issue.", startup_error)


def shutdown(signum, frame):
    raise SystemExit(0)


if __name__ == "__main__":
    load_dotenv(os.path.join(os.path.dirname(__file__), ".env"))
    signal.signal(signal.SIGTERM, shutdown)
    with FetchTV(ping_sec=30) as client:
        start_client(client)
        serve(app, host="0.0.0.0", port=5001)
