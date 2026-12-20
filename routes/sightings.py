"""Item sighting reports: private, unverified leads sent to the owner of a missing item."""
from datetime import datetime, date
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file
from flask_login import current_user
from extensions import db, limiter
from models import MissingItem, SightingReport, EvidenceFile
from routes.dashboard import user_required
from services import storage_service as storage
from services.notification_service import notify

bp = Blueprint("sightings", __name__)
CATEGORIES = {"seen_used": "Item seen being used by someone", "carried": "Item seen being carried",
              "at_location": "Item seen at a specific location", "displayed": "Item seen being displayed",
              "sold": "Item seen being sold", "other": "Other relevant sighting"}
STATUSES = {"new": "New Report", "under_review": "Under Review", "contact_requested": "Contact Requested",
            "useful_lead": "Useful Lead", "not_relevant": "Not Relevant", "resolved": "Resolved"}
NOTIFY_REPORTER = {"useful_lead", "contact_requested"}

def parse(f):
    e, d = [], {}
    d["category"] = f.get("category", "")
    if d["category"] not in CATEGORIES: e.append("Choose a sighting category.")
    d["description"] = f.get("description", "").strip()[:3000]
    if not d["description"]: e.append("Describe what you observed.")
    d["notes"] = f.get("notes", "").strip()[:1000] or None
    d["location_text"] = f.get("location_text", "").strip()[:200] or None
    d["lat"] = d["lng"] = None
    if f.get("lat") and f.get("lng"):
        try:
            la, ln = float(f["lat"]), float(f["lng"])
            if -90 <= la <= 90 and -180 <= ln <= 180: d["lat"], d["lng"] = la, ln
            else: e.append("Map location is out of range.")
        except ValueError: e.append("Map location is invalid.")
    try:
        day = datetime.strptime(f.get("date", ""), "%Y-%m-%d")
        if day.date() > date.today(): e.append("Date cannot be in the future.")
        if f.get("time"):
            t = datetime.strptime(f["time"], "%H:%M"); day = day.replace(hour=t.hour, minute=t.minute)
        d["seen_at"] = day
    except ValueError:
        e.append("Enter a valid date (and time, if given)."); d["seen_at"] = None
    return d, e

def load(sid):
    """Only the item's owner and the reporter may touch a sighting; everyone else gets a 404."""
    s = db.get_or_404(SightingReport, sid)
    owner = s.item.owner_id == current_user.id
    if not (owner or s.reporter_id == current_user.id): abort(404)
    return s, owner

@bp.route("/items/missing/<public_id>/sighting", methods=["GET", "POST"])
@user_required
@limiter.limit("10/hour", methods=["POST"])
def report(public_id):
    item = MissingItem.query.filter_by(public_id=public_id, status="published").first_or_404()
    if item.owner_id == current_user.id: abort(403)   # owners can't report on their own item
    if request.method == "POST":
        d, errors = parse(request.form)
        key = None
        up = request.files.get("photo")
        if not errors and up and up.filename:
            try: key = storage.save_upload(up)
            except storage.UploadError as ex: errors.append(str(ex))
        if errors:
            for m in errors: flash(m, "error")
            return render_template("sighting_form.html", item=item, cats=CATEGORIES, v=request.form), 400
        s = SightingReport(missing_item_id=item.id, reporter_id=current_user.id, **d)
        db.session.add(s); db.session.flush()
        if key: db.session.add(EvidenceFile(uploader_id=current_user.id, sighting_id=s.id, storage_key=key, mime_type=storage.mime_for(key)))
        notify(item.owner_id, "sighting", f"New sighting reported for \u201c{item.title}\u201d (unverified lead).", url_for("sightings.detail", sid=s.id))
        db.session.commit()
        flash("Sighting sent privately to the owner. Thank you!", "success")
        return redirect(url_for("sightings.detail", sid=s.id))
    return render_template("sighting_form.html", item=item, cats=CATEGORIES, v={})

@bp.route("/sightings")
@user_required
def index():
    uid = current_user.id
    on_mine = (SightingReport.query.join(MissingItem).filter(MissingItem.owner_id == uid)
               .order_by(SightingReport.created_at.desc()).all())
    sent = SightingReport.query.filter_by(reporter_id=uid).order_by(SightingReport.created_at.desc()).all()
    return render_template("sightings.html", on_mine=on_mine, sent=sent, cats=CATEGORIES, statuses=STATUSES)

@bp.route("/sightings/<int:sid>")
@user_required
def detail(sid):
    s, owner = load(sid)
    shared = bool(s.reporter.profile and s.reporter.profile.share_contact)
    reporter_name = s.reporter.full_name if shared else "Anonymous reporter"
    ev = EvidenceFile.query.filter_by(sighting_id=s.id).first()
    return render_template("sighting_detail.html", s=s, owner=owner, reporter_name=reporter_name, ev=ev,
                           cats=CATEGORIES, statuses=STATUSES)

@bp.route("/sightings/<int:sid>/status", methods=["POST"])
@user_required
def set_status(sid):
    s, owner = load(sid)
    if not owner: abort(403)
    new = request.form.get("status", "")
    if new not in STATUSES: abort(400)
    s.status = new
    if new in NOTIFY_REPORTER:
        notify(s.reporter_id, "sighting_update", f"Your sighting for \u201c{s.item.title}\u201d was marked \u201c{STATUSES[new]}\u201d.",
               url_for("sightings.detail", sid=s.id))
    db.session.commit(); flash("Status updated.", "success")
    return redirect(url_for("sightings.detail", sid=s.id))

@bp.route("/sightings/<int:sid>/evidence")
@user_required
def evidence(sid):
    s, _ = load(sid)
    ev = EvidenceFile.query.filter_by(sighting_id=s.id).first_or_404()
    fh = storage.open_file(ev.storage_key) or abort(404)
    r = send_file(fh, mimetype=ev.mime_type)
    r.headers["Cache-Control"] = "private, no-store"
    return r
