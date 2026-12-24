"""Module Alerting (module avancé G) : règles, évaluation et cycle de vie des alertes.

Ce fichier ne contient aucune route : il est utilisé par routes/alerts.py et, plus tard,
par le worker qui évaluera les règles périodiquement (run_rule).
"""
import json
import operator
import re
import secrets
import statistics
from datetime import datetime, timedelta, timezone

ES_INDEX = "logs-saas-*"
WINDOWS = {"5m": 5, "15m": 15, "1h": 60, "24h": 1440}  # fenêtres temporelles, en minutes
SEVERITIES = ("low", "medium", "high", "critical")
CONDITION_TYPES = ("threshold", "pattern", "silence", "anomaly")
OPERATORS = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le, "==": operator.eq}
FILTER_KEYS = ("level", "service", "endpoint", "http_method", "status_code", "user_id")
WEBHOOK_TYPES = ("slack", "discord", "teams", "custom")
FORBIDDEN_QUERY_KEYS = {"script", "script_score", "wrapper"}
RULE_FIELDS = {"name", "description", "condition", "window", "severity", "filters", "es_query",
               "cooldown_minutes", "enabled", "notifications", "escalation"}
OPEN_STATUSES = ("active", "acknowledged", "snoozed")
ALERT_STATUSES = OPEN_STATUSES + ("resolved",)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
DEFAULT_SUBJECT = "[{severity}] {rule_name}"
DEFAULT_BODY = "{rule_name} : {observed} log(s) sur {window} ({message})"


class RuleError(ValueError):
    """Règle d'alerte invalide."""


class TransitionError(ValueError):
    """Changement de statut impossible pour une alerte."""


def new_id(prefix):
    return prefix + datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + secrets.token_hex(2)


