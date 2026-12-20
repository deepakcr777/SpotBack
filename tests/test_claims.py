import io
from flask import g
from extensions import db
from models import User, FoundItem, MissingItem, OwnershipClaim, EvidenceFile, Notification

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
PDF = b"%PDF-1.4\n" + b"0" * 64

def mk(email):
    u = User(email=email, full_name=email.split("@")[0]); u.set_password("password1"); db.session.add(u); db.session.commit(); return u
def as_user(c, email):
    c.post("/logout"); g.pop("_login_user", None); c.post("/login", data=dict(email=email, password="password1"))
def setup(status="published"):
    f, cl = mk("finder@t.io"), mk("claimant@t.io"); mk("other@t.io")
    i = FoundItem(finder_id=f.id, title="Silver Watch", status=status, private_details="Engraving: R.K. 1998"); db.session.add(i); db.session.commit(); return f, cl, i
def claim(c, i, files=True, **kw):
    d = dict(explanation="It is my father's watch", serial_number="SN-1", identifying_marks="Engraving R.K.")
    d.update(kw)
    if files: d["receipt"] = (io.BytesIO(PDF), "r.pdf"); d["photos"] = (io.BytesIO(PNG), "p.png")
    return c.post(f"/items/found/{i.public_id}/claim", data=d, content_type="multipart/form-data")
def make_claim(client):
    f, cl, i = setup(); as_user(client, "claimant@t.io"); claim(client, i); return f, cl, i, OwnershipClaim.query.one()

def test_submit_claim_with_private_evidence_and_notification(client):
    f, cl, i, c = make_claim(client)
    assert c.status == "pending" and EvidenceFile.query.filter_by(claim_id=c.id).count() == 2
    assert Notification.query.filter_by(user_id=f.id, kind="claim").count() == 1

def test_claim_rules(client):
    f, cl, i = setup(); draft = FoundItem(finder_id=f.id, title="D", status="pending_review"); db.session.add(draft); db.session.commit()
    as_user(client, "finder@t.io"); assert claim(client, i).status_code == 403          # own report
    as_user(client, "claimant@t.io")
    assert client.post(f"/items/found/{draft.public_id}/claim", data=dict(explanation="x", serial_number="1")).status_code == 404
    assert claim(client, i, files=False, serial_number="", identifying_marks="").status_code == 400   # no proof
    assert claim(client, i, explanation="").status_code == 400
    bad = client.post(f"/items/found/{i.public_id}/claim", data=dict(explanation="x", receipt=(io.BytesIO(b"<script>"), "r.pdf")), content_type="multipart/form-data")
    assert bad.status_code == 400 and OwnershipClaim.query.count() == 0
    g.pop("_login_user", None); client.post("/logout"); assert claim(client, i).status_code == 302   # anon -> login
    client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123")); assert claim(client, i).status_code == 403

def test_never_auto_approved_and_no_duplicates(client):
    f, cl, i = setup(); as_user(client, "claimant@t.io")
    claim(client, i, serial_number="Engraving: R.K. 1998")      # matches the finder's private text exactly
    assert OwnershipClaim.query.one().status == "pending"
    assert claim(client, i).status_code == 302 and OwnershipClaim.query.count() == 1

def test_evidence_access_restricted(client):
    f, cl, i, c = make_claim(client); eid = EvidenceFile.query.filter_by(claim_id=c.id).first().id
    url = f"/claims/{c.id}/evidence/{eid}"
    assert client.get(url).status_code == 200
    as_user(client, "finder@t.io"); assert client.get(url).status_code == 200
    as_user(client, "other@t.io"); assert client.get(url).status_code == 404 and client.get(f"/claims/{c.id}").status_code == 404
    g.pop("_login_user", None); client.post("/logout"); assert client.get(url).status_code == 302

def test_private_details_only_for_reviewer(client):
    f, cl, i, c = make_claim(client)
    assert "R.K. 1998" not in client.get(f"/claims/{c.id}").get_data(as_text=True)
    as_user(client, "finder@t.io"); assert "R.K. 1998" in client.get(f"/claims/{c.id}").get_data(as_text=True)

def test_review_workflow(client):
    f, cl, i, c = make_claim(client)
    assert client.post(f"/claims/{c.id}/decide", data=dict(status="approved")).status_code == 403   # claimant can't decide
    as_user(client, "other@t.io"); assert client.post(f"/claims/{c.id}/decide", data=dict(status="approved")).status_code == 404
    as_user(client, "finder@t.io")
    client.post(f"/claims/{c.id}/decide", data=dict(status="rejected")); assert OwnershipClaim.query.one().status == "pending"   # note required
    assert client.post(f"/claims/{c.id}/decide", data=dict(status="returned")).status_code == 400
    client.post(f"/claims/{c.id}/decide", data=dict(status="more_info_required", note="Send the box photo"))
    assert OwnershipClaim.query.one().status == "more_info_required"
    as_user(client, "claimant@t.io")
    assert client.post(f"/claims/{c.id}/respond", data=dict(text="Here is more")).status_code == 302
    c = OwnershipClaim.query.one(); assert c.status == "under_review" and "Here is more" in c.explanation
    assert Notification.query.filter_by(user_id=f.id, kind="claim_update").count() == 1

def test_reject_then_dispute(client):
    f, cl, i, c = make_claim(client)
    as_user(client, "finder@t.io"); client.post(f"/claims/{c.id}/decide", data=dict(status="rejected", note="Mismatch"))
    as_user(client, "claimant@t.io"); assert client.post(f"/claims/{c.id}/dispute", data=dict(reason="I have proof")).status_code == 302
    assert OwnershipClaim.query.one().status == "disputed"
    assert client.post(f"/claims/{c.id}/dispute", data=dict(reason="again")).status_code == 400

def test_two_sided_handover_marks_item_returned(client):
    f, cl, i, c = make_claim(client)
    assert client.post(f"/claims/{c.id}/handover").status_code == 400            # not approved yet
    as_user(client, "finder@t.io"); client.post(f"/claims/{c.id}/decide", data=dict(status="approved"))
    client.post(f"/claims/{c.id}/handover"); assert OwnershipClaim.query.one().status == "approved"
    as_user(client, "claimant@t.io"); client.post(f"/claims/{c.id}/handover")
    assert OwnershipClaim.query.one().status == "returned" and db.session.get(FoundItem, i.id).status == "returned"

def test_claims_lists_scoped(client):
    f, cl, i, c = make_claim(client)
    assert b"Silver Watch" in client.get("/claims").data
    as_user(client, "other@t.io"); assert b"Silver Watch" not in client.get("/claims").data
    as_user(client, "finder@t.io"); assert b"claimant" in client.get("/claims").data
