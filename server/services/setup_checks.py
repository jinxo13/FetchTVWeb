"""The Setup page: each part is tested as it is now, and what is wrong is said in words.

A check is {state, message, fix, detail, progress}. `state` is ok, todo or problem. `fix` is None or a command to run.
`progress` is None, or {done, total} while something is going on (total 0 when how far cannot be told). `detail`
holds only codes and versions, as it goes into the report that a user may pass on: no address, name or key.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

import requests

import connections
import state
from backends import phoenix, problems, tvheadend
from release_version import VERSION
from scanning import channels, for_box
from storage import saved_connection

logger = logging.getLogger(__name__)

OK, TODO, PROBLEM, SKIPPED = 'ok', 'todo', 'problem', 'skipped'
TIMEOUT_SEC = (2, 5)
CHANNEL_PATH = re.compile(r'/[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}')
MAX_BYTES = 4096
ADDRESSES = ('dispatcharr_url', 'relay_url')  # what the IPTV step is given
OPTIONAL = ('pictures', 'channels', 'guide', 'iptv')
# what the user says they have and want, which decides the steps shown
HAVE = {'box': ('phoenix', 'fetch'), 'epg': ('setup', 'standard', 'own'), 'pictures': ('enhanced', 'normal'),
        'iptv': ('build', 'existing', 'none')}
BOX_NAMES = {'phoenix': 'Phoenix', 'fetch': 'Fetch'}
SETUP_SCRIPT = './setup.sh'
NO_ANSWER, NO_ADDRESS = 'no answer', 'no address'
NO_SOURCE = 'no source'  # no IPTV source of the user's own yet
NOT_LISTED = ('no listings by choice', 'listings omitted')  # video without programme listings, as meant
OWN_LISTINGS, MANUAL_LISTINGS = 'own', 'manual'  # whose the listings in the guide are, beside a Dispatcharr's address
FAILED_LISTINGS = 'failed'  # those of the source in use could not be read: what is there is another's
_saving = threading.Lock()


def result(state_: str, message: str, fix: str | None = None, detail: str = '', progress: dict | None = None) -> dict:
    return {'state': state_, 'message': message, 'fix': fix, 'detail': detail, 'progress': progress}


def choices_file() -> Path:
    return state.DATA_DIR / 'setup.json'


def choices() -> dict:
    """What the user chose on the Setup page: the steps skipped, and the addresses of the IPTV parts"""
    kept = saved_connection.load(choices_file())
    skipped = kept.get('skipped')
    return {'skipped': [step for step in OPTIONAL if isinstance(skipped, list) and step in skipped],
            **{name: kept.get(name) if kept.get(name) in allowed else '' for name, allowed in HAVE.items()},
            **{name: str(kept.get(name) or '') for name in ADDRESSES},
            'iptv_confirmed': kept.get('iptv_confirmed') is True,
            'iptv_no_listings': kept.get('iptv_no_listings') is True,  # carrying on without listings was chosen
            'iptv_verified': _count(kept.get('iptv_verified')),  # channels an admin login last saw on the box
            'listings_for': str(kept.get('listings_for') or ''),
            'iptv_unlisted': _count(kept.get('iptv_unlisted')),  # of those, the ones with no guide linked then
            'name_ending': str(kept.get('name_ending') or ''),  # what was added to the IPTV channels' names
            'profile': str(kept.get('profile') or ''),  # the Dispatcharr channel profile to take, if not all channels
            'guide_seen': str(kept.get('guide_seen') or ''),  # the box whose TV was said to show the guide
            'guide_restored': str(kept.get('guide_restored') or '')}  # and the one put back to its own guide


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def listings_path(profile: str) -> str:
    """Where Dispatcharr serves the listings of all its channels, or of a profile's"""
    return '/output/epg' + ('/' + quote(profile, safe='') if profile else '')


def listings_source(url: str, chosen: dict) -> str:
    """Whose listings an address is: Dispatcharr's, by its address without the query, or one typed in"""
    dispatcharr_url = chosen['dispatcharr_url']
    if dispatcharr_url and url.startswith(dispatcharr_url + '/output/epg'):
        return url.split('?')[0]
    return MANUAL_LISTINGS


