"""Worker d'alerting : évalue périodiquement les règles actives et diffuse les nouvelles alertes.

Lancé dans son propre conteneur (service « alert-worker » de docker-compose.yml) :  python alert_worker.py
Chaque nouvelle alerte est enregistrée dans MongoDB puis publiée sur Redis, d'où la webapp la pousse
aux navigateurs par WebSocket (notification bureau, son, badge, clignotement du menu).
"""
import logging
import os
import signal
import threading

import alerting
from live import publish_alert
from services import get_es, get_mongo

log = logging.getLogger("alert_worker")


def run_once(es, db, now=None, notify=publish_alert):
    """Un cycle : réactive les pauses terminées puis évalue chaque règle active. Retourne le nombre d'alertes créées."""
    alerting.reactivate_expired_snoozes(db, now)
    created = 0
    for rule in db["alert_rules"].find({"enabled": True}):
        try:
            outcome = alerting.run_rule(rule, es, db, now=now, notify=notify)
        except Exception:  # une règle en échec ne doit pas bloquer les autres
            log.exception("Évaluation impossible pour la règle %s", rule.get("rule_id"))
            continue
        if outcome["alert"]:
            created += 1
            log.warning("Alerte déclenchée : %s (%s)", outcome["alert"]["rule_name"], outcome["alert"]["message"])
    return created


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s : %(message)s")
    interval = int(os.getenv("ALERT_EVAL_INTERVAL", "30"))
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    log.info("Worker d'alertes démarré (évaluation toutes les %s s)", interval)
    while not stop.is_set():
        try:
            created = run_once(get_es(), get_mongo())
            log.info("Cycle terminé : %s alerte(s) créée(s)", created)
        except Exception:
            log.exception("Cycle d'évaluation en échec")
        stop.wait(interval)
    log.info("Worker d'alertes arrêté")


if __name__ == "__main__":
    main()