"""Missing + found item workflows (shared logic; `kind` is 'missing' or 'found')."""
from datetime import datetime, date
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file, current_app
from flask_login import current_user
from extensions import db
from models import (MissingItem, FoundItem, ItemImage, ItemCategory, AdminUser,
                    SightingReport, OwnershipClaim, SavedItem)
from routes.dashboard import user_required
from services import storage_service as storage

bp = Blueprint("items", __name__)
MAX_IMAGES = 5
KINDS = {
    "missing": dict(model=MissingItem, owner="owner_id", fk="missing_item_id", label="Missing", done="recovered",
                    date_label="Date missing", place="Last seen location"),
    "found": dict(model=FoundItem, owner="finder_id", fk="found_item_id", label="Found", done="returned",
                  date_label="Date found", place="Found location"),
}

def spec(kind): return KINDS.get(kind) or abort(404)
def is_admin(): return current_user.is_authenticated and isinstance(current_user._get_current_object(), AdminUser)
def is_owner(item, s): return current_user.is_authenticated and not is_admin() and getattr(item, s["owner"]) == current_user.id
def categories(): return ItemCategory.query.filter_by(enabled=True).order_by(ItemCategory.name).all()
def images_of(item, s): return ItemImage.query.filter_by(**{s["fk"]: item.id}).all()

def load(kind, public_id):
    s = spec(kind)
    return s, s["model"].query.filter_by(public_id=public_id).first_or_404()

def load_owned(kind, public_id):
    s, item = load(kind, public_id)
    if not is_owner(item, s): abort(403)   # ownership check on every action
    return s, item

def public_coords(item):
    """Approximate (~1 km) coordinates for public display; exact point never exposed."""
    return (round(item.lat, 2), round(item.lng, 2)) if item.lat is not None and item.lng is not None else (None, None)

def parse(f, kind):
    e, d = [], {}
    d["title"] = f.get("title", "").strip()[:150]
    if not d["title"]: e.append("Title is required.")
    cat = db.session.get(ItemCategory, int(f["category_id"])) if f.get("category_id", "").isdigit() else None
    if not cat or not cat.enabled: e.append("Choose a valid category.")
    d["category_id"] = cat.id if cat else None
    d["description"] = f.get("description", "").strip()[:3000]
    if not d["description"]: e.append("Description is required.")
    for k, n in (("brand", 80), ("color", 40), ("location_text", 200)): d[k] = f.get(k, "").strip()[:n] or None
    d["private_details"] = f.get("private_details", "").strip()[:2000] or None
    if kind == "found": d["storage_info"] = f.get("storage_info", "").strip()[:200] or None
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
        d["event_at"] = day
    except ValueError:
        e.append("Enter a valid date (and time, if given)."); d["event_at"] = None
    return d, e

def vals(item):
    if not item: return {}
    v = {k: ("" if getattr(item, k, None) is None else getattr(item, k)) for k in
         ("title", "category_id", "description", "brand", "color", "location_text", "lat", "lng", "private_details", "storage_info")}
    v["date"] = item.event_at.strftime("%Y-%m-%d") if item.event_at else ""
    v["time"] = item.event_at.strftime("%H:%M") if item.event_at else ""
    return v

def save_images(files, existing, errors):
    """Validate + store new uploads; returns saved keys (cleans up on any failure)."""
    files = [f for f in files if f and f.filename]
    if existing + len(files) > MAX_IMAGES: errors.append(f"You can attach at most {MAX_IMAGES} images."); return []
    saved = []
    try:
        for f in files: saved.append(storage.save_upload(f))
    except storage.UploadError as ex:
        errors.append(str(ex))
        for k in saved: storage.delete(k)
        return []
    return saved

def form_page(kind, s, item, v, status=200):
    return render_template("item_form.html", kind=kind, s=s, item=item, v=v, categories=categories(),
                           images=images_of(item, s) if item else [], max_images=MAX_IMAGES), status

@bp.route("/report/<kind>", methods=["GET", "POST"])
@user_required
def create(kind):
    s = spec(kind)
    if request.method == "POST":
        d, errors = parse(request.form, kind)
        keys = [] if errors else save_images(request.files.getlist("images"), 0, errors)
        if errors:
            for m in errors: flash(m, "error")
            return form_page(kind, s, None, request.form, 400)
        item = s["model"](**{s["owner"]: current_user.id}, **d,
                          status="published" if current_app.config["AUTO_PUBLISH"] else "pending_review")
        db.session.add(item); db.session.flush()
        for k in keys: db.session.add(ItemImage(**{s["fk"]: item.id}, storage_key=k))
        db.session.commit()
        if item.status == "published":
            from services.item_matching import on_published
            on_published(kind, item)
        flash("Report submitted." + ("" if item.status == "published" else " It will appear publicly after review."), "success")
        return redirect(url_for("items.detail", kind=kind, public_id=item.public_id))
    return form_page(kind, s, None, {})