def _stale(chosen: dict, mode: str) -> bool:
    """Whether the listings in the guide are those of a source that is no longer the one in use. Ones typed in by
    the user, or added before this was kept, are left as they are."""
    kept = chosen['listings_for']
    if kept in ('', MANUAL_LISTINGS):
        return False
    if mode == 'existing':
        return kept != OWN_LISTINGS
    return unquote(kept) != unquote(chosen['dispatcharr_url'] + listings_path(chosen['profile']))


def origin(value: str) -> str:
    """http(s)://host[:port] of what was typed, or ValueError. A path, query or login is not kept."""
    value = value.strip()
    if not value:
        return ''
    parts = urlsplit(value if '://' in value else '//' + value)
    scheme = parts.scheme or 'http'  # the parts run on the home network
    host, port = parts.hostname or '', parts.port  # port raises ValueError for one that is no number
    if scheme not in ('http', 'https') or parts.username or parts.password \
            or not re.fullmatch(r'[a-z0-9]([a-z0-9.-]{0,198}[a-z0-9])?', host):
        raise ValueError('not an http or https address')
    return f'{scheme}://{host}' + (f':{port}' if port else '')


def _said_of_the_guide(given: dict, epg: str | None) -> dict:
    """What was said of the guide on the TV, kept with the address of the box it was said of"""
    said = {}
    for name in ('guide_seen', 'guide_restored'):
        if name in given:
            saved = saved_connection.load(connections.connection_file())
            address = saved_connection.of_type(saved, saved_connection.PHOENIX).get('address', '')
            said[name] = address if given[name] is True else ''
    if said.get('guide_restored'):
        said['guide_seen'] = ''
    if epg in ('setup', 'own'):  # another guide is wanted again
        said['guide_restored'] = ''
    return said


def _said_of_iptv(given: dict) -> dict:
    """What was said of the IPTV source, and what was last seen of it"""
    said = {name: given[name] is True for name in ('iptv_confirmed', 'iptv_no_listings') if name in given}
    for name in ('iptv_verified', 'iptv_unlisted'):
        if name in given:
            said[name] = _count(given[name])
    for name in ('listings_for', 'profile', 'name_ending'):
        if name in given:
            said[name] = str(given[name] or '').strip()
            if len(said[name]) > 200:
                raise ValueError('That is too long')
    return said


def _chosen(given: dict) -> dict:
    """The choices given, each checked"""
    found = {name: given[name] for name in HAVE if name in given}
    if any(value not in ('', *HAVE[name]) for name, value in found.items()):
        raise ValueError('That is not one of the choices')
    found.update(_said_of_iptv(given))
    found.update(_said_of_the_guide(given, found.get('epg')))
    if 'skipped' in given:
        if not isinstance(given['skipped'], list):
            raise ValueError('skipped must be a list')
        found['skipped'] = [step for step in OPTIONAL if step in given['skipped']]
    for name in (name for name in ADDRESSES if name in given):
        try:
            found[name] = origin(str(given[name] or ''))
        except ValueError:
            raise ValueError('Give an address such as http://dispatcharr.example.lan:9191') from None
    return found


def _another_source(before: dict, found: dict) -> bool:
    """Whether the choices take IPTV from somewhere else: what was first given is not a change"""
    return any(name in found and found[name] != before[name] and (before[name] or name == 'profile')
               for name in ('iptv', 'profile', *ADDRESSES))


def choose(given: dict) -> None:
    """Keeps the choices given, beside those made before. ValueError says which is not right."""
    with _saving:
        before, found = choices(), _chosen(given)
        # turning IPTV off leaves the guide as it was: else it would go to Standard, which rules IPTV out
        if found.get('iptv') == 'none' and not before['epg'] and _have(before, '')['iptv'] != 'none':
            found['epg'] = 'setup'
        # what was seen to work was of the source as it was then
        if _another_source(before, found):
            found = {'iptv_confirmed': False, 'iptv_no_listings': False, 'iptv_verified': 0, **found}
        saved_connection.save(choices_file(), {**before, **found})


def _phoenix_box(settings: dict) -> dict:
    test = phoenix.probe_settings(settings)
    if not test['ok']:
        return result(PROBLEM, test['message'], detail=str(test['error']))
    detail = f"Tvheadend {test.get('version', '')}"
    if test['message']:  # it can watch but not record
        return result(PROBLEM, test['message'], detail=detail + ', cannot record')
    return result(OK, f"Connected to your Phoenix box: {test['channels']} channels", detail=detail)


