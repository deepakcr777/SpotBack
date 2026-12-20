import re
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from flask_login import login_user, logout_user, login_required
from sqlalchemy import func
from extensions import db, limiter
from models import User
from itsdangerous import URLSafeTimedSerializer, BadSignature
from services.email_service import send_email

bp = Blueprint("auth", __name__)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

def safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else url_for("auth.account")

@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10/hour", methods=["POST"])
def register():
    if request.method == "POST":
        f = request.form
        email, name, pw = f.get("email", "").strip().lower(), f.get("full_name", "").strip(), f.get("password", "")
        errors = []
        if not name: errors.append("Full name is required.")
        if not EMAIL.match(email): errors.append("Enter a valid email.")
        if len(pw) < 8: errors.append("Password must be at least 8 characters.")
        if pw != f.get("confirm_password"): errors.append("Passwords do not match.")
        if not f.get("terms"): errors.append("You must accept the terms.")
        if not errors and User.query.filter(func.lower(User.email) == email).first():
            errors.append("An account with this email already exists.")
        if errors:
            for e in errors: flash(e, "error")
            return render_template("register.html"), 400
        u = User(email=email, full_name=name, phone=f.get("phone", "").strip() or None)
        u.set_password(pw)
        db.session.add(u); db.session.commit()
        flash("Account created. Please log in.", "success")
        return redirect(url_for("auth.login"))
    return render_template("register.html")

@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10/minute", methods=["POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        errors = {}

        # Server-side validation is authoritative; browser validation is only a convenience.
        if not email:
            errors["email"] = "Please enter your email address."
        elif len(email) > 254 or not EMAIL.fullmatch(email):
            errors["email"] = "Please enter a valid email address."

        if not password:
            errors["password"] = "Please enter your password."

        if errors:
            return render_template("login.html", errors=errors, email=email), 400

        u = User.query.filter_by(email=email).first()
        if not u or not u.check_password(password):
            errors["general"] = "Invalid email or password."
            return render_template("login.html", errors=errors, email=email), 401

        if u.status != "active":
            errors["general"] = "This account is suspended. Please contact SpotBack support."
            return render_template("login.html", errors=errors, email=email), 403

        login_user(u, remember=bool(request.form.get("remember")))
        return redirect(safe_next(request.args.get("next")))

    return render_template("login.html", errors={}, email="")

@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user(); return redirect(url_for("main.landing"))

@bp.route("/account")
@login_required
def account():
    from flask_login import current_user
    from models import AdminUser
    if isinstance(current_user._get_current_object(), AdminUser):
        return redirect(url_for("admin_auth.dashboard"))
    return redirect(url_for("dashboard.overview"))

def _ser(): return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="password-reset")

def make_token(u):
    return _ser().dumps({"id": u.id, "h": u.password_hash[-12:]})   # hash fragment makes the token single-use

def read_token(token):
    try: d = _ser().loads(token, max_age=current_app.config["RESET_TOKEN_MAX_AGE"])
    except BadSignature: return None            # also covers expiry
    u = db.session.get(User, d.get("id"))
    return u if u and u.status == "active" and u.password_hash[-12:] == d.get("h") else None

@bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5/hour", methods=["POST"])
def forgot_password():
    if request.method == "POST":
        u = User.query.filter_by(email=request.form.get("email", "").strip().lower()).first()
        if u and u.status == "active":
            link = url_for("auth.reset_password", token=make_token(u), _external=True)
            send_email(u.email, "Reset your SpotBack password",
                       f"Use this link within 1 hour to choose a new password:\n{link}\n\nIf you didn't ask for this, ignore this email.")
        flash("If that email has an account, a reset link is on its way.", "success")   # same reply either way
        return redirect(url_for("auth.login"))
    return render_template("forgot_password.html")

@bp.route("/reset-password")
def reset_redirect():
    return redirect(url_for("auth.forgot_password"))

@bp.route("/reset-password/<token>", methods=["GET", "POST"])
@limiter.limit("10/hour", methods=["POST"])
def reset_password(token):
    u = read_token(token)
    if not u:
        flash("That reset link is invalid or has expired.", "error"); return redirect(url_for("auth.forgot_password"))
    if request.method == "POST":
        pw = request.form.get("password", "")
        if len(pw) < 8 or pw != request.form.get("confirm_password"):
            flash("Passwords must match and be at least 8 characters.", "error"); return render_template("reset_password.html", token=token), 400
        u.set_password(pw); db.session.commit()
        flash("Password updated. Please log in.", "success"); return redirect(url_for("auth.login"))
    return render_template("reset_password.html", token=token)
