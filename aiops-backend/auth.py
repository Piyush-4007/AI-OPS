"""One operator account. Viewing is open; everything that changes something or costs money is not."""
import functools
import hashlib
import hmac
import secrets
import threading
import time
from datetime import timedelta
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request, session

import config
import store

USER = "operator"
MAX_FAILURES, WINDOW = 5, 300

auth = Blueprint("auth", __name__)
_failures = []
_lock = threading.Lock()


def setup(app):
    app.secret_key = config.SESSION_SECRET or secrets.token_hex(32)
    app.config.update(SESSION_COOKIE_SAMESITE="Strict", SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SECURE=config.COOKIE_SECURE,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
    app.register_blueprint(auth)

    @app.before_request
    def same_origin():
        # Cookies are shared between ports of one host, so SameSite alone is not enough.
        origin = request.headers.get("Origin")
        if request.method != "GET" and origin and urlsplit(origin).netloc != request.host:
            return jsonify(error="Cross-origin request refused"), 403


def _password_id():
    """Ends existing sessions when the password changes."""
    return hashlib.sha256(("session:" + config.ADMIN_PASSWORD).encode()).hexdigest()[:16]


def user():
    ok = config.ADMIN_PASSWORD and hmac.compare_digest(session.get("password", ""), _password_id())
    return USER if ok else None


def login_required(view):
    @functools.wraps(view)
    def wrapper(*args, **kwargs):
        if not user():
            return jsonify(error="Log in first."), 401
        return view(*args, **kwargs)
    return wrapper


@auth.get("/api/session")
def current():
    return jsonify(user=user())


@auth.post("/api/login")
def login():
    if not config.ADMIN_PASSWORD:
        return jsonify(error="Login is not configured on this server."), 503
    body = request.get_json(silent=True)
    password = body.get("password") if isinstance(body, dict) else None
    with _lock:
        _failures[:] = [t for t in _failures if time.monotonic() - t < WINDOW]
        if len(_failures) >= MAX_FAILURES:
            return jsonify(error="Too many attempts. Wait five minutes."), 429
        if not isinstance(password, str) or not hmac.compare_digest(password.encode(), config.ADMIN_PASSWORD.encode()):
            _failures.append(time.monotonic())
            store.audit("anonymous", "login failed")
            return jsonify(error="Wrong password."), 401
    session.clear()
    session.permanent = True
    session["password"] = _password_id()
    store.audit(USER, "login")
    return jsonify(user=USER)


@auth.post("/api/logout")
def logout():
    session.clear()
    return jsonify(user=None)
