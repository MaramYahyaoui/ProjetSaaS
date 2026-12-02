import io

import pytest

from conftest import HEADER, make_csv, make_json
from validation import ValidationError, file_extension, validate


def run(filename, content):
    return validate(filename, io.BytesIO(content))


def test_file_extension():
    assert file_extension("logs.CSV") == "csv"
    assert file_extension("sans_extension") == ""


def test_csv_valide():
    file_type, count, preview = run("logs.csv", make_csv(3))
    assert file_type == "csv"
    assert count == 3
    assert preview[0]["level"] == "ERROR"


def test_csv_apercu_limite_a_10_lignes():
    _, count, preview = run("logs.csv", make_csv(25))
    assert count == 25
    assert len(preview) == 10


def test_json_valide():
    file_type, count, _ = run("logs.json", make_json(2))
    assert (file_type, count) == ("json", 2)


@pytest.mark.parametrize("filename", ["virus.exe", "notes.txt", "logs"])
def test_format_non_supporte(filename):
    with pytest.raises(ValidationError, match="Format non supporté"):
        run(filename, b"contenu")


def test_csv_vide():
    with pytest.raises(ValidationError, match="vide"):
        run("logs.csv", b"")


def test_csv_entete_invalide():
    with pytest.raises(ValidationError, match="En-tête CSV invalide"):
        run("logs.csv", b"colonne_inconnue\nabc")


def test_csv_sans_donnees():
    with pytest.raises(ValidationError, match="aucune ligne de données"):
        run("logs.csv", HEADER.encode())


def test_csv_mauvais_nombre_de_colonnes():
    content = HEADER.encode() + b"\n2026-11-24T10:15:00Z,ERROR,auth"
    with pytest.raises(ValidationError, match="Ligne 2 : 3 colonnes au lieu de 12"):
        run("logs.csv", content)


def test_json_invalide():
    with pytest.raises(ValidationError, match="JSON invalide"):
        run("logs.json", b"{pas du json")


def test_json_champs_manquants():
    with pytest.raises(ValidationError, match="champs manquants : level, service"):
        run("logs.json", b'{"timestamp": "2026-11-24T10:15:00Z"}')


def test_json_pas_un_objet():
    with pytest.raises(ValidationError, match="un objet JSON est attendu"):
        run("logs.json", b"[1, 2, 3]")


def test_encodage_non_utf8():
    with pytest.raises(ValidationError, match="UTF-8"):
        run("logs.csv", b"\xff\xfe\x00invalide")