from bson import ObjectId
from bson.errors import InvalidId
from flask import Blueprint, jsonify, render_template, request
from flask_login import current_user
from werkzeug.security import generate_password_hash

from accounts import ROLES, create_user, users_col, validate_password

bp = Blueprint("users", __name__)


def _iso(dt):
    return dt.isoformat() + ("Z" if dt.tzinfo is None else "") if dt else None


def _serialize(doc):
    return {"id": str(doc["_id"]), "email": doc["email"], "name": doc.get("name", ""),
            "role": doc.get("role", "user"), "active": doc.get("active", True),
            "created_at": _iso(doc.get("created_at")), "last_login": _iso(doc.get("last_login"))}


def _bad(message, status=400):
    return jsonify({"error": message}), status


@bp.get("/admin/utilisateurs")
def users_page():
    return render_template("utilisateurs.html")


@bp.get("/api/v1/users")
def list_users():
    return jsonify({"items": [_serialize(d) for d in users_col().find().sort("created_at", 1)]})


@bp.post("/api/v1/users")
def add_user():
    data = request.get_json(silent=True) or {}
    try:
        user = create_user(data.get("email"), data.get("name"), data.get("password"), data.get("role", "user"))
    except ValueError as exc:
        return _bad(str(exc))
    return jsonify(_serialize(users_col().find_one({"_id": ObjectId(user.id)}))), 201


@bp.patch("/api/v1/users/<user_id>")
def update_user(user_id):
    try:
        oid = ObjectId(user_id)
    except InvalidId:
        return _bad("Identifiant invalide")
    data = request.get_json(silent=True) or {}
    changes = {}
    if "role" in data:
        if data["role"] not in ROLES:
            return _bad("Rôle invalide : " + ", ".join(ROLES))
        changes["role"] = data["role"]
    if "active" in data:
        if not isinstance(data["active"], bool):
            return _bad("active doit être un booléen")
        changes["active"] = data["active"]
    if str(oid) == current_user.id and ("role" in changes or "active" in changes):
        return _bad("Vous ne pouvez pas modifier votre propre rôle ou statut")  # il reste toujours un admin actif
    if "name" in data:
        if not str(data["name"]).strip():
            return _bad("Le nom est obligatoire")
        changes["name"] = str(data["name"]).strip()
    if data.get("password"):
        try:
            validate_password(data["password"])
        except ValueError as exc:
            return _bad(str(exc))
        changes["password_hash"] = generate_password_hash(data["password"])
    if not changes:
        return _bad("Aucune modification")
    if users_col().update_one({"_id": oid}, {"$set": changes}).matched_count == 0:
        return _bad("Utilisateur introuvable", 404)
    return jsonify(_serialize(users_col().find_one({"_id": oid})))