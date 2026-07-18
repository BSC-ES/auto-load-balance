from __future__ import annotations

import argparse
import csv
from pathlib import Path

import yaml

from ..config.config_manager import ConfigManager


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Select the best measured AutoLB configuration.")
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--dataset", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = ConfigManager.load_config(args.config)
    with args.dataset.open(newline="", encoding="utf8") as stream:
        coupled = [row for row in csv.DictReader(stream) if row["component_name"].lower() == "coupled"]
    if not coupled:
        raise ValueError("no measured coupled rows are available")
    sypd = [float(row["sypd"]) for row in coupled]
    chsy = [float(row["chsy"]) for row in coupled]
    low_sypd, high_sypd = min(sypd), max(sypd)
    low_chsy, high_chsy = min(chsy), max(chsy)
    for row in coupled:
        sypd_score = 1 if high_sypd == low_sypd else (float(row["sypd"]) - low_sypd) / (high_sypd - low_sypd)
        chsy_score = 1 if high_chsy == low_chsy else 1 - (float(row["chsy"]) - low_chsy) / (high_chsy - low_chsy)
        row["objective"] = config.balancing.tts * sypd_score + config.ets * chsy_score
    best = max(coupled, key=lambda row: row["objective"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(yaml.safe_dump({"best_measured": best, "candidates": coupled}, sort_keys=False), encoding="utf8")
    print(f"Best measured configuration: {best['phase']} iteration={best['iteration']} member={best['member']}")


if __name__ == "__main__":
    main()
