from datetime import datetime, timedelta, timezone

from elasticsearch import BadRequestError
from flask import Blueprint, jsonify, request

import alerting
from alerting import RuleError, TransitionError
from live import publish_alert
from services import get_es, get_mongo

bp = Blueprint("alerts", __name__)


# ---------------------------------------------------------------- utilitaires

def _error(message, status):
    return jsonify({"error": message}), status


def _serialize(doc):
    doc = dict(doc)
    doc.pop("_id", None)
    for key, value in doc.items():
        if isinstance(value, datetime):
            doc[key] = alerting.aware(value).isoformat()
    if "comments" in doc:
        doc["comments"] = [{**c, "created_at": alerting.aware(c["created_at"]).isoformat()} for c in doc["comments"]]
    return doc


def _page():
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 20, type=int), 1), 100)
    return page, per_page


def _body():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _es_failure(exc):
    if isinstance(exc, BadRequestError):
        return _error("Règle rejetée par Elasticsearch (expression régulière ou requête invalide)", 400)
    return jsonify({"error": "Elasticsearch indisponible", "detail": type(exc).__name__}), 503


# ---------------------------------------------------------------- règles d'alerte

@bp.get("/api/v1/alerts/rules")
def list_rules():
    query = {}
    if request.args.get("enabled") in ("true", "false"):
        query["enabled"] = request.args["enabled"] == "true"
    severity = request.args.get("severity")
    if severity:
        if severity not in alerting.SEVERITIES:
            return _error("severity invalide : " + ", ".join(alerting.SEVERITIES), 400)
        query["severity"] = severity
    page, per_page = _page()
    col = get_mongo()["alert_rules"]
    cursor = col.find(query).sort("created_at", -1).skip((page - 1) * per_page).limit(per_page)
    return jsonify({"items": [_serialize(d) for d in cursor], "total": col.count_documents(query),
                    "page": page, "per_page": per_page})


@bp.post("/api/v1/alerts/rules")
def create_rule():
    try:
        rule = alerting.validate_rule(request.get_json(silent=True))
    except RuleError as exc:
        return _error(str(exc), 400)
    now = datetime.now(timezone.utc)
    rule.update(rule_id=alerting.new_id("r"), created_at=now, updated_at=now,
                last_evaluated_at=None, last_triggered_at=None)
    get_mongo()["alert_rules"].insert_one(rule)
    return jsonify(_serialize(rule)), 201


@bp.post("/api/v1/alerts/rules/test")
def test_rule():
    """Teste une règle avant de l'enregistrer : elle est évaluée sur les logs réels, rien n'est créé."""
    try:
        rule = alerting.validate_rule(request.get_json(silent=True))
    except RuleError as exc:
        return _error(str(exc), 400)
    try:
        evaluation = alerting.evaluate_rule(rule, get_es())
    except Exception as exc:
        return _es_failure(exc)
    return jsonify({"rule": rule, "evaluation": evaluation})


@bp.get("/api/v1/alerts/rules/<rule_id>")
def get_rule(rule_id):
    rule = get_mongo()["alert_rules"].find_one({"rule_id": rule_id})
    if not rule:
        return _error("Règle introuvable", 404)
    return jsonify(_serialize(rule))


@bp.put("/api/v1/alerts/rules/<rule_id>")
def update_rule(rule_id):
    col = get_mongo()["alert_rules"]
    existing = col.find_one({"rule_id": rule_id})
    if not existing:
        return _error("Règle introuvable", 404)
    changes = request.get_json(silent=True)
    if not isinstance(changes, dict):
        return _error("Corps JSON attendu", 400)
    merged = {key: existing[key] for key in alerting.RULE_FIELDS if key in existing}
    merged.update(changes)
    try:
        rule = alerting.validate_rule(merged)
    except RuleError as exc:
        return _error(str(exc), 400)
    rule["updated_at"] = datetime.now(timezone.utc)
    col.update_one({"rule_id": rule_id}, {"$set": rule})
    return jsonify(_serialize(col.find_one({"rule_id": rule_id})))


@bp.delete("/api/v1/alerts/rules/<rule_id>")
def delete_rule(rule_id):
    if get_mongo()["alert_rules"].delete_one({"rule_id": rule_id}).deleted_count == 0:
        return _error("Règle introuvable", 404)
    return jsonify({"deleted": rule_id})


@bp.post("/api/v1/alerts/rules/<rule_id>/evaluate")
def evaluate_saved_rule(rule_id):
    """Exécute la règle maintenant et crée l'alerte si elle se déclenche (ce que fera le worker)."""
    db = get_mongo()
    rule = db["alert_rules"].find_one({"rule_id": rule_id})
    if not rule:
        return _error("Règle introuvable", 404)
    dry_run = request.args.get("dry_run", "").lower() in ("1", "true")
    try:
        outcome = alerting.run_rule(rule, get_es(), db, dry_run=dry_run, notify=publish_alert)
    except Exception as exc:
        return _es_failure(exc)
    alert = _serialize(outcome["alert"]) if outcome["alert"] else None
    return jsonify({"evaluation": outcome["evaluation"], "alert": alert, "skipped": outcome["skipped"]}), \
        (201 if alert else 200)


# ---------------------------------------------------------------- alertes (incidents)

def _parse_day(value, name):
    try:
        return datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        raise ValueError(f"{name} invalide : format attendu AAAA-MM-JJ")


