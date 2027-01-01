"""The Setup page: what state each part is in, and what the user chose there."""
import flask
from flask import Blueprint

import replies
from services import setup_checks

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
