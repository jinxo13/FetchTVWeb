"""The Settings page: finding, testing, saving and pairing a box, and the enhancer's TV guide."""
import os
import re

import flask
from flask import Blueprint, request

import connections
import replies
import state
from backends import discovery, fetch, phoenix, phoenix_page, problems
from services import guide_picker, setup_checks
from storage import saved_connection

bp = Blueprint('settings', __name__)

COMPOSE_ENHANCER = 'http://epg-art-enhancer:8080'  # as docker-compose.yaml has it: only containers reach it there
SAVE_FIRST = 'Save the Phoenix box\'s settings first'


def _settings_response(body: dict, status: int = 200):
    """As __valid_response, but with no permission for other sites to read it"""
    response = flask.jsonify(body)
    response.status_code = status
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.get("/settings")
def get_settings():
    return _settings_response(saved_connection.public(saved_connection.load(connections.connection_file()),
                                                 seen=saved_connection.last_box(connections.last_box_file())))


@bp.post("/settings/test")
def test_settings():
    given = replies.posted()
    if given is None:
        return _settings_response({'error': 'Send the settings as JSON'}, 400)
    saved = saved_connection.load(connections.connection_file())
    try:
        if given.get('type') != saved_connection.FETCH:
            found = saved_connection.of_type(saved, saved_connection.PHOENIX)
            settings = saved_connection.phoenix_settings(given, found)
            return _settings_response(phoenix.probe_settings(settings))
        kept = saved_connection.of_type(saved, saved_connection.FETCH)
        settings = saved_connection.fetch_settings(given, kept)
    except saved_connection.SettingsError as err:
        return _settings_response({'error': str(err)}, 400)
    if not state.switch_lock.acquire(blocking=False):
        return _settings_response({'error': 'The settings are being changed'}, 409)
    try:
        current = state.backend if state.backend is not None and state.backend.capabilities['scan_records'] else None
        return _settings_response(fetch.probe(settings, kept, current, connections.create_client,
                                                      saved_connection.last_box(connections.last_box_file())))
    finally:
        state.switch_lock.release()


@bp.get("/settings/guide")
def get_guide_source():
    """The TV guide EPG-Art-Enhancer builds on, and those it offers; not available without an enhancer that can say"""
    found = state.pictures.guide() if state.pictures else None
    if found is None:
        return _settings_response({'available': False})
    return _guide_response(found)


def _enhancer_address() -> str:
    """Where players and browsers reach the enhancer: PUBLIC_URL or BIND_ADDRESS when it is the one that Compose starts,
    else EPG_ART_ENHANCER_URL. '' when it is not known."""
    def given(name: str) -> str:
        return os.getenv(name, '').strip().rstrip('/')
    bound = given('BIND_ADDRESS')
    if given('PUBLIC_URL'):
        address = given('PUBLIC_URL')
    elif given('EPG_ART_ENHANCER_URL') != COMPOSE_ENHANCER:
        address = given('EPG_ART_ENHANCER_URL')
    else:
        address = f"http://{bound}:{given('EPG_PORT') or 5006}" if bound else ''
    return address if re.match(r'https?://', address) else ''


def _phoenix_command(saved: dict, address: str) -> str:
    """What to run on a computer for the saved Phoenix box to use the guide at `address`: its TV menu takes no
    address of the user's own. '' when either holds a character that would need quoting."""
    box = saved_connection.of_type(saved, saved_connection.PHOENIX).get('address', '')
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9.-]*', box) or not re.fullmatch(r'https?://[A-Za-z0-9._:/-]+', address):
        return ''
    # what was there is kept first, once, so that choosing the standard guide can put it back
    program = (f'import json, xmltv; s = xmltv.Store(); c = s.config(); b = s.base/\\"xmltv-before.json\\"; '
               f'b.exists() or c.get(\\"url\\") == \\"{address}/guide.xml\\" or b.write_text(json.dumps('
               '{k: c[k] for k in (\\"url\\", \\"mode\\", \\"hours\\") if k in c})); '
               f'c.update(url=\\"{address}/guide.xml\\", mode=\\"supplement\\"); s.save(c); print(\\"Guide saved\\")')
    return f"ssh root@{box} 'cd /data/native-frontend && python3 -B -c \"{program}\"'"


