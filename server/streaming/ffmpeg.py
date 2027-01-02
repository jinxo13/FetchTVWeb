"""Converting video for the browser with ffmpeg."""
import contextlib
import json
import subprocess
import tempfile
import threading

import config
from streaming import box_reader
from streaming.box_reader import BoxReadError
from streaming.live_buffer import LiveBuffer


def tail(text, size: int = 600) -> str:
    """The end of a tool's error output, for the log"""
    return text[-size:].decode('utf-8', 'replace').strip() if isinstance(text, bytes) else ''


def pick_streams(info: dict) -> dict | None:
    """Choose what to play from ffprobe's description of a recording.

    A recording is an MPEG transport stream that can list several services (programs). The first
    service that has video is played, using its own video and audio, so that another service's
    audio can never be mixed in. Returns {'codec', 'video', 'audio', 'services', 'progressive', 'height'}
    or None if there is no video. `audio` is None when the service has none, `services` counts services
    with video, `progressive` is True only when ffprobe says the picture is not interlaced.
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
            'audio': audio['index'] if audio else None, 'services': len(playable),
            'progressive': video.get('field_order') == 'progressive', 'height': video.get('height')}


def probe_streams(url: str, data: bytes | None = None) -> dict | None:
    """What to play from a recording (see pick_streams), or None if it cannot be read yet. `data` is the start of
    it, for ffprobe to read instead of fetching `url`: so the login a Phoenix box asks for is never on its
    command line."""
    if data is None and isinstance(url, box_reader.LoginUrl):
        data = box_reader.read_block(url, 0, config.PROBE_SIZE)
    source = ['-protocol_whitelist', 'http,tcp', '-seekable', '0'] if data is None else \
        ['-protocol_whitelist', 'pipe', '-f', 'mpegts']
    command = [config.FFPROBE, '-v', 'error', *source, '-show_programs', '-show_streams', '-of', 'json',
               url if data is None else 'pipe:0']
    result = None
    try:
        result = subprocess.run(command, input=data, capture_output=True, timeout=config.PROBE_TIMEOUT_SEC)
        chosen = pick_streams(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError, AttributeError) as err:
        detail = tail(getattr(result, 'stderr', b'')) or err
        config.logger.warning('ffprobe could not read %s: %s', url, detail)
        return None
    if not chosen:
        config.logger.warning('ffprobe found no video in %s: %s', url, tail(result.stderr))
    if chosen and chosen['services'] > 1:
        config.logger.warning('%s has %d services with video, playing the first', url, chosen['services'])
    return chosen


def _copied(chosen: dict) -> bool:
    """Progressive H.264 is sent as it is; anything else is converted"""
    return chosen.get('codec') == 'h264' and bool(chosen.get('progressive'))


def _video_options(chosen: dict, live: bool) -> list:
    if _copied(chosen):
        return ['-c:v', 'copy']
    height = chosen.get('height') or 0
    large = height > config.MAX_ENCODED_HEIGHT
    filters = 'yadif=0:-1:1' + (f',scale=-2:{config.MAX_ENCODED_HEIGHT}' if large else '')
    options = ['-c:v', 'libx264', '-preset', 'superfast' if large or not height else 'veryfast', '-crf', '23',
               '-pix_fmt', 'yuv420p', '-vf', filters, '-g', '50']
    if live:
        options += ['-threads:v', '4', '-tune', 'zerolatency']
    return options


def ffmpeg_command(chosen: dict, *, live: bool = False, aerial: bool = False) -> list:
    """Ffmpeg reading the recording's transport stream on its input and writing MP4 to its output.

    Progressive H.264 is copied. Anything else is converted to progressive H.264: MPEG-2, and also interlaced
    H.264 (HD broadcasts are 1080i), which browsers cannot decode (Chrome stops with a decode error, Firefox
    after a few frames). To keep up on a couple of CPUs, a picture taller than 720 lines is scaled down to 720.
    """
    # left to itself ffmpeg takes a thread for each of the computer's cores, and each holds pictures in memory
    threads = str(config.DECODER_THREADS)
    command = [config.FFMPEG, '-v', 'warning', '-protocol_whitelist', 'pipe', '-filter_threads', threads,
               '-threads', threads]
    if live and aerial and not _copied(chosen):
        # Already probed, and a broadcast arrives steadily: do not spend longer looking before starting. Not when
        # the video is copied: that cannot begin until a keyframe, maybe seconds away, has told the picture's size
        command += ['-analyzeduration', '1000000']
    command += ['-f', 'mpegts', '-i', 'pipe:0', '-map', f"0:{chosen['video']}"]
    if chosen.get('audio') is not None:
        command += ['-map', f"0:{chosen['audio']}"]
    command += _video_options(chosen, live)
    if live:
        # Send half-second fragments even when keyframes are several seconds apart.
        command += ['-frag_duration', '500000']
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


def feed(source, pipe):
    """Copy the recording into ffmpeg. Ends when the recording does or ffmpeg stops."""
    try:
        for data in source:
            pipe.write(data)
    except (BrokenPipeError, ValueError):
        pass  # ffmpeg was stopped: the browser went away
    except (BoxReadError, OSError) as err:  # requests' errors are OSErrors
        config.logger.warning('Reading the recording from the box failed: %s', err)
    finally:
        close = getattr(source, 'close', None)
        if close:
            close()
        with contextlib.suppress(OSError):
            pipe.close()


def fill(held: LiveBuffer, output):
    """Copy ffmpeg's output into the buffer as it is made, however slowly the browser reads it"""
    try:
        while chunk := output.read1(config.STREAM_CHUNK_SIZE):
            if not held.write(chunk):
                return
    except (OSError, ValueError) as err:  # the disk is full, say
        config.logger.warning('Holding the channel for the browser failed: %s', err)
    finally:
        held.finish()


def run_ffmpeg(command: list, release, source=(), held: LiveBuffer | None = None):
    """Yield ffmpeg's output, feeding it `source` (the recording's bytes) from another thread.
    Ffmpeg is stopped when the browser goes away or the stream ends. With `held`, ffmpeg does not wait for the
    browser: what it has not read yet is kept there."""
    errors = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
    threading.Thread(target=feed, args=(source, process.stdin), daemon=True).start()
    filler = None
    if held:
        filler = threading.Thread(target=fill, args=(held, process.stdout), daemon=True)
        filler.start()
    output = held or process.stdout
    sent = 0
    try:
        while True:
            chunk = output.read(config.STREAM_CHUNK_SIZE)
            if not chunk:
                return
            sent += len(chunk)
            yield chunk
    finally:
        process.kill()
        process.wait()
        if filler:
            held.close()
            filler.join()
        process.stdout.close()
        try:
            errors.seek(0)
            message = tail(errors.read())
            if message and not sent:
                config.logger.warning('ffmpeg produced no video: %s', message)
        finally:
            errors.close()
            release()
