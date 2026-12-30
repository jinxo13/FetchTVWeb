"""Choosing one channel id per channel.

The box lists several ids for many channels: one per transmitter or region, plus HD and SD versions. Ids of the
same channel are grouped (by guide id, and by name with any "HD" ignored), then one is chosen per channel:
not tagged only for other regions, free of stream errors, HD, a modern codec, then the lowest channel number.

Without a scan, every id the box lists is a candidate (it cannot be known which ones receive here). After a
scan (see channel_scan.py), the ids that worked are, ahead of any it did not reach (a stopped scan, or a channel
added since); ids that failed are not. The choosing is the same as FetchTV-PVR's scan.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from collections import Counter
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional

logger = logging.getLogger(__name__)
MAX_FAVOURITES = 1000

LISTED = 'listed'  # not tested
WORKING = 'working'
REFUSED = 'refused'
NO_SIGNAL = 'no signal'
NO_DATA = 'no data'
SCRAMBLED = 'scrambled'
NO_GUIDE = 'no guide'
EXPLANATIONS = {
    REFUSED: 'the box refused to record it (not receivable here)',
    NO_SIGNAL: 'the recording started but never played (no signal)',
    NO_DATA: 'the recording played but carried almost no data (weak or no signal)',
    SCRAMBLED: 'the stream is scrambled',
    NO_GUIDE: 'nothing in the guide for it now, so it could not be tested',
}
FETCH_REGION_NAMES = ('fetch tv', 'fetchtv')
NAME_ALIASES = {'nine': '9', 'seven': '7', 'ten': '10'}
TELEVISION = 'Television'
HD_LINES = 720


@dataclass
class Result:
    """A channel id, and how it did in a scan (status LISTED if it was not tested)"""
    channel_id: str
    number: str
    name: str
    epg_id: int
    hd: bool
    regions: list = field(default_factory=list)
    multiplex: Optional[str] = None
    status: str = LISTED
    detail: str = ''
    seconds: float = 0.0
    megabits: float = 0.0
    errors: int = 0
    video: Optional[str] = None
    audio: list = field(default_factory=list)
    # the picture a scan measured: its size, and whether it is interlaced (0 / None until measured)
    width: int = 0
    height: int = 0
    interlaced: Optional[bool] = None

    @property
    def working(self) -> bool:
        return self.status == WORKING

    @property
    def picture(self) -> str:
        """The measured picture format, such as '1080i' or '576i', or '' if not measured"""
        if not self.height or self.interlaced is None:
            return ''
        return f'{self.height}{"i" if self.interlaced else "p"}'

    @property
    def high_definition(self) -> bool:
        """HD as measured (720 lines or more), or as the box lists it when not measured"""
        return self.height >= HD_LINES if self.height else self.hd

    @property
    def modern_codec(self) -> bool:
        return self.video in ('H.264', 'HEVC')

    @classmethod
    def from_dict(cls, data: dict) -> 'Result':
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in names})


def region_names(epg_regions: dict) -> dict:
    """Fetch's guide regions by id, e.g. {28: 'Sydney NSW'}"""
    if not isinstance(epg_regions, dict):  # not loaded yet
        return {}
    return {int(key): f'{region.location} {region.state}'.strip() for key, region in epg_regions.items()}


def is_offerable(channel) -> bool:
    """A TV channel the box can record, shown in its own guide, with a channel number"""
    channel_type = getattr(channel.channel_type, 'name', channel.channel_type)
    return (str(channel_type) == TELEVISION and bool(channel.is_recordable) and bool(channel.is_visible)
            and channel.number is not None)


def result_for(channel, names: dict) -> Result:
    regions = [names.get(int(r), str(r)) for r in (channel.regions or [])]
    return Result(str(channel.id), str(channel.number), channel.name or '', int(channel.epg_id or 0),
                  bool(channel.high_definition), regions, channel.multiplex)


def number_order(number: str) -> tuple:
    return (0, float(number)) if re.fullmatch(r'\d+(\.\d+)?', str(number)) else (1, 0.0)


def candidates(box_channels: dict, only: Optional[set] = None) -> list:
    """The box's channels worth offering (or just those in `only`), in channel number order"""
    chosen = [c for c in box_channels.values() if (str(c.id) in only if only else is_offerable(c))]
    return sorted(chosen, key=lambda c: (number_order(str(c.number)), str(c.id)))


