"""The Setup page: each part is tested as it is now, and what is wrong is said in words.

A check is {state, message, fix, detail, progress}. `state` is ok, todo or problem. `fix` is None or a command to run.
`progress` is None, or {done, total} while something is going on (total 0 when how far cannot be told). `detail`
holds only codes and versions, as it goes into the report that a user may pass on: no address, name or key.
"""
from __future__ import annotations

import json
import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlsplit

import requests

import connections
import state
from backends import phoenix, problems
from release_version import VERSION
from scanning import channels, for_box
from storage import saved_connection

logger = logging.getLogger(__name__)

OK, TODO, PROBLEM, SKIPPED = 'ok', 'todo', 'problem', 'skipped'
TIMEOUT_SEC = (2, 5)
MAX_BYTES = 4096
ADDRESSES = ('dispatcharr_url', 'relay_url')  # what the IPTV step is given
OPTIONAL = ('pictures', 'channels', 'guide', 'iptv')
SETUP_SCRIPT = './setup.sh'
NO_ANSWER, NO_ADDRESS = 'no answer', 'no address'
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
            **{name: str(kept.get(name) or '') for name in ADDRESSES}}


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


def choose(given: dict) -> None:
    """Keeps the choices given, beside those made before. ValueError says which is not right."""
    with _saving:
        kept = choices()
        if 'skipped' in given:
            if not isinstance(given['skipped'], list):
                raise ValueError('skipped must be a list')
            kept['skipped'] = [step for step in OPTIONAL if step in given['skipped']]
        for name in ADDRESSES:
            if name in given:
                try:
                    kept[name] = origin(str(given[name] or ''))
                except ValueError:
                    raise ValueError('Give an address such as http://dispatcharr.example.lan:9191') from None
        saved_connection.save(choices_file(), kept)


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
        return result(TODO, 'Add a free TMDB key for posters, ratings and cast', SETUP_SCRIPT, 'no key')
    return result(OK, 'Pictures and show details are on')


def guide() -> dict:
    found = state.pictures.guide() if state.pictures else None
    if found is None:
        return result(TODO if state.pictures is None else PROBLEM,
                      'EPG-Art-Enhancer is not answering, so there is no guide for the TV', SETUP_SCRIPT, NO_ANSWER)
    if not found.get('can_change'):
        return result(TODO, 'The TV guide is not switched on', SETUP_SCRIPT, NO_ADDRESS)
    if not found.get('guide'):
        return result(TODO, 'Choose the guide for your area', detail='not chosen')
    built = state.pictures.guide_built()
    if built is not None and (found.get('changing') or not built):
        return result(TODO, 'The guide is being built. This can take several minutes', detail='building',
                      progress={'done': 0, 'total': 0})
    if built is None:
        return result(PROBLEM, 'The guide cannot be read from EPG-Art-Enhancer', detail='unreadable')
    return result(OK, 'The guide is built. Whether your box uses it shows only on the TV')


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


def status() -> dict:
    """Every step for the box in use, checked now"""
    saved = saved_connection.load(connections.connection_file())
    chosen = choices()
    connected = state.backend is not None and state.backend.is_connected
    path = saved.get('type') or (saved_connection.FETCH if connected else '')
    wanted = [('box', 'Your box', [(box, saved)]), ('pictures', 'Pictures', [(pictures,)])]
    if connected:
        wanted.append(('channels', 'Channel check', [(channel_scan,)]))
    if path == saved_connection.PHOENIX:
        wanted += [('guide', 'Guide on the TV', [(guide,)]),
                   ('iptv', 'IPTV channels', [(dispatcharr, chosen['dispatcharr_url']), (relay, chosen['relay_url'])])]
    with ThreadPoolExecutor(max_workers=5) as pool:
        running = [(step_id, title, [pool.submit(_run, *check) for check in checks])
                   for step_id, title, checks in wanted]
        steps = [_step(step_id, title, [future.result() for future in futures], chosen['skipped'])
                 for step_id, title, futures in running]
    report = [f'FetchTVWeb {VERSION}', f"Box type: {path or 'not chosen'}"]
    for step in steps:
        report += [f"{step['id']}: {check['state']} {check['detail']}".rstrip() for check in step['checks']]
    return {'path': path, 'steps': steps, 'skipped': chosen['skipped'],
            **{name: chosen[name] for name in ADDRESSES}, 'report': '\n'.join(report)}
