"""The web server: run this. It puts the app together, connects to the box and serves it."""
import logging
import os
import signal
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask
from waitress import serve

import config
import connections
import security
import state
from backends import power
from backends.phoenix import PhoenixClient
from release_version import VERSION
from routes import auth, boxes, channels, guide, playing, recordings, settings, setup
from services import channel_logos, enhancer_artwork, guide_picker
from storage import saved_connection

app = Flask(__name__)
# Logins last until the server restarts, unless SECRET_KEY is set
app.secret_key = config.SECRET_KEY
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                  SESSION_COOKIE_SECURE=os.getenv('SECURE_COOKIES', '').lower() in ('1', 'true', 'yes'),
                  PERMANENT_SESSION_LIFETIME=timedelta(days=config.SESSION_DAYS))
# Asked before every request, in this order
app.before_request(security.reject_cross_site_actions)
app.before_request(security.require_user)
app.before_request(security.require_login)
app.register_error_handler(Exception, security.failed)
for part in (auth, boxes, guide, recordings, playing, channels, settings, setup):
    app.register_blueprint(part.bp)
# an IPTV channel the box has no icon for can have one in Dispatcharr
PhoenixClient.logo_elsewhere = staticmethod(channel_logos.has)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s.%(msecs)03d %(levelname)s %(module)s - %(funcName)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)


def shutdown(signum, frame):
    raise SystemExit(0)


if __name__ == "__main__":
    load_dotenv(config.ROOT / ".env")
    state.DATA_DIR = Path(os.getenv('DATA_DIR', state.DATA_DIR))
    signal.signal(signal.SIGTERM, shutdown)
    security.check_web_password()
    config.logger.info('FetchTV Web %s starting', VERSION)
    state.pictures = enhancer_artwork.EnhancerArtwork.from_setting(os.getenv('EPG_ART_ENHANCER_URL'),
                                                            os.getenv('SETUP_TOKEN'))
    app.wsgi_app = security.ForwardedFor(app.wsgi_app, security.trusted_networks(os.getenv('TRUSTED_PROXIES', '')))
    connections.connect(saved_connection.load(connections.connection_file()))

    def current_boxes() -> dict:
        boxes = state.backend.get_boxes() if state.backend else {}
        if state.backend:
            state.backend.remember_address(connections.last_box_file())
        return boxes

    power.BoxStateLog().watch(current_boxes)
    guide_picker.watch()
    try:
        # Waitress would drop X-Forwarded-For before the app sees it; ForwardedFor decides whom to believe
        serve(app, host="0.0.0.0", port=5001, threads=config.SERVER_THREADS, clear_untrusted_proxy_headers=False)
    finally:
        if state.backend:
            state.backend.close()
