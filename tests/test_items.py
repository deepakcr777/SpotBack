import io, os
from extensions import db
from models import User, MissingItem, FoundItem, ItemImage

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

def mk(email):
    u = User(email=email, full_name="n"); u.set_password("password1"); db.session.add(u); db.session.commit()
def login(c, e): c.post("/login", data=dict(email=e, password="password1"))
def payload(**kw):
    d = dict(title="Black Laptop", category_id="1", description="Dell XPS", brand="Dell", color="black",
             date="2026-12-01", time="10:30", location_text="Central Library", lat="13.0827", lng="80.2707",
             private_details="Serial SN-SECRET-1")
    d.update(kw); return d
def post(c, kind="missing", img=None, **kw):
    d = payload(**kw)
    if img is not None: d["images"] = (io.BytesIO(img[0]), img[1])
    return c.post(f"/report/{kind}", data=d, content_type="multipart/form-data")
def publish(pid):
    i = MissingItem.query.filter_by(public_id=pid).first(); i.status = "published"; db.session.commit()

def test_create_missing_pending_with_image(client):
    mk("a@t.io"); login(client, "a@t.io")
    r = post(client, img=(PNG, "x.png")); assert r.status_code == 302
    i = MissingItem.query.one(); assert i.status == "pending_review" and i.public_id
    assert ItemImage.query.count() == 1

def test_disguised_and_oversized_uploads_rejected(client):
    mk("a@t.io"); login(client, "a@t.io")
    assert post(client, img=(b"<?php evil ?>", "x.png")).status_code == 400
    assert post(client, img=(PNG + b"0" * (5 * 1024 * 1024), "big.png")).status_code == 400
    d = client.application.config["PRIVATE_UPLOAD_DIR"]
    assert MissingItem.query.count() == 0 and (not os.path.isdir(d) or os.listdir(d) == [])

def test_validation_errors(client):
    mk("a@t.io"); login(client, "a@t.io")
    assert post(client, title="").status_code == 400
    assert post(client, date="2999-01-01").status_code == 400
    assert post(client, category_id="999").status_code == 400
    assert post(client, lat="500", lng="1").status_code == 400

def test_unpublished_hidden_and_private_details_never_public(client):
    mk("a@t.io"); mk("b@t.io"); login(client, "a@t.io"); post(client, img=(PNG, "x.png"))
    i = MissingItem.query.one(); url = f"/items/missing/{i.public_id}"
    assert "SN-SECRET-1" in client.get(url).get_data(as_text=True)         # owner sees
    anon = client.application.test_client()
    from flask import g; g.pop("_login_user", None)   # fixture shares one app context; drop cached login
    assert anon.get(url).status_code == 404 and anon.get(f"/media/{ItemImage.query.one().id}").status_code == 404
    publish(i.public_id)
    html = anon.get(url).get_data(as_text=True)
    assert "Black Laptop" in html and "SN-SECRET-1" not in html and "13.08" in html and "13.0827" not in html
    assert anon.get(f"/media/{ItemImage.query.one().id}").status_code == 200

def test_only_owner_can_edit_delete_resolve(client):
    mk("a@t.io"); mk("b@t.io"); login(client, "a@t.io"); post(client)
    pid = MissingItem.query.one().public_id; publish(pid)
    client.get("/logout"); client.post("/logout"); login(client, "b@t.io")
    for path in ("edit", "delete", "resolve"):
        assert client.post(f"/items/missing/{pid}/{path}").status_code == 403
    assert client.get(f"/items/missing/{pid}/edit").status_code == 403
    assert MissingItem.query.count() == 1

def test_edit_delete_and_resolve_flow(client):
    mk("a@t.io"); login(client, "a@t.io"); post(client, img=(PNG, "x.png"))
    i = MissingItem.query.one(); pid = i.public_id
    r = client.post(f"/items/missing/{pid}/edit", data=payload(title="New Title", remove_images=str(ItemImage.query.one().id)))
    assert r.status_code == 302 and MissingItem.query.one().title == "New Title" and ItemImage.query.count() == 0
    publish(pid); client.post(f"/items/missing/{pid}/resolve")
    assert MissingItem.query.one().status == "recovered"
    client.post(f"/items/missing/{pid}/delete"); assert MissingItem.query.count() == 0

def test_found_item_and_browse_filters(client):
    mk("a@t.io"); login(client, "a@t.io"); post(client, kind="found", title="Red Wallet", storage_info="Security desk")
    f = FoundItem.query.one(); f.status = "published"; db.session.commit()
    assert b"Red Wallet" in client.get("/items/found?q=wallet").data
    assert b"Red Wallet" not in client.get("/items/found?q=zzz").data
    assert b"Security desk" in client.get(f"/items/found/{f.public_id}").data

def test_admin_cannot_create_and_anon_redirected(client):
    assert client.get("/report/missing").status_code == 302
    client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123"))
    assert client.get("/report/missing").status_code == 403
    assert client.get("/report/bogus").status_code in (403, 404)
