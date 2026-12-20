import re
from extensions import db
from models import User, MissingItem, FoundItem, Notification, SightingReport

def mk(email):
    u = User(email=email, full_name=email.split("@")[0]); u.set_password("password1")
    db.session.add(u); db.session.commit(); return u

def login(c, email):
    return c.post("/login", data=dict(email=email, password="password1"))

def test_dashboard_requires_login(client):
    assert client.get("/dashboard").status_code == 302

def test_admin_cannot_use_user_dashboard(client):
    client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123"))
    assert client.get("/dashboard").status_code == 403

def test_counts_are_scoped_to_user(client):
    a, b = mk("a@t.io"), mk("b@t.io")
    ma = MissingItem(owner_id=a.id, title="A item", status="published")
    db.session.add_all([ma, MissingItem(owner_id=b.id, title="B1"), MissingItem(owner_id=b.id, title="B2"),
                        FoundItem(finder_id=a.id, title="A found")]); db.session.commit()
    db.session.add(SightingReport(missing_item_id=ma.id, reporter_id=b.id, category="seen_used", description="x"))
    db.session.commit()
    login(client, "a@t.io")
    html = client.get("/dashboard").get_data(as_text=True)
    vals = re.findall(r'data-count="(\d+)"', html)
    assert vals == ["1", "1", "1", "0", "0"]          # missing, found, sightings, claims, returned
    assert "B1" not in html and "A item" in html

def test_notification_access_control(client):
    a, b = mk("a@t.io"), mk("b@t.io")
    n = Notification(user_id=b.id, kind="sighting", text="secret"); db.session.add(n); db.session.commit()
    login(client, "a@t.io")
    assert client.post(f"/notifications/{n.id}/read").status_code == 404
    assert "secret" not in client.get("/notifications").get_data(as_text=True)
    assert db.session.get(Notification, n.id).read is False

def test_mark_read_and_all(client):
    a = mk("a@t.io")
    db.session.add_all([Notification(user_id=a.id, kind="k", text="1"), Notification(user_id=a.id, kind="k", text="2")]); db.session.commit()
    login(client, "a@t.io")
    client.post("/notifications/read-all")
    assert Notification.query.filter_by(user_id=a.id, read=False).count() == 0

def test_profile_update_and_password_change(client):
    mk("a@t.io"); login(client, "a@t.io")
    assert client.post("/profile", data=dict(full_name="New Name", city="Chennai")).status_code == 302
    u = User.query.filter_by(email="a@t.io").first()
    assert u.full_name == "New Name" and u.profile.city == "Chennai"
    bad = client.post("/profile", data=dict(full_name="X", current_password="wrong", new_password="newpassword1"))
    assert bad.status_code == 400 and u.check_password("password1")
    client.post("/profile", data=dict(full_name="X", current_password="password1", new_password="newpassword1"))
    assert User.query.filter_by(email="a@t.io").first().check_password("newpassword1")
