from math import ceil

from flask import Blueprint, flash, jsonify, make_response, redirect, render_template, request
from flask_login import current_user, login_user, logout_user
from pymongo.errors import PyMongoError

import ratelimit
from accounts import authenticate, create_user, has_users

bp = Blueprint("auth", __name__)


def _safe_next(target):
    """Évite la redirection ouverte : uniquement des chemins internes."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return "/"


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect("/")
    error = None
    if request.method == "POST":
        email = request.form.get("email")
        wait = ratelimit.login_blocked(email)
        if wait:
            error = f"Trop de tentatives échouées. Réessayez dans {ceil(wait / 60)} min."
            response = make_response(render_template("login.html", error=error, first_user=not has_users()), 429)
            response.headers["Retry-After"] = str(wait)
            return response
        try:
            user = authenticate(email, request.form.get("password"))
        except PyMongoError:
            user, error = None, "Service indisponible, réessayez dans un instant."
        else:
            if user:
                ratelimit.login_succeeded(email)
                login_user(user)
                return redirect(_safe_next(request.args.get("next")))
            ratelimit.login_failed(email)
            error = "E-mail ou mot de passe incorrect."
    return render_template("login.html", error=error, first_user=not has_users())


@bp.route("/register", methods=["GET", "POST"])
def register():
    if has_users():
        flash("Les comptes sont créés par un administrateur.", "info")
        return redirect("/login")
    error = None
    if request.method == "POST":
        form = request.form
        if form.get("password") != form.get("confirm"):
            error = "Les mots de passe ne correspondent pas."
        else:
            try:
                user = create_user(form.get("email"), form.get("name"), form.get("password"), role="admin")
            except ValueError as exc:
                error = str(exc)
            else:
                login_user(user)
                flash("Compte administrateur créé. Bienvenue !", "success")
                return redirect("/")
    return render_template("register.html", error=error)


@bp.post("/logout")
def logout():
    logout_user()
    flash("Vous êtes déconnecté.", "info")
    return redirect("/login")


@bp.get("/api/v1/auth/me")
def me():
    return jsonify({"id": current_user.id, "email": current_user.email,
                    "name": current_user.name, "role": current_user.role})