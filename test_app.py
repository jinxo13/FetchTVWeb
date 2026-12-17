import functools
import http.server
import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, Mock, patch

import requests
from urllib3.exceptions import IncompleteRead, ProtocolError, ReadTimeoutError

import app
from pyfetchtv.api.const.message_types import MessageType, MessageTypeIn
from pyfetchtv.api.const.remote_keys import RemoteKey
from pyfetchtv.api.fetchtv_box import FetchTvBox
from pyfetchtv.api.fetchtv_interface import SubscriberMessage
from pyfetchtv.api.json_objects.epg import Program
from pyfetchtv.api.json_objects.epg_channel import EpgChannel
from pyfetchtv.api.json_objects.epg_region import EpgRegion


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


def program_row(program_id="p1", title="News"):
    return [program_id, title, 1000, 2000, 1, "PG", "", 0, "News", "SL", "Ep", "1", "2", "SID", "EP1"]


class AppTestCase(unittest.TestCase):
    """Runs the app against a real FetchTvBox (from pyfetchtv) with a mocked client"""

    def setUp(self):
        self.http = app.app.test_client()
        self.client = Mock(is_connected=True, login_error=None)
        self.handler = MagicMock(fetchtv=self.client)
        self.box = FetchTvBox(self.handler, box_json())
        self.client.get_boxes.return_value = {TID: self.box}
        self.client.get_box.side_effect = lambda tid: self.box if tid == TID else None
        self.enterContext(patch.object(app, "fetchtv", self.client))
        self.enterContext(patch.object(app, "startup_error", "DISCONNECTED"))

    def get(self, path, **params):
        return self.http.get(path, query_string=params)


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.http = app.app.test_client()
        self.client = Mock(is_connected=False, login_error="ERR_SUSPENDED")
        self.client.login.return_value = False
        self.enterContext(patch.dict(os.environ, {"ACTIVATION_CODE": "example", "PIN": "test"}))
        self.enterContext(patch.object(app, "fetchtv", None))
        self.enterContext(patch.object(app, "startup_error", "NOT_STARTED"))

    def test_rejection(self):
        app.start_client(self.client)
        for path in ("/health", "/health", "/boxes", "/delete_recording"):
            response = self.http.get(path)
            self.assertEqual(response.status_code, 503)
            self.assertEqual(response.json["error"], "ERR_SUSPENDED")
        self.client.login.assert_called_once()
        with self.http.get("/index.html") as page:
            self.assertEqual(page.status_code, 200)

    def test_missing_credentials(self):
        del os.environ["PIN"]
        app.start_client(self.client)
        self.client.login.assert_not_called()
        self.assertEqual(self.http.get("/health").json["error"], "MISSING_CONFIGURATION")

    def test_login_failure_without_a_reason(self):
        self.client.login_error = None
        app.start_client(self.client)
        self.assertEqual(self.http.get("/health").json["error"], "LOGIN_FAILED")

    def test_authenticated(self):
        self.client.is_connected = True
        self.client.login.return_value = True
        self.client.get_boxes.return_value = {}
        app.start_client(self.client)
        self.assertEqual(self.http.get("/health").status_code, 200)
        self.assertEqual(self.http.get("/boxes").json, {})
        self.assertEqual(self.http.get("/dvb_channels").json, {})
        self.assertEqual(self.http.get("/download").status_code, 400)

    def test_shutdown_signal_handler_exits(self):
        with self.assertRaises(SystemExit):
            app.shutdown(15, None)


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


class CrossSiteTests(AppTestCase):
    def test_cross_site_requests_cannot_trigger_actions(self):
        headers = {"Sec-Fetch-Site": "cross-site"}
        for path in ("/delete_recording", "/send_remote_key", "/record_program", "/download", "/change_channel",
                     "/cancel_recording", "/cancel_series", "/record_series", "/stream"):
            with self.subTest(path=path):
                response = self.http.get(path, headers=headers, query_string={"terminal_id": TID, "recording_id": "1"})
                self.assertEqual(response.status_code, 403)
        self.handler.send_delete_recordings.assert_not_called()

    def test_same_origin_and_non_browser_clients_are_allowed(self):
        for headers in ({"Sec-Fetch-Site": "same-origin"}, {}):
            response = self.http.get("/delete_recording", headers=headers,
                                     query_string={"terminal_id": TID, "recording_id": "1"})
            self.assertEqual(response.status_code, 200)

    def test_cross_site_reads_are_not_blocked(self):
        self.assertEqual(self.http.get("/boxes", headers={"Sec-Fetch-Site": "cross-site"}).status_code, 200)


