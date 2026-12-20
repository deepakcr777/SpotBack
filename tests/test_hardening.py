import io, os, re, time
from datetime import datetime
from flask import g
import pytest
from app import create_app
from config import Config, TestConfig
from extensions import db
from models import User, MissingItem, FoundItem, ItemImage, EvidenceFile, ItemCategory
from services import storage_service as storage

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

def mk(email="u@t.io"):
    u = User(email=email, full_name="U"); u.set_password("password1"); db.session.add(u); db.session.commit(); return u
def reset(c): c.post("/logout"); g.pop("_login_user", None)

# ---- production config fail-fast ----
def test_production_refuses_insecure_config():
    class P(Config):
        IS_PRODUCTION = True; SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    with pytest.raises(RuntimeError, match="SECRET_KEY"): create_app(P)
    class P2(P): SECRET_KEY = "x" * 32
    with pytest.raises(RuntimeError, match="STORAGE_BACKEND=s3"): create_app(P2)
    class P3(P2): STORAGE_BACKEND = "s3"
    with pytest.raises(RuntimeError, match="S3_BUCKET"): create_app(P3)

# ---- headers and error pages ----
def test_security_headers_and_error_pages(client):
    r = client.get("/")
    assert r.headers["X-Content-Type-Options"] == "nosniff" and r.headers["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["Content-Security-Policy"] and "object-src 'none'" in r.headers["Content-Security-Policy"]
    nf = client.get("/definitely-not-here"); assert nf.status_code == 404 and b"couldn" in nf.data and b"Traceback" not in nf.data
    client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123"))
    assert client.get("/admin/dashboard").headers["Cache-Control"] == "no-store"

def test_oversized_request_gets_friendly_413(client):
    client.application.config["MAX_CONTENT_LENGTH"] = 500
    r = client.post("/login", data=dict(email="a@b.c", password="x" * 2000)); assert r.status_code == 413 and b"too large" in r.data

# ---- CSRF actually enforced ----
def test_csrf_enforced_and_token_works(csrf_client):
    c = csrf_client
    for path, data in (("/login", dict(email="a@b.c", password="x")), ("/register", dict(email="a@b.c")), ("/admin/login", dict(email="admin@test.io", password="adminpass123")),
                       ("/logout", {}), ("/forgot-password", dict(email="a@b.c"))):
        assert c.post(path, data=data).status_code == 400, path
    page = c.get("/login").get_data(as_text=True); tok = re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)
    assert c.post("/login", data=dict(email="a@b.c", password="x", csrf_token=tok)).status_code == 401   # past CSRF, bad credentials

# ---- every non-public route denies anonymous users ----
PUBLIC = {"static", "main.landing", "main.page", "auth.register", "auth.login", "auth.forgot_password", "auth.reset_redirect", "auth.reset_password",
          "admin_auth.login", "items.browse", "items.detail", "items.media", "search.search", "search.map_page", "search.map_data"}

def test_all_non_public_routes_deny_anonymous(client):
    adapter = client.application.url_map.bind("localhost"); checked = 0
    for rule in client.application.url_map.iter_rules():
        if rule.endpoint in PUBLIC: continue
        vals = {a: 1 if "int" in type(rule._converters[a]).__name__.lower() else "x" for a in rule.arguments}
        url = adapter.build(rule.endpoint, vals)
        for m in rule.methods & {"GET", "POST"}:
            assert client.open(url, method=m).status_code in (302, 401, 403, 404, 405), (rule.endpoint, m)
            checked += 1
    assert checked > 60   # guards against a vacuous audit

# ---- injection / XSS / traversal / hostile uploads ----
def test_xss_is_escaped_everywhere(client):
    u = mk(); db.session.add(MissingItem(owner_id=u.id, title="<script>alert(1)</script>", category_id=1, status="published", location_text="<img src=x onerror=1>")); db.session.commit()
    for path in ("/", "/items/missing", "/search?q=script", f"/items/missing/{MissingItem.query.one().public_id}"):
        html = client.get(path).get_data(as_text=True)
        assert "<script>alert(1)</script>" not in html and "<img src=x" not in html, path

