import io, os
from datetime import datetime
from flask import g
import pytest
from extensions import db
from models import (User, AdminUser, MissingItem, FoundItem, SightingReport, OwnershipClaim, EvidenceFile, ItemCategory, ItemImage,
                    Conversation, ConversationMember, Message, ContentReport, AdminActivityLog, Notification, WebsiteSetting)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

def mk(email):
    u = User(email=email, full_name=email.split("@")[0]); u.set_password("password1"); db.session.add(u); db.session.commit(); return u
def reset(c): c.post("/logout"); g.pop("_login_user", None)
def as_user(c, e): reset(c); c.post("/login", data=dict(email=e, password="password1"))
def as_admin(c): reset(c); assert c.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123")).status_code == 302
def world(client):
    a, b = mk("owner@t.io"), mk("rep@t.io")
    mi = MissingItem(owner_id=a.id, title="Bike", category_id=1, description="red", status="pending_review"); fi = FoundItem(finder_id=b.id, title="Wallet", category_id=1, status="published")
    db.session.add_all([mi, fi]); db.session.commit()
    s = SightingReport(missing_item_id=mi.id, reporter_id=b.id, category="carried", description="seen"); cl = OwnershipClaim(claimant_id=a.id, found_item_id=fi.id, explanation="mine", status="disputed")
    conv = Conversation(subject="x"); db.session.add_all([s, cl, conv]); db.session.flush()
    db.session.add_all([ConversationMember(conversation_id=conv.id, user_id=a.id), ConversationMember(conversation_id=conv.id, user_id=b.id), Message(conversation_id=conv.id, sender_id=a.id, body="hi there")])
    rep = ContentReport(reporter_id=b.id, target_type="conversation", target_id=conv.id, reason="spam"); db.session.add(rep); db.session.commit()
    return dict(a=a, b=b, mi=mi, fi=fi, s=s, cl=cl, conv=conv, rep=rep)

def routes(w):
    gets = ["/admin/dashboard", "/admin/users", f"/admin/users/{w['a'].id}", "/admin/items", f"/admin/items/missing/{w['mi'].public_id}/edit", "/admin/sightings", f"/admin/sightings/{w['s'].id}",
            "/admin/claims", f"/admin/claims/{w['cl'].id}", "/admin/messages", f"/admin/messages/{w['conv'].id}", "/admin/categories", "/admin/reports", "/admin/notifications", "/admin/analytics", "/admin/settings", "/admin/activity-logs"]
    posts = [f"/admin/users/{w['a'].id}/status", f"/admin/users/{w['a'].id}/delete", f"/admin/items/missing/{w['mi'].public_id}/status", f"/admin/items/missing/{w['mi'].public_id}/delete",
             f"/admin/sightings/{w['s'].id}/flag", f"/admin/sightings/{w['s'].id}/delete", f"/admin/claims/{w['cl'].id}/decide", f"/admin/reports/{w['rep'].id}/resolve",
             "/admin/categories/1/update", "/admin/categories/1/delete", "/admin/settings", "/admin/notifications"]
    return gets, posts

def test_every_admin_route_blocks_anon_and_normal_users(client):
    w = world(client); gets, posts = routes(w)
    for who in ("anon", "user"):
        reset(client)
        if who == "user": as_user(client, "owner@t.io")
        for p in gets: assert client.get(p).status_code == (302 if who == "anon" else 403), (who, p)
        for p in posts: assert client.post(p, data={"reason": "x", "action": "suspend", "status": "published"}).status_code == (302 if who == "anon" else 403), (who, p)
    assert db.session.get(User, w["a"].id).status == "active" and MissingItem.query.count() == 1

def test_admin_pages_render(client):
    w = world(client); as_admin(client)
    for p in routes(w)[0]: assert client.get(p).status_code == 200, p

def test_suspend_requires_reason_cuts_access_and_is_logged(client):
    w = world(client); uid = w["a"].id; as_user(client, "owner@t.io"); assert client.get("/dashboard").status_code == 200
    as_admin(client); client.post(f"/admin/users/{uid}/status", data=dict(action="suspend")); assert db.session.get(User, uid).status == "active"
    client.post(f"/admin/users/{uid}/status", data=dict(action="suspend", reason="abuse of sightings"))
    assert db.session.get(User, uid).status == "suspended"
    log = AdminActivityLog.query.filter_by(action="suspend_user").one(); assert log.reason == "abuse of sightings" and log.target == f"user:{uid}" and log.admin_id
    as_user(client, "owner@t.io"); assert client.get("/dashboard").status_code != 200          # existing session no longer works
    assert client.post("/login", data=dict(email="owner@t.io", password="password1")).status_code == 403
    as_admin(client); client.post(f"/admin/users/{uid}/status", data=dict(action="reactivate")); assert db.session.get(User, uid).status == "active"

