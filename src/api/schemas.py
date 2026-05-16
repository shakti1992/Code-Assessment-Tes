"""Pydantic request/response schemas for the matching API."""

from typing import Dict, List, Optional

from pydantic import BaseModel


class CRMRecord(BaseModel):
    crm_id: Optional[str] = None
    subject: Optional[str] = None
    client_name: Optional[str] = None
    client_company: Optional[str] = None
    relationship_owner: Optional[str] = None
    meeting_date: Optional[str] = None
    meeting_time: Optional[str] = None
    meeting_type: Optional[str] = None
    location: Optional[str] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class CalendarRecord(BaseModel):
    event_id: Optional[str] = None
    title: Optional[str] = None
    organizer: Optional[str] = None
    attendees: Optional[List[str]] = None
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    location: Optional[str] = None
    description: Optional[str] = None
    is_recurring: Optional[bool] = None
    status: Optional[str] = None


class MatchRequest(BaseModel):
    crm_record: Optional[CRMRecord] = None
    calendar_record: Optional[CalendarRecord] = None
    threshold: Optional[float] = 0.55


class ScoredPair(BaseModel):
    crm_id: Optional[str]
    calendar_id: Optional[str]
    confidence: float
    is_match: bool
    feature_scores: Dict[str, float]
