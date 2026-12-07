from unittest.mock import MagicMock

from routes import api


def test_liste_des_services(client, monkeypatch):
    es = MagicMock()
    es.search.return_value = {"aggregations": {"services": {"buckets": [{"key": "web"}, {"key": "auth"}]}}}
    monkeypatch.setattr(api, "get_es", lambda: es)
    monkeypatch.setattr(api, "get_cached", lambda key: None)
    monkeypatch.setattr(api, "set_cached", lambda *args: None)

    r = client.get("/api/v1/services")
    assert r.status_code == 200
    assert r.get_json() == {"items": ["auth", "web"]}  # triés par ordre alphabétique


def test_services_elasticsearch_indisponible(client, monkeypatch):
    es = MagicMock()
    es.search.side_effect = ConnectionError()
    monkeypatch.setattr(api, "get_es", lambda: es)
    monkeypatch.setattr(api, "get_cached", lambda key: None)

    r = client.get("/api/v1/services")
    assert r.status_code == 503