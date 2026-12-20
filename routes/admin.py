"""Administrator control panel. Every route is admin_required and every mutation is audit-logged."""
from collections import Counter
from datetime import date
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file
from flask_login import current_user
from extensions import db
from models import (User, MissingItem, FoundItem, SightingReport, OwnershipClaim, EvidenceFile, ItemImage, ItemCategory,
                    Conversation, Message, Notification, ContentReport, AdminActivityLog, SavedItem)
from routes.admin_auth import admin_required
from routes.items import KINDS, images_of
from routes.sightings import STATUSES as S_STATUSES, CATEGORIES as S_CATS
from services import storage_service as storage, verification_service as vs, site_settings
from services.moderation_service import log_action, need_reason, anonymize_user
from services.notification_service import notify
from services.item_matching import on_published

bp = Blueprint("admin", __name__, url_prefix="/admin")
def to(endpoint, **kw): return redirect(url_for(endpoint, **kw))
def icontains(q, cols, t): return q.filter(db.or_(*[c.icontains(t[:100], autoescape=True) for c in cols])) if t else q

# ---------------- users ----------------
@bp.route("/users")
@admin_required
def users():
    a = request.args; q = icontains(User.query, [User.email, User.full_name], a.get("q", "").strip())
    if a.get("status") in ("active", "suspended", "deleted"): q = q.filter_by(status=a["status"])
    return render_template("admin/users.html", rows=q.order_by(User.created_at.desc()).limit(200).all(), a=a)

@bp.route("/users/<int:uid>")
@admin_required
def user_detail(uid):
    u = db.get_or_404(User, uid)
    stats = {"Missing reports": MissingItem.query.filter_by(owner_id=uid).count(), "Found reports": FoundItem.query.filter_by(finder_id=uid).count(),
             "Sightings reported": SightingReport.query.filter_by(reporter_id=uid).count(),
             "Flagged sightings": SightingReport.query.filter_by(reporter_id=uid, flagged=True).count(),
             "Claims made": OwnershipClaim.query.filter_by(claimant_id=uid).count(), "Reports filed": ContentReport.query.filter_by(reporter_id=uid).count()}
    logs = AdminActivityLog.query.filter_by(target=f"user:{uid}").order_by(AdminActivityLog.id.desc()).limit(20).all()
    return render_template("admin/user_detail.html", u=u, stats=stats, logs=logs)

@bp.route("/users/<int:uid>/status", methods=["POST"])
@admin_required
def user_status(uid):
    u = db.get_or_404(User, uid); act = request.form.get("action")
    if u.status == "deleted" or act not in ("suspend", "reactivate"): abort(400)
    reason = need_reason() if act == "suspend" else request.form.get("reason", "").strip()[:500] or None
    if act == "suspend" and not reason: return to("admin.user_detail", uid=uid)
    u.status = "suspended" if act == "suspend" else "active"
    log_action(current_user, f"{act}_user", f"user:{uid}", reason); db.session.commit()
    flash(f"User {u.status}.", "success"); return to("admin.user_detail", uid=uid)

@bp.route("/users/<int:uid>/delete", methods=["POST"])
@admin_required
def user_delete(uid):
    u = db.get_or_404(User, uid); reason = need_reason()
    if not reason or u.status == "deleted": return to("admin.user_detail", uid=uid)
    anonymize_user(u); log_action(current_user, "delete_user", f"user:{uid}", reason); db.session.commit()
    flash("Account anonymised and closed; reports are retained.", "success"); return to("admin.users")

# ---------------- items ----------------
@bp.route("/items")
@admin_required
def items():
    a = request.args; rows = []
    for kind, s in KINDS.items():
        if a.get("kind") in (None, "", kind):
            M = s["model"]; q = icontains(M.query, [M.title], a.get("q", "").strip())
            if a.get("status"): q = q.filter_by(status=a["status"])
            rows += [(kind, i) for i in q.order_by(M.created_at.desc()).limit(100)]
    return render_template("admin/items.html", rows=rows, a=a, KINDS=KINDS)