def _fetch_box() -> dict:
    """The connection in use is looked at: a second login to Fetch would drop it"""
    backend = state.backend
    if backend is None or not backend.is_connected:
        if state.startup_error == problems.NO_BOX:
            return result(TODO, 'Connect your box', detail=problems.NO_BOX)
        return result(PROBLEM, problems.explain(state.startup_error), detail=str(state.startup_error))
    count = max((len(box.dvb_channels) for box in backend.get_boxes().values()), default=0)
    if not count:
        return result(PROBLEM, 'Connected to Fetch, but the box has not sent its channels. Check that it is on',
                      detail='no channels')
    return result(OK, f'Connected to your Fetch box: {count} channels')


def box(saved: dict) -> dict:
    if state.switching:
        return result(TODO, 'The box is being changed. Check again in a moment', detail='SWITCHING')
    if saved.get('type') == saved_connection.PHOENIX:
        return _phoenix_box(saved_connection.of_type(saved, saved_connection.PHOENIX))
    return _fetch_box()


def pictures() -> dict:
    if state.pictures is None:
        return result(TODO, 'EPG-Art-Enhancer is not set up, so there are no pictures', SETUP_SCRIPT, 'none')
    found = state.pictures.has_artwork()
    if found is None:
        return result(PROBLEM, 'EPG-Art-Enhancer does not answer. If it has just started, wait a few minutes',
                      'docker compose logs --tail=50 epg-art-enhancer', NO_ANSWER)
    if not found:
        fix = None if state.pictures.token else SETUP_SCRIPT  # with the token, the key is given on this page
        return result(TODO, 'Add a free TMDB key for posters, ratings and cast', fix, 'no key')
    return result(OK, 'Additional artwork and show details are retrieved')


def _box_read(readers: dict, address: str) -> str | None:
    """When the box last read the guide, in words, from who has read it: {address: seconds ago}. None if it has not."""
    with contextlib.suppress(OSError):  # readers are known by IP address
        address = socket.gethostbyname(address)
    seconds = readers.get(address)
    if not isinstance(seconds, int):
        return None
    minutes = seconds // 60
    if minutes >= 120:
        return f'Your box last read it {minutes // 60} hours ago'
    return f'Your box last read it {minutes} minutes ago' if minutes >= 2 else 'Your box last read it just now'


def guide(box_address: str = '', own: bool = False) -> dict:
    """box_address: the Phoenix box that is to read it"""
    found = state.pictures.guide() if state.pictures else None
    if found is None:
        return result(TODO if state.pictures is None else PROBLEM,
                      'EPG-Art-Enhancer is not answering, so there is no guide for the TV', SETUP_SCRIPT, NO_ANSWER)
    if not found.get('can_change'):
        return result(TODO, 'The TV guide is not switched on', SETUP_SCRIPT, NO_ADDRESS)
    if not found.get('guide') or own and found['guide'] in (found.get('guides') or []):
        return result(TODO, 'Enter the address of your own guide' if own else 'Choose the guide for your area',
                      detail='not chosen')
    return _built(found, box_address)


def _built(found: dict, box_address: str) -> dict:
    """The state of the guide that has been chosen"""
    built = state.pictures.guide_built()
    if built is None:
        return result(PROBLEM, 'The guide cannot be read from EPG-Art-Enhancer', detail='unreadable')
    if found.get('changing') or not built:
        return result(TODO, 'The guide is being built. This can take several minutes', detail='building',
                      progress={'done': 0, 'total': 0})
    # built: the first of the two steps is done, and what is left is to show it on the TV
    return {**_on_the_tv(found, box_address), 'built': True}


def _on_the_tv(found: dict, box_address: str) -> dict:
    """Whether the box has the guide that is built"""
    if not box_address:
        return result(TODO, 'The guide is built. Connect your box, so that it can be seen reading it', detail='no box')
    readers = found.get('readers')
    when = _box_read(readers, box_address) if isinstance(readers, dict) else None
    if when is not None:
        return result(OK, 'The guide is built. ' + when)
    if choices()['guide_seen'] == box_address:
        return result(OK, 'The guide is built, and your TV shows it')
    if not isinstance(readers, dict):
        message = ('The guide is built, but whether your box reads it cannot be told. If your TV shows it, press My TV '
                   'shows it')
        return {**result(TODO, message, detail='readers unknown'), 'confirm': 'guide_seen'}
    message = ('The guide is built, but your box has not been seen to read it. If your TV shows it, press My TV shows '
               'it. If not, copy the command in step 2, Show it on your TV, and run it in a terminal on your '
               'computer')
    return {**result(TODO, message, detail='not read'), 'confirm': 'guide_seen'}


