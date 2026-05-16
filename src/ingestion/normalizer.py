"""
Normalizer: cleans and standardizes raw CRM and Calendar records before matching.

Known data quality issues handled here:
  CRM-1008  : malformed date "03-15/2025" — non-standard format
  CAL-A4    : Z-suffix (UTC) on start_time, all others are naive local
              Decision: strip Z and treat as naive. The 5-hour apparent gap for
              CRM-1004/CAL-A4 is compensated by strong date + person + location
              alignment (combined confidence ~0.80).
  CAL-A16   : obfuscated email "raj.patel[at]atlasvc.com"
  CAL-A11   : missing seconds on end_time ("T20:00"), empty attendees list
  CRM-1007  : null meeting_time
  CRM-1017  : client_name = "Multiple" — placeholder, not a real name
"""

import re
from datetime import date, time, datetime
from typing import Optional


# ── Format tables ────────────────────────────────────────────────────────────

DATE_FORMATS = [
    "%Y-%m-%d",   # 2025-03-10  (standard ISO)
    "%m-%d/%Y",   # 03-15/2025  (CRM-1008 malformed)
    "%m/%d/%Y",   # 03/15/2025
    "%d-%m-%Y",   # 15-03-2025
]

TIME_FORMATS = [
    "%H:%M:%S",
    "%H:%M",
]

# Placeholder client_name values that carry no signal for person matching
_NON_INFORMATIVE_NAMES = {"multiple", "n/a", "tbd", "various", ""}


# ── Public normalizers ────────────────────────────────────────────────────────

def normalize_date(raw: Optional[str]) -> Optional[date]:
    """
    Parse a date string using multiple formats.
    Returns None (with no exception) for unrecognized input.
    """
    if not raw:
        return None
    raw = raw.strip()
    # Try each known format in order; return on first success
    # This is how we handle CRM-1008's "03-15/2025" alongside standard ISO dates
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue  # try next format
    return None  # no format matched → caller gets None, not a crash


def normalize_time(raw: Optional[str]) -> Optional[time]:
    """Parse HH:MM or HH:MM:SS. Returns None on failure."""
    if not raw:
        return None
    raw = raw.strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(raw, fmt).time()
        except ValueError:
            continue
    return None


def normalize_datetime(raw: Optional[str]) -> Optional[datetime]:
    """
    Parse an ISO datetime string.

    Design decision — timezone handling:
      The Z suffix is stripped and all timestamps are treated as naive local time.
      This is intentional: the data mixes Z-suffixed (CAL-A4) and non-Z timestamps
      with no stated timezone. Converting Z to UTC and assuming the rest are ET
      would require a timezone assumption not supported by the data. Treating all
      as naive local keeps behavior consistent and predictable. CAL-A4 still
      matches CRM-1004 via date + person + location alignment.
    """
    if not raw:
        return None

    # Strip trailing Z (UTC marker) — treat all times as naive local
    raw = raw.strip().rstrip("Z")

    # Fix missing seconds component — CAL-A11 end_time is "T20:00" (no seconds)
    # Regex: match "T" followed by HH:MM at end of string, append ":00"
    raw = re.sub(r"T(\d{2}:\d{2})$", r"T\1:00", raw)

    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    return None  # unrecognized format → None, not a crash


def normalize_email(raw: Optional[str]) -> Optional[str]:
    """
    Lowercase and fix obfuscated emails.
    "raj.patel[at]atlasvc.com" → "raj.patel@atlasvc.com"  (CAL-A16)
    """
    if not raw:
        return None
    return raw.strip().replace("[at]", "@").lower()


def name_from_email(email: Optional[str]) -> str:
    """
    Derive a human-readable name from an email prefix.
    "david.park@meridiancap.com" → "david park"
    """
    if not email:
        return ""
    prefix = (normalize_email(email) or "").split("@")[0]
    return re.sub(r"[._\-]+", " ", prefix).strip()


def domain_from_email(email: Optional[str]) -> str:
    """
    Extract the primary domain label (no TLD).
    "david.park@meridiancap.com" → "meridiancap"
    """
    if not email:
        return ""
    email = normalize_email(email) or ""
    if "@" not in email:
        return ""
    domain_part = email.split("@")[1]
    return domain_part.split(".")[0]


def is_informative_name(name: Optional[str]) -> bool:
    """Return False for placeholder values like 'Multiple', None, empty."""
    return bool(name) and name.lower().strip() not in _NON_INFORMATIVE_NAMES


# ── Record-level normalization ────────────────────────────────────────────────

def normalize_crm_record(record: dict) -> dict:
    """
    Return a copy of the CRM record enriched with parsed fields (_date, _time).
    Original raw fields are preserved for auditability.
    """
    out = dict(record)
    out["_date"] = normalize_date(record.get("meeting_date"))
    out["_time"] = normalize_time(record.get("meeting_time"))
    return out


def normalize_cal_record(record: dict) -> dict:
    """
    Return a copy of the Calendar record enriched with _datetime, _date, _time.
    Attendee emails are also normalized (lowercase, [at] fix).
    """
    out = dict(record)
    dt = normalize_datetime(record.get("start_time"))
    out["_datetime"] = dt
    out["_date"] = dt.date() if dt else None
    out["_time"] = dt.time() if dt else None
    out["attendees"] = [
        normalize_email(e)
        for e in (record.get("attendees") or [])
        if e
    ]
    return out
