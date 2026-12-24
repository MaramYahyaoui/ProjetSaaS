import json

import pytest

import accounts
import streaming
from conftest import _test_config, create_app
from live import ALERTS_CHANNEL, LOGS_CHANNEL
from streaming import LiveStats, socketio


def log(level="INFO", **extra):
    return json.dumps({"@timestamp": "2026-12-21T10:00:00.000Z", "level": level, "service": "api",
                       "message": "msg", **extra})


@pytest.fixture
def live(tmp_path, monkeypatch):
    """Application avec WebSocket, sans tâches de fond ni Redis ; renvoie (app, client HTTP connecté)."""
    streaming.STATE.reset()
    fake = accounts.User({"_id": "0" * 24, "email": "admin@test.io", "name": "Admin", "role": "admin", "active": True})
    monkeypatch.setattr("accounts.get_user", lambda user_id: fake)
    app = create_app(_test_config(tmp_path, STREAMING_AUTOSTART=False))
    http = app.test_client()
    with http.session_transaction() as sess:
        sess["_user_id"] = fake.id
        sess["_fresh"] = True
    return app, http


def connect(app, http):
    return socketio.test_client(app, flask_test_client=http)


def received(sio, name):
    return [event["args"][0] for event in sio.get_received() if event["name"] == name]


def test_connexion_websocket_refusee_sans_authentification(live):
    app, _ = live
    anonymous = socketio.test_client(app, flask_test_client=app.test_client())
    assert not anonymous.is_connected()


def test_connexion_websocket_acceptee_si_connecte(live):
    app, http = live
    sio = connect(app, http)
    assert sio.is_connected()
    assert list(streaming.STATE.clients.values()) == ["0" * 24]
    sio.disconnect()
    assert streaming.STATE.clients == {}


def test_les_logs_sont_envoyes_par_lots_aux_abonnes(live):
    app, http = live
    sio = connect(app, http)
    sio.emit("subscribe")
    for i in range(3):
        streaming.dispatch(LOGS_CHANNEL, log(user_id=f"u_{i}"))
    streaming.flush()
    batches = received(sio, "logs")
    assert len(batches) == 1
    assert [e["level"] for e in batches[0]["items"]] == ["INFO"] * 3
    assert batches[0]["dropped"] == 0


def test_un_client_non_abonne_ne_recoit_pas_les_logs(live):
    app, http = live
    sio = connect(app, http)
    streaming.dispatch(LOGS_CHANNEL, log())
    streaming.flush()
    assert received(sio, "logs") == []


def test_lot_trop_gros_conserve_les_plus_recents_et_annonce_les_pertes(live):
    app, http = live
    sio = connect(app, http)
    sio.emit("subscribe")
    for i in range(streaming.MAX_BATCH + 20):
        streaming.dispatch(LOGS_CHANNEL, log(seq=i))
    streaming.flush()
    batch = received(sio, "logs")[0]
    assert len(batch["items"]) == streaming.MAX_BATCH
    assert batch["dropped"] == 20
    assert batch["items"][-1]["seq"] == streaming.MAX_BATCH + 19


def test_une_alerte_est_diffusee_a_tous_les_onglets(live):
    app, http = live
    sio = connect(app, http)  # pas abonné au flux de logs
    streaming.dispatch(ALERTS_CHANNEL, json.dumps({"alert_id": "a1", "rule_name": "Erreurs 5xx", "severity": "critical",
                                                   "message": "60 logs", "observed": 60, "triggered_at": "2026-12-21T10:00:00+00:00"}))
    alerts = received(sio, "alert")
    assert len(alerts) == 1
    assert alerts[0]["severity"] == "critical"


def test_messages_invalides_ignores(live):
    app, http = live
    sio = connect(app, http)
    sio.emit("subscribe")
    for raw in ("pas du json", "[1, 2]", "null", None, b"\xff"):
        streaming.dispatch(LOGS_CHANNEL, raw)
    streaming.flush()
    assert received(sio, "logs") == []
    assert streaming.STATE.stats.total == 0


def test_metriques_et_utilisateurs_connectes(live):
    app, http = live
    sio1, sio2 = connect(app, http), connect(app, http)  # deux onglets, même utilisateur
    streaming.dispatch(LOGS_CHANNEL, log("ERROR", endpoint="/api/v1/orders", user_id="u_1"))
    streaming.dispatch(LOGS_CHANNEL, log("INFO", endpoint="/dashboard", user_id="u_2"))
    payload, totals = streaming.build_metrics((0, 0))
    assert totals == (2, 1)
    assert payload["per_second"] == 2 and payload["errors_per_second"] == 1
    assert payload["errors_per_min"] == 1 and payload["requests_per_min"] == 2
    assert payload["active_users"] == 2
    assert payload["clients"] == 2 and payload["connected_users"] == 1
    sio1.disconnect(); sio2.disconnect()


def test_compteurs_glissants():
    stats = LiveStats()
    for second in range(30):
        stats.add({"level": "ERROR" if second % 10 == 0 else "INFO", "endpoint": "/x", "user_id": f"u{second % 3}"}, now=second)
    snap = stats.snapshot(now=30)
    assert snap["logs_per_s"] == 1.0          # 10 logs sur les 10 dernières secondes
    assert snap["errors_per_min"] == 3
    assert snap["requests_per_min"] == 30
    assert snap["active_users"] == 3
    later = stats.snapshot(now=200)           # tout est sorti de la fenêtre d'une minute
    assert later["errors_per_min"] == 0 and later["logs_per_s"] == 0
    assert stats.snapshot(now=400)["active_users"] == 0  # et de celle de 5 minutes