def channel_scan() -> dict:
    """How far the scan of the box's channels is, or what it found"""
    scanner = state.scanner
    if scanner is not None and scanner.running:
        now = scanner.status()
        total, index = now['total'], now['index']
        message = f'Testing channel {index} of {total}' if total else 'Starting the scan'
        if now['current']:
            message += f": {now['current']['name']}"
        if now['waiting']:
            message += f". {now['waiting']}"
        return result(TODO, message, detail='scanning',
                      progress={'done': max(index - 1, 0), 'total': total})
    if scanner is not None and scanner.status()['error']:
        return result(PROBLEM, 'The channel scan failed: ' + scanner.status()['error'], detail='failed')
    # only those the box offers now: the results of channels it has dropped, or of another box, are kept too
    offered = {str(c.id) for box_ in state.backend.get_boxes().values() for c in channels.candidates(box_.dvb_channels)}
    tested = len(offered & {r.channel_id for r in for_box.channel_settings().results})
    if not tested:
        return result(TODO, 'A scan finds which of your channels work. Start it from the Channels page',
                      detail='not run')
    count = f'All {tested}' if tested == len(offered) else f'{tested} of {len(offered)}'
    return result(OK, f'{count} channels have been tested', detail=f'{tested} of {len(offered)} tested')


def _ask(address: str) -> bytes | None:
    """The first of what is at an address, or None when it does not answer with 200. Redirects are not followed."""
    try:
        with requests.get(address, timeout=TIMEOUT_SEC, stream=True, allow_redirects=False) as answer:
            if answer.status_code != 200:
                return None
            return next(answer.iter_content(MAX_BYTES), b'')
    except OSError as err:  # requests' own errors are OSErrors too
        logger.warning('A setup check got no answer: %s', type(err).__name__)
        return None


def dispatcharr(address: str) -> dict:
    if not address:
        return result(TODO, 'Dispatcharr: give its address to check it', detail=NO_ADDRESS)
    try:
        version = str(json.loads(_ask(address + '/api/core/version/') or b'null')['version'])
    except (ValueError, KeyError, TypeError):
        version = ''
    if not re.fullmatch(r'\d+(\.\d+){1,3}', version):
        return result(PROBLEM, 'Dispatcharr does not answer at that address', detail=NO_ANSWER)
    return result(OK, f'Dispatcharr {version} answers', detail=version)


def relay(address: str) -> dict:
    if not address:
        return result(TODO, 'Relay: give its address to check it', detail=NO_ADDRESS)
    if (_ask(address + '/health') or b'').strip() != b'ok':
        return result(PROBLEM, 'The relay does not answer at that address', detail=NO_ANSWER)
    return result(OK, 'The relay answers')


def imported(settings: dict, relay_url: str, confirmed: bool = False, only: set | None = None,
             verified: int = 0, guided: bool = False) -> dict:
    """Whether channels that come through the relay are on the box: answering parts are no use without them.
    verified: how many an admin login saw, for a saved login that cannot look. guided: they are meant to have
    listings, so it is said when the box has yet to link them."""
    if not settings.get('address') or not relay_url:
        return result(TODO, 'No IPTV channels are on your box yet', detail='not added')
    client = tvheadend.Tvheadend(settings['address'], settings.get('port') or 9981, settings.get('username') or '',
                                 settings.get('password') or '')
    try:
        ours = _on_box(client, relay_url, only)
        unlisted = _unlisted(client, ours) if guided and ours else 0
    except tvheadend.NotAllowed:
        return _unverified(verified, confirmed, unlisted=choices()['iptv_unlisted'] if guided else 0)
    except tvheadend.TvheadendError as error:
        return result(PROBLEM, f'Your box could not be asked for its IPTV channels: {error}', detail=error.code)
    finally:
        client.close()
    return _linked(_counted(len(ours), confirmed), len(ours), unlisted)


