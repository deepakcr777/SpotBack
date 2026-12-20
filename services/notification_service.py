from extensions import db
from models import Notification

def notify(user_id, kind, text, link=None):
    """Queue a database-backed notification; the caller commits."""
    n = Notification(user_id=user_id, kind=kind, text=text[:300], link=link)
    db.session.add(n)
    return n
