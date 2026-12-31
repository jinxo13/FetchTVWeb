"""Recordings and bookings: listing, making, cancelling and deleting."""
from flask import Blueprint, request
from pyfetchtv.api.fetchtv_box_interface import RecordProgramParameters, RecordSeriesParameters

import replies
import state
from scanning import for_box

bp = Blueprint('recordings', __name__)

@bp.delete("/boxes/<terminal_id>/bookings/<program_id>")
def cancel_recording(terminal_id: str, program_id: str):
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    if not box.cancel_recording(program_id):
        return replies.not_sent()
    return replies.valid_response({'result': 'recording cancelled'})


@bp.delete("/boxes/<terminal_id>/series")
def cancel_series(terminal_id: str):
    program_id = request.args.get('program_id', default='')
    series_link = request.args.get('series_link', default='')
    if not series_link:
        return replies.error_response('series_link is needed', 400)
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    if not box.cancel_series(program_id, series_link):
        return replies.not_sent()
    return replies.valid_response({'result': 'series cancelled'})


@bp.post("/series")
def record_series():
    """Records a series, on the first box"""
    program_id, series_link, epg_program_id, epg_channel_id = replies.sent(
        'program_id', 'series_link', 'epg_program_id', 'epg_channel_id')
    if not series_link or not program_id or not epg_program_id:
        return replies.error_response('series_link, program_id, epg_program_id are mandatory parameters', 400)
    box = replies.first_box()
    if not box:
        return replies.error_response(replies.NO_BOX, 422)

    channel_id = for_box.channel_for(box, epg_channel_id)
    if channel_id is None:
        return replies.error_response('Unable to determine channel for epg_channel_id: ' + epg_channel_id, 422)
    if not box.record_series(
            RecordSeriesParameters(
                series_link=series_link,
                channel_id=channel_id,
                epg_program_id=epg_program_id,
                program_id=program_id)):
        return replies.not_sent()
    return replies.valid_response({'result': 'series linked'})


@bp.post("/bookings")
def record_program():
    """Books a programme, on the first box"""
    epg_program_id, program_id, epg_channel_id = replies.sent('epg_program_id', 'program_id', 'epg_channel_id')
    if not epg_channel_id or not epg_program_id or not program_id:
        return replies.error_response('epg_channel_id, epg_program_id and program_id are mandatory parameters', 400)
    box = replies.first_box()
    if not box:
        return replies.error_response(replies.NO_BOX, 422)
    channel_id = for_box.channel_for(box, epg_channel_id)
    if channel_id is None:
        return replies.error_response('Unable to determine channel for epg_channel_id: ' + epg_channel_id, 422)
    if not box.record_program(RecordProgramParameters(
            channel_id=channel_id,
            program_id=program_id,
            epg_program_id=epg_program_id)):
        return replies.not_sent()
    return replies.valid_response({'result': 'program recording'})


@bp.delete("/boxes/<terminal_id>/recordings/<recording_id>")
def delete_recording(terminal_id: str, recording_id: str):
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    if not recording_id.isdigit():
        return replies.error_response('recording_id must be a number', 400)
    if not box.delete_recordings([int(recording_id)]):
        return replies.not_sent()
    return replies.valid_response({'result': 'recording deleted'})
# The most recordings one request may delete (a long-running series can have a few hundred)
MAX_DELETE = 1000


@bp.delete("/boxes/<terminal_id>/recordings")
def delete_recordings(terminal_id: str):
    """Deletes several recordings on one box at once: recording_ids is a comma-separated list"""
    ids = [part.strip() for part in request.args.get('recording_ids', default='').split(',') if part.strip()]
    if not ids:
        return replies.error_response('recording_ids is needed', 400)
    if not all(part.isdigit() for part in ids):
        return replies.error_response('recording_ids must be numbers', 400)
    if len(ids) > MAX_DELETE:
        return replies.error_response(f'At most {MAX_DELETE} recordings can be deleted at once', 400)
    box = state.backend.get_box(terminal_id)
    if not box:
        return replies.error_response(replies.NO_SUCH_BOX, 422)
    recording_ids = list(dict.fromkeys(int(part) for part in ids))
    if not box.delete_recordings(recording_ids):
        return replies.not_sent()
    return replies.valid_response({'result': 'recordings deleted', 'count': len(recording_ids)})


@bp.get("/active_recordings")
def active_recordings():
    terminal_id = request.args.get('terminal_id', default='')
    result = []
    for box in state.backend.get_boxes().values():
        if terminal_id and terminal_id != box.terminal_id:
            continue
        for recording in box.recordings.future.values():
            result.append(recording.to_dict())
    return replies.valid_response(result)


@bp.get("/series_recordings")
def series_recordings():
    terminal_id = request.args.get('terminal_id', default='')
    result = []
    for box in state.backend.get_boxes().values():
        if terminal_id and terminal_id != box.terminal_id:
            continue
        for series in box.recordings.series:
            item = series.to_dict()
            item['terminal_id'] = box.terminal_id
            result.append(item)
    return replies.valid_response(result)


@bp.get("/recordings")
def recordings():
    result = []
    for box in state.backend.get_boxes().values():
        for recording in box.recordings.items.values():
            if recording.size != 0:
                result.append(recording.to_dict())
    return replies.valid_response(result)