def _grid(client, name: str) -> list:
    return client.get(name, limit=1000000, hidemode='none').get('entries') or []


def _on_box(client, relay_url: str, only: set | None) -> list:
    """The multiplexes of the box's channels that come through the relay"""
    ours = []
    for mux in _grid(client, 'mpegts/mux/grid'):
        url = str(mux.get('iptv_url') or '')
        if mux.get('num_chn') and _through_relay(url, relay_url) and (only is None or url.split('/')[-1] in only):
            ours.append(mux)
    return ours


def _unlisted(client, muxes: list) -> int:
    """How many of those channels the box has linked no listings to"""
    wanted = {mux.get('uuid') for mux in muxes} - {None}
    services = {s.get('uuid') for s in _grid(client, 'mpegts/service/grid') if s.get('multiplex_uuid') in wanted}
    return sum(1 for channel in _grid(client, 'channel/grid')
               if services.intersection(channel.get('services') or []) and not channel.get('epggrab'))


def _linked(found: dict, count: int, unlisted: int) -> dict:
    """Says what the box has yet to do with the listings of channels that are on it"""
    if not unlisted or found['state'] != OK:
        return found
    found = {**found, 'note': True, 'unlisted': unlisted}  # said on the IPTV page too: no numbered step covers it
    if unlisted >= count:
        message = (f"{found['message']}, but the box has no guide for any of them yet. It picks up listings every "
                   '12 hours, once it has been given the guide')
        return {**found, 'state': TODO, 'message': message}
    return {**found, 'message': f"{found['message']}. {unlisted} have no guide on the box yet: it picks up listings "
                                'every 12 hours, and some channels have none'}


def _unverified(verified: int, confirmed: bool, unlisted: int) -> dict:
    """For a saved login that cannot look: what an admin one saw, if it has been asked"""
    if verified:
        found = _counted(verified, confirmed)  # one alone still has to be seen to work
        if found['state'] != OK:
            return found
        words = '1 IPTV channel was' if verified == 1 else f'{verified} IPTV channels were'
        found = {**found, 'message': f'{words} on your box when last checked with an admin login', 'confirm': 'verify'}
        return _linked(found, verified, unlisted)
    message = ('Whether your IPTV channels are on the box cannot be checked with the saved login. That does not mean '
               'adding them failed. Check once with an admin login')
    return {**result(TODO, message, detail='NOT_ALLOWED'), 'confirm': 'verify'}


def verify(user: str, password: str) -> None:
    """Looks at the box once with an admin login, which is not kept, and keeps how many channels it saw"""
    chosen = choices()
    saved = saved_connection.load(connections.connection_file())
    settings = {**saved_connection.of_type(saved, saved_connection.PHOENIX), 'username': user, 'password': password}
    only = None
    mode = _have(chosen, saved.get('type') or '')['iptv']
    if mode == 'existing':
        from services import relay_setup  # it reads this module's choices
        try:
            only = set(relay_setup.call('/setup/playlist')['ids'])
        except (relay_setup.Refused, KeyError, TypeError) as err:
            raise ValueError("The relay could not say which channels are your source's") from err
    guided = not chosen['iptv_no_listings'] and not _omitted(mode)
    found = imported(settings, chosen['relay_url'], True, only, guided=guided)
    if found.get('confirm') == 'verify':
        raise ValueError('That login cannot list the channels either: use an admin one')
    if found['state'] == PROBLEM:
        raise ValueError(found['message'])
    if not found.get('count'):
        raise ValueError('No IPTV channels of this source are on your box yet')
    choose({'iptv_verified': found['count'], 'iptv_unlisted': found.get('unlisted', 0)})


def _counted(count: int, confirmed: bool) -> dict:
    if not count:
        return result(TODO, 'No IPTV channels are on your box yet. Press Set up to add one to try, then the rest',
                      detail='0 channels')
    if count == 1 and not confirmed:  # the one to try: has it been seen to work?
        found = result(TODO, '1 IPTV channel is on your box. Play it on the TV, then press Set up and say if it works',
                       detail='1 channels')
    else:
        words = '1 IPTV channel is' if count == 1 else f'{count} IPTV channels are'
        found = result(OK, f'{words} on your box', detail=f'{count} channels')
    return {**found, 'count': count}