def _guide_response(found: dict):
    """What the page shows of the enhancer: its guide, where that came from, and whether it has pictures"""
    guides, guide = found.get('guides') or [], found.get('guide')
    saved = saved_connection.load(connections.connection_file())
    address = _enhancer_address()
    shown = {name: value for name, value in found.items() if name != 'readers'}  # the Setup checks' business
    # an enhancer that says which IPTV guide it adds is new enough to take a key
    return _settings_response({**shown, 'available': True, 'address': address,
                               'can_set_key': bool(state.pictures.token) and 'iptv' in found,
                               'phoenix_command': _phoenix_command(saved, address) if guide else '',
                               'pictures': state.pictures.has_artwork(),
                               'for_phoenix': saved.get('type') == saved_connection.PHOENIX,
                               'picked': bool(guide) and guide == guide_picker.picked(),
                               'suggested': '' if guide else guide_picker.suggest(guides)[0]})


@bp.post("/settings/guide")
def set_guide_source():
    """Chooses that guide: select one offered (guide), enter an address (url), or go back to its own setting. Or adds
    the listings of IPTV channels from an address (iptv), or stops adding them (iptv-none)."""
    given = replies.posted()
    if given is None or given.get('action') not in ('select', 'enter', 'setting', 'iptv', 'iptv-none'):
        return _settings_response({'error': 'Send the guide as JSON, with an action'}, 400)
    if state.pictures is None:
        return _settings_response({'error': 'EPG-Art-Enhancer is not set up'}, 409)
    choice = {name: str(given.get(name) or '')[:2000] for name in ('action', 'guide', 'url')}
    found = state.pictures.choose_guide(choice)
    if found.get('error'):
        return _settings_response({'error': str(found['error'])}, 422)
    if not choice['action'].startswith('iptv'):
        guide_picker.picked_file().unlink(missing_ok=True)  # it is the user's own choice now
    else:  # whose listings the guide has now, to tell when another source is taken up
        source = setup_checks.listings_source(str(choice.get('url') or ''), setup_checks.choices()) \
            if choice['action'] == 'iptv' else ''
        setup_checks.choose({'listings_for': source, 'iptv_no_listings': False})
    return _guide_response(found)


@bp.post("/settings/pictures")
def set_pictures_key():
    """Gives EPG-Art-Enhancer the TMDB key, which it tries before keeping. The key is not kept here."""
    key = (replies.posted() or {}).get('key')
    if not isinstance(key, str) or not re.fullmatch(r'[A-Za-z0-9._-]{16,2000}', key.strip(), re.ASCII):
        return _settings_response({'error': 'That is not a TMDB key. Copy the API Key, or the Read Access Token'}, 400)
    if state.pictures is None or not state.pictures.token:
        return _settings_response({'error': 'Run ./setup.sh on the server first, then ./restart.sh'}, 409)
    error = state.pictures.set_key(key.strip())
    if error:
        return _settings_response({'error': error}, 422)
    return _settings_response({'result': 'saved'})


@bp.post("/settings/find")
def find_box():
    """Looks for boxes of the type given (Tvheadend servers unless it is fetch): the Fetch box's last address, then
    the network given, or else the home network. When there is none, those of the other type are given as `others`: a
    Fetch box may have been moved to Phoenix."""
    given = replies.posted()
    if given is None:
        return _settings_response({'error': 'Send the request as JSON'}, 400)
    asked = given.get('network') or ''
    try:
        network = discovery.network_of(asked) if asked else discovery.home_network(request.remote_addr or '')
    except discovery.SearchError as err:
        return _settings_response({'error': str(err)}, 400)
    last = saved_connection.last_box(connections.last_box_file())
    addresses = [last] if last and not asked else []
    addresses += [str(host) for host in network.hosts()] if network else []
    if not addresses:
        return _settings_response({'found': [], 'network': ''})
    if not state.find_lock.acquire(blocking=False):
        return _settings_response({'error': 'A search is already running'}, 409)
    try:
        kind, other = saved_connection.FETCH, saved_connection.PHOENIX
        if given.get('type') != kind:
            kind, other = other, kind
        found = discovery.find_type(addresses, kind)
        others = [] if found else discovery.find_type(addresses, other)
    finally:
        state.find_lock.release()
    answer = {'found': found, 'network': str(network) if network else ''}
    if others:
        answer['others'] = others
    return _settings_response(answer)


