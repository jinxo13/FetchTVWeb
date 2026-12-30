"""How far each recording has been watched, so that playing it again can carry on from there. Kept on the server,
so it is the same in every browser."""
import json
import logging
import threading
from pathlib import Path
from typing import Optional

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


def get(path: Path, key: str) -> Optional[float]:
    """Where to carry on from, in seconds, or None"""
    value = _load(path).get(key)
    return value if isinstance(value, (int, float)) else None


def save(path: Path, key: str, position: float, duration: float) -> None:
    """Remembers the position, or forgets the recording if it is hardly started or all but over"""
    with _lock:
        saved = _load(path)
        before = saved.pop(key, None)
        if MIN_SEC <= position < duration - END_SEC:
            saved[key] = round(position, 1)  # last in the file: the most recently watched
        elif before is None:
            return
        for oldest in list(saved)[:-MAX_ENTRIES]:
            del saved[oldest]
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(saved, indent=1) + '\n', encoding='utf-8')
        temporary.replace(path)
