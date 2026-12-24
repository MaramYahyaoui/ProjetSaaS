"""Canaux Redis Pub/Sub du temps réel, et publication des alertes vers les navigateurs."""
import json
import logging
from datetime import datetime

from redis.exceptions import RedisError

from services import get_redis

LOGS_CHANNEL = "logs.live"      # alimenté par Logstash (pipeline stream.conf)
ALERTS_CHANNEL = "alerts.live"  # alimenté par le moteur d'alertes (worker ou bouton « Évaluer »)

log = logging.getLogger(__name__)


def alert_payload(alert):
    triggered = alert.get("triggered_at")
    return {
        "alert_id": alert["alert_id"],
        "rule_name": alert["rule_name"],
        "severity": alert["severity"],
        "message": alert["message"],
        "observed": alert.get("observed"),
        "triggered_at": triggered.isoformat() if isinstance(triggered, datetime) else triggered,
    }


def publish_alert(alert):
    """Diffuse une nouvelle alerte aux navigateurs connectés (sans jamais faire échouer l'appelant)."""
    try:
        get_redis().publish(ALERTS_CHANNEL, json.dumps(alert_payload(alert)))
    except RedisError:
        log.warning("Alerte %s créée mais non diffusée (Redis indisponible)", alert.get("alert_id"))