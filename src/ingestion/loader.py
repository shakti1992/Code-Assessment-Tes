"""
Loader: reads JSON data files and applies normalization immediately.

Warnings are printed for records where date/time parsing fails so that
data quality issues are visible at runtime without crashing the pipeline.
"""

import json
from typing import Any, List

from src.ingestion.normalizer import normalize_crm_record, normalize_cal_record


def _load_json(path: str) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_crm_records(path: str) -> List[dict]:
    """Load and normalize CRM records. Warns on unparseable dates."""
    raw = _load_json(path)
    records = [normalize_crm_record(r) for r in raw]
    for r in records:
        if r.get("meeting_date") and r["_date"] is None:
            print(
                f"[WARN] Unparseable date in {r.get('crm_id')}: "
                f"{r.get('meeting_date')!r} — record included with _date=None"
            )
    return records


def load_calendar_records(path: str) -> List[dict]:
    """Load and normalize Calendar records. Warns on unparseable datetimes."""
    raw = _load_json(path)
    records = [normalize_cal_record(r) for r in raw]
    for r in records:
        if r.get("start_time") and r["_datetime"] is None:
            print(
                f"[WARN] Unparseable datetime in {r.get('event_id')}: "
                f"{r.get('start_time')!r} — record included with _date=None"
            )
    return records


def load_labels(path: str) -> dict:
    """Load evaluation labels as-is."""
    return _load_json(path)
