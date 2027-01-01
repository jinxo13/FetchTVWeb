"""How answers are written, and how what was asked is read."""
import flask
from flask import request

import config
import state
from backends import problems
from release_version import VERSION

MAX_FILENAME = 255
NO_SUCH_BOX = 'No such Box matching the provided terminal_id'
NO_BOX = 'No Box is available'
SWITCHING = 'The box is being changed. Try again in a moment.'
COULD_NOT_READ = 'Could not read %s: %s'
CANNOT_READ_BOX = 'The recording cannot be read from the box'
TOO_MANY_STREAMS = 'Too many streams are playing, close one and try again'


def create_valid_filename(filename):
    result = filename.strip()
    # Remove special characters
    for c in '<>:"/\\|?*':
        result = result.replace(c, '')
    # Remove whitespace
    for c in '\t ':
        result = result.replace(c, '_')
    return result[:MAX_FILENAME]


def error_response(err: str, status_code: int):
    response = flask.jsonify({'error': err})
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.status_code = status_code
    config.logger.warning('Bad request: %s', err)
    return response


def not_sent():
    return error_response(*state.backend.not_sent())


def valid_response(vals):
    response = flask.jsonify(vals)
    response.headers.add('Access-Control-Allow-Origin', '*')
    response.status_code = 200
    return response


def int_arg(name: str, default=None):
    """An integer query parameter, or None when it is not a valid integer"""
    try:
        return int(request.args.get(name, default=default))
    except (TypeError, ValueError):
        return None


def posted() -> dict | None:
    """The JSON sent. Requiring JSON means another site's page cannot send it without asking first."""
    given = request.get_json(silent=True) if request.is_json else None
    return given if isinstance(given, dict) else None


def sent(*names: str) -> list[str]:
    """These values from the JSON sent, as text: true and false for yes and no, '' for one that was not sent"""
    given = posted() or {}
    return [str(value).lower() if isinstance(value, bool) else '' if value is None else str(value)
            for value in map(given.get, names)]


def first_box():
    boxes = list(state.backend.get_boxes().values())
    return boxes[0] if boxes else None


def health():
    """Whether a box is connected: what /health answers, and every request that needs a box while none is"""
    if not state.switching and state.backend and state.backend.is_connected:
        return {"status": "authenticated", "version": VERSION}
    error = "SWITCHING" if state.switching else state.startup_error
    return {"status": "unavailable", "error": error, "message": problems.explain(error), "version": VERSION}, 503
