#!/usr/bin/env python3
"""
Entry point: run the full matching pipeline and print evaluation results.

Usage:
    python run_pipeline.py
    python run_pipeline.py --threshold 0.6
    python run_pipeline.py --output results.json
"""

import argparse
import json
import os
import sys
from pathlib import Path

from src.ingestion.loader import load_crm_records, load_calendar_records, load_labels
from src.matching.pipeline import run_pipeline_all
from src.evaluation.metrics import evaluate, evaluate_at_thresholds

DATA_DIR = Path(__file__).resolve().parent / "data"


def main() -> dict:
    parser = argparse.ArgumentParser(description="Record Matching Pipeline")
    parser.add_argument(
        "--threshold", type=float, default=0.55,
        help="Confidence threshold for match/non-match decision (default: 0.55)",
    )
    parser.add_argument(
        "--output", type=str, default=None,
        help="Path to save full results as JSON (optional)",
    )
    args = parser.parse_args()

    print("=" * 60)
    print("  Record Matching System")
    print("=" * 60)

    # ── 1. Load & normalize ───────────────────────────────────────
    print("\n[1/3] Loading data...")
    crm_records = load_crm_records(str(DATA_DIR / "crm_events.json"))
    cal_records  = load_calendar_records(str(DATA_DIR / "calendar_events.json"))
    labels       = load_labels(str(DATA_DIR / "evaluation_labels.json"))

    print(f"  CRM records      : {len(crm_records)}")
    print(f"  Calendar records : {len(cal_records)}")
    print(f"  Labeled pairs    : {len(labels.get('cross_source_pairs', []))}")

    # ── 2. Run matching pipeline ──────────────────────────────────
    print(f"\n[2/3] Running matching pipeline (threshold={args.threshold})...")
    pipeline_result = run_pipeline_all(crm_records, cal_records, threshold=args.threshold)

    print(f"  Candidate pairs evaluated : {pipeline_result['total_candidates_evaluated']}")
    print(f"  Matches found             : {len(pipeline_result['matches'])}")
    print("\n  Top matches:")
    for m in pipeline_result["matches"][:12]:
        print(
            f"    {m['crm_id']:<12} ↔  {m['calendar_id']:<10} "
            f"confidence={m['confidence']:.3f}  "
            f"(date={m['feature_scores']['date']:.2f} "
            f"time={m['feature_scores']['time']:.2f} "
            f"person={m['feature_scores']['person']:.2f})"
        )

    # ── 3. Evaluate ───────────────────────────────────────────────
    print(f"\n[3/3] Evaluating against ground truth labels...")
    eval_result = evaluate(pipeline_result["all_scored"], labels, threshold=args.threshold)
    cm = eval_result["confusion_matrix"]

    print(f"  Precision : {eval_result['precision']:.3f}")
    print(f"  Recall    : {eval_result['recall']:.3f}  ← lower bound (partial labels)")
    print(f"  F1        : {eval_result['f1']:.3f}")
    print(f"  Confusion : TP={cm['TP']}  FP={cm['FP']}  TN={cm['TN']}  FN={cm['FN']}")

    print("\n  Per-pair breakdown:")
    for d in eval_result["detail"]:
        icon = "✓" if d["outcome"] in ("TP", "TN") else "✗"
        print(
            f"    {icon} {d['crm_id']:<12} ↔  {d['calendar_id']:<10} "
            f"conf={d['confidence']:.3f}  true={str(d['true_label']):<5}  "
            f"pred={str(d['predicted_match']):<5}  [{d['outcome']}]"
        )

    # ── Threshold sweep ───────────────────────────────────────────
    sweep = evaluate_at_thresholds(pipeline_result["all_scored"], labels)
    print(f"\n  Threshold sweep (precision / recall / F1):")
    print(f"  {'Threshold':>10}  {'Precision':>10}  {'Recall':>8}  {'F1':>8}")
    for s in sweep:
        marker = " ◄" if abs(s["threshold"] - args.threshold) < 0.001 else ""
        print(
            f"  {s['threshold']:>10.2f}  {s['precision']:>10.3f}  "
            f"{s['recall']:>8.3f}  {s['f1']:>8.3f}{marker}"
        )

    # ── Intra-source duplicate note ───────────────────────────────
    dupes = labels.get("intra_source_duplicates", [])
    if dupes:
        print("\n  Intra-source duplicates (labeled):")
        for d in dupes:
            print(
                f"    {d['source']}: {d['record_a']} ↔ {d['record_b']} "
                f"(duplicate={d['duplicate']})"
            )
        print(
            "    NOTE: The pipeline may return both as matches for the same CRM record.\n"
            "    Deduplication (keep highest-confidence per CRM) is a downstream step."
        )

    # ── Save results ──────────────────────────────────────────────
    output_payload = {
        "pipeline": pipeline_result,
        "evaluation": eval_result,
        "threshold_sweep": sweep,
    }

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(output_payload, f, indent=2, default=str)
        print(f"\nResults saved to: {args.output}")

    print("\n" + "=" * 60)
    return output_payload


if __name__ == "__main__":
    main()
