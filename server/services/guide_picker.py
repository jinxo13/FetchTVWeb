"""Picks EPG-Art-Enhancer's TV guide from what the box says of its area, so that nobody has to choose one.

A Fetch box tags its channels with regions, such as "Sydney NSW". On a Phoenix box the broadcasts themselves name the
area: "7HD Geelong", "Ten Melbourne". A guide is only picked when one area is clearly meant, and never in place of one
that is set already; otherwise the Settings page asks.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from pathlib import Path

import state
from scanning import channels, for_box

logger = logging.getLogger(__name__)
CHECK_SEC = 60
# Broadcasters often go by the nearest capital's name, and a neighbouring area can be received too. So an area is sure
# when this many more multiplexes name it than any other, or when two do and this many times as many channels are named
# after it.
CLEAR_LEAD = 2
CLEAR_TIMES = 3
STATES = re.compile(r'\b(NSW|VIC|QLD|SA|WA|NT|TAS|ACT)\b', re.IGNORECASE)


def _places(guide: str) -> list[str]:
    """The places a guide is for: "Australia: Albury / Wodonga" gives both. One for the rest of a state gives none."""
    area = guide.rpartition(': ')[2]
    if 'regional' in area.lower():
        return []
    return [place for place in (STATES.sub('', part).strip() for part in area.split('/')) if place]


def matching(texts: list[str], guides: list[str]) -> dict[str, int]:
    """How many of the texts name each guide's area, for those that any does"""
    votes = {}
    for guide in guides:
        patterns = [re.compile(rf'\b{re.escape(place)}\b', re.IGNORECASE) for place in _places(guide)]
        count = sum(any(pattern.search(text) for pattern in patterns) for text in texts)
        if count:
            votes[guide] = count
    return votes


def suggest(guides: list[str]) -> tuple[str, bool]:
    """(the guide for the box's area, whether that is sure), or ('', False) when the box does not say"""
    backend = state.backend
    if backend is None or not backend.is_connected:
        return '', False
    region, sure = _fetch_region(backend)
    if region:
        found = list(matching([region], guides))
        return (found[0], sure) if len(found) == 1 else ('', False)
    broadcasts = backend.broadcast_names()
    multiplexes = matching([' | '.join((who, *names)) for who, names in broadcasts], guides)
    named = matching([name for _, names in broadcasts for name in names], guides)
    votes = sorted(((count, named.get(guide, 0), guide) for guide, count in multiplexes.items()), reverse=True)
    if not votes or len(votes) > 1 and votes[0][:2] == votes[1][:2]:
        return '', False
    count, channel_count, guide = votes[0]
    others = max((c for c, _, _ in votes[1:]), default=0)
    other_channels = max((n for _, n, _ in votes[1:]), default=0)
    return guide, count - others >= CLEAR_LEAD or (
        count >= CLEAR_LEAD and channel_count >= CLEAR_TIMES * max(1, other_channels))


def _fetch_region(backend) -> tuple[str, bool]:
    """A Fetch box's region. It is sure when chosen, or when found from the channels that a scan received."""
    names = channels.region_names(backend.epg_regions)
    box = next(iter(backend.get_boxes().values()), None)
    if not names or box is None:
        return '', False
    settings = for_box.channel_settings()
    if settings.region:
        return settings.region, True
    results = channels.current_results(box.dvb_channels, names, settings)
    return channels.infer_region(results) or '', any(r.working for r in results)


def picked_file() -> Path:
    return state.DATA_DIR / 'picked-guide.json'


def picked() -> str:
    """The guide picked here, so that the Settings page can say so"""
    try:
        return str(json.loads(picked_file().read_text(encoding='utf-8'))['guide'])
    except (OSError, ValueError, KeyError, TypeError):
        return ''


def pick() -> bool:
    """Picks a guide if there is none and the area is clear. True when there is no more to do."""
    if state.pictures is None:
        return True
    current = state.pictures.guide()
    if not current or not current.get('can_change'):
        return False  # off, too old, or without the address its picture links need
    if current.get('guide'):
        return True
    guide, sure = suggest(current.get('guides') or [])
    if not sure:
        return False
    answer = state.pictures.choose_guide({'action': 'select', 'guide': guide})
    if answer.get('error'):
        logger.warning('The guide for %s could not be used: %s', guide, answer['error'])
        return False
    picked_file().parent.mkdir(parents=True, exist_ok=True)
    picked_file().write_text(json.dumps({'guide': guide}), encoding='utf-8')
    logger.info('Picked the TV guide for the area of the box: %s', guide)
    return True


def watch(stop: threading.Event | None = None, every: float = CHECK_SEC) -> threading.Thread:
    """Tries until there is a guide: the box and the enhancer can take a while to start, and a scan can show the area"""
    stop = stop or threading.Event()

    def run():
        while True:
            try:
                if pick():
                    return
            except Exception:  # the app works without it
                logger.warning('The TV guide could not be picked', exc_info=True)
            if stop.wait(every):
                return

    thread = threading.Thread(target=run, name='guide-picker', daemon=True)
    thread.start()
    return thread
