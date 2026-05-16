"""
Tests for src/matching/scorer.py

Each test corresponds to a specific labeled pair or known edge case from the data.
Tests verify that:
  - Confirmed matches score above the 0.55 threshold
  - Confirmed non-matches score below 0.55
  - Edge cases (malformed date, 2-hour time gap, obfuscated email) are handled
"""

import pytest

from src.ingestion.normalizer import normalize_cal_record, normalize_crm_record
from src.matching.scorer import score_pair

THRESHOLD = 0.55


# ── Helpers ───────────────────────────────────────────────────────────────────

def crm(**kwargs) -> dict:
    defaults = dict(
        crm_id="CRM-TEST", subject=None, client_name=None, client_company=None,
        relationship_owner=None, meeting_date=None, meeting_time=None,
        meeting_type=None, location=None, notes=None, status=None,
    )
    defaults.update(kwargs)
    return normalize_crm_record(defaults)


def cal(**kwargs) -> dict:
    defaults = dict(
        event_id="CAL-TEST", title=None, organizer=None, attendees=[],
        start_time=None, end_time=None, location=None, description=None,
        is_recurring=False, status=None,
    )
    defaults.update(kwargs)
    return normalize_cal_record(defaults)


# ── Confirmed matches (must score ≥ 0.55) ────────────────────────────────────

def test_crm1001_cal_a1_strong_match():
    """Labeled match — exact date/time, same person, same location."""
    c = crm(
        crm_id="CRM-1001", client_name="David Park",
        client_company="Meridian Capital", relationship_owner="Sarah Chen",
        meeting_date="2025-03-10", meeting_time="14:00",
        meeting_type="In-Person", location="HQ - Conference Room B",
    )
    e = cal(
        event_id="CAL-A1", organizer="sarah.chen@firma.com",
        attendees=["sarah.chen@firma.com", "david.park@meridiancap.com"],
        start_time="2025-03-10T14:00:00", location="Conference Room B",
    )
    result = score_pair(c, e)
    assert result["confidence"] >= 0.75, f"Expected strong match, got {result['confidence']}"


def test_crm1008_cal_a9_malformed_date_match():
    """CRM-1008 has malformed date '03-15/2025' — must still match CAL-A9."""
    c = crm(
        crm_id="CRM-1008", client_name="Lisa Tran",
        client_company="Atlas Ventures", relationship_owner="James Wu",
        meeting_date="03-15/2025", meeting_time="12:00",
        meeting_type="In-Person", location="The Capital Grille - Georgetown",
    )
    e = cal(
        event_id="CAL-A9", organizer="james.wu@firma.com",
        attendees=["james.wu@firma.com", "lisa.tran@atlasvc.com"],
        start_time="2025-03-15T12:00:00",
        location="The Capital Grille - Georgetown",
    )
    result = score_pair(c, e)
    assert result["confidence"] >= THRESHOLD, (
        f"Malformed date should not prevent match. Got {result['confidence']}"
    )


def test_crm1016_cal_a17_two_hour_time_gap_labeled_match():
    """
    Labeled match with 2-hour time discrepancy (CRM: 13:00, Calendar: 15:00).
    Time feature uses stepped decay — 2-hr gap scores 0.3, compensated by
    strong date + person + location + organizer alignment.
    """
    c = crm(
        crm_id="CRM-1016", client_name="Karen White",
        client_company="Redwood Institutional", relationship_owner="Sarah Chen",
        meeting_date="2025-03-27", meeting_time="13:00",
        meeting_type="Virtual", location="Microsoft Teams",
    )
    e = cal(
        event_id="CAL-A17", organizer="sarah.chen@firma.com",
        attendees=["sarah.chen@firma.com", "karen.white@redwoodinst.com"],
        start_time="2025-03-27T15:00:00", location="Microsoft Teams",
    )
    result = score_pair(c, e)
    assert result["confidence"] >= THRESHOLD, (
        f"2-hour gap should still match via other features. Got {result['confidence']}"
    )


def test_crm1017_cal_a20_multi_attendee_match():
    """CRM-1017 has client_name='Multiple' — person score is 0; match via date/time/location."""
    c = crm(
        crm_id="CRM-1017", client_name="Multiple",
        client_company="Fund VII Investors", relationship_owner="James Wu",
        meeting_date="2025-03-28", meeting_time="19:00",
        meeting_type="In-Person", location="The Palm - DC",
    )
    e = cal(
        event_id="CAL-A20", organizer="james.wu@firma.com",
        attendees=["james.wu@firma.com", "sarah.chen@firma.com",
                   "kevin.obrien@pinnaclegp.com", "external-guests"],
        start_time="2025-03-28T19:00:00", location="The Palm Restaurant",
    )
    result = score_pair(c, e)
    assert result["confidence"] >= THRESHOLD, (
        f"'Multiple' client_name — match should rely on date/location/organizer. "
        f"Got {result['confidence']}"
    )


