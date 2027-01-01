"""Who may ask for what: logins, signed stream links, other sites, and a reverse proxy."""
import hashlib
import hmac
import ipaddress
import os
import threading
import time
from urllib.parse import urlencode

import flask
from flask import request, session
from werkzeug.exceptions import HTTPException

import config
import replies
import state

# A browser that can be trusted to tell (over HTTPS) says when a request was made by a page on another site. That must
# never change anything (any method but the safe ones), nor start one of these.
EXPENSIVE_ENDPOINTS = frozenset({'stream', 'stream_info', 'download', 'live', 'live_ts', 'live_info'})
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})
# These work with no box connected: they are how one is set up
SETTINGS_ENDPOINTS = frozenset({'get_settings', 'save_settings', 'test_settings', 'find_box', 'show_pairing_code',
                                'pair_box', 'get_guide_source', 'set_guide_source',
                                'setup_status', 'setup_choices',
                                'set_pictures_key', 'iptv_state', 'iptv_settings',
                                'iptv_channels', 'iptv_add', 'iptv_remove', 'iptv_stop', 'iptv_playlist',
                                'iptv_verify',
                                'dispatcharr_state', 'dispatcharr_login', 'dispatcharr_source',
                                'dispatcharr_channels'})


def endpoint() -> str | None:
    """The name of the function that answers this request, without the blueprint it is in"""
    return request.endpoint and request.endpoint.rpartition('.')[2]


def reject_cross_site_actions():
    changes = request.method not in SAFE_METHODS or endpoint() in EXPENSIVE_ENDPOINTS
    if changes and request.headers.get('Sec-Fetch-Site') == 'cross-site':
        return replies.error_response('Cross-site requests are not allowed', 403)


class LoginGuard:
    """Counts wrong passwords, per address and in all, and refuses logins for a while after too many"""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.failures: dict[str, list[float]] = {}

    def _recent(self, key: str) -> list[float]:
        now = self.clock()
        times = [t for t in self.failures.get(key, []) if now - t < config.LOGIN_LOCKOUT_SEC]
        self.failures[key] = times
        return times

    def locked(self, address: str) -> bool:
        with self.lock:
            return len(self._recent(address)) >= config.LOGIN_FAILURES_PER_ADDRESS or \
                len(self._recent('*')) >= config.LOGIN_FAILURES_IN_ALL

    def failed(self, address: str):
        with self.lock:
            for key in (address, '*'):
                self._recent(key).append(self.clock())

    def succeeded(self, address: str):
        with self.lock:
            self.failures.pop(address, None)


login_guard = LoginGuard()


def stream_token(terminal_id: str, recording_id: str, expires: int) -> str:
    message = f'{terminal_id}|{recording_id}|{expires}'.encode()
    key = config.SECRET_KEY
    key = key.encode() if isinstance(key, str) else key  # SECRET_KEY from .env is text
    return hmac.new(key, message, hashlib.sha256).hexdigest()


def signed_stream_url(terminal_id: str, recording_id: str, path: str = 'stream') -> str:
    """A link to watch a recording that needs no login (a cast device or another player has none), for 12 hours.
    `path` is stream (converted for a browser) or ts (the recording itself, for a player such as VLC)."""
    expires = int(time.time()) + config.STREAM_TOKEN_SEC
    return path + '?' + urlencode({'terminal_id': terminal_id, 'recording_id': recording_id, 'expires': expires,
                                  'token': stream_token(terminal_id, recording_id, expires)})


def valid_stream_token(args) -> bool:
    try:
        expires = int(args.get('expires', ''))
    except ValueError:
        return False
    expected = stream_token(args.get('terminal_id', ''), args.get('recording_id', ''), expires)
    return expires >= time.time() and hmac.compare_digest(expected, args.get('token', ''))


def valid_live_token(args) -> bool:
    """As valid_stream_token, for a link to a live channel"""
    return valid_stream_token({**args.to_dict(), 'recording_id': 'live-' + args.get('channel_id', '')})


def public_request() -> bool:
    """The login page and what it needs, and the health check, are open to everyone"""
    if endpoint() in (None, 'health', 'login', 'login_page', 'static'):
        return True
    if endpoint() == 'serve_static':
        filename = (request.view_args or {}).get('filename', '')
        return not filename.endswith('.html')
    return False


def require_user():
    if public_request() or session.get('user'):
        return None
    if endpoint() in ('stream', 'transport_stream') and valid_stream_token(request.args):
        return None
    if endpoint() in ('live', 'live_ts') and valid_live_token(request.args):
        return None
    if endpoint() in ('serve_static', 'home'):
        return flask.redirect('login')
    return replies.error_response('Log in first', 401)


def require_login():
    if endpoint() not in (None, "health", "serve_static", "static", "login", "login_page", "logout", "home",
                                "newest_app_release"):
        flask.g.backend = state.backend
        if endpoint() in SETTINGS_ENDPOINTS:
            return None
        if state.switching:
            return replies.error_response(replies.SWITCHING, 503)
        if not state.backend or not state.backend.is_connected:
            return replies.health()
    return None


def failed(err: Exception):
    """A request that fails because the box was changed while it was being answered is to be tried again"""
    if isinstance(err, HTTPException):
        return err
    if flask.g.get('backend') is not state.backend and endpoint() not in SETTINGS_ENDPOINTS:
        config.logger.warning('%s failed as the box was changed: %r', request.path, err)
        return replies.error_response(replies.SWITCHING, 503)
    raise err


def check_web_password():
    password = os.getenv('WEB_PASSWORD') or ''
    if not password:
        config.logger.error('WEB_PASSWORD is not set in .env: nobody can log in until it is')
    elif len(password) < config.WEB_PASSWORD_MIN:
        config.logger.warning('WEB_PASSWORD is short: use at least %d characters', config.WEB_PASSWORD_MIN)


def trusted_networks(setting: str) -> list:
    """TRUSTED_PROXIES: comma-separated addresses or networks of reverse proxies, such as 172.16.0.0/12"""
    networks = []
    for item in setting.split(','):
        if item.strip():
            try:
                networks.append(ipaddress.ip_network(item.strip(), strict=False))
            except ValueError:
                config.logger.error('TRUSTED_PROXIES: %r is not an address or network, ignored', item.strip())
    return networks


class ForwardedFor:
    """Behind a trusted reverse proxy, takes the client's address (and http or https) from the headers the
    proxy adds, so that login lockouts count each client and not the proxy. Anyone else's headers are ignored."""

    def __init__(self, wsgi_app, networks: list):
        self.wsgi_app = wsgi_app
        self.networks = networks

    def trusted(self, address: str) -> bool:
        try:
            ip = ipaddress.ip_address(address.strip())
        except ValueError:
            return False
        return any(ip in network for network in self.networks)

    def __call__(self, environ, start_response):
        if self.networks and self.trusted(environ.get('REMOTE_ADDR', '')):
            # Proxies append the address they received from, so the client is the last one not a proxy
            chain = [a.strip() for a in environ.get('HTTP_X_FORWARDED_FOR', '').split(',') if a.strip()]
            while chain and self.trusted(chain[-1]):
                chain.pop()
            if chain:
                environ['REMOTE_ADDR'] = chain[-1]
            scheme = environ.get('HTTP_X_FORWARDED_PROTO', '').split(',')[0].strip().lower()
            if scheme in ('http', 'https'):
                environ['wsgi.url_scheme'] = scheme
        return self.wsgi_app(environ, start_response)
