"""
Metrics: evaluates pipeline predictions against evaluation_labels.json.

Important caveat — partial labels:
  The ground truth covers only 13 of 440 possible pairs (8 matches, 5 non-matches).
  Recall is therefore a *lower bound* on true recall: true matches that are not
  in the label set cannot be counted as TP or FN. This limitation is reported
  explicitly in all evaluation output.

Threshold sweep:
  evaluate_at_thresholds() sweeps the operating threshold from 0.25 to 0.95
  in 0.05 steps. This lets the caller see the precision/recall trade-off and
  verify that the default threshold of 0.55 is not arbitrary.
"""

from typing import Dict, List, Optional, Tuple


def evaluate(
    all_scored: List[dict],
    labels: dict,
    threshold: float = 0.55,
) -> dict:
    """
    Compare pipeline predictions against labeled pairs.

    Args:
        all_scored : full output from run_pipeline_all()["all_scored"]
        labels     : parsed evaluation_labels.json
        threshold  : confidence cutoff for match/non-match decision

    Returns:
        dict with precision, recall, F1, confusion matrix, and per-pair detail.
    """
    cross_source = labels.get("cross_source_pairs", [])

    # Ground truth lookup: (crm_id, cal_id) → bool
    ground_truth: Dict[Tuple[str, str], bool] = {
        (p["crm_id"], p["calendar_id"]): p["match"]
        for p in cross_source
    }

    # Prediction lookup: (crm_id, cal_id) → confidence
    pred_lookup: Dict[Tuple[str, str], float] = {
        (p["crm_id"], p["calendar_id"]): p["confidence"]
        for p in all_scored
    }

    tp = fp = tn = fn = 0
    detail: List[dict] = []

    for (crm_id, cal_id), true_label in ground_truth.items():
        # Look up the pipeline's confidence for this pair
        # Pairs not evaluated by the pipeline (blocked out) default to 0.0
        confidence = pred_lookup.get((crm_id, cal_id), 0.0)

        # Binary decision: predict match if confidence meets the threshold
        predicted = confidence >= threshold

        # Classify into one of the four confusion-matrix cells:
        #   TP: pipeline said match,     ground truth says match     → correct
        #   FN: pipeline said no match,  ground truth says match     → missed a match
        #   FP: pipeline said match,     ground truth says no match  → false alarm
        #   TN: pipeline said no match,  ground truth says no match  → correct rejection
        if true_label and predicted:
            outcome, tp = "TP", tp + 1
        elif true_label and not predicted:
            outcome, fn = "FN", fn + 1
        elif not true_label and predicted:
            outcome, fp = "FP", fp + 1
        else:
            outcome, tn = "TN", tn + 1

        detail.append({
            "crm_id": crm_id,
            "calendar_id": cal_id,
            "true_label": true_label,
            "confidence": round(confidence, 4),
            "predicted_match": predicted,
            "outcome": outcome,
        })

    # Precision = of all predicted matches, how many were real?
    # Guard against division by zero (no predictions made)
    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0

    # Recall = of all true matches in the label set, how many did we find?
    # NOTE: this is a LOWER BOUND because the label set is partial
    recall    = tp / (tp + fn) if (tp + fn) > 0 else 0.0

    # F1 = harmonic mean of precision and recall
    f1        = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0

    return {
        "threshold": threshold,
        "precision": round(precision, 4),
        "recall":    round(recall, 4),
        "f1":        round(f1, 4),
        "confusion_matrix": {"TP": tp, "FP": fp, "TN": tn, "FN": fn},
        "note": (
            "Recall is a lower bound. The label set covers 13 of 440 possible pairs. "
            "True matches outside the label set are not counted as TP or FN."
        ),
        "detail": sorted(detail, key=lambda x: x["crm_id"]),
    }


def evaluate_at_thresholds(
    all_scored: List[dict],
    labels: dict,
    thresholds: Optional[List[float]] = None,
) -> List[dict]:
    """
    Sweep threshold values to expose the precision/recall trade-off.
    Default sweep: 0.25 → 0.95 in 0.05 steps.
    """
    if thresholds is None:
        thresholds = [round(0.25 + i * 0.05, 2) for i in range(15)]  # 0.25 … 0.95
    return [
        {k: v for k, v in evaluate(all_scored, labels, t).items() if k != "detail"}
        for t in thresholds
    ]
