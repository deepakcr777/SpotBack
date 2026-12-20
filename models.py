import uuid
from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from extensions import db, login_manager

def now(): return datetime.now(timezone.utc)
def pid(): return uuid.uuid4().hex[:12]

class Stamped:
    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, default=now, nullable=False)

class PasswordMixin:
    password_hash = db.Column(db.String(255), nullable=False)
    def set_password(self, pw): self.password_hash = generate_password_hash(pw)
    def check_password(self, pw): return check_password_hash(self.password_hash, pw)

class User(Stamped, PasswordMixin, UserMixin, db.Model):
    __tablename__ = "users"
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    full_name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30))
    status = db.Column(db.String(20), default="active", nullable=False, index=True)  # active|suspended
    profile = db.relationship("UserProfile", uselist=False, backref="user")
    def get_id(self): return f"u:{self.id}"
    @property
    def is_active(self): return self.status == "active"

class AdminUser(Stamped, PasswordMixin, UserMixin, db.Model):
    __tablename__ = "admin_users"
    email = db.Column(db.String(255), unique=True, nullable=False)
    full_name = db.Column(db.String(120), nullable=False)
    is_active_admin = db.Column(db.Boolean, default=True)
    def get_id(self): return f"a:{self.id}"
    @property
    def is_active(self): return self.is_active_admin

@login_manager.user_loader
def load_user(key):
    kind, _, i = key.partition(":")
    model = {"u": User, "a": AdminUser}.get(kind)
    return db.session.get(model, int(i)) if model and i.isdigit() else None

class UserProfile(Stamped, db.Model):
    __tablename__ = "user_profiles"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False)
    bio = db.Column(db.Text); city = db.Column(db.String(80))
    share_contact = db.Column(db.Boolean, default=False)

class ItemCategory(Stamped, db.Model):
    __tablename__ = "item_categories"
    name = db.Column(db.String(60), unique=True, nullable=False)
    icon = db.Column(db.String(40), default="package")
    enabled = db.Column(db.Boolean, default=True)

