import os
import re

from conftest import as_upload, make_csv, make_json, make_txt


def post(client, content, filename, url="/upload"):
    return client.post(url, data=as_upload(content, filename), content_type="multipart/form-data")


def test_upload_csv_accepte(client, mongo, tmp_path):
    r = post(client, make_csv(3), "logs.csv")
    body = r.get_json()

    assert r.status_code == 202
    assert body["status"] == "queued"
    assert body["rows"] == 3
    assert re.fullmatch(r"f\d{14}[0-9a-f]{4}", body["file_id"])
    # le fichier est bien déposé dans le dossier surveillé par Logstash, sans résidu .part
    files = os.listdir(tmp_path)
    assert files == [f"{body['file_id']}__logs.csv"]


def test_upload_enregistre_le_fichier_dans_mongo(client, mongo):
    post(client, make_json(2), "logs.json")

    doc = mongo["files"].insert_one.call_args.args[0]
    assert doc["status"] == "queued"
    assert doc["type"] == "json"
    assert doc["rows_validated"] == 2
    assert doc["logs_count"] is None


def test_upload_sans_fichier(client, mongo):
    r = client.post("/upload", data={}, content_type="multipart/form-data")
    assert r.status_code == 400
    assert "Aucun fichier" in r.get_json()["error"]


def test_upload_format_invalide(client, mongo, tmp_path):
    r = post(client, b"contenu", "virus.exe")
    assert r.status_code == 400
    assert os.listdir(tmp_path) == []  # rien n'est écrit sur le disque
    mongo["files"].insert_one.assert_not_called()


def test_upload_structure_invalide(client, mongo, tmp_path):
    r = post(client, b"colonne_inconnue\nabc", "logs.csv")
    assert r.status_code == 400
    assert "En-tête CSV invalide" in r.get_json()["error"]
    assert os.listdir(tmp_path) == []


def test_upload_fichier_trop_gros(client, mongo):
    client.application.config["MAX_CONTENT_LENGTH"] = 1024  # limite abaissée pour le test
    r = post(client, make_csv(50), "logs.csv")
    assert r.status_code == 413
    assert "trop volumineux" in r.get_json()["error"]


def test_nom_de_fichier_dangereux_est_nettoye(client, mongo, tmp_path):
    r = post(client, make_csv(1), "../../etc/passwd.csv")
    assert r.status_code == 202
    assert os.listdir(tmp_path)[0].endswith("__etc_passwd.csv")


def test_preview_ne_sauvegarde_rien(client, mongo, tmp_path):
    r = post(client, make_csv(15), "logs.csv", url="/upload/preview")
    body = r.get_json()
    assert r.status_code == 200
    assert body["rows"] == 15
    assert len(body["preview"]) == 10
    assert os.listdir(tmp_path) == []
    mongo["files"].insert_one.assert_not_called()
    
def test_upload_txt_accepte(client, mongo, tmp_path):
    r = post(client, make_txt(4), "slow_sql.txt")
    body = r.get_json()
    assert r.status_code == 202
    assert body["rows"] == 4
    assert os.listdir(tmp_path) == [f"{body['file_id']}__slow_sql.txt"]
    assert mongo["files"].insert_one.call_args.args[0]["type"] == "txt"

def test_upload_associe_le_fichier_a_l_utilisateur(client, mongo):
    post(client, make_csv(1), "logs.csv")
    doc = mongo["files"].insert_one.call_args.args[0]
    assert doc["uploaded_by"] == "0" * 24
    assert doc["uploaded_by_email"] == "admin@test.io"