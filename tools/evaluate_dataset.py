"""Reviewer-labelled drawing benchmark: tag P/R/F1, OCR CER and optional stage slices."""
from __future__ import annotations
import argparse, json
from collections import defaultdict
from pathlib import Path
from typing import Any


def normalize_tag(value: str) -> str:
    return "".join(str(value).upper().split())


def tag_score(expected: list[str], predicted: list[str]) -> dict[str, Any]:
    truth = {normalize_tag(x) for x in expected if normalize_tag(x)}
    pred = {normalize_tag(x) for x in predicted if normalize_tag(x)}
    tp, fp, fn = len(truth & pred), len(pred - truth), len(truth - pred)
    precision = tp / (tp + fp) if tp + fp else (1.0 if not truth else 0.0)
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall,
            "f1": f1, "missed_tags": sorted(truth - pred), "extra_tags": sorted(pred - truth)}


def character_error_rate(reference: str, hypothesis: str) -> dict[str, Any]:
    """Levenshtein character error rate (insertions + deletions + substitutions)."""
    ref, hyp = str(reference), str(hypothesis)
    previous = list(range(len(hyp) + 1))
    for i, rc in enumerate(ref, 1):
        current = [i]
        for j, hc in enumerate(hyp, 1):
            current.append(min(current[-1] + 1, previous[j] + 1,
                               previous[j - 1] + (rc != hc)))
        previous = current
    edits = previous[-1]
    return {"reference_characters": len(ref), "hypothesis_characters": len(hyp),
            "edit_distance": edits,
            "cer": edits / len(ref) if ref else (0.0 if not hyp else 1.0)}


def _aggregate(counts: dict[str, int]) -> dict[str, float]:
    tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
    precision = tp / (tp + fp) if tp + fp else (1.0 if not fn else 0.0)
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def evaluate_records(records: list[dict[str, Any]]) -> dict[str, Any]:
    totals = {"tp": 0, "fp": 0, "fn": 0}
    per_drawing = []
    per_stage: dict[str, dict[str, int]] = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    total_edits = total_ref_chars = 0
    for row in records:
        result = tag_score(row["ground_truth_tags"], row["predicted_tags"])
        per_drawing.append({"drawing_id": row["drawing_id"], **result})
        for key in totals:
            totals[key] += result[key]
        # Optional stage-attributed records: {"stage":"step5a","expected":[...],"predicted":[...]}
        for stage in row.get("stages", []):
            stage_result = tag_score(stage.get("expected", []), stage.get("predicted", []))
            for key in totals:
                per_stage[str(stage["stage"])][key] += stage_result[key]
        # OCR annotations compare a labelled notes/title-block text field.
        if "ground_truth_text" in row:
            cer = character_error_rate(row["ground_truth_text"], row.get("predicted_text", ""))
            total_edits += cer["edit_distance"]
            total_ref_chars += cer["reference_characters"]
            per_drawing[-1]["ocr"] = cer
    return {
        "drawing_count": len(per_drawing), "aggregate": {**totals, **_aggregate(totals)},
        "per_drawing": per_drawing,
        "per_stage": {name: {**counts, **_aggregate(counts)} for name, counts in sorted(per_stage.items())},
        "ocr": {"reference_characters": total_ref_chars, "edit_distance": total_edits,
                "cer": total_edits / total_ref_chars if total_ref_chars else None},
        "limitations": [
            "Tag score is exact, case-insensitive, whitespace-normalized set matching.",
            "Stage metrics are produced only where annotations include stage-level expected/predicted tags.",
            "OCR CER is computed only where ground_truth_text is supplied.",
            "This evaluator does not score bounding-box IoU, hierarchy edges, revision-cloud geometry or scope classification.",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--annotations", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    records = []
    for line_number, line in enumerate(args.annotations.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        for key in ("drawing_id", "ground_truth_tags", "predicted_tags"):
            if key not in row:
                raise ValueError(f"Line {line_number}: missing required field {key}")
        records.append(row)
    report = {"schema_version": "2", "annotation_file": args.annotations.name,
              **evaluate_records(records)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