class _ItemBase(Stamped):
    public_id = db.Column(db.String(12), default=pid, unique=True, index=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    brand = db.Column(db.String(80)); color = db.Column(db.String(40))
    location_text = db.Column(db.String(200))
    lat = db.Column(db.Float); lng = db.Column(db.Float)
    event_at = db.Column(db.DateTime)
    updated_at = db.Column(db.DateTime, default=now, onupdate=now)

class MissingItem(_ItemBase, db.Model):
    __tablename__ = "missing_items"
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    category_id = db.Column(db.Integer, db.ForeignKey("item_categories.id"), index=True)
    private_details = db.Column(db.Text)  # never rendered publicly
    status = db.Column(db.String(25), default="pending_review", index=True)
    owner = db.relationship("User", backref="missing_items")
    category = db.relationship("ItemCategory")

class FoundItem(_ItemBase, db.Model):
    __tablename__ = "found_items"
    finder_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    category_id = db.Column(db.Integer, db.ForeignKey("item_categories.id"), index=True)
    storage_info = db.Column(db.String(200))
    private_details = db.Column(db.Text)
    status = db.Column(db.String(25), default="pending_review", index=True)
    finder = db.relationship("User", backref="found_items")
    category = db.relationship("ItemCategory")

class SightingReport(Stamped, db.Model):
    __tablename__ = "sighting_reports"
    missing_item_id = db.Column(db.Integer, db.ForeignKey("missing_items.id"), nullable=False, index=True)
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    category = db.Column(db.String(40), nullable=False)
    description = db.Column(db.Text, nullable=False)
    notes = db.Column(db.Text)
    location_text = db.Column(db.String(200)); lat = db.Column(db.Float); lng = db.Column(db.Float)
    seen_at = db.Column(db.DateTime)
    status = db.Column(db.String(25), default="new", index=True)
    flagged = db.Column(db.Boolean, default=False)
    item = db.relationship("MissingItem", backref="sightings")
    reporter = db.relationship("User")

class OwnershipClaim(Stamped, db.Model):
    __tablename__ = "ownership_claims"
    claimant_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    missing_item_id = db.Column(db.Integer, db.ForeignKey("missing_items.id"))
    found_item_id = db.Column(db.Integer, db.ForeignKey("found_items.id"))
    explanation = db.Column(db.Text, nullable=False)
    serial_number = db.Column(db.String(120)); identifying_marks = db.Column(db.Text)
    status = db.Column(db.String(25), default="pending", index=True)
    decision_note = db.Column(db.Text)
    owner_confirmed = db.Column(db.Boolean, default=False)      # handover confirmations
    claimant_confirmed = db.Column(db.Boolean, default=False)
    claimant = db.relationship("User")
    missing_item = db.relationship("MissingItem")
    found_item = db.relationship("FoundItem")
    __table_args__ = (db.CheckConstraint("missing_item_id IS NOT NULL OR found_item_id IS NOT NULL"),)

class ItemImage(Stamped, db.Model):  # public item photos only
    __tablename__ = "item_images"
    missing_item_id = db.Column(db.Integer, db.ForeignKey("missing_items.id"))
    found_item_id = db.Column(db.Integer, db.ForeignKey("found_items.id"))
    storage_key = db.Column(db.String(255), nullable=False)

class EvidenceFile(Stamped, db.Model):  # private; served only via authorized route
    __tablename__ = "evidence_files"
    uploader_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    claim_id = db.Column(db.Integer, db.ForeignKey("ownership_claims.id"))
    sighting_id = db.Column(db.Integer, db.ForeignKey("sighting_reports.id"))
    storage_key = db.Column(db.String(255), nullable=False, unique=True)
    mime_type = db.Column(db.String(60), nullable=False)
    label = db.Column(db.String(30), default="other")

class Conversation(Stamped, db.Model):
    __tablename__ = "conversations"
    subject = db.Column(db.String(150))
    context = db.Column(db.String(80), index=True)   # e.g. sighting:5, claim:3, item:found:abc
    members = db.relationship("ConversationMember", backref="conversation")

class ConversationMember(Stamped, db.Model):
    __tablename__ = "conversation_members"
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversations.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    blocked = db.Column(db.Boolean, default=False)   # this member has blocked the conversation
    user = db.relationship("User")
    __table_args__ = (db.UniqueConstraint("conversation_id", "user_id"),)

class Message(Stamped, db.Model):
    __tablename__ = "messages"
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversations.id"), nullable=False, index=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    body = db.Column(db.Text, nullable=False)
    read_at = db.Column(db.DateTime)
    attachment_key = db.Column(db.String(255)); attachment_mime = db.Column(db.String(60))
    sender = db.relationship("User")

class Notification(Stamped, db.Model):
    __tablename__ = "notifications"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    kind = db.Column(db.String(40), nullable=False)
    text = db.Column(db.String(300), nullable=False)
    link = db.Column(db.String(255))
    read = db.Column(db.Boolean, default=False, index=True)

class SavedItem(Stamped, db.Model):
    __tablename__ = "saved_items"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    missing_item_id = db.Column(db.Integer, db.ForeignKey("missing_items.id"))
    found_item_id = db.Column(db.Integer, db.ForeignKey("found_items.id"))

class WebsiteSetting(Stamped, db.Model):
    __tablename__ = "website_settings"
    key = db.Column(db.String(60), unique=True, nullable=False)
    value = db.Column(db.Text)

class AdminActivityLog(Stamped, db.Model):
    __tablename__ = "admin_activity_logs"
    admin_id = db.Column(db.Integer, db.ForeignKey("admin_users.id"), nullable=False, index=True)
    action = db.Column(db.String(80), nullable=False)
    target = db.Column(db.String(120)); reason = db.Column(db.Text)

class ContentReport(Stamped, db.Model):
    __tablename__ = "content_reports"
    reporter_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    target_type = db.Column(db.String(30), nullable=False); target_id = db.Column(db.Integer, nullable=False)
    reason = db.Column(db.Text, nullable=False)
    status = db.Column(db.String(20), default="open", index=True)
    resolution = db.Column(db.Text)

DEFAULT_CATEGORIES = ["Electronics","Mobile Phones","Laptops","Watches","Jewellery","Bags","Documents",
    "Wallets","Keys","Clothing","Books","Vehicles","Pets","Other"]
