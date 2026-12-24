from flask import Flask, jsonify
from flask_session import Session

import accounts
import alerting
import history
import ratelimit
import streaming
from config import Config
from services import get_mongo, get_redis
from routes import alerts, api, auth, docs, files, health, pages, search, searches, upload, users


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)
    app.json.sort_keys = False

    if app.config["SESSION_TYPE"] == "redis":
        app.config["SESSION_REDIS"] = get_redis()  # sessions côté serveur, partagées entre les workers gunicorn
    Session(app)
    accounts.init_auth(app)
    ratelimit.init_app(app)  # après l'auth : la limite s'applique par utilisateur
    streaming.init_app(app)
    app.register_blueprint(health.bp)
    app.register_blueprint(auth.bp)
    app.register_blueprint(users.bp)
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
    try:
        accounts.ensure_indexes()
    except Exception:
        pass

    pages.register_error_handlers(app)

    @app.errorhandler(413)
    def too_large(_):
        return jsonify({"error": f"Fichier trop volumineux (maximum {Config.MAX_UPLOAD_MB} Mo)"}), 413

    return app


app = create_app()