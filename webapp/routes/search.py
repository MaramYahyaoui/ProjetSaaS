from datetime import datetime

from flask import Blueprint, jsonify, request

from cache import SEARCH_TTL, get_cached, make_key, set_cached
from history import extract_search, record_search
from services import get_es

bp = Blueprint("search", __name__)

LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
STATUS_CLASSES = {"2xx": (200, 300), "3xx": (300, 400), "4xx": (400, 500), "5xx": (500, 600)}
SORT_FIELDS = {"date": "@timestamp", "level": "level", "service": "service"}
SOURCE_FIELDS = ["@timestamp", "level", "service", "endpoint", "http_method", "status_code",
                 "response_time_ms", "user_id", "feature", "message", "file_id"]
# Champs parcourus par la recherche globale
GLOBAL_FIELDS = ["message", "service", "level", "endpoint", "http_method", "status_code",
                 "user_id", "client_ip", "feature"]
MAX_WINDOW = 10000  # limite d'Elasticsearch pour from + size
# Chemins dont les recherches sont enregistrées dans l'historique MongoDB
HISTORY_PATHS = {"/search", "/api/v1/search", "/api/v1/search/global", "/api/v1/search/filter"}
# scope -> (texte libre utilisé, filtres utilisés)
SCOPES = {"combined": (True, True), "global": (True, False), "filter": (False, True)}


def _parse_date(value, name):
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{name} invalide : format attendu AAAA-MM-JJ")
    return value


def _parse_number(value, name, cast):
    try:
        return cast(value)
    except ValueError:
        raise ValueError(f"{name} invalide : un nombre est attendu")


def _split(value):
    return [v.strip() for v in value.split(",") if v.strip()]


def global_clause(q):
    """Recherche globale : le texte est cherché dans tous les champs utiles du log.

    Les champs de type keyword (level, service…) sont sensibles à la casse : on essaie donc
    le texte tel quel, en majuscules et en minuscules.
    """
    variants = []
    for text in (q, q.upper(), q.lower()):
        if text not in variants:
            variants.append(text)
    return {"bool": {"should": [{"simple_query_string": {"query": text, "fields": GLOBAL_FIELDS,
                                                         "default_operator": "and", "lenient": True}}
                                for text in variants],
                     "minimum_should_match": 1}}


def build_query(args, use_text=True, use_filters=True):
    must, filters = [], []
    if use_text:
        q = args.get("q", "").strip()
        if q:
            must.append(global_clause(q))

    if use_filters:
        levels = [value.upper() for value in _split(args.get("level", ""))]
        if any(value not in LEVELS for value in levels):
            raise ValueError("level invalide : " + ", ".join(sorted(LEVELS)))
        if levels:
            filters.append({"terms": {"level": levels}})

        services = _split(args.get("service", ""))
        if services:
            filters.append({"terms": {"service": services}})

        for field in ("endpoint", "user_id", "client_ip"):
            value = args.get(field, "").strip()
            if value:
                filters.append({"match_phrase": {field: value}})

        method = args.get("http_method", "").strip().upper()
        if method:
            if method not in HTTP_METHODS:
                raise ValueError("http_method invalide : " + ", ".join(sorted(HTTP_METHODS)))
            filters.append({"match_phrase": {"http_method": method}})

        status = args.get("status_code", "").strip()
        if status:
            filters.append({"term": {"status_code": _parse_number(status, "status_code", int)}})

        status_class = args.get("status_class", "").strip().lower()
        if status_class:
            if status_class not in STATUS_CLASSES:
                raise ValueError("status_class invalide : " + ", ".join(sorted(STATUS_CLASSES)))
            low, high = STATUS_CLASSES[status_class]
            filters.append({"range": {"status_code": {"gte": low, "lt": high}}})

        response_range = {}
        min_ms = args.get("min_response_ms", "").strip()
        max_ms = args.get("max_response_ms", "").strip()
        if min_ms:
            response_range["gte"] = _parse_number(min_ms, "min_response_ms", float)
        if max_ms:
            response_range["lte"] = _parse_number(max_ms, "max_response_ms", float)
        if len(response_range) == 2 and response_range["gte"] > response_range["lte"]:
            raise ValueError("min_response_ms doit être inférieur ou égal à max_response_ms")
        if response_range:
            filters.append({"range": {"response_time_ms": response_range}})

        date_range = {}
        date_from = args.get("date_from", "").strip()
        date_to = args.get("date_to", "").strip()
        if date_from:
            date_range["gte"] = _parse_date(date_from, "date_from") + "||/d"
        if date_to:
            date_range["lte"] = _parse_date(date_to, "date_to") + "||/d"
        if date_from and date_to and date_from > date_to:
            raise ValueError("date_from doit être antérieure ou égale à date_to")
        if date_range:
            date_range["format"] = "yyyy-MM-dd"
            filters.append({"range": {"@timestamp": date_range}})

    if not must and not filters:
        return {"match_all": {}}
    return {"bool": {"must": must, "filter": filters}}


