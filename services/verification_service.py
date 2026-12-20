"""Claim workflow rules. Nothing here ever approves a claim automatically: a human reviewer decides."""
from models import MissingItem, FoundItem

LABELS = {"pending": "Pending", "under_review": "Under Review", "more_info_required": "More Information Required",
          "approved": "Approved", "rejected": "Rejected", "disputed": "Disputed", "returned": "Returned"}
REVIEWER_FROM = {"pending", "under_review", "more_info_required"}
REVIEWER_TO = {"under_review", "more_info_required", "approved", "rejected"}
NOTE_REQUIRED = {"more_info_required", "rejected"}

def item_of(claim):
    return ("missing", claim.missing_item) if claim.missing_item_id else ("found", claim.found_item)

def reviewer_id(claim):
    kind, item = item_of(claim)
    return item.owner_id if kind == "missing" else item.finder_id

def mark_item_returned(claim):
    kind, item = item_of(claim)
    item.status = "recovered" if kind == "missing" else "returned"
