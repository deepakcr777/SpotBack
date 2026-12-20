"""Proof-of-ownership claims. Evidence is private: only the claimant and the item's poster can read it."""
from datetime import datetime
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file
from flask_login import current_user
from extensions import db, limiter
from models import MissingItem, FoundItem, OwnershipClaim, EvidenceFile
from routes.dashboard import user_required
from services import storage_service as storage
from services import verification_service as vs
from services.notification_service import notify

bp = Blueprint("claims", __name__)
MAX_FILES = 6

def published_item(kind, public_id):
    M = {"missing": MissingItem, "found": FoundItem}.get(kind) or abort(404)
    return M.query.filter_by(public_id=public_id, status="published").first_or_404()

def load(cid):
    c = db.get_or_404(OwnershipClaim, cid)
    if current_user.id == vs.reviewer_id(c): return c, "reviewer"
    if current_user.id == c.claimant_id: return c, "claimant"
    abort(404)   # non-participants learn nothing

def store_files(fields, errors):
    """fields: [(form_field, allowed_types, label)] -> [(key, label)]; cleans up on failure."""
    out = []
    try:
        for name, allowed, label in fields:
            for f in request.files.getlist(name):
                if f and f.filename:
                    if len(out) >= MAX_FILES: raise storage.UploadError(f"At most {MAX_FILES} files per submission.")
                    out.append((storage.save_upload(f, allowed=allowed), label))
    except storage.UploadError as ex:
        errors.append(str(ex))
        for k, _ in out: storage.delete(k)
        return []
    return out

def attach(claim, saved):
    for key, label in saved:
        db.session.add(EvidenceFile(uploader_id=current_user.id, claim_id=claim.id, storage_key=key,
                                    mime_type=storage.mime_for(key), label=label))

@bp.route("/items/<kind>/<public_id>/claim", methods=["GET", "POST"])
@user_required
@limiter.limit("10/hour", methods=["POST"])
def create(kind, public_id):
    item = published_item(kind, public_id)
    poster = item.owner_id if kind == "missing" else item.finder_id
    if poster == current_user.id: abort(403)
    fk = {"missing": "missing_item_id", "found": "found_item_id"}[kind]
    dup = OwnershipClaim.query.filter_by(claimant_id=current_user.id, **{fk: item.id}).filter(
        OwnershipClaim.status.notin_(["rejected", "returned"])).first()
    if dup:
        flash("You already have an active claim on this item.", "error")
        return redirect(url_for("claims.detail", cid=dup.id))
    if request.method == "POST":
        f = request.form; errors = []
        explanation = f.get("explanation", "").strip()[:3000]
        serial = f.get("serial_number", "").strip()[:120] or None
        marks = f.get("identifying_marks", "").strip()[:2000] or None
        if not explanation: errors.append("Explain why this item is yours.")
        saved = store_files([("receipt", storage.IMAGES_AND_PDF, "receipt"), ("photos", storage.IMAGES, "photo"),
                             ("other", storage.IMAGES_AND_PDF, "other")], errors) if not errors else []
        if not errors and not (serial or marks or saved): errors.append("Provide at least one proof: a serial number, identifying marks or a file.")
        if errors:
            for m in errors: flash(m, "error")
            return render_template("claim_form.html", kind=kind, item=item, v=f), 400
        c = OwnershipClaim(claimant_id=current_user.id, explanation=explanation, serial_number=serial,
                           identifying_marks=marks, **{fk: item.id})
        db.session.add(c); db.session.flush(); attach(c, saved)
        notify(poster, "claim", f"New ownership claim on \u201c{item.title}\u201d.", url_for("claims.detail", cid=c.id))
        db.session.commit(); flash("Claim submitted. The reviewer will check your proof privately.", "success")
        return redirect(url_for("claims.detail", cid=c.id))
    return render_template("claim_form.html", kind=kind, item=item, v={})

@bp.route("/claims")
@user_required
def index():
    uid = current_user.id
    mine = OwnershipClaim.query.filter_by(claimant_id=uid).order_by(OwnershipClaim.created_at.desc()).all()
    m_ids = [i.id for i in MissingItem.query.filter_by(owner_id=uid)]; f_ids = [i.id for i in FoundItem.query.filter_by(finder_id=uid)]
    on_mine = OwnershipClaim.query.filter(db.or_(OwnershipClaim.missing_item_id.in_(m_ids), OwnershipClaim.found_item_id.in_(f_ids))
                                          ).order_by(OwnershipClaim.created_at.desc()).all()
    return render_template("claims.html", mine=mine, on_mine=on_mine, labels=vs.LABELS, item_of=vs.item_of)

