from flask import Blueprint, current_app, jsonify, render_template, request

bp = Blueprint("pages", __name__)


@bp.get("/")
def dashboard():
    return render_template("index.html")


@bp.get("/upload")
def upload_page():
    return render_template("upload.html", max_upload_mb=current_app.config["MAX_UPLOAD_MB"])

@bp.get("/fichiers")
def files_page():
    return render_template("fichiers.html")

@bp.get("/historique")
def history_page():
    return render_template("historique.html")    
@bp.get("/recherche")
def search_page():
    return render_template("recherche.html")

@bp.get("/live")
def live_page():
    return render_template("live.html")

@bp.get("/kibana")
def kibana_page():
    return render_template("kibana.html", kibana_url=current_app.config["KIBANA_URL"].rstrip("/"))

def register_error_handlers(app):
    @app.errorhandler(404)
    def not_found(_):
        # Les clients de l'API reçoivent du JSON, les navigateurs la page 404
        if request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json":
            return jsonify({"error": "Ressource introuvable"}), 404
        return render_template("404.html"), 404

@bp.get("/alertes")
def alerts_page():
    return render_template("alertes.html")