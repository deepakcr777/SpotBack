from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_user, current_user, login_required
from extensions import db, limiter
from models import AdminUser, User, MissingItem, FoundItem, SightingReport, OwnershipClaim, ContentReport

bp = Blueprint("admin_auth", __name__, url_prefix="/admin")

def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if not isinstance(current_user._get_current_object(), AdminUser):
            abort(403)  # enforced server-side, not by hidden buttons
        return fn(*a, **kw)
    return wrapper

@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5/minute", methods=["POST"])
def login():
    if request.method == "POST":
        a = AdminUser.query.filter_by(email=request.form.get("email", "").strip().lower()).first()
        if a and a.is_active_admin and a.check_password(request.form.get("password", "")):
            login_user(a)
            return redirect(url_for("admin_auth.dashboard"))
        flash("Invalid administrator credentials.", "error")
        return render_template("admin/login.html"), 401
    return render_template("admin/login.html")

@bp.route("/dashboard")
@admin_required
def dashboard():
    stats = {
        "Registered users": User.query.count(),
        "Active users": User.query.filter_by(status="active").count(),
        "Suspended users": User.query.filter_by(status="suspended").count(),
        "Missing reports": MissingItem.query.count(),
        "Found reports": FoundItem.query.count(),
        "Sighting reports": SightingReport.query.count(),
        "Pending claims": OwnershipClaim.query.filter_by(status="pending").count(),
        "Successful returns": MissingItem.query.filter_by(status="recovered").count() + FoundItem.query.filter_by(status="returned").count(),
        "Pending moderation": (MissingItem.query.filter_by(status="pending_review").count() + FoundItem.query.filter_by(status="pending_review").count()
                               + ContentReport.query.filter_by(status="open").count() + OwnershipClaim.query.filter_by(status="disputed").count()
                               + SightingReport.query.filter_by(flagged=True).count()),
    }
    return render_template("admin/dashboard.html", stats=stats)
