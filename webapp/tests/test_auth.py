import accounts

CREDS = {"email": "u@test.io", "password": "motdepasse1"}


def test_page_protegee_redirige_vers_login(anon_client):
    r = anon_client.get("/recherche", headers={"Accept": "text/html"})
    assert r.status_code == 302
    assert r.headers["Location"].startswith("/login?next=")


def test_api_sans_connexion_401(anon_client):
    r = anon_client.get("/api/v1/stats")
    assert r.status_code == 401
    assert r.get_json() == {"error": "Authentification requise"}


def test_page_login_publique(anon_client):
    assert anon_client.get("/login").status_code == 200


def test_premier_compte_devient_admin(anon_client, users_db):
    r = anon_client.post("/register", data={"name": "Mimou", "email": "Mimou@Test.io",
                                            "password": "motdepasse1", "confirm": "motdepasse1"})
    assert r.status_code == 302
    doc = users_db["users"].find_one({"email": "mimou@test.io"})
    assert doc["role"] == "admin"
    assert doc["password_hash"] != "motdepasse1"


def test_inscription_fermee_apres_le_premier_compte(anon_client, users_db):
    accounts.create_user("a@test.io", "A", "motdepasse1", "admin")
    r = anon_client.get("/register")
    assert r.status_code == 302
    assert r.headers["Location"].endswith("/login")


def test_connexion_puis_acces(anon_client, users_db):
    accounts.create_user("u@test.io", "U", "motdepasse1", "user")
    assert anon_client.post("/login", data=CREDS).status_code == 302
    me = anon_client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.get_json()["role"] == "user"


def test_mauvais_mot_de_passe(anon_client, users_db):
    accounts.create_user("u@test.io", "U", "motdepasse1")
    r = anon_client.post("/login", data={"email": "u@test.io", "password": "faux"})
    assert r.status_code == 200
    assert b"incorrect" in r.data
    assert anon_client.get("/api/v1/auth/me").status_code == 401


def test_compte_desactive_refuse(anon_client, users_db):
    accounts.create_user("u@test.io", "U", "motdepasse1")
    users_db["users"].update_one({"email": "u@test.io"}, {"$set": {"active": False}})
    r = anon_client.post("/login", data=CREDS)
    assert b"incorrect" in r.data


def test_next_externe_ignore(anon_client, users_db):
    accounts.create_user("u@test.io", "U", "motdepasse1")
    r = anon_client.post("/login?next=//evil.com", data=CREDS)
    assert r.headers["Location"] == "/"


def test_politique_des_roles():
    assert accounts.required_role("/api/v1/alerts/rules", "POST") == "admin"
    assert accounts.required_role("/api/v1/alerts/rules/abc", "DELETE") == "admin"
    assert accounts.required_role("/api/v1/alerts/rules", "GET") == "user"
    assert accounts.required_role("/api/v1/alerts/rules/test", "POST") == "user"
    assert accounts.required_role("/api/v1/users", "GET") == "admin"


def test_user_ne_gere_pas_les_utilisateurs(user_client):
    assert user_client.get("/api/v1/users").status_code == 403
    assert user_client.delete("/api/v1/alerts/rules/abc").status_code == 403
    r = user_client.get("/admin/utilisateurs", headers={"Accept": "text/html"})
    assert r.status_code == 302


def test_admin_voit_la_page_utilisateurs(client):
    r = client.get("/admin/utilisateurs")
    assert r.status_code == 200
    assert b'id="user-form"' in r.data


def test_admin_cree_un_utilisateur(client, users_db):
    r = client.post("/api/v1/users", json={"email": "n@test.io", "name": "N",
                                           "password": "motdepasse1", "role": "user"})
    assert r.status_code == 201
    assert "password_hash" not in r.get_json()
    assert users_db["users"].count_documents({}) == 1


def test_admin_ne_peut_pas_se_retrograder(client):
    r = client.patch(f"/api/v1/users/{'0' * 24}", json={"role": "user"})
    assert r.status_code == 400