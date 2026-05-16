"""
Tests for src/ingestion/normalizer.py

Covers all known data quality issues:
  - CRM-1008 malformed date ("03-15/2025")
  - CAL-A4 Z-suffix on datetime
  - CAL-A11 missing seconds on end_time
  - CAL-A16 obfuscated email ("raj.patel[at]atlasvc.com")
  - CRM-1007 null meeting_time
  - CRM-1017 placeholder client_name ("Multiple")
"""

from datetime import date, datetime, time

import pytest

from src.ingestion.normalizer import (
    domain_from_email,
    is_informative_name,
    name_from_email,
    normalize_cal_record,
    normalize_crm_record,
    normalize_date,
    normalize_datetime,
    normalize_email,
    normalize_time,
)


# ── normalize_date ────────────────────────────────────────────────────────────

def test_standard_iso_date():
    assert normalize_date("2025-03-10") == date(2025, 3, 10)


def test_crm1008_malformed_date():
    """CRM-1008 uses the non-standard '03-15/2025' format."""
    assert normalize_date("03-15/2025") == date(2025, 3, 15)


def test_none_date_returns_none():
    assert normalize_date(None) is None


def test_empty_string_date_returns_none():
    assert normalize_date("") is None


def test_garbage_date_returns_none():
    assert normalize_date("not-a-date") is None


# ── normalize_time ────────────────────────────────────────────────────────────

def test_hhmm_time():
    assert normalize_time("14:00") == time(14, 0)


def test_hhmmss_time():
    assert normalize_time("09:30:00") == time(9, 30, 0)


def test_null_time_returns_none():
    assert normalize_time(None) is None


# ── normalize_datetime ────────────────────────────────────────────────────────

def test_datetime_no_suffix():
    assert normalize_datetime("2025-03-10T14:00:00") == datetime(2025, 3, 10, 14, 0, 0)


def test_datetime_z_suffix_stripped():
    """CAL-A4: Z suffix must be stripped and treated as naive local."""
    result = normalize_datetime("2025-03-13T19:00:00Z")
    assert result == datetime(2025, 3, 13, 19, 0, 0)


def test_datetime_missing_seconds():
    """CAL-A11 end_time has no seconds component."""
    assert normalize_datetime("2025-03-14T20:00") == datetime(2025, 3, 14, 20, 0, 0)


def test_datetime_none_returns_none():
    assert normalize_datetime(None) is None


# ── normalize_email ───────────────────────────────────────────────────────────

def test_obfuscated_email_cal_a16():
    """CAL-A16: [at] must be replaced with @."""
    assert normalize_email("raj.patel[at]atlasvc.com") == "raj.patel@atlasvc.com"


def test_normal_email_lowercased():
    assert normalize_email("Sarah.Chen@Firma.com") == "sarah.chen@firma.com"


def test_none_email_returns_none():
    assert normalize_email(None) is None


# ── name_from_email ───────────────────────────────────────────────────────────

def test_name_from_standard_email():
    assert name_from_email("david.park@meridiancap.com") == "david park"


def test_name_from_internal_email():
    assert name_from_email("sarah.chen@firma.com") == "sarah chen"


def test_name_from_obfuscated_email():
    """Should work after [at] is normalized inside name_from_email."""
    assert name_from_email("raj.patel[at]atlasvc.com") == "raj patel"


# ── domain_from_email ─────────────────────────────────────────────────────────

def test_domain_extraction():
    assert domain_from_email("david.park@meridiancap.com") == "meridiancap"


def test_domain_from_none():
    assert domain_from_email(None) == ""


# ── is_informative_name ───────────────────────────────────────────────────────

def test_multiple_is_not_informative():
    """CRM-1017 client_name='Multiple' should not trigger person matching."""
    assert is_informative_name("Multiple") is False


def test_none_is_not_informative():
    assert is_informative_name(None) is False


def test_real_name_is_informative():
    assert is_informative_name("David Park") is True


# ── normalize_crm_record ──────────────────────────────────────────────────────

def test_crm_record_normalization():
    raw = {
        "crm_id": "CRM-1008",
        "meeting_date": "03-15/2025",
        "meeting_time": "12:00",
        "client_name": "Lisa Tran",
    }
    out = normalize_crm_record(raw)
    assert out["_date"] == date(2025, 3, 15)
    assert out["_time"] == time(12, 0)
    # Raw fields preserved
    assert out["meeting_date"] == "03-15/2025"


def test_crm_record_null_time():
    """CRM-1007 has null meeting_time — should not crash."""
    raw = {"crm_id": "CRM-1007", "meeting_date": "2025-03-18", "meeting_time": None}
    out = normalize_crm_record(raw)
    assert out["_time"] is None


# ── normalize_cal_record ──────────────────────────────────────────────────────

def test_cal_record_normalization():
    raw = {
        "event_id": "CAL-A1",
        "start_time": "2025-03-10T14:00:00",
        "attendees": ["Sarah.Chen@Firma.com", "david.park@meridiancap.com"],
    }
    out = normalize_cal_record(raw)
    assert out["_date"] == date(2025, 3, 10)
    assert out["_time"] == time(14, 0)
    assert "sarah.chen@firma.com" in out["attendees"]
    assert "david.park@meridiancap.com" in out["attendees"]


def test_cal_record_empty_attendees():
    """CAL-A11 has an empty attendees list — should not crash."""
    raw = {"event_id": "CAL-A11", "start_time": "2025-03-14T18:00:00", "attendees": []}
    out = normalize_cal_record(raw)
    assert out["attendees"] == []
