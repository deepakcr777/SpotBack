import smtplib
from email.message import EmailMessage
from flask import current_app

def send_email(to, subject, body):
    """Send via SMTP when MAIL_SERVER is set. Without it, nothing is sent (dev shows the text in the log only)."""
    c = current_app.config
    if not c.get("MAIL_SERVER"):
        current_app.logger.warning("MAIL_SERVER not configured; email to %s was not sent.", to)
        if not c["IS_PRODUCTION"]: current_app.logger.info("DEV EMAIL to %s | %s\n%s", to, subject, body)
        return False
    msg = EmailMessage(); msg["From"], msg["To"], msg["Subject"] = c["MAIL_FROM"], to, subject; msg.set_content(body)
    try:
        with smtplib.SMTP(c["MAIL_SERVER"], c["MAIL_PORT"], timeout=10) as s:
            s.starttls()
            if c.get("MAIL_USERNAME"): s.login(c["MAIL_USERNAME"], c["MAIL_PASSWORD"])
            s.send_message(msg)
        return True
    except Exception:
        current_app.logger.exception("Failed to send email to %s", to); return False
