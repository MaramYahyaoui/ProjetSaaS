import io
from unittest.mock import MagicMock

import mongomock
import pytest
from cachelib import SimpleCache

import accounts
import alerting
import history

# La webapp crée l'application à l'import : on évite d'attendre MongoDB (3 s de timeout)
history.ensure_indexes = lambda: None
accounts.ensure_indexes = lambda: None
alerting.ensure_indexes = lambda db: None

from app import create_app  # noqa: E402

HEADER = ("timestamp,level,service,endpoint,http_method,status_code,"
          "response_time_ms,client_ip,user_id,feature,query_duration_ms,message")
CSV_ROW = "2026-11-24T10:15:00.000Z,ERROR,auth,/api/v1/login,POST,401,120.5,10.0.0.1,u_0042,login,5.2,Echec de connexion"


def make_csv(rows=1):
    return "\n".join([HEADER] + [CSV_ROW] * rows).encode("utf-8")


def make_json(rows=1):
    line = '{"timestamp": "2026-11-24T10:15:00.000Z", "level": "ERROR", "service": "auth", "message": "Echec"}'
    return "\n".join([line] * rows).encode("utf-8")


def make_txt(rows=1):
    line = "2026-11-24T10:15:00.000Z ERROR auth Echec de connexion pour u_0042"
    return "\n".join([line] * rows).encode("utf-8")


def as_upload(content, filename):
    return {"file": (io.BytesIO(content), filename)}


def _test_config(tmp_path, **extra):
    config = {"TESTING": True, "UPLOAD_DIR": str(tmp_path), "SECRET_KEY": "test",
              "SESSION_TYPE": "cachelib", "SESSION_CACHELIB": SimpleCache(),
              "RATELIMIT_ENABLED": False}
    config.update(extra)
    return config


def _logged_in_client(tmp_path, monkeypatch, role, **extra):
    fake = accounts.User({"_id": "0" * 24, "email": f"{role}@test.io", "name": role.title(),
                          "role": role, "active": True})
    monkeypatch.setattr("accounts.get_user", lambda user_id: fake)
    client = create_app(_test_config(tmp_path, **extra)).test_client()
    with client.session_transaction() as sess:
        sess["_user_id"] = fake.id
        sess["_fresh"] = True
    return client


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
def users_db(monkeypatch):
    """Vraie collection « users » en mémoire (mongomock)."""
    db = mongomock.MongoClient()["test"]
    monkeypatch.setattr("accounts.get_mongo", lambda: db)
    return db


@pytest.fixture
def client(tmp_path, monkeypatch):
    """Client connecté en administrateur (les tests existants restent valables)."""
    return _logged_in_client(tmp_path, monkeypatch, "admin")


@pytest.fixture
def user_client(tmp_path, monkeypatch):
    return _logged_in_client(tmp_path, monkeypatch, "user")


@pytest.fixture
def anon_client(tmp_path, users_db):
    return create_app(_test_config(tmp_path)).test_client()


class FakeRedis:
    """Redis minimal en mémoire pour tester la limitation de débit."""

    def __init__(self):
        self.data, self.ttls = {}, {}

    def incr(self, key):
        self.data[key] = int(self.data.get(key, 0)) + 1
        return self.data[key]

    def ttl(self, key):
        return self.ttls.get(key, -1) if key in self.data else -2

    def expire(self, key, seconds):
        self.ttls[key] = seconds

    def get(self, key):
        value = self.data.get(key)
        return None if value is None else str(value).encode()

    def delete(self, key):
        self.data.pop(key, None)
        self.ttls.pop(key, None)


@pytest.fixture
def fake_redis(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr("ratelimit.get_redis", lambda: fake)
    return fake


@pytest.fixture
def rl_anon_client(tmp_path, users_db, fake_redis):
    """Client non connecté, limitation active (3 échecs de connexion maximum)."""
    return create_app(_test_config(tmp_path, RATELIMIT_ENABLED=True, LOGIN_MAX_ATTEMPTS=3)).test_client()


@pytest.fixture
def rl_client(tmp_path, monkeypatch, fake_redis):
    """Client admin connecté, limitation active (5 requêtes API par minute)."""
    return _logged_in_client(tmp_path, monkeypatch, "admin", RATELIMIT_ENABLED=True, RATE_LIMIT_API_PER_MIN=5)