@bp.route("/claims/<int:cid>")
@user_required
def detail(cid):
    c, role = load(cid); kind, item = vs.item_of(c)
    evs = EvidenceFile.query.filter_by(claim_id=c.id).order_by(EvidenceFile.created_at).all()
    return render_template("claim_detail.html", c=c, role=role, kind=kind, item=item, evs=evs, labels=vs.LABELS,
                           targets=[(k, vs.LABELS[k]) for k in ("under_review", "more_info_required", "approved", "rejected")])

@bp.route("/claims/<int:cid>/decide", methods=["POST"])
@user_required
def decide(cid):
    c, role = load(cid)
    if role != "reviewer": abort(403)
    new, note = request.form.get("status", ""), request.form.get("note", "").strip()[:1000]
    if new not in vs.REVIEWER_TO or c.status not in vs.REVIEWER_FROM: abort(400)
    if new in vs.NOTE_REQUIRED and not note:
        flash("Please add a note explaining your decision.", "error"); return redirect(url_for("claims.detail", cid=cid))
    c.status, c.decision_note = new, (note or c.decision_note)
    _, item = vs.item_of(c)
    notify(c.claimant_id, "claim_update", f"Your claim on \u201c{item.title}\u201d: {vs.LABELS[new]}.", url_for("claims.detail", cid=cid))
    db.session.commit(); flash("Decision recorded.", "success")
    return redirect(url_for("claims.detail", cid=cid))

@bp.route("/claims/<int:cid>/respond", methods=["POST"])
@user_required
def respond(cid):
    c, role = load(cid)
    if role != "claimant": abort(403)
    if c.status != "more_info_required": abort(400)
    text = request.form.get("text", "").strip()[:2000]; errors = []
    saved = store_files([("files", storage.IMAGES_AND_PDF, "other")], errors)
    if not text and not saved: errors.append("Add some information or a file.")
    if errors:
        for m in errors: flash(m, "error")
        return redirect(url_for("claims.detail", cid=cid))
    if text: c.explanation += f"\n\n[Update {datetime.now().strftime('%d %b %Y')}]: {text}"
    attach(c, saved); c.status = "under_review"
    _, item = vs.item_of(c)
    notify(vs.reviewer_id(c), "claim_update", f"Claimant sent more information on \u201c{item.title}\u201d.", url_for("claims.detail", cid=cid))
    db.session.commit(); flash("Information sent.", "success")
    return redirect(url_for("claims.detail", cid=cid))

@bp.route("/claims/<int:cid>/dispute", methods=["POST"])
@user_required
def dispute(cid):
    c, role = load(cid)
    if role != "claimant": abort(403)
    if c.status != "rejected": abort(400)
    reason = request.form.get("reason", "").strip()[:1000]
    if not reason:
        flash("Tell us why you are disputing the decision.", "error"); return redirect(url_for("claims.detail", cid=cid))
    c.status = "disputed"; c.explanation += f"\n\n[Dispute]: {reason}"
    _, item = vs.item_of(c)
    notify(vs.reviewer_id(c), "claim_update", f"A claim on \u201c{item.title}\u201d was disputed and escalated to administrators.", url_for("claims.detail", cid=cid))
    db.session.commit(); flash("Dispute submitted for administrator review.", "success")
    return redirect(url_for("claims.detail", cid=cid))

@bp.route("/claims/<int:cid>/handover", methods=["POST"])
@user_required
def handover(cid):
    c, role = load(cid)
    if c.status != "approved": abort(400)
    setattr(c, "owner_confirmed" if role == "reviewer" else "claimant_confirmed", True)
    _, item = vs.item_of(c)
    other = c.claimant_id if role == "reviewer" else vs.reviewer_id(c)
    if c.owner_confirmed and c.claimant_confirmed:
        c.status = "returned"; vs.mark_item_returned(c)
        notify(other, "claim_update", f"Handover of \u201c{item.title}\u201d confirmed by both sides. Item returned!", url_for("claims.detail", cid=cid))
        flash("Both sides confirmed. Item marked returned.", "success")
    else:
        notify(other, "claim_update", f"The other party confirmed handover of \u201c{item.title}\u201d. Please confirm too.", url_for("claims.detail", cid=cid))
        flash("Your confirmation is recorded. Waiting for the other party.", "success")
    db.session.commit()
    return redirect(url_for("claims.detail", cid=cid))

@bp.route("/claims/<int:cid>/evidence/<int:eid>")
@user_required
def evidence(cid, eid):
    c, _ = load(cid)
    ev = EvidenceFile.query.filter_by(id=eid, claim_id=c.id).first_or_404()
    fh = storage.open_file(ev.storage_key) or abort(404)
    r = send_file(fh, mimetype=ev.mime_type); r.headers["Cache-Control"] = "private, no-store"
    return r
