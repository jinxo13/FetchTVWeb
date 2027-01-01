"""The Setup page: what state each part is in, and what the user chose there."""
import contextlib
from urllib.parse import urlencode

import flask
from flask import Blueprint

import replies
import state
from services import dispatcharr, relay_setup, setup_checks

bp = Blueprint('setup', __name__)


def _response(body: dict, status: int = 200):
    """With no permission for other sites to read it"""
    response = flask.jsonify(body)
    response.status_code = status
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.get('/setup/status')
def setup_status():
    return _response(setup_checks.status())


@bp.post('/setup/choices')
def setup_choices():
    given = replies.posted()
    if given is None:
        return _response({'error': 'Send the choices as JSON'}, 400)
    try:
        setup_checks.choose(given)
    except ValueError as err:
        return _response({'error': str(err)}, 400)
    return _response(setup_checks.status())


def _relay(work):
    """The work's answer, or why it cannot be done"""
    try:
        return _response(work())
    except relay_setup.Refused as err:
        return _response({'error': str(err)}, err.status)


def _given() -> dict:
    given = replies.posted()
    if given is None:
        raise relay_setup.Refused('Send the request as JSON', 400)
    return given


@bp.get('/setup/iptv')
def iptv_state():
    return _relay(lambda: {'settings': relay_setup.call('/setup/settings'),
                           'job': relay_setup.call('/setup/jobs/current')})


@bp.post('/setup/iptv/settings')
def iptv_settings():
    def save():
        given = _given()
        try:
            source = setup_checks.origin(str(given.get('dispatcharr_url') or ''))
            relay = setup_checks.origin(str(given.get('relay_url') or ''))
        except ValueError:
            raise relay_setup.Refused('Give an address such as http://dispatcharr.example.lan:9191', 400) from None
        if not source or not relay:
            raise relay_setup.Refused('Give both addresses', 400)
        setup_checks.choose({'dispatcharr_url': source, 'relay_url': relay})  # kept even if the relay refuses them
        return relay_setup.call('/setup/settings', {'source': source, 'relay': relay}, relay)

    return _relay(save)


def _own_source(given: dict) -> dict:
    """The playlist and listings of the user's own source. An Xtream login is turned into its two addresses."""
    found = {name: str(given.get(name) or '').strip() for name in ('playlist', 'guide', 'user', 'password')}
    if found['user']:
        server = found['playlist'].rstrip('/')
        login = urlencode({'username': found['user'], 'password': found['password']})
        found['playlist'] = f'{server}/get.php?{login}&type=m3u_plus&output=ts'
        found['guide'] = found['guide'] or f'{server}/xmltv.php?{login}'
    return {'playlist': found['playlist'], 'guide': found['guide']}


def _add_listings(guide: str, found: dict) -> None:
    """Puts a source's listings into the TV guide: those of an earlier source do not stay"""
    if state.pictures is None:
        return
    answer = state.pictures.choose_guide({'action': 'iptv', 'url': guide} if guide else {'action': 'iptv-none'})
    kept = setup_checks.OWN_LISTINGS if guide else ''
    if answer.get('error'):
        found['listings_error'] = str(answer['error'])
        kept = setup_checks.FAILED_LISTINGS
    setup_checks.choose({'listings_for': kept})


@bp.post('/setup/iptv/playlist')
def iptv_playlist():
    def work():
        given = _given()
        try:
            relay = setup_checks.origin(str(given.get('relay_url') or ''))
        except ValueError:
            relay = ''
        if not relay:
            raise relay_setup.Refused("Give the relay's address, such as http://relay.example.lan:5007", 400)
        source = _own_source(given)
        setup_checks.choose({'relay_url': relay})
        found = relay_setup.call('/setup/playlist', {**source, 'relay': relay, 'streams': given.get('streams')}, relay)
        setup_checks.choose({'iptv_confirmed': False, 'iptv_no_listings': False, 'iptv_verified': 0})
        _add_listings(source['guide'], found)
        return found

    return _relay(work)


def _options(given: dict) -> dict:
    """What the user may say about the channels"""
    return {name: given[name] for name in ('add_to_name', 'without_guide', 'profile') if name in given}


@bp.post('/setup/iptv/channels')
def iptv_channels():
    def work():
        given = _given()
        return relay_setup.call('/setup/channels', {**_options(given), **relay_setup.box(given)})

    return _relay(work)


