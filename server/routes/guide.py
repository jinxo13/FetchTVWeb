"""The TV guide, search, and programme pictures."""
import re
import time
from datetime import datetime

import flask
from flask import Blueprint, Response, request

import replies
import state
from services import enhancer_artwork, setup_checks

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


@bp.get("/guide_picture")
def guide_picture():
    """The guide's own picture of a programme or recording on a Phoenix box, which asks for a login"""
    image_id = replies.int_arg('id')
    picture = None if image_id is None or image_id < 0 else state.backend.picture(image_id)
    if not picture:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    return Response(picture[0], mimetype=picture[1], headers={
        'Cache-Control': 'private, max-age=86400', 'X-Content-Type-Options': 'nosniff',
        # nothing in a picture may run, even opened on its own
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


EPISODE_TEXT = 600  # enough of a description to tell which episode it is


def _asked_episode() -> dict:
    """What the request says of an episode: its numbers, title (subtitle) and description, for those it gives"""
    return {name: request.args[name][:EPISODE_TEXT] for name in ('season', 'episode', 'subtitle', 'description')
            if request.args.get(name)}


def _pictures():
    """EPG-Art-Enhancer, unless Standard pictures were chosen on the Setup page: then only what the box gives is shown"""
    return None if setup_checks.choices()['pictures'] == 'normal' else state.pictures


@bp.get("/artwork_status")
def artwork_status():
    """Whether programme pictures can be asked for: EPG_ART_ENHANCER_URL is set"""
    return replies.valid_response({'enabled': _pictures() is not None})


@bp.get("/artwork")
def artwork():
    """A programme's picture from EPG-Art-Enhancer: kind 'poster' (portrait) or 'landscape' by title, or 'still' from an
    episode, by title, season, episode and subtitle"""
    kind = request.args.get('kind', 'poster')
    if kind not in enhancer_artwork.KINDS:
        return replies.error_response('kind must be poster, landscape or still', 400)
    episode = _asked_episode() if kind == 'still' else {}
    picture = pictures.picture(kind, request.args.get('title', ''), episode) if (pictures := _pictures()) else None
    if picture is None:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    return Response(picture.body, mimetype=picture.content_type,
                    headers={'Cache-Control': 'private, ' + enhancer_artwork.CACHE_CONTROL})


@bp.get("/artwork_matches")
def artwork_matches():
    """TMDB's shows and movies for `q`, to put a title's wrong match right"""
    if (pictures := _pictures()) is None:
        return Response(status=404)
    title = request.args.get('title', '')[:EPISODE_TEXT]
    results = pictures.matches(title, request.args.get('q', '')[:200] or title)
    if results is None:
        return replies.error_response('TMDB could not be searched', 502)
    return replies.valid_response({'results': results})


@bp.put("/artwork_match")
def set_artwork_match():
    """Keeps the chosen TMDB show or movie for a title, or goes back to the automatic match"""
    if (pictures := _pictures()) is None:
        return Response(status=404)
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    title, action, reference = (str(body.get(name) or '')[:EPISODE_TEXT] for name in ('title', 'action', 'reference'))
    if not title.strip() or action not in ('set', 'automatic') or (
            action == 'set' and not re.fullmatch(r'(tv|movie)/\d{1,10}', reference, re.ASCII)):
        return replies.error_response('A title and a TMDB show or movie are needed', 400)
    if not pictures.choose(title, action, reference):
        return replies.error_response('The match could not be kept', 502)
    return replies.valid_response({'success': True})


@bp.get("/cast_link")
def cast_link():
    """Sends the browser to an actor's IMDb page (TMDB's when there is none), by the id the cast is given with"""
    person = request.args.get('id', '')
    if (pictures := _pictures()) is None or not re.fullmatch(r'\d{1,10}', person, re.ASCII):
        return Response(status=404)
    return flask.redirect(pictures.person(int(person)))


@bp.get("/artwork_details")
def artwork_details():
    """What TMDB says about a programme's show or movie, from EPG-Art-Enhancer, by title"""
    details = pictures.details(request.args.get('title', ''), _asked_episode()) if (pictures := _pictures()) else None
    if details is None:
        return Response(status=404, headers={'Cache-Control': 'no-store'})
    response = replies.valid_response(details)
    response.headers['Cache-Control'] = 'private, max-age=3600'
    return response
