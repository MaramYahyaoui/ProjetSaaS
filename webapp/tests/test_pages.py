def test_page_upload(client):
    r = client.get("/upload")
    assert r.status_code == 200
    assert b"drop-zone" in r.data
    assert b'data-max-mb="100"' in r.data

def test_page_404_html_pour_un_navigateur(client):
    r = client.get("/page-inexistante", headers={"Accept": "text/html"})
    assert r.status_code == 404
    assert b"Page introuvable" in r.data


def test_404_json_pour_l_api(client):
    r = client.get("/api/v1/inconnu")
    assert r.status_code == 404
    assert r.get_json() == {"error": "Ressource introuvable"}

def test_page_recherche(client):
    r = client.get("/recherche")
    assert r.status_code == 200
    assert b'id="search-form"' in r.data
    assert b'id="date_from"' in r.data


def test_page_recherche_contient_le_tableau_de_resultats(client):
    r = client.get("/recherche")
    assert r.status_code == 200
    assert b'id="results-table"' in r.data
    assert b"log-modal" in r.data


def test_ancienne_page_resultats_supprimee(client):
    assert client.get("/resultats", headers={"Accept": "text/html"}).status_code == 404

def test_page_kibana(client):
    r = client.get("/kibana")
    assert r.status_code == 200
    assert b'id="kibana-frame"' in r.data

def test_page_fichiers(client):
    r = client.get("/fichiers")
    assert r.status_code == 200
    assert b'id="files-body"' in r.data

def test_page_historique(client):
    r = client.get("/historique")
    assert r.status_code == 200
    assert b'id="h-body"' in r.data

def test_page_alertes(client):
    r = client.get("/alertes")
    assert r.status_code == 200
    assert b'id="alerts-body"' in r.data

def test_page_live_logs(client):
    r = client.get("/live")
    assert r.status_code == 200
    assert b'id="log-box"' in r.data and b'id="conn-badge"' in r.data
    assert b"socket.io" in r.data and b"alerts-live.js" in r.data  # connexion WebSocket + alertes visuelles
    assert b'data-role="admin"' in r.data


def test_pas_de_websocket_pour_un_visiteur_non_connecte(anon_client):
    r = anon_client.get("/login")
    assert b"socket.io" not in r.data