from datetime import datetime
from flask import g
from extensions import db
from models import User, MissingItem, FoundItem, SightingReport, ItemCategory, Notification
from services import item_matching as im

def mk(email):
    u = User(email=email, full_name=email.split("@")[0]); u.set_password("password1"); db.session.add(u); db.session.commit(); return u
def as_user(c, email):
    c.post("/logout"); g.pop("_login_user", None); c.post("/login", data=dict(email=email, password="password1"))
def as_anon(c): c.post("/logout"); g.pop("_login_user", None)
def pair(**kw):
    a, b = mk("owner@t.io"), mk("finder@t.io")
    m = dict(owner_id=a.id, title="Black Dell Laptop", category_id=1, brand="Dell", color="black", description="Dell XPS laptop with stickers",
             lat=13.0827, lng=80.2707, event_at=datetime(2026, 12, 1), status="published", location_text="Central Library")
    f = dict(finder_id=b.id, title="Dell laptop found", category_id=1, brand="Dell", color="black", description="laptop with stickers, Dell",
             lat=13.09, lng=80.27, event_at=datetime(2026, 12, 3), status="published", location_text="Central Library")
    m.update(kw.get("m", {})); f.update(kw.get("f", {}))
    mi, fi = MissingItem(**m), FoundItem(**f); db.session.add_all([mi, fi]); db.session.commit(); return a, b, mi, fi

def test_strong_match_is_explained(client):
    _, _, mi, fi = pair(); r = im.score_pair(mi, fi)
    assert r["level"] == "High" and r["score"] >= 65
    text = " ".join(r["reasons"]); assert "Same category" in text and "Same brand" in text and "km apart" in text

def test_implausible_pairs_excluded(client):
    db.session.add(ItemCategory(name="Bags")); db.session.commit()
    _, _, mi, fi = pair(f=dict(category_id=2)); assert im.score_pair(mi, fi) is None            # category differs
    fi.category_id = 1; fi.event_at = datetime(2026, 11, 1); assert im.score_pair(mi, fi) is None   # found before missing
    fi.event_at = datetime(2026, 12, 3); fi.lat, fi.lng, fi.color = 28.6, 77.2, "red"
    far = im.score_pair(mi, fi); assert far is None or far["score"] <= 44    # ~2000 km apart can never be a notifiable match

def test_private_details_not_used(client):
    _, _, mi, fi = pair(m=dict(private_details="SN-777"), f=dict(private_details="SN-777"))
    base = im.score_pair(mi, fi)["score"]; mi.private_details = None; fi.private_details = None
    assert im.score_pair(mi, fi)["score"] == base

def test_matches_page_owner_only_and_published_only(client):
    a, b, mi, fi = pair(); draft = FoundItem(finder_id=b.id, title="Dell laptop draft", category_id=1, brand="Dell", status="pending_review"); db.session.add(draft); db.session.commit()
    as_user(client, "owner@t.io"); html = client.get(f"/matches/missing/{mi.public_id}").get_data(as_text=True)
    assert "Dell laptop found" in html and "draft" not in html and "possible" in html.lower()
    as_user(client, "finder@t.io"); assert client.get(f"/matches/missing/{mi.public_id}").status_code == 403

def test_on_published_notifies_once(client):
    a, b, mi, fi = pair()
    im.on_published("found", fi); im.on_published("found", fi); im.on_published("missing", mi)
    assert Notification.query.filter_by(user_id=a.id, kind="match").count() == 1
    weak = FoundItem(finder_id=b.id, title="Dell charger", category_id=1, status="published", event_at=datetime(2026, 12, 4), color="red"); db.session.add(weak); db.session.commit()
    n = Notification.query.count(); im.on_published("found", weak); assert Notification.query.count() == n

def test_auto_publish_triggers_match_notification(client):
    a, b, mi, fi = pair(f=dict(status="pending_review")); FoundItem.query.delete(); db.session.commit()
    client.application.config["AUTO_PUBLISH"] = True; as_user(client, "finder@t.io")
    client.post("/report/found", data=dict(title="Dell laptop found", category_id="1", description="laptop with stickers, Dell", brand="Dell", color="black",
                date="2026-12-03", location_text="Central Library", lat="13.09", lng="80.27"), content_type="multipart/form-data")
    assert Notification.query.filter_by(user_id=a.id, kind="match").count() == 1

def test_search_filters_and_publication(client):
    a, b, mi, fi = pair(); db.session.add(MissingItem(owner_id=a.id, title="Hidden draft laptop", category_id=1, status="pending_review")); db.session.commit()
    h = client.get("/search?q=laptop").get_data(as_text=True)
    assert "Black Dell Laptop" in h and "Dell laptop found" in h and "Hidden draft" not in h
    assert "Black Dell Laptop" not in client.get("/search?type=found&q=laptop").get_data(as_text=True)
    assert "Black Dell Laptop" in client.get("/search?type=missing&area=library&category=1").get_data(as_text=True)
    assert "Black Dell Laptop" not in client.get("/search?from=2026-12-02").get_data(as_text=True)
    assert "Black Dell Laptop" in client.get("/search?from=2026-12-01&to=2026-12-01").get_data(as_text=True)
    assert client.get("/search?from=garbage&to=zzz&category=abc").status_code == 200

def test_sightings_search_is_private(client):
    a, b, mi, fi = pair(); mk("other@t.io")
    db.session.add(SightingReport(missing_item_id=mi.id, reporter_id=b.id, category="carried", description="spotted at the cafe", location_text="Cafe", seen_at=datetime(2026, 12, 5))); db.session.commit()
    for who, expect in (("owner@t.io", True), ("finder@t.io", True), ("other@t.io", False)):
        as_user(client, who); assert ("spotted" in client.get("/search?type=sightings&q=cafe").get_data(as_text=True) or "Black Dell Laptop" in client.get("/search?type=sightings&q=cafe").get_data(as_text=True)) == expect, who
    as_anon(client); assert "Black Dell Laptop" not in client.get("/search?type=sightings").get_data(as_text=True)

def test_map_api_privacy(client):
    a, b, mi, fi = pair(); db.session.add(MissingItem(owner_id=a.id, title="Draft", category_id=1, status="pending_review", lat=1.0, lng=1.0))
    db.session.add(MissingItem(owner_id=a.id, title="No coords", category_id=1, status="published")); db.session.commit()
    db.session.add(SightingReport(missing_item_id=mi.id, reporter_id=b.id, category="carried", description="x", lat=13.0831, lng=80.2711)); db.session.commit()
    raw = client.get("/api/map").get_data(as_text=True)
    assert "13.08" in raw and "13.0827" not in raw and "Draft" not in raw and "No coords" not in raw and "sighting" not in raw   # anon: no sightings
    as_user(client, "owner@t.io"); data = client.get("/api/map").get_json()
    sg = [d for d in data if d["kind"] == "sighting"]; assert len(sg) == 1 and sg[0]["lat"] == 13.08
    as_user(client, "finder@t.io"); assert len([d for d in client.get("/api/map").get_json() if d["kind"] == "sighting"]) == 1
    assert client.get("/api/map?type=found").get_json() and all(d["kind"] == "found" for d in client.get("/api/map?type=found").get_json())

def test_map_page_public(client):
    assert client.get("/map").status_code == 200