class ReadEndpointTests(AppTestCase):
    def test_health(self):
        self.assertEqual(self.get("/health").json, {"status": "authenticated"})

    def test_boxes(self):
        result = self.get("/boxes").json
        self.assertEqual(result[TID]["label"], "Lounge")

    def test_dvb_channels(self):
        self.assertEqual(self.get("/dvb_channels").json["10"]["name"], "ABC")

    def test_messages_since_a_time(self):
        self.client.messages = [
            SubscriberMessage(10, {}, MessageType.BOX, MessageTypeIn.BOX_FOUND, TID),
            SubscriberMessage(20, {"a": 1}, MessageType.STATE, MessageTypeIn.PLAYING, TID)]
        self.assertEqual(len(self.get("/messages").json), 2)
        result = self.get("/messages", time="10").json
        self.assertEqual([m["time"] for m in result], [20])
        self.assertEqual(result[0]["command"], "PLAYING")

    def test_messages_rejects_a_bad_time(self):
        response = self.get("/messages", time="abc")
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

    def test_epg_rejects_a_bad_date(self):
        self.assertEqual(self.get("/epg", for_date="yesterday").status_code, 400)

    def test_epg_regions(self):
        self.client.epg_regions = {"1": EpgRegion(["SA", "Adelaide"], "1")}
        self.assertEqual(self.get("/epg_regions").json[0]["state"], "SA")


class ActionEndpointTests(AppTestCase):
    def test_mandatory_parameters(self):
        for path in ("/send_remote_key", "/change_channel", "/cancel_recording", "/cancel_series",
                     "/record_series", "/record_program", "/delete_recording", "/download", "/stream"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).status_code, 400)

    def test_unknown_box(self):
        cases = {"/send_remote_key": {"remote_key": "Stop"}, "/change_channel": {"channel_id": "1"},
                 "/cancel_recording": {"program_id": "1"}, "/cancel_series": {"series_link": "S"},
                 "/delete_recording": {"recording_id": "1"}, "/download": {"recording_id": "1"},
                 "/stream": {"recording_id": "1"}}
        for path, params in cases.items():
            with self.subTest(path=path):
                response = self.get(path, terminal_id="other", **params)
                self.assertEqual(response.status_code, 422)

    def test_send_remote_key(self):
        response = self.get("/send_remote_key", terminal_id=TID, remote_key="Stop")
        self.assertEqual(response.json, {"result": "key sent"})
        self.handler.send_remote_key.assert_called_with(TID, RemoteKey.Stop)
        self.assertEqual(self.get("/send_remote_key", terminal_id=TID, remote_key="Nope").status_code, 422)

    def test_remote_key_record_records_the_current_program(self):
        self.client.get_program.return_value = Program(program_row("p9"), {})
        self.assertEqual(self.get("/send_remote_key", terminal_id=TID, remote_key="Record").status_code, 200)
        params = self.handler.record_program.call_args.args[1]
        self.assertEqual((params.channel_id, params.program_id, params.epg_program_id), ("10", "p9", "EP1"))

    def test_remote_key_record_without_a_current_program(self):
        self.client.get_program.return_value = None
        response = self.get("/send_remote_key", terminal_id=TID, remote_key="Record")
        self.assertEqual(response.status_code, 422)
        self.handler.record_program.assert_not_called()

    def test_change_channel(self):
        self.assertEqual(self.get("/change_channel", terminal_id=TID, channel_id="10").status_code, 200)
        self.handler.play_channel.assert_called_with(TID, "10")

    def test_cancel_recording_and_series(self):
        self.assertEqual(self.get("/cancel_recording", terminal_id=TID, program_id="p1").status_code, 200)
        self.handler.cancel_recording.assert_called_with(TID, "p1")
        self.assertEqual(self.get("/cancel_series", terminal_id=TID, series_link="S1").status_code, 200)
        self.handler.cancel_series.assert_called_with(TID, "", "S1")

    def test_record_program(self):
        response = self.get("/record_program", program_id="p1", epg_program_id="EP1", epg_channel_id="500")
        self.assertEqual(response.json, {"result": "program recording"})
        params = self.handler.record_program.call_args.args[1]
        self.assertEqual((params.channel_id, params.program_id), ("10", "p1"))

    def test_record_program_for_an_unknown_channel_or_no_box(self):
        response = self.get("/record_program", program_id="p1", epg_program_id="EP1", epg_channel_id="999")
        self.assertEqual(response.status_code, 422)
        self.client.get_boxes.return_value = {}
        response = self.get("/record_program", program_id="p1", epg_program_id="EP1", epg_channel_id="500")
        self.assertEqual(response.status_code, 422)
        self.handler.record_program.assert_not_called()

    def test_record_series(self):
        params = dict(program_id="p1", epg_program_id="EP1", epg_channel_id="500", series_link="SL")
        self.assertEqual(self.get("/record_series", **params).json, {"result": "series linked"})
        sent = self.handler.record_series.call_args.args[1]
        self.assertEqual((sent.series_link, sent.channel_id), ("SL", "10"))

    def test_record_series_for_an_unknown_channel_or_no_box(self):
        params = dict(program_id="p1", epg_program_id="EP1", series_link="SL")
        self.assertEqual(self.get("/record_series", epg_channel_id="999", **params).status_code, 422)
        self.client.get_boxes.return_value = {}
        self.assertEqual(self.get("/record_series", epg_channel_id="500", **params).status_code, 422)
        self.handler.record_series.assert_not_called()

    def test_delete_recording(self):
        response = self.get("/delete_recording", terminal_id=TID, recording_id="1")
        self.assertEqual(response.json, {"result": "recording deleted"})
        self.handler.send_delete_recordings.assert_called_with(TID, [1])
        self.assertEqual(self.get("/delete_recording", terminal_id=TID, recording_id="x").status_code, 400)