def own_source(settings: dict, relay_url: str, confirmed: bool, verified: int = 0, guided: bool = False) -> dict:
    """For a source of the user's own: whether the relay has one, and which of its channels are on the box. Those of
    Dispatcharr that are there too are not counted."""
    from services import relay_setup  # it reads this module's choices
    try:
        ids = set(relay_setup.call('/setup/playlist')['ids'])
    except relay_setup.Refused as err:
        return result(PROBLEM if relay_url else TODO, str(err), detail=NO_SOURCE)
    except (KeyError, TypeError):
        ids = set()
    if not ids:
        return result(TODO, 'Press Set up and give your IPTV source', detail=NO_SOURCE)
    # a source given without listings has none for the box to link
    return imported(settings, relay_url, confirmed, ids, verified, guided and not _omitted('existing'))


def _through_relay(url: str, relay_url: str) -> bool:
    """Whether a channel's address is one at the relay: its port, then a channel's id alone. The host may be written
    another way than the one given here."""
    try:
        found, relay_port = urlsplit(url), urlsplit(relay_url).port
        return found.port == relay_port and bool(CHANNEL_PATH.fullmatch(found.path))
    except ValueError:
        return False


def defaults() -> dict:
    """Where ./setup.sh put Dispatcharr and the relay, for the forms to start from: it moves a port that is in use.
    `host` is '' when not known: the page then takes the one it was opened at."""
    def port(name: str, usual: int) -> int:
        value = os.getenv(name, '').strip()
        return int(value) if value.isascii() and value.isdigit() and 0 < int(value) < 65536 else usual

    return {'host': os.getenv('BIND_ADDRESS', '').strip(), 'dispatcharr_port': port('DISPATCHARR_PORT', 9191),
            'relay_port': port('RELAY_PORT', 5007)}


def _omitted(mode: str) -> bool:
    """Whether the user's own source was given without listings"""
    if mode != 'existing':
        return False
    from services import relay_setup  # it reads this module's choices
    try:
        settings = relay_setup.call('/setup/settings')
    except relay_setup.Refused:
        return False
    return bool(settings.get('playlist')) and not settings.get('guide')


def _video_only(why: str, detail: str) -> dict:
    """Done, but said on the step's card too: its channels show no programmes"""
    return {**result(OK, f'Video only: {why}', detail=detail), 'note': True}


def listings(mode: str = 'build') -> dict:
    """For IPTV channels: whether the guide has their listings. mode: 'build' (Dispatcharr) or 'existing'"""
    chosen = choices()
    if chosen['iptv_no_listings']:
        return _video_only('you are carrying on without programme listings', NOT_LISTED[0])
    if _omitted(mode):
        return _video_only('you gave no programme listings', NOT_LISTED[1])
    found = state.pictures.guide() if state.pictures else None
    if found is None:
        return result(PROBLEM, 'EPG-Art-Enhancer is not answering, so listings cannot be checked', detail=NO_ANSWER)
    if 'iptv' not in found:
        return result(TODO, "Add your IPTV listings on EPG-Art-Enhancer's Guide page", detail='old enhancer')
    if not found['iptv']:
        return result(TODO, 'The listings of your IPTV channels are not added yet. Press Set up to add them',
                      detail='no listings')
    if _stale(chosen, mode):
        return result(TODO, "The TV guide has the listings of another IPTV source. Press Set up to replace them",
                      detail='stale listings')
    return result(OK, f"The listings of your IPTV channels come from {found['iptv']}", detail='listings set')


def _run(check, *args) -> dict:
    try:
        return check(*args)
    except Exception:  # one part failing must not hide the others
        logger.exception('A setup check failed')
        return result(PROBLEM, 'This could not be checked: see the log', detail='error')


def _step(step_id: str, title: str, checks: list, skipped: list) -> dict:
    states = [check['state'] for check in checks]
    overall = next((state_ for state_ in (PROBLEM, TODO) if state_ in states), OK)
    if step_id in skipped and overall != OK:
        overall = SKIPPED
    return {'id': step_id, 'title': title, 'optional': step_id in OPTIONAL, 'state': overall, 'checks': checks}


def _pictures_now() -> str:
    """Before a choice is made, what the app is doing: with a TMDB key already, pictures are shown"""
    return 'enhanced' if state.pictures is not None and state.pictures.has_artwork() is True else 'normal'