@bp.route("/items/<kind>")
def browse(kind):
    s = spec(kind); M = s["model"]; a = request.args
    q = M.query.filter_by(status="published")
    if a.get("q"):
        t = a["q"].strip()[:100]
        q = q.filter(db.or_(*[getattr(M, c).icontains(t, autoescape=True) for c in ("title", "description", "brand", "color", "location_text")]))
    if a.get("category", "").isdigit(): q = q.filter(M.category_id == int(a["category"]))
    for key, op in (("from", "__ge__"), ("to", "__le__")):
        try: q = q.filter(getattr(M.event_at, op)(datetime.strptime(a[key], "%Y-%m-%d"))) if a.get(key) else q
        except ValueError: pass
    items = q.order_by(M.created_at.desc()).limit(60).all()
    thumbs = {i.id: ItemImage.query.filter_by(**{s["fk"]: i.id}).first() for i in items}
    return render_template("browse.html", kind=kind, s=s, items=items, thumbs=thumbs, categories=categories(), args=a)

@bp.route("/items/<kind>/<public_id>")
def detail(kind, public_id):
    s, item = load(kind, public_id)
    if item.status != "published" and not (is_owner(item, s) or is_admin()): abort(404)
    lat, lng = public_coords(item)
    return render_template("item_details.html", kind=kind, s=s, item=item, owner=is_owner(item, s),
                           images=images_of(item, s), lat=lat, lng=lng)

@bp.route("/items/<kind>/<public_id>/edit", methods=["GET", "POST"])
@user_required
def edit(kind, public_id):
    s, item = load_owned(kind, public_id)
    if request.method == "POST":
        d, errors = parse(request.form, kind)
        imgs = images_of(item, s); remove = {int(x) for x in request.form.getlist("remove_images") if x.isdigit()}
        keep = len([i for i in imgs if i.id not in remove])
        keys = [] if errors else save_images(request.files.getlist("images"), keep, errors)
        if errors:
            for m in errors: flash(m, "error")
            return form_page(kind, s, item, request.form, 400)
        for k, val in d.items(): setattr(item, k, val)
        for i in imgs:
            if i.id in remove: storage.delete(i.storage_key); db.session.delete(i)
        for k in keys: db.session.add(ItemImage(**{s["fk"]: item.id}, storage_key=k))
        if item.status == "rejected": item.status = "pending_review"
        db.session.commit(); flash("Report updated.", "success")
        return redirect(url_for("items.detail", kind=kind, public_id=item.public_id))
    return form_page(kind, s, item, vals(item))

@bp.route("/items/<kind>/<public_id>/delete", methods=["POST"])
@user_required
def delete(kind, public_id):
    s, item = load_owned(kind, public_id)
    fk = s["fk"]
    busy = OwnershipClaim.query.filter_by(**{fk: item.id}).count() + (SightingReport.query.filter_by(missing_item_id=item.id).count() if kind == "missing" else 0)
    if busy:
        flash("This report has claims or sightings and can't be deleted. Mark it closed instead.", "error")
        return redirect(url_for("items.detail", kind=kind, public_id=public_id))
    for i in images_of(item, s): storage.delete(i.storage_key); db.session.delete(i)
    SavedItem.query.filter_by(**{fk: item.id}).delete()
    db.session.delete(item); db.session.commit(); flash("Report deleted.", "success")
    return redirect(url_for("items.my_reports"))

@bp.route("/items/<kind>/<public_id>/resolve", methods=["POST"])
@user_required
def resolve(kind, public_id):
    s, item = load_owned(kind, public_id)
    if item.status not in ("published", "under_investigation"):
        flash("Only published reports can be marked " + s["done"] + ".", "error")
    else:
        item.status = s["done"]; db.session.commit(); flash(f"Marked as {s['done']}.", "success")
    return redirect(url_for("items.detail", kind=kind, public_id=public_id))

@bp.route("/my-reports")
@user_required
def my_reports():
    return render_template("my_reports.html",
        missing=MissingItem.query.filter_by(owner_id=current_user.id).order_by(MissingItem.created_at.desc()).all(),
        found=FoundItem.query.filter_by(finder_id=current_user.id).order_by(FoundItem.created_at.desc()).all())

@bp.route("/media/<int:img_id>")
def media(img_id):
    """Authorised image access: public only when the parent item is published."""
    img = db.get_or_404(ItemImage, img_id)
    kind = "missing" if img.missing_item_id else "found"
    s = KINDS[kind]; item = db.session.get(s["model"], getattr(img, s["fk"]))
    if not item or (item.status != "published" and not (is_owner(item, s) or is_admin())): abort(404)
    fh = storage.open_file(img.storage_key)
    if not fh: abort(404)
    return send_file(fh, mimetype=storage.mime_for(img.storage_key))

@bp.route("/items/<kind>/<public_id>/save", methods=["POST"])
@user_required
def toggle_save(kind, public_id):
    s, item = load(kind, public_id)
    if item.status != "published": abort(404)
    row = SavedItem.query.filter_by(user_id=current_user.id, **{s["fk"]: item.id}).first()
    if row: db.session.delete(row); flash("Removed from saved items.", "success")
    else: db.session.add(SavedItem(user_id=current_user.id, **{s["fk"]: item.id})); flash("Saved.", "success")
    db.session.commit()
    return redirect(url_for("items.detail", kind=kind, public_id=public_id))

@bp.route("/saved")
@user_required
def saved():
    rows = SavedItem.query.filter_by(user_id=current_user.id).order_by(SavedItem.created_at.desc()).all()
    out = []
    for r in rows:
        kind, it = ("missing", db.session.get(MissingItem, r.missing_item_id)) if r.missing_item_id else ("found", db.session.get(FoundItem, r.found_item_id))
        if it and it.status == "published": out.append((kind, it))
    return render_template("saved.html", rows=out)