def stream_response(chunks, length, content_type="video/mpeg", ok=True):
    """A stand-in for requests' streamed response: body chunks come from raw.read1()"""
    response = Mock(ok=ok, headers={"content-length": str(length), "content-type": content_type})
    items = list(chunks)

    def read1(amount=None):
        if not items:
            return b""
        item = items.pop(0)
        if isinstance(item, Exception):
            raise item
        return item
    response.raw.read1.side_effect = read1
    return response


class DownloadTests(AppTestCase):
    def download(self, response, recording_id="1"):
        with patch.object(app.requests, "get", return_value=response) as get:
            result = self.get("/download", terminal_id=TID, recording_id=recording_id)
            body = result.get_data()
        return result, body, get

    def test_complete_download(self):
        response = stream_response([b"abc", b"defg"], 7)
        result, body, get = self.download(response)
        self.assertEqual(body, b"abcdefg")
        self.assertEqual(result.content_type, "video/mpeg")
        self.assertEqual(get.call_args.args[0], DLNA + "7")
        self.assertTrue(get.call_args.kwargs["stream"])
        response.close.assert_called()

    def test_filename_has_series_episode_and_extension(self):
        result, _, _ = self.download(stream_response([b"x"], 1))
        self.assertEqual(result.headers["Content-Disposition"], "attachment; filename=Show_One_-_S2E3_-_Pilot.mpeg")
        result, _, _ = self.download(stream_response([b"x"], 1), "2")
        self.assertIn("Movie_(1).mpeg", result.headers["Content-Disposition"])

    def test_the_boxs_rounded_up_length_is_not_an_error(self):
        # The box advertises a length rounded up to 1024, so a complete stream is short by up to 1023
        # bytes. iter_content() raised on that and dropped the last read, truncating the file.
        data = b"x" * 1000
        short = ProtocolError("Connection broken", IncompleteRead(1000, 24))
        result, body, _ = self.download(stream_response([data[:600], data[600:], short], 1024))
        self.assertEqual(body, data)
        self.assertEqual(result.status_code, 200)

    def test_every_received_byte_is_delivered_before_the_shortfall_error(self):
        short = ProtocolError("Connection broken", IncompleteRead(5000, 100))
        _, body, _ = self.download(stream_response([b"a" * 2500, b"b" * 2500, short], 5100))
        self.assertEqual(len(body), 5000)

    def test_a_real_shortfall_is_a_failure(self):
        short = ProtocolError("Connection broken", IncompleteRead(100, 5000))
        with self.assertRaises(ProtocolError):
            self.download(stream_response([b"x" * 100, short], 5100))

    def test_a_connection_reset_is_a_failure_even_when_nearly_complete(self):
        reset = ProtocolError("Connection aborted", ConnectionResetError())
        with self.assertRaises(ProtocolError):
            self.download(stream_response([b"x" * 5000, reset], 5100))

    def test_a_read_timeout_is_a_failure(self):
        with self.assertRaises(requests.ConnectionError):
            self.download(stream_response([b"x", ReadTimeoutError(None, None, "slow")], 100))

    def test_a_stream_that_ends_early_without_an_error_is_a_failure(self):
        with self.assertRaises(requests.exceptions.ChunkedEncodingError):
            self.download(stream_response([b"x" * 10], 5000))

    def test_a_recording_in_progress_has_no_known_length(self):
        result, body, _ = self.download(stream_response([b"abc"], app.STILL_RECORDING_LENGTH))
        self.assertEqual(body, b"abc")

    def test_missing_content_length(self):
        response = stream_response([b"abc"], 0)
        del response.headers["content-length"]
        self.assertEqual(self.download(response)[1], b"abc")

    def test_download_requests_use_a_timeout(self):
        _, _, get = self.download(stream_response([b"x"], 1))
        self.assertEqual(get.call_args.kwargs["timeout"], (5, 60))

    def test_box_errors(self):
        with patch.object(app.requests, "get", side_effect=requests.ConnectionError()):
            self.assertEqual(self.get("/download", terminal_id=TID, recording_id="1").status_code, 502)
        response = stream_response([], 0, ok=False)
        result, _, _ = self.download(response)
        self.assertEqual(result.status_code, 502)
        response.close.assert_called_once()

    def test_unknown_or_invalid_recordings(self):
        self.assertEqual(self.get("/download", terminal_id=TID, recording_id="99").status_code, 422)
        self.assertEqual(self.get("/download", terminal_id=TID, recording_id="x").status_code, 400)