@bp.post('/setup/iptv/jobs')
def iptv_add():
    def work():
        given = _given()
        uuids = given.get('uuids')
        body = {**_options(given), **relay_setup.box(given), 'uuids': uuids}
        job = relay_setup.call('/setup/jobs', body)  # refused: what was known still holds
        if isinstance(uuids, list) and len(uuids) == 1:
            setup_checks.choose({'iptv_confirmed': False})  # another one to try: not seen to work yet
        if setup_checks.choices().get('iptv_verified'):  # more are being added than were counted
            setup_checks.choose({'iptv_verified': 0})
        ending = str(given.get('add_to_name') or '')
        if ending and ending != 'none':  # for finding their logos by name
            setup_checks.choose({'name_ending': ending[:50]})
        return job

    return _relay(work)


@bp.post('/setup/iptv/remove')
def iptv_remove():
    def work():
        given = _given()
        preview = given.get('preview') is not False
        found = relay_setup.call('/setup/remove', {**relay_setup.box(given), 'preview': preview})
        if not preview:
            setup_checks.choose({'iptv_confirmed': False, 'iptv_verified': 0, 'iptv_no_listings': False})
            if not found.get('kept') and state.pictures is not None:  # their listings have nothing left to be for
                state.pictures.choose_guide({'action': 'iptv-none'})
        return found

    return _relay(work)


@bp.post('/setup/iptv/stop')
def iptv_stop():
    return _relay(lambda: relay_setup.call('/setup/jobs/stop', {}))


@bp.post('/setup/iptv/verify')
def iptv_verify():
    given = replies.posted() or {}
    user, password = (given.get(name) if isinstance(given.get(name), str) else '' for name in ('user', 'password'))
    if not user.strip() or not password:
        return _response({'error': 'Give the Tvheadend admin user and password'}, 400)
    try:
        setup_checks.verify(user.strip(), password)
    except ValueError as err:
        return _response({'error': str(err)}, 422)
    return _response(setup_checks.status())


def _dispatcharr() -> dispatcharr.Client:
    address = setup_checks.choices()['dispatcharr_url']
    if not address:
        raise dispatcharr.Problem("Give Dispatcharr's address first")
    return dispatcharr.Client(address, dispatcharr.saved_key(address))


def _dispatcharr_response(work):
    try:
        return _response(work())
    except dispatcharr.Problem as err:
        return _response({'error': str(err)}, 409)


@bp.get('/setup/dispatcharr')
def dispatcharr_state():
    def work():
        address = setup_checks.choices()['dispatcharr_url']
        connected = bool(address and dispatcharr.saved_key(address))
        has_login = None
        if address and not connected:
            has_login = _dispatcharr().has_login()
        channels = None
        if connected:
            with contextlib.suppress(dispatcharr.Problem):  # it may be starting up
                channels = len(_dispatcharr().rows('/api/channels/channels/'))
        return {'connected': connected, 'has_login': has_login, 'sources': dispatcharr.sources(), 'channels': channels,
                'job': dispatcharr.job.status()}

    return _dispatcharr_response(work)


@bp.post('/setup/dispatcharr/login')
def dispatcharr_login():
    given = replies.posted() or {}
    user, password = (given.get(name) if isinstance(given.get(name), str) else '' for name in ('user', 'password'))

    def work():
        try:
            address = setup_checks.origin(str(given.get('address') or ''))
        except ValueError:
            address = ''
        if not address or not user.strip() or not password:
            raise dispatcharr.Problem('Give the address, a username and a password')
        client = dispatcharr.Client(address)
        if not client.has_login() and len(password) < 8:
            raise dispatcharr.Problem('Choose a password of 8 characters or more')
        client.log_in(user.strip(), password)
        setup_checks.choose({'dispatcharr_url': address})
        return {'connected': True}

    return _dispatcharr_response(work)


@bp.post('/setup/dispatcharr/source')
def dispatcharr_source():
    given = replies.posted() or {}

    def work():
        source, client = dispatcharr.source_of(given), _dispatcharr()
        return dispatcharr.job.start('Reading the channels and their listings',
                                     lambda: {'found': client.add_source(source), 'made': None},
                                     {'found': None, 'made': None})

    return _dispatcharr_response(work)


@bp.post('/setup/dispatcharr/channels')
def dispatcharr_channels():
    def work():
        found, client = dispatcharr.job.status()['found'], _dispatcharr()
        if not found:
            raise dispatcharr.Problem('Add a source first')
        return dispatcharr.job.start('Making the channels and reading their listings',
                                     lambda: {'made': client.make_channels(found['account'], found['guide'])})

    return _dispatcharr_response(work)
