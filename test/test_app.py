import io
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import requests
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box import FetchTvBox
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.json_objects.epg import Program
from pyfetchtv.api.json_objects.epg_channel import EpgChannel
from pyfetchtv.api.json_objects.epg_region import EpgRegion

import app
import config
import connections
import release_version
import replies
import security
import state
from backends import discovery, phoenix, phoenix_page, power, tvheadend
from backends import fetch as fetch_system
from backends.fetch import FetchBackend
from box_fakes import FakeBox, FakePhoenixPage, FakeTvheadend, clocked_stream
from routes import playing, recordings
from scanning import channel_scan, channels, picture_scan
from services import enhancer_artwork, guide_picker, phoenix_release, setup_checks
from storage import saved_connection
from streaming import box_reader, ffmpeg
from test_phoenix import FILM, NEWS, library


def setUpModule():
    logging.disable(logging.CRITICAL)  # the app logs every rejected request


def tearDownModule():
    logging.disable(logging.NOTSET)


TID = "100|AA:BB:CC:DD:EE:FF"
DLNA = "http://192.0.2.10:49152/web/"


def box_json():
    return {
        "sysInfo": {"terminalId": TID, "label": "Lounge", "dlnaURL": DLNA},
        "state": {"channelId": "10", "playBackState": "PLAYING"},
        "dvbChannels": [{"id": "10", "epg_id": 500, "name": "ABC"}],
        "activeRecordings": [],
        "recordings": [
            {"id": 1, "diskId": 7, "name": "Show: One", "seriesNumber": "2", "episodeNumber": "3",
             "episodeTitle": "Pilot", "size": 5},
            {"id": 2, "diskId": 8, "name": "Movie", "seriesNumber": "1", "size": 5},
            {"id": 3, "diskId": 9, "name": "Empty", "size": 0},
        ],
        "currentFutureRecordings": [{"id": 4, "diskId": 10, "name": "Future"}],
        "seriesTagList": [{"id": "S1", "name": "Series"}],
    }


def published(sequence: int, message: SubscriberMessage) -> SubscriberMessage:
    """A message as pyfetchtv keeps it once published, with its sequence number"""
    message.sequence = sequence
    return message


def program_row(program_id="p1", title="News", start=1000, end=2000):
    return [program_id, title, start, end, 1, "PG", "", 0, "News", "SL", "Ep", "1", "2", "SID", "EP1"]


def page_actions() -> dict:
    """What the page can ask to change, from www/js/api.js: {the server's function: [method, address]}"""
    found = re.findall(r"^    (\w+): \['(\w+)', '([^']+)'\]", (config.BASE_DIR / "js/api.js").read_text(encoding="utf-8"), re.M)
    return {name: [method, re.sub(r"{(\w+)}", r"<\1>", address)] for name, method, address in found}


def act(http, name, params=None, headers=None):
    """Asks for a change as the page does"""
    method, address = page_actions()[name]
    rest = {key: value for key, value in (params or {}).items() if f"<{key}>" not in address}
    for key, value in (params or {}).items():
        address = address.replace(f"<{key}>", urllib.parse.quote(str(value), safe=""))
    sent = {"query_string": rest} if method == "DELETE" else {"json": rest}
    return http.open("/" + address, method=method, headers=headers, **sent)


class AppTestCase(unittest.TestCase):
    """Runs the app against a real FetchTvBox (from pyfetchtv) with a mocked client"""

    def setUp(self):
        self.http = app.app.test_client()
        self.client = Mock(is_connected=True, login_error=None, messages=[], account=None)
        self.handler = MagicMock(fetchtv=self.client)
        self.box = FetchTvBox(self.handler, box_json())
        self.client.get_boxes.return_value = {TID: self.box}
        self.client.get_box.side_effect = lambda tid: self.box if tid == TID else None
        self.enterContext(patch.object(state, "backend", FetchBackend(self.client)))
        self.enterContext(patch.object(state, "startup_error", "DISCONNECTED"))
        with self.http.session_transaction() as session:
            session["user"] = True

    def get(self, path, **params):
        return self.http.get(path, query_string=params)

    def act(self, name, **params):
        return act(self.http, name, params)


class DeviceIdTests(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.data = Path(folder) / "data"
        self.enterContext(patch.object(state, "DATA_DIR", self.data))

    def test_restart_reuses_the_same_id_at_login(self):
        with connections.create_client() as first:
            saved = (self.data / "device-id").read_text().strip()
            self.assertRegex(saved, r"^[0-9a-f]{16}$")
            self.assertEqual(first.device_id, saved)
        with patch.object(connections, "new_device_id") as generate, connections.create_client() as second:
            generate.assert_not_called()
            with patch("requests.Session.request") as request:
                request.return_value.status_code = 200
                request.return_value.json.return_value = {"__meta__": {"error": "ERR_SUSPENDED"}}
                self.assertFalse(second.login("example", "test"))
                self.assertEqual(request.call_args.kwargs["headers"]["X-FTV-DeviceID"], saved)

    def test_empty_file_is_replaced(self):
        self.data.mkdir()
        path = self.data / "device-id"
        path.write_text("  \n")
        with patch.object(connections, "new_device_id", return_value="0123456789abcdef"), patch.object(connections, "FetchTV") as client:
            connections.create_client()
            client.assert_called_once_with(ping_sec=30, device_id="0123456789abcdef")
            self.assertEqual(path.read_text().strip(), "0123456789abcdef")

    def test_separate_installations_have_distinct_ids(self):
        with connections.create_client() as first, patch.object(state, "DATA_DIR", self.data.parent / "other"):
            with connections.create_client() as second:
                self.assertNotEqual(first.device_id, second.device_id)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.http = app.app.test_client()
        self.client = Mock(is_connected=False, login_error="ERR_SUSPENDED")
        self.client.login.return_value = False
        self.enterContext(patch.dict(os.environ, {"ACTIVATION_CODE": "example", "PIN": "test"}))
        self.enterContext(patch.object(state, "backend", None))
        self.enterContext(patch.object(state, "startup_error", "NOT_STARTED"))
        with self.http.session_transaction() as session:
            session["user"] = True

    def test_rejection(self):
        connections.start_client(FetchBackend(self.client))
        for ask in (*(partial(self.http.get, path) for path in ("/health", "/health", "/boxes")),
                    partial(act, self.http, "record_program", {})):
            response = ask()
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json["error"], "ERR_SUSPENDED")
        self.client.login.assert_called_once()
        with self.http.get("/index.html") as page:
            self.assertEqual(page.status_code, 200)

    def test_missing_credentials(self):
        del os.environ["PIN"]
        connections.start_client(FetchBackend(self.client))
        self.client.login.assert_not_called()
        self.assertEqual(self.http.get("/health").json["error"], "MISSING_CONFIGURATION")
        self.assertEqual(self.http.get("/health").json["message"], "No box is set up yet")

    def test_login_failure_without_a_reason(self):
        self.client.login_error = None
        connections.start_client(FetchBackend(self.client))
        self.assertEqual(self.http.get("/health").json["error"], "LOGIN_FAILED")

    def test_authenticated(self):
        self.client.is_connected = True
        self.client.login.return_value = True
        self.client.get_boxes.return_value = {}
        connections.start_client(FetchBackend(self.client))
        self.assertEqual(self.http.get("/health").status_code, 200)
        self.assertEqual(self.http.get("/boxes").json, {})
        self.assertEqual(self.http.get("/dvb_channels").json, {})
        self.assertEqual(self.http.get("/download").status_code, 400)

    def test_shutdown_signal_handler_exits(self):
        with self.assertRaises(SystemExit):
            app.shutdown(15, None)


