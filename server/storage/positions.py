"""How far each recording has been watched, so that playing it again can carry on from there, and what was played
last. Kept on the server, so it is the same in every browser."""
import json
import logging
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

MIN_SEC = 60  # less than this in, there is nothing worth going back to
END_SEC = 120  # nearer the end than this, it has been watched
MAX_ENTRIES = 500  # the recordings watched longest ago are forgotten first

_lock = threading.Lock()


def _load(path: Path) -> dict:
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        logger.warning('Could not read %s: %s', path, err)
        return {}
    return saved if isinstance(saved, dict) else {}


def _entry(value) -> dict | None:
    """One saved recording. A file written before last played was listed holds the position alone."""
    if isinstance(value, (int, float)):
        return {'position': value}
    return value if isinstance(value, dict) and isinstance(value.get('position'), (int, float)) else None


def _watched(entry: dict) -> bool:
    return bool(entry.get('duration')) and entry['position'] >= entry['duration'] - END_SEC


def get(path: Path, key: str) -> float | None:
    """Where to carry on from, in seconds, or None"""
    entry = _entry(_load(path).get(key))
    return entry['position'] if entry and not _watched(entry) else None


def played(path: Path) -> list:
    """(key, {position, duration}) of what has been played, the latest first"""
    found = [(key, _entry(value)) for key, value in _load(path).items()]
    return [(key, entry) for key, entry in reversed(found) if entry]


def unlist(path: Path, key: str) -> None:
    """Takes a recording off what was last played. Where it was left is kept, and playing it lists it again."""
    with _lock:
        saved = _load(path)
        entry = _entry(saved.get(key))
        if entry:
            saved[key] = {**entry, 'hidden': True}
            _store(path, saved)


def _store(path: Path, saved: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix('.tmp')
    temporary.write_text(json.dumps(saved, indent=1) + '\n', encoding='utf-8')
    temporary.replace(path)


def save(path: Path, key: str, position: float, duration: float) -> None:
    """Remembers how far it was watched, or forgets the recording if it is hardly started. One that is all but over
    is remembered as watched to the end."""
    with _lock:
        saved = _load(path)
        before = saved.pop(key, None)
        if position >= MIN_SEC and duration > 0:
            reached = duration if position >= duration - END_SEC else position
            # last in the file: the most recently watched
            saved[key] = {'position': round(reached, 1), 'duration': round(duration, 1), 'at': int(time.time())}
        elif before is None:
            return
        for oldest in list(saved)[:-MAX_ENTRIES]:
            del saved[oldest]
        _store(path, saved)
