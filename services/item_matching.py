"""Explainable missing<->found matching. Uses only PUBLIC fields (never private_details).
Scores are suggestions: the platform never declares two items to be the same."""
import math, re
from models import MissingItem, FoundItem, Notification
from extensions import db
from services.notification_service import notify

STOP = {"the", "and", "with", "for", "this", "that", "has", "was", "near", "lost", "found", "black", "my", "from"}
NOTIFY_MIN = 45

def tokens(s): return {t for t in re.findall(r"[a-z0-9]+", (s or "").lower()) if len(t) > 2 and t not in STOP}
def jaccard(a, b): return len(a & b) / len(a | b) if a and b else 0.0

def km(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))

def level(score): return "High" if score >= 65 else "Medium" if score >= NOTIFY_MIN else "Low" if score >= 30 else None

def score_pair(m, f):
    """Return {score, level, reasons} or None when the pair is implausible or too weak."""
    if m.category_id is None or m.category_id != f.category_id: return None
    cap = 100
    score, why = 30, [f"Same category ({m.category.name})"]
    shared = tokens(m.title) & tokens(f.title)
    pts = round(25 * min(1, jaccard(tokens(m.title), tokens(f.title)) * 1.5))
    if pts: score += pts; why.append("Similar titles (shared words: " + ", ".join(sorted(shared)) + ")")
    if m.brand and f.brand and m.brand.strip().lower() == f.brand.strip().lower(): score += 15; why.append(f"Same brand ({m.brand})")
    if m.color and f.color:
        if m.color.strip().lower() == f.color.strip().lower(): score += 10; why.append(f"Same color ({m.color})")
        else: score -= 10; cap = min(cap, 64); why.append(f"Note: colors differ ({m.color} vs {f.color})")
    d = round(10 * min(1, jaccard(tokens(m.description), tokens(f.description)) * 3))
    if d: score += d; why.append("Descriptions share keywords")
    if m.event_at and f.event_at:
        days = (f.event_at - m.event_at).days
        if days < -1: return None                       # found before it went missing
        if days <= 14: score += 10; why.append(f"Found {max(days, 0)} day(s) after it went missing")
        elif days <= 60: score += 4; why.append(f"Found {days} days after it went missing")
    if None not in (m.lat, m.lng, f.lat, f.lng):
        dist = km(m.lat, m.lng, f.lat, f.lng)
        if dist <= 2: score += 15; why.append(f"Locations about {dist:.1f} km apart")
        elif dist <= 10: score += 8; why.append(f"Locations about {dist:.0f} km apart")
        elif dist <= 50: score += 3; why.append(f"Locations about {dist:.0f} km apart")
        else: score -= 15; cap = min(cap, 44); why.append(f"Note: locations are far apart (~{dist:.0f} km)")
    else:
        common = tokens(m.location_text) & tokens(f.location_text)
        if common: score += 8; why.append("Location descriptions share: " + ", ".join(sorted(common)))
    score = max(0, min(cap, score)); lv = level(score)
    return {"score": score, "level": lv, "reasons": why} if lv else None

def _ranked(pairs):
    out = [dict(item=i, **r) for i, r in pairs if r]
    return sorted(out, key=lambda x: -x["score"])[:20]

def matches_for_missing(m):
    cands = FoundItem.query.filter_by(status="published", category_id=m.category_id).limit(200).all()
    return _ranked((f, score_pair(m, f)) for f in cands)

def matches_for_found(f):
    cands = MissingItem.query.filter_by(status="published", category_id=f.category_id).limit(200).all()
    return _ranked((m, score_pair(m, f)) for m in cands)

def on_published(kind, item):
    """Notify missing-item owners of strong possible matches (once per pair). Commits."""
    pairs = ([(item, x["item"], x) for x in matches_for_missing(item)] if kind == "missing"
             else [(x["item"], item, x) for x in matches_for_found(item)])
    for m, f, r in [p for p in pairs if p[2]["score"] >= NOTIFY_MIN][:3]:
        text = f"Possible match for \u201c{m.title}\u201d: \u201c{f.title}\u201d ({r['level']} confidence)."
        if not Notification.query.filter_by(user_id=m.owner_id, text=text).first():
            notify(m.owner_id, "match", text, f"/matches/missing/{m.public_id}")
    db.session.commit()
