"""The TV guide, search, and programme pictures."""
import time
from datetime import datetime

import flask
from flask import Blueprint, Response, request

import replies
import state
from services import pvr_artwork

bp = Blueprint('guide', __name__)

@bp.get("/epg")
def epg():
    for_date = request.args.get('for_date', default='') or datetime.now()
    if isinstance(for_date, str):
        try:
            for_date = datetime.fromisoformat(for_date)
        except ValueError:
            return replies.error_response('for_date must be an ISO date, e.g. 2026-12-17T18:00:00', 400)
    my_epg = state.backend.get_epg(for_date)
    results = []
    epg_channels = sorted(state.backend.epg_channels.values(), key=lambda x: x.name)
    for epg_channel in epg_channels:
        if str(epg_channel.id) not in my_epg:
            continue
        results.append({
            'channel': epg_channel.to_dict(),
            'regionIds': epg_channel.regions,
            'regions': [region.to_dict() for region in state.backend.epg_regions.values()
                        if int(region.id) in epg_channel.regions],
            'programs': [{**prog.to_dict(), 'epg_channel_id': str(epg_channel.id)}
                         for prog in my_epg[str(epg_channel.id)]]
        })
    return replies.valid_response(results)


@bp.get("/on_now")
def on_now():
    """What is on each guide channel now: {guide channel id: programme}. Channels with nothing on are left out."""
    now_msec = int(time.time() * 1000)
    result = {}
    for epg_id, programs in state.backend.get_epg(datetime.now()).items():
        current = next((p for p in programs if p.start <= now_msec < p.end), None)
        if current:
            result[str(epg_id)] = {**current.to_dict(), 'epg_channel_id': str(epg_id)}
    return replies.valid_response(result)


@bp.get("/epg_regions")
def epg_regions():
    result = [region.to_dict() for region in state.backend.epg_regions.values()]
    return replies.valid_response(result)


@bp.get("/find_program")
def find_program():
    program_name = request.args.get('name', default='')
    if not program_name:
        return replies.error_response('name is a mandatory parameter', 400)
    response = flask.jsonify({})
    response.headers.add('Access-Control-Allow-Origin', '*')
    matches = state.backend.find_program(program_name)
    for match in matches:
        match['program'] = match['program'].to_dict()
    return replies.valid_response(matches if matches else {})


@bp.get("/artwork_status")
def artwork_status():
    """Whether programme pictures can be asked for: FETCHTV_PVR_URL is set"""
    return replies.valid_response({'enabled': state.pictures is not None})


@bp.get("/artwork")
def artwork():
    """A programme's picture from FetchTV-PVR: kind 'poster' (portrait) or 'landscape', by title"""
    kind = request.args.get('kind', 'poster')
    if kind not in pvr_artwork.KINDS:
        return replies.error_response('kind must be poster or landscape', 400)
    picture = state.pictures.picture(kind, request.args.get('title', '')) if state.pictures else None
    if picture is None:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    return Response(picture.body, mimetype=picture.content_type,
                    headers={'Cache-Control': 'private, ' + pvr_artwork.CACHE_CONTROL})


@bp.get("/artwork_details")
def artwork_details():
    """What TMDB says about a programme's show or movie, from FetchTV-PVR, by title"""
    details = state.pictures.details(request.args.get('title', '')) if state.pictures else None
    if details is None:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    response = replies.valid_response(details)
    response.headers['Cache-Control'] = 'private, max-age=3600'
    return response