class ArtworkTests(AppTestCase):
    def use_pictures(self, picture):
        pictures = Mock(spec=enhancer_artwork.EnhancerArtwork)
        pictures.picture.return_value = picture
        self.enterContext(patch.object(state, "pictures", pictures))
        return pictures

    def test_a_wrong_match_is_put_right(self):
        pictures = self.use_pictures(None)
        pictures.matches.return_value = [{"tmdb": "tv/9"}]
        self.assertEqual(self.get("/artwork_matches", title="Show").json, {"results": [{"tmdb": "tv/9"}]})
        pictures.matches.assert_called_with("Show", "Show")
        pictures.matches.return_value = None
        self.assertEqual(self.get("/artwork_matches", title="Show", q="x").status_code, 502)
        put = self.http.put
        pictures.choose.return_value = True
        chosen = {"title": "Show", "action": "set", "reference": "tv/9"}
        self.assertEqual(put("/artwork_match", json=chosen).status_code, 200)
        pictures.choose.assert_called_with("Show", "set", "tv/9")
        for wrong in ({**chosen, "title": ""}, {**chosen, "reference": "tv/../1"}, {**chosen, "action": "none"}, []):
            self.assertEqual(put("/artwork_match", json=wrong).status_code, 400, wrong)
        self.assertEqual(put("/artwork_match", json=chosen, headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        pictures.choose.return_value = False
        self.assertEqual(put("/artwork_match", json=chosen).status_code, 502)
        self.enterContext(patch.object(state, "pictures", None))
        self.assertEqual(put("/artwork_match", json=chosen).status_code, 404)
        self.assertEqual(self.get("/artwork_matches", title="Show").status_code, 404)

    def test_the_enhancers_guide_is_chosen_even_with_no_box(self):
        pictures = self.use_pictures(None)
        self.enterContext(patch.object(state, "backend", None))
        pictures.guide.return_value = {"guide": "", "guides": ["Area"]}
        pictures.has_artwork.return_value = False
        self.assertEqual(self.get("/settings/guide").json, {
            "available": True, "guide": "", "guides": ["Area"], "picked": False, "suggested": "", "pictures": False,
            "for_phoenix": False, "address": "", "phoenix_command": "", "can_set_key": False})
        pictures.guide.return_value = None
        self.assertEqual(self.get("/settings/guide").json, {"available": False})
        post = self.http.post
        pictures.choose_guide.return_value = {"guide": "Area"}
        chosen = {"action": "select", "guide": "Area"}
        answer = post("/settings/guide", json=chosen).json
        self.assertEqual(answer["guide"], "Area")
        self.assertEqual(answer.keys() - {"guides"}, {"available", "guide", "picked", "suggested", "pictures", "for_phoenix",
                                                     "address", "phoenix_command", "can_set_key"})
        pictures.choose_guide.assert_called_with({"action": "select", "guide": "Area", "url": ""})
        pictures.choose_guide.return_value = {"error": "No"}
        refused = post("/settings/guide", json=chosen)
        self.assertEqual((refused.status_code, refused.json), (422, {"error": "No"}))
        self.assertEqual(post("/settings/guide", json={"action": "x"}).status_code, 400)
        self.assertEqual(post("/settings/guide", data=chosen).status_code, 400)
        self.assertEqual(post("/settings/guide", json=chosen,
                              headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.enterContext(patch.object(state, "pictures", None))
        self.assertEqual(self.get("/settings/guide").json, {"available": False})
        self.assertEqual(post("/settings/guide", json=chosen).status_code, 409)

    def test_giving_the_enhancer_a_key(self):
        key = {"key": "a-made-up-key-0123"}
        pictures = MagicMock(token="made-up")
        pictures.set_key.return_value = ""
        with patch.object(state, "pictures", pictures):
            self.assertEqual(self.http.post("/settings/pictures", json=key).status_code, 200)
            self.assertEqual(self.http.post("/settings/pictures", json={"key": "short"}).status_code, 400)
            pictures.set_key.return_value = "TMDB does not accept that key"
            reply = self.http.post("/settings/pictures", json=key)
            self.assertEqual((reply.status_code, reply.get_json()["error"]), (422, "TMDB does not accept that key"))
        pictures.set_key.assert_called_with("a-made-up-key-0123")
        with patch.object(state, "pictures", None):
            self.assertEqual(self.http.post("/settings/pictures", json=key).status_code, 409)

    def test_the_iptv_listings_and_who_reads_the_guide(self):
        pictures = MagicMock(token="made-up")
        found = {"guide": "Anywhere", "guides": ["Anywhere"], "iptv": "tv.example.lan", "readers": {"192.0.2.20": 1}}
        pictures.choose_guide.return_value = found
        pictures.has_artwork.return_value = True
        with patch.object(state, "pictures", pictures), \
                patch.object(guide_picker, "picked", return_value="Anywhere"), \
                patch.object(guide_picker, "picked_file") as picked:
            reply = self.http.post("/settings/guide", json={"action": "iptv", "url": "http://tv.example.lan/epg"})
            self.assertEqual(reply.status_code, 200)
            self.assertNotIn("readers", reply.get_json())
            self.assertTrue(reply.get_json()["can_set_key"])
            picked.assert_not_called()  # it is not a choice of guide

    def test_the_address_of_the_enhanced_guide(self):
        pictures = self.use_pictures(None)
        pictures.guide.return_value = {"guide": "Area", "guides": ["Area"]}
        pictures.has_artwork.return_value = True
        compose = {"EPG_ART_ENHANCER_URL": "http://epg-art-enhancer:8080"}
        bound = {**compose, "BIND_ADDRESS": "192.0.2.10"}
        for env, address in (
                (compose, ""), (bound, "http://192.0.2.10:5006"), ({**bound, "EPG_PORT": "5008"}, "http://192.0.2.10:5008"),
                ({**bound, "PUBLIC_URL": "https://guide.example.lan/"}, "https://guide.example.lan"),
                ({**bound, "PUBLIC_URL": "javascript:alert(1)"}, ""),
                ({"EPG_ART_ENHANCER_URL": "http://192.0.2.30:5006/", "BIND_ADDRESS": "192.0.2.10"}, "http://192.0.2.30:5006")):
            with patch.dict(os.environ, env):
                for name in {"EPG_ART_ENHANCER_URL", "BIND_ADDRESS", "EPG_PORT", "PUBLIC_URL"} - env.keys():
                    os.environ.pop(name, None)
                self.assertEqual(self.get("/settings/guide").json["address"], address, env)

    def test_the_command_that_gives_phoenix_the_guide(self):
        def command(box, address, guide="Area"):
            pictures.guide.return_value = {"guide": guide, "guides": ["Area"]}
            saved = {"type": "phoenix", "address": box}
            with patch.dict(os.environ, {"PUBLIC_URL": address}), patch.object(saved_connection, "load", return_value=saved):
                return self.get("/settings/guide").json["phoenix_command"]
        pictures = self.use_pictures(None)
        pictures.has_artwork.return_value = True
        made = command("192.0.2.20", "http://192.0.2.10:5008")
        self.assertEqual(command("192.0.2.20", "http://192.0.2.10:5008", guide=""), "")
        guide = Path(__file__).resolve().parent.parent / "docs" / "guide.md"  # shows the same one
        self.assertIn("\n" + command("192.168.1.20", "http://192.168.1.10:5006") + "\n", guide.read_text(encoding="utf-8"))
        for box, address in (("192.0.2.20;reboot", "http://192.0.2.10"), ("-oProxyCommand=x", "http://192.0.2.10"),
                             ("", "http://192.0.2.10"), ("192.0.2.20", "http://192.0.2.10/'$(reboot)")):
            self.assertEqual(command(box, address), "", (box, address))
        # as two shells and the box's Python read it: this computer's, then the box's
        to, remote = shlex.split(made)[1:]
        self.assertEqual(to, "root@192.0.2.20")
        *_, program = shlex.split(remote)
        saved = {"url": "", "mode": "only", "mapping": {"7": "x"}}
        store = MagicMock(**{"config.return_value": saved})
        with patch.dict(sys.modules, {"xmltv": MagicMock(Store=lambda: store)}), patch("builtins.print") as said:
            exec(program, {})
        store.save.assert_called_once_with({"url": "http://192.0.2.10:5008/guide.xml", "mode": "supplement", "mapping": {"7": "x"}})
        said.assert_called_once_with("Guide saved")

    def test_an_actor_is_linked_to(self):
        pictures = self.use_pictures(None)
        pictures.person.return_value = "https://www.imdb.com/name/nm0000007/"
        response = self.get("/cast_link", id="7")
        self.assertEqual((response.status_code, response.location), (302, pictures.person.return_value))
        pictures.person.assert_called_with(7)
        self.assertEqual(self.get("/cast_link", id="x").status_code, 404)
        self.enterContext(patch.object(state, "pictures", None))
        self.assertEqual(self.get("/cast_link", id="7").status_code, 404)

    def test_off_when_standard_pictures_are_chosen(self):
        pictures = self.use_pictures(enhancer_artwork.Picture(b"jpeg", "image/jpeg"))
        with patch.object(setup_checks, "choices", return_value={"pictures": "normal"}):
            self.assertEqual(self.get("/artwork_status").json, {"enabled": False})
            for path, args in (("/artwork", {"title": "Show"}), ("/artwork_details", {"title": "Show"}),
                               ("/artwork_matches", {"title": "Show"}), ("/cast_link", {"id": "7"})):
                self.assertEqual(self.get(path, **args).status_code, 404, path)
        pictures.picture.assert_not_called()
        pictures.details.assert_not_called()
        with patch.object(setup_checks, "choices", return_value={"pictures": "enhanced"}):
            self.assertEqual(self.get("/artwork_status").json, {"enabled": True})

    def test_off_without_an_enhancer_url(self):
        self.enterContext(patch.object(state, "pictures", None))
        self.assertEqual(self.get("/artwork_status").json, {"enabled": False})
        self.assertEqual(self.get("/artwork", title="Show").status_code, 404)

    def test_a_poster_is_passed_on(self):
        pictures = self.use_pictures(enhancer_artwork.Picture(b"jpeg", "image/jpeg"))
        self.assertEqual(self.get("/artwork_status").json, {"enabled": True})
        response = self.get("/artwork", title="Show")
        self.assertEqual((response.status_code, response.data, response.mimetype), (200, b"jpeg", "image/jpeg"))
        self.assertEqual(response.headers["Cache-Control"], "private, max-age=86400")
        pictures.picture.assert_called_once_with("poster", "Show", {})

    def test_a_landscape_picture_and_no_picture(self):
        pictures = self.use_pictures(None)
        response = self.get("/artwork", kind="landscape", title="News")
        self.assertEqual((response.status_code, response.headers["Cache-Control"]), (404, "no-store"))
        pictures.picture.assert_called_once_with("landscape", "News", {})

    def test_a_bad_kind_is_refused(self):
        pictures = self.use_pictures(None)
        self.assertEqual(self.get("/artwork", kind="banner", title="Show").status_code, 400)
        pictures.picture.assert_not_called()

    def test_details_are_passed_on(self):
        pictures = self.use_pictures(None)
        pictures.details.return_value = {"name": "Bluey", "seasons": 3}
        response = self.get("/artwork_details", title="Bluey")
        self.assertEqual((response.status_code, response.json), (200, {"name": "Bluey", "seasons": 3}))
        self.assertEqual(response.headers["Cache-Control"], "private, max-age=3600")
        pictures.details.assert_called_once_with("Bluey", {})
        pictures.picture.return_value = enhancer_artwork.Picture(b"jpeg", "image/jpeg")
        self.get("/artwork", kind="still", title="Bluey", season="2", episode="5")
        pictures.picture.assert_called_with("still", "Bluey", {"season": "2", "episode": "5"})
        self.get("/artwork_details", title="Bluey", season="2", episode="5", other="x")
        pictures.details.assert_called_with("Bluey", {"season": "2", "episode": "5"})
        pictures.details.return_value = None
        self.assertEqual(self.get("/artwork_details", title="News").status_code, 404)

    def test_no_details_without_an_enhancer_url(self):
        self.enterContext(patch.object(state, "pictures", None))
        self.assertEqual(self.get("/artwork_details", title="Bluey").status_code, 404)

    def test_needs_a_login(self):
        self.use_pictures(enhancer_artwork.Picture(b"jpeg", "image/jpeg"))
        with self.http.session_transaction() as session:
            session.clear()
        self.assertEqual(self.get("/artwork", title="Show").status_code, 401)
        self.assertEqual(self.get("/artwork_status").status_code, 401)
        self.assertEqual(self.get("/artwork_details", title="Show").status_code, 401)


class StaticFileTests(AppTestCase):
    def test_serves_files_from_www(self):
        with self.get("/index.html") as response:
            self.assertEqual(response.status_code, 200)
        with self.get("/js/store.js") as response:
            self.assertEqual(response.status_code, 200)

    def test_unknown_files_and_traversal_are_refused(self):
        for path in ("/nope.html", "/js", "/../app.py", "/js/../../app.py", "/%2e%2e/app.py", "/..%2fapp.py"):
            with self.subTest(path=path), self.get(path) as response:
                self.assertEqual(response.status_code, 404)


class RouteTableTests(AppTestCase):
    """Who may use each address, written out: moving routes about must not change it. For each: what a visitor gets,
    a visitor with a signed link, another site's page with a login, and a login while no box is connected. "yes" is
    that the route is reached (it is not run here), a number is the answer given instead."""

    TABLE = """
GET / 302 no yes yes
GET /<path:filename> 302 no yes yes
GET /active_recordings 401 no yes 503
GET /app_release 401 no yes yes
GET /artwork 401 no yes 503
GET /artwork_details 401 no yes 503
PUT /artwork_match 401 no 403 503
GET /artwork_matches 401 no yes 503
GET /artwork_status 401 no yes 503
POST /bookings 401 no 403 503
GET /boxes 401 no yes 503
DELETE /boxes/<terminal_id>/bookings/<program_id> 401 no 403 503
PUT /boxes/<terminal_id>/channel 401 no 403 503
POST /boxes/<terminal_id>/keys 401 no 403 503
DELETE /boxes/<terminal_id>/recordings 401 no 403 503
DELETE /boxes/<terminal_id>/recordings/<recording_id> 401 no 403 503
DELETE /boxes/<terminal_id>/recordings/<recording_id>/played 401 no 403 503
PUT /boxes/<terminal_id>/recordings/<recording_id>/position 401 no 403 503
DELETE /boxes/<terminal_id>/series 401 no 403 503
PUT /boxes/<terminal_id>/standby 401 no 403 503
GET /cast_link 401 no yes 503
DELETE /channel_scan 401 no 403 503
GET /channel_scan 401 no yes 503
POST /channel_scan 401 no 403 503
DELETE /channel_scan/results 401 no 403 503
GET /channels 401 no yes 503
PUT /channels/<epg_id>/favourite 401 no 403 503
PUT /channels/region 401 no 403 503
GET /current_program 401 no yes 503
GET /download 401 no 403 503
GET /dvb_channels 401 no yes 503
GET /epg 401 no yes 503
GET /epg_regions 401 no yes 503
GET /find_program 401 no yes 503
GET /guide_picture 401 no yes 503
GET /health yes yes yes yes
GET /live 401 yes 403 503
GET /live.m3u 401 no yes 503
GET /live_info 401 no 403 503
GET /live_ts 401 yes 403 503
GET /login yes yes yes yes
POST /login yes yes 403 yes
GET /logo 401 no yes 503
POST /logout 401 no 403 yes
GET /messages 401 no yes 503
GET /on_now 401 no yes 503
GET /play.m3u 401 no yes 503
GET /positions 401 no yes 503
GET /recordings 401 no yes 503
POST /series 401 no 403 503
GET /series_recordings 401 no yes 503
GET /settings 401 no yes yes
POST /settings 401 no 403 yes
POST /settings/find 401 no 403 yes
GET /settings/guide 401 no yes yes
POST /settings/guide 401 no 403 yes
POST /settings/pair 401 no 403 yes
POST /settings/pair/start 401 no 403 yes
POST /settings/pictures 401 no 403 yes
POST /settings/test 401 no 403 yes
POST /setup/choices 401 no 403 yes
GET /setup/dispatcharr 401 no yes yes
POST /setup/dispatcharr/channels 401 no 403 yes
POST /setup/dispatcharr/login 401 no 403 yes
POST /setup/dispatcharr/source 401 no 403 yes
GET /setup/iptv 401 no yes yes
POST /setup/iptv/channels 401 no 403 yes
POST /setup/iptv/jobs 401 no 403 yes
POST /setup/iptv/playlist 401 no 403 yes
POST /setup/iptv/remove 401 no 403 yes
POST /setup/iptv/settings 401 no 403 yes
POST /setup/iptv/stop 401 no 403 yes
POST /setup/iptv/verify 401 no 403 yes
GET /setup/status 401 no yes yes
GET /static/<path:filename> yes yes yes yes
GET /stream 401 yes 403 503
GET /stream_info 401 no 403 503
GET /ts 401 yes yes 503
"""

    @staticmethod
    def ask(method, address, http, query=None, headers=None):
        with http.open(address, method=method, query_string=query, headers=headers) as answer:
            return "yes" if answer.get_data() == b"yes" else str(answer.status_code)

    def test_who_may_use_each_address(self):
        rules = sorted(app.app.url_map.iter_rules(), key=lambda rule: (rule.rule, sorted(rule.methods)))
        reached = {rule.endpoint: lambda **_: "yes" for rule in rules}
        expires = int(time.time()) + 600
        link = {"terminal_id": TID, "recording_id": "1", "expires": expires,
                "token": security.stream_token(TID, "1", expires)}
        live = {"terminal_id": TID, "channel_id": "1", "expires": expires,
                "token": security.stream_token(TID, "live-1", expires)}
        found = []
        with patch.dict(app.app.view_functions, reached), patch.object(config.logger, "warning"):
            for rule in rules:
                method = next(iter(sorted(rule.methods - {"HEAD", "OPTIONS"})))
                address = re.sub(r"<[^>]+>", "index.html" if rule.rule == "/<path:filename>" else "1", rule.rule)

                ask = partial(self.ask, method, address)
                visitor = app.app.test_client()
                signed = "yes" if "yes" in (ask(visitor, link), ask(visitor, live)) else "no"
                cross = ask(self.http, headers={"Sec-Fetch-Site": "cross-site"})
                with patch.object(state, "backend", None):
                    alone = ask(self.http)
                found.append(f"{method} {rule.rule} {ask(visitor)} {signed} {cross} {alone}")
        self.assertEqual("\n".join(found), self.TABLE.strip())


class CrossSiteTests(AppTestCase):
    def test_cross_site_requests_cannot_trigger_actions(self):
        headers = {"Sec-Fetch-Site": "cross-site"}
        given = {"terminal_id": TID, "recording_id": "1", "program_id": "1", "epg_id": "1"}
        for path in ("/download", "/stream", "/stream_info", "/live", "/live_ts", "/live_info"):
            with self.subTest(path=path):
                self.assertEqual(self.http.get(path, headers=headers, query_string=given).status_code, 403)
        for name in page_actions():
            with self.subTest(name):
                self.assertEqual(act(self.http, name, given, headers).status_code, 403)
        self.handler.send_delete_recordings.assert_not_called()

    def test_same_origin_and_non_browser_clients_are_allowed(self):
        for headers in ({"Sec-Fetch-Site": "same-origin"}, {}):
            response = act(self.http, "delete_recording", {"terminal_id": TID, "recording_id": "1"}, headers)
            self.assertEqual(response.status_code, 200)

    def test_cross_site_reads_are_not_blocked(self):
        self.assertEqual(self.http.get("/boxes", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)


class ReadEndpointTests(AppTestCase):
    def test_the_newest_release_of_the_app(self):
        answer = {"latest": "9.0.0", "url": "https://example.com", "update": True}
        with patch.object(state, "release_check", Mock(answer=Mock(return_value=answer))):
            self.assertEqual(self.get("/app_release").json, answer)
            with patch.object(state, "backend", None):
                self.assertEqual(self.get("/app_release").json, answer, "with no box connected too")

    def test_health(self):
        self.assertEqual(self.get("/health").json, {"status": "authenticated", "version": release_version.VERSION})
        self.assertTrue(release_version.VERSION)

    def test_boxes(self):
        result = self.get("/boxes").json
        self.assertEqual(result[TID]["label"], "Lounge")
        self.assertNotIn("account_release", result[TID])
        self.assertEqual((result[TID]["kind"], result[TID]["capabilities"]), ("fetch", FetchBackend.capabilities))
        self.assertIn(result[TID]["ip_address"], result[TID]["about"])

    def test_box_versions_and_account_release(self):
        self.client.account = Mock(software_version="4.9 Jervis Bay", firmware_version="3.7.12261")
        data = box_json()
        data["sysInfo"].update(suiVersion="4.8", apiVersion=2)
        self.client.get_boxes.return_value = {TID: FetchTvBox(self.handler, data)}
        box = self.get("/boxes").json[TID]
        self.assertEqual(box["sui_version"], "4.8")
        self.assertEqual(box["api_version"], 2)
        self.assertEqual(box["account_release"], {"software_version": "4.9 Jervis Bay",
                                                  "firmware_version": "3.7.12261"})

    def test_box_serial_number(self):
        self.assertEqual(self.get("/boxes").json[TID]["serial_number"], TID.split("|")[0])
        for terminal_id in ("no-separator", "|AA:BB"):
            with self.subTest(terminal_id=terminal_id):
                data = box_json()
                data["sysInfo"]["terminalId"] = terminal_id
                self.client.get_boxes.return_value = {terminal_id: FetchTvBox(self.handler, data)}
                self.assertNotIn("serial_number", self.get("/boxes").json[terminal_id])

    def test_dvb_channels(self):
        self.assertEqual(self.get("/dvb_channels").json["10"]["name"], "ABC")

    def test_messages_after_a_sequence(self):
        self.client.messages = [
            published(1, SubscriberMessage(10, {}, MessageType.BOX, MessageTypeIn.BOX_FOUND, TID)),
            published(2, SubscriberMessage(10, {"a": 1}, MessageType.STATE, MessageTypeIn.PLAYING, TID)),
            published(3, SubscriberMessage(10, {"a": 2}, MessageType.STATE, MessageTypeIn.PAUSED, TID))]
        self.assertEqual([m["sequence"] for m in self.get("/messages").json], [1, 2, 3])
        result = self.get("/messages", after="1").json
        self.assertEqual([m["sequence"] for m in result], [2, 3], "messages in the same second are all there")
        self.assertEqual(result[0]["command"], "PLAYING")
        self.assertEqual(self.get("/messages", after="3").json, [])
        restarted = self.get("/messages", after="500").json
        self.assertEqual([m["sequence"] for m in restarted], [1, 2, 3], "numbering began again: all are sent")

    def test_messages_rejects_a_bad_sequence(self):
        response = self.get("/messages", after="abc")
        self.assertEqual(response.status_code, 400)

    def test_recordings_skip_empty_items(self):
        names = sorted(r["name"] for r in self.get("/recordings").json)
        self.assertEqual(names, ["Movie", "Show: One"])

    def test_active_and_series_recordings(self):
        self.assertEqual([r["name"] for r in self.get("/active_recordings").json], ["Future"])
        self.assertEqual(self.get("/active_recordings", terminal_id="other").json, [])
        series = self.get("/series_recordings").json
        self.assertEqual((series[0]["id"], series[0]["terminal_id"]), ("S1", TID))
        self.assertEqual(self.get("/series_recordings", terminal_id="other").json, [])

    def test_current_program(self):
        self.assertEqual(self.get("/current_program").status_code, 400)
        self.assertEqual(self.get("/current_program", box_id="other").json, {})
        self.client.get_program.return_value = Program(program_row(), {})
        self.assertEqual(self.get("/current_program", box_id=TID).json["title"], "News")
        self.client.get_program.return_value = None
        self.assertEqual(self.get("/current_program", box_id=TID).json, {})

    def test_find_program(self):
        self.assertEqual(self.get("/find_program").status_code, 400)
        self.client.find_program.return_value = [
            {"match": 0.9, "program": Program(program_row(), {}), "program_ids": ["p1"], "epg_channels": ["500"]}]
        result = self.get("/find_program", name="news").json
        self.assertEqual(result[0]["program"]["title"], "News")
        self.client.find_program.return_value = []
        self.assertEqual(self.get("/find_program", name="zzz").json, {})

    def test_epg(self):
        channels = {"500": EpgChannel({"epg_id": 500, "name": "ABC", "regions": [1]}),
                    "501": EpgChannel({"epg_id": 501, "name": "Not in guide", "regions": [1]})}
        self.client.epg_channels = channels
        self.client.epg_regions = {"1": EpgRegion(["SA", "Adelaide"], "1"), "2": EpgRegion(["NSW", "Sydney"], "2")}
        self.client.get_epg.return_value = {"500": [Program(program_row(), {})]}
        result = self.get("/epg", for_date="2026-12-17T18:00:00").json
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["channel"]["name"], "ABC")
        self.assertEqual([r["location"] for r in result[0]["regions"]], ["Adelaide"])
        self.assertEqual(result[0]["programs"][0]["epg_channel_id"], "500")
        self.assertEqual(self.get("/epg").status_code, 200)  # defaults to now

    def test_on_now(self):
        now = int(time.time() * 1000)
        hour = 3600 * 1000
        self.client.get_epg.return_value = {
            "500": [Program(program_row("p1", "Earlier", now - 2 * hour, now - hour), {}),
                    Program(program_row("p2", "On now", now - hour, now + hour), {}),
                    Program(program_row("p3", "Later", now + hour, now + 2 * hour), {})],
            "501": [Program(program_row("p4", "Tomorrow", now + 20 * hour, now + 21 * hour), {})],
            "502": []}
        result = self.get("/on_now").json
        self.assertEqual(list(result), ["500"])
        self.assertEqual(result["500"]["title"], "On now")
        self.assertEqual(result["500"]["epg_channel_id"], "500")

    def test_epg_rejects_a_bad_date(self):
        self.assertEqual(self.get("/epg", for_date="yesterday").status_code, 400)

    def test_epg_regions(self):
        self.client.epg_regions = {"1": EpgRegion(["SA", "Adelaide"], "1")}
        self.assertEqual(self.get("/epg_regions").json[0]["state"], "SA")


class ActionEndpointTests(AppTestCase):
    def test_mandatory_parameters(self):
        for path in ("/download", "/stream"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 400)
        for name in ("send_remote_key", "set_standby", "change_channel", "cancel_series", "record_series",
                     "record_program", "delete_recordings"):
            with self.subTest(name):
                self.assertEqual(self.act(name, terminal_id=TID).status_code, 400)

    def test_the_page_and_the_server_agree_on_the_addresses(self):
        rules = {rule.endpoint.rpartition(".")[2]: [next(iter(rule.methods - {"HEAD", "OPTIONS"})), rule.rule.strip("/")]
                 for rule in app.app.url_map.iter_rules()}
        actions = page_actions()
        self.assertEqual(len(actions), 17)
        self.assertEqual({name: rules.get(name) for name in actions}, actions)

    def test_the_addresses(self):
        self.assertEqual(self.http.delete("/boxes/100%7CAA%3ABB/recordings/1").status_code, 422, "another box")
        there = "/boxes/" + urllib.parse.quote(TID, safe="")
        self.assertEqual(self.http.delete(there + "/recordings/1").status_code, 200)
        self.handler.send_delete_recordings.assert_called_once()
        self.assertEqual(self.http.put(there + "/channel", json={"channel_id": 10}).status_code, 200)
        self.assertEqual(self.http.put(there + "/channel", data={"channel_id": 10}).status_code, 400, "only as JSON")

    def test_reading_never_changes_anything(self):
        for name in ("delete_recording", "record_program", "send_remote_key"):
            asked = self.http.get("/" + name, query_string={"terminal_id": TID, "recording_id": "1"})
            self.assertEqual(asked.status_code, 404, "the addresses before v2.2.0")
            asked.close()
        self.handler.send_delete_recordings.assert_not_called()

    def test_unknown_box(self):
        cases = {"send_remote_key": {"remote_key": "Stop"}, "change_channel": {"channel_id": "1"},
                 "cancel_recording": {"program_id": "1"}, "cancel_series": {"series_link": "S"},
                 "delete_recording": {"recording_id": "1"}}
        for name, params in cases.items():
            with self.subTest(name):
                self.assertEqual(self.act(name, terminal_id="other", **params).status_code, 422)
        for path in ("/download", "/stream"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path, terminal_id="other", recording_id="1").status_code, 422)

    def test_send_remote_key(self):
        response = self.act("send_remote_key", terminal_id=TID, remote_key="Stop")
        self.assertEqual(response.json, {"result": "key sent"})
        self.handler.send_remote_key.assert_called_with(TID, RemoteKey.Stop)
        self.assertEqual(self.act("send_remote_key", terminal_id=TID, remote_key="Nope").status_code, 422)

    def test_remote_key_record_records_the_current_program(self):
        self.client.get_program.return_value = Program(program_row("p9"), {})
        self.assertEqual(self.act("send_remote_key", terminal_id=TID, remote_key="Record").status_code, 200)
        params = self.handler.record_program.call_args.args[1]
        self.assertEqual((params.channel_id, params.program_id, params.epg_program_id), ("10", "p9", "EP1"))

    def test_remote_key_record_without_a_current_program(self):
        self.client.get_program.return_value = None
        response = self.act("send_remote_key", terminal_id=TID, remote_key="Record")
        self.assertEqual(response.status_code, 422)
        self.handler.record_program.assert_not_called()

    def test_change_channel(self):
        self.assertEqual(self.act("change_channel", terminal_id=TID, channel_id="10").status_code, 200)
        self.handler.play_channel.assert_called_with(TID, "10")

    def test_cancel_recording_and_series(self):
        self.assertEqual(self.act("cancel_recording", terminal_id=TID, program_id="p1").status_code, 200)
        self.handler.cancel_recording.assert_called_with(TID, "p1")
        self.assertEqual(self.act("cancel_series", terminal_id=TID, series_link="S1").status_code, 200)
        self.handler.cancel_series.assert_called_with(TID, "", "S1")

    def test_record_program(self):
        response = self.act("record_program", program_id="p1", epg_program_id="EP1", epg_channel_id="500")
        self.assertEqual(response.json, {"result": "program recording"})
        params = self.handler.record_program.call_args.args[1]
        self.assertEqual((params.channel_id, params.program_id), ("10", "p1"))

    def test_record_program_for_an_unknown_channel_or_no_box(self):
        response = self.act("record_program", program_id="p1", epg_program_id="EP1", epg_channel_id="999")
        self.assertEqual(response.status_code, 422)
        self.client.get_boxes.return_value = {}
        response = self.act("record_program", program_id="p1", epg_program_id="EP1", epg_channel_id="500")
        self.assertEqual(response.status_code, 422)
        self.handler.record_program.assert_not_called()

    def test_record_series(self):
        params = {"program_id": "p1", "epg_program_id": "EP1", "epg_channel_id": "500", "series_link": "SL"}
        self.assertEqual(self.act("record_series", **params).json, {"result": "series linked"})
        sent = self.handler.record_series.call_args.args[1]
        self.assertEqual((sent.series_link, sent.channel_id), ("SL", "10"))

    def test_record_series_for_an_unknown_channel_or_no_box(self):
        params = {"program_id": "p1", "epg_program_id": "EP1", "series_link": "SL"}
        self.assertEqual(self.act("record_series", epg_channel_id="999", **params).status_code, 422)
        self.client.get_boxes.return_value = {}
        self.assertEqual(self.act("record_series", epg_channel_id="500", **params).status_code, 422)
        self.handler.record_series.assert_not_called()

    def test_delete_recording(self):
        response = self.act("delete_recording", terminal_id=TID, recording_id="1")
        self.assertEqual(response.json, {"result": "recording deleted"})
        self.handler.send_delete_recordings.assert_called_with(TID, [1])
        self.assertEqual(self.act("delete_recording", terminal_id=TID, recording_id="x").status_code, 400)

    def test_delete_several_recordings(self):
        response = self.act("delete_recordings", terminal_id=TID, recording_ids="1, 2,2,")
        self.assertEqual(response.json, {"result": "recordings deleted", "count": 2})
        self.handler.send_delete_recordings.assert_called_with(TID, [1, 2])
        for ids in ("", "1,x", "-1", ",".join(["1"] * (recordings.MAX_DELETE + 1))):
            self.assertEqual(self.act("delete_recordings", terminal_id=TID, recording_ids=ids).status_code, 400, ids)
        self.assertEqual(self.act("delete_recordings", terminal_id="nope", recording_ids="1").status_code, 422)
        cross = act(self.http, "delete_recordings", {"terminal_id": TID, "recording_ids": "1"}, {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(cross.status_code, 403)

    def test_nothing_sent_while_reconnecting_is_a_503(self):
        """pyfetchtv returns False when its connection to Fetch is down, and does not send the message later"""
        self.client.get_program.return_value = Program(program_row("p9"), {})
        cases = {
            "send_remote_key": ({"terminal_id": TID, "remote_key": "Stop"}, "send_remote_key"),
            "send_remote_key?record": ({"terminal_id": TID, "remote_key": "Record"}, "record_program"),
            "change_channel": ({"terminal_id": TID, "channel_id": "10"}, "play_channel"),
            "cancel_recording": ({"terminal_id": TID, "program_id": "p1"}, "cancel_recording"),
            "cancel_series": ({"terminal_id": TID, "series_link": "S1"}, "cancel_series"),
            "record_series": ({"program_id": "p1", "epg_program_id": "EP1", "epg_channel_id": "500",
                                "series_link": "SL"}, "record_series"),
            "record_program": ({"program_id": "p1", "epg_program_id": "EP1", "epg_channel_id": "500"},
                                "record_program"),
            "delete_recording": ({"terminal_id": TID, "recording_id": "1"}, "send_delete_recordings"),
            "delete_recordings": ({"terminal_id": TID, "recording_ids": "1,2"}, "send_delete_recordings"),
        }
        for path, (params, sender) in cases.items():
            with self.subTest(path=path):
                getattr(self.handler, sender).return_value = False
                response = self.act(path.split("?")[0], **params)
                getattr(self.handler, sender).return_value = True
                self.assertEqual(response.status_code, 503)
                self.assertEqual(response.json, {"error": fetch_system.NOT_SENT})
                getattr(self.handler, sender).assert_called()


class StandbyTests(AppTestCase):
    """The power key toggles, so the box is asked for its state first and the key pressed only when needed"""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(power, "STANDBY_ANSWER_SEC", 0.5))
        self.enterContext(patch.object(power, "STANDBY_RECHECK_SEC", ()))  # no timers outliving a test
        self.standby = False
        self.client.messages = [published(1, SubscriberMessage(0, {}, MessageType.BOX, MessageTypeIn.BOX_FOUND, TID))]
        self.handler.send_is_alive.side_effect = self.answer

    def answer(self, terminal_id):
        """The box's I_AM_ALIVE, handled as pyfetchtv does: the same box takes the state in, and the changes and
        then BOX_FOUND are published with the next sequence numbers"""
        message = {"sender": terminal_id,
                   "message": {"type": "I_AM_ALIVE", "data": {**box_json(), "standby": self.standby}}}
        for event in self.box.process_message_events(message):
            self.client.messages.append(published(self.client.messages[-1].sequence + 1, event))
        return True

    def test_the_box_is_put_in_standby_and_asked_again_later(self):
        power.STANDBY_RECHECK_SEC = (0.01,)
        response = self.act("set_standby", terminal_id=TID, standby="true")
        self.assertEqual(response.json, {"result": "key sent", "standby": True})
        self.handler.send_remote_key.assert_called_once_with(TID, RemoteKey.Power)
        time.sleep(0.2)
        self.assertEqual(self.handler.send_is_alive.call_count, 2, "asked once before, and again after")

    def test_what_the_box_said_is_logged(self):
        logging.disable(logging.NOTSET)
        self.addCleanup(logging.disable, logging.CRITICAL)
        with self.assertLogs(config.logger, "INFO") as logs:
            self.act("set_standby", terminal_id=TID, standby="true")
        self.assertIn("Standby asked; the box says standby=False idle=False play_state=PLAYING",
                      [r.getMessage() for r in logs.records])

    def test_nothing_is_pressed_when_the_box_is_already_as_asked(self):
        self.standby = True
        self.assertEqual(self.act("set_standby", terminal_id=TID, standby="true").json["result"], "unchanged")
        self.assertEqual(self.act("set_standby", terminal_id=TID, standby="false").json["result"], "key sent")
        self.handler.send_remote_key.assert_called_once_with(TID, RemoteKey.Power)

    def test_the_same_box_is_used_once_its_new_state_arrives(self):
        box = self.box
        self.standby = True
        self.assertEqual(self.act("set_standby", terminal_id=TID, standby="false").json["result"], "key sent")
        self.assertIs(self.box, box, "pyfetchtv updates the box in place")
        self.assertTrue(box.is_in_standby)

    def test_no_answer_from_the_box_presses_nothing(self):
        self.handler.send_is_alive.side_effect = None
        self.handler.send_is_alive.return_value = True
        response = self.act("set_standby", terminal_id=TID, standby="true")
        self.assertEqual(response.status_code, 504)
        self.handler.send_remote_key.assert_not_called()

    def test_only_a_newer_box_message_for_this_box_is_an_answer(self):
        other = "200|11:22:33:44:55:66"

        def other_answers(_terminal_id):  # another box's state and other news, but nothing from this box
            self.client.messages.append(published(2, SubscriberMessage(0, {}, MessageType.BOX,
                                                                       MessageTypeIn.BOX_FOUND, other)))
            self.client.messages.append(published(3, SubscriberMessage(0, {}, MessageType.STATE,
                                                                       MessageTypeIn.PLAYING, TID)))
            return True

        self.handler.send_is_alive.side_effect = other_answers
        self.assertEqual(self.act("set_standby", terminal_id=TID, standby="true").status_code, 504)
        self.handler.send_remote_key.assert_not_called()

    def test_nothing_sent_while_reconnecting_is_a_503(self):
        self.handler.send_is_alive.side_effect = None
        self.handler.send_is_alive.return_value = False
        response = self.act("set_standby", terminal_id=TID, standby="true")
        self.assertEqual((response.status_code, response.json), (503, {"error": fetch_system.NOT_SENT}))
        self.handler.send_remote_key.assert_not_called()

    def test_a_power_key_not_sent_is_a_503(self):
        self.handler.send_remote_key.return_value = False
        response = self.act("set_standby", terminal_id=TID, standby="true")
        self.assertEqual(response.status_code, 503)
        self.handler.send_remote_key.assert_called_once_with(TID, RemoteKey.Power)

    def test_bad_requests(self):
        self.assertEqual(self.act("set_standby", terminal_id=TID, standby="maybe").status_code, 400)
        self.assertEqual(self.act("set_standby", terminal_id="nope", standby="true").status_code, 422)
        cross = act(self.http, "set_standby", {"terminal_id": TID, "standby": "true"}, {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(cross.status_code, 403)

    def test_the_page_is_told_whether_the_box_is_in_standby(self):
        self.client.get_boxes.return_value = {TID: FetchTvBox(self.handler, {**box_json(), "standby": True})}
        self.assertIs(self.get("/boxes").json[TID]["is_in_standby"], True)


class BoxStateLogTests(unittest.TestCase):
    """Each box's standby flag, idle flag and play state are logged when any of them changes"""

    def setUp(self):
        logging.disable(logging.NOTSET)  # the module turns logging off; these tests read it
        self.addCleanup(logging.disable, logging.CRITICAL)

    def box(self, **over):
        return FetchTvBox(MagicMock(), {**box_json(), **over})

    def test_power_state(self):
        self.assertEqual(power.power_state(self.box()), "standby=False idle=False play_state=PLAYING")
        self.assertEqual(power.power_state(self.box(standby=True, idle=True)), "standby=True idle=True play_state=PLAYING")

    def test_only_changes_are_logged(self):
        log = power.BoxStateLog()
        with self.assertLogs(config.logger, "INFO") as logs:
            log.check([self.box()])
            log.check([self.box()])
            log.check([self.box(idle=True)])
        self.assertEqual([r.getMessage() for r in logs.records],
                         ["Box Lounge: standby=False idle=False play_state=PLAYING",
                          "Box Lounge: standby=False idle=True play_state=PLAYING"])

    def test_the_watcher_checks_until_the_boxes_can_be_read(self):
        boxes = Mock(side_effect=[RuntimeError("replaced while read")] + [{TID: self.box()}] * 1000)
        stop = threading.Event()
        with self.assertLogs(config.logger, "INFO") as logs:
            thread = power.BoxStateLog().watch(boxes, interval=0.01, stop=stop)
            for _ in range(100):
                if boxes.call_count >= 3:
                    break
                time.sleep(0.01)
            stop.set()
            thread.join(1)
        self.assertFalse(thread.is_alive())
        messages = [r.getMessage() for r in logs.records]
        self.assertIn("Could not read the boxes' state", messages)
        self.assertIn("Box Lounge: standby=False idle=False play_state=PLAYING", messages)


class BoxFolderTestCase(AppTestCase):
    """Recordings served by a stand-in for the box's DLNA server"""

    def setUp(self):
        super().setUp()
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.fake = self.enterContext(FakeBox(self.folder.name))
        box_reader._timelines.clear()

    def add_recording(self, disk_id, data, recording_id=1, **fields):
        with open(os.path.join(self.folder.name, disk_id), "wb") as file:
            file.write(data)
        bj = box_json()
        bj["sysInfo"]["dlnaURL"] = self.fake.url("")
        bj["recordings"] = [{"id": recording_id, "diskId": disk_id, "name": "Show: One", "size": 5, **fields}]
        self.box = FetchTvBox(self.handler, bj)


class DownloadTests(BoxFolderTestCase):
    def setUp(self):
        super().setUp()
        self.data = clocked_stream(10)
        self.add_recording("7", self.data, seriesNumber="2", episodeNumber="3", episodeTitle="Pilot")

    def download(self, recording_id="1"):
        result = self.get("/download", terminal_id=TID, recording_id=recording_id)
        return result, result.get_data()

    def test_the_recording_exactly_with_its_size(self):
        result, body = self.download()
        self.assertEqual(body, self.data)  # the box's padding removed, nothing missing
        self.assertEqual(result.content_length, len(self.data))
        self.assertEqual(result.content_type, "video/mpeg")
        self.assertEqual(self.fake.requests, [("7.mpg", "bytes=0-")])

    def test_filename_has_series_episode_and_extension(self):
        result, _ = self.download()
        self.assertEqual(result.headers["Content-Disposition"], "attachment; filename=Show_One_-_S2E3_-_Pilot.mpeg")
        self.add_recording("8", b"", name="Movie", seriesNumber="1")
        result, _ = self.download()
        self.assertIn("Movie_(1).mpeg", result.headers["Content-Disposition"])

    def test_the_box_stopping_part_way_is_resumed(self):
        self.fake.break_after = 20_000
        self.assertEqual(self.download()[1], self.data)
        self.assertEqual(len(self.fake.requests), 2)

    def test_a_box_that_keeps_stopping_fails_the_download(self):
        self.fake.break_always = 20_000
        with self.assertRaises(box_reader.BoxReadError):
            self.download()

    def test_a_recording_in_progress_has_no_known_length(self):
        self.fake.growing.add("7")
        result, body = self.download()
        self.assertEqual(body, self.data)
        self.assertIsNone(result.content_length)

    def test_box_errors(self):
        self.fake.status = 500
        self.assertEqual(self.download()[0].status_code, 502)
        with patch.object(box_reader.requests, "get", side_effect=requests.ConnectionError()):
            self.assertEqual(self.download()[0].status_code, 502)

    def test_unknown_or_invalid_recordings(self):
        self.assertEqual(self.get("/download", terminal_id=TID, recording_id="99").status_code, 422)
        self.assertEqual(self.get("/download", terminal_id=TID, recording_id="x").status_code, 400)


class FakeInput(io.BytesIO):
    def close(self):
        self.written = self.getvalue()
        super().close()


class FakeProcess:
    def __init__(self, data=b"", chunk=4):
        self.stdin = FakeInput()
        self.stdout = io.BytesIO(data)
        self.killed = False
        self.waited = False

    def kill(self):
        self.killed = True

    def wait(self):
        self.waited = True


H264 = {"codec": "h264", "video": 0, "audio": 1, "services": 1, "progressive": True, "height": 1080}


def stream(index, kind, codec="x", **more):
    return {"index": index, "codec_type": kind, "codec_name": codec, **more}


class StreamCommandTests(unittest.TestCase):
    def test_interlaced_h264_is_converted_and_scaled_to_720_lines(self):
        # HD broadcasts are 1080i: browsers cannot decode interlaced H.264
        for picture in ({"progressive": False}, {"progressive": False, "height": None}, {}):
            with self.subTest(picture=picture):
                command = ffmpeg.ffmpeg_command({"codec": "h264", "video": 0, "audio": 1, "services": 1, "height": 1080,
                                              **picture})
                self.assertEqual(command[command.index("-c:v") + 1], "libx264")
                self.assertTrue(command[command.index("-vf") + 1].startswith("yadif=0:-1:1"))
                self.assertEqual(command[command.index("-preset") + 1], "superfast")
        command = ffmpeg.ffmpeg_command({**H264, "progressive": False})
        self.assertEqual(command[command.index("-vf") + 1], "yadif=0:-1:1,scale=-2:720")

    def test_standard_definition_is_converted_without_scaling(self):
        command = ffmpeg.ffmpeg_command({"codec": "mpeg2video", "video": 0, "audio": 1, "services": 1, "height": 576})
        self.assertEqual(command[command.index("-vf") + 1], "yadif=0:-1:1")
        self.assertEqual(command[command.index("-preset") + 1], "veryfast")

    def test_progressive_h264_video_is_copied(self):
        command = ffmpeg.ffmpeg_command(H264)
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertNotIn("libx264", command)

    def test_other_video_is_re_encoded_and_deinterlaced(self):
        for codec in ("mpeg2video", None):
            with self.subTest(codec=codec):
                command = ffmpeg.ffmpeg_command({**H264, "codec": codec})
                self.assertEqual(command[command.index("-c:v") + 1], "libx264")
                self.assertTrue(command[command.index("-vf") + 1].startswith("yadif=0:-1:1"))

    def test_exactly_the_chosen_streams_are_mapped(self):
        command = ffmpeg.ffmpeg_command({"codec": "h264", "video": 3, "audio": 5, "services": 2})
        maps = [command[i + 1] for i, arg in enumerate(command) if arg == "-map"]
        self.assertEqual(maps, ["0:3", "0:5"])

    def test_stream_index_zero_is_a_valid_audio_stream(self):
        command = ffmpeg.ffmpeg_command({"codec": "h264", "video": 1, "audio": 0, "services": 1})
        maps = [command[i + 1] for i, arg in enumerate(command) if arg == "-map"]
        self.assertEqual(maps, ["0:1", "0:0"])

    def test_a_service_without_audio_is_still_mapped(self):
        command = ffmpeg.ffmpeg_command({"codec": "h264", "video": 2, "audio": None, "services": 1})
        maps = [command[i + 1] for i, arg in enumerate(command) if arg == "-map"]
        self.assertEqual(maps, ["0:2"])

    def test_the_decoder_and_filters_are_held_to_a_few_threads(self):
        for chosen in (H264, dict(H264, progressive=False)):
            command = ffmpeg.ffmpeg_command(chosen)
            for option in ('-threads', '-filter_threads'):
                self.assertLess(command.index(option), command.index('-i'))
                self.assertEqual(command[command.index(option) + 1], '4')

    def test_only_a_converted_aerial_channel_is_analysed_for_less_time(self):
        interlaced = dict(H264, progressive=False)
        cmd = ffmpeg.ffmpeg_command(interlaced, live=True, aerial=True)
        self.assertLess(cmd.index('-analyzeduration'), cmd.index('-i'))
        self.assertEqual(cmd[cmd.index('-analyzeduration') + 1], '1000000')
        self.assertNotIn('-analyzeduration', ffmpeg.ffmpeg_command(interlaced, live=True))
        # copied video cannot start until a keyframe gives its size, which may take longer than that
        self.assertNotIn('-analyzeduration', ffmpeg.ffmpeg_command(H264, live=True, aerial=True))

    def test_live_fragments_do_not_change_recordings(self):
        for aerial in (True, False):
            cmd = ffmpeg.ffmpeg_command(H264, live=True, aerial=aerial)
            self.assertNotIn('-probesize', cmd)
            self.assertEqual(cmd[cmd.index('-frag_duration') + 1], '500000')
            self.assertNotIn('-tune', cmd)
            self.assertIn('copy', cmd)
        interlaced = dict(H264, progressive=False)
        self.assertIn('zerolatency', ffmpeg.ffmpeg_command(interlaced, live=True))
        for option in ('-tune', '-analyzeduration', '-frag_duration'):
            self.assertNotIn(option, ffmpeg.ffmpeg_command(interlaced))

    def test_output_is_browser_playable_fragmented_mp4_on_stdout(self):
        command = ffmpeg.ffmpeg_command(H264)
        self.assertEqual(command[command.index("-c:a") + 1], "aac")
        self.assertIn("frag_keyframe+empty_moov+default_base_moof", command)
        self.assertEqual(command[-3:], ["-f", "mp4", "pipe:1"])

    def test_the_recording_comes_in_on_stdin(self):
        command = ffmpeg.ffmpeg_command(H264)
        self.assertEqual(command[command.index("-i") - 2:command.index("-i") + 2], ["-f", "mpegts", "-i", "pipe:0"])

    def test_probe_failures_are_logged_with_the_reason(self):
        result = Mock(stdout=b"", stderr=b"Server returned 404 Not Found\n")
        with patch.object(subprocess, "run", return_value=result), \
                patch.object(config.logger, "warning") as warning:
            self.assertIsNone(ffmpeg.probe_streams("http://box/x"))
        self.assertIn("404", str(warning.call_args))

    def test_a_probe_that_finds_no_video_is_logged(self):
        result = Mock(stdout=b'{"streams": []}', stderr=b"nothing")
        with patch.object(subprocess, "run", return_value=result), patch.object(config.logger, "warning") as warning:
            self.assertIsNone(ffmpeg.probe_streams("http://box/x"))
        self.assertIn("no video", str(warning.call_args))

    def test_only_its_input_pipe_is_allowed(self):
        command = ffmpeg.ffmpeg_command(H264)
        self.assertEqual(command[command.index("-protocol_whitelist") + 1], "pipe")

    def test_a_single_service_stream_is_read_from_the_stream_list(self):
        info = {"streams": [stream(0, "video", "h264"), stream(1, "audio")]}
        self.assertEqual(ffmpeg.pick_streams(info), {"codec": "h264", "video": 0, "audio": 1, "services": 1,
                                                  "progressive": False, "height": None})
        info = {"streams": [stream(0, "video", "h264", field_order="progressive", height=720), stream(1, "audio")]}
        self.assertTrue(ffmpeg.pick_streams(info)["progressive"])
        self.assertEqual(ffmpeg.pick_streams(info)["height"], 720)
        info = {"streams": [stream(0, "video", "h264", field_order="tt", height=1080)]}
        self.assertFalse(ffmpeg.pick_streams(info)["progressive"])

    def test_the_first_service_with_video_is_played_with_its_own_audio(self):
        info = {"streams": [], "programs": [
            {"streams": [stream(1, "audio")]},                                         # a radio service
            {"streams": [stream(4, "video", "mpeg2video"), stream(5, "audio"), stream(6, "audio")]},
            {"streams": [stream(7, "video", "h264"), stream(8, "audio")]},
        ]}
        self.assertEqual(ffmpeg.pick_streams(info), {"codec": "mpeg2video", "video": 4, "audio": 5, "services": 2,
                                                  "progressive": False, "height": None})

    def test_no_video_gives_none(self):
        self.assertIsNone(ffmpeg.pick_streams({"streams": [stream(0, "audio")]}))
        self.assertIsNone(ffmpeg.pick_streams({"streams": [], "programs": [{"streams": []}]}))
        self.assertIsNone(ffmpeg.pick_streams({}))

    def test_probe_reads_the_streams(self):
        result = Mock(stdout=json.dumps({"streams": [stream(0, "video", "h264")]}).encode())
        with patch.object(subprocess, "run", return_value=result) as run:
            self.assertEqual(ffmpeg.probe_streams("http://box/x"),
                             {"codec": "h264", "video": 0, "audio": None, "services": 1, "progressive": False,
                              "height": None})
        self.assertEqual(run.call_args.kwargs["timeout"], config.PROBE_TIMEOUT_SEC)
        self.assertIn("-show_programs", run.call_args.args[0])

    def test_probe_warns_when_several_services_have_video(self):
        info = {"programs": [{"streams": [stream(0, "video")]}, {"streams": [stream(1, "video")]}]}
        with patch.object(subprocess, "run", return_value=Mock(stdout=json.dumps(info).encode())):
            with patch.object(config.logger, "warning") as warning:
                ffmpeg.probe_streams("http://box/x")
        warning.assert_called_once()

    def test_probe_failures_give_none(self):
        for outcome in ({"side_effect": OSError()}, {"side_effect": subprocess.TimeoutExpired("x", 1)},
                        {"return_value": Mock(stdout=b"not json")}, {"return_value": Mock(stdout=b"{}")},
                        {"return_value": Mock(stdout=b"[]")}, {"return_value": Mock(stdout=b"null")},
                        {"return_value": Mock(stdout=b'{"streams": []}')}):
            with self.subTest(outcome=outcome), patch.object(subprocess, "run", **outcome):
                self.assertIsNone(ffmpeg.probe_streams("http://box/x"))

    def test_release_once(self):
        release = Mock()
        once = ffmpeg.release_once(release)
        once()
        once()
        release.assert_called_once()


class FfmpegErrorLogTests(unittest.TestCase):
    def run_it(self, video, complaint):
        def popen(command, **kwargs):
            kwargs["stderr"].write(complaint)
            return FakeProcess(video)
        release = Mock()
        with patch.object(subprocess, "Popen", side_effect=popen), patch.object(config.logger, "warning") as warning:
            list(ffmpeg.run_ffmpeg(["ffmpeg"], release, iter([])))
        release.assert_called_once()
        return warning

    def test_ffmpegs_complaint_is_logged_when_it_produced_nothing(self):
        warning = self.run_it(b"", b"Connection refused")
        self.assertIn("Connection refused", str(warning.call_args))

    def test_nothing_is_logged_when_the_video_flowed(self):
        self.run_it(b"data", b"a harmless warning").assert_not_called()


class FeedTests(unittest.TestCase):
    def test_the_recording_is_copied_into_ffmpeg(self):
        pipe = FakeInput()
        ffmpeg.feed(iter([b"ab", b"cd"]), pipe)
        self.assertEqual(pipe.written, b"abcd")

    def test_ffmpeg_stopping_ends_the_copy_and_closes_the_recording(self):
        closed = []

        def recording():
            try:
                yield b"x"
                yield b"y"
            finally:
                closed.append(True)
        pipe = Mock()
        pipe.write.side_effect = BrokenPipeError()
        ffmpeg.feed(recording(), pipe)
        self.assertEqual(closed, [True])
        pipe.close.assert_called_once()

    def test_box_failures_are_logged(self):
        def recording():
            yield b"x"
            raise box_reader.BoxReadError("ended early")
        pipe = FakeInput()
        with patch.object(config.logger, "warning") as warning:
            ffmpeg.feed(recording(), pipe)
        self.assertIn("ended early", str(warning.call_args))
        self.assertEqual(pipe.written, b"x")


class StreamTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.slots = threading.BoundedSemaphore(1)
        self.enterContext(patch.object(state, "stream_slots", self.slots))
        self.enterContext(patch.object(shutil, "which", return_value="/usr/bin/ffmpeg"))
        self.enterContext(patch.object(ffmpeg, "probe_streams", return_value=H264))
        self.opened = self.enterContext(patch.object(box_reader, "open_recording",
                                                     return_value=(100, iter([b"ts-data"]))))

    def stream(self, process, **params):
        with patch.object(subprocess, "Popen", return_value=process) as popen:
            result = self.get("/stream", terminal_id=TID, recording_id="1", **params)
            body = result.get_data()
        return result, body, popen

    def test_streams_ffmpeg_output(self):
        process = FakeProcess(b"mp4-bytes" * 100)
        result, body, popen = self.stream(process)
        self.assertEqual(body, b"mp4-bytes" * 100)
        self.assertEqual(result.content_type, "video/mp4")
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertEqual(popen.call_args.args[0], ffmpeg.ffmpeg_command(H264))
        self.assertEqual(self.opened.call_args.args, (DLNA + "7.mpg", 0))
        self.assertTrue(process.killed and process.waited)

    def test_starting_part_way_through(self):
        timeline = Mock()
        timeline.offset_for.return_value = 18800
        with patch.object(box_reader, "timeline", return_value=timeline):
            self.stream(FakeProcess(b"x"), start="61.5")
        timeline.offset_for.assert_called_once_with(60.5)  # a second early
        self.assertEqual(self.opened.call_args.args, (DLNA + "7.mpg", 18800))

    def test_a_recording_that_cannot_be_seeked_plays_from_the_start(self):
        with patch.object(box_reader, "timeline", return_value=None):
            self.stream(FakeProcess(b"x"), start="30")
        self.assertEqual(self.opened.call_args.args, (DLNA + "7.mpg", 0))

    def test_bad_start_times(self):
        for start in ("x", "-1", "nan", "inf"):
            with self.subTest(start=start):
                self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="1", start=start).status_code, 400)

    def test_the_box_failing_gives_back_the_slot(self):
        self.opened.side_effect = box_reader.BoxReadError("The box answered 500")
        self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="1").status_code, 502)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_the_stream_slot_is_released_afterwards(self):
        self.stream(FakeProcess(b"x"))
        self.assertTrue(self.slots.acquire(blocking=False))  # free again

    def test_the_slot_is_released_when_the_browser_never_reads(self):
        process = FakeProcess(b"x" * 1000)
        with patch.object(subprocess, "Popen", return_value=process):
            result = self.http.get("/stream", query_string={"terminal_id": TID, "recording_id": "1"},
                                   buffered=False)
            self.assertEqual(result.status_code, 200)
            result.close()  # the response is dropped without being read
        self.assertTrue(process.killed)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_ffmpeg_is_stopped_when_the_browser_goes_away(self):
        process = FakeProcess(b"x" * 1000)
        with patch.object(subprocess, "Popen", return_value=process), patch.object(config, "STREAM_CHUNK_SIZE", 10):
            result = self.http.get("/stream", query_string={"terminal_id": TID, "recording_id": "1"},
                                   buffered=False)
            iterator = iter(result.response)
            next(iterator)
            result.close()  # the browser disconnects part way through
        self.assertTrue(process.killed)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_too_many_streams(self):
        self.slots.acquire()
        with patch.object(subprocess, "Popen") as popen, patch.object(config, "STREAM_WAIT_SEC", 0.05):
            response = self.get("/stream", terminal_id=TID, recording_id="1")
        self.assertEqual(response.status_code, 429)
        popen.assert_not_called()

    def test_a_seek_waits_for_the_stream_it_replaces_to_finish(self):
        # the browser drops the old stream as it asks for the new one; the server notices a moment later
        self.slots.acquire()
        threading.Timer(0.2, self.slots.release).start()
        started = time.monotonic()
        result, body, _ = self.stream(FakeProcess(b"x"))
        self.assertEqual((result.status_code, body), (200, b"x"))
        self.assertGreaterEqual(time.monotonic() - started, 0.15)

    def test_a_failure_starting_releases_the_slot(self):
        with patch.object(ffmpeg, "probe_streams", side_effect=RuntimeError("boom")):
            self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="1").status_code, 500)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_a_recording_that_cannot_be_read_yet_is_a_retryable_error(self):
        with patch.object(ffmpeg, "probe_streams", return_value=None), patch.object(subprocess, "Popen") as popen:
            response = self.get("/stream", terminal_id=TID, recording_id="1")
        self.assertEqual(response.status_code, 502)
        popen.assert_not_called()
        self.assertTrue(self.slots.acquire(blocking=False), "the slot is given back")

    def test_without_ffmpeg(self):
        with patch.object(shutil, "which", return_value=None):
            response = self.get("/stream", terminal_id=TID, recording_id="1")
        self.assertEqual(response.status_code, 501)
        self.assertIn("ffmpeg", response.json["error"])

    def test_invalid_and_unknown_recordings(self):
        self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="x").status_code, 400)
        self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="99").status_code, 422)


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg is not installed")
class StreamWithRealFfmpegTests(AppTestCase):
    """Plays real MPEG transport streams (like the box's) through the real ffmpeg"""

    @classmethod
    def make_stream(cls, folder, name, video_codec):
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=25",
             "-f", "lavfi", "-i", "sine=duration=2", "-c:v", video_codec, "-c:a", "mp2", "-f", "mpegts",
             os.path.join(folder, name)], check=True)

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.make_stream(cls.folder.name, "h264.ts", "libx264")
        cls.make_stream(cls.folder.name, "mpeg2.ts", "mpeg2video")

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def play(self, name, growing=False, **params):
        with FakeBox(self.folder.name) as box:
            if growing:
                box.growing.add(name)
            bj = box_json()
            bj["sysInfo"]["dlnaURL"] = box.url("")
            bj["recordings"] = [{"id": 1, "diskId": name, "name": "Test", "size": 5}]
            self.box = FetchTvBox(self.handler, bj)
            self.client.get_box.side_effect = lambda tid: self.box
            response = self.get("/stream", terminal_id=TID, recording_id="1", **params)
            data = response.get_data()
        path = os.path.join(self.folder.name, "out-" + name + ".mp4")
        with open(path, "wb") as out:
            out.write(data)
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,codec_name",
                                "-of", "json", path], capture_output=True, check=True)
        streams = {s["codec_type"]: s["codec_name"] for s in json.loads(probe.stdout)["streams"]}
        return data, streams

    def test_h264_transport_stream_becomes_mp4_with_aac(self):
        data, streams = self.play("h264.ts")
        self.assertEqual(data[4:8], b"ftyp")
        self.assertEqual(streams, {"video": "h264", "audio": "aac"})

    def test_a_recording_without_audio_still_plays(self):
        path = os.path.join(self.folder.name, "silent.ts")
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=25",
                        "-c:v", "libx264", "-f", "mpegts", path], check=True)
        data, streams = self.play("silent.ts")
        self.assertEqual(streams, {"video": "h264"})

    def make_ts(self, name, args):
        path = os.path.join(self.folder.name, name)
        subprocess.run(["ffmpeg", "-v", "error", "-y"] + args + ["-f", "mpegts", path], check=True)

    def test_a_multi_service_stream_plays_one_service_with_its_own_audio(self):
        video = ["-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=25"]
        self.make_ts("mux.ts", ["-f", "lavfi", "-i", "sine=duration=2"] + video + video +
                     ["-f", "lavfi", "-i", "sine=duration=2:frequency=900",
                      "-map", "0:a", "-map", "1:v", "-map", "2:v", "-map", "3:a",
                      "-c:v", "libx264", "-program", "title=radio:st=0",
                      "-program", "title=tv1:st=1:st=3", "-program", "title=tv2:st=2"])
        data, streams = self.play("mux.ts")
        self.assertEqual(streams, {"video": "h264", "audio": "aac"})
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0",
                                os.path.join(self.folder.name, "out-mux.ts.mp4")], capture_output=True, check=True)
        self.assertEqual(sorted(probe.stdout.split()), [b"audio", b"video"], "one video and one audio only")

    def test_mpeg2_video_is_re_encoded_to_h264(self):
        data, streams = self.play("mpeg2.ts")
        self.assertEqual(streams, {"video": "h264", "audio": "aac"})

    def test_a_recording_still_being_made_plays(self):
        data, streams = self.play("h264.ts", growing=True)
        self.assertEqual(streams, {"video": "h264", "audio": "aac"})

    def duration_and_first_frame(self, path):
        probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                                "format=duration", "-of", "json", path], capture_output=True, check=True)
        return float(json.loads(probe.stdout)["format"]["duration"])

    def test_playing_from_part_way_through(self):
        self.make_ts("long.ts", ["-f", "lavfi", "-i", "testsrc=duration=20:size=320x240:rate=25",
                                 "-f", "lavfi", "-i", "sine=duration=20", "-c:v", "libx264", "-g", "25",
                                 "-c:a", "mp2"])
        box_reader._timelines.clear()
        whole = self.duration_and_first_frame(os.path.join(self.folder.name, "long.ts"))
        data, streams = self.play("long.ts", start="12")
        self.assertEqual(streams, {"video": "h264", "audio": "aac"})
        rest = self.duration_and_first_frame(os.path.join(self.folder.name, "out-long.ts.mp4"))
        self.assertAlmostEqual(rest, whole - 12, delta=2)  # from a keyframe at or a little before 12 s


