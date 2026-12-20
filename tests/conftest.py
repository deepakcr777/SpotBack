import sys, os, pytest
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from app import create_app
from config import TestConfig
from extensions import db
from models import AdminUser, ItemCategory

@pytest.fixture
def client(tmp_path):
    app = create_app(TestConfig)
    app.config['PRIVATE_UPLOAD_DIR'] = str(tmp_path / 'up')
    with app.app_context():
        db.create_all()
        a = AdminUser(email="admin@test.io", full_name="A"); a.set_password("adminpass123")
        db.session.add_all([a, ItemCategory(name='Electronics')]); db.session.commit()
        yield app.test_client()
        db.drop_all()


@pytest.fixture
def csrf_client():
    class C(TestConfig):
        WTF_CSRF_ENABLED = True
    app = create_app(C)
    with app.app_context():
        db.create_all()
        a = AdminUser(email="admin@test.io", full_name="A"); a.set_password("adminpass123")
        db.session.add_all([a, ItemCategory(name="Electronics")]); db.session.commit()
        yield app.test_client()
        db.drop_all()
