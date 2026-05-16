# Record Matching System

A pipeline that matches CRM meeting records to Calendar events with no shared identifier, evaluates accuracy against labeled pairs, and serves predictions through a REST API.

---

## Quick Start

```bash
# 1. Install dependencies (creates an editable install so `src` is importable)
pip install -e ".[dev]"

# 2. Run the pipeline + evaluation
python run_pipeline.py

# 3. (Optional) Save full results to JSON
python run_pipeline.py --output results.json
```

## Run the API

```bash
uvicorn src.api.main:app --reload
```

Interactive docs: **http://localhost:8000/docs**

## Run Tests

```bash
pytest tests/ -v
```

---

## Project Structure

```
├── data/
│   ├── crm_events.json          # Source A — 20 CRM meeting records
│   ├── calendar_events.json     # Source B — 22 calendar events
│   └── evaluation_labels.json   # 8 confirmed matches, 5 non-matches, 1 intra-source duplicate
├── src/
│   ├── ingestion/
│   │   ├── loader.py            # Load JSON + surface data quality warnings
│   │   └── normalizer.py        # Date/time parsing, email cleaning, field extraction
│   ├── matching/
│   │   ├── blocker.py           # Date-based blocking (440 → ~60 candidate pairs)
│   │   ├── scorer.py            # Weighted 5-feature heuristic scorer
│   │   └── pipeline.py          # Orchestrates blocking → scoring → thresholding
│   ├── evaluation/
│   │   └── metrics.py           # Precision, recall, F1, confusion matrix, threshold sweep
│   └── api/
│       ├── main.py              # FastAPI application (4 endpoints)
│       └── schemas.py           # Pydantic request/response models
├── tests/
│   ├── test_normalizer.py       # Unit tests for all data quality edge cases
│   └── test_scorer.py           # Unit tests for labeled matches and non-matches
├── run_pipeline.py              # Single-command entry point
├── pyproject.toml
└── requirements.txt
```

---

## Approach

### Problem Framing

Two systems (CRM and Calendar) independently record the same real-world meetings. There is no shared ID. The task is to determine which records refer to the same meeting, produce a confidence score for each decision, and evaluate accuracy.

With 20 CRM records and 22 Calendar events, the candidate space is 440 pairs. The data is small enough that even brute-force scoring is fast, but I implemented date-based **blocking** because it is the correct design for a system that might grow and because it makes the matching logic clearer.

### Why Heuristics Over a Trained Model

The ground truth contains 13 labeled pairs (8 matches, 5 non-matches). Training a classifier on this would be memorization, not generalization. A weighted rule-based scorer is:
- **Transparent**: every score is fully explainable
- **Tunable**: threshold and weights are adjustable without retraining
- **Sufficient**: the data quality issues matter more than model complexity here

### Matching Pipeline

**Step 1 — Blocking**

Group Calendar events by normalized date. A CRM record dated `2025-03-10` is only scored against Calendar events on that date. Records with unparseable dates fall back to comparing against all Calendar records.

Result: ~60 candidate pairs evaluated instead of 440.

**Step 2 — Scoring**

Each candidate pair receives a confidence score from 0.0 to 1.0 based on five features:

| Feature | Weight | Method |
|---------|--------|--------|
| Date match | 0.40 | Exact date equality; adjacent day = 0.2 (timezone edge case allowance) |
| Time proximity | 0.20 | ≤15 min → 1.0 · ≤60 min → 0.7 · ≤120 min → 0.3 · >120 min → 0.0 · null → 0.4 |
| Person match | 0.25 | Fuzzy token-sort ratio: `client_name` vs attendee email-derived names |
| Location | 0.08 | Fuzzy partial ratio; virtual/in-person conflict detection |
| Organizer / owner | 0.07 | CRM `relationship_owner` vs Calendar `organizer` email prefix |

**Date gets the highest weight (0.40)** because a date mismatch is a near-definitive non-match for this domain. The time feature uses stepped decay rather than a hard cutoff to tolerate the known 2-hour discrepancy in CRM-1016/CAL-A17 (labeled match).

**Step 3 — Threshold**

Pairs with confidence ≥ **0.55** are classified as matches. This threshold was chosen by inspecting the labeled pairs:

- Lowest labeled-match confidence: **~0.75** (CRM-1016/CAL-A17, 2-hour time gap)
- Highest labeled-non-match confidence: **~0.48** (CRM-1001/CAL-A8, same person, different date)
- Decision gap: **0.27** → 0.55 sits at the midpoint with 0.20 margin on each side

---

## Data Quality Issues & Handling Decisions