GOOD = "correct horse battery"
BAD = "wrong horse battery"


class LoginTests(unittest.TestCase):
    def setUp(self):
        self.http = app.app.test_client()
        self.client = Mock(is_connected=True, login_error=None)
        self.client.get_boxes.return_value = {}
        self.enterContext(patch.object(state, "backend", FetchBackend(self.client)))
        self.enterContext(patch.dict(os.environ, {"PIN": "0123", "WEB_PASSWORD": GOOD}))
        self.enterContext(patch.object(security, "login_guard", security.LoginGuard()))

    def login(self, password, address="192.0.2.20"):
        return self.http.post("/login", data={"password": password}, environ_base={"REMOTE_ADDR": address})

    def test_pages_and_data_need_a_login(self):
        self.assertEqual(self.http.get("/index.html").headers["Location"], "login")
        self.assertEqual(self.http.get("/").headers["Location"], "login")
        response = self.http.get("/boxes")
        self.assertEqual((response.status_code, response.json), (401, {"error": "Log in first"}))
        self.assertEqual(self.http.get("/stream", query_string={"terminal_id": TID, "recording_id": "1"})
                         .status_code, 401)

    def test_the_login_page_and_what_it_needs_are_open(self):
        self.assertEqual(self.http.get("/login").status_code, 200)
        self.assertEqual(self.http.get("/img/fetchtv.png").status_code, 200)
        self.assertEqual(self.http.get("/js/ext/bootstrap.min.css").status_code, 200)
        self.assertEqual(self.http.get("/health").status_code, 200)

    def test_logging_in_and_out(self):
        response = self.login(GOOD)
        self.assertEqual((response.status_code, response.headers["Location"]), (303, "index.html"))
        cookie = response.headers["Set-Cookie"]
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertIn("Expires=", cookie, "the login lasts")
        self.assertEqual(self.http.get("/boxes").status_code, 200)
        self.assertEqual(self.http.get("/").headers["Location"], "index.html")
        self.assertEqual(self.http.post("/logout").headers["Location"], "login")
        self.assertEqual(self.http.get("/boxes").status_code, 401)

    def test_a_wrong_password(self):
        response = self.login(BAD)
        self.assertEqual(response.headers["Location"], "login?error=password")
        self.assertEqual(self.http.get("/boxes").status_code, 401)
        self.assertEqual(self.login("").headers["Location"], "login?error=password")

    def test_the_fetch_pin_is_not_the_password(self):
        self.assertEqual(self.login("0123").headers["Location"], "login?error=password")

    def test_without_a_password_configured_nobody_can_log_in(self):
        with patch.dict(os.environ, {"WEB_PASSWORD": ""}), patch.object(config.logger, "error") as error:
            self.assertEqual(self.login("").headers["Location"], "login?error=unset")
            self.assertEqual(self.login("0123").headers["Location"], "login?error=unset")
        self.assertEqual(error.call_count, 2)
        self.assertEqual(self.http.get("/boxes").status_code, 401)

    def test_the_password_is_checked_at_startup(self):
        with patch.object(config.logger, "error") as error, patch.object(config.logger, "warning") as warning:
            with patch.dict(os.environ, {"WEB_PASSWORD": ""}):
                security.check_web_password()
            self.assertEqual((error.call_count, warning.call_count), (1, 0))
            with patch.dict(os.environ, {"WEB_PASSWORD": "short"}):
                security.check_web_password()
            self.assertEqual((error.call_count, warning.call_count), (1, 1))
            security.check_web_password()
            self.assertEqual((error.call_count, warning.call_count), (1, 1))

    def test_too_many_wrong_passwords_lock_the_address_out(self):
        for _ in range(config.LOGIN_FAILURES_PER_ADDRESS):
            self.login(BAD)
        self.assertEqual(self.login(GOOD).headers["Location"], "login?error=locked")
        self.assertEqual(self.login(GOOD, "192.0.2.21").headers["Location"], "index.html")

    def test_too_many_wrong_passwords_from_everywhere_lock_everyone_out(self):
        for i in range(config.LOGIN_FAILURES_IN_ALL):
            self.login(BAD, f"192.0.2.{100 + i}")
        self.assertEqual(self.login(GOOD, "192.0.2.50").headers["Location"], "login?error=locked")

    def test_the_lockout_ends(self):
        clock = [1000.0]
        guard = security.LoginGuard(lambda: clock[0])
        for _ in range(config.LOGIN_FAILURES_PER_ADDRESS):
            guard.failed("a")
        self.assertTrue(guard.locked("a"))
        clock[0] += config.LOGIN_LOCKOUT_SEC
        self.assertFalse(guard.locked("a"))

    def test_a_good_login_clears_the_count(self):
        for _ in range(config.LOGIN_FAILURES_PER_ADDRESS - 1):
            self.login(BAD)
        self.login(GOOD)
        self.login(BAD)
        self.assertEqual(self.login(GOOD).headers["Location"], "index.html")

    def test_cross_site_logins_are_refused(self):
        response = self.http.post("/login", data={"password": GOOD}, headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status_code, 403)


