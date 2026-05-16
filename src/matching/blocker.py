"""
Blocker: reduces the 20×22=440 candidate pair space before scoring.

Strategy — block by normalized meeting date:
  - A CRM record dated 2025-03-10 is only compared against Calendar events
    on that same date, cutting average candidates per record from 22 to ~3.
  - CRM records with an unparseable date (e.g., CRM-1007 with null time but
    parseable date) fall back to comparing against *all* Calendar records.
  - Calendar records without a parseable date are included in every bucket
    so they are never silently dropped.

This design means the blocker has perfect recall by construction: no true
match can be missed by the blocking step (assuming same-day meetings, which
is true for all labeled pairs in the dataset).
"""

from collections import defaultdict
from typing import Dict, List, Tuple


def generate_candidate_pairs(
    crm_records: List[dict],
    cal_records: List[dict],
) -> List[Tuple[dict, dict]]:
    """
    Return (crm, cal) candidate pairs after date-based blocking.

    Time complexity: O(|CRM| × avg_cal_per_date) ≈ O(20 × 3) = O(60)
    vs brute-force O(20 × 22) = O(440).
    """
    # Build an index: date → [calendar events on that date]
    # This is the core of blocking: instead of O(n²), we only compare
    # records that share a date → O(n × avg_events_per_date)
    cal_by_date: Dict[object, List[dict]] = defaultdict(list)
    cal_no_date: List[dict] = []  # calendar events with no parseable date

    for cal in cal_records:
        if cal.get("_date"):
            cal_by_date[cal["_date"]].append(cal)  # index by date object
        else:
            cal_no_date.append(cal)  # keep undated records in a catch-all bucket

    pairs: List[Tuple[dict, dict]] = []

    for crm in crm_records:
        crm_date = crm.get("_date")

        if crm_date:
            # Normal case: compare this CRM record only against calendar events
            # on the same date, plus any calendar records that have no date
            # (undated cal records are never silently dropped)
            candidates = cal_by_date.get(crm_date, []) + cal_no_date
        else:
            # CRM date is missing/unparseable → fall back to comparing against
            # all calendar records (conservative: never miss a potential match)
            candidates = cal_records

        for cal in candidates:
            pairs.append((crm, cal))  # each (crm, cal) tuple is one candidate pair

    return pairs
