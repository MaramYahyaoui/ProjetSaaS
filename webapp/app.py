from flask import Flask, jsonify

import alerting
import history
from config import Config
from services import get_mongo
from routes import alerts, api, docs, files, health, pages, search, searches, upload

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)
    app.json.sort_keys = False
    app.register_blueprint(health.bp)
    app.register_blueprint(upload.bp)
    app.register_blueprint(files.bp)
    app.register_blueprint(search.bp)
    app.register_blueprint(searches.bp)
    app.register_blueprint(api.bp)
    app.register_blueprint(alerts.bp)
    app.register_blueprint(pages.bp)
    app.register_blueprint(docs.bp)
    app.register_blueprint(docs.swagger_ui, url_prefix="/api/docs")
    try:
        history.ensure_indexes()
        alerting.ensure_indexes(get_mongo())
    except Exception:
        pass  # MongoDB peut démarrer après la webapp

    pages.register_error_handlers(app)

    @app.errorhandler(413)
    def too_large(_):
        return jsonify({"error": f"Fichier trop volumineux (maximum {Config.MAX_UPLOAD_MB} Mo)"}), 413

    return app


app = create_app()