class ForwardedForTests(unittest.TestCase):
    PROXY = "198.51.100.5"

    def seen(self, networks, remote, forwarded=None, proto=None):
        """The address and scheme the app sees for one request"""
        seen = {}

        def inner(environ, start_response):
            seen.update(address=environ["REMOTE_ADDR"], scheme=environ["wsgi.url_scheme"])
            return []

        environ = {"REMOTE_ADDR": remote, "wsgi.url_scheme": "http"}
        if forwarded is not None:
            environ["HTTP_X_FORWARDED_FOR"] = forwarded
        if proto is not None:
            environ["HTTP_X_FORWARDED_PROTO"] = proto
        security.ForwardedFor(inner, security.trusted_networks(networks))(environ, None)
        return seen["address"], seen["scheme"]

    def test_a_trusted_proxy_passes_on_the_client(self):
        self.assertEqual(self.seen("198.51.100.0/24", self.PROXY, "192.0.2.20", "https"), ("192.0.2.20", "https"))

    def test_the_client_is_the_last_address_that_is_not_a_proxy(self):
        # a client can put anything in the header; the proxies append the real address after it
        self.assertEqual(self.seen("198.51.100.0/24", self.PROXY, "203.0.113.9, 192.0.2.20, 198.51.100.7")[0],
                         "192.0.2.20")

    def test_headers_from_anyone_else_are_ignored(self):
        self.assertEqual(self.seen("198.51.100.0/24", "192.0.2.30", "192.0.2.20", "https"), ("192.0.2.30", "http"))
        self.assertEqual(self.seen("", self.PROXY, "192.0.2.20", "https"), (self.PROXY, "http"))

    def test_odd_headers_change_nothing(self):
        self.assertEqual(self.seen("198.51.100.0/24", self.PROXY), (self.PROXY, "http"))
        self.assertEqual(self.seen("198.51.100.0/24", self.PROXY, " , ", "gopher"), (self.PROXY, "http"))
        self.assertEqual(self.seen("198.51.100.0/24", self.PROXY, "198.51.100.8")[0], self.PROXY)

    def test_the_setting(self):
        self.assertEqual([str(n) for n in security.trusted_networks(" 172.16.0.0/12, 198.51.100.5 ,,")],
                         ["172.16.0.0/12", "198.51.100.5/32"])
        with patch.object(config.logger, "error") as error:
            self.assertEqual([str(n) for n in security.trusted_networks("caddy, 10.0.0.0/8")], ["10.0.0.0/8"])
        error.assert_called_once()

    def test_lockouts_count_the_client_behind_the_proxy(self):
        guard = security.LoginGuard()
        http = app.app.test_client()
        with patch.object(security, "login_guard", guard), patch.dict(os.environ, {"WEB_PASSWORD": GOOD}), \
                patch.object(app.app, "wsgi_app", security.ForwardedFor(app.app.wsgi_app, security.trusted_networks(
                    "198.51.100.0/24"))):
            for _ in range(config.LOGIN_FAILURES_PER_ADDRESS):
                http.post("/login", data={"password": BAD}, environ_base={"REMOTE_ADDR": self.PROXY},
                          headers={"X-Forwarded-For": "192.0.2.20"})
            other = http.post("/login", data={"password": GOOD}, environ_base={"REMOTE_ADDR": self.PROXY},
                              headers={"X-Forwarded-For": "192.0.2.21"})
        self.assertEqual(other.headers["Location"], "index.html")
        self.assertTrue(guard.locked("192.0.2.20"))


