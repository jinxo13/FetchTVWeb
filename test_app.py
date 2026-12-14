import os
import unittest
from unittest.mock import Mock, patch

import app


class AppTests(unittest.TestCase):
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

    def test_authenticated(self):
        self.client.is_connected = True
        self.client.login.return_value = True
        self.client.get_boxes.return_value = {}
        app.start_client(self.client)
        self.assertEqual(self.http.get("/health").status_code, 200)
        self.assertEqual(self.http.get("/boxes").json, {})
        self.assertEqual(self.http.get("/dvb_channels").json, {})
        self.assertEqual(self.http.get("/download").status_code, 400)
