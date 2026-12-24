"""Temps réel : Redis Pub/Sub -> WebSocket (Flask-SocketIO).

Flux : Logstash (pipeline stream.conf) publie chaque log reçu sur Redis ; ce module les relaie aux
navigateurs de la page « Live logs » et calcule les compteurs en direct. Les alertes arrivent par un
second canal et sont diffusées à tous les onglets connectés.
"""
import json
import logging
import threading
import time
from collections import deque

import redis
from flask import current_app, request
from flask_login import current_user
from flask_socketio import SocketIO, join_room, leave_room

from config import Config
from live import ALERTS_CHANNEL, LOGS_CHANNEL

log = logging.getLogger(__name__)
socketio = SocketIO()

ROOM = "live"            # navigateurs qui suivent le flux de logs
FLUSH_INTERVAL = 0.25    # les logs sont envoyés par lots, 4 fois par seconde
MAX_BATCH = 300          # au-delà, les logs les plus anciens du lot sont abandonnés (annoncé au client)
MAX_PENDING = 5000
USERS_WINDOW_S = 300     # « utilisateurs actifs » : vus dans les 5 dernières minutes
RATE_WINDOW_S = 60


class LiveStats:
    """Compteurs glissants calculés sur le flux."""

    def __init__(self):
        self._lock = threading.Lock()
        self._events = deque()  # (instant, est_erreur, est_requête)
        self._users = {}        # utilisateur -> dernier instant vu
        self.total = 0
        self.total_errors = 0

    def add(self, event, now=None):
        now = time.monotonic() if now is None else now
        is_error = str(event.get("level", "")).upper() in ("ERROR", "CRITICAL")
        is_request = bool(event.get("endpoint"))
        with self._lock:
            self._events.append((now, is_error, is_request))
            self.total += 1
            self.total_errors += int(is_error)
            if event.get("user_id"):
                self._users[event["user_id"]] = now

    def snapshot(self, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            while self._events and now - self._events[0][0] > RATE_WINDOW_S:
                self._events.popleft()
            for user in [u for u, seen in self._users.items() if now - seen > USERS_WINDOW_S]:
                del self._users[user]
            last_10s = sum(1 for t, _, _ in self._events if now - t <= 10)
            return {
                "logs_per_s": round(last_10s / 10, 1),
                "errors_per_min": sum(1 for _, err, _ in self._events if err),
                "requests_per_min": sum(1 for _, _, req in self._events if req),
                "active_users": len(self._users),
            }


class State:
    def __init__(self):
        self.reset()

    def reset(self):
        self.lock = threading.Lock()
        self.stats = LiveStats()
        self.clients = {}   # sid -> utilisateur connecté en WebSocket
        self.pending = []
        self.dropped = 0
        self.started = False


STATE = State()


# ---------------------------------------------------------------- traitement des messages

def dispatch(channel, raw):
    """Traite un message Redis : un log (mis en file pour le prochain lot) ou une alerte (diffusée aussitôt)."""
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return
    if not isinstance(data, dict):
        return
    if channel == ALERTS_CHANNEL:
        socketio.emit("alert", data)
    elif channel == LOGS_CHANNEL:
        STATE.stats.add(data)
        with STATE.lock:
            STATE.pending.append(data)
            if len(STATE.pending) > MAX_PENDING:
                del STATE.pending[0]
                STATE.dropped += 1


def flush():
    """Envoie aux navigateurs abonnés les logs reçus depuis le dernier lot."""
    with STATE.lock:
        batch, dropped = STATE.pending, STATE.dropped
        STATE.pending, STATE.dropped = [], 0
    if len(batch) > MAX_BATCH:
        dropped += len(batch) - MAX_BATCH
        batch = batch[-MAX_BATCH:]
    if batch and STATE.clients:
        socketio.emit("logs", {"items": batch, "dropped": dropped}, to=ROOM)


def build_metrics(previous, now=None):
    """Compteurs à envoyer chaque seconde. `previous` = (total logs, total erreurs) à la seconde précédente."""
    stats = STATE.stats
    payload = stats.snapshot(now)
    total, errors = stats.total, stats.total_errors
    payload.update(
        per_second=total - previous[0],
        errors_per_second=errors - previous[1],
        clients=len(STATE.clients),
        connected_users=len(set(STATE.clients.values())),
        ts=int(time.time() * 1000),
    )
    return payload, (total, errors)


# ---------------------------------------------------------------- tâches de fond

def listen_redis():
    """S'abonne aux canaux Redis et relaie les messages ; se reconnecte seul si Redis tombe."""
    while True:
        try:
            client = redis.Redis(host=Config.REDIS_HOST, port=Config.REDIS_PORT,
                                 socket_connect_timeout=3, health_check_interval=30)
            pubsub = client.pubsub(ignore_subscribe_messages=True)
            pubsub.subscribe(LOGS_CHANNEL, ALERTS_CHANNEL)
            log.info("Abonné aux canaux Redis %s et %s", LOGS_CHANNEL, ALERTS_CHANNEL)
            while True:
                message = pubsub.get_message(timeout=1.0)
                if message and message.get("type") == "message":
                    dispatch(message["channel"].decode(), message["data"])
        except redis.RedisError as exc:
            log.warning("Redis indisponible (%s), nouvelle tentative dans 3 s", exc)
            time.sleep(3)
        except Exception:
            log.exception("Erreur inattendue dans l'écoute Redis")
            time.sleep(3)


def flush_loop():
    while True:
        time.sleep(FLUSH_INTERVAL)
        try:
            flush()
        except Exception:
            log.exception("Échec de l'envoi d'un lot de logs")


def metrics_loop():
    previous = (STATE.stats.total, STATE.stats.total_errors)
    while True:
        time.sleep(1)
        try:
            payload, previous = build_metrics(previous)
            if STATE.clients:
                socketio.emit("metrics", payload, to=ROOM)
        except Exception:
            log.exception("Échec de l'envoi des métriques")


def ensure_started(app):
    """Démarre les tâches de fond au premier client connecté (une seule fois par processus)."""
    if not app.config.get("STREAMING_AUTOSTART", True):
        return
    with STATE.lock:
        if STATE.started:
            return
        STATE.started = True
    for task in (listen_redis, flush_loop, metrics_loop):
        socketio.start_background_task(task)


# ---------------------------------------------------------------- événements WebSocket

@socketio.on("connect")
def on_connect(auth=None):
    if not current_user.is_authenticated:
        return False  # la connexion est refusée : l'utilisateur doit être connecté
    STATE.clients[request.sid] = current_user.id
    ensure_started(current_app._get_current_object())


@socketio.on("disconnect")
def on_disconnect(*_):
    STATE.clients.pop(request.sid, None)


@socketio.on("subscribe")
def on_subscribe():
    join_room(ROOM)
    return {"ok": True}


@socketio.on("unsubscribe")
def on_unsubscribe():
    leave_room(ROOM)
    return {"ok": True}


def init_app(app):
    socketio.init_app(app, async_mode=app.config.get("SOCKETIO_ASYNC_MODE", "threading"),
                      logger=False, engineio_logger=False)