class StreamTokenTests(AppTestCase):
    @staticmethod
    def logged_out():
        return app.app.test_client()


    def test_a_secret_key_from_the_environment_signs_links_too(self):
        # SECRET_KEY in .env is text, the random default is bytes
        with patch.object(config, "SECRET_KEY", "text from .env"):
            url = security.signed_stream_url(TID, "1")
            args = dict(part.split("=", 1) for part in url.split("?", 1)[1].split("&"))
            args = {key: urllib.parse.unquote(value) for key, value in args.items()}
            self.assertTrue(security.valid_stream_token(args))
    def test_a_signed_link_plays_without_a_login(self):
        url = security.signed_stream_url(TID, "1")
        with patch.object(shutil, "which", return_value="/usr/bin/ffmpeg"), \
                patch.object(ffmpeg, "probe_streams", return_value=None):
            response = self.logged_out().get("/" + url + "&start=30")
        # let in: it got as far as reading the recording
        self.assertEqual(response.json, {"error": "The recording cannot be read from the box yet"})

    def test_bad_or_expired_links_are_refused(self):
        url = security.signed_stream_url(TID, "1")
        for changed in (url.replace("recording_id=1", "recording_id=2"), url[:-4] + "0000",
                        url.replace("expires=", "expires=x"), "stream?terminal_id=a&recording_id=1"):
            with self.subTest(url=changed):
                self.assertEqual(self.logged_out().get("/" + changed).status_code, 401)
        with patch.object(time, "time", return_value=time.time() + config.STREAM_TOKEN_SEC + 5):
            self.assertEqual(self.logged_out().get("/" + url).status_code, 401)

    def test_links_only_play(self):
        url = security.signed_stream_url(TID, "1")
        query = url.split("?", 1)[1]
        self.assertEqual(self.logged_out().get("/download?" + query).status_code, 401)