def get_item(kind, pid):
    s = KINDS.get(kind) or abort(404)
    return s, s["model"].query.filter_by(public_id=pid).first_or_404()

@bp.route("/items/<kind>/<pid>/status", methods=["POST"])
@admin_required
def item_status(kind, pid):
    s, item = get_item(kind, pid); new = request.form.get("status", "")
    if new not in ("published", "rejected", "under_investigation", "closed", "resolved"): abort(400)
    reason = request.form.get("reason", "").strip()[:500]
    if new in ("rejected", "closed") and not reason:
        flash("A reason is required for this action.", "error"); return to("admin.items")
    item.status = s["done"] if new == "resolved" else new
    texts = {"published": "was approved and is now public", "rejected": f"was rejected: {reason}", "closed": f"was closed: {reason}",
             "under_investigation": "is now under investigation", "resolved": f"was marked {s['done']}"}
    notify(getattr(item, s["owner"]), "report_status", f"Your report \u201c{item.title}\u201d {texts[new]}.", url_for("items.detail", kind=kind, public_id=pid))
    log_action(current_user, f"item_{new}", f"{kind}:{pid}", reason or None); db.session.commit()
    if item.status == "published": on_published(kind, item)
    flash("Report updated.", "success"); return to("admin.items")

@bp.route("/items/<kind>/<pid>/edit", methods=["GET", "POST"])
@admin_required
def item_edit(kind, pid):
    s, item = get_item(kind, pid)
    if request.method == "POST":
        reason = need_reason(); title = request.form.get("title", "").strip()[:150]; desc = request.form.get("description", "").strip()[:3000]
        if not (reason and title and desc):
            if reason: flash("Title and description are required.", "error")
            return render_template("admin/item_edit.html", kind=kind, item=item), 400
        item.title, item.description = title, desc
        log_action(current_user, "edit_item", f"{kind}:{pid}", reason); db.session.commit()
        flash("Content updated.", "success"); return to("admin.items")
    return render_template("admin/item_edit.html", kind=kind, item=item)

@bp.route("/items/<kind>/<pid>/delete", methods=["POST"])
@admin_required
def item_delete(kind, pid):
    s, item = get_item(kind, pid); reason = need_reason()
    if not reason: return to("admin.items")
    fk = s["fk"]
    if OwnershipClaim.query.filter_by(**{fk: item.id}).count() or (kind == "missing" and SightingReport.query.filter_by(missing_item_id=item.id).count()):
        flash("This report has claims or sightings, so it can't be deleted. Close it instead to keep the record.", "error"); return to("admin.items")
    for i in images_of(item, s): storage.delete(i.storage_key); db.session.delete(i)
    SavedItem.query.filter_by(**{fk: item.id}).delete()
    log_action(current_user, "delete_item", f"{kind}:{pid}", reason); db.session.delete(item); db.session.commit()
    flash("Report deleted.", "success"); return to("admin.items")

# ---------------- sightings ----------------
@bp.route("/sightings")
@admin_required
def sightings():
    a = request.args; q = SightingReport.query
    if a.get("status") in S_STATUSES: q = q.filter_by(status=a["status"])
    if a.get("flagged"): q = q.filter_by(flagged=True)
    return render_template("admin/sightings.html", rows=q.order_by(SightingReport.created_at.desc()).limit(200).all(), a=a, cats=S_CATS, statuses=S_STATUSES)

@bp.route("/sightings/<int:sid>")
@admin_required
def sighting_detail(sid):
    s = db.get_or_404(SightingReport, sid)
    return render_template("admin/sighting_detail.html", s=s, cats=S_CATS, statuses=S_STATUSES,
                           ev=EvidenceFile.query.filter_by(sighting_id=sid).first(),
                           logs=AdminActivityLog.query.filter_by(target=f"sighting:{sid}").order_by(AdminActivityLog.id.desc()).all())

