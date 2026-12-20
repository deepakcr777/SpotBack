import re
from flask import g
from extensions import db
from models import User
from services import email_service

def mk(email="u@t.io", status="active"):
    u = User(email=email, full_name="U", status=status); u.set_password("oldpassword1"); db.session.add(u); db.session.commit(); return u
def capture(monkeypatch):
    sent = []; monkeypatch.setattr("routes.auth.send_email", lambda to, s, b: sent.append((to, b))); return sent
def token(sent): return re.search(r"/reset-password/(\S+)", sent[-1][1]).group(1)

def test_generic_response_and_no_enumeration(client, monkeypatch):
    sent = capture(monkeypatch); mk()
    a = client.post("/forgot-password", data=dict(email="u@t.io"), follow_redirects=True).get_data(as_text=True)
    b = client.post("/forgot-password", data=dict(email="ghost@t.io"), follow_redirects=True).get_data(as_text=True)
    assert "reset link is on its way" in a and "reset link is on its way" in b and len(sent) == 1

def test_suspended_and_deleted_users_get_nothing(client, monkeypatch):
    sent = capture(monkeypatch); mk("s@t.io", "suspended"); mk("d@t.io", "deleted")
    client.post("/forgot-password", data=dict(email="s@t.io")); client.post("/forgot-password", data=dict(email="d@t.io")); assert sent == []

def test_reset_flow_is_single_use(client, monkeypatch):
    sent = capture(monkeypatch); mk(); client.post("/forgot-password", data=dict(email="u@t.io")); t = token(sent)
    assert client.get(f"/reset-password/{t}").status_code == 200
    assert client.post(f"/reset-password/{t}", data=dict(password="short", confirm_password="short")).status_code == 400
    assert client.post(f"/reset-password/{t}", data=dict(password="brandnewpass1", confirm_password="different1")).status_code == 400
    assert client.post(f"/reset-password/{t}", data=dict(password="brandnewpass1", confirm_password="brandnewpass1")).status_code == 302
    assert client.post("/login", data=dict(email="u@t.io", password="oldpassword1")).status_code == 401
    assert client.post("/login", data=dict(email="u@t.io", password="brandnewpass1")).status_code == 302
    assert client.get(f"/reset-password/{t}").status_code == 302                      # same link now dead

def test_tampered_and_expired_tokens_rejected(client, monkeypatch):
    sent = capture(monkeypatch); mk(); client.post("/forgot-password", data=dict(email="u@t.io")); t = token(sent)
    assert client.get(f"/reset-password/{t[:-3]}abc").status_code == 302 and client.get("/reset-password/garbage").status_code == 302
    client.application.config["RESET_TOKEN_MAX_AGE"] = -1; assert client.get(f"/reset-password/{t}").status_code == 302
    assert client.get("/reset-password").status_code == 302

def test_email_not_sent_without_smtp_and_dev_only_log(client, caplog):
    import logging; caplog.set_level(logging.INFO)
    with client.application.app_context(): assert email_service.send_email("a@b.c", "s", "body-link") is False
    assert "not sent" in caplog.text