class OwnPlayerTests(BoxFolderTestCase):
    """Playing in the computer's own player: a playlist, and the recording itself with byte ranges for seeking"""

    def setUp(self):
        super().setUp()
        # the test client leaves answers open, which would use up the real slots
        self.enterContext(patch.object(state, "direct_slots", threading.BoundedSemaphore(50)))
        self.data = clocked_stream(10)
        self.add_recording("7", self.data, seriesNumber="2", episodeNumber="3", episodeTitle="Pilot")

    def test_the_playlist_links_to_the_recording_with_a_signed_link(self):
        result = self.get("/play.m3u", terminal_id=TID, recording_id="1")
        self.assertEqual(result.mimetype, "audio/x-mpegurl")
        self.assertEqual(result.headers["Content-Disposition"], "inline; filename=Show_One_-_S2E3_-_Pilot.m3u")
        lines = result.get_data(as_text=True).splitlines()
        self.assertEqual(lines[:2], ["#EXTM3U", "#EXTINF:-1,Show: One - S2E3 - Pilot"])
        self.assertTrue(lines[2].startswith("http://localhost/ts?terminal_id="), "a full link, for the player")
        query = dict(urllib.parse.parse_qsl(lines[2].split("?", 1)[1]))
        self.assertTrue(security.valid_stream_token(query))
        self.assertEqual(self.get("/play.m3u", terminal_id=TID, recording_id="9").status_code, 422)

    def test_the_whole_recording_exactly_without_a_login(self):
        url = security.signed_stream_url(TID, "1", "ts")
        result = app.app.test_client().get("/" + url)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.get_data(), self.data)
        self.assertEqual(result.content_length, len(self.data))
        self.assertEqual(result.mimetype, "video/mp2t")
        self.assertEqual(result.headers["Accept-Ranges"], "bytes")

    def test_a_range_is_exact_from_any_byte(self):
        start = len(self.data) // 2 // 188 * 188 + 77  # not on a packet boundary: the box itself would garble this
        result = self.http.get("/ts", query_string={"terminal_id": TID, "recording_id": "1"},
                               headers={"Range": f"bytes={start}-{start + 999}"})
        self.assertEqual(result.status_code, 206)
        self.assertEqual(result.get_data(), self.data[start:start + 1000])
        self.assertEqual(result.headers["Content-Range"], f"bytes {start}-{start + 999}/{len(self.data)}")
        open_ended = self.http.get("/ts", query_string={"terminal_id": TID, "recording_id": "1"},
                                   headers={"Range": f"bytes={start}-"})
        self.assertEqual(open_ended.get_data(), self.data[start:])

    def test_only_so_many_play_at_once(self):
        ask = {"path": "/ts", "query_string": {"terminal_id": TID, "recording_id": "1"}}
        with patch.object(state, "direct_slots", threading.BoundedSemaphore(1)), \
                patch.object(config, "STREAM_WAIT_SEC", 0.01):
            with self.http.get(**ask) as playing:
                self.assertEqual(playing.status_code, 200)
                self.assertEqual(self.http.get(**ask).status_code, 429)
            # each way an answer can end lets the next one play
            self.http.head(**ask).close()
            self.http.get("/ts", query_string={"terminal_id": TID, "recording_id": "9"}).close()
            with patch.object(box_reader, "open_recording", side_effect=ZeroDivisionError), \
                    patch.dict(app.app.config, PROPAGATE_EXCEPTIONS=False):
                self.assertEqual(self.http.get(**ask).status_code, 500)
            with self.http.get(**ask) as again:
                self.assertEqual(again.get_data(), self.data)

    def test_a_range_past_the_end_is_refused(self):
        result = self.http.get("/ts", query_string={"terminal_id": TID, "recording_id": "1"},
                               headers={"Range": f"bytes={len(self.data) + 10}-"})
        self.assertEqual(result.status_code, 416)
        self.assertEqual(result.headers["Content-Range"], f"bytes */{len(self.data)}")

    def test_a_recording_in_progress_plays_from_its_start_without_ranges(self):
        self.fake.growing.add("7")
        result = self.http.get("/ts", query_string={"terminal_id": TID, "recording_id": "1"},
                               headers={"Range": "bytes=5000-"})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.headers["Accept-Ranges"], "none")
        self.assertEqual(result.get_data(), self.data)

    def test_the_box_failing_is_reported(self):
        self.fake.status = 500
        self.assertEqual(self.get("/ts", terminal_id=TID, recording_id="1").status_code, 502)

    def test_a_recording_just_started_is_waited_for(self):
        # the box answers 404 for a few seconds after a recording starts; the player asks only once
        answers = iter([box_reader.BoxReadError("404", 404), box_reader.BoxReadError("404", 404)])
        real = box_reader.recording_size

        def size(url):
            failure = next(answers, None)
            if failure:
                raise failure
            return real(url)
        with patch.object(box_reader, "recording_size", side_effect=size), \
                patch.object(config, "READY_POLL_SEC", 0.01):
            result = self.get("/ts", terminal_id=TID, recording_id="1")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.get_data(), self.data)

    def test_a_recording_that_never_appears_is_reported(self):
        self.fake.status = 404
        with patch.object(config, "READY_WAIT_SEC", 0.05), patch.object(config, "READY_POLL_SEC", 0.01):
            self.assertEqual(self.get("/ts", terminal_id=TID, recording_id="1").status_code, 502)

    def test_the_signed_link_is_only_for_playing(self):
        query = security.signed_stream_url(TID, "1", "ts").split("?", 1)[1]
        self.assertEqual(app.app.test_client().get("/play.m3u?" + query).status_code, 401)
        self.assertEqual(app.app.test_client().get("/download?" + query).status_code, 401)


class StreamInfoTests(BoxFolderTestCase):
    def test_a_finished_recording_can_be_played_from_any_point(self):
        self.add_recording("7", clocked_stream(30))
        info = self.get("/stream_info", terminal_id=TID, recording_id="1").json
        self.assertAlmostEqual(info["duration"], 29.8, delta=0.1)
        self.assertTrue(info["seekable"])
        self.assertTrue(info["url"].startswith("stream?terminal_id=" + TID.replace("|", "%7C").replace(":", "%3A")))
        self.assertIn("&token=", info["url"])

    def test_the_box_link_for_a_player_of_its_own(self):
        self.add_recording("7", clocked_stream(30))
        self.fake.growing.add("7")
        link = self.get("/stream_info", terminal_id=TID, recording_id="1").json["box_url"]
        self.assertEqual(link, self.fake.url("7.mpg"))
        with requests.get(link, timeout=5, stream=True) as answer:  # it never ends: read its start only
            self.assertEqual(answer.status_code, 200, "plays while it is still being recorded")
            self.assertEqual(answer.raw.read(188)[0], 0x47)

    def test_advertisement_breaks_come_from_the_marker_file(self):
        self.add_recording("7", clocked_stream(30))
        self.assertEqual(self.get("/stream_info", terminal_id=TID, recording_id="1").json["breaks"], [])
        with TemporaryDirectory() as folder, patch.object(state, "DATA_DIR", Path(folder)):
            (Path(folder) / "adbreaks").mkdir()
            (Path(folder) / "adbreaks" / "1.edl").write_text(
                "700.5\t900.25\t0\n100 160 3\nnot a line\n10\n1085.72 1087.16 0\n50 inf 0\n", encoding="utf-8")
            self.assertEqual(self.get("/stream_info", terminal_id=TID, recording_id="1").json["breaks"],
                             [[100.0, 160.0], [700.5, 900.25]])
            (Path(folder) / "adbreaks" / "1.edl").unlink()
            (Path(folder) / "adbreaks" / "1.edl").mkdir()  # cannot be read
            self.assertEqual(self.get("/stream_info", terminal_id=TID, recording_id="1").json["breaks"], [])

    def test_how_far_it_was_watched_is_remembered(self):
        self.add_recording("7", clocked_stream(30))
        query = {"terminal_id": TID, "recording_id": "1"}
        with TemporaryDirectory() as folder, patch.object(state, "DATA_DIR", Path(folder)):
            self.assertIsNone(self.get("/stream_info", **query).json["resume"])
            self.assertEqual(self.act("save_position", position="300", duration="3000", **query).status_code, 200)
            self.assertEqual(self.get("/stream_info", **query).json["resume"], 300)
            [entry] = self.http.get("/positions").get_json()["played"]
            self.assertEqual((entry["position"], entry["duration"], entry["recording_id"]), (300, 3000, query["recording_id"]))
            self.assertEqual(self.act("unlist_played", **query).status_code, 200)
            self.assertTrue(self.http.get("/positions").get_json()["played"][0]["hidden"])
            self.assertEqual(self.act("unlist_played", terminal_id=TID, recording_id="9").status_code, 422)
            for bad in ({}, {"position": "x", "duration": "1"}, {"position": "nan", "duration": "1"}):
                self.assertEqual(self.act("save_position", **query, **bad).status_code, 400, bad)
            self.assertEqual(self.act("save_position", terminal_id=TID, recording_id="9").status_code, 422)
            (Path(folder) / "positions.tmp").mkdir()  # cannot be written
            self.assertEqual(self.act("save_position", position="400", duration="3000", **query).status_code, 500)

    def test_a_recording_still_being_made_plays_from_the_start(self):
        self.add_recording("7", clocked_stream(30))
        self.fake.growing.add("7")
        info = self.get("/stream_info", terminal_id=TID, recording_id="1").json
        self.assertEqual((info["duration"], info["seekable"]), (None, False))

    def test_errors(self):
        self.add_recording("7", clocked_stream(1))
        self.fake.status = 500
        self.assertEqual(self.get("/stream_info", terminal_id=TID, recording_id="1").status_code, 502)
        self.assertEqual(self.get("/stream_info", terminal_id=TID, recording_id="9").status_code, 422)
        self.assertEqual(self.get("/stream_info", terminal_id=TID).status_code, 400)


class FilenameTests(unittest.TestCase):
    def test_create_valid_filename(self):
        self.assertEqual(replies.create_valid_filename('  A<b>:"c"/d\\e|f?g*h\ti  '), "Abcdefgh_i")
        self.assertEqual(len(replies.create_valid_filename("x" * 400)), replies.MAX_FILENAME)



