"""Private 1:1 messaging. Every route verifies conversation membership server-side."""
from flask import Blueprint, render_template, request, redirect, url_for, flash, abort, send_file
from flask_login import current_user
from extensions import db, limiter
from models import (Conversation, ConversationMember, Message, User, SightingReport, OwnershipClaim,
                    MissingItem, FoundItem, ContentReport, now)
from routes.dashboard import user_required
from services import storage_service as storage
from services import verification_service as vs
from services.notification_service import notify

bp = Blueprint("messaging", __name__)

def load(cid):
    conv = db.get_or_404(Conversation, cid)
    me = ConversationMember.query.filter_by(conversation_id=cid, user_id=current_user.id).first()
    if not me: abort(404)   # non-members learn nothing
    other = ConversationMember.query.filter(ConversationMember.conversation_id == cid, ConversationMember.user_id != current_user.id).first()
    return conv, me, other

def other_user(conv):
    m = next((m for m in conv.members if m.user_id != current_user.id), None)
    return m.user if m else None

@bp.route("/messages")
@user_required
def index():
    uid = current_user.id; q = request.args.get("q", "").strip()[:100]
    ids = [m.conversation_id for m in ConversationMember.query.filter_by(user_id=uid)]
    convs = Conversation.query.filter(Conversation.id.in_(ids)).all() if ids else []
    if q:
        hit = {r[0] for r in db.session.query(Message.conversation_id).filter(
            Message.conversation_id.in_(ids), Message.body.icontains(q, autoescape=True))}
        ql = q.lower()
        convs = [c for c in convs if c.id in hit or (c.subject and ql in c.subject.lower()) or ql in other_user(c).full_name.lower()]
    rows = []
    for c in convs:
        last = Message.query.filter_by(conversation_id=c.id).order_by(Message.id.desc()).first()
        unread = Message.query.filter(Message.conversation_id == c.id, Message.sender_id != uid, Message.read_at.is_(None)).count()
        rows.append(dict(c=c, other=other_user(c), last=last, unread=unread))
    rows.sort(key=lambda r: (r["last"] or r["c"]).created_at, reverse=True)
    return render_template("messages.html", rows=rows, q=q)

@bp.route("/messages/start", methods=["POST"])
@user_required
@limiter.limit("30/hour")
def start():
    kind, ref, me = request.form.get("kind", ""), request.form.get("ref", ""), current_user.id
    if kind == "sighting" and ref.isdigit():
        s = db.get_or_404(SightingReport, int(ref)); owner = s.item.owner_id
        if me not in (owner, s.reporter_id): abort(404)
        other, subject, ctx = (s.reporter_id if me == owner else owner), f"Sighting: {s.item.title}", f"sighting:{s.id}"
        if me == owner and s.status in ("new", "under_review"): s.status = "contact_requested"
    elif kind == "claim" and ref.isdigit():
        c = db.get_or_404(OwnershipClaim, int(ref)); rid = vs.reviewer_id(c)
        if me not in (rid, c.claimant_id): abort(404)
        other, subject, ctx = (c.claimant_id if me == rid else rid), f"Claim: {vs.item_of(c)[1].title}", f"claim:{c.id}"
    elif kind in ("missing", "found"):
        item = {"missing": MissingItem, "found": FoundItem}[kind].query.filter_by(public_id=ref, status="published").first_or_404()
        other = item.owner_id if kind == "missing" else item.finder_id
        if other == me: abort(403)
        subject, ctx = f"About: {item.title}", f"item:{kind}:{ref}"
    else:
        abort(404)
    conv = next((c for c in Conversation.query.filter_by(context=ctx) if {m.user_id for m in c.members} == {me, other}), None)
    if not conv:
        conv = Conversation(subject=subject, context=ctx); db.session.add(conv); db.session.flush()
        db.session.add_all([ConversationMember(conversation_id=conv.id, user_id=me), ConversationMember(conversation_id=conv.id, user_id=other)])
    db.session.commit()
    return redirect(url_for("messaging.thread", cid=conv.id))

@bp.route("/messages/<int:cid>")
@user_required
def thread(cid):
    conv, me, other = load(cid)
    msgs = Message.query.filter_by(conversation_id=cid).order_by(Message.id).all()
    for m in msgs:
        if m.sender_id != current_user.id and m.read_at is None: m.read_at = now()
    db.session.commit()
    return render_template("conversation.html", conv=conv, me=me, other=other, other_name=other.user.full_name,
                           msgs=msgs, blocked=any(m.blocked for m in conv.members))

@bp.route("/messages/<int:cid>/send", methods=["POST"])
@user_required
@limiter.limit("60/minute")
def send(cid):
    conv, me, other = load(cid)
    if any(m.blocked for m in conv.members): abort(403)
    body = request.form.get("body", "").strip()[:2000]; key = None; up = request.files.get("attachment")
    if up and up.filename:
        try: key = storage.save_upload(up, allowed=storage.IMAGES_AND_PDF)
        except storage.UploadError as ex:
            flash(str(ex), "error"); return redirect(url_for("messaging.thread", cid=cid))
    if not body and not key:
        flash("Write a message or attach a file.", "error"); return redirect(url_for("messaging.thread", cid=cid))
    db.session.add(Message(conversation_id=cid, sender_id=current_user.id, body=body or "(attachment)",
                           attachment_key=key, attachment_mime=storage.mime_for(key) if key else None))
    notify(other.user_id, "message", f"New message from {current_user.full_name}.", url_for("messaging.thread", cid=cid))
    db.session.commit()
    return redirect(url_for("messaging.thread", cid=cid))

@bp.route("/messages/<int:cid>/attachment/<int:mid>")
@user_required
def attachment(cid, mid):
    load(cid)
    m = Message.query.filter_by(id=mid, conversation_id=cid).first_or_404()
    fh = storage.open_file(m.attachment_key) if m.attachment_key else None
    if not fh: abort(404)
    r = send_file(fh, mimetype=m.attachment_mime); r.headers["Cache-Control"] = "private, no-store"
    return r

@bp.route("/messages/<int:cid>/block", methods=["POST"])
@user_required
def block(cid):
    _, me, _ = load(cid); me.blocked = True; db.session.commit()
    flash("Conversation blocked. Neither side can send messages.", "success")
    return redirect(url_for("messaging.thread", cid=cid))

@bp.route("/messages/<int:cid>/unblock", methods=["POST"])
@user_required
def unblock(cid):
    _, me, _ = load(cid)
    if not me.blocked: abort(400)   # only the member who blocked can unblock
    me.blocked = False; db.session.commit()
    return redirect(url_for("messaging.thread", cid=cid))

@bp.route("/messages/<int:cid>/report", methods=["POST"])
@user_required
def report(cid):
    load(cid); reason = request.form.get("reason", "").strip()[:1000]
    if not reason:
        flash("Tell us what's wrong.", "error"); return redirect(url_for("messaging.thread", cid=cid))
    db.session.add(ContentReport(reporter_id=current_user.id, target_type="conversation", target_id=cid, reason=reason))
    db.session.commit(); flash("Reported to administrators.", "success")
    return redirect(url_for("messaging.thread", cid=cid))
