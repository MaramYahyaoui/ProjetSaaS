import csv
import json
import re

EXPECTED_COLUMNS = ["timestamp", "level", "service", "endpoint", "http_method", "status_code",
                    "response_time_ms", "client_ip", "user_id", "feature", "query_duration_ms", "message"]
REQUIRED_JSON_FIELDS = {"timestamp", "level", "service"}
ALLOWED_TYPES = {"csv", "json", "txt"}
PREVIEW_LINES = 10
TXT_FIELDS = ("timestamp", "level", "service", "message")
TXT_FORMAT = "AAAA-MM-JJThh:mm:ss[.mmm][Z] NIVEAU service message"
TXT_LINE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)"
                      r" (DEBUG|INFO|WARNING|ERROR|CRITICAL) (\S+) (.+)$")


class ValidationError(Exception):
    """Fichier refusé : le message est affiché tel quel à l'utilisateur."""


def file_extension(filename):
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


def _lines(stream):
    for raw in stream:
        yield raw.decode("utf-8-sig")


def _validate_csv(stream):
    reader = csv.reader(_lines(stream))
    try:
        header = next(reader)
    except StopIteration:
        raise ValidationError("Le fichier CSV est vide")
    if header != EXPECTED_COLUMNS:
        raise ValidationError("En-tête CSV invalide. Colonnes attendues : " + ", ".join(EXPECTED_COLUMNS))
    preview, count = [], 0
    for line_no, row in enumerate(reader, start=2):
        if len(row) != len(EXPECTED_COLUMNS):
            raise ValidationError(f"Ligne {line_no} : {len(row)} colonnes au lieu de {len(EXPECTED_COLUMNS)}")
        count += 1
        if count <= PREVIEW_LINES:
            preview.append(dict(zip(EXPECTED_COLUMNS, row)))
    if count == 0:
        raise ValidationError("Le fichier CSV ne contient aucune ligne de données")
    return count, preview


def _validate_json(stream):
    preview, count = [], 0
    for line_no, line in enumerate(_lines(stream), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            raise ValidationError(f"Ligne {line_no} : JSON invalide (un objet JSON par ligne est attendu)")
        if not isinstance(obj, dict):
            raise ValidationError(f"Ligne {line_no} : un objet JSON est attendu")
        missing = REQUIRED_JSON_FIELDS - obj.keys()
        if missing:
            raise ValidationError(f"Ligne {line_no} : champs manquants : " + ", ".join(sorted(missing)))
        count += 1
        if count <= PREVIEW_LINES:
            preview.append(obj)
    if count == 0:
        raise ValidationError("Le fichier JSON ne contient aucune ligne")
    return count, preview


def _validate_txt(stream):
    preview, count = [], 0
    for line_no, line in enumerate(_lines(stream), start=1):
        line = line.rstrip("\r\n")
        if not line.strip():
            continue
        match = TXT_LINE.match(line)
        if not match:
            raise ValidationError(f"Ligne {line_no} : format TXT invalide. Format attendu : {TXT_FORMAT}")
        count += 1
        if count <= PREVIEW_LINES:
            preview.append(dict(zip(TXT_FIELDS, match.groups())))
    if count == 0:
        raise ValidationError("Le fichier TXT ne contient aucune ligne")
    return count, preview


VALIDATORS = {"csv": _validate_csv, "json": _validate_json, "txt": _validate_txt}


def validate(filename, stream):
    """Retourne (type, nombre de lignes, aperçu) ou lève ValidationError."""
    file_type = file_extension(filename)
    if file_type not in ALLOWED_TYPES:
        raise ValidationError("Format non supporté : utilisez un fichier .csv, .json ou .txt")
    try:
        count, preview = VALIDATORS[file_type](stream)
    except UnicodeDecodeError:
        raise ValidationError("Le fichier doit être encodé en UTF-8")
    return file_type, count, preview