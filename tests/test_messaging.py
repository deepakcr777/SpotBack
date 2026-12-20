import io
from flask import g
from extensions import db
from models import (User, MissingItem, FoundItem, Conversation, Message, Notification, SightingReport,
                    OwnershipClaim, ContentReport)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

def mk(email):
    u = User(email=email, full_name=email.split("@")[0]); u.set_password("password1"); db.session.add(u); db.session.commit(); return u
def as_user(c, email):
    c.post("/logout"); g.pop("_login_user", None); c.post("/login", data=dict(email=email, password="password1"))
def setup():
    a, b = mk("finder@t.io"), mk("seeker@t.io"); mk("other@t.io")
    i = FoundItem(finder_id=a.id, title="Red Scarf", status="published"); db.session.add(i); db.session.commit(); return a, b, i
def start(c, kind, ref): return c.post("/messages/start", data=dict(kind=kind, ref=ref))
def convo(client):
    a, b, i = setup(); as_user(client, "seeker@t.io"); start(client, "found", i.public_id); return a, b, Conversation.query.one()
def send(c, cid, body="hello", file=None):
    d = dict(body=body)
    if file: d["attachment"] = (io.BytesIO(file[0]), file[1])
    return c.post(f"/messages/{cid}/send", data=d, content_type="multipart/form-data")

def test_start_from_item_dedupes_and_rules(client):
    a, b, i = setup(); as_user(client, "seeker@t.io")
    assert start(client, "found", i.public_id).status_code == 302; start(client, "found", i.public_id)
    assert Conversation.query.count() == 1 and len(Conversation.query.one().members) == 2
    as_user(client, "finder@t.io"); assert start(client, "found", i.public_id).status_code == 403
    assert start(client, "found", "nope").status_code == 404 and start(client, "bogus", "1").status_code == 404

def test_send_read_unread_and_notification(client):
    a, b, c = convo(client)
    assert send(client, c.id).status_code == 302
    assert Notification.query.filter_by(user_id=a.id, kind="message").count() == 1
    as_user(client, "finder@t.io")
    assert b'<b class="dot">1</b>' in client.get("/messages").data                 # unread in list/badge
    assert b"hello" in client.get(f"/messages/{c.id}").data
    assert Message.query.one().read_at is not None

def test_only_participants_can_access(client):
    a, b, c = convo(client); send(client, c.id); mid = Message.query.one().id
    as_user(client, "other@t.io")
    for method, path in [("get", f"/messages/{c.id}"), ("post", f"/messages/{c.id}/send"), ("post", f"/messages/{c.id}/block"),
                         ("post", f"/messages/{c.id}/report"), ("get", f"/messages/{c.id}/attachment/{mid}")]:
        assert getattr(client, method)(path).status_code == 404, path
    assert Message.query.count() == 1
    g.pop("_login_user", None); client.post("/logout"); assert client.get(f"/messages/{c.id}").status_code == 302
    client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123")); assert client.get("/messages").status_code == 403

def test_attachments_validated_and_protected(client):
    a, b, c = convo(client)
    send(client, c.id, body="", file=(PNG, "x.png")); m = Message.query.one(); assert m.attachment_key
    send(client, c.id, body="x", file=(b"<script>", "x.png")); assert Message.query.count() == 1
    send(client, c.id, body=""); assert Message.query.count() == 1
    assert client.get(f"/messages/{c.id}/attachment/{m.id}").status_code == 200
    as_user(client, "other@t.io"); assert client.get(f"/messages/{c.id}/attachment/{m.id}").status_code == 404

def test_block_unblock_and_report(client):
    a, b, c = convo(client)
    client.post(f"/messages/{c.id}/block"); assert send(client, c.id).status_code == 403
    as_user(client, "finder@t.io"); assert send(client, c.id).status_code == 403          # blocked both ways
    assert client.post(f"/messages/{c.id}/unblock").status_code == 400                    # only blocker can unblock
    as_user(client, "seeker@t.io"); client.post(f"/messages/{c.id}/unblock"); assert send(client, c.id).status_code == 302
    assert Message.query.count() == 1
    client.post(f"/messages/{c.id}/report", data=dict(reason="spam"))
    assert ContentReport.query.one().target_type == "conversation"

def test_search_is_scoped(client):
    a, b, c = convo(client); send(client, c.id, body="blue umbrella")
    assert b"Red Scarf" in client.get("/messages?q=umbrella").data and b"Red Scarf" not in client.get("/messages?q=zzz").data
    as_user(client, "other@t.io"); assert b"Red Scarf" not in client.get("/messages?q=umbrella").data

def test_start_from_sighting_and_claim_participants_only(client):
    a, b = mk("owner@t.io"), mk("rep@t.io"); mk("other@t.io")
    mi = MissingItem(owner_id=a.id, title="Bike", status="published"); db.session.add(mi); db.session.commit()
    s = SightingReport(missing_item_id=mi.id, reporter_id=b.id, category="carried", description="d"); db.session.add(s); db.session.commit()
    as_user(client, "other@t.io"); assert start(client, "sighting", s.id).status_code == 404
    as_user(client, "owner@t.io"); assert start(client, "sighting", s.id).status_code == 302
    assert SightingReport.query.one().status == "contact_requested"
    as_user(client, "rep@t.io"); start(client, "sighting", s.id); assert Conversation.query.count() == 1
    fi = FoundItem(finder_id=a.id, title="W", status="published"); db.session.add(fi); db.session.commit()
    cl = OwnershipClaim(claimant_id=b.id, found_item_id=fi.id, explanation="mine"); db.session.add(cl); db.session.commit()
    as_user(client, "other@t.io"); assert start(client, "claim", cl.id).status_code == 404
    as_user(client, "owner@t.io"); assert start(client, "claim", cl.id).status_code == 302

def test_notification_open_and_dropdown(client):
    a = mk("a@t.io"); b = mk("b@t.io")
    n1 = Notification(user_id=a.id, kind="k", text="Dropdown note", link="/messages"); n2 = Notification(user_id=a.id, kind="k", text="evil", link="//evil.com")
    n3 = Notification(user_id=b.id, kind="k", text="zz-secret-note"); db.session.add_all([n1, n2, n3]); db.session.commit()
    as_user(client, "a@t.io"); html = client.get("/").get_data(as_text=True)
    assert "Dropdown note" in html and "zz-secret-note" not in html
    r = client.get(f"/notifications/{n1.id}/open"); assert r.status_code == 302 and r.headers["Location"].endswith("/messages")
    assert "evil.com" not in client.get(f"/notifications/{n2.id}/open").headers["Location"]
    assert client.get(f"/notifications/{n3.id}/open").status_code == 404
