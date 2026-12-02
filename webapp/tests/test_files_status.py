"""Suivi de l'indexation : le statut d'un fichier dépend du nombre de logs trouvés dans Elasticsearch."""
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from routes import files


def doc(status="queued", rows=100, age_minutes=0):
    return {"file_id": "f1", "status": status, "rows_validated": rows,
            "uploaded_at": datetime.now(timezone.utc) - timedelta(minutes=age_minutes)}


@pytest.fixture
def es(monkeypatch):
    es = MagicMock()
    monkeypatch.setattr(files, "get_es", lambda: es)
    return es


def test_tous_les_logs_indexes(mongo, es):
    es.count.return_value = {"count": 100}
    result = files.refresh_status(doc(rows=100))
    assert result["status"] == "indexed"
    assert result["logs_count"] == 100


def test_indexation_partielle(mongo, es):
    es.count.return_value = {"count": 40}
    result = files.refresh_status(doc(rows=100))
    assert result["status"] == "processing"
    assert result["logs_count"] == 40


def test_aucun_log_mais_delai_non_depasse(mongo, es):
    es.count.return_value = {"count": 0}
    assert files.refresh_status(doc(age_minutes=1))["status"] == "queued"


def test_aucun_log_apres_5_minutes_passe_en_erreur(mongo, es):
    es.count.return_value = {"count": 0}
    result = files.refresh_status(doc(age_minutes=6))
    assert result["status"] == "error"


def test_elasticsearch_indisponible_garde_le_statut(mongo, es):
    es.count.side_effect = ConnectionError("ES down")
    assert files.refresh_status(doc())["status"] == "queued"


def test_statut_final_non_recalcule(mongo, es):
    result = files.refresh_status(doc(status="indexed"))
    assert result["status"] == "indexed"
    es.count.assert_not_called()


def test_fichier_introuvable(client, mongo):
    mongo["files"].find_one.return_value = None
    r = client.get("/api/v1/files/inexistant")
    assert r.status_code == 404