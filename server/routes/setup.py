"""The Setup page: what state each part is in, and what the user chose there."""
import flask
from flask import Blueprint

import replies
from services import relay_setup, setup_checks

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
        body = {**_options(given), **relay_setup.box(given), 'uuids': given.get('uuids')}
        return relay_setup.call('/setup/jobs', body)

    return _relay(work)


@bp.post('/setup/iptv/stop')
def iptv_stop():
    return _relay(lambda: relay_setup.call('/setup/jobs/stop', {}))