# ── Confirmed non-matches (must score < 0.55) ─────────────────────────────────

def test_crm1001_cal_a8_same_person_different_date():
    """
    Labeled non-match: same person (David Park), same organizer,
    but different dates (2025-03-10 vs 2025-03-18). Date mismatch dominates.
    """
    c = crm(
        crm_id="CRM-1001", client_name="David Park",
        client_company="Meridian Capital", relationship_owner="Sarah Chen",
        meeting_date="2025-03-10", meeting_time="14:00",
        meeting_type="In-Person", location="HQ - Conference Room B",
    )
    e = cal(
        event_id="CAL-A8", organizer="sarah.chen@firma.com",
        attendees=["sarah.chen@firma.com", "david.park@meridiancap.com"],
        start_time="2025-03-18T15:00:00", location="Zoom",
    )
    result = score_pair(c, e)
    assert result["confidence"] < THRESHOLD, (
        f"Different dates should prevent match. Got {result['confidence']}"
    )


def test_crm1004_cal_a21_same_person_different_dates():
    """Labeled non-match: Patricia Langley, 2025-03-13 vs 2025-03-25."""
    c = crm(
        crm_id="CRM-1004", client_name="Patricia Langley",
        client_company="Crestview Holdings", relationship_owner="Sarah Chen",
        meeting_date="2025-03-13", meeting_time="14:00",
        meeting_type="In-Person", location="DC Office - Main Conference Room",
    )
    e = cal(
        event_id="CAL-A21", organizer="sarah.chen@firma.com",
        attendees=["sarah.chen@firma.com", "patricia.langley@crestviewhold.com"],
        start_time="2025-03-25T16:30:00", location="Zoom",
    )
    result = score_pair(c, e)
    assert result["confidence"] < THRESHOLD, (
        f"Different dates should prevent match. Got {result['confidence']}"
    )


def test_crm1008_cal_a16_same_person_different_dates():
    """Labeled non-match: Lisa Tran, March 15 vs March 26."""
    c = crm(
        crm_id="CRM-1008", client_name="Lisa Tran",
        client_company="Atlas Ventures", relationship_owner="James Wu",
        meeting_date="03-15/2025", meeting_time="12:00",
        meeting_type="In-Person", location="The Capital Grille - Georgetown",
    )
    e = cal(
        event_id="CAL-A16", organizer="james.wu@firma.com",
        attendees=["james.wu@firma.com", "lisa.tran@atlasvc.com",
                   "raj.patel[at]atlasvc.com"],
        start_time="2025-03-26T10:00:00", location="Conference Room A",
    )
    result = score_pair(c, e)
    assert result["confidence"] < THRESHOLD, (
        f"Different dates (March 15 vs 26) should prevent match. Got {result['confidence']}"
    )


# ── Edge cases ────────────────────────────────────────────────────────────────

def test_obfuscated_email_does_not_crash():
    """CAL-A16 has 'raj.patel[at]atlasvc.com' — scorer must not raise."""
    c = crm(crm_id="CRM-TEST", client_name="Raj Patel",
            client_company="Atlas Ventures", meeting_date="2025-03-26")
    e = cal(event_id="CAL-A16",
            attendees=["raj.patel[at]atlasvc.com"],
            start_time="2025-03-26T10:00:00")
    result = score_pair(c, e)
    assert 0.0 <= result["confidence"] <= 1.0


def test_null_time_gives_partial_credit():
    """CRM-1007 has null meeting_time — time score should be 0.4, not 0."""
    c = crm(crm_id="CRM-1007", meeting_date="2025-03-18", meeting_time=None)
    e = cal(event_id="CAL-A8", start_time="2025-03-18T15:00:00")
    result = score_pair(c, e)
    assert result["feature_scores"]["time"] == 0.4


def test_both_dates_missing_zero_date_score():
    c = crm(crm_id="CRM-X", meeting_date=None)
    e = cal(event_id="CAL-X", start_time=None)
    result = score_pair(c, e)
    assert result["feature_scores"]["date"] == 0.0


def test_score_is_bounded():
    """Confidence must always be in [0, 1]."""
    c = crm(crm_id="CRM-1001", client_name="David Park",
            relationship_owner="Sarah Chen", meeting_date="2025-03-10",
            meeting_time="14:00", location="Conference Room B")
    e = cal(event_id="CAL-A1", organizer="sarah.chen@firma.com",
            attendees=["david.park@meridiancap.com"],
            start_time="2025-03-10T14:00:00", location="Conference Room B")
    result = score_pair(c, e)
    assert 0.0 <= result["confidence"] <= 1.0