class FakeProcess:
    def __init__(self, data=b"", chunk=4):
        self.stdout = io.BytesIO(data)
        self.killed = False
        self.waited = False

    def kill(self):
        self.killed = True

    def wait(self):
        self.waited = True


H264 = {"codec": "h264", "video": 0, "audio": 1, "services": 1}


def stream(index, kind, codec="x"):
    return {"index": index, "codec_type": kind, "codec_name": codec}


class StreamCommandTests(unittest.TestCase):
    def test_h264_video_is_copied(self):
        command = app.ffmpeg_command("http://box/x", H264)
        self.assertEqual(command[command.index("-c:v") + 1], "copy")
        self.assertNotIn("libx264", command)

    def test_other_video_is_re_encoded_and_deinterlaced(self):
        for codec in ("mpeg2video", None):
            with self.subTest(codec=codec):
                command = app.ffmpeg_command("http://box/x", {**H264, "codec": codec})
                self.assertEqual(command[command.index("-c:v") + 1], "libx264")
                self.assertIn("yadif=0:-1:1", command)

    def test_exactly_the_chosen_streams_are_mapped(self):
        command = app.ffmpeg_command("http://box/x", {"codec": "h264", "video": 3, "audio": 5, "services": 2})
        maps = [command[i + 1] for i, arg in enumerate(command) if arg == "-map"]
        self.assertEqual(maps, ["0:3", "0:5"])

    def test_stream_index_zero_is_a_valid_audio_stream(self):
        command = app.ffmpeg_command("http://box/x", {"codec": "h264", "video": 1, "audio": 0, "services": 1})
        maps = [command[i + 1] for i, arg in enumerate(command) if arg == "-map"]
        self.assertEqual(maps, ["0:1", "0:0"])

    def test_a_service_without_audio_is_still_mapped(self):
        command = app.ffmpeg_command("http://box/x", {"codec": "h264", "video": 2, "audio": None, "services": 1})
        maps = [command[i + 1] for i, arg in enumerate(command) if arg == "-map"]
        self.assertEqual(maps, ["0:2"])

    def test_output_is_browser_playable_fragmented_mp4_on_stdout(self):
        command = app.ffmpeg_command("http://box/x", H264)
        self.assertEqual(command[command.index("-c:a") + 1], "aac")
        self.assertIn("frag_keyframe+empty_moov+default_base_moof", command)
        self.assertEqual(command[-3:], ["-f", "mp4", "pipe:1"])
        self.assertEqual(command[command.index("-i") + 1], "http://box/x")

    def test_a_recording_that_is_still_growing_is_never_seeked(self):
        command = app.ffmpeg_command("http://box/x", H264)
        self.assertEqual(command[command.index("-seekable") + 1], "0")
        self.assertLess(command.index("-seekable"), command.index("-i"), "an input option goes before -i")

    def test_probe_failures_are_logged_with_the_reason(self):
        result = Mock(stdout=b"", stderr=b"Server returned 404 Not Found\n")
        with patch.object(app.subprocess, "run", return_value=result), \
                patch.object(app.logger, "warning") as warning:
            self.assertIsNone(app.probe_streams("http://box/x"))
        self.assertIn("404", str(warning.call_args))

    def test_a_probe_that_finds_no_video_is_logged(self):
        result = Mock(stdout=b'{"streams": []}', stderr=b"nothing")
        with patch.object(app.subprocess, "run", return_value=result), patch.object(app.logger, "warning") as warning:
            self.assertIsNone(app.probe_streams("http://box/x"))
        self.assertIn("no video", str(warning.call_args))

    def test_only_http_inputs_are_allowed(self):
        command = app.ffmpeg_command("http://box/x", H264)
        self.assertEqual(command[command.index("-protocol_whitelist") + 1], "http,tcp")

    def test_a_single_service_stream_is_read_from_the_stream_list(self):
        info = {"streams": [stream(0, "video", "h264"), stream(1, "audio")]}
        self.assertEqual(app.pick_streams(info), {"codec": "h264", "video": 0, "audio": 1, "services": 1})

    def test_the_first_service_with_video_is_played_with_its_own_audio(self):
        info = {"streams": [], "programs": [
            {"streams": [stream(1, "audio")]},                                         # a radio service
            {"streams": [stream(4, "video", "mpeg2video"), stream(5, "audio"), stream(6, "audio")]},
            {"streams": [stream(7, "video", "h264"), stream(8, "audio")]},
        ]}
        self.assertEqual(app.pick_streams(info), {"codec": "mpeg2video", "video": 4, "audio": 5, "services": 2})

    def test_no_video_gives_none(self):
        self.assertIsNone(app.pick_streams({"streams": [stream(0, "audio")]}))
        self.assertIsNone(app.pick_streams({"streams": [], "programs": [{"streams": []}]}))
        self.assertIsNone(app.pick_streams({}))

    def test_probe_reads_the_streams(self):
        result = Mock(stdout=json.dumps({"streams": [stream(0, "video", "h264")]}).encode())
        with patch.object(app.subprocess, "run", return_value=result) as run:
            self.assertEqual(app.probe_streams("http://box/x"),
                             {"codec": "h264", "video": 0, "audio": None, "services": 1})
        self.assertEqual(run.call_args.kwargs["timeout"], app.PROBE_TIMEOUT_SEC)
        self.assertIn("-show_programs", run.call_args.args[0])

    def test_probe_warns_when_several_services_have_video(self):
        info = {"programs": [{"streams": [stream(0, "video")]}, {"streams": [stream(1, "video")]}]}
        with patch.object(app.subprocess, "run", return_value=Mock(stdout=json.dumps(info).encode())):
            with patch.object(app.logger, "warning") as warning:
                app.probe_streams("http://box/x")
        warning.assert_called_once()

    def test_probe_failures_give_none(self):
        for outcome in ({"side_effect": OSError()}, {"side_effect": subprocess.TimeoutExpired("x", 1)},
                        {"return_value": Mock(stdout=b"not json")}, {"return_value": Mock(stdout=b"{}")},
                        {"return_value": Mock(stdout=b"[]")}, {"return_value": Mock(stdout=b"null")},
                        {"return_value": Mock(stdout=b'{"streams": []}')}):
            with self.subTest(outcome=outcome), patch.object(app.subprocess, "run", **outcome):
                self.assertIsNone(app.probe_streams("http://box/x"))

    def test_release_once(self):
        release = Mock()
        once = app.release_once(release)
        once()
        once()
        release.assert_called_once()