@bp.route("/sightings/<int:sid>/flag", methods=["POST"])
@admin_required
def sighting_flag(sid):
    s = db.get_or_404(SightingReport, sid); reason = need_reason()
    if reason:
        s.flagged = not s.flagged; log_action(current_user, "flag_sighting" if s.flagged else "unflag_sighting", f"sighting:{sid}", reason); db.session.commit()
    return to("admin.sighting_detail", sid=sid)

@bp.route("/sightings/<int:sid>/status", methods=["POST"])
@admin_required
def sighting_status(sid):
    s = db.get_or_404(SightingReport, sid); new = request.form.get("status")
    if new not in S_STATUSES: abort(400)
    s.status = new; log_action(current_user, "sighting_status", f"sighting:{sid}", f"set to {new}"); db.session.commit()
    return to("admin.sighting_detail", sid=sid)

@bp.route("/sightings/<int:sid>/delete", methods=["POST"])
@admin_required
def sighting_delete(sid):
    s = db.get_or_404(SightingReport, sid); reason = need_reason()
    if not reason: return to("admin.sighting_detail", sid=sid)
    for e in EvidenceFile.query.filter_by(sighting_id=sid): storage.delete(e.storage_key); db.session.delete(e)
    notify(s.reporter_id, "moderation", f"Your sighting for \u201c{s.item.title}\u201d was removed by a moderator: {reason}")
    log_action(current_user, "remove_sighting", f"sighting:{sid}", reason); db.session.delete(s); db.session.commit()
    flash("Sighting removed.", "success"); return to("admin.sightings")

@bp.route("/sightings/<int:sid>/evidence")
@admin_required
def sighting_evidence(sid):
    ev = EvidenceFile.query.filter_by(sighting_id=sid).first_or_404()
    fh = storage.open_file(ev.storage_key) or abort(404)
    r = send_file(fh, mimetype=ev.mime_type); r.headers["Cache-Control"] = "private, no-store"; return r

# ---------------- claims ----------------
@bp.route("/claims")
@admin_required
def claims():
    q = OwnershipClaim.query
    if request.args.get("status") in vs.LABELS: q = q.filter_by(status=request.args["status"])
    return render_template("admin/claims.html", rows=q.order_by(OwnershipClaim.created_at.desc()).limit(200).all(), labels=vs.LABELS, item_of=vs.item_of, a=request.args)

@bp.route("/claims/<int:cid>")
@admin_required
def claim_detail(cid):
    c = db.get_or_404(OwnershipClaim, cid); kind, item = vs.item_of(c)
    return render_template("admin/claim_detail.html", c=c, kind=kind, item=item, labels=vs.LABELS,
                           evs=EvidenceFile.query.filter_by(claim_id=cid).all(),
                           logs=AdminActivityLog.query.filter_by(target=f"claim:{cid}").order_by(AdminActivityLog.id.desc()).all())

@bp.route("/claims/<int:cid>/decide", methods=["POST"])
@admin_required
def claim_decide(cid):
    c = db.get_or_404(OwnershipClaim, cid); new = request.form.get("status"); note = request.form.get("note", "").strip()[:1000]
    if new not in vs.REVIEWER_TO or c.status == "returned": abort(400)
    if not note:
        flash("A note is required to record an administrator decision.", "error"); return to("admin.claim_detail", cid=cid)
    c.status, c.decision_note = new, f"[Administrator] {note}"
    kind, item = vs.item_of(c)
    for uid in {c.claimant_id, vs.reviewer_id(c)}:
        notify(uid, "claim_update", f"An administrator updated the claim on \u201c{item.title}\u201d: {vs.LABELS[new]}.", url_for("claims.detail", cid=cid))
    log_action(current_user, f"claim_{new}", f"claim:{cid}", note); db.session.commit()
    flash("Decision recorded.", "success"); return to("admin.claim_detail", cid=cid)

