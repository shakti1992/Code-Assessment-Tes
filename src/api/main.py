"""
REST API for the Record Matching System.

Endpoints:
  GET  /health     — liveness check; reports loaded record counts
  GET  /matches    — run full pipeline on loaded data; ?threshold=0.55
  POST /match      — score a single pair, or match one record against all loaded data
  GET  /evaluate   — precision/recall/F1 against ground truth + threshold sweep

Data is loaded once at startup via the lifespan context manager and held in
module-level state. The data directory is resolved relative to this file so
the API works when launched from any working directory.

Usage:
  uvicorn src.api.main:app --reload
"""

import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List

from fastapi import FastAPI, HTTPException

from src.ingestion.loader import load_crm_records, load_calendar_records, load_labels
from src.ingestion.normalizer import normalize_crm_record, normalize_cal_record
from src.matching.pipeline import run_pipeline_all
from src.matching.scorer import score_pair
from src.evaluation.metrics import evaluate, evaluate_at_thresholds
from src.api.schemas import MatchRequest

# Resolve paths from this file's location → project root → data/
_BASE_DIR = Path(__file__).resolve().parent.parent.parent
_DATA_DIR = _BASE_DIR / "data"

_CRM_PATH    = str(_DATA_DIR / "crm_events.json")
_CAL_PATH    = str(_DATA_DIR / "calendar_events.json")
_LABELS_PATH = str(_DATA_DIR / "evaluation_labels.json")

# Mutable application state (populated at startup)
_state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    _state["crm"]    = load_crm_records(_CRM_PATH)
    _state["cal"]    = load_calendar_records(_CAL_PATH)
    _state["labels"] = load_labels(_LABELS_PATH)
    print(
        f"[startup] Loaded {len(_state['crm'])} CRM records, "
        f"{len(_state['cal'])} calendar records."
    )
    yield
    _state.clear()


app = FastAPI(
    title="Record Matching API",
    description=(
        "Matches CRM meeting records to Calendar events using a weighted "
        "heuristic scorer. See /docs for interactive API documentation."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


def _require_data():
    if not _state.get("crm"):
        raise HTTPException(status_code=503, detail="Data not loaded yet.")


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.get("/health", summary="Liveness check")
def health():
    """Returns 200 with record counts when the service is up and data is loaded."""
    return {
        "status": "ok",
        "crm_records": len(_state.get("crm", [])),
        "calendar_records": len(_state.get("cal", [])),
    }


@app.get("/matches", summary="Run full pipeline")
def get_all_matches(threshold: float = 0.55):
    """
    Run the blocking + scoring pipeline over all loaded records and return
    pairs above the confidence threshold, sorted by confidence descending.
    """
    _require_data()
    return run_pipeline_all(_state["crm"], _state["cal"], threshold=threshold)


@app.post("/match", summary="Score a specific pair or find matches for one record")
def match(request: MatchRequest):
    """
    Three modes:
    - Both records provided → score that specific pair.
    - Only CRM record provided → match against all loaded Calendar records.
    - Only Calendar record provided → match against all loaded CRM records.
    """
    _require_data()
    threshold = request.threshold if request.threshold is not None else 0.55

    if request.crm_record and request.calendar_record:
        crm = normalize_crm_record(request.crm_record.model_dump())
        cal = normalize_cal_record(request.calendar_record.model_dump())
        result = score_pair(crm, cal)
        result["is_match"] = result["confidence"] >= threshold
        return result

    if request.crm_record:
        crm = normalize_crm_record(request.crm_record.model_dump())
        scored = sorted(
            [score_pair(crm, cal) for cal in _state["cal"]],
            key=lambda x: x["confidence"],
            reverse=True,
        )
        for s in scored:
            s["is_match"] = s["confidence"] >= threshold
        return {"matches": [s for s in scored if s["is_match"]], "all_scored": scored}

    if request.calendar_record:
        cal = normalize_cal_record(request.calendar_record.model_dump())
        scored = sorted(
            [score_pair(crm, cal) for crm in _state["crm"]],
            key=lambda x: x["confidence"],
            reverse=True,
        )
        for s in scored:
            s["is_match"] = s["confidence"] >= threshold
        return {"matches": [s for s in scored if s["is_match"]], "all_scored": scored}

    raise HTTPException(
        status_code=400,
        detail="Provide at least one of: crm_record, calendar_record.",
    )


@app.get("/evaluate", summary="Evaluate pipeline against ground truth labels")
def evaluate_endpoint(threshold: float = 0.55):
    """
    Runs the full pipeline, then computes precision/recall/F1 against the
    labeled pairs in evaluation_labels.json. Also returns a threshold sweep
    (0.25–0.95) to show the precision/recall trade-off.

    Note: recall is a lower bound because the label set is partial.
    """
    _require_data()
    pipeline_result = run_pipeline_all(_state["crm"], _state["cal"], threshold=threshold)
    return {
        "evaluation": evaluate(pipeline_result["all_scored"], _state["labels"], threshold),
        "threshold_sweep": evaluate_at_thresholds(pipeline_result["all_scored"], _state["labels"]),
    }
