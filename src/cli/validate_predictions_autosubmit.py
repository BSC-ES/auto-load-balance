from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from ..metrics.prediction_validation import validate_predictions


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Validate AutoLB candidate predictions against Lucia measurements.")
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    with args.candidates.open(encoding="utf8") as stream:
        candidate_data = yaml.safe_load(stream) or {}
    candidates = candidate_data.get("candidates", [])
    if not candidates:
        raise ValueError(f"no candidates in {args.candidates}")
    if "predictions" not in candidates[0]:
        raise ValueError(f"{args.candidates} does not contain per-component predictions")
    for candidate in candidates:
        candidate["iteration"] = candidate_data["iteration"]
    with args.dataset.open(newline="", encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    result = validate_predictions(candidates, rows)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump(result, sort_keys=False), encoding="utf8")
    state = "complete" if result["summary"]["complete"] else "partial"
    print(f"Wrote {state} prediction validation to {args.output}")


if __name__ == "__main__":
    main()
