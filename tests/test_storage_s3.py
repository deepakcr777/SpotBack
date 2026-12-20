import io
import boto3
import pytest
from moto import mock_aws
from werkzeug.datastructures import FileStorage
from app import create_app
from config import TestConfig
from extensions import db
from models import User, MissingItem, ItemCategory, ItemImage
from services import storage_service as storage

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64

class S3Config(TestConfig):
    STORAGE_BACKEND = "s3"; S3_BUCKET = "spotback-test"; S3_REGION = "us-east-1"; AUTO_PUBLISH = True

@pytest.fixture
def s3app(monkeypatch, tmp_path):
    for k, v in (("AWS_ACCESS_KEY_ID", "x"), ("AWS_SECRET_ACCESS_KEY", "x"), ("AWS_DEFAULT_REGION", "us-east-1")): monkeypatch.setenv(k, v)
    with mock_aws():
        boto3.client("s3", region_name="us-east-1").create_bucket(Bucket="spotback-test")
        app = create_app(S3Config); app.config["PRIVATE_UPLOAD_DIR"] = str(tmp_path / "must-stay-empty")
        with app.app_context():
            db.create_all(); db.session.add(ItemCategory(name="Electronics")); db.session.commit(); yield app; db.drop_all()

def test_s3_roundtrip_validation_and_no_local_copy(s3app, tmp_path):
    key = storage.save_upload(FileStorage(stream=io.BytesIO(PNG), filename="x.png"))
    assert storage.open_file(key).read() == PNG and not (tmp_path / "must-stay-empty").exists()
    assert [k for k, _ in storage.list_keys()] == [key]
    with pytest.raises(storage.UploadError): storage.save_upload(FileStorage(stream=io.BytesIO(b"<svg onload=1>"), filename="x.png"))
    storage.delete(key); assert storage.open_file(key) is None and list(storage.list_keys()) == []

def test_image_served_from_s3_through_authorised_route(s3app):
    c = s3app.test_client(); u = User(email="u@t.io", full_name="U"); u.set_password("password1"); db.session.add(u); db.session.commit()
    c.post("/login", data=dict(email="u@t.io", password="password1"))
    r = c.post("/report/missing", data=dict(title="t", category_id="1", description="d", date="2026-12-01", images=(io.BytesIO(PNG), "a.png")), content_type="multipart/form-data")
    assert r.status_code == 302
    img = ItemImage.query.one(); got = c.get(f"/media/{img.id}"); assert got.status_code == 200 and got.data == PNG and got.mimetype == "image/png"
    MissingItem.query.one().status = "pending_review"; db.session.commit()
    c.post("/logout"); from flask import g; g.pop("_login_user", None)
    assert c.get(f"/media/{img.id}").status_code == 404                                # unpublished: anonymous denied
