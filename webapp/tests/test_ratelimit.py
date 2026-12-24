import accounts
import ratelimit
from redis.exceptions import ConnectionError as RedisConnectionError

GOOD = {"email": "u@test.io", "password": "motdepasse1"}
BAD = {"email": "u@test.io", "password": "faux"}


def test_connexion_bloquee_apres_trop_d_echecs(rl_anon_client, users_db):
    accounts.create_user("u@test.io", "U", "motdepasse1")
    for _ in range(3):
        assert rl_anon_client.post("/login", data=BAD).status_code == 200
    r = rl_anon_client.post("/login", data=GOOD)  # même avec le bon mot de passe
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) > 0
    assert b"Trop de tentatives" in r.data


def test_un_succes_remet_le_compteur_a_zero(rl_anon_client, users_db):
    accounts.create_user("u@test.io", "U", "motdepasse1")
    for _ in range(2):
        rl_anon_client.post("/login", data=BAD)
    assert rl_anon_client.post("/login", data=GOOD).status_code == 302
    rl_anon_client.post("/logout")
    for _ in range(2):
        assert rl_anon_client.post("/login", data=BAD).status_code == 200


def test_api_limitee_par_utilisateur(rl_client):
    codes = [rl_client.get("/api/v1/auth/me").status_code for _ in range(7)]
    assert codes == [200] * 5 + [429] * 2
    r = rl_client.get("/api/v1/auth/me")
    assert r.get_json()["error"].startswith("Trop de requêtes")
    assert int(r.headers["Retry-After"]) > 0


def test_en_tetes_de_limite(rl_client):
    r = rl_client.get("/api/v1/auth/me")
    assert r.headers["X-RateLimit-Limit"] == "5"
    assert r.headers["X-RateLimit-Remaining"] == "4"


def test_pages_html_non_limitees(rl_client):
    assert all(rl_client.get("/recherche").status_code == 200 for _ in range(8))


def test_redis_indisponible_ne_bloque_pas(rl_client, monkeypatch):
    def broken():
        raise RedisConnectionError("redis down")
    monkeypatch.setattr(ratelimit, "get_redis", broken)
    assert all(rl_client.get("/api/v1/auth/me").status_code == 200 for _ in range(8))