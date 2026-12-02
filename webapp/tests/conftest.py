import io
from unittest.mock import MagicMock

import pytest

import history

# La webapp crée l'application à l'import : on évite d'attendre MongoDB (3 s de timeout)
history.ensure_indexes = lambda: None

from app import create_app  # noqa: E402

HEADER = ("timestamp,level,service,endpoint,http_method,status_code,"
          "response_time_ms,client_ip,user_id,feature,query_duration_ms,message")
CSV_ROW = "2026-11-24T10:15:00.000Z,ERROR,auth,/api/v1/login,POST,401,120.5,10.0.0.1,u_0042,login,5.2,Echec de connexion"


def make_csv(rows=1):
    return "\n".join([HEADER] + [CSV_ROW] * rows).encode("utf-8")


def make_json(rows=1):
    line = '{"timestamp": "2026-11-24T10:15:00.000Z", "level": "ERROR", "service": "auth", "message": "Echec"}'
    return "\n".join([line] * rows).encode("utf-8")


def as_upload(content, filename):
    return {"file": (io.BytesIO(content), filename)}


@pytest.fixture
def mongo(monkeypatch):
    """Faux MongoDB : db['files'] et db['searches'] sont des MagicMock."""
    collections = {}
    db = MagicMock()
    db.__getitem__.side_effect = lambda name: collections.setdefault(name, MagicMock())
    monkeypatch.setattr("routes.upload.get_mongo", lambda: db)
    monkeypatch.setattr("routes.files.get_mongo", lambda: db)
    return db


@pytest.fixture
def client(tmp_path):
    app = create_app()
    app.config.update(TESTING=True, UPLOAD_DIR=str(tmp_path))
    return app.test_client()