def test_sql_injection_attempts_are_inert(client):
    mk()
    for q in ("' OR 1=1 --", "'; DROP TABLE users; --", "%' UNION SELECT email FROM users --"):
        assert client.get("/search", query_string=dict(q=q, area=q, category=q)).status_code == 200
        assert client.get("/items/missing", query_string=dict(q=q)).status_code == 200
        assert client.get("/api/map", query_string=dict(q=q)).status_code == 200
    assert User.query.count() == 1

def test_storage_keys_cannot_escape_directory(client):
    for bad in ("../../etc/passwd", "..%2f..%2fx.png", "a" * 32 + ".exe", "/etc/passwd", None, ""):
        assert storage.path_for(bad) is None and storage.open_file(bad) is None
    u = mk(); db.session.add(MissingItem(owner_id=u.id, title="t", status="published")); db.session.flush()
    db.session.add(ItemImage(missing_item_id=1, storage_key="../../etc/passwd")); db.session.commit()
    assert client.get("/media/1").status_code == 404

@pytest.mark.parametrize("name,body", [("a.svg", b"<svg onload=alert(1)>"), ("a.html", b"<html><script>1</script>"), ("a.zip", b"PK\x03\x04" + b"0" * 30),
                                       ("a.gif", b"GIF89a" + b"0" * 30), ("a.exe", b"MZ" + b"0" * 30), ("a.png", b"<?php system($_GET[1]); ?>")])
def test_hostile_uploads_rejected_everywhere(client, name, body):
    mk(); client.post("/login", data=dict(email="u@t.io", password="password1"))
    r = client.post("/report/missing", data=dict(title="t", category_id="1", description="d", date="2026-12-01", images=(io.BytesIO(body), "ok.png")), content_type="multipart/form-data")
    assert r.status_code == 400 and MissingItem.query.count() == 0
    d = client.application.config["PRIVATE_UPLOAD_DIR"]; assert not os.path.isdir(d) or os.listdir(d) == []

# ---- CLI: seeding and orphan cleanup ----
def test_seed_and_cleanup_commands(client):
    runner = client.application.test_cli_runner()
    ItemCategory.query.delete(); db.session.commit()
    assert "Added 14" in runner.invoke(args=["seed-categories"]).output and "Added 0" in runner.invoke(args=["seed-categories"]).output
    d = client.application.config["PRIVATE_UPLOAD_DIR"]; os.makedirs(d, exist_ok=True)
    kept, orphan, fresh = "1" * 32 + ".png", "2" * 32 + ".png", "3" * 32 + ".png"
    for k in (kept, orphan, fresh): open(os.path.join(d, k), "wb").write(PNG)
    old = time.time() - 3 * 86400
    for k in (kept, orphan): os.utime(os.path.join(d, k), (old, old))
    u = mk(); db.session.add(EvidenceFile(uploader_id=u.id, storage_key=kept, mime_type="image/png")); db.session.commit()
    assert "Removed 1" in runner.invoke(args=["cleanup-uploads"]).output
    assert sorted(os.listdir(d)) == sorted([kept, fresh])          # referenced + recent files survive

def test_create_admin_command_rules(client):
    runner = client.application.test_cli_runner()
    short = runner.invoke(args=["create-admin", "--email", "n@x.io"], input="short\nshort\n"); assert short.exit_code != 0 and "12 characters" in short.output
    ok = runner.invoke(args=["create-admin", "--email", "N@x.io"], input="a-long-secure-pass\na-long-secure-pass\n"); assert ok.exit_code == 0
    dup = runner.invoke(args=["create-admin", "--email", "n@x.io"], input="a-long-secure-pass\na-long-secure-pass\n"); assert dup.exit_code != 0

# ---- saved items ----
def test_saved_items_toggle_and_privacy(client):
    a = mk("a@t.io"); mk("b@t.io"); i = FoundItem(finder_id=a.id, title="Saved thing", category_id=1, status="published"); d = FoundItem(finder_id=a.id, title="Draft thing", status="pending_review")
    db.session.add_all([i, d]); db.session.commit()
    client.post("/login", data=dict(email="b@t.io", password="password1"))
    client.post(f"/items/found/{i.public_id}/save"); assert b"Saved thing" in client.get("/saved").data
    assert client.post(f"/items/found/{d.public_id}/save").status_code == 404
    client.post(f"/items/found/{i.public_id}/save"); assert b"Saved thing" not in client.get("/saved").data
    reset(client); client.post("/login", data=dict(email="a@t.io", password="password1")); assert b"Saved thing" not in client.get("/saved").data