class ChannelEndpointTests(AppTestCase):
    """The best channels, the region, and starting and stopping the channel scan"""

    def setUp(self):
        super().setUp()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(state, "DATA_DIR", Path(folder)))
        self.enterContext(patch.object(state, "channel_settings", None))
        self.enterContext(patch.object(state, "scanner", None))
        tv = {"channel_type": "Television", "is_recordable": True, "is_visible": True, "multiplex": "m", "service_id": 1}
        self.channels = {
            "1": SimpleNamespace(id="1", number=6, name="7", epg_id=70, high_definition=False, regions=[1], **tv),
            "2": SimpleNamespace(id="2", number=60, name="7", epg_id=70, high_definition=False, regions=[1], **tv),
            "3": SimpleNamespace(id="3", number=20, name="ABC HD", epg_id=20, high_definition=True, regions=[1], **tv),
        }
        self.box_stub = SimpleNamespace(dvb_channels=self.channels)
        self.enterContext(patch.object(replies, "first_box", return_value=self.box_stub))
        self.client.epg_regions = {"1": EpgRegion(["SA", "Adelaide"], "1"), "2": EpgRegion(["NSW", "Sydney"], "2")}
        self.client.epg_channels = {"70": object(), "20": object()}

    def test_the_best_channels_are_one_per_channel(self):
        body = self.get("/channels").get_json()
        self.assertEqual((body["source"], body["region"], body["scanning"]), ("listing", "Adelaide SA", False))
        self.assertEqual([c["channel_id"] for c in body["channels"]], ["1", "3"])
        self.assertEqual([a["channel_id"] for a in body["channels"][0]["alternatives"]], ["2"])

    def test_the_region_can_be_chosen_from_fetchs_regions(self):
        self.assertEqual(self.act("set_channel_region", region="Atlantis").status_code, 400)
        self.assertEqual(self.act("set_channel_region", region="Sydney NSW").status_code, 200)
        body = self.get("/channels").get_json()
        self.assertEqual((body["region"], body["region_set"]), ("Sydney NSW", True))
        self.act("set_channel_region", region="")
        self.assertFalse(self.get("/channels").get_json()["region_set"])

    def test_favourite_channels(self):
        self.assertEqual(self.get("/channels").get_json()["favourites"], [])
        for epg_id in ("10", "20", "10"):
            reply = self.act("set_favourite", epg_id=epg_id, favourite="true")
        self.assertEqual(reply.get_json()["favourites"], ["20", "10"])
        self.act("set_favourite", epg_id="20", favourite="false")
        self.assertEqual(self.get("/channels").get_json()["favourites"], ["10"])
        self.assertEqual(channels.ChannelSettings(state.DATA_DIR / "channels.json").favourites, ["10"])
        for bad in ({}, {"epg_id": "1"}, {"epg_id": "x" * 65, "favourite": "true"}):
            self.assertEqual(self.act("set_favourite", **bad).status_code, 400, bad)
        with patch.object(channels.ChannelSettings, "_save", side_effect=OSError("full")):
            self.assertEqual(self.act("set_favourite", epg_id="1", favourite="true").status_code, 500)

    def test_only_what_has_not_been_tested_can_be_asked_for(self):
        state.channel_settings = channels.ChannelSettings(state.DATA_DIR / "channels.json")
        with patch.object(channel_scan.ChannelScan, "start", return_value=True) as start:
            self.assertEqual(self.act("start_channel_scan", untested="true").status_code, 200)
            everything = start.call_args.args[2]
            self.assertTrue(everything)
            done = sorted(everything)[0]
            state.channel_settings.set_results([channels.Result(done, "1", "One", 0, False, [], status="working")], True)
            self.act("start_channel_scan", untested="true")
            self.assertEqual(start.call_args.args[2], everything - {done})

    def test_starting_and_stopping_a_scan(self):
        self.assertEqual(self.act("start_channel_scan", seconds=1).status_code, 400)
        self.assertEqual(self.act("start_channel_scan", seconds="x").status_code, 400)
        self.assertEqual(self.act("stop_channel_scan").status_code, 409)
        with patch.object(channel_scan.ChannelScan, "start", return_value=True) as start:
            self.assertEqual(self.act("start_channel_scan", seconds=30).status_code, 200)
        start.assert_called_once_with(self.box_stub, 30, None)
        with patch.object(channel_scan.ChannelScan, "start", return_value=False):
            self.assertEqual(self.act("start_channel_scan").status_code, 409)
        with patch.object(channel_scan.ChannelScan, "stop", return_value=True):
            self.assertEqual(self.act("stop_channel_scan").status_code, 200)
        self.assertFalse(self.get("/channel_scan").get_json()["running"])

    def test_scan_results_can_be_forgotten_but_not_mid_scan(self):
        state.channel_settings = channels.ChannelSettings(state.DATA_DIR / "channels.json")
        state.channel_settings.set_results([channels.Result("1", "6", "7", 70, False, [], status="working")], True)
        self.assertEqual(self.get("/channels").get_json()["source"], "scan")
        with patch.object(channel_scan.ChannelScan, "running", new=True):
            self.assertEqual(self.act("forget_channel_scan").status_code, 409)
        self.assertEqual(self.act("forget_channel_scan").status_code, 200)
        self.assertEqual(self.get("/channels").get_json()["source"], "listing")

    def test_scans_cannot_be_started_from_another_site(self):
        response = act(self.http, "start_channel_scan", {}, {"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status_code, 403)

    def test_no_box(self):
        with patch.object(replies, "first_box", return_value=None):
            self.assertEqual(self.get("/channels").status_code, 422)
            self.assertEqual(self.act("start_channel_scan").status_code, 422)


class WholeNumberTests(unittest.TestCase):
    def test_a_setting_that_cannot_be_used_is_reported(self):
        for given, expected, reported in (("", 2, False), (" 5 ", 5, False), ("1", 1, False),
                                          ("0", 2, True), ("-1", 2, True), ("two", 2, True)):
            with self.subTest(given), patch.dict(os.environ, MAX_STREAMS=given), \
                    patch.object(config.logger, "error") as error:
                self.assertEqual(config.whole_number("MAX_STREAMS", 2, 1), expected)
                self.assertEqual(error.called, reported)

    def test_no_live_buffer_can_be_asked_for(self):
        with patch.dict(os.environ, LIVE_BUFFER_MB="0"):
            self.assertEqual(config.whole_number("LIVE_BUFFER_MB", 4096, 0), 0)


class ReleaseVersionTests(unittest.TestCase):
    def test_build_version(self):
        for tag, expected in [('v1.2.0', '1.2.0'), ('1.3.0', '1.3.0'),
                              ('v1.2.0-2-gabc1234', '1.2.0-2-gabc1234'), ('invalid', 'unknown')]:
            with patch.dict(os.environ, FETCHTVWEB_VERSION=tag):
                self.assertEqual(release_version.release_version(), expected)


    @patch.dict(os.environ, FETCHTVWEB_VERSION='')
    @patch.object(release_version, 'ARCHIVED', '$Format:not an archive$')  # these tests may run from one
    @patch.object(Path, 'exists', return_value=True)
    @patch.object(subprocess, 'check_output')
    def test_checkout_version(self, describe, exists):
        describe.return_value = 'v2.3.4\n'
        self.assertEqual(release_version.release_version(), '2.3.4')
        describe.side_effect = FileNotFoundError
        self.assertEqual(release_version.release_version(), 'unknown')


class SettingsTests(unittest.TestCase):
    """The Settings routes, switching to a fake Phoenix box"""

    def setUp(self):
        self.http = app.app.test_client()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(state, "DATA_DIR", folder))
        self.enterContext(patch.object(state, "backend", None))
        # the test client leaves answers open, which would use up the real slots
        self.enterContext(patch.object(state, "direct_slots", threading.BoundedSemaphore(50)))
        self.enterContext(patch.object(state, "scanner", None))
        self.enterContext(patch.object(state, "startup_error", "NOT_STARTED"))
        self.enterContext(patch.dict(os.environ, {"ACTIVATION_CODE": "", "PIN": ""}))
        # the fake box is on this computer
        real = tvheadend.is_home_address
        self.enterContext(patch.object(phoenix_release, "latest", return_value=None))
        self.enterContext(patch.object(tvheadend, "is_home_address", lambda ip: ip.is_loopback or real(ip)))
        self.fake = self.enterContext(FakeTvheadend())
        self.addCleanup(lambda: state.backend and state.backend.close())
        with self.http.session_transaction() as session:
            session["user"] = True

    def phoenix_form(self, **changes):
        return {"type": "phoenix", "address": "127.0.0.1", "port": self.fake.port, "username": "viewer",
                "password": "example-password", **changes}

    def test_they_need_the_app_login(self):
        visitor = app.app.test_client()
        self.assertEqual(visitor.get("/settings").status_code, 401)
        for path in ("/settings", "/settings/test", "/settings/find", "/settings/pair/start", "/settings/pair"):
            self.assertEqual(visitor.post(path, json=self.phoenix_form()).status_code, 401)
        self.assertEqual(visitor.get("/settings.html").status_code, 302)

    def test_other_sites_cannot_change_them(self):
        response = self.http.post("/settings", json=self.phoenix_form(), headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(response.status_code, 403)
        for path in ("/settings", "/settings/test", "/settings/find", "/settings/pair/start", "/settings/pair"):
            self.assertEqual(self.http.post(path, data="type=phoenix").status_code, 400)
        self.assertNotIn("Access-Control-Allow-Origin", self.http.get("/settings").headers)

    def test_a_test_changes_nothing(self):
        result = self.http.post("/settings/test", json=self.phoenix_form()).json
        self.assertTrue(result["ok"])
        self.assertIsNone(state.backend)
        self.assertFalse((state.DATA_DIR / "connection.json").exists())
        self.assertEqual(self.http.post("/settings/test", json=self.phoenix_form(address="")).status_code, 400)

    def test_saving_switches_to_the_box_and_keeps_the_password_to_itself(self):
        self.assertEqual(self.http.get("/boxes").status_code, 503)
        response = self.http.post("/settings", json=self.phoenix_form())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.http.get("/health").status_code, 200)
        self.assertEqual(list(self.http.get("/boxes").json), ["phoenix"])
        for path in ("/dvb_channels", "/recordings", "/epg", "/channels", "/active_recordings", "/messages"):
            self.assertEqual(self.http.get(path).status_code, 200, path)
        shown = self.http.get("/settings")
        self.assertTrue(shown.json["has_password"])
        for text in (shown.text, response.text):
            self.assertNotIn("example-password", text)
        # again, leaving the password blank
        self.assertEqual(self.http.post("/settings", json=self.phoenix_form(password="")).status_code, 200)

    def test_settings_that_do_not_work_are_not_kept(self):
        response = self.http.post("/settings", json=self.phoenix_form(password="nope"))
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json["test"]["error"], "WRONG_LOGIN")
        self.assertFalse((state.DATA_DIR / "connection.json").exists())
        for body in ({"type": "other"}, self.phoenix_form(username="")):
            self.assertEqual(self.http.post("/settings", json=body).status_code, 400)

    def pair(self, code=FakePhoenixPage.CODE):
        return self.http.post("/settings/pair", json={"code": code})

    def test_pairing_shows_the_version_installed(self):
        page = self.enterContext(FakePhoenixPage())
        self.enterContext(patch.object(phoenix_page, "PORT", page.port))
        self.assertEqual(self.http.post("/settings/pair/start", json={}).status_code, 409, "no box saved yet")
        self.assertEqual(self.pair().status_code, 409)
        self.http.post("/settings", json=self.phoenix_form())
        page.awake = False
        response = self.http.post("/settings/pair/start", json={})
        self.assertEqual((response.status_code, response.json["error"]), (502, "The box is in standby."))
        page.awake = True
        self.assertEqual(self.http.post("/settings/pair/start", json={}).status_code, 200)
        self.assertEqual(self.pair("12").status_code, 400)
        self.assertEqual(self.pair("000000").status_code, 502)
        with state.switch_lock:
            self.assertEqual(self.pair().status_code, 409)
        response = self.pair()
        self.assertEqual((response.status_code, response.json["version"]), (200, "2026.01.31 build 7"))
        self.assertEqual(self.http.get("/boxes").json["phoenix"]["phoenix_version"], "2026.01.31 build 7")
        shown = self.http.get("/settings")
        self.assertTrue(shown.json["paired"])
        self.assertNotIn(page.TOKEN, shown.text + response.text)
        # saving again keeps it
        self.http.post("/settings", json=self.phoenix_form(password=""))
        self.assertEqual(state.backend.web_token, page.TOKEN)

    def test_the_remote_of_a_paired_box(self):
        library(self.fake)
        page = self.enterContext(FakePhoenixPage())
        self.enterContext(patch.object(phoenix_page, "PORT", page.port))
        self.enterContext(patch.object(power, "STANDBY_RECHECK_SEC", ()))
        self.http.post("/settings", json=self.phoenix_form())
        ask = {"terminal_id": "phoenix"}
        self.assertEqual(act(self.http, "set_standby", {**ask, "standby": "true"}).status_code, 501)
        self.http.post("/settings/pair/start", json={})
        self.pair()
        self.assertTrue(self.http.get("/boxes").json["phoenix"]["capabilities"]["remote"])
        self.assertEqual(act(self.http, "change_channel", {
            **ask, "channel_id": phoenix.number(NEWS)}).status_code, 200)
        self.assertEqual(act(self.http, "send_remote_key", {
            **ask, "remote_key": "PlayPause"}).status_code, 200)
        for standby, result in (("false", "unchanged"), ("true", "key sent"), ("true", "unchanged")):
            answer = act(self.http, "set_standby", {**ask, "standby": standby})
            self.assertEqual(answer.json["result"], result)
        self.assertEqual([sent for _, sent in page.done], [{"channel": NEWS}, {"key": "PAUSE"}, {"key": "POWER"}])

    def test_pairing_while_the_fetch_box_is_in_use(self):
        page = self.enterContext(FakePhoenixPage())
        self.enterContext(patch.object(phoenix_page, "PORT", page.port))
        path = state.DATA_DIR / "connection.json"
        saved_connection.save(path, {"type": "fetch", "other": self.phoenix_form()})
        self.http.post("/settings/pair/start", json={})
        self.assertEqual(self.pair().json, {"result": "paired", "version": ""})
        saved = saved_connection.load(path)
        self.assertEqual((saved["type"], saved["other"]["web_token"]), ("fetch", page.TOKEN))

    def test_not_while_a_channel_scan_runs(self):
        with patch.object(state, "scanner", Mock(running=True)):
            self.assertEqual(self.http.post("/settings", json=self.phoenix_form()).status_code, 409)

    def test_one_change_at_a_time(self):
        with state.switch_lock:
            self.assertEqual(self.http.post("/settings", json=self.phoenix_form()).status_code, 409)

    def fetch_client(self, accepts):
        client = Mock(is_connected=False, login_error="ERR_SUSPENDED", messages=[])

        def login(code, pin):
            client.is_connected = accepts
            return accepts
        client.login.side_effect = login
        return client

    def test_back_to_fetch(self):
        self.http.post("/settings", json=self.phoenix_form())
        client = self.fetch_client(True)
        with patch.object(connections, "create_client", return_value=client):
            response = self.http.post("/settings", json={"type": "fetch", "activation_code": "code", "pin": "1234"})
        self.assertEqual(response.status_code, 200)
        client.login.assert_called_once_with("code", "1234")
        self.assertNotIn("1234", response.text)
        self.assertEqual(saved_connection.load(state.DATA_DIR / "connection.json")["type"], "fetch")

    def test_a_failed_fetch_login_puts_the_old_box_back(self):
        self.http.post("/settings", json=self.phoenix_form())
        with patch.object(connections, "create_client", return_value=self.fetch_client(False)):
            response = self.http.post("/settings", json={"type": "fetch", "activation_code": "code", "pin": "1"})
        self.assertEqual((response.status_code, response.json["error"]), (422, "Fetch did not accept the login. Check the activation code and PIN (ERR_SUSPENDED)"))
        self.assertIsInstance(state.backend, phoenix.PhoenixClient)
        self.assertTrue(state.backend.is_connected)

    def test_the_page_is_told_that_the_box_is_being_changed(self):
        self.http.post("/settings", json=self.phoenix_form())
        connect, seen = connections.start_client, []

        def slowly(client, settings=None):
            # what other requests get meanwhile: with the box as it was, and before the new one has logged in
            for step in (lambda: setattr(app, "backend", Mock(is_connected=True)), lambda: setattr(app, "backend", Mock(is_connected=False))):
                step()
                boxes, health = self.http.get("/boxes"), self.http.get("/health")
                seen.append((boxes.status_code, boxes.json["error"], health.status_code, health.json["error"]))
                self.assertEqual(self.http.get("/settings").status_code, 200)
            connect(client, settings)
        with patch.object(connections, "start_client", slowly):
            self.assertEqual(self.http.post("/settings", json=self.phoenix_form()).status_code, 200)
        self.assertEqual(seen, [(503, replies.SWITCHING, 503, "SWITCHING")] * 2)
        self.assertEqual(self.http.get("/boxes").status_code, 200)
        with patch.object(connections, "start_client", side_effect=ZeroDivisionError), \
                patch.dict(app.app.config, PROPAGATE_EXCEPTIONS=False):
            self.assertEqual(self.http.post("/settings", json=self.phoenix_form()).status_code, 500)
        self.assertNotEqual(self.http.get("/health").json["error"], "SWITCHING", "a failure does not leave it so")

    def test_a_request_caught_by_the_change_is_asked_to_try_again(self):
        self.http.post("/settings", json=self.phoenix_form())
        current = state.backend

        def changed_under_it():
            state.backend = None
            return state.backend.get_boxes()
        with patch.object(current, "get_boxes", changed_under_it):
            answer = self.http.get("/recordings")
        self.assertEqual((answer.status_code, answer.json["error"]), (503, replies.SWITCHING))
        state.backend = current
        with patch.object(current, "get_boxes", side_effect=ZeroDivisionError), \
                patch.dict(app.app.config, PROPAGATE_EXCEPTIONS=False):
            self.assertEqual(self.http.get("/recordings").status_code, 500, "any other mistake is still one")

    def test_live_probe_reuses_input_and_falls_back_for_incomplete_video(self):
        chunks = [b'a' * 524288, b'b' * 1572864, b'c']
        ready = {'height': 1080, 'audio': 1, 'codec': 'h264'}
        for samples in ([ready], [None, ready], [dict(ready, height=0), ready], [dict(ready, audio=None), ready]):
            with patch.object(playing, '_open_live') as opened, patch.object(box_reader, 'raw_chunks', return_value=iter(chunks)), \
                    patch.object(ffmpeg, 'probe_streams', side_effect=samples) as probe:
                response, chosen, source = playing._live_source('channel')
                self.assertEqual(chosen, ready)
                self.assertEqual(probe.call_count, len(samples))
                self.assertEqual(b''.join(source), b''.join(chunks))
                opened.assert_called_once()
                response.close.assert_called_once()

    def test_watching_a_phoenix_box(self):
        library(self.fake)
        data = clocked_stream(4)
        self.fake.files["dvrfile/" + FILM] = data
        self.fake.files["stream/channel/" + NEWS] = data
        self.fake.files["imagecache/1"] = b"\x89PNG..."
        self.assertEqual(self.http.post("/settings", json=self.phoenix_form()).status_code, 200)
        news, film = phoenix.number(NEWS), phoenix.number(FILM)
        with self.http.get("/logo", query_string={"channel_id": news}) as logo:
            self.assertEqual((logo.status_code, logo.mimetype), (200, "image/png"))
            self.assertIn("sandbox", logo.headers["Content-Security-Policy"])
        self.assertEqual(self.http.get("/logo?channel_id=1").status_code, 404)
        self.fake.files["imagecache/7"] = b"\xff\xd8\xff..."
        with self.http.get("/guide_picture?id=7") as picture:
            self.assertEqual((picture.status_code, picture.mimetype), (200, "image/jpeg"))
            self.assertIn("sandbox", picture.headers["Content-Security-Policy"])
        for query in ("?id=8", "?id=x", "?id=-1", ""):
            self.assertEqual(self.http.get("/guide_picture" + query).status_code, 404, query)

        recording = {"terminal_id": "phoenix", "recording_id": film}
        info = self.http.get("/stream_info", query_string=recording).json
        self.assertIn("/ts?", info["box_url"])
        self.assertNotIn("example-password", str(info))
        visitor = app.app.test_client()
        with visitor.get("/" + info["box_url"].split("/", 3)[3]) as whole:
            self.assertEqual(whole.data, data)

        link = self.http.get("/live_info", query_string={"channel_id": news}).json["url"]
        self.assertEqual(visitor.get("/live?channel_id=" + str(news)).status_code, 401)
        chosen = {"codec": "h264", "video": 0, "audio": 1, "progressive": True, "height": 576}
        with patch.object(ffmpeg, "probe_streams", return_value=chosen) as probe, \
                patch.object(ffmpeg, "ffmpeg_command", return_value=["cat"]), patch("shutil.which", return_value="cat"):
            with visitor.get("/" + link) as played:
                self.assertEqual(played.data, data)
            self.assertEqual(probe.call_args.args[1], data)
            with patch.object(config, "LIVE_BUFFER_BYTES", 0), patch.object(playing, "LiveBuffer") as buffer, \
                    visitor.get("/" + link) as played:
                self.assertEqual(played.data, data, "with nothing held on disk")
                buffer.assert_not_called()
            self.assertEqual(self.http.get("/live?channel_id=1").status_code, 422)
            probe.return_value = None
            self.assertEqual(self.http.get("/live", query_string={"channel_id": news}).status_code, 502)
        self.assertEqual(self.http.get("/live_info?channel_id=x").status_code, 422)

        # in the computer's own player: as broadcast, through a link that needs no login
        opened = self.http.get("/live.m3u", query_string={"channel_id": news})
        self.assertEqual((opened.status_code, opened.mimetype), (200, config.PLAYLIST_TYPE))
        _, name, address = opened.text.splitlines()
        self.assertEqual(name, "#EXTINF:-1," + state.backend.channel_name(news))
        self.assertNotIn("example-password", opened.text)
        path = "/" + address.split("/", 3)[3]
        with visitor.get(path) as played:
            self.assertEqual((played.data, played.mimetype), (data, config.TS_TYPE))
        self.assertEqual(visitor.get("/live_ts", query_string={"channel_id": news}).status_code, 401)
        self.assertEqual(visitor.get(path, headers={"Sec-Fetch-Site": "cross-site"}).status_code, 403)
        self.assertEqual(self.http.get("/live.m3u?channel_id=1").status_code, 422)
        self.assertEqual(self.http.get("/live_ts?channel_id=1").status_code, 422)
        with patch.object(box_reader, "open_at", side_effect=box_reader.BoxReadError("busy")):
            self.assertEqual(visitor.get(path).status_code, 502)
        box = state.backend.get_box('phoenix')
        with patch.object(box, 'tuners', {'total': 3, 'in_use': 3}), patch.object(box, 'sources', {str(news): 'Aerial'}), \
                patch.object(box_reader, 'open_at', side_effect=requests.ConnectionError()), patch.object(playing.time, 'sleep') as sleep:
            busy = visitor.get(path)
            self.assertEqual(busy.status_code, 503)
            self.assertEqual(busy.headers['Retry-After'], '5')
            sleep.assert_called_once_with(1)
            box.sources[str(news)] = 'IPTV'
            failed = visitor.get(path)
            self.assertEqual(failed.status_code, 502)
            self.assertIn('IPTV', failed.json['error'])
        with patch.object(state, "direct_slots", threading.BoundedSemaphore(1)) as slots, \
                patch.object(config, "STREAM_WAIT_SEC", 0.01):
            slots.acquire()
            self.assertEqual(visitor.get(path).status_code, 429)

        for name, more in (("cancel_recording", {"program_id": 11}), ("delete_recording", {"recording_id": film})):
            response = act(self.http, name, {"terminal_id": "phoenix", **more})
            self.assertEqual(response.status_code, 200, name)
        self.assertEqual([path for path, _ in self.fake.posts], ["api/dvr/entry/stop", "api/dvr/entry/remove"])
        refused = act(self.http, "delete_recording", {"terminal_id": "phoenix", "recording_id": 1})
        self.assertEqual((refused.status_code, refused.json["error"]), (502, phoenix.NOT_ON_BOX))
        key = act(self.http, "send_remote_key", {"terminal_id": "phoenix", "remote_key": "Power"})
        self.assertEqual((key.status_code, key.json["error"]), (501, phoenix.NOT_AVAILABLE), "not the last failure")
        old = state.DATA_DIR / "pictures.json"
        old.write_text(f'{{"{news}": {{"width": 1920, "height": 1080, "interlaced": true}}}}', encoding="utf-8")
        best = self.http.get("/channels").json
        self.assertIn(("working", 1080), [(c["status"], c["height"]) for c in best["channels"]])
        self.assertFalse(old.exists())
        with patch.object(picture_scan.LiveScan, "start", return_value=True) as scan:
            self.assertEqual(act(self.http, "start_channel_scan", {"untested": True}).status_code, 200)
        self.assertIsNone(scan.call_args.args[2], "none left, so all of them again")
        self.assertEqual(act(self.http, "forget_channel_scan").status_code, 200)

    def test_ffprobe_is_given_the_start_of_a_file_that_needs_a_login(self):
        url = box_reader.LoginUrl("http://192.0.2.10/dvrfile/1", None)
        answer = SimpleNamespace(stdout=json.dumps({"streams": [
            {"codec_type": "video", "codec_name": "h264", "index": 0}]}).encode(), stderr=b"")
        with patch.object(box_reader, "read_block", return_value=b"start") as read, \
                patch("subprocess.run", return_value=answer) as run:
            self.assertEqual(ffmpeg.probe_streams(url)["codec"], "h264")
        read.assert_called_once()
        self.assertEqual(run.call_args.kwargs["input"], b"start")
        self.assertNotIn(str(url), run.call_args.args[0])

    def test_a_box_address_given_is_where_recordings_are_read(self):
        recording = SimpleNamespace(dlna_url="http://192.0.2.1:49152/web/7")
        client = MagicMock()
        client.get_boxes.return_value = {"a": 1}
        with patch.object(state, "backend", FetchBackend(client, ("192.0.2.20", 49152))):
            self.assertEqual(playing._file_url(recording), "http://192.0.2.20:49152/web/7.mpg")
            client.get_boxes.return_value = {"a": 1, "b": 2}
            self.assertEqual(playing._file_url(recording), "http://192.0.2.1:49152/web/7.mpg")

    def test_how_long_a_fetch_box_has_been_silent(self):
        def silent_for(terminal_id):
            return state.backend.silent_for(terminal_id)
        now = int(time.time())
        client = MagicMock(messages=[SimpleNamespace(terminal_id="a", time=now - 300),
                                     SimpleNamespace(terminal_id="a", time=now - 100),
                                     SimpleNamespace(terminal_id="b", time=now)])
        with patch.object(state, "backend", FetchBackend(client)):
            self.assertAlmostEqual(silent_for("a"), 100, delta=2)
            self.assertIsNone(silent_for("c"))
        with patch.object(state, "backend", phoenix.PhoenixClient("192.0.2.10", 9981, "u", "p")):
            self.assertIsNone(silent_for("a"))

    def test_a_fetch_connection_is_tried_without_disturbing_the_one_in_use(self):
        def test(**given):
            return self.http.post("/settings/test", json={"type": "fetch", **given}).json
        box = SimpleNamespace(dvb_channels={1: 1, 2: 2}, ip_address="192.168.1.10")
        client = MagicMock(is_connected=True, login_error=None)
        client.get_boxes.return_value = {"a": box}
        found = {"name": "STB"}
        with patch.object(state, "backend", FetchBackend(client)), patch.object(discovery, "probe_fetch", return_value=found), \
                patch.dict(os.environ, {"ACTIVATION_CODE": "code", "PIN": "1"}):
            answer = test()
            self.assertEqual((answer["ok"], answer["channels"], answer["name"]), (True, 2, "STB"))
            self.assertEqual(answer["steps"], {"login": True, "channels": True, "reached": True})
            answer = test(pin="2")
            self.assertEqual((answer["ok"], answer["steps"]), (False, {"reached": True}))  # the box, by its address
            self.assertIn("Save to try", answer["message"])
            client.login.assert_not_called()
            client.close.assert_not_called()

    def test_a_fetch_login_can_be_tried_while_it_is_not_in_use(self):
        client = MagicMock(login_error="HTTP_401")
        client.login.return_value = False
        with patch.object(state, "backend", None), patch.object(connections, "create_client", return_value=client), \
                patch.object(discovery, "probe_fetch", return_value=None):
            answer = self.http.post("/settings/test", json={"type": "fetch", "activation_code": "c", "pin": "1",
                                                            "address": "192.168.1.10"}).json
        self.assertEqual((answer["ok"], answer["steps"]), (False, {"login": False, "reached": False}))
        self.assertIn("HTTP_401", answer["message"])
        client.close.assert_called_once_with()
        client = MagicMock()
        client.get_boxes.return_value = {}
        with patch.object(state, "backend", None), patch.object(connections, "create_client", return_value=client), \
                patch.object(fetch_system, "TEST_SEC", 0.1), patch.object(discovery, "probe_fetch", return_value=None):
            answer = self.http.post("/settings/test", json={"type": "fetch", "activation_code": "c", "pin": "1"}).json
        self.assertEqual((answer["ok"], answer["steps"]["channels"]), (True, False))

    def test_find(self):
        def find(body, address="192.168.1.20"):
            return self.http.post("/settings/find", json=body, environ_base={"REMOTE_ADDR": address})
        saved_connection.save(state.DATA_DIR / "last-box.json", {"address": "192.0.2.10"})
        server = {"address": "192.0.2.10", "port": 9981, "name": "Tvheadend", "version": "4.3"}
        with patch.object(discovery, "find", return_value=[server]) as search:
            self.assertEqual(find({}).json, {"found": [server], "network": "192.168.1.0/24"})
            self.assertEqual(search.call_args.args[0][:2], ["192.0.2.10", "192.168.1.1"])
            self.assertEqual(len(search.call_args.args[0]), 255)
            find({"network": "10.0.0.0/30"})
            self.assertEqual(search.call_args.args[0], ["10.0.0.1", "10.0.0.2"])
            # a visitor from elsewhere: only the Fetch box's address is tried
            self.assertEqual(find({}, "8.8.8.8").json["network"], "")
            self.assertEqual(search.call_args.args[0], ["192.0.2.10"])
            self.assertEqual(find({"network": "8.8.8.0/24"}).status_code, 400)
            find({"type": "fetch", "network": "10.0.0.0/30"})
            self.assertEqual((search.call_args.args[1], search.call_args.kwargs["ask"]),
                             (discovery.FETCH_PORT, discovery.probe_fetch))
            with state.find_lock:
                self.assertEqual(find({}).status_code, 409)
        with patch.object(discovery, "find", side_effect=[[], [server], [], []]):
            self.assertEqual(find({"type": "fetch"}).json,
                             {"found": [], "others": [server], "network": "192.168.1.0/24"})  # it was moved to Phoenix
            self.assertEqual(find({}).json, {"found": [], "network": "192.168.1.0/24"})
        (state.DATA_DIR / "last-box.json").unlink()
        self.assertEqual(find({}, "8.8.8.8").json, {"found": [], "network": ""})


if __name__ == "__main__":
    unittest.main()