@bp.post("/settings")
def save_settings():
    """Tests the settings, keeps them and switches to that box. Settings that do not work are not kept."""
    given = replies.posted()
    if given is None or given.get('type') not in (saved_connection.FETCH, saved_connection.PHOENIX):
        return _settings_response({'error': 'Send the settings as JSON, with type fetch or phoenix'}, 400)
    if not state.switch_lock.acquire(blocking=False):
        return _settings_response({'error': 'The settings are already being changed'}, 409)
    try:
        if state.scanner is not None and state.scanner.running:
            return _settings_response({'error': 'Stop the channel scan first'}, 409)
        saved = saved_connection.load(connections.connection_file())
        if given['type'] == saved_connection.PHOENIX:
            found = saved_connection.of_type(saved, saved_connection.PHOENIX)
            settings = saved_connection.phoenix_settings(given, found)
            test = phoenix.probe_settings(settings)
            if not test['ok']:
                return _settings_response({'error': test['message'], 'test': test}, 422)
            keep = saved_connection.keep_both(settings, saved)
            saved_connection.save(connections.connection_file(), keep)
            state.switching = True
            connections.connect(settings)
        else:
            # Fetch cannot be tried without logging in, so the box in use comes back if the login fails
            settings = saved_connection.fetch_settings(given, saved_connection.of_type(saved, saved_connection.FETCH))
            state.switching = True
            connections.connect(settings)
            if not state.backend.is_connected:
                error = state.startup_error if state.startup_error != problems.NO_BOX else problems.NO_LOGIN
                connections.connect(saved)
                return _settings_response({'error': problems.explain(error)}, 422)
            keep = saved_connection.keep_both(settings, saved)
            saved_connection.save(connections.connection_file(), keep)
        setup_checks.choose({'box': ''})  # the type chosen on the Setup page is now the one saved
        seen = saved_connection.last_box(connections.last_box_file())
        return _settings_response({'result': 'saved', **saved_connection.public(keep, seen=seen)})
    except saved_connection.SettingsError as err:
        return _settings_response({'error': str(err)}, 400)
    finally:
        state.switching = False
        state.switch_lock.release()


@bp.post("/settings/pair/start")
def show_pairing_code():
    """Has the saved Phoenix box show a code on the TV, to pair with its own web page"""
    if replies.posted() is None:
        return _settings_response({'error': 'Send the request as JSON'}, 400)
    settings = saved_connection.of_type(saved_connection.load(connections.connection_file()), saved_connection.PHOENIX)
    if not settings:
        return _settings_response({'error': SAVE_FIRST}, 409)
    try:
        phoenix_page.show_code(settings['address'])
    except phoenix_page.PageError as err:
        return _settings_response({'error': str(err)}, 502)
    return _settings_response({'result': 'shown'})


@bp.post("/settings/pair")
def pair_box():
    """Pairs with the saved Phoenix box, given the code on the TV, and keeps the token the box gives"""
    given = replies.posted()
    code = (given or {}).get('code')
    if not isinstance(code, str) or not re.fullmatch(r'\d{6}', code.strip(), re.ASCII):
        return _settings_response({'error': 'Type the six digits shown on the TV'}, 400)
    if not state.switch_lock.acquire(blocking=False):
        return _settings_response({'error': 'The settings are being changed'}, 409)
    try:
        saved = saved_connection.load(connections.connection_file())
        settings = saved_connection.of_type(saved, saved_connection.PHOENIX)
        if not settings:
            return _settings_response({'error': SAVE_FIRST}, 409)
        token = phoenix_page.pair(settings['address'], code.strip())
        kept = saved if saved.get('type') == saved_connection.PHOENIX else saved['other']
        kept['web_token'] = token
        saved_connection.save(connections.connection_file(), saved)
        version = state.backend.use_web_token(token) if state.backend else ''
        return _settings_response({'result': 'paired', 'version': version})
    except phoenix_page.PageError as err:
        return _settings_response({'error': str(err)}, 502)
    finally:
        state.switch_lock.release()
