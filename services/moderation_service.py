"""Audit logging + helpers. The log has no update/delete routes; it is append-only from the app's side."""
import secrets
from flask import request, flash
from werkzeug.security import generate_password_hash
from extensions import db
from models import AdminActivityLog, UserProfile, Notification

def log_action(admin, action, target=None, reason=None):
    db.session.add(AdminActivityLog(admin_id=admin.id, action=action, target=target, reason=reason))

def need_reason(field="reason"):
    r = request.form.get(field, "").strip()[:500]
    if not r: flash("A reason is required for this action.", "error")
    return r or None

def anonymize_user(u):
    """Retention policy: keep reports for platform integrity, remove personal data and block login."""
    u.email = f"deleted-{u.id}@deleted.invalid"; u.full_name = "Deleted user"; u.phone = None; u.status = "deleted"
    u.password_hash = generate_password_hash(secrets.token_hex(16))
    if u.profile: u.profile.bio = u.profile.city = None; u.profile.share_contact = False
    Notification.query.filter_by(user_id=u.id).delete()
