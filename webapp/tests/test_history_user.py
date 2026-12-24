from datetime import datetime, timezone

import mongomock
import pytest

import history

ME = "0" * 24  # identifiant de l'utilisateur de test connecté


@pytest.fixture
def searches_db(monkeypatch):
    db = mongomock.MongoClient()["test"]
    monkeypatch.setattr("history.get_mongo", lambda: db)
    monkeypatch.setattr("routes.searches.get_mongo", lambda: db)
    return db


def add(db, user_id, query):
    return db["searches"].insert_one({"user_id": user_id, "type": "combined", "query": query, "filters": {},
                                      "results_count": 1, "executed_at": datetime.now(timezone.utc)}).inserted_id


def test_record_search_associe_l_utilisateur(searches_db):
    history.record_search("timeout", {}, 12, user_id="u1")
    doc = searches_db["searches"].find_one()
    assert doc["user_id"] == "u1"


def test_doublon_deduplique_par_utilisateur(searches_db):
    history.record_search("timeout", {}, 12, user_id="u1")
    history.record_search("timeout", {}, 12, user_id="u2")  # autre utilisateur : une ligne de plus
    history.record_search("timeout", {}, 13, user_id="u1")  # même utilisateur : mise à jour
    assert searches_db["searches"].count_documents({}) == 2


def test_chacun_ne_voit_que_son_historique(client, searches_db):
    add(searches_db, ME, "ma recherche")
    add(searches_db, "autre", "recherche d'un autre")
    body = client.get("/api/v1/searches").get_json()
    assert body["total"] == 1
    assert body["items"][0]["query"] == "ma recherche"


def test_on_ne_supprime_pas_la_recherche_d_un_autre(client, searches_db):
    other = add(searches_db, "autre", "privée")
    assert client.delete(f"/api/v1/searches/{other}").status_code == 404
    assert searches_db["searches"].count_documents({}) == 1


def test_effacer_l_historique_ne_touche_que_le_sien(client, searches_db):
    add(searches_db, ME, "a")
    add(searches_db, ME, "b")
    add(searches_db, "autre", "c")
    assert client.delete("/api/v1/searches").get_json() == {"deleted": 2}
    assert searches_db["searches"].count_documents({"user_id": "autre"}) == 1