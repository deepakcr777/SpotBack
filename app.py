import click
from flask import Flask, Blueprint, render_template, request, abort
from werkzeug.middleware.proxy_fix import ProxyFix
from config import Config
from extensions import db, login_manager, csrf, migrate, limiter

main = Blueprint("main", __name__)

CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
       "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; font-src https://fonts.gstatic.com; "
       "img-src 'self' data: blob: https://tile.openstreetmap.org https://cdn.jsdelivr.net; connect-src 'self' https://nominatim.openstreetmap.org; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
ERRORS = {403: "You don't have access to that page.", 404: "We couldn't find that page.", 413: "That upload is too large.",
          429: "Too many requests. Please slow down and try again shortly."}

@main.route("/<page>")
def page(page):
    from services.site_settings import get_site
    key = {"about": "about_text", "terms": "terms_text", "privacy": "privacy_text"}.get(page) or abort(404)
    return render_template("page.html", title=page.title(), body=get_site()[key])

@main.route("/")
def landing():
    from models import MissingItem, FoundItem, SightingReport
    return render_template(
        "landing.html",
        missing=MissingItem.query.filter_by(status="published").order_by(MissingItem.created_at.desc()).limit(6).all(),
        found=FoundItem.query.filter_by(status="published").order_by(FoundItem.created_at.desc()).limit(6).all(),
        sightings=SightingReport.query.filter(SightingReport.status != "not_relevant", SightingReport.flagged.isnot(True))
                  .order_by(SightingReport.created_at.desc()).limit(4).all(),
        stats={"missing": MissingItem.query.count(), "found": FoundItem.query.count(),
               "sightings": SightingReport.query.count(), "returned": MissingItem.query.filter_by(status="recovered").count()})

def validate_config(app):
    """Refuse to start in production with unsafe settings."""
    c = app.config
    if not c["IS_PRODUCTION"]: return
    if c["SECRET_KEY"] in (None, "", "dev-only-insecure-key") or len(c["SECRET_KEY"]) < 16:
        raise RuntimeError("FLASK_SECRET_KEY must be set to a long random value in production.")
    if c["STORAGE_BACKEND"] == "local" and not c["ALLOW_EPHEMERAL_STORAGE"]:
        raise RuntimeError("Use STORAGE_BACKEND=s3 in production (local disk is wiped on Render). Set ALLOW_EPHEMERAL_STORAGE=true only for throwaway demos.")
    if c["STORAGE_BACKEND"] == "s3" and not c["S3_BUCKET"]:
        raise RuntimeError("S3_BUCKET is required when STORAGE_BACKEND=s3.")

def create_app(config=Config):
    app = Flask(__name__)
    app.config.from_object(config)
    validate_config(app)
    if app.config["IS_PRODUCTION"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)   # Render terminates TLS
    db.init_app(app); csrf.init_app(app); limiter.init_app(app); migrate.init_app(app, db)
    login_manager.init_app(app); login_manager.login_view = "auth.login"

    from routes.auth import bp as auth_bp
    from routes.admin_auth import bp as admin_auth_bp
    from routes.dashboard import bp as dashboard_bp
    from routes.items import bp as items_bp
    from routes.sightings import bp as sightings_bp
    from routes.claims import bp as claims_bp
    from routes.messaging import bp as messaging_bp
    from routes.search import bp as search_bp
    from routes.admin import bp as admin_bp
    for bp in (main, auth_bp, admin_auth_bp, dashboard_bp, items_bp, sightings_bp, claims_bp, messaging_bp, search_bp, admin_bp):
        app.register_blueprint(bp)

    @app.context_processor
    def site_ctx():
        from services.site_settings import get_site
        return {"site": get_site()}

    @app.context_processor
    def user_ctx():
        from flask_login import current_user
        from models import User, Notification, Message, ConversationMember
        if current_user.is_authenticated and isinstance(current_user._get_current_object(), User):
            uid = current_user.id
            ids = [m.conversation_id for m in ConversationMember.query.filter_by(user_id=uid)]
            return {"is_user": True,
                    "unread_count": Notification.query.filter_by(user_id=uid, read=False).count(),
                    "recent_notes": Notification.query.filter_by(user_id=uid).order_by(Notification.created_at.desc()).limit(5).all(),
                    "unread_messages": Message.query.filter(Message.conversation_id.in_(ids), Message.sender_id != uid,
                                                            Message.read_at.is_(None)).count() if ids else 0}
        return {"is_user": False, "unread_count": 0, "recent_notes": [], "unread_messages": 0}

    @app.after_request
    def headers(r):
        r.headers.setdefault("X-Content-Type-Options", "nosniff")
        r.headers.setdefault("X-Frame-Options", "DENY")
        r.headers.setdefault("Referrer-Policy", "same-origin")
        r.headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(), microphone=()")
        r.headers.setdefault("Content-Security-Policy", CSP)
        if app.config["IS_PRODUCTION"]: r.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.path.startswith("/admin"): r.headers["Cache-Control"] = "no-store"
        return r

    for code, msg in ERRORS.items():
        app.register_error_handler(code, lambda e, c=code, m=msg: (render_template("error.html", code=c, message=m), c))

    @app.errorhandler(500)
    def server_error(e):
        db.session.rollback()
        return render_template("error.html", code=500, message="Something went wrong on our side. Please try again."), 500

    @app.cli.command("init-db")
    def init_db():
        """DEV ONLY: create tables directly. Production uses `flask db upgrade`."""
        db.create_all(); _seed_categories(); click.echo("Database ready.")

    @app.cli.command("seed-categories")
    def seed_categories():
        """Add the default item categories (idempotent)."""
        click.echo(f"Added {_seed_categories()} categories.")

    @app.cli.command("create-admin")
    @click.option("--email", required=True, envvar="ADMIN_EMAIL")
    @click.option("--name", default="Administrator")
    @click.password_option()
    def create_admin(email, name, password):
        """Seed an administrator. No default credentials exist; the password is prompted, never stored in env or git."""
        from models import AdminUser
        email = email.strip().lower()
        if len(password) < 12: raise click.ClickException("Admin password must be at least 12 characters.")
        if AdminUser.query.filter_by(email=email).first(): raise click.ClickException("An admin with that email already exists.")
        a = AdminUser(email=email, full_name=name); a.set_password(password)
        db.session.add(a); db.session.commit(); click.echo(f"Admin {email} created.")

    @app.cli.command("cleanup-uploads")
    @click.option("--min-age-hours", default=24, show_default=True)
    def cleanup_uploads(min_age_hours):
        """Delete stored files no database row references (failed or abandoned uploads)."""
        from models import ItemImage, EvidenceFile, Message
        from services import storage_service as st
        used = ({k for (k,) in db.session.query(ItemImage.storage_key)} | {k for (k,) in db.session.query(EvidenceFile.storage_key)}
                | {k for (k,) in db.session.query(Message.attachment_key) if k})
        n = 0
        for key, age in list(st.list_keys()):
            if key not in used and age >= min_age_hours * 3600: st.delete(key); n += 1
        click.echo(f"Removed {n} orphaned file(s).")

    return app

def _seed_categories():
    from models import ItemCategory, DEFAULT_CATEGORIES
    n = 0
    for name in DEFAULT_CATEGORIES:
        if not ItemCategory.query.filter_by(name=name).first(): db.session.add(ItemCategory(name=name)); n += 1
    db.session.commit(); return n

if __name__ == "__main__":
    create_app().run(debug=True)