def listed(box_channels: dict, names: dict, guide_ids: Optional[set] = None) -> list:
    """Every channel id the box offers, untested. Ids with nothing in the guide are left out when it is known."""
    results = [result_for(c, names) for c in candidates(box_channels)]
    if guide_ids:
        results = [r for r in results if str(r.epg_id) in guide_ids]
    return results


# ---- choosing ----
def name_key(name: str) -> str:
    """Names that differ only in case, punctuation or an "HD" suffix are the same channel"""
    key = re.sub(r'[^a-z0-9]', '', name.lower())
    if key.endswith('hd') and len(key) > 2:
        key = key[:-2]
    return NAME_ALIASES.get(key, key)


def group(results: Iterable[Result]) -> list:
    """Ids of the same channel: sharing a guide id, or a name"""
    results = list(results)
    parent = list(range(len(results)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first_of = {}
    for index, result in enumerate(results):
        keys = [('name', name_key(result.name))] + ([('epg', result.epg_id)] if result.epg_id else [])
        for key in keys:
            if key in first_of:
                parent[root(index)] = root(first_of[key])
            else:
                first_of[key] = index
    groups = {}
    for index, result in enumerate(results):
        groups.setdefault(root(index), []).append(result)
    return list(groups.values())


def is_fetch_region(name: str) -> bool:
    return name.lower().startswith(FETCH_REGION_NAMES)


def usable(result: Result) -> bool:
    """Worked in a scan, or not tested"""
    return result.status in (WORKING, LISTED)


def region_votes(results: Iterable[Result]) -> list:
    """How many usable ids each region tags, most first (once some ids are known to work, only they count)"""
    results = list(results)
    working = [r for r in results if r.working]
    usable = working or [r for r in results if r.status == LISTED]
    votes = Counter(region for r in usable for region in r.regions if not is_fetch_region(region))
    return votes.most_common()


def infer_region(results: Iterable[Result]) -> Optional[str]:
    votes = region_votes(results)
    return votes[0][0] if votes else None


def _elsewhere(result: Result, region: Optional[str]) -> bool:
    """Tagged only for other regions (untagged ids are not penalised: some working ids have no tags)"""
    tags = [r for r in result.regions if not is_fetch_region(r)]
    return bool(region and tags and region not in tags)


def preference(result: Result, region: Optional[str]) -> tuple:
    # HD as measured (or the box's flag), not the codec: some SD channels are H.264 too
    return (_elsewhere(result, region), not result.working, result.errors > 0, not result.high_definition,
            -result.height, result.status == LISTED and bool(result.interlaced), not result.modern_codec, number_order(result.number), result.channel_id)


@dataclass
class Choice:
    chosen: Result
    alternatives: list  # other usable ids of the channel, best first


def choose(results: Iterable[Result], region: Optional[str]) -> list:
    """One id per channel, in channel number order. Ids that failed a scan are not used."""
    choices = []
    for members in group(r for r in results if usable(r)):
        ranked = sorted(members, key=lambda r: preference(r, region))
        choices.append(Choice(ranked[0], ranked[1:]))
    return sorted(choices, key=lambda c: number_order(c.chosen.number))


def explain(result: Result, received_multiplexes: set) -> str:
    text = EXPLANATIONS.get(result.status, result.status)
    if result.status in (NO_SIGNAL, NO_DATA) and result.multiplex in received_multiplexes:
        text += '; its multiplex is received, so this service sent nothing: off air, or listed wrongly by the box'
    return text


# ---- what is kept between restarts ----
class ChannelSettings:
    """The chosen region and the last scan's results, in DATA_DIR/channels.json"""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self.region: Optional[str] = None  # None: worked out from the channels
        self.scan_time: Optional[str] = None
        self.scan_complete = False
        self.results: list = []
        self.favourites: list = []  # guide channel ids, in the order they were chosen
        self._load()

    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            logger.warning('Ignoring %s: %s', self.path, error)
            return
        self.region = data.get('region') or None
        favourites = data.get('favourites')
        self.favourites = [str(f) for f in favourites] if isinstance(favourites, list) else []
        scan = data.get('scan') or {}
        self.scan_time = scan.get('time')
        self.scan_complete = bool(scan.get('complete'))
        try:
            self.results = [Result.from_dict(r) for r in scan.get('results', [])]
        except TypeError as error:
            logger.warning('Ignoring the scan results in %s: %s', self.path, error)
            self.results = []

    def _save(self) -> None:
        data = {'region': self.region}
        if self.favourites:
            data['favourites'] = self.favourites
        if self.results:
            data['scan'] = {'time': self.scan_time, 'complete': self.scan_complete,
                            'results': [asdict(r) for r in self.results]}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, indent=1) + '\n', encoding='utf-8')
        temporary.replace(self.path)

    def set_region(self, region: Optional[str]) -> None:
        with self._lock:
            self.region = region or None
            self._save()

    def set_favourite(self, epg_id: str, favourite: bool) -> list:
        """Adds or removes a favourite channel, and returns them all"""
        with self._lock:
            others = [f for f in self.favourites if f != epg_id]
            self.favourites = (others + [epg_id] if favourite else others)[-MAX_FAVOURITES:]
            self._save()
            return list(self.favourites)

    def set_results(self, results: list, complete: bool) -> None:
        with self._lock:
            self.results = list(results)
            self.scan_complete = complete
            self.scan_time = datetime.now().isoformat(timespec='seconds')
            self._save()

    def forget_scan(self) -> None:
        with self._lock:
            self.results, self.scan_time, self.scan_complete = [], None, False
            self._save()


