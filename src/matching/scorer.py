"""
Scorer: computes a match confidence score (0.0–1.0) for a CRM–Calendar pair.

Feature weights (must sum to 1.0):
  date match      0.40  ← strongest single signal; date mismatch is near-disqualifying
  time proximity  0.20  ← important but tolerant of data-entry errors
  person match    0.25  ← client name vs attendee email-derived names (fuzzy)
  location        0.08  ← useful when present; many records have null location
  organizer/owner 0.07  ← CRM relationship_owner vs Calendar organizer email

Design decisions:

  DATE (0.40):
    Exact date match scores 1.0. Adjacent-day scores 0.2 to handle timezone
    edge cases (e.g., CAL-A4 stored as UTC which may shift the calendar date
    by one day relative to local time). Two or more days apart scores 0.0.

  TIME (0.20):
    Stepped decay rather than continuous:
      ≤ 15 min  → 1.0   (exact or near-exact)
      ≤ 60 min  → 0.7   (late entry, rounding)
      ≤ 120 min → 0.3   (CRM-1016/CAL-A17 is a labeled match with 2-hr gap)
      > 120 min → 0.0
    Null time on either side → 0.4 (partial credit, not full penalty).
    This ensures CRM-1007 (null meeting_time) is not unfairly penalized.

  PERSON (0.25):
    CRM stores client_name as "First Last". Calendar stores attendee emails.
    Strategy: derive name from email prefix ("david.park@..." → "david park"),
    fuzzy-compare with client_name using token_sort_ratio (handles word-order
    differences). Take the best match across all non-internal attendees.
    Blended with a company domain fuzzy match (70% name, 30% domain).
    Placeholder values ("Multiple", null, "N/A") score 0.0.

  LOCATION (0.08):
    Partial string ratio handles abbreviated location names (e.g.,
    "Conference Room B" matching "HQ - Conference Room B").
    Known conflict: CRM-1002 says In-Person while CAL-A2 says Zoom.
    This is flagged by the mode-conflict check, which caps the score at 0.1.

  ORGANIZER/OWNER (0.07):
    Maps CRM relationship_owner ("Sarah Chen") to Calendar organizer email
    prefix ("sarah.chen") via name_from_email, then fuzzy-compares.

Threshold: 0.55 (default). Selected by inspecting labeled pairs:
  - Lowest labeled-match confidence:    ~0.75 (CRM-1016/CAL-A17, 2-hr gap)
  - Highest labeled-non-match confidence: ~0.48 (CRM-1001/CAL-A8, same person)
  - Gap of 0.27 → 0.55 sits in the center with comfortable margin on both sides.
"""

from datetime import datetime, time
from typing import Optional

from thefuzz import fuzz

from src.ingestion.normalizer import name_from_email, domain_from_email, is_informative_name

WEIGHTS = {
    "date": 0.40,
    "time": 0.20,
    "person": 0.25,
    "location": 0.08,
    "organizer": 0.07,
}

_INTERNAL_DOMAIN = "@firma.com"


# ── Individual feature scorers ────────────────────────────────────────────────

def _score_date(crm: dict, cal: dict) -> float:
    d_crm = crm.get("_date")  # parsed datetime.date from CRM meeting_date
    d_cal = cal.get("_date")  # parsed datetime.date from Calendar start_time

    # If either side has no parseable date, we can't compare → no contribution
    if d_crm is None or d_cal is None:
        return 0.0

    delta = abs((d_crm - d_cal).days)

    if delta == 0:
        return 1.0  # exact same day — strongest possible date signal
    if delta == 1:
        # Off-by-one-day can happen when CAL has Z (UTC) suffix and CRM is local
        # e.g., a 23:00 UTC event on Mar 13 = Mar 14 local time
        return 0.2
    # Two or more days apart → almost certainly different meetings
    return 0.0


def _time_diff_minutes(t1: time, t2: time) -> float:
    # datetime.combine lets us subtract two time objects via a common anchor date
    anchor = datetime.today().date()
    dt1 = datetime.combine(anchor, t1)
    dt2 = datetime.combine(anchor, t2)
    return abs((dt1 - dt2).total_seconds() / 60.0)


def _score_time(crm: dict, cal: dict) -> float:
    t_crm = crm.get("_time")  # datetime.time or None (e.g., CRM-1007 has null)
    t_cal = cal.get("_time")  # datetime.time from Calendar start_time

    # Missing time on either side → 0.4 partial credit (not full penalty)
    # Rationale: CRM-1007 has no meeting_time stored; we shouldn't discard the pair
    if t_crm is None or t_cal is None:
        return 0.4

    diff = _time_diff_minutes(t_crm, t_cal)

    # Stepped decay (not continuous) to handle real-world data-entry slop:
    #   ≤15 min  → exact / near-exact (e.g., 14:00 vs 14:05)
    #   ≤60 min  → likely same meeting, one side rounded or entered late
    #   ≤120 min → still possible (CRM-1016/CAL-A17 is a LABELED match at 120 min)
    #   >120 min → almost certainly different meetings
    if diff <= 15:
        return 1.0
    if diff <= 60:
        return 0.7
    if diff <= 120:
        return 0.3
    return 0.0