@bp.get("/api/v1/alerts")
def list_alerts():
    db = get_mongo()
    alerting.reactivate_expired_snoozes(db)
    query = {}
    status = request.args.get("status")
    if status:
        if status not in alerting.ALERT_STATUSES:
            return _error("status invalide : " + ", ".join(alerting.ALERT_STATUSES), 400)
        query["status"] = status
    severity = request.args.get("severity")
    if severity:
        if severity not in alerting.SEVERITIES:
            return _error("severity invalide : " + ", ".join(alerting.SEVERITIES), 400)
        query["severity"] = severity
    if request.args.get("rule_id"):
        query["rule_id"] = request.args["rule_id"]
    try:
        period = {}
        if request.args.get("date_from"):
            period["$gte"] = _parse_day(request.args["date_from"], "date_from")
        if request.args.get("date_to"):
            period["$lt"] = _parse_day(request.args["date_to"], "date_to") + timedelta(days=1)
    except ValueError as exc:
        return _error(str(exc), 400)
    if period:
        query["triggered_at"] = period
    page, per_page = _page()
    col = db["alerts"]
    cursor = col.find(query).sort("triggered_at", -1).skip((page - 1) * per_page).limit(per_page)
    return jsonify({"items": [_serialize(d) for d in cursor], "total": col.count_documents(query),
                    "page": page, "per_page": per_page})


@bp.get("/api/v1/alerts/stats")
def alert_stats():
    db = get_mongo()
    alerting.reactivate_expired_snoozes(db)
    days = min(max(request.args.get("days", 30, type=int), 1), 365)
    since = datetime.now(timezone.utc) - timedelta(days=days)
    col = db["alerts"]
    match = {"$match": {"triggered_at": {"$gte": since}}}

    def grouped(field):
        return {row["_id"]: row["count"] for row in col.aggregate([match, {"$group": {"_id": field, "count": {"$sum": 1}}}])}

    per_day = [{"date": row["_id"], "count": row["count"]} for row in col.aggregate([
        match, {"$group": {"_id": {"$dateToString": {"format": "%Y-%m-%d", "date": "$triggered_at"}}, "count": {"$sum": 1}}},
        {"$sort": {"_id": 1}}])]
    top_rules = [{"rule_id": row["_id"], "rule_name": row["rule_name"], "count": row["count"]} for row in col.aggregate([
        match, {"$group": {"_id": "$rule_id", "rule_name": {"$first": "$rule_name"}, "count": {"$sum": 1}}},
        {"$sort": {"count": -1}}, {"$limit": 10}])]
    mttr = list(col.aggregate([
        {"$match": {"triggered_at": {"$gte": since}, "status": "resolved", "resolved_at": {"$ne": None}}},
        {"$group": {"_id": None, "avg_ms": {"$avg": {"$subtract": ["$resolved_at", "$triggered_at"]}}, "count": {"$sum": 1}}}]))
    return jsonify({
        "period_days": days,
        "total": col.count_documents({"triggered_at": {"$gte": since}}),
        "active": col.count_documents({"status": "active"}),
        "by_status": grouped("$status"),
        "by_severity": grouped("$severity"),
        "per_day": per_day,
        "top_rules": top_rules,
        "resolved_count": mttr[0]["count"] if mttr else 0,
        "mttr_minutes": round(mttr[0]["avg_ms"] / 60000, 1) if mttr and mttr[0]["avg_ms"] is not None else None,
    })


@bp.get("/api/v1/alerts/<alert_id>")
def get_alert(alert_id):
    db = get_mongo()
    alerting.reactivate_expired_snoozes(db)
    alert = db["alerts"].find_one({"alert_id": alert_id})
    if not alert:
        return _error("Alerte introuvable", 404)
    return jsonify(_serialize(alert))


def _act(alert_id, action):
    db = get_mongo()
    alerting.reactivate_expired_snoozes(db)
    alert = db["alerts"].find_one({"alert_id": alert_id})
    if not alert:
        return _error("Alerte introuvable", 404)
    body = _body()
    minutes = None
    if action == "snooze":
        minutes = body.get("minutes")
        if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= 10080:
            return _error("minutes requis : entier entre 1 et 10080 (7 jours)", 400)
    by = body.get("by")
    if by is not None and (not isinstance(by, str) or len(by) > 50):
        return _error("by invalide : texte de 50 caractères maximum", 400)
    try:
        changes = alerting.transition(alert, action, datetime.now(timezone.utc), by=by, minutes=minutes)
    except TransitionError as exc:
        return _error(str(exc), 409)
    db["alerts"].update_one({"alert_id": alert_id}, {"$set": changes})
    return jsonify(_serialize(db["alerts"].find_one({"alert_id": alert_id})))


@bp.post("/api/v1/alerts/<alert_id>/acknowledge")
def acknowledge_alert(alert_id):
    return _act(alert_id, "acknowledge")


@bp.post("/api/v1/alerts/<alert_id>/resolve")
def resolve_alert(alert_id):
    return _act(alert_id, "resolve")


@bp.post("/api/v1/alerts/<alert_id>/snooze")
def snooze_alert(alert_id):
    return _act(alert_id, "snooze")


@bp.post("/api/v1/alerts/<alert_id>/comments")
def comment_alert(alert_id):
    body = _body()
    text, author = body.get("text"), body.get("author")
    if not isinstance(text, str) or not text.strip() or len(text) > 1000:
        return _error("text requis : texte de 1000 caractères maximum", 400)
    if author is not None and (not isinstance(author, str) or len(author) > 50):
        return _error("author invalide : texte de 50 caractères maximum", 400)
    comment = {"text": text.strip(), "author": author, "created_at": datetime.now(timezone.utc)}
    result = get_mongo()["alerts"].update_one({"alert_id": alert_id}, {"$push": {"comments": comment}})
    if result.matched_count == 0:
        return _error("Alerte introuvable", 404)
    return jsonify({**comment, "created_at": comment["created_at"].isoformat()}), 201