@bp.route("/claims/<int:cid>/evidence/<int:eid>")
@admin_required
def claim_evidence(cid, eid):
    ev = EvidenceFile.query.filter_by(id=eid, claim_id=cid).first_or_404()
    fh = storage.open_file(ev.storage_key) or abort(404)
    r = send_file(fh, mimetype=ev.mime_type); r.headers["Cache-Control"] = "private, no-store"; return r

# ---------------- reports + reported messages ----------------
@bp.route("/reports")
@admin_required
def reports():
    q = ContentReport.query
    if request.args.get("status") in ("open", "resolved", "dismissed"): q = q.filter_by(status=request.args["status"])
    return render_template("admin/reports.html", rows=q.order_by(ContentReport.created_at.desc()).limit(200).all(), a=request.args)

@bp.route("/reports/<int:rid>/resolve", methods=["POST"])
@admin_required
def report_resolve(rid):
    r = db.get_or_404(ContentReport, rid); new = request.form.get("status"); note = need_reason("note")
    if new not in ("resolved", "dismissed"): abort(400)
    if not note: return to("admin.reports")
    r.status, r.resolution = new, note
    notify(r.reporter_id, "report_update", f"Your report was reviewed ({new}).")
    log_action(current_user, f"report_{new}", f"report:{rid}", note); db.session.commit()
    return to("admin.reports")

@bp.route("/messages")
@admin_required
def messages():
    rows = ContentReport.query.filter_by(target_type="conversation").order_by(ContentReport.created_at.desc()).limit(200).all()
    return render_template("admin/messages.html", rows=rows)

@bp.route("/messages/<int:cid>")
@admin_required
def message_view(cid):
    rep = ContentReport.query.filter_by(target_type="conversation", target_id=cid).order_by(ContentReport.id).first_or_404()  # only reported conversations
    conv = db.get_or_404(Conversation, cid)
    log_action(current_user, "view_conversation", f"conversation:{cid}", f"Review of report #{rep.id}"); db.session.commit()
    return render_template("admin/message_view.html", conv=conv, msgs=Message.query.filter_by(conversation_id=cid).order_by(Message.id).all(),
                           reports=ContentReport.query.filter_by(target_type="conversation", target_id=cid).all())

# ---------------- categories ----------------
@bp.route("/categories", methods=["GET", "POST"])
@admin_required
def categories():
    if request.method == "POST":
        name = request.form.get("name", "").strip()[:60]
        if not name or ItemCategory.query.filter(db.func.lower(ItemCategory.name) == name.lower()).first():
            flash("Enter a unique category name.", "error")
        else:
            db.session.add(ItemCategory(name=name, icon=request.form.get("icon", "package").strip()[:40] or "package"))
            log_action(current_user, "add_category", name); db.session.commit(); flash("Category added.", "success")
        return to("admin.categories")
    cats = ItemCategory.query.order_by(ItemCategory.name).all()
    use = {c.id: MissingItem.query.filter_by(category_id=c.id).count() + FoundItem.query.filter_by(category_id=c.id).count() for c in cats}
    return render_template("admin/categories.html", cats=cats, use=use)

@bp.route("/categories/<int:cid>/update", methods=["POST"])
@admin_required
def category_update(cid):
    c = db.get_or_404(ItemCategory, cid); name = request.form.get("name", "").strip()[:60]
    dup = ItemCategory.query.filter(db.func.lower(ItemCategory.name) == name.lower(), ItemCategory.id != cid).first()
    if not name or dup: flash("Enter a unique category name.", "error"); return to("admin.categories")
    c.name, c.icon, c.enabled = name, request.form.get("icon", "package").strip()[:40] or "package", bool(request.form.get("enabled"))
    log_action(current_user, "update_category", f"category:{cid}", name); db.session.commit(); return to("admin.categories")

