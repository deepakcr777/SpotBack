def reg(c, email="u@test.io"):
    return c.post("/register", data=dict(full_name="U", email=email, password="password1",
                  confirm_password="password1", terms="on"))

def test_register_login_and_hash(client):
    assert reg(client).status_code == 302
    from models import User
    assert User.query.first().password_hash != "password1"
    assert client.post("/login", data=dict(email="u@test.io", password="password1")).status_code == 302

def test_duplicate_and_bad_login(client):
    reg(client); assert reg(client).status_code == 400
    assert client.post("/login", data=dict(email="u@test.io", password="nope")).status_code == 401

def test_anonymous_blocked_from_admin(client):
    assert client.get("/admin/dashboard").status_code == 302

def test_normal_user_cannot_reach_admin(client):
    reg(client); client.post("/login", data=dict(email="u@test.io", password="password1"))
    assert client.get("/admin/dashboard").status_code == 403

def test_user_credentials_fail_on_admin_login(client):
    reg(client)
    assert client.post("/admin/login", data=dict(email="u@test.io", password="password1")).status_code == 401

def test_admin_login_and_dashboard(client):
    assert client.post("/admin/login", data=dict(email="admin@test.io", password="adminpass123")).status_code == 302
    assert client.get("/admin/dashboard").status_code == 200

def test_open_redirect_blocked(client):
    reg(client)
    r = client.post("/login?next=//evil.com", data=dict(email="u@test.io", password="password1"))
    assert "evil.com" not in r.headers["Location"]

def test_landing_renders_real_empty_state(client):
    r = client.get("/")
    assert r.status_code == 200 and b"No published missing items yet." in r.data

def test_landing_shows_published_only(client):
    from extensions import db
    from models import User, MissingItem
    u = User(email="o@test.io", full_name="O"); u.set_password("password1"); db.session.add(u); db.session.commit()
    db.session.add_all([MissingItem(owner_id=u.id, title="Blue Wallet", status="published"),
                        MissingItem(owner_id=u.id, title="Hidden Draft", status="pending_review")]); db.session.commit()
    r = client.get("/")
    assert b"Blue Wallet" in r.data and b"Hidden Draft" not in r.data
