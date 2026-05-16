"""
Pipeline: orchestrates blocking → scoring → thresholding.

DEFAULT_THRESHOLD = 0.55

Threshold selection rationale (derived from labeled pairs):
  Lowest confident match  : CRM-1016 ↔ CAL-A17 ≈ 0.75  (2-hour time gap)
  Highest confident non-match: CRM-1001 ↔ CAL-A8 ≈ 0.48  (same person, different date)
  Decision margin: 0.27 → threshold of 0.55 sits at the midpoint.

One-to-many note:
  The pipeline can produce multiple Calendar matches for a single CRM record
  (e.g., CRM-1005 may match both CAL-A5 and CAL-A6, which are labeled duplicates).
  This is intentional — deduplication is a downstream concern and is documented
  in the README. The API /matches endpoint exposes all matches above threshold.
"""

from typing import List

from src.matching.blocker import generate_candidate_pairs
from src.matching.scorer import score_pair

DEFAULT_THRESHOLD = 0.55


def run_pipeline(
    crm_records: List[dict],
    cal_records: List[dict],
    threshold: float = DEFAULT_THRESHOLD,
) -> List[dict]:
    """
    Run the full matching pipeline; return matches above threshold sorted by
    confidence descending.
    """
    # Step 1: generate candidate pairs via date-based blocking
    #         reduces 440 pairs → ~27 without missing any true matches
    candidates = generate_candidate_pairs(crm_records, cal_records)

    # Step 2: score every candidate, keep only those above the threshold
    all_scored = [score_pair(crm, cal) for crm, cal in candidates]
    matches = [r for r in all_scored if r["confidence"] >= threshold]

    # Step 3: sort by confidence descending so the best matches appear first
    return sorted(matches, key=lambda x: x["confidence"], reverse=True)


def run_pipeline_all(
    crm_records: List[dict],
    cal_records: List[dict],
    threshold: float = DEFAULT_THRESHOLD,
) -> dict:
    """
    Run the pipeline and return both the filtered matches and all scored pairs.
    The full `all_scored` list is needed for evaluation metrics and threshold
    sweep analysis.
    """
    # Step 1: blocking — only compare records that share a date
    candidates = generate_candidate_pairs(crm_records, cal_records)

    # Step 2: score every candidate pair (all kept for threshold sweep / evaluation)
    all_scored = [score_pair(crm, cal) for crm, cal in candidates]

    # Step 3: filter to matches; sort best-first
    matches = [r for r in all_scored if r["confidence"] >= threshold]
    matches.sort(key=lambda x: x["confidence"], reverse=True)

    return {
        "threshold": threshold,
        "total_candidates_evaluated": len(all_scored),  # useful for blocking efficiency stats
        "matches": matches,                              # pairs above threshold
        "all_scored": sorted(all_scored, key=lambda x: x["confidence"], reverse=True),  # full set for evaluation
    }
