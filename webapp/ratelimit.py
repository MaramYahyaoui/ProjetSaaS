"""Limitation de débit via Redis : requêtes API par utilisateur et tentatives de connexion.

Si Redis est indisponible, on laisse passer (mieux vaut une app utilisable qu'une app bloquée).
"""
from flask import current_app, g, jsonify, request
from flask_login import current_user
from redis.exceptions import RedisError

from services import get_redis

LIMITED_PREFIXES = ("/api/", "/search", "/upload")
EXEMPT_PREFIXES = ("/api/docs", "/api/openapi.json")


def _enabled():
    return current_app.config.get("RATELIMIT_ENABLED", True)


def hit(key, window_s):
    """Incrémente le compteur de la fenêtre et retourne (compteur, secondes restantes)."""
    try:
        redis = get_redis()
        count = redis.incr(key)
        ttl = redis.ttl(key)
        if count == 1 or ttl < 0:
            redis.expire(key, window_s)
            ttl = window_s
        return count, ttl
    except RedisError:
        return 0, 0


def peek(key):
    try:
        redis = get_redis()
        return int(redis.get(key) or 0), max(redis.ttl(key), 0)
    except RedisError:
        return 0, 0


def clear(key):
    try:
        get_redis().delete(key)
    except RedisError:
        pass


# ---------- Requêtes API (par utilisateur connecté) ----------

def limit_api():
    if not _enabled() or not current_user.is_authenticated:
        return None
    path = request.path
    if not path.startswith(LIMITED_PREFIXES) or path.startswith(EXEMPT_PREFIXES):
        return None
    limit = current_app.config["RATE_LIMIT_API_PER_MIN"]
    count, ttl = hit(f"rl:api:{current_user.id}", 60)
    g.rate_limit = (limit, max(limit - count, 0))
    if count > limit:
        response = jsonify({"error": "Trop de requêtes : réessayez dans quelques secondes"})
        response.status_code = 429
        response.headers["Retry-After"] = str(max(ttl, 1))
        return response
    return None


def add_headers(response):
    info = g.get("rate_limit")
    if info:
        response.headers["X-RateLimit-Limit"] = str(info[0])
        response.headers["X-RateLimit-Remaining"] = str(info[1])
    return response


def init_app(app):
    app.before_request(limit_api)
    app.after_request(add_headers)


# ---------- Tentatives de connexion (par IP + e-mail, et par IP) ----------

def _login_keys(email):
    ip = request.remote_addr or "?"
    maximum = current_app.config["LOGIN_MAX_ATTEMPTS"]
    return [(f"rl:login:{ip}:{(email or '').strip().lower()}", maximum),
            (f"rl:login-ip:{ip}", maximum * 4)]


def login_blocked(email):
    """Retourne le nombre de secondes d'attente si la connexion est bloquée, sinon 0."""
    if not _enabled():
        return 0
    wait = 0
    for key, maximum in _login_keys(email):
        count, ttl = peek(key)
        if count >= maximum:
            wait = max(wait, ttl)
    return wait


def login_failed(email):
    if _enabled():
        window = current_app.config["LOGIN_WINDOW_MIN"] * 60
        for key, _ in _login_keys(email):
            hit(key, window)


def login_succeeded(email):
    if _enabled():
        clear(_login_keys(email)[0][0])