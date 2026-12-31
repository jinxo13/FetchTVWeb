"""Which channels are shown, favourites, and the channel scan."""
from flask import Blueprint

import config
import replies
import state
from scanning import channel_scan, channels, for_box, picture_scan

bp = Blueprint('channels', __name__)

def _take_old_results(box, names: dict) -> None:
    """A Phoenix box's channels measured by an earlier version are kept (see picture_scan.take_old_results)"""
    if state.backend.capabilities['live']:
        picture_scan.take_old_results(state.DATA_DIR / 'pictures.json', box.dvb_channels, names,
                                      for_box.channel_settings())


def _untested_ids(box) -> set:
    """The ids a scan has not tested, or that did not answer when it did"""
    tested = {r.channel_id for r in for_box.channel_settings().results if r.status != channels.NO_ANSWER}
    return {str(c.id) for c in channels.candidates(box.dvb_channels)} - tested


@bp.get("/channels")
def best_channels():
    """One id per channel (the best), how they were chosen, and the ids a scan found do not work"""
    box = replies.first_box()
    if not box:
        return replies.error_response(replies.NO_BOX, 422)
    names = channels.region_names(state.backend.epg_regions)
    guide_ids = {str(key) for key in (state.backend.epg_channels or {})}
    _take_old_results(box, names)
    result = channels.summary(box.dvb_channels, names, for_box.channel_settings(), guide_ids)
    result['scanning'] = for_box.scanner().running
    result['favourites'] = for_box.channel_settings().favourites
    result['sources'] = state.backend.sources(box)
    result['reception'] = state.backend.reception(box)
    return replies.valid_response(result)


@bp.put("/channels/region")
def set_channel_region():
    region = replies.sent('region')[0].strip()
    names = set(channels.region_names(state.backend.epg_regions).values())
    if region and region not in names:
        return replies.error_response('Unknown region: ' + region, 400)
    for_box.channel_settings().set_region(region or None)
    return replies.valid_response({'result': 'region set', 'region': region})


@bp.put("/channels/<epg_id>/favourite")
def set_favourite(epg_id: str):
    """Makes a channel, by its guide id, a favourite or not one"""
    favourite, = replies.sent('favourite')
    if len(epg_id) > config.MAX_ID_LENGTH or favourite not in ('true', 'false'):
        return replies.error_response('A channel id and favourite (true or false) are needed', 400)
    try:
        favourites = for_box.channel_settings().set_favourite(epg_id, favourite == 'true')
    except OSError as err:
        config.logger.warning('Could not save the favourite channels: %s', err)
        return replies.error_response('The favourite could not be saved', 500)
    return replies.valid_response({'favourites': favourites})


@bp.get("/channel_scan")
def channel_scan_status():
    return replies.valid_response(for_box.scanner().status())


@bp.post("/channel_scan")
def start_channel_scan():
    seconds, untested = replies.sent('seconds', 'untested')
    try:
        seconds = int(seconds or channel_scan.DEFAULT_SECONDS)
    except ValueError:
        seconds = 0
    if not channel_scan.MIN_SECONDS <= seconds <= channel_scan.MAX_SECONDS:
        return replies.error_response(f'seconds must be a number from {channel_scan.MIN_SECONDS} to '
                                f'{channel_scan.MAX_SECONDS}', 400)
    box = replies.first_box()
    if not box:
        return replies.error_response(replies.NO_BOX, 422)
    only = None
    if untested == 'true':
        _take_old_results(box, channels.region_names(state.backend.epg_regions))
        only = _untested_ids(box) or None  # none left: all of them again
    if not for_box.scanner().start(box, seconds, only):
        return replies.error_response('A channel scan is already running', 409)
    return replies.valid_response({'result': 'scan started'})


@bp.delete("/channel_scan")
def stop_channel_scan():
    if not for_box.scanner().stop():
        return replies.error_response('No channel scan is running', 409)
    return replies.valid_response({'result': 'stopping'})


@bp.delete("/channel_scan/results")
def forget_channel_scan():
    if for_box.scanner().running:
        return replies.error_response('Stop the channel scan first', 409)
    box = replies.first_box()
    for_box.channel_settings().forget_scan({str(c.id) for c in box.dvb_channels.values()} if box else None)
    return replies.valid_response({'result': 'scan results forgotten'})
