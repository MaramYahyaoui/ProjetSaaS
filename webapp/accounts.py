import re
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from flask import flash, jsonify, redirect, request, url_for
from flask_login import LoginManager, UserMixin, current_user
from pymongo.errors import DuplicateKeyError, PyMongoError
from werkzeug.security import check_password_hash, generate_password_hash

from services import get_mongo

ROLES = ("admin", "user")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PUBLIC_PATHS = {"/login", "/register", "/health", "/api/openapi.json"}
PUBLIC_PREFIXES = ("/static/", "/api/docs")

login_manager = LoginManager()


class User(UserMixin):
    def __init__(self, doc):
        self.id = str(doc["_id"])
        self.email = doc["email"]
        self.name = doc.get("name", "")
        self.role = doc.get("role", "user")
        self.active = doc.get("active", True)

    @property
    def is_active(self):
        return self.active

    @property
    def is_admin(self):
        return self.role == "admin"


# ---------- Stockage (collection MongoDB « users ») ----------

def users_col():
    return get_mongo()["users"]


def ensure_indexes():
    users_col().create_index("email", unique=True)


def get_user(user_id):
    try:
        doc = users_col().find_one({"_id": ObjectId(user_id)})
    except (InvalidId, TypeError, PyMongoError):
        return None
    return User(doc) if doc else None


def has_users():
    try:
        return users_col().count_documents({}) > 0
    except PyMongoError:
        return True  # en cas de doute, on ne propose pas la création du premier compte


def validate_password(password):
    if len(password or "") < 8:
        raise ValueError("Mot de passe : 8 caractères minimum")


def create_user(email, name, password, role="user"):
    email = (email or "").strip().lower()
    name = (name or "").strip()
    if not EMAIL_RE.match(email):
        raise ValueError("Adresse e-mail invalide")
    if not name:
        raise ValueError("Le nom est obligatoire")
    validate_password(password)
    if role not in ROLES:
        raise ValueError("Rôle invalide : " + ", ".join(ROLES))
    if users_col().find_one({"email": email}):
        raise ValueError("Cet e-mail est déjà utilisé")
    doc = {"email": email, "name": name, "password_hash": generate_password_hash(password),
           "role": role, "active": True, "created_at": datetime.now(timezone.utc), "last_login": None}
    try:
        doc["_id"] = users_col().insert_one(doc).inserted_id
    except DuplicateKeyError:
        raise ValueError("Cet e-mail est déjà utilisé")
    return User(doc)


def authenticate(email, password):
    doc = users_col().find_one({"email": (email or "").strip().lower()})
    if not doc or not doc.get("active", True) or not check_password_hash(doc["password_hash"], password or ""):
        return None
    users_col().update_one({"_id": doc["_id"]}, {"$set": {"last_login": datetime.now(timezone.utc)}})
    return User(doc)


@login_manager.user_loader
def load_user(user_id):
    user = get_user(user_id)
    return user if user and user.active else None  # un compte désactivé est déconnecté immédiatement


# ---------- Politique d'accès ----------

def required_role(path, method):
    if path.startswith(("/admin", "/api/v1/users")):
        return "admin"
    if (path.startswith("/api/v1/alerts/rules") and method != "GET"
            and not path.endswith(("/test", "/evaluate"))):
        return "admin"
    return "user"


def _wants_html():
    """Navigation du navigateur (Accept: text/html...), par opposition aux appels fetch / API."""
    return not request.path.startswith("/api/") and request.headers.get("Accept", "").startswith("text/html")

def enforce_access():
    path = request.path
    if path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES):
        return None
    if not current_user.is_authenticated:
        if _wants_html():
            target = request.full_path if request.query_string else request.path
            return redirect(url_for("auth.login", next=target))
        return jsonify({"error": "Authentification requise"}), 401
    if required_role(path, request.method) == "admin" and not current_user.is_admin:
        if _wants_html():
            flash("Accès réservé aux administrateurs.", "warning")
            return redirect("/")
        return jsonify({"error": "Droits administrateur requis"}), 403
    return None


def init_auth(app):
    login_manager.init_app(app)
    app.before_request(enforce_access)