def current_results(box_channels: dict, names: dict, settings: ChannelSettings,
                    guide_ids: Optional[set] = None) -> list:
    """The box's ids now, with the scan's result for each it tested"""
    tested = {r.channel_id: r for r in settings.results}
    return [tested.get(r.channel_id, r) for r in listed(box_channels, names, guide_ids)]


def best_for(box_channels: dict, names: dict, settings: ChannelSettings, epg_id) -> Optional[str]:
    """The id to record a guide channel on: the best of the box's ids with that guide id"""
    matching = [c for c in candidates(box_channels) if str(c.epg_id) == str(epg_id)]
    if not matching:
        matching = [c for c in box_channels.values() if str(c.epg_id) == str(epg_id)]
        return str(matching[0].id) if matching else None
    results = current_results(box_channels, names, settings)
    region = settings.region or infer_region(results)
    by_id = {r.channel_id: r for r in results}
    ranked = sorted((by_id[str(c.id)] for c in matching if str(c.id) in by_id),
                    key=lambda r: (not usable(r),) + preference(r, region))
    return ranked[0].channel_id if ranked else str(matching[0].id)


def with_picture(result: Result, pictures: dict) -> Result:
    """A listed channel with the picture measured for it (a Phoenix box, see picture_scan.py). Once channels have
    been measured, what the box calls HD counts for nothing: it goes by name, and many are not."""
    if result.status != LISTED or not pictures:
        return result
    found = pictures.get(result.channel_id) or {}
    measured = {key: found[key] for key in ('width', 'height', 'interlaced')} if found.get('height') else {}
    return Result(**dict(asdict(result), hd=False, **measured))


def summary(box_channels: dict, names: dict, settings: ChannelSettings, guide_ids: Optional[set] = None,
            pictures: Optional[dict] = None) -> dict:
    """The best channels, how they were chosen, and (after a scan) the ids that did not work"""
    scanned = bool(settings.results)
    results = [with_picture(r, pictures or {}) for r in current_results(box_channels, names, settings, guide_ids)]
    tested = {r.channel_id for r in settings.results}
    untested = [r.channel_id for r in results if r.channel_id not in tested] if scanned else []
    region = settings.region or infer_region(results)
    choices = choose(results, region)
    received = {r.multiplex for r in results if r.working and r.multiplex}
    return {
        'source': 'scan' if scanned else 'listing',
        'region': region,
        'region_set': bool(settings.region),
        'regions': sorted({n for n in names.values() if not is_fetch_region(n)}),
        'scan': {'time': settings.scan_time, 'complete': settings.scan_complete,
                 'counts': dict(Counter(r.status for r in results))} if scanned else None,
        'ids': len(results),
        # every id considered, so a page can hide those not chosen (and still show radio, which is not)
        'considered': {'channel_ids': [r.channel_id for r in results],
                       'epg_ids': sorted({r.epg_id for r in results if r.epg_id})},
        'untested': untested,
        'channels': [dict(asdict(c.chosen), alternatives=[asdict(a) for a in c.alternatives]) for c in choices],
        'not_working': [dict(asdict(r), reason=explain(r, received))
                        for r in sorted(results, key=lambda r: number_order(r.number))
                        if r.status not in (WORKING, LISTED)],
    }