class FfmpegErrorLogTests(unittest.TestCase):
    def run_it(self, video, complaint):
        def popen(command, **kwargs):
            kwargs["stderr"].write(complaint)
            return FakeProcess(video)
        release = Mock()
        with patch.object(app.subprocess, "Popen", side_effect=popen), patch.object(app.logger, "warning") as warning:
            list(app.run_ffmpeg(["ffmpeg"], release))
        release.assert_called_once()
        return warning

    def test_ffmpegs_complaint_is_logged_when_it_produced_nothing(self):
        warning = self.run_it(b"", b"Connection refused")
        self.assertIn("Connection refused", str(warning.call_args))

    def test_nothing_is_logged_when_the_video_flowed(self):
        self.run_it(b"data", b"a harmless warning").assert_not_called()


class StreamTests(AppTestCase):
    def setUp(self):
        super().setUp()
        self.slots = threading.BoundedSemaphore(1)
        self.enterContext(patch.object(app, "stream_slots", self.slots))
        self.enterContext(patch.object(app.shutil, "which", return_value="/usr/bin/ffmpeg"))
        self.enterContext(patch.object(app, "probe_streams", return_value=H264))

    def stream(self, process):
        with patch.object(app.subprocess, "Popen", return_value=process) as popen:
            result = self.get("/stream", terminal_id=TID, recording_id="1")
            body = result.get_data()
        return result, body, popen

    def test_streams_ffmpeg_output(self):
        process = FakeProcess(b"mp4-bytes" * 100)
        result, body, popen = self.stream(process)
        self.assertEqual(body, b"mp4-bytes" * 100)
        self.assertEqual(result.content_type, "video/mp4")
        self.assertEqual(result.headers["Cache-Control"], "no-store")
        self.assertEqual(popen.call_args.args[0], app.ffmpeg_command(DLNA + "7", H264))
        self.assertTrue(process.killed and process.waited)

    def test_the_stream_slot_is_released_afterwards(self):
        self.stream(FakeProcess(b"x"))
        self.assertTrue(self.slots.acquire(blocking=False))  # free again

    def test_the_slot_is_released_when_the_browser_never_reads(self):
        process = FakeProcess(b"x" * 1000)
        with patch.object(app.subprocess, "Popen", return_value=process):
            result = self.http.get("/stream", query_string={"terminal_id": TID, "recording_id": "1"},
                                   buffered=False)
            self.assertEqual(result.status_code, 200)
            result.close()  # the response is dropped without being read
        self.assertTrue(process.killed)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_ffmpeg_is_stopped_when_the_browser_goes_away(self):
        process = FakeProcess(b"x" * 1000)
        with patch.object(app.subprocess, "Popen", return_value=process), patch.object(app, "STREAM_CHUNK_SIZE", 10):
            result = self.http.get("/stream", query_string={"terminal_id": TID, "recording_id": "1"},
                                   buffered=False)
            iterator = iter(result.response)
            next(iterator)
            result.close()  # the browser disconnects part way through
        self.assertTrue(process.killed)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_too_many_streams(self):
        self.slots.acquire()
        with patch.object(app.subprocess, "Popen") as popen:
            response = self.get("/stream", terminal_id=TID, recording_id="1")
        self.assertEqual(response.status_code, 429)
        popen.assert_not_called()

    def test_a_failure_starting_releases_the_slot(self):
        with patch.object(app, "probe_streams", side_effect=RuntimeError("boom")):
            self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="1").status_code, 500)
        self.assertTrue(self.slots.acquire(blocking=False))

    def test_a_recording_that_cannot_be_read_yet_is_a_retryable_error(self):
        with patch.object(app, "probe_streams", return_value=None), patch.object(app.subprocess, "Popen") as popen:
            response = self.get("/stream", terminal_id=TID, recording_id="1")
        self.assertEqual(response.status_code, 502)
        popen.assert_not_called()
        self.assertTrue(self.slots.acquire(blocking=False), "the slot is given back")

    def test_without_ffmpeg(self):
        with patch.object(app.shutil, "which", return_value=None):
            response = self.get("/stream", terminal_id=TID, recording_id="1")
        self.assertEqual(response.status_code, 501)
        self.assertIn("ffmpeg", response.json["error"])

    def test_invalid_and_unknown_recordings(self):
        self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="x").status_code, 400)
        self.assertEqual(self.get("/stream", terminal_id=TID, recording_id="99").status_code, 422)


class FakeBoxServer:
    """Serves files from a folder over HTTP, standing in for the box's DLNA server"""

    def __init__(self, folder):
        class QuietHandler(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        handler = functools.partial(QuietHandler, directory=folder)
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}/"

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()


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

    def play(self, name):
        with FakeBoxServer(self.folder.name) as base_url:
            bj = box_json()
            bj["sysInfo"]["dlnaURL"] = base_url
            bj["recordings"] = [{"id": 1, "diskId": name, "name": "Test", "size": 5}]
            self.box = FetchTvBox(self.handler, bj)
            self.client.get_box.side_effect = lambda tid: self.box
            response = self.get("/stream", terminal_id=TID, recording_id="1")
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


class FilenameTests(unittest.TestCase):
    def test_create_valid_filename(self):
        self.assertEqual(app.create_valid_filename('  A<b>:"c"/d\\e|f?g*h\ti  '), "Abcdefgh_i")
        self.assertEqual(len(app.create_valid_filename("x" * 400)), app.MAX_FILENAME)


if __name__ == "__main__":
    unittest.main()