@bp.route("/categories/<int:cid>/delete", methods=["POST"])
@admin_required
def category_delete(cid):
    c = db.get_or_404(ItemCategory, cid)
    if MissingItem.query.filter_by(category_id=cid).count() + FoundItem.query.filter_by(category_id=cid).count():
        flash("This category is in use. Disable it instead.", "error"); return to("admin.categories")
    log_action(current_user, "delete_category", c.name); db.session.delete(c); db.session.commit(); return to("admin.categories")

# ---------------- settings / notifications ----------------
@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        changed = site_settings.save_site(request.form)
        log_action(current_user, "update_settings", "website", ", ".join(changed) or "no changes"); db.session.commit()
        flash("Website content saved.", "success"); return to("admin.settings")
    return render_template("admin/settings.html", s=site_settings.get_site(), keys=list(site_settings.DEFAULTS))

@bp.route("/notifications", methods=["GET", "POST"])
@admin_required
def notifications():
    if request.method == "POST":
        f = request.form; text = f.get("text", "").strip()[:300]; aud = f.get("audience", "all")
        q = User.query.filter_by(status="active")
        if aud == "has_missing": q = q.filter(User.id.in_(db.session.query(MissingItem.owner_id)))
        elif aud == "has_found": q = q.filter(User.id.in_(db.session.query(FoundItem.finder_id)))
        elif aud == "user": q = q.filter(db.func.lower(User.email) == f.get("email", "").strip().lower())
        elif aud != "all": abort(400)
        users = q.all()
        if not text or not users:
            flash("Write a message and choose at least one recipient.", "error"); return to("admin.notifications")
        for u in users: notify(u.id, "announcement", text, f.get("link") if (f.get("link") or "").startswith("/") else None)
        log_action(current_user, "send_notification", f"audience:{aud}", f"{len(users)} recipient(s)"); db.session.commit()
        flash(f"Sent to {len(users)} user(s).", "success"); return to("admin.notifications")
    recent = AdminActivityLog.query.filter_by(action="send_notification").order_by(AdminActivityLog.id.desc()).limit(10).all()
    return render_template("admin/notifications.html", recent=recent)

# ---------------- analytics / logs ----------------
def monthly(col, n=12):
    rows = col if isinstance(col, list) else [d for (d,) in db.session.query(col)]
    c = Counter(d.strftime("%Y-%m") for d in rows if d)
    y, m = date.today().year, date.today().month; labels = []
    for _ in range(n):
        labels.append(f"{y}-{m:02d}"); m -= 1
        if m == 0: y, m = y - 1, 12
    labels.reverse(); return {"labels": labels, "values": [c.get(l, 0) for l in labels]}

@bp.route("/analytics")
@admin_required
def analytics():
    cl = Counter(s for (s,) in db.session.query(OwnershipClaim.status))
    data = {"users": monthly(User.created_at), "missing": monthly(MissingItem.created_at), "found": monthly(FoundItem.created_at),
            "sightings": monthly(SightingReport.created_at), "moderation": monthly(AdminActivityLog.created_at),
            "returns": monthly([d for (d,) in db.session.query(MissingItem.updated_at).filter_by(status="recovered")]
                               + [d for (d,) in db.session.query(FoundItem.updated_at).filter_by(status="returned")]),
            "claims": {vs.LABELS[k]: v for k, v in cl.items()}}
    return render_template("admin/analytics.html", data=data)

@bp.route("/activity-logs")
@admin_required
def logs():
    q = AdminActivityLog.query
    if request.args.get("action"): q = q.filter(AdminActivityLog.action.icontains(request.args["action"][:60], autoescape=True))
    from models import AdminUser
    rows = [(l, db.session.get(AdminUser, l.admin_id)) for l in q.order_by(AdminActivityLog.id.desc()).limit(300)]
    return render_template("admin/activity_logs.html", rows=rows, a=request.args)