def _have(chosen: dict, actual: str) -> dict:
    """What the user has and wants: what they said, or else what is most likely"""
    addresses = any(chosen[name] for name in ADDRESSES)
    box_type = chosen['box'] or actual
    iptv = chosen['iptv'] or ('build' if addresses else 'none')
    # one who has set IPTV up and said nothing of the guide has it in one that holds those channels
    have = {'box': box_type, 'epg': chosen['epg'] or ('standard' if iptv == 'none' else 'setup'),
            'pictures': chosen['pictures'] or _pictures_now(), 'iptv': iptv}
    if box_type == saved_connection.FETCH:  # only Phoenix can have another guide or IPTV: the choices are kept for it
        have.update(epg='standard', iptv='none')
    elif have['epg'] == 'standard':  # the box's own guide has no IPTV channels in it: the guide's choice leads
        have['iptv'] = 'none'
    return have


def _wanted(saved: dict, chosen: dict, have: dict, actual: str, connected: bool) -> list:
    """The steps to show, each with the checks to run for it"""
    path = have['box']
    if actual and path != actual:  # a box of the other type than the one in use: it is yet to be connected
        wanted = [('box', 'Your box', [(result, TODO, f'Connect your {BOX_NAMES[path]} box', None, 'other type')])]
    else:
        wanted = [('box', 'Your box', [(box, saved)])]
    # with standard pictures there is nothing to set up, but where they come from is still said
    standard = (result, OK, 'Artwork is only what your TV guide provides')
    checks = (pictures,) if have['pictures'] == 'enhanced' else standard
    wanted.append(('pictures', 'Artwork', [checks]))
    if path == saved_connection.PHOENIX:
        wanted += _phoenix_steps(saved, chosen, have)
    if connected and path == actual:  # last, so that it covers any channels added above
        wanted.append(('channels', 'Channel check', [(channel_scan,)]))
    return wanted


def _phoenix_steps(saved: dict, chosen: dict, have: dict) -> list:
    address = saved_connection.of_type(saved, saved_connection.PHOENIX).get('address', '')
    steps = []
    # The box's standard guide has nothing to set up (and rules IPTV out, whose channels it lacks).
    if have['epg'] == 'standard':
        if address:  # it may still be reading the guide set up before
            steps.append(('guide', "Your box's own guide", [(restore, address)]))
    else:
        title = 'TV Guide (Custom)' if have['epg'] == 'own' else 'TV Guide (Enhanced)'
        steps.append(('guide', title, [(guide, address, have['epg'] == 'own')]))
    guided = not chosen['iptv_no_listings']  # listings are meant to be on the box
    if have['iptv'] == 'build':
        checks = [(dispatcharr, chosen['dispatcharr_url']), (relay, chosen['relay_url']),
                  (imported, saved_connection.of_type(saved, saved_connection.PHOENIX), chosen['relay_url'],
                   chosen['iptv_confirmed'], None, chosen['iptv_verified'], guided),
                  (listings, 'build'), (adding,)]
        steps.append(('iptv', 'IPTV channels', checks))
    elif have['iptv'] == 'existing':  # a source of the user's own, which the relay reads
        checks = [(relay, chosen['relay_url']),
                  (own_source, saved_connection.of_type(saved, saved_connection.PHOENIX), chosen['relay_url'],
                   chosen['iptv_confirmed'], chosen['iptv_verified'], guided),
                  (listings, 'existing'), (adding,)]
        steps.append(('iptv', 'IPTV channels', checks))
    elif chosen['relay_url']:  # IPTV was set up before: its channels may still be on the box
        steps.append(('iptv', 'IPTV channels still on your box',
                      [(leftover, saved_connection.of_type(saved, saved_connection.PHOENIX), chosen['relay_url'])]))
    return steps


def restore_command(box_address: str) -> str:
    """What to run on a computer to give a Phoenix box its own guide back: as it was before the command of this app,
    where that was kept, or else the aerial guide alone. Its channel matching stays as it is."""
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', box_address):
        return ''
    program = ('import json, xmltv; s = xmltv.Store(); c = s.config(); b = s.base/\\"xmltv-before.json\\"; '
               'c.update(json.loads(b.read_text()) if b.exists() else {\\"mode\\": \\"off\\"}); s.save(c); '
               'b.unlink(missing_ok=True); print(\\"Guide restored\\")')
    return f"ssh root@{box_address} 'cd /data/native-frontend && python3 -B -c \"{program}\"'"


