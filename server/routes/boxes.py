"""The boxes: what they are showing, their remote control, channel and standby."""
import json

import flask
from flask import Blueprint, Response, request
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters

import config
import replies
import state
from backends import power

bp = Blueprint('boxes', __name__)

@bp.get("/app_release")
def newest_app_release():
    return state.release_check.answer()


@bp.get('/messages')
def messages():
    """The messages published after sequence number `after` (without it, all that are kept: the newest 100).
    Each has a sequence one more than the one before; numbering starts again at 1 when the app restarts."""
    after = replies.int_arg('after', 0)
    if after is None:
        return replies.error_response('after must be a number', 400)
    kept = state.backend.messages
    if after > max((v.sequence for v in kept), default=0):
        after = 0  # the numbering began again (the app restarted): all of them, so the page sees the gap
    result = [v.to_dict() for v in kept if v.sequence > after]
    return replies.valid_response(result)


@bp.get("/boxes")
def boxes():
    result = {}
    account = state.backend.account
    release = {}
    if account:
        release = {key: value for key, value in (
            ("software_version", account.software_version),
            ("firmware_version", account.firmware_version),
        ) if value}
    for box in state.backend.get_boxes().values():
        data = dict(box.to_dict(), **state.backend.about(box))
        serial, separator, _ = box.terminal_id.partition('|')  # a terminal id is "serial|MAC address"
        if separator and serial:
            data["serial_number"] = serial
        if release:
            data["account_release"] = release
        silent_for = state.backend.silent_for(box.terminal_id)
        if silent_for is not None:
            data["silent_for"] = silent_for
        result[box.terminal_id] = data
    return replies.valid_response(result)


@bp.get("/current_program")
def current_program():
    box_id = request.args.get('box_id', default='')
    if not box_id:
        return replies.error_response('box_id is a mandatory parameter', 400)
    response = flask.jsonify({})
    response.headers.add('Access-Control-Allow-Origin', '*')
    my_boxes = [box for box in state.backend.get_boxes().values() if box.terminal_id == box_id]
    if len(my_boxes) == 0:
        return response
    box = my_boxes[0]
    result = box.get_current_program()
    return replies.valid_response(result.to_dict() if result else {})


@bp.post("/boxes/<terminal_id>/keys")
def send_remote_key(terminal_id: str):
    remote_key, = replies.sent('remote_key')
    if not remote_key:
        return replies.error_response('remote_key is needed', 400)
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    if remote_key not in {item.name for item in RemoteKey}:
        return replies.error_response('Remote key is not recognised', 422)
    if remote_key == RemoteKey.Record.name:
        program = box.get_current_program()
        if not program:
            return replies.error_response('There is no current program to record', 422)
        sent = box.record_program(RecordProgramParameters(
            channel_id=box.state.channel_id,
            program_id=program.program_id,
            epg_program_id=program.epg_program_id))
    else:
        sent = box.send_key(RemoteKey[remote_key])
    if not sent:
        return replies.not_sent()
    return replies.valid_response({'result': 'key sent'})


@bp.put("/boxes/<terminal_id>/standby")
def set_standby(terminal_id: str):
    """Puts the box in standby (standby=true) or wakes it (standby=false).

    The box only has a power key, which toggles. So it is asked whether it is in standby first, and the key is
    pressed only when it is not already as asked: it can never be toggled the wrong way by a stale state.
    """
    standby, = replies.sent('standby')
    if standby not in ('true', 'false'):
        return replies.error_response('standby (true or false) is needed', 400)
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    want = standby == 'true'
    after = power.newest_sequence()
    if not box.is_alive():
        return replies.not_sent()
    if not power.state_arrived(terminal_id, after, power.STANDBY_ANSWER_SEC):
        return replies.error_response('The box did not say whether it is in standby. Try again.', 504)
    config.logger.info('%s asked; the box says %s', 'Standby' if want else 'Wake', power.power_state(box))
    if bool(box.is_in_standby) == want:
        return replies.valid_response({'result': 'unchanged', 'standby': want})
    if not box.send_key(RemoteKey.Power):
        return replies.not_sent()
    power.ask_state_later(terminal_id)
    return replies.valid_response({'result': 'key sent', 'standby': want})


@bp.get("/dvb_channels")
def dvb_channels():
    result = {}
    for box in state.backend.get_boxes().values():
        result = {k: v.to_dict() for k, v in box.dvb_channels.items()}
        break
    response = Response(
        response=json.dumps(result),
        status=200,
        mimetype='application/json'
    )
    response.headers.add('Access-Control-Allow-Origin', '*')
    return response


@bp.put("/boxes/<terminal_id>/channel")
def change_channel(terminal_id: str):
    channel_id, = replies.sent('channel_id')
    if not channel_id:
        return replies.error_response('channel_id is needed', 400)
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    if not box.play_channel(channel_id):
        return replies.not_sent()
    return replies.valid_response({'result': 'channel changed'})