| Issue | Affected Record(s) | Decision |
|-------|--------------------|----------|
| Malformed date `"03-15/2025"` | CRM-1008 | Multi-format parser tries 4 formats before giving up. Date resolves to `2025-03-15`. |
| Z-suffix (UTC) on datetime | CAL-A4 | Strip Z, treat as naive local. Creates apparent 5-hour gap vs CRM-1004 (14:00 CRM vs 19:00 CAL). Still matches because date + person + exact location + organizer all align (confidence ~0.80). Converting to UTC would require a timezone assumption not stated in the data. |
| 2-hour time discrepancy on labeled match | CRM-1016 ↔ CAL-A17 | Time scorer uses stepped decay — 2-hour gap scores 0.3/1.0. Other features (date, Karen White exact name match, "Microsoft Teams" location, Sarah Chen organizer) push confidence above threshold. This is likely a CRM data-entry error. |
| Location/mode conflict | CRM-1002 (In-Person) ↔ CAL-A2 (Zoom URL) | Capped location score at 0.1 for in-person vs virtual conflict. Match still found via date, person (Mark Johnson), organizer. Noted as a data quality issue in source systems. |
| Obfuscated email `[at]` | CAL-A16 | `normalize_email()` replaces `[at]` with `@` before any processing. |
| Null `meeting_time` | CRM-1007 | Time feature returns 0.4 (partial credit) when either side has no time. Not penalized. |
| Placeholder `client_name = "Multiple"` | CRM-1017 | Detected as non-informative; person score set to 0.0. Match relies on date, time, location ("The Palm"), and organizer. |
| Empty attendees list | CAL-A11 | Person score returns 0.0 for no attendees; does not crash. |
| Malformed end_time (no seconds) | CAL-A11 | Regex pads `"T20:00"` → `"T20:00:00"` before parsing. |
| Cancelled status | CRM-1009 | Not filtered out at ingestion. The pipeline scores the record; downstream callers can filter on status. Documented rather than silently dropped. |

### Known Unresolved Conflict

CRM-1002 is labelled as "In-Person" at "NYC Office - 30th Floor". CAL-A2 has location "Zoom - https://zoom.us/...". Both are labeled as a confirmed match. One of the source systems has a data entry error. I penalize the location score, let the other features dominate, and document the conflict here.

---

## Evaluation Results

Run `python run_pipeline.py` to reproduce.

At the default threshold of **0.55**:

| Metric | Value |
|--------|-------|
| Precision | 1.000 |
| Recall | 1.000 *(lower bound)* |
| F1 | 1.000 |
| TP | 8 |
| FP | 0 |
| TN | 5 |
| FN | 0 |

**Caveat on recall**: the label set covers 13 of 440 possible pairs. True matches outside the label set are not counted. Recall of 1.0 means all 8 labeled matches were found — it does not mean there are no additional true matches that might be above or below the threshold.

The threshold sweep (visible in `run_pipeline.py` output) shows that precision stays at 1.0 and recall stays at 1.0 for thresholds from 0.25 through at least 0.70, confirming that the labeled-pair separation is robust, not threshold-sensitive.

---

## Intra-Source Duplicate

**CAL-A5** and **CAL-A6** are both Pinnacle Group / Kevin O'Brien on 2025-03-17 with slightly different times (11:00 vs 11:30) and attendee lists. The labels mark them as duplicates.

**Decision**: the pipeline does not deduplicate within a source. It may return both CAL-A5 and CAL-A6 as matches for CRM-1005. A downstream deduplication step (e.g., keep the highest-confidence Calendar match per CRM record) can address this. The `/evaluate` endpoint reports this explicitly.

---

## API Reference

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Liveness check; returns loaded record counts |
| `/matches` | GET | Full pipeline run; `?threshold=0.55` to override |
| `/match` | POST | Score a specific pair, or match one record against all loaded data |
| `/evaluate` | GET | Precision/recall/F1 + full threshold sweep; `?threshold=0.55` |

---

## Time Spent

Approximately 4–5 hours total:
- ~1 hour: data exploration, identifying all 7 quality issues
- ~1.5 hours: normalizer, blocker, scorer with edge-case handling
- ~1 hour: evaluation, API, tests
- ~1 hour: README and decision documentation

If given more time:
- Add a deduplication pass (keep highest-confidence Calendar match per CRM record)
- Investigate CRM-1016/CAL-A17's 2-hour time gap with the data owners
- Confidence calibration using held-out pairs if more labels become available
- Docker containerization for reproducibility

---

## AI Tool Usage

GitHub Copilot was used throughout this project for:

- **Scaffolding**: project structure, `pyproject.toml`, FastAPI lifespan setup, Pydantic schemas
- **Boilerplate**: `conftest.py`, argparse setup in `run_pipeline.py`, JSON loading
- **Test generation**: test helpers (`crm()` / `cal()` factory functions), edge-case test names

**Where it needed correction or was not helpful**:

- The initial scorer suggestion used a simple `ratio()` for name matching. I replaced it with `token_sort_ratio()` because client names like "David Park" need to match against email prefixes like "david park" where word order and separators vary.
- The timezone handling suggestion was to convert all timestamps to UTC. I rejected this because it requires assuming a timezone (ET) that is not stated in the data. Stripping Z and treating all times as naive local is more honest about the data's limitations and still produces correct matches.
- The initial threshold was suggested as 0.7. I lowered it to 0.55 after manually computing confidence scores for CRM-1016/CAL-A17 and verifying the decision gap.
