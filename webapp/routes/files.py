from datetime import datetime, timedelta, timezone

from flask import Blueprint, jsonify, request

from services import get_es, get_mongo

bp = Blueprint("files", __name__)

INGESTION_TIMEOUT = timedelta(minutes=5)
PENDING = ["queued", "processing"]


def _serialize(doc):
    doc = dict(doc)
    doc.pop("_id", None)
    for key in ("uploaded_at", "indexed_at"):
        if doc.get(key):
            doc[key] = doc[key].isoformat()
    return doc


def refresh_status(doc):
    """Met à jour le statut d'un fichier en comptant ses logs dans Elasticsearch."""
    if doc["status"] not in PENDING:
        return doc
    try:
        count = get_es().count(index="logs-saas-*", query={"term": {"file_id": doc["file_id"]}})["count"]
    except Exception:
        return doc  # Elasticsearch indisponible : on garde le statut actuel
    now = datetime.now(timezone.utc)
    update = None
    if count >= doc["rows_validated"]:
        update = {"status": "indexed", "logs_count": count, "indexed_at": now}
    elif count > 0:
        update = {"status": "processing", "logs_count": count}
    else:
        uploaded_at = doc["uploaded_at"]
        if uploaded_at.tzinfo is None:
            uploaded_at = uploaded_at.replace(tzinfo=timezone.utc)
        if now - uploaded_at > INGESTION_TIMEOUT:
            update = {"status": "error", "error": "Aucun log indexé après 5 minutes"}
    if update:
        get_mongo()["files"].update_one({"file_id": doc["file_id"]}, {"$set": update})
        doc.update(update)
    return doc


@bp.get("/api/v1/files")
def list_files():
    files = get_mongo()["files"]
    for doc in files.find({"status": {"$in": PENDING}}):
        refresh_status(doc)

    status = request.args.get("status")
    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 10, type=int), 1), 100)
    query = {"status": status} if status else {}

    # Filtre par date d'upload : date_from inclus, date_to inclus (jusqu'à la fin de la journée)
    date_range = {}
    for operator, param in (("$gte", "date_from"), ("$lt", "date_to")):
        value = request.args.get(param)
        if not value:
            continue
        try:
            day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return jsonify({"error": f"{param} invalide (format AAAA-MM-JJ)"}), 400
        date_range[operator] = day + timedelta(days=1) if param == "date_to" else day
    if date_range:
        query["uploaded_at"] = date_range

    sort_field = request.args.get("sort", "uploaded_at")
    if sort_field not in ("uploaded_at", "filename", "size_bytes", "logs_count", "status"):
        sort_field = "uploaded_at"
    direction = 1 if request.args.get("order") == "asc" else -1

    total = files.count_documents(query)
    cursor = files.find(query).sort(sort_field, direction).skip((page - 1) * per_page).limit(per_page)
    return jsonify({"items": [_serialize(d) for d in cursor], "total": total, "page": page, "per_page": per_page})

@bp.get("/api/v1/files/<file_id>")
def get_file(file_id):
    doc = get_mongo()["files"].find_one({"file_id": file_id})
    if doc is None:
        return jsonify({"error": "Fichier introuvable"}), 404
    return jsonify(_serialize(refresh_status(doc)))