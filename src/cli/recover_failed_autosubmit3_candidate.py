"""Replace one failed Autosubmit 3 balancing layout deterministically."""
from __future__ import annotations

import argparse
from pathlib import Path

import yaml

from ..config.cases import CASE_NAMES, resolve_case
from ..metrics.validation import read_measurements
from ..balancers.pipeline import analyze_measurements, candidate_record
from ..allocation import raw_allocation, write_raw_allocation
from ..balancers.function_fit import amdahl, exponential, ranked_candidates
from .run_load_balancer_autosubmit import update_balancing_processors


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rootdir", required=True, type=Path)
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--case", required=True, choices=CASE_NAMES)
    parser.add_argument("--config", type=Path, default=None)
    parser.add_argument("--iteration", required=True, type=int)
    parser.add_argument("--member", required=True, type=int)
    return parser.parse_args()


def key(candidate: dict) -> tuple[int, int, int]:
    ranks = candidate.get("ranks", candidate)
    return int(candidate["nodes"]), int(ranks["oifs"]), int(ranks["nemo"])


def record(candidate: dict, score: float, models: dict, iteration: int, member: int, path: Path, config, case) -> dict:
    ranks = {name: int(candidate[name]) for name in ("oifs", "nemo")}
    packing = raw_allocation(config, int(candidate["nodes"]), ranks)
    write_raw_allocation(path, packing)
    if not models:
        return {**candidate_record(config, models, candidate, member, path),
                "replaces": {"iteration": iteration, "member": member}}
    predictions = {name: {"sypd": float(amdahl(ranks[name], *models[name][0])), "chsy": float(exponential(ranks[name], *models[name][1])), "cpl_cost": None} for name in ranks}
    predictions["coupled"] = {"sypd": min(item["sypd"] for item in predictions.values()), "chsy": sum(item["chsy"] for item in predictions.values()), "cpl_cost": None}
    return {"member": member, "strategy": "recovery_global_search", "predicted_score": float(score),
            "replaces": {"iteration": iteration, "member": member}, "refinement_source": None, "nodes": int(candidate["nodes"]),
            "ranks": ranks, "packing": str(path), "predictions": predictions,
            "predicted_coupled_sypd": predictions["coupled"]["sypd"],
            "predicted_coupled_chsy": predictions["coupled"]["chsy"], "predicted_cpl_cost": None}


def main() -> None:
    args = parse_args()
    root = args.rootdir.resolve()
    workflow = args.workspace.resolve() if args.workspace else root / "auto_lb_workflow"
    output_dir = args.output_dir.resolve() if args.output_dir else workflow / "out"
    spec, config, _ = resolve_case(workflow, args.case, args.config)
    if not spec.raw_mpi:
        raise ValueError("recovery is only available for ece3-as3")
    candidates_path = output_dir / f"candidates_{args.iteration}.yml"
    document = yaml.safe_load(candidates_path.read_text(encoding="utf8"))
    candidates = document["candidates"]
    if not 1 <= args.member <= len(candidates):
        raise ValueError("member is outside the candidate list")
    failed = candidates[args.member - 1]
    registry_path = output_dir / "infeasible_layouts.yml"
    registry = yaml.safe_load(registry_path.read_text(encoding="utf8")) if registry_path.exists() else {"layouts": []}
    registry.setdefault("layouts", []).append({"iteration": args.iteration, "member": args.member,
                                                  "nodes": key(failed)[0], "oifs": key(failed)[1], "nemo": key(failed)[2],
                                                  "reason": "model_initialization_failure"})
    infeasible = {(int(item["nodes"]), int(item["oifs"]), int(item["nemo"])) for item in registry["layouts"]}
    rows = read_measurements(output_dir / "measurements.csv", config.components.balanced)
    analysis = analyze_measurements(config, rows, spec.name, propose=False)
    models, excluded = analysis.models, analysis.excluded
    used = {key(candidate) for index, candidate in enumerate(candidates) if index != args.member - 1}
    replacement = None
    if config.balancing.method == "min_max":
        from ..balancers.min_max import select_candidates
        alternatives = [(None, candidate) for candidate in select_candidates(config, rows, args.case, infeasible | used)]
    else:
        alternatives = ranked_candidates(config, models, rows, excluded, args.case)
    for score, candidate in alternatives:
        candidate_key = (candidate["nodes"], candidate["oifs"], candidate["nemo"])
        if candidate_key not in infeasible and candidate_key not in used:
            replacement = {**candidate, "config": config}
            replacement_score = score
            break
    if replacement is None:
        raise ValueError("no feasible replacement candidate remains")
    packing_path = output_dir / "as3" / "packings" / f"balancing_{args.iteration}_{args.member}.yml"
    candidates[args.member - 1] = record(replacement, replacement_score, models, args.iteration, args.member, packing_path, config, args.case)
    candidates_path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf8")
    registry_path.write_text(yaml.safe_dump(registry, sort_keys=False), encoding="utf8")
    raw = [{"nodes": candidate["nodes"], "oifs": candidate["ranks"]["oifs"], "nemo": candidate["ranks"]["nemo"]} for candidate in candidates]
    update_balancing_processors(root, args.iteration, raw, config, args.case, output_dir)
    print(f"Replaced {key(failed)} with {key(candidates[args.member - 1])}")


if __name__ == "__main__":
    main()
