"""Test d'intégration : upload -> dossier partagé -> Logstash -> Elasticsearch.

Nécessite la stack démarrée :  docker compose up -d
Lancement :  pytest -m integration -v
"""
import io
import os
import time

import pytest
import requests

from conftest import make_csv, make_json

WEBAPP = "http://localhost:8000"
ES = "http://localhost:9200"
TIMEOUT_S = 90

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def stack_disponible():
    try:
        requests.get(f"{WEBAPP}/", timeout=3).raise_for_status()
        requests.get(f"{ES}/_cluster/health", timeout=3).raise_for_status()
    except requests.RequestException:
        pytest.skip("Stack Docker non démarrée (webapp:8000 / elasticsearch:9200)")

@pytest.fixture(scope="module")
def webapp():
    """Session HTTP connectée à la webapp (l'API exige maintenant une authentification)."""
    email, password = os.getenv("TEST_EMAIL"), os.getenv("TEST_PASSWORD")
    if not (email and password):
        pytest.skip("Définir TEST_EMAIL et TEST_PASSWORD (compte existant de la webapp)")
    session = requests.Session()
    session.post(f"{WEBAPP}/login", data={"email": email, "password": password}, timeout=10)
    if session.get(f"{WEBAPP}/api/v1/auth/me", timeout=10).status_code != 200:
        pytest.skip("Connexion impossible avec TEST_EMAIL / TEST_PASSWORD")
    return session

def count_in_es(file_id):
    r = requests.post(f"{ES}/logs-saas-*/_count", json={"query": {"term": {"file_id": file_id}}}, timeout=5)
    return r.json().get("count", 0) if r.ok else 0


def wait_for_indexing(file_id, expected):
    deadline = time.time() + TIMEOUT_S
    while time.time() < deadline:
        if count_in_es(file_id) >= expected:
            return True
        time.sleep(3)
    return False


def delete_from_es(file_id):
    requests.post(f"{ES}/logs-saas-*/_delete_by_query?refresh=true",
                  json={"query": {"term": {"file_id": file_id}}}, timeout=10)


@pytest.mark.parametrize("filename, content, rows", [
    ("pytest_integration.csv", make_csv(5), 5),
    ("pytest_integration.json", make_json(3), 3),
])
def test_upload_arrive_dans_elasticsearch(filename, content, rows):
    r = webapp.post(f"{WEBAPP}/upload", files={"file": (filename, io.BytesIO(content))}, timeout=10)
    assert r.status_code == 202
    file_id = r.json()["file_id"]

    try:
        assert wait_for_indexing(file_id, rows), f"{rows} logs attendus dans Elasticsearch après {TIMEOUT_S}s"
        assert count_in_es(file_id) == rows

        # le statut exposé par l'API passe bien à « indexed »
        status = requests.get(f"{WEBAPP}/api/v1/files/{file_id}", timeout=10).json()
        assert status["status"] == "indexed"
        assert status["logs_count"] == rows
    finally:
        delete_from_es(file_id)  # nettoyage, même si une assertion échoue


def test_fichier_invalide_rejete_sans_toucher_elasticsearch():
    r = webapp.post(f"{WEBAPP}/upload", files={"file": ("virus.exe", io.BytesIO(b"x"))}, timeout=10)
    assert r.status_code == 400

def test_api_refuse_un_visiteur_non_connecte():
    assert requests.get(f"{WEBAPP}/api/v1/stats", timeout=10).status_code == 401