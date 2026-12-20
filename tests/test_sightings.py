import io
from flask import g
from extensions import db
from models import User, MissingItem, Notification, SightingReport, EvidenceFile, UserProfile

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

def mk(email):
    u = User(email=email, full_name=email.split("@")[0]); u.set_password("password1"); db.session.add(u); db.session.commit(); return u
def as_user(c, email):
    c.post("/logout"); g.pop("_login_user", None); c.post("/login", data=dict(email=email, password="password1"))
def as_anon(c): c.post("/logout"); g.pop("_login_user", None)
def setup(status="published"):
    a, b = mk("owner@t.io"), mk("rep@t.io")
    i = MissingItem(owner_id=a.id, title="Blue Bike", status=status); db.session.add(i); db.session.commit(); return a, b, i
def data(**kw):
    d = dict(category="carried", description="Saw it near the station", date="2026-12-10", time="09:00", location_text="Station", lat="13.08", lng="80.27")
    d.update(kw); return d
def send(c, i, photo=None, **kw):
    d = data(**kw)
    if photo: d["photo"] = (io.BytesIO(photo), "p.png")
    return c.post(f"/items/missing/{i.public_id}/sighting", data=d, content_type="multipart/form-data")

def test_submit_notifies_owner_and_lists(client):
    a, b, i = setup(); as_user(client, "rep@t.io")
    assert send(client, i).status_code == 302
    s = SightingReport.query.one(); assert s.status == "new" and s.reporter_id == b.id
    n = Notification.query.one(); assert n.user_id == a.id and f"/sightings/{s.id}" in n.link
    as_user(client, "owner@t.io")
    assert b"Blue Bike" in client.get("/sightings").data
    assert b"Saw it near the station" in client.get(f"/sightings/{s.id}").data

def test_access_rules_on_submit(client):
    a, b, i = setup(); draft = MissingItem(owner_id=a.id, title="Draft", status="pending_review"); db.session.add(draft); db.session.commit()
    as_anon(client); assert send(client, i).status_code == 302            # login required
    as_user(client, "owner@t.io"); assert send(client, i).status_code == 403   # own item
    as_user(client, "rep@t.io"); assert send(client, draft).status_code == 404  # unpublished
    assert SightingReport.query.count() == 0
    client.post("/logout"); g.pop("_login_user", None)
    client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123")); assert send(client, i).status_code == 403

def test_validation_and_bad_upload(client):
    a, b, i = setup(); as_user(client, "rep@t.io")
    assert send(client, i, category="bogus").status_code == 400
    assert send(client, i, description="").status_code == 400
    assert send(client, i, date="2999-01-01").status_code == 400
    assert send(client, i, photo=b"<script>x</script>").status_code == 400
    assert SightingReport.query.count() == 0

def test_evidence_is_private(client):
    a, b, i = setup(); mk("other@t.io"); as_user(client, "rep@t.io"); send(client, i, photo=PNG)
    s = SightingReport.query.one(); assert EvidenceFile.query.count() == 1
    url = f"/sightings/{s.id}/evidence"
    assert client.get(url).status_code == 200                                 # reporter
    as_user(client, "owner@t.io"); assert client.get(url).status_code == 200  # owner
    as_user(client, "other@t.io"); assert client.get(url).status_code == 404 and client.get(f"/sightings/{s.id}").status_code == 404
    as_anon(client); assert client.get(url).status_code == 302

def test_status_update_permissions_and_reporter_notice(client):
    a, b, i = setup(); mk("other@t.io"); as_user(client, "rep@t.io"); send(client, i); sid = SightingReport.query.one().id
    assert client.post(f"/sightings/{sid}/status", data=dict(status="resolved")).status_code == 403
    as_user(client, "other@t.io"); assert client.post(f"/sightings/{sid}/status", data=dict(status="resolved")).status_code == 404
    as_user(client, "owner@t.io")
    assert client.post(f"/sightings/{sid}/status", data=dict(status="nonsense")).status_code == 400
    assert client.post(f"/sightings/{sid}/status", data=dict(status="useful_lead")).status_code == 302
    assert SightingReport.query.one().status == "useful_lead"
    assert Notification.query.filter_by(user_id=b.id, kind="sighting_update").count() == 1

def test_reporter_identity_hidden_unless_shared(client):
    a, b, i = setup(); as_user(client, "rep@t.io"); send(client, i); sid = SightingReport.query.one().id
    as_user(client, "owner@t.io"); html = client.get(f"/sightings/{sid}").get_data(as_text=True)
    assert "Anonymous reporter" in html and "rep@t.io" not in html
    db.session.add(UserProfile(user_id=b.id, share_contact=True)); db.session.commit()
    assert "rep" in client.get(f"/sightings/{sid}").get_data(as_text=True) and "rep@t.io" not in client.get(f"/sightings/{sid}").get_data(as_text=True)

def test_public_page_has_report_button_only_for_others(client):
    a, b, i = setup(); as_user(client, "rep@t.io")
    assert b"Report a Sighting" in client.get(f"/items/missing/{i.public_id}").data
    as_user(client, "owner@t.io"); assert b"Report a Sighting" not in client.get(f"/items/missing/{i.public_id}").data
