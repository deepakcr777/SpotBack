import os
from datetime import timedelta

def _bool(name): return os.environ.get(name, "").lower() == "true"

class Config:
    IS_PRODUCTION = os.environ.get("FLASK_ENV") == "production"
    SECRET_KEY = os.environ.get("FLASK_SECRET_KEY") or "dev-only-insecure-key"
    _uri = os.environ.get("DATABASE_URL", "sqlite:///spotback.db")
    SQLALCHEMY_DATABASE_URI = _uri.replace("postgres://", "postgresql://", 1)
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    # sessions / cookies
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = IS_PRODUCTION
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    REMEMBER_COOKIE_DURATION = timedelta(days=30)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_SECURE = IS_PRODUCTION
    # uploads (6 files x 5 MB is the largest legitimate request)
    MAX_CONTENT_LENGTH = 32 * 1024 * 1024
    AUTO_PUBLISH = _bool("AUTO_PUBLISH")          # demo mode only
    STORAGE_BACKEND = os.environ.get("STORAGE_BACKEND", "local")   # local | s3
    PRIVATE_UPLOAD_DIR = os.environ.get("PRIVATE_UPLOAD_DIR", "private_uploads")
    ALLOW_EPHEMERAL_STORAGE = _bool("ALLOW_EPHEMERAL_STORAGE")
    S3_BUCKET = os.environ.get("S3_BUCKET")
    S3_REGION = os.environ.get("S3_REGION")
    S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL")   # for R2 / B2 / MinIO
    # rate limiting: use redis:// in production with several workers
    RATELIMIT_STORAGE_URI = os.environ.get("RATELIMIT_STORAGE_URI", "memory://")
    # email (optional)
    MAIL_SERVER = os.environ.get("MAIL_SERVER")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", "587"))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_FROM = os.environ.get("MAIL_FROM", "SpotBack <no-reply@spotback.example>")
    RESET_TOKEN_MAX_AGE = 3600

class TestConfig(Config):
    TESTING = True
    IS_PRODUCTION = False
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SQLALCHEMY_ENGINE_OPTIONS = {}
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False
