from datetime import datetime, timezone

from services import get_mongo

FILTER_KEYS = ("level", "service", "endpoint", "http_method", "status_code", "status_class",
               "user_id", "client_ip", "min_response_ms", "max_response_ms", "date_from", "date_to")
UPPER_KEYS = ("level", "http_method")


def extract_search(args, scope="combined"):
    """Retourne (texte, filtres) d'une requête, sans les valeurs vides.

    scope : "global" (texte seul), "filter" (filtres seuls) ou "combined" (les deux).
    """
    query = args.get("q", "").strip() if scope != "filter" else ""
    filters = {}
    if scope != "global":
        for key in FILTER_KEYS:
            value = args.get(key, "").strip()
            if value:
                filters[key] = value.upper() if key in UPPER_KEYS else value
    return query, filters


def record_search(query, filters, results_count, user_id=None, search_type="combined"):
    if not query and not filters:
        return
    col = get_mongo()["searches"]
    now = datetime.now(timezone.utc)
    last = col.find_one({"user_id": user_id}, sort=[("executed_at", -1)])
    if (last and last["query"] == query and last["filters"] == filters
            and last.get("type", "combined") == search_type):
        col.update_one({"_id": last["_id"]}, {"$set": {"executed_at": now, "results_count": results_count}})
    else:
        col.insert_one({"user_id": user_id, "type": search_type, "query": query, "filters": filters,
                        "results_count": results_count, "executed_at": now})


def ensure_indexes():
    get_mongo()["searches"].create_index([("user_id", 1), ("executed_at", -1)])