def _score_person(crm: dict, cal: dict) -> float:
    """
    Fuzzy match CRM client_name against Calendar attendee email-derived names.
    Skips internal @firma.com addresses — they are firm staff, not clients.
    """
    client_name = (crm.get("client_name") or "").strip()

    # Skip placeholders: "Multiple", null, "N/A" carry no matching signal
    if not is_informative_name(client_name):
        return 0.0

    attendees = cal.get("attendees") or []  # already normalized (lowercase, [at] fixed)

    # Remove internal firm addresses — they are staff, not clients
    # Example: "sarah.chen@firma.com" is always present; skip it
    external = [e for e in attendees if e and _INTERNAL_DOMAIN not in e]
    if not external:
        return 0.0  # no external attendees → can't match client

    client_lower = client_name.lower()
    client_company = (crm.get("client_company") or "").lower()

    # Name score: CRM "David Park" vs email prefix "david park" (from david.park@...)
    # token_sort_ratio handles word-order differences ("Park David" == "David Park")
    # Take the BEST match across all external attendees — one is enough
    name_score = max(
        fuzz.token_sort_ratio(client_lower, name_from_email(e)) / 100.0
        for e in external
    )

    # Domain score: "meridiancap" (from email) vs "Meridian Capital" (from CRM)
    # partial_ratio handles substring matches ("meridiancap" in "meridian capital")
    domain_score = 0.0
    if client_company:
        domain_score = max(
            fuzz.partial_ratio(domain_from_email(e), client_company) / 100.0
            for e in external
        )

    # Blend: name is the primary signal (70%), domain adds corroboration (30%)
    return 0.70 * name_score + 0.30 * domain_score


def _score_location(crm: dict, cal: dict) -> float:
    loc_crm = (crm.get("location") or "").lower().strip()
    loc_cal = (cal.get("location") or "").lower().strip()

    # Missing location on either side → 0.0 (no signal, not a penalty)
    if not loc_crm or not loc_cal:
        return 0.0

    # Perfect string match (after lowercase)
    if loc_crm == loc_cal:
        return 1.0

    # Detect virtual meeting indicators from location text OR meeting_type field
    crm_virtual = "zoom" in loc_crm or (crm.get("meeting_type") or "").lower() in ("virtual", "zoom")
    cal_virtual  = "zoom" in loc_cal or "teams" in loc_cal or "virtual" in loc_cal

    # Explicit mode conflict: CRM says "In-Person" but Calendar says Zoom
    # Known case: CRM-1002 / CAL-A2 — labeled as a match despite the conflict
    # Penalize heavily (0.1) but don't zero out; it may be a data-entry error
    crm_inperson = (crm.get("meeting_type") or "").lower() == "in-person"
    if crm_inperson and cal_virtual:
        return 0.1

    # Both virtual → soft match regardless of specific platform
    # "Zoom" vs "Microsoft Teams" → both remote, score 0.8
    if crm_virtual and cal_virtual:
        return 0.8

    # General case: fuzzy partial ratio
    # partial_ratio handles abbreviations: "Conference Room B" inside "HQ - Conference Room B"
    return fuzz.partial_ratio(loc_crm, loc_cal) / 100.0


def _score_organizer(crm: dict, cal: dict) -> float:
    """Map CRM relationship_owner name to Calendar organizer email-derived name."""
    owner     = (crm.get("relationship_owner") or "").lower().strip()  # e.g. "sarah chen"
    organizer = (cal.get("organizer") or "").lower().strip()           # e.g. "sarah.chen@firma.com"

    if not owner or not organizer:
        return 0.0

    # name_from_email: "sarah.chen@firma.com" → "sarah chen"
    # token_sort_ratio: 100 if both normalize to the same tokens regardless of order
    return fuzz.token_sort_ratio(owner, name_from_email(organizer)) / 100.0


# ── Main scoring function ─────────────────────────────────────────────────────

def score_pair(crm: dict, cal: dict) -> dict:
    """
    Score a CRM–Calendar pair across all features.

    Returns:
        dict with crm_id, calendar_id, confidence (0–1), and per-feature scores
        for full interpretability.
    """
    # Compute each feature independently — scores are 0.0 to 1.0
    feature_scores = {
        "date":      _score_date(crm, cal),
        "time":      _score_time(crm, cal),
        "person":    _score_person(crm, cal),
        "location":  _score_location(crm, cal),
        "organizer": _score_organizer(crm, cal),
    }

    # Weighted sum: confidence = Σ (weight_i × score_i)
    # All weights sum to 1.0, so confidence is also in [0.0, 1.0]
    confidence = sum(WEIGHTS[k] * v for k, v in feature_scores.items())

    return {
        "crm_id":         crm.get("crm_id"),
        "calendar_id":    cal.get("event_id"),
        "confidence":     round(confidence, 4),
        # Per-feature breakdown kept in output for interpretability and debugging
        "feature_scores": {k: round(v, 4) for k, v in feature_scores.items()},
    }
