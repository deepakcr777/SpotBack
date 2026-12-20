from collections import Counter
from functools import wraps
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort
from flask_login import login_required, current_user
from extensions import db
from models import User, MissingItem, FoundItem, SightingReport, OwnershipClaim, Notification, UserProfile

bp = Blueprint("dashboard", __name__)

def user_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if not isinstance(current_user._get_current_object(), User):
            abort(403)  # admins use /admin
        return fn(*a, **kw)
    return wrapper

@bp.route("/dashboard")
@user_required
def overview():
    uid = current_user.id
    missing = MissingItem.query.filter_by(owner_id=uid).all()
    found = FoundItem.query.filter_by(finder_id=uid).all()
    m_ids, f_ids = [i.id for i in missing], [i.id for i in found]
    open_sightings = SightingReport.query.filter(
        SightingReport.missing_item_id.in_(m_ids),
        SightingReport.status.in_(["new", "under_review", "contact_requested"])).count()
    pending_claims = OwnershipClaim.query.filter(
        OwnershipClaim.status == "pending",
        db.or_(OwnershipClaim.claimant_id == uid, OwnershipClaim.missing_item_id.in_(m_ids),
               OwnershipClaim.found_item_id.in_(f_ids))).count()
    returned = sum(i.status == "recovered" for i in missing) + sum(i.status == "returned" for i in found)
    cards = [("My Missing Reports", len(missing)), ("My Found Reports", len(found)),
             ("Active Sighting Reports", open_sightings), ("Pending Ownership Claims", pending_claims),
             ("Successfully Returned", returned)]
    allitems = [("Missing", i) for i in missing] + [("Found", i) for i in found]
    recent = sorted(allitems, key=lambda t: t[1].created_at, reverse=True)[:6]
    chart = {
        "status": dict(Counter(i.status.replace("_", " ").title() for _, i in allitems)),
        "monthly": dict(sorted(Counter(i.created_at.strftime("%Y-%m") for _, i in allitems).items())[-6:]),
    }
    notes = Notification.query.filter_by(user_id=uid).order_by(Notification.created_at.desc()).limit(5).all()
    return render_template("user_dashboard.html", cards=cards, recent=recent, chart=chart, notes=notes)

@bp.route("/notifications")
@user_required
def notifications():
    items = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(100).all()
    return render_template("notifications.html", items=items)

@bp.route("/notifications/<int:nid>/read", methods=["POST"])
@user_required
def mark_read(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first_or_404()  # ownership check
    n.read = True; db.session.commit()
    return redirect(request.referrer or url_for("dashboard.notifications"))

@bp.route("/notifications/<int:nid>/open")
@user_required
def open_note(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first_or_404()
    n.read = True; db.session.commit()
    ok = n.link and n.link.startswith("/") and not n.link.startswith("//")   # never redirect off-site
    return redirect(n.link if ok else url_for("dashboard.notifications"))

@bp.route("/notifications/read-all", methods=["POST"])
@user_required
def mark_all_read():
    Notification.query.filter_by(user_id=current_user.id, read=False).update({"read": True})
    db.session.commit()
    return redirect(url_for("dashboard.notifications"))

@bp.route("/profile", methods=["GET", "POST"])
@user_required
def profile():
    if request.method == "POST":
        f = request.form
        name = f.get("full_name", "").strip()
        if not name:
            flash("Full name is required.", "error"); return render_template("profile.html"), 400
        new_pw = f.get("new_password", "")
        if new_pw:
            if not current_user.check_password(f.get("current_password", "")):
                flash("Current password is incorrect.", "error"); return render_template("profile.html"), 400
            if len(new_pw) < 8:
                flash("New password must be at least 8 characters.", "error"); return render_template("profile.html"), 400
            current_user.set_password(new_pw)
        current_user.full_name = name
        current_user.phone = f.get("phone", "").strip()[:30] or None
        p = current_user.profile
        if not p:
            p = UserProfile(user_id=current_user.id); db.session.add(p)
        p.city = f.get("city", "").strip()[:80] or None
        p.bio = f.get("bio", "").strip()[:500] or None
        p.share_contact = bool(f.get("share_contact"))
        db.session.commit()
        flash("Profile updated.", "success")
        return redirect(url_for("dashboard.profile"))
    return render_template("profile.html")