def test_delete_user_anonymises_and_keeps_reports(client):
    w = world(client); as_admin(client)
    client.post(f"/admin/users/{w['a'].id}/delete", data={}); assert db.session.get(User, w["a"].id).status == "active"
    client.post(f"/admin/users/{w['a'].id}/delete", data=dict(reason="retention policy"))
    u = db.session.get(User, w["a"].id); assert u.status == "deleted" and u.email.endswith("@deleted.invalid") and u.full_name == "Deleted user"
    assert MissingItem.query.count() == 1
    reset(client); assert client.post("/login", data=dict(email="owner@t.io", password="password1")).status_code == 401

def test_item_moderation_notifies_and_logs(client):
    w = world(client); as_admin(client); pid = w["mi"].public_id
    client.post(f"/admin/items/missing/{pid}/status", data=dict(status="rejected")); assert MissingItem.query.one().status == "pending_review"   # reason needed
    client.post(f"/admin/items/missing/{pid}/status", data=dict(status="rejected", reason="duplicate post"))
    assert MissingItem.query.one().status == "rejected" and "duplicate post" in Notification.query.filter_by(user_id=w["a"].id, kind="report_status").one().text
    client.post(f"/admin/items/missing/{pid}/status", data=dict(status="published")); assert MissingItem.query.one().status == "published"
    client.post(f"/admin/items/missing/{pid}/edit", data=dict(title="Red Bike", description="cleaned", reason="remove phone number")); assert MissingItem.query.one().title == "Red Bike"
    assert {l.action for l in AdminActivityLog.query} >= {"item_rejected", "item_published", "edit_item"}

def test_item_delete_rules(client):
    w = world(client); as_admin(client); pid = w["mi"].public_id
    client.post(f"/admin/items/missing/{pid}/delete", data=dict(reason="abusive")); assert MissingItem.query.count() == 1      # has a sighting -> refused
    db.session.delete(w["s"]); db.session.commit(); client.post(f"/admin/items/missing/{pid}/delete", data=dict(reason="abusive"))
    assert MissingItem.query.count() == 0 and AdminActivityLog.query.filter_by(action="delete_item").count() == 1

def test_sighting_moderation(client):
    w = world(client); sid = w["s"].id; as_admin(client)
    client.post(f"/admin/sightings/{sid}/flag", data={}); assert SightingReport.query.one().flagged is False
    client.post(f"/admin/sightings/{sid}/flag", data=dict(reason="suspicious")); assert SightingReport.query.one().flagged is True
    page = client.get(f"/admin/sightings/{sid}").data; assert b"flag_sighting" in page and b"suspicious" in page   # shown in moderation history
    client.post(f"/admin/sightings/{sid}/status", data=dict(status="not_relevant")); assert SightingReport.query.one().status == "not_relevant"
    client.post(f"/admin/sightings/{sid}/delete", data=dict(reason="abusive")); assert SightingReport.query.count() == 0
    assert Notification.query.filter_by(user_id=w["b"].id, kind="moderation").count() == 1

def test_claim_admin_review_and_evidence(client):
    w = world(client); cid = w["cl"].id
    as_user(client, "owner@t.io")
    key = "a" * 32 + ".png"; os.makedirs(client.application.config["PRIVATE_UPLOAD_DIR"], exist_ok=True)
    open(os.path.join(client.application.config["PRIVATE_UPLOAD_DIR"], key), "wb").write(PNG)
    ev = EvidenceFile(uploader_id=w["a"].id, claim_id=cid, storage_key=key, mime_type="image/png", label="receipt"); db.session.add(ev); db.session.commit()
    as_admin(client); assert client.get(f"/admin/claims/{cid}/evidence/{ev.id}").status_code == 200
    client.post(f"/admin/claims/{cid}/decide", data=dict(status="approved")); assert OwnershipClaim.query.one().status == "disputed"      # note required
    client.post(f"/admin/claims/{cid}/decide", data=dict(status="approved", note="Serial verified")); assert OwnershipClaim.query.one().status == "approved"
    assert Notification.query.filter_by(kind="claim_update").count() == 2
    assert client.post(f"/admin/claims/{cid}/decide", data=dict(status="returned", note="x")).status_code == 400
    c = OwnershipClaim.query.one(); c.status = "returned"; db.session.commit()
    assert client.post(f"/admin/claims/{cid}/decide", data=dict(status="rejected", note="x")).status_code == 400