def aware(value):
    """MongoDB renvoie des dates sans fuseau : on les considère en UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------- validation d'une règle

def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _int_in(value, name, low, high):
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise RuleError(f"{name} invalide : entier entre {low} et {high} attendu")
    return value


def _text(value, name, max_len, required=False):
    if value is None or value == "":
        if required:
            raise RuleError(f"{name} requis")
        return ""
    if not isinstance(value, str) or len(value.strip()) > max_len:
        raise RuleError(f"{name} invalide : texte de {max_len} caractères maximum")
    return value.strip()


def _validate_condition(cond):
    if not isinstance(cond, dict) or "type" not in cond:
        raise RuleError("condition.type requis : " + ", ".join(CONDITION_TYPES))
    ctype = cond["type"]
    if ctype not in CONDITION_TYPES:
        raise RuleError("condition.type invalide : " + ", ".join(CONDITION_TYPES))
    if ctype == "threshold":
        op = cond.get("operator", ">")
        if op not in OPERATORS:
            raise RuleError("condition.operator invalide : " + ", ".join(OPERATORS))
        value = cond.get("value")
        if not _is_number(value) or value < 0:
            raise RuleError("condition.value requis : nombre positif (seuil)")
        return {"type": "threshold", "operator": op, "value": value}
    if ctype == "pattern":
        regex = _text(cond.get("regex"), "condition.regex", 200, required=True)
        min_matches = _int_in(cond.get("min_matches", 1), "condition.min_matches", 1, 1_000_000)
        return {"type": "pattern", "regex": regex, "min_matches": min_matches}
    if ctype == "silence":
        return {"type": "silence"}
    sensitivity = cond.get("sensitivity", 3)
    if not _is_number(sensitivity) or not 1 <= sensitivity <= 10:
        raise RuleError("condition.sensitivity invalide : nombre entre 1 et 10")
    baseline = _int_in(cond.get("baseline_windows", 6), "condition.baseline_windows", 2, 24)
    return {"type": "anomaly", "sensitivity": sensitivity, "baseline_windows": baseline}


def _validate_filters(filters):
    if not isinstance(filters, dict):
        raise RuleError("filters invalide : objet attendu")
    unknown = set(filters) - set(FILTER_KEYS)
    if unknown:
        raise RuleError("filters : champ(s) inconnu(s) " + ", ".join(sorted(unknown)) + " (autorisés : " + ", ".join(FILTER_KEYS) + ")")
    cleaned = {}
    for key, value in filters.items():
        if key == "status_code":
            cleaned[key] = _int_in(value, "filters.status_code", 100, 599)
        else:
            cleaned[key] = _text(value, f"filters.{key}", 200, required=True)
    return cleaned


def _contains_forbidden_key(node):
    if isinstance(node, dict):
        return any(key in FORBIDDEN_QUERY_KEYS or _contains_forbidden_key(value) for key, value in node.items())
    if isinstance(node, list):
        return any(_contains_forbidden_key(item) for item in node)
    return False


def _validate_es_query(query):
    if query in (None, {}):
        return None
    if not isinstance(query, dict):
        raise RuleError("es_query invalide : objet Query DSL attendu")
    if len(json.dumps(query)) > 5000:
        raise RuleError("es_query trop longue (5000 caractères maximum)")
    if _contains_forbidden_key(query):
        raise RuleError("es_query : les scripts ne sont pas autorisés")
    return query


def _validate_emails(value, name):
    if not isinstance(value, list) or not all(isinstance(v, str) and EMAIL_RE.match(v) for v in value):
        raise RuleError(f"{name} invalide : liste d'adresses e-mail attendue")
    return value


def _validate_notifications(notifications):
    if not isinstance(notifications, dict):
        raise RuleError("notifications invalide : objet attendu")
    unknown = set(notifications) - {"email", "webhook"}
    if unknown:
        raise RuleError("notifications : canal(aux) inconnu(s) " + ", ".join(sorted(unknown)) + " (email, webhook)")
    cleaned = {}
    email = notifications.get("email")
    if email is not None:
        if not isinstance(email, dict):
            raise RuleError("notifications.email invalide : objet attendu")
        enabled = email.get("enabled", True)
        if not isinstance(enabled, bool):
            raise RuleError("notifications.email.enabled invalide : booléen attendu")
        recipients = _validate_emails(email.get("recipients", []), "notifications.email.recipients")
        if enabled and not recipients:
            raise RuleError("notifications.email.recipients requis quand l'e-mail est activé")
        cleaned["email"] = {
            "enabled": enabled, "recipients": recipients,
            "subject_template": _text(email.get("subject_template"), "notifications.email.subject_template", 200) or DEFAULT_SUBJECT,
            "body_template": _text(email.get("body_template"), "notifications.email.body_template", 2000) or DEFAULT_BODY,
        }
    webhook = notifications.get("webhook")
    if webhook is not None:
        if not isinstance(webhook, dict):
            raise RuleError("notifications.webhook invalide : objet attendu")
        enabled = webhook.get("enabled", True)
        if not isinstance(enabled, bool):
            raise RuleError("notifications.webhook.enabled invalide : booléen attendu")
        wtype = webhook.get("type", "custom")
        if wtype not in WEBHOOK_TYPES:
            raise RuleError("notifications.webhook.type invalide : " + ", ".join(WEBHOOK_TYPES))
        url = _text(webhook.get("url"), "notifications.webhook.url", 500, required=enabled)
        if url and not re.match(r"^https?://", url):
            raise RuleError("notifications.webhook.url invalide : http:// ou https:// attendu")
        payload = webhook.get("payload_template")
        if payload is not None and not isinstance(payload, dict):
            raise RuleError("notifications.webhook.payload_template invalide : objet JSON attendu")
        cleaned["webhook"] = {"enabled": enabled, "type": wtype, "url": url, "payload_template": payload,
                              "max_retries": _int_in(webhook.get("max_retries", 3), "notifications.webhook.max_retries", 0, 5)}
    return cleaned


def _validate_escalation(levels):
    if not isinstance(levels, list) or len(levels) > 2:
        raise RuleError("escalation invalide : liste de 2 niveaux maximum (niveaux 2 et 3)")
    cleaned, previous = [], 0
    for index, item in enumerate(levels):
        if not isinstance(item, dict):
            raise RuleError("escalation invalide : chaque niveau est un objet")
        after = _int_in(item.get("after_minutes"), "escalation.after_minutes", 1, 10080)
        if after <= previous:
            raise RuleError("escalation.after_minutes doit augmenter à chaque niveau")
        raise_severity = item.get("raise_severity", True)
        if not isinstance(raise_severity, bool):
            raise RuleError("escalation.raise_severity invalide : booléen attendu")
        cleaned.append({"level": index + 2, "after_minutes": after, "raise_severity": raise_severity,
                        "notify": _validate_emails(item.get("notify", []), "escalation.notify")})
        previous = after
    return cleaned


def validate_rule(data):
    """Vérifie une règle complète et renvoie sa version nettoyée (avec les valeurs par défaut)."""
    if not isinstance(data, dict):
        raise RuleError("Corps JSON attendu")
    unknown = set(data) - RULE_FIELDS
    if unknown:
        raise RuleError("Champ(s) inconnu(s) : " + ", ".join(sorted(unknown)))
    window = data.get("window", "15m")
    if window not in WINDOWS:
        raise RuleError("window invalide : " + ", ".join(WINDOWS))
    severity = data.get("severity", "medium")
    if severity not in SEVERITIES:
        raise RuleError("severity invalide : " + ", ".join(SEVERITIES))
    enabled = data.get("enabled", True)
    if not isinstance(enabled, bool):
        raise RuleError("enabled invalide : booléen attendu")
    return {
        "name": _text(data.get("name"), "name", 100, required=True),
        "description": _text(data.get("description"), "description", 500),
        "condition": _validate_condition(data.get("condition")),
        "window": window,
        "severity": severity,
        "filters": _validate_filters(data.get("filters") or {}),
        "es_query": _validate_es_query(data.get("es_query")),
        "cooldown_minutes": _int_in(data.get("cooldown_minutes", 15), "cooldown_minutes", 0, 1440),
        "enabled": enabled,
        "notifications": _validate_notifications(data.get("notifications") or {}),
        "escalation": _validate_escalation(data.get("escalation") or []),
    }


# ---------------------------------------------------------------- évaluation d'une règle

def _filter_clauses(rule):
    clauses = []
    for key, value in (rule.get("filters") or {}).items():
        clauses.append({"term": {key: value}} if key == "status_code" else {"match_phrase": {key: value}})
    if rule.get("es_query"):
        clauses.append(rule["es_query"])
    return clauses


def _count(es, rule, start, end, extra=()):
    clauses = [{"range": {"@timestamp": {"gte": start.isoformat(), "lt": end.isoformat()}}},
               *_filter_clauses(rule), *extra]
    return es.count(index=ES_INDEX, query={"bool": {"filter": clauses}})["count"]


def evaluate_rule(rule, es, now=None):
    """Exécute la règle contre Elasticsearch et dit si elle se déclenche (sans rien enregistrer)."""
    now = now or datetime.now(timezone.utc)
    delta = timedelta(minutes=WINDOWS[rule["window"]])
    start = now - delta
    cond = rule["condition"]
    ctype = cond["type"]
    result = {"type": ctype, "window": rule["window"], "window_start": start.isoformat(),
              "window_end": now.isoformat(), "evaluated_at": now.isoformat()}

    if ctype == "threshold":
        observed = _count(es, rule, start, now)
        triggered = OPERATORS[cond["operator"]](observed, cond["value"])
        result.update(threshold=cond["value"], operator=cond["operator"])
        message = f"{observed} log(s) sur {rule['window']} (condition : {cond['operator']} {cond['value']})"
    elif ctype == "pattern":
        regex = {"regexp": {"message.keyword": {"value": f".*{cond['regex']}.*", "case_insensitive": True}}}
        observed = _count(es, rule, start, now, [regex])
        triggered = observed >= cond["min_matches"]
        result.update(threshold=cond["min_matches"], operator=">=")
        message = f"{observed} message(s) correspondant à « {cond['regex']} » sur {rule['window']}"
    elif ctype == "silence":
        observed = _count(es, rule, start, now)
        triggered = observed == 0
        result.update(threshold=0, operator="==")
        message = f"{observed} log(s) reçu(s) sur {rule['window']} (alerte si aucun)"
    else:  # anomaly : comparaison avec la moyenne des fenêtres précédentes
        baseline = [_count(es, rule, start - delta * k, now - delta * k)
                    for k in range(1, cond["baseline_windows"] + 1)]
        mean, std = statistics.fmean(baseline), statistics.pstdev(baseline)
        limit = mean + cond["sensitivity"] * max(std, 1.0)
        observed = _count(es, rule, start, now)
        triggered = observed > limit
        result.update(threshold=round(limit, 2), operator=">", baseline_mean=round(mean, 2),
                      baseline_std=round(std, 2))
        message = f"{observed} log(s) sur {rule['window']} (normale : {mean:.1f}, limite : {limit:.1f})"
    result.update(observed=observed, triggered=triggered, message=message)
    return result


def run_rule(rule, es, db, now=None, dry_run=False, notify=None):
    """Évalue une règle et crée l'alerte si elle se déclenche. C'est ce que fera le worker, règle par règle.

    Renvoie {"evaluation": ..., "alert": document ou None, "skipped": motif ou None}.
    Silencing : pas de nouvelle alerte tant que l'incident précédent n'est pas résolu, ni pendant le cooldown.
    `notify(alert)` est appelé pour chaque nouvelle alerte (diffusion temps réel) ; son échec n'est jamais bloquant.
    """
    now = now or datetime.now(timezone.utc)
    evaluation = evaluate_rule(rule, es, now)
    outcome = {"evaluation": evaluation, "alert": None, "skipped": None}
    if dry_run:
        return outcome
    rules = db["alert_rules"]
    rules.update_one({"rule_id": rule["rule_id"]}, {"$set": {"last_evaluated_at": now}})
    if not evaluation["triggered"]:
        return outcome
    if db["alerts"].find_one({"rule_id": rule["rule_id"], "status": {"$in": list(OPEN_STATUSES)}}):
        outcome["skipped"] = "incident_open"
        return outcome
    last = rule.get("last_triggered_at")
    if last and rule.get("cooldown_minutes", 0) > 0 and now - aware(last) < timedelta(minutes=rule["cooldown_minutes"]):
        outcome["skipped"] = "cooldown"
        return outcome
    alert = {"alert_id": new_id("a"), "rule_id": rule["rule_id"], "rule_name": rule["name"],
             "severity": rule["severity"], "status": "active", "message": evaluation["message"],
             "observed": evaluation["observed"], "condition": rule["condition"], "window": rule["window"],
             "triggered_at": now, "acknowledged_at": None, "acknowledged_by": None, "resolved_at": None,
             "resolved_by": None, "snoozed_until": None, "escalation_level": 1, "comments": []}
    db["alerts"].insert_one(alert)
    rules.update_one({"rule_id": rule["rule_id"]}, {"$set": {"last_triggered_at": now}})
    outcome["alert"] = alert
    if notify:
        try:
            notify(alert)
        except Exception:  # la notification est un bonus : l'alerte est déjà enregistrée
            pass
    return outcome


# ---------------------------------------------------------------- cycle de vie d'une alerte

def reactivate_expired_snoozes(db, now=None):
    """Une alerte en pause (snooze) redevient active quand sa pause est terminée."""
    now = now or datetime.now(timezone.utc)
    db["alerts"].update_many({"status": "snoozed", "snoozed_until": {"$lte": now}},
                             {"$set": {"status": "active", "snoozed_until": None}})


def transition(alert, action, now, by=None, minutes=None):
    """Renvoie les champs à modifier pour passer l'alerte dans le nouveau statut, ou lève TransitionError."""
    status = alert["status"]
    if action == "acknowledge" and status == "active":
        return {"status": "acknowledged", "acknowledged_at": now, "acknowledged_by": by}
    if action == "resolve" and status in OPEN_STATUSES:
        return {"status": "resolved", "resolved_at": now, "resolved_by": by}
    if action == "snooze" and status in ("active", "acknowledged"):
        return {"status": "snoozed", "snoozed_until": now + timedelta(minutes=minutes)}
    raise TransitionError(f"Action impossible : l'alerte est déjà « {status} »")


def ensure_indexes(db):
    db["alert_rules"].create_index("rule_id", unique=True)
    db["alerts"].create_index("alert_id", unique=True)
    db["alerts"].create_index([("rule_id", 1), ("status", 1)])
    db["alerts"].create_index([("triggered_at", -1)])