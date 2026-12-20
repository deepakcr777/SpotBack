import re
import unicodedata
from flask import Blueprint, render_template, request, redirect, url_for, flash, current_app
from flask_login import login_user, logout_user, login_required
from sqlalchemy import func
from extensions import db, limiter
from models import User
from itsdangerous import URLSafeTimedSerializer, BadSignature
from services.email_service import send_email

bp = Blueprint("auth", __name__)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def valid_full_name(value):
    """Allow Unicode letters, combining marks and common name separators only."""
    if not value or len(value) > 120:
        return False
    has_letter = False
    allowed_separators = " .'-’"
    for character in value:
        category = unicodedata.category(character)
        if category.startswith("L"):
            has_letter = True
        elif category.startswith("M") or character in allowed_separators:
            continue
        else:
            return False
    return has_letter


def valid_phone(value):
    """Accept optional international phone formatting, but never alphabetic characters."""
    if not value:
        return True  # Phone number is optional.
    if len(value) > 30 or not re.fullmatch(r"\+?[0-9(][0-9\s().-]*", value):
        return False
    if value.count("(") != value.count(")"):
        return False
    digits = re.sub(r"\D", "", value)
    return 7 <= len(digits) <= 15

def safe_next(target):
    return target if target and target.startswith("/") and not target.startswith("//") else url_for("auth.account")

@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("10/hour", methods=["POST"])
def register():
    if request.method == "POST":
        f = request.form
        email = f.get("email", "").strip().lower()
        name = " ".join(f.get("full_name", "").split())
        pw = f.get("password", "")
        phone = f.get("phone", "").strip()
        errors = []
        if not name:
            errors.append("Full name is required.")
        elif not valid_full_name(name):
            errors.append("Full name can contain letters, spaces, hyphens, apostrophes and periods only. Numbers and symbols are not allowed.")
        if not EMAIL.match(email): errors.append("Enter a valid email.")
        if phone and not valid_phone(phone):
            errors.append("Enter a valid phone number using 7–15 digits. You may use a leading +, spaces, hyphens or parentheses; letters are not allowed.")
        if len(pw) < 8: errors.append("Password must be at least 8 characters.")
        if pw != f.get("confirm_password"): errors.append("Passwords do not match.")
        if not f.get("terms"): errors.append("You must accept the terms.")
        if not errors and User.query.filter(func.lower(User.email) == email).first():
            errors.append("An account with this email already exists.")
        if errors:
            for e in errors: flash(e, "error")
            return render_template("register.html"), 400
        u = User(email=email, full_name=name, phone=phone or None)
        u.set_password(pw)
        db.session.add(u); db.session.commit()
        flash("Account created. Please log in.", "success")
        return redirect(url_for("auth.login"))
    return render_template("register.html")

@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10/minute", methods=["POST"])
def login():
    if request.method == "POST":
        u = User.query.filter_by(email=request.form.get("email", "").strip().lower()).first()
        if u and u.check_password(request.form.get("password", "")):
            if u.status != "active":
                flash("This account is suspended.", "error"); return render_template("login.html"), 403
            login_user(u, remember=bool(request.form.get("remember")))
            return redirect(safe_next(request.args.get("next")))
        flash("Invalid email or password.", "error")
        return render_template("login.html"), 401
    return render_template("login.html")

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