def test_admin_reads_only_reported_conversations(client):
    w = world(client); other = Conversation(subject="private"); db.session.add(other); db.session.commit(); as_admin(client)
    assert client.get(f"/admin/messages/{other.id}").status_code == 404
    assert b"hi there" in client.get(f"/admin/messages/{w['conv'].id}").data
    assert AdminActivityLog.query.filter_by(action="view_conversation").count() == 1
    client.post(f"/admin/reports/{w['rep'].id}/resolve", data=dict(status="resolved")); assert ContentReport.query.one().status == "open"
    client.post(f"/admin/reports/{w['rep'].id}/resolve", data=dict(status="resolved", note="warned user")); assert ContentReport.query.one().status == "resolved"

def test_categories_management(client):
    w = world(client); as_admin(client)
    client.post("/admin/categories", data=dict(name="Umbrellas", icon="umbrella")); client.post("/admin/categories", data=dict(name="umbrellas"))
    assert ItemCategory.query.filter_by(name="Umbrellas").count() == 1
    cat = ItemCategory.query.filter_by(name="Umbrellas").one()
    client.post(f"/admin/categories/{cat.id}/update", data=dict(name="Brollies", icon="x")); c = db.session.get(ItemCategory, cat.id); assert c.name == "Brollies" and c.enabled is False
    client.post(f"/admin/categories/1/delete"); assert db.session.get(ItemCategory, 1)                  # in use -> kept
    client.post(f"/admin/categories/{cat.id}/delete"); assert db.session.get(ItemCategory, cat.id) is None

def test_settings_drive_site_and_escape_html(client):
    as_admin(client)
    client.post("/admin/settings", data=dict(site_title="FindIt", announcement="<script>alert(1)</script> Maintenance", hero_headline="Lost it? Find it here.", contact_email="help@x.io"))
    reset(client); html = client.get("/").get_data(as_text=True)
    assert "FindIt" in html and "Find it here." in html and "help@x.io" in html
    assert "<script>alert(1)</script>" not in html and "&lt;script&gt;" in html
    assert AdminActivityLog.query.filter_by(action="update_settings").count() == 1
    assert client.get("/terms").status_code == 200 and client.get("/nope").status_code == 404

def test_notifications_audiences(client):
    w = world(client); mk("quiet@t.io"); as_admin(client)
    client.post("/admin/notifications", data=dict(audience="all", text="Hello all")); assert Notification.query.filter_by(kind="announcement").count() == 3
    client.post("/admin/notifications", data=dict(audience="has_missing", text="Missing folks")); assert Notification.query.filter_by(text="Missing folks").count() == 1
    client.post("/admin/notifications", data=dict(audience="user", email="quiet@t.io", text="Just you")); assert Notification.query.filter_by(text="Just you").count() == 1
    assert client.post("/admin/notifications", data=dict(audience="user", email="ghost@t.io", text="x")).status_code == 302 and Notification.query.filter_by(text="x").count() == 0

def test_analytics_and_audit_log_is_read_only(client):
    w = world(client); as_admin(client); client.post(f"/admin/sightings/{w['s'].id}/flag", data=dict(reason="r"))
    assert client.get("/admin/analytics").status_code == 200 and b"chart-data" in client.get("/admin/analytics").data
    assert b"flag_sighting" in client.get("/admin/activity-logs").data
    for method in ("post", "put", "delete"): assert getattr(client, method)("/admin/activity-logs").status_code == 405
    assert client.get("/admin/activity-logs?action=zzz").status_code == 200

def test_admin_cannot_use_user_dashboard_and_dashboard_counts(client):
    w = world(client); as_admin(client); assert client.get("/dashboard").status_code == 403
    html = client.get("/admin/dashboard").get_data(as_text=True)
    assert "Pending moderation" in html and "Registered users" in html