def _run_search(scope):
    use_text, use_filters = SCOPES[scope]
    if scope == "global" and not request.args.get("q", "").strip():
        return jsonify({"error": "Paramètre q requis pour la recherche globale"}), 400
    try:
        query = build_query(request.args, use_text, use_filters)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    page = max(request.args.get("page", 1, type=int), 1)
    per_page = min(max(request.args.get("per_page", 50, type=int), 1), 100)
    if page * per_page > MAX_WINDOW:
        return jsonify({"error": "Pagination limitée aux 10 000 premiers résultats : affinez votre recherche"}), 400

    sort_key = request.args.get("sort", "date")
    if sort_key not in SORT_FIELDS:
        return jsonify({"error": "sort invalide : " + ", ".join(SORT_FIELDS)}), 400
    order = "asc" if request.args.get("order", "desc") == "asc" else "desc"
    field = SORT_FIELDS[sort_key]
    sort = [{field: {"order": order}}]
    if field != "@timestamp":
        sort.append({"@timestamp": {"order": "desc"}})

    cache_key = make_key(request.args, scope)
    payload = get_cached(cache_key)
    cached = payload is not None
    if not cached:
        try:
            res = get_es().search(index="logs-saas-*", query=query, sort=sort, from_=(page - 1) * per_page,
                                  size=per_page, track_total_hits=True, source_includes=SOURCE_FIELDS)
        except Exception as exc:
            return jsonify({"error": "Recherche impossible", "detail": type(exc).__name__}), 503
        items = []
        for hit in res["hits"]["hits"]:
            source = hit["_source"]
            source["timestamp"] = source.pop("@timestamp", None)
            items.append({"id": hit["_id"], **source})
        payload = {"total": res["hits"]["total"]["value"], "page": page, "per_page": per_page, "items": items}
        set_cached(cache_key, payload, SEARCH_TTL)

    if page == 1 and request.path in HISTORY_PATHS:
        try:
            query_text, filters = extract_search(request.args, scope)
            record_search(query_text, filters, payload["total"], search_type=scope)
        except Exception:
            pass  # l'historique ne doit jamais bloquer une recherche

    return jsonify({**payload, "scope": scope, "cached": cached})


@bp.get("/search")
@bp.get("/api/v1/logs")
@bp.get("/api/v1/search")
def search():
    """Recherche combinée : texte libre + filtres."""
    return _run_search("combined")


@bp.get("/api/v1/search/global")
def search_global():
    """Recherche globale : un seul texte, cherché dans tous les champs."""
    return _run_search("global")


@bp.get("/api/v1/search/filter")
def search_filter():
    """Recherche par filtres : niveau, service, endpoint, code HTTP, temps de réponse, dates…"""
    return _run_search("filter")