def restore(box_address: str) -> dict:
    """For a box that was given the enhanced guide, once the standard one is chosen again"""
    found = state.pictures.guide() if state.pictures else None
    readers = (found or {}).get('readers')
    chosen = choices()
    has_read = isinstance(readers, dict) and _box_read(readers, box_address) is not None
    used = has_read or chosen['guide_seen'] == box_address
    command = restore_command(box_address)
    if not used or chosen['guide_restored'] == box_address or not command:
        return result(OK, '', detail='idle')
    message = ('Your box is still set to the enhanced guide. To give it its own guide back, copy this command, run it '
               "in a terminal on your computer with Phoenix's root password, then press I have run it")
    return {**result(TODO, message, detail='restore'), 'command': command, 'confirm': 'guide_restored'}


def adding() -> dict:
    """Channels being added now, so that one who comes back sees how far it has got"""
    from services import relay_setup  # it reads this module's choices
    try:
        job = relay_setup.call('/setup/jobs/current')
        running, done, total = bool(job['running']), int(job['done']), int(job['total'])
    except (relay_setup.Refused, KeyError, TypeError, ValueError):
        return result(OK, '', detail='idle')
    if not running or total < 2:  # the one to try has its own step
        return result(OK, '', detail='idle')
    return result(OK, f'Setup is complete. Your channels are being scanned: {done} of {total} done. '
                  'You can leave this page and come back at any time', detail='adding',
                  progress={'done': done, 'total': total})


def leftover(settings: dict, relay_url: str) -> dict:
    """For one who no longer wants IPTV: the channels still on the box, if any"""
    found = imported(settings, relay_url, True)
    if 'count' not in found:
        return found
    message = f"{found['message']}. Remove them below, or press Skip to keep them"
    return {**result(TODO, message, detail=found['detail']), 'count': found['count']}


def _iptv_progress(steps: list, chosen: dict) -> dict:
    """How far the IPTV steps have got, for the page to show the next one"""
    checks = next((step['checks'] for step in steps if step['id'] == 'iptv'), [])
    return {'on_box': next((check['count'] for check in checks if 'count' in check), 0),
            # until a source of the user's own is given, the listings in the guide are not its
            'listings': any(check['detail'] == 'listings set' for check in checks)
            and not any(check['detail'] == NO_SOURCE for check in checks),
            'no_listings': any(check['detail'] in NOT_LISTED for check in checks),
            'confirmed': chosen['iptv_confirmed']}


def status() -> dict:
    """Every step for the box in use, checked now"""
    saved = saved_connection.load(connections.connection_file())
    chosen = choices()
    connected = state.backend is not None and state.backend.is_connected
    actual = saved.get('type') or (saved_connection.FETCH if connected else '')
    have = _have(chosen, actual)
    path = have['box']
    wanted = _wanted(saved, chosen, have, actual, connected)
    with ThreadPoolExecutor(max_workers=5) as pool:
        running = [(step_id, title, [pool.submit(_run, *check) for check in checks])
                   for step_id, title, checks in wanted]
        steps = [_step(step_id, title, [future.result() for future in futures], chosen['skipped'])
                 for step_id, title, futures in running]
    for step in steps:  # nothing being added is nothing to say
        step['checks'] = [check for check in step['checks'] if check['detail'] != 'idle']
    steps = [step for step in steps if step['checks']]
    if have['iptv'] == 'none':  # only there while there are channels to remove
        steps = [step for step in steps if step['id'] != 'iptv' or any('count' in check for check in step['checks'])]
    report = [f'FetchTVWeb {VERSION}', f"Box type: {path or 'not chosen'}",
              f"Wanted: {have['epg']} guide, {have['pictures']} pictures, {have['iptv']} IPTV"]
    for step in steps:
        report += [f"{step['id']}: {check['state']} {check['detail']}".rstrip() for check in step['checks']]
    return {'path': path, 'have': have, 'steps': steps, 'skipped': chosen['skipped'], 'defaults': defaults(),
            **{name: chosen[name] for name in ADDRESSES}, 'profile': chosen['profile'], 'report': '\n'.join(report),
            'iptv': _iptv_progress(steps, chosen)}
