"""Reproduce the standalone CLI study with synthetic data and an independent oracle."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import subprocess
import sys
from pathlib import Path

import yaml

FIELDS = ["phase", "iteration", "member", "chunk", "component_name", "nproc", "sypd", "chsy", "cpl_cost"]


def base_config(tts=0.5, threads=2, cores=16):
    return {
        "components": {"balanced": ["oifs", "nemo"], "unbalanced": ["rnfm", "xios"]},
        "component_nthreads": {"oifs": threads}, "platform": {"cores_per_node": cores},
        "packing_rules": {"layout": "heterogeneous", "per_node": {"xios": 1, "idle": 1}, "once": {"rnfm": 1}},
        "scalability": {"members": 3, "min_nodes": 1, "max_nodes": 3},
        # Retain the historical independent oracle for the legacy predictor.
        # Physically consistent elapsed-time prediction has separate regressions.
        "balancing": {"members": 3, "iterations": 2, "method": "function_fit", "prediction_model": "ideal_bottleneck", "tts": tts,
                      "ets": "auto", "optimizer_samples": 2000, "optimizer_random_seed": 42,
                      "minimum_candidate_rank_distance": 0.05, "balance_weight": 0,
                      "balance_target_sypd_ratio": 0.9},
        "env": {"modules": "synthetic"}, "dev": {"toy_model": False},
    }


def amdahl_value(n, ymax, parallel, contention=0):
    return ymax / (1 - parallel + parallel / n + contention * (n - 1))


def curves(name, component, n):
    if name in {"asymmetric", "tts_only", "ets_only", "sparse", "packing_boundary", "noisy", "outlier", "exhausted", "balance_only", "target_unreachable", "near_tts", "near_ets"}:
        value = amdahl_value(n, 12 if component == "oifs" else 7, .95 if component == "oifs" else .85)
    elif name == "early_saturation":
        value = amdahl_value(n, 8, .2 if component == "oifs" else .5)
    elif name == "flat_ties":
        value = 8
    elif name == "post_peak_decline":
        value = 1 + 12 * math.exp(-((n - (6 if component == "oifs" else 8)) / 3)**2)
    elif name == "multiple_peaks":
        value = 4 + 3 * math.sin(n / 2)**2 + 4 * math.exp(-((n - 8) / 2)**2)
    elif name == "contention_peak":
        value = amdahl_value(n, 15, .99, 8e-6)
    else:
        raise ValueError(name)
    cost = 4 if name == "flat_ties" else (3 if component == "oifs" else 2) * math.exp(.035 * n)
    return value, cost


def oracle_domain(config):
    """Exhaust every legal per-node split, independent of the production packer.

    Fixed singleton runs on the first node. Each balanced component is present
    on every node. Dynamic programming joins possible local splits and records
    the smallest node count for each even total-rank layout.
    """
    threads = config["component_nthreads"]["oifs"]
    cores = config["platform"]["cores_per_node"]
    minimum = config["scalability"]["min_nodes"]
    maximum = config["scalability"]["max_nodes"]
    result = {}
    for nodes in range(minimum, maximum + 1):
        reachable = {(0, 0)}
        for node in range(nodes):
            capacity = cores - 2 - int(node == 0)
            splits = [(a, b) for a in range(1, capacity // threads + 1)
                      for b in range(1, capacity - a * threads + 1)]
            reachable = {(a + x, b + y) for a, b in reachable for x, y in splits}
        for a, b in reachable:
            if a % 2 == b % 2 == 0:
                result.setdefault((a, b), nodes)
    return result


def rank_distance(a, b):
    return max(abs(x-y)/max(x,y) for x,y in zip(a,b))


def metrics(values):
    return min(value[0] for value in values), sum(value[1] for value in values), min(value[0] for value in values)/max(value[0] for value in values)


def score_table(config, metric_table):
    slow = min(v[0] for v in metric_table.values()); fast = max(v[0] for v in metric_table.values())
    cheap = min(v[1] for v in metric_table.values()); expensive = max(v[1] for v in metric_table.values())
    tts = config["balancing"]["tts"]
    ets = config["balancing"].get("ets", "auto")
    ets = 1 - tts if ets == "auto" else float(ets)
    weight = config["balancing"]["balance_weight"]
    return {key: (1-weight)*(tts*(1 if fast==slow else (v[0]-slow)/(fast-slow)) +
                              ets*(1 if expensive==cheap else 1-(v[1]-cheap)/(expensive-cheap))) + weight*v[2]
            for key,v in metric_table.items()}


def allowed_optima(config, table, historical):
    scores = score_table(config,table)
    distance = max(config["balancing"]["minimum_candidate_rank_distance"], 1e-12)
    eligible = {key:v for key,v in table.items() if all(rank_distance(key,old)>=distance for old in historical)}
    target = config["balancing"]["balance_target_sypd_ratio"]
    balanced = {key:v for key,v in eligible.items() if v[2]>=target}
    pool = balanced or eligible
    if not pool:
        return None, scores
    best = max(pool,key=lambda key:scores[key])
    return best,scores


def write_dataset(path, name, config):
    domain = oracle_domain(config)
    layouts = [(n,n) for n in [2,4,6,8,10,12] if (n,n) in domain]
    if name == "sparse":
        layouts = [layouts[0],layouts[len(layouts)//2],layouts[-1]]
    if name == "exhausted":
        layouts = sorted(domain)
    rows = []
    for member, layout in enumerate(layouts,1):
        values = [curves(name,component,n) for component,n in zip(["oifs","nemo"],layout)]
        if name == "noisy":
            values = [(value*(1+.02*math.sin(member*2)),cost*(1+.02*math.cos(member*3))) for value,cost in values]
        if name == "outlier" and member == 3:
            values = [(value*.3,cost*3) for value,cost in values]
        coupled_sypd,coupled_chsy,_ = metrics(values)
        for component,n,(value,cost) in zip(["oifs","nemo"],layout,values):
            rows.append(dict(zip(FIELDS,["scalability",1,member,1,component,n,value,cost,0])))
        rows.append(dict(zip(FIELDS,["scalability",1,member,1,"coupled",sum(layout),coupled_sypd,coupled_chsy,0])))
    with path.open("w",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=FIELDS);writer.writeheader();writer.writerows(rows)
    return rows,layouts,domain


def fitted_metrics(parameters, layout):
    values=[]
    for component,n in zip(["oifs","nemo"],layout):
        pars=parameters[component]
        s=amdahl_value(n,*pars["sypd"])
        cost=pars["chsy"][0]*math.exp(pars["chsy"][1]*n)
        values.append((s,cost))
    return metrics(values)


def baseline_parameters(rows, config):
    # The optimizer oracle deliberately uses the same fitted parameters but an
    # independent search, formula evaluator, score implementation and packer.
    from src.cli.run_load_balancer_autosubmit import fit_models,residual_outliers
    components=["oifs","nemo"]
    initial=fit_models(rows,components)
    excluded=residual_outliers(rows,components,initial)
    model=fit_models(rows,components,excluded)
    return {c:{"sypd":[float(x) for x in model[c][0]],"chsy":[float(x) for x in model[c][1]]} for c in components}


def run_case(root, output, name, config=None):
    config=config or base_config(tts={"tts_only":1,"ets_only":0,"near_tts":.999999,"near_ets":.000001}.get(name,.5),
                                 threads=4 if name=="packing_boundary" else 2)
    if name=="balance_only":
        config["balancing"]["balance_weight"]=1
    if name=="target_unreachable":
        config["balancing"]["balance_target_sypd_ratio"]=1
    folder=output/name;folder.mkdir(parents=True,exist_ok=True)
    dataset=folder/"measurements.csv";config_path=folder/"config.yml"
    rows,historical,domain=write_dataset(dataset,name,config)
    config_path.write_text(yaml.safe_dump(config,sort_keys=False))
    digest=hashlib.sha256(dataset.read_bytes()).hexdigest()
    run=subprocess.run([sys.executable,"-m","src.cli.run_balancer","--case","balancer","--config",str(config_path),
                        "--dataset",str(dataset),"--output-dir",str(folder/"analysis")],cwd=root,text=True,capture_output=True,timeout=120)
    (folder/"cli.log").write_text(run.stdout+run.stderr)
    result={"case":name,"returncode":run.returncode,"feasible_layouts":len(domain),
            "dataset_unchanged":hashlib.sha256(dataset.read_bytes()).hexdigest()==digest}
    if run.returncode:
        result["error"]=run.stderr.splitlines()[-1]
        return result
    analysis=yaml.safe_load((folder/"analysis/analysis.yml").read_text())
    parameters=analysis.get("fit_models") or baseline_parameters(rows,config)
    model_table={key:fitted_metrics(parameters,key) for key in domain}
    true_table={key:metrics([curves(name,c,n) for c,n in zip(["oifs","nemo"],key)]) for key in domain}
    model_best,model_scores=allowed_optima(config,model_table,historical)
    true_best,true_scores=allowed_optima(config,true_table,historical)
    candidates=analysis["candidates"]
    keys=[tuple(candidate["ranks"][c] for c in ["oifs","nemo"]) for candidate in candidates]
    result.update({"candidate_search":analysis.get("candidate_search",{}),"proposed":keys,
                   "all_candidates_feasible":all(key in domain and candidate["nodes"]==domain[key] for key,candidate in zip(keys,candidates)),
                   "model_optimum":model_best,"true_optimum":true_best,
                   "model_score_gap":None if not keys or model_best is None else model_scores[model_best]-model_scores[keys[0]],
                   "true_score_gap":None if not keys or true_best is None else true_scores[true_best]-true_scores[keys[0]],
                   "predicted_metrics_consistent":all(abs(candidate["predicted_coupled_sypd"]-model_table[key][0])<1e-7 and abs(candidate["predicted_chsy"]-model_table[key][1])<1e-7 for key,candidate in zip(keys,candidates)),
                   "fit_outliers":analysis["excluded_fit_outliers"],
                   "fit_validation":analysis.get("fit_validation",{}),
                   "true_balance_target_met":None if not keys else true_table[keys[0]][2]>=config["balancing"]["balance_target_sypd_ratio"]})
    balances={}
    for row in rows:
        if row["component_name"] in {"oifs","nemo"}:
            key=tuple(str(row[k]) for k in ["phase","iteration","member","chunk"])
            balances.setdefault(key,[]).append(float(row["sypd"]))
    coupled = {}
    for row in rows:
        if row["component_name"] == "coupled":
            key = tuple(str(row[k]) for k in ["phase", "iteration", "member", "chunk"])
            ratio = min(balances[key]) / max(balances[key])
            coupled[key] = (float(row["sypd"]), float(row["chsy"]), ratio)
    measured_scores=score_table(config,coupled)
    best_score=max(measured_scores.values())
    result["measured_winner_correct"]=abs(analysis["best_measured"]["objective"]-best_score)<1e-10
    return result


def run_study(root, output):
    names=["asymmetric","early_saturation","flat_ties","contention_peak","post_peak_decline","multiple_peaks",
           "sparse","noisy","outlier","packing_boundary","tts_only","ets_only","near_tts","near_ets", "balance_only","target_unreachable","exhausted"]
    results=[run_case(root,output,name) for name in names]
    output.mkdir(parents=True,exist_ok=True)
    (output/"summary.json").write_text(json.dumps(results,indent=2)+"\n")
    for result in results:
        print(json.dumps(result,sort_keys=True))
    return results


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir",type=Path,required=True)
    options=parser.parse_args()
    run_study(Path.cwd(),options.output_dir.resolve())
