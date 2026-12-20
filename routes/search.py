"""Unified search, map data API and match viewing."""
from datetime import datetime, timedelta
from flask import Blueprint, render_template, request, jsonify, url_for
from flask_login import current_user
from extensions import db
from models import MissingItem, FoundItem, SightingReport, ItemCategory, User
from routes.dashboard import user_required
from routes.items import load_owned, public_coords, categories
from routes.sightings import CATEGORIES as S_CATS, STATUSES as S_STATUSES
from services import item_matching as matching

bp = Blueprint("search", __name__)

def is_user(): return current_user.is_authenticated and isinstance(current_user._get_current_object(), User)
def day(s):
    try: return datetime.strptime(s, "%Y-%m-%d")
    except (ValueError, TypeError): return None

def text_filter(q, cols, t):
    return q.filter(db.or_(*[c.icontains(t[:100], autoescape=True) for c in cols])) if t else q

def date_filter(q, col, a):
    lo, hi = day(a.get("from")), day(a.get("to"))
    if lo: q = q.filter(col >= lo)
    if hi: q = q.filter(col < hi + timedelta(days=1))
    return q

def item_query(M, a):
    q = M.query.filter_by(status="published")
    q = text_filter(q, [M.title, M.description, M.brand, M.color, M.location_text], a.get("q", "").strip())
    if a.get("category", "").isdigit(): q = q.filter(M.category_id == int(a["category"]))
    if a.get("area"): q = q.filter(M.location_text.icontains(a["area"].strip()[:100], autoescape=True))
    return date_filter(q, M.event_at, a)

def sighting_query(a):
    """Sightings are private: only the item's owner or the reporter can search them."""
    if not is_user(): return None
    uid = current_user.id; S = SightingReport
    q = S.query.join(MissingItem, S.missing_item_id == MissingItem.id).filter(db.or_(MissingItem.owner_id == uid, S.reporter_id == uid))
    q = text_filter(q, [S.description, S.location_text, MissingItem.title], a.get("q", "").strip())
    if a.get("category", "").isdigit(): q = q.filter(MissingItem.category_id == int(a["category"]))
    if a.get("area"): q = q.filter(S.location_text.icontains(a["area"].strip()[:100], autoescape=True))
    if a.get("status") in S_STATUSES: q = q.filter(S.status == a["status"])
    return date_filter(q, S.seen_at, a)

def wanted(a): return {"missing", "found", "sightings"} if a.get("type", "all") == "all" else {a.get("type")}

@bp.route("/search")
def search():
    a = request.args; w = wanted(a)
    missing = item_query(MissingItem, a).order_by(MissingItem.created_at.desc()).limit(30).all() if "missing" in w else []
    found = item_query(FoundItem, a).order_by(FoundItem.created_at.desc()).limit(30).all() if "found" in w else []
    sq = sighting_query(a) if "sightings" in w else None
    sightings = sq.order_by(SightingReport.created_at.desc()).limit(30).all() if sq is not None else []
    return render_template("search.html", a=a, missing=missing, found=found, sightings=sightings, categories=categories(),
                           s_cats=S_CATS, s_statuses=S_STATUSES, user=is_user())

@bp.route("/map")
def map_page():
    return render_template("map.html", categories=categories(), user=is_user())

@bp.route("/api/map")
def map_data():
    a = request.args; w = wanted(a); out = []
    for kind, M in (("missing", MissingItem), ("found", FoundItem)):
        if kind not in w: continue
        for i in item_query(M, a).filter(M.lat.isnot(None), M.lng.isnot(None)).limit(300):
            lat, lng = public_coords(i)       # always approximate
            out.append(dict(kind=kind, title=i.title, lat=lat, lng=lng, category=i.category.name if i.category else "",
                            when=i.event_at.strftime("%d %b %Y") if i.event_at else "", url=url_for("items.detail", kind=kind, public_id=i.public_id)))
    if "sightings" in w:
        sq = sighting_query(a)
        for s in (sq.filter(SightingReport.lat.isnot(None), SightingReport.lng.isnot(None)).limit(300) if sq is not None else []):
            out.append(dict(kind="sighting", title=s.item.title, lat=round(s.lat, 2), lng=round(s.lng, 2), category=S_CATS[s.category],
                            when=s.seen_at.strftime("%d %b %Y") if s.seen_at else "", url=url_for("sightings.detail", sid=s.id)))
    return jsonify(out)

@bp.route("/matches/<kind>/<public_id>")
@user_required
def matches(kind, public_id):
    s, item = load_owned(kind, public_id)      # owner-only
    found = matching.matches_for_missing(item) if kind == "missing" else matching.matches_for_found(item)
    return render_template("matches.html", kind=kind, item=item, results=found, other="found" if kind == "missing" else "missing")
