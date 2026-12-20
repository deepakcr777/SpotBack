from extensions import db
from models import WebsiteSetting

DEFAULTS = {
    "site_title": "SpotBack", "tagline": "Lost Something? Let's Bring It Back.", "logo_text": "📍",
    "hero_headline": "Lost Something? Let's Bring It Back.",
    "hero_subtitle": "Find missing belongings, report found items and help people reconnect with what matters.",
    "about_text": "SpotBack helps people reconnect with lost belongings through privacy-first reporting, sightings and proof-based claims.",
    "faq": "Is SpotBack free? | Yes, the core features are free.\nWhat if I see my item with someone? | Submit a sighting privately. Never confront anyone.\nHow do I prove it's mine? | Provide details only the owner would know, plus optional receipts or photos.",
    "contact_email": "hello@spotback.example", "footer_text": "Lost Something? Let's Bring It Back.",
    "terms_text": "By using SpotBack you agree to post truthful reports, respect privacy and never use the platform to harass or accuse others.",
    "privacy_text": "We never show phone numbers or personal emails publicly. Evidence and messages are private to their participants and administrators handling a report.",
    "announcement": "",
}
LIMITS = {"site_title": 80, "tagline": 160, "logo_text": 8, "hero_headline": 160, "hero_subtitle": 300, "contact_email": 120, "footer_text": 200, "announcement": 300}

def get_site():
    try: stored = {s.key: s.value for s in WebsiteSetting.query.all()}
    except Exception: stored = {}
    d = {k: (stored.get(k) if stored.get(k) is not None else v) for k, v in DEFAULTS.items()}
    d["faq_items"] = [tuple(p.strip() for p in line.split("|", 1)) for line in d["faq"].splitlines() if "|" in line]
    return d

def save_site(form):
    changed = []
    for k in DEFAULTS:
        if k in form:
            v = form[k].strip()[:LIMITS.get(k, 5000)]
            row = WebsiteSetting.query.filter_by(key=k).first()
            if row is None: db.session.add(WebsiteSetting(key=k, value=v)); changed.append(k)
            elif row.value != v: row.value = v; changed.append(k)
    return changed
