"""Logging in and out, the pages themselves, and the health check."""
import hmac
import os

import flask
from flask import Blueprint, request, session

import config
import replies
import security

bp = Blueprint('auth', __name__)

@bp.get("/health")
def health():
    return replies.health()


@bp.get('/')
def home():
    return flask.redirect('index.html')


@bp.get('/login')
def login_page():
    page = flask.send_from_directory(config.BASE_DIR, config.LOGIN_PAGE)
    page.headers['Cache-Control'] = 'no-store'
    return page


@bp.post('/login')
def login():
    address = request.remote_addr or ''
    if security.login_guard.locked(address):
        config.logger.warning('Login refused from %s: too many wrong passwords', address)
        return flask.redirect('login?error=locked', 303)
    password = os.getenv('WEB_PASSWORD') or ''
    if not password:
        config.logger.error('Login refused: WEB_PASSWORD is not set in .env')
        return flask.redirect('login?error=unset', 303)
    given = request.form.get('password', '')
    if not hmac.compare_digest(given.encode(), password.encode()):
        security.login_guard.failed(address)
        config.logger.warning('Wrong password from %s', address)
        return flask.redirect('login?error=password', 303)
    security.login_guard.succeeded(address)
    session.clear()
    session['user'] = True
    session.permanent = True
    return flask.redirect('index.html', 303)


@bp.post('/logout')
def logout():
    session.clear()
    return flask.redirect('login', 303)


@bp.get('/<path:filename>')
def serve_static(filename):
    # send_from_directory refuses paths that escape the directory (404) and unknown files (404)
    return flask.send_from_directory(config.BASE